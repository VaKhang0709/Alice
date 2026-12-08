"""
Dịch vụ chuyển văn bản thành giọng nói (Text-to-Speech) cho trợ lý ảo Bibo.

Cơ chế ZERO-FAILURE 3 tầng (mục tiêu: Backend LUÔN trả về audio có tiếng):

1. **edge-tts** (giọng Microsoft Edge Neural, miễn phí, chất lượng cao):
   - Chị Bibo = vi-VN-HoaiMyNeural (nữ) | Anh Bibo = vi-VN-NamMinhNeural (nam THẬT).
   - MỘT kết nối WebSocket duy nhất cho TOÀN BỘ văn bản — TUYỆT ĐỐI không tách
     thành nhiều chunk tổng hợp song song (gọi song song nhiều kết nối từ 1 IP
     bị Microsoft chặn ngay -> toàn bộ timeout 1006, treo hệ thống 12-24 giây).
   - connect_timeout/receive_timeout = 4 giây (BẮT BUỘC kiểu int — edge-tts 7.x
     ném TypeError nếu truyền float như 4.0); max_retries=0: lỗi là chuyển tầng ngay.
   - Kết nối ép IPv4 (TCPConnector family=AF_INET) — tránh treo DNS IPv6 trên Windows.
   - Trích xuất WORD BOUNDARY TIMESTAMPS qua edge_tts.SubMaker():
     words = [{"word": "Chào", "start_ms": 120, "duration_ms": 250}, ...]
     để Frontend đồng bộ nhịp nhún của Bibo chính xác tới TỪNG TỪ.
2. **Google Translate TTS thô** (translate.google.com/translate_tts, client=tw-ob):
   khi edge-tts timeout/bị chặn mạng -> gọi LẬP TỨC bằng httpx.AsyncClient,
   phản hồi chỉ ~150ms, trả thẳng MP3 -> Base64. Đây là tầng dự phòng siêu tốc
   giúp Backend LUÔN trả về audio có tiếng trong mọi điều kiện mạng.
3. **client_fallback=True**: cả 2 tầng đều sập (cực hiếm) -> Frontend tự đọc bằng
   Web Speech API (giọng Microsoft NamMinh/HoaiMy native trên Windows, độ trễ 0).

Mọi lỗi đều log bằng repr(e) (KHÔNG str(e) — vì TimeoutError() in ra chuỗi rỗng)
và được "nuốt" an toàn (trả None) để endpoint /chat không bao giờ sập.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import socket
import unicodedata
from typing import Optional, TypedDict

from urllib.parse import quote

import aiohttp
import edge_tts
import httpx

from config import (
    TTS_CHUNK_MAX_CHARS,
    TTS_PITCH,
    TTS_RATE,
    TTS_TIMEOUT_SECONDS,
    TTS_VOICE,
)

logger = logging.getLogger(__name__)

GTTS_TIMEOUT_SECONDS: float = 3.0  # Google Translate TTS siêu tốc (~150ms), chờ tối đa 3s


class WordTiming(TypedDict):
    """Mốc thời gian của MỘT TỪ trong audio — Frontend nhún đúng lúc từ phát ra."""

    word: str
    start_ms: float
    duration_ms: float


class TtsResult(TypedDict):
    """Kết quả tổng hợp giọng nói: audio + danh sách mốc thời gian từng từ.

    client_fallback=True nghĩa là Backend không tạo được audio kịp thời (<2s) ->
    Frontend phải tự đọc bằng Web Speech API NGAY LẬP TỨC (giọng NamMinh native
    của Windows, độ trễ bằng 0).
    """

    audio_base64: Optional[str]
    words: list[WordTiming]
    client_fallback: bool
    voice: str


# Các ký tự định dạng Markdown thường gặp trong câu trả lời của Gemini
_MARKDOWN_CHARS_RE = re.compile(r"[*_`#>~|]")

# Khối LaTeX dạng $...$ hoặc $$...$$ (giữ lại phần nội dung bên trong)
_LATEX_BLOCK_RE = re.compile(r"\$\$?([^$]+)\$\$?")

# Liên kết Markdown: [chữ hiển thị](https://...) -> chỉ giữ chữ hiển thị
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")

# Một số ký hiệu toán học LaTeX phổ biến -> đọc thành lời tiếng Việt
_LATEX_SYMBOLS = {
    "\\times": " nhân ",
    "\\div": " chia ",
    "\\cdot": " nhân ",
    "\\pm": " cộng hoặc trừ ",
    "\\sqrt": " căn bậc hai của ",
    "\\%": " phần trăm ",
}

# Ký hiệu toán học Unicode thường gặp -> đọc thành lời (TTS không đọc vấp)
_MATH_SYMBOLS = {
    "×": " nhân ",
    "÷": " chia ",
    "√": " căn bậc hai của ",
    "²": " bình phương ",
    "³": " lập phương ",
    "→": " suy ra ",
    "≈": " xấp xỉ ",
    "≠": " khác ",
    "≤": " nhỏ hơn hoặc bằng ",
    "≥": " lớn hơn hoặc bằng ",
    "±": " cộng hoặc trừ ",
    "°": " độ ",
    "%": " phần trăm ",
}

# Tách câu theo dấu kết thúc câu / xuống dòng, GIỮ lại dấu câu
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…;])\s+|[\r\n]+")


def _is_emoji(char: str) -> bool:
    """Nhận diện emoji / ký hiệu hình để loại bỏ khỏi văn bản đọc thành tiếng."""
    code_point = ord(char)
    if code_point in (0xFE0F, 0x200D):  # Variation Selector, Zero Width Joiner
        return True
    return (
        0x1F000 <= code_point <= 0x1FAFF  # Emoji chính (mặt cười, động vật, đồ vật...)
        or 0x2600 <= code_point <= 0x27BF  # Biểu tượng đa dạng (☀, ⭐, ♥...)
        or code_point in (0x2B50, 0x2728, 0x203C, 0x2049)  # ⭐ ✨ ‼️ ⁉️
        or unicodedata.category(char) == "So"  # Mọi "Symbol, Other" còn lại
    )


def _normalize_stylized_unicode(text: str) -> str:
    """Đưa chữ kiểu trang trí về chữ cái thường để TTS đọc đúng.

    Gemini đôi khi "trang trí" câu trả lời bằng ký tự Unicode kiểu cách
    (khối Mathematical Alphanumeric Symbols: 𝓒𝓗Ú𝓝𝓖, 𝐁𝐢𝐛𝐨...) hoặc chữ
    fullwidth (ＢＩＢＯ) — TTS sẽ đọc loạn xạ. Hàm này gập tất cả về ASCII/
    chữ cái tiếng Việt thông thường.
    """
    normalized_chars: list[str] = []
    for char in text:
        code_point = ord(char)
        if 0x1D400 <= code_point <= 0x1D7FF:
            # Mathematical Alphanumeric Symbols: NFKC gập về đúng chữ cái/số gốc
            normalized_chars.append(unicodedata.normalize("NFKC", char))
        elif 0xFF01 <= code_point <= 0xFF5E:
            # Ký tự fullwidth (ＡＢＣ...) -> ASCII thường
            normalized_chars.append(chr(code_point - 0xFEE0))
        else:
            normalized_chars.append(char)
    return "".join(normalized_chars)


def clean_text_for_speech(text: str) -> str:
    """Làm sạch văn bản Markdown/LaTeX/emoji/chữ kiểu để TTS đọc tự nhiên cho trẻ em."""
    cleaned = text
    # Gập chữ kiểu trang trí Unicode về chữ thường trước mọi bước khác
    cleaned = _normalize_stylized_unicode(cleaned)
    # Gỡ liên kết Markdown, giữ lại chữ
    cleaned = _MARKDOWN_LINK_RE.sub(r"\1", cleaned)
    # Gỡ khối LaTeX, giữ lại nội dung bên trong
    cleaned = _LATEX_BLOCK_RE.sub(r"\1", cleaned)
    # Thay ký hiệu LaTeX bằng lời đọc tiếng Việt
    for symbol, spoken in _LATEX_SYMBOLS.items():
        cleaned = cleaned.replace(symbol, spoken)
    # Thay ký hiệu toán học Unicode (×, ÷, √, ²...) bằng lời đọc tiếng Việt
    for symbol, spoken in _MATH_SYMBOLS.items():
        cleaned = cleaned.replace(symbol, spoken)
    # Gỡ ký tự định dạng Markdown còn sót lại
    cleaned = _MARKDOWN_CHARS_RE.sub(" ", cleaned)
    # Gỡ emoji
    cleaned = "".join(char for char in cleaned if not _is_emoji(char))
    # Chuẩn hóa khoảng trắng và dòng trống
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def split_into_sentences(text: str, max_chars: int = TTS_CHUNK_MAX_CHARS) -> list[str]:
    """Tách văn bản dài thành các câu/đoạn nhỏ để edge-tts tổng hợp SONG SONG.

    Một request edge-tts cho cả bài truyện 500+ chữ rất chậm (stream tuần tự) và
    dễ timeout. Tách nhỏ rồi gọi song song giúp tổng thời gian ≈ thời gian 1 câu
    (~1-3s), sau đó ghép bytes MP3 lại (MP3 frame-based nên ghép vẫn phát mượt).

    Chiến lược:
    1. Tách theo dấu kết câu (. ! ? … ;) và xuống dòng.
    2. Gộp các câu quá ngắn lại với nhau cho đỡ tốn request (nhưng ≤ max_chars).
    3. Câu quá dài (không có dấu kết) -> tách dở ở dấu phẩy hoặc khoảng trắng.
    """
    raw_parts = [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]

    chunks: list[str] = []
    current = ""
    for part in raw_parts:
        # Câu đơn lẻ đã dài quá mức -> tách dở tại dấu phẩy / khoảng trắng
        while len(part) > max_chars:
            cut = part.rfind(",", 0, max_chars)
            if cut < max_chars // 2:
                cut = part.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            chunks.append(part[:cut].strip(" ,"))
            part = part[cut:].strip(" ,")
        # Gộp vào đoạn đang dở nếu còn chỗ
        if not current:
            current = part
        elif len(current) + len(part) + 1 <= max_chars:
            current = f"{current} {part}"
        else:
            chunks.append(current)
            current = part
    if current:
        chunks.append(current)
    return chunks


async def _synthesize_edge_chunk(
    sentence: str, voice: str
) -> tuple[bytes, list[WordTiming]]:
    """Tổng hợp MỘT câu ngắn bằng edge-tts + trích xuất mốc thời gian TỪNG TỪ.

    - Kết nối ép IPv4 (tránh treo DNS IPv6 trên Windows).
    - connect_timeout / receive_timeout BẮT BUỘC kiểu int — edge-tts 7.x ném
      `TypeError('connect_timeout must be int')` nếu truyền float như 4.0 hay 10.0.
    - edge_tts.SubMaker() nhận các gói "WordBoundary" để thu thập mốc thời gian từ
      (offset/duration tính bằng tick 100-nanosecond -> đổi ra mili giây).

    Trả về (bytes MP3, danh sách WordTiming). Throw exception nếu lỗi — caller tự bắt.
    """
    connector = aiohttp.TCPConnector(family=socket.AF_INET)
    try:
        communicate = edge_tts.Communicate(
            sentence,
            voice,
            rate=TTS_RATE,
            pitch=TTS_PITCH,
            volume="+0%",
            connector=connector,
            connect_timeout=int(4),    # BẮT BUỘC int: kết nối WebSocket tối đa 4 giây
            receive_timeout=int(4),    # BẮT BUỘC int: chờ dữ liệu audio tối đa 4 giây
            max_retries=0,             # TUYỆT ĐỐI không retry nội bộ — lỗi là chuyển tầng ngay
        )
        submaker = edge_tts.SubMaker()  # thu thập WordBoundary -> mốc thời gian từng từ
        audio_bytes = bytearray()
        words: list[WordTiming] = []

        async for chunk in communicate.stream():
            # edge-tts stream 2 loại gói: "audio" (dữ liệu MP3) + "WordBoundary" (metadata)
            if chunk.get("type") == "audio":
                audio_bytes.extend(chunk["data"])
            elif chunk.get("type") == "WordBoundary":
                submaker.feed(chunk)
                # offset/duration đơn vị 100-nanosecond (tick) -> mili giây
                words.append(
                    WordTiming(
                        word=str(chunk.get("text", "")),
                        start_ms=round(chunk.get("offset", 0) / 10_000, 1),
                        duration_ms=round(chunk.get("duration", 0) / 10_000, 1),
                    )
                )

        if not audio_bytes:
            raise RuntimeError("edge-tts stream kết thúc nhưng không có byte audio nào")
        return bytes(audio_bytes), words
    finally:
        await connector.close()


async def _synthesize_google_translate_tts(speech_text: str) -> Optional[str]:
    """TẦNG DỰ PHÒNG SIÊU TỐC: gọi thẳng endpoint Google Translate TTS bằng httpx.

    Endpoint công khai này phản hồi chỉ ~150ms và trả về trực tiếp audio MP3 —
    nhanh hơn thư viện gTTS rất nhiều (không phải đóng gói/đọc file), đảm bảo
    Backend LUÔN trả về audio có tiếng trong mọi điều kiện mạng (Zero-Failure).

    Giới hạn: tối đa 200 ký tự mỗi lần gọi (giới hạn URL của endpoint này),
    không có word boundary timestamps (Frontend tự đồng bộ bằng AnalyserNode).

    Returns:
        Data URL "data:audio/mp3;base64,..." hoặc None nếu mạng Google cũng lỗi.
    """
    # Cắt 200 ký tự đầu — giới hạn cứng của endpoint translate_tts
    url = (
        "https://translate.google.com/translate_tts"
        f"?ie=UTF-8&q={quote(speech_text[:200])}&tl=vi&client=tw-ob"
    )
    try:
        async with httpx.AsyncClient(
            timeout=GTTS_TIMEOUT_SECONDS,
            # User-Agent trình duyệt thật — endpoint từ chối request không rõ nguồn
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            follow_redirects=True,
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            audio_bytes = response.content
        if not audio_bytes:
            return None
        encoded = base64.b64encode(audio_bytes).decode("ascii")
        print("✅ Google Translate TTS dự phòng thành công (~150ms)")
        return f"data:audio/mp3;base64,{encoded}"
    except Exception as exc:
        logger.warning("Google Translate TTS dự phòng thất bại: %r", exc)
        print(f"DEBUG ERROR Google Translate TTS: {exc!r}")
        return None


async def text_to_speech(text: str, voice: Optional[str] = None) -> TtsResult:
    """Chuyển câu trả lời của Bibo thành audio Base64 + mốc thời gian từng từ.

    CƠ CHẾ ZERO-FAILURE 3 tầng (Backend luôn cố trả về audio có tiếng):
      - Tầng 1: edge-tts qua MỘT kết nối WebSocket duy nhất với toàn bộ văn bản
        (gọi song song nhiều chunk sẽ bị Microsoft chặn IP ngay lập tức — lỗi 1006),
        timeout tổng 4 giây, không retry vòng lặp.
      - Tầng 2: Google Translate TTS thô (~150ms) — tầng dự phòng siêu tốc.
      - Tầng 3 (cực hiếm): client_fallback=True để Frontend tự đọc bằng
        Web Speech API (giọng Microsoft NamMinh/HoaiMy native, độ trễ bằng 0).

    Returns:
        TtsResult {"audio_base64": data URL hoặc None, "words": [...],
                   "client_fallback": bool, "voice": giọng đã chọn}
    """
    speech_text = clean_text_for_speech(text)
    chosen_voice = (voice or TTS_VOICE).strip() or TTS_VOICE

    def _client_fallback() -> TtsResult:
        return {
            "audio_base64": None,
            "words": [],
            "client_fallback": True,
            "voice": chosen_voice,
        }

    if not speech_text:
        return _client_fallback()

    print(f"🎤 Đang tạo giọng: {chosen_voice}")

    try:
        # MỘT kết nối duy nhất cho toàn bộ văn bản — word timings chuẩn xác tuyệt đối
        # vì offset của mọi từ nằm trên cùng một timeline audio.
        audio_bytes, words = await asyncio.wait_for(
            _synthesize_edge_chunk(speech_text, chosen_voice),
            timeout=TTS_TIMEOUT_SECONDS,  # tối đa 4 giây
        )
        encoded = base64.b64encode(audio_bytes).decode("ascii")
        return {
            "audio_base64": f"data:audio/mp3;base64,{encoded}",
            "words": words,
            "client_fallback": False,
            "voice": chosen_voice,
        }
    except Exception as exc:
        # repr(e) để không bao giờ log chuỗi rỗng như str(TimeoutError())
        logger.warning("edge-tts giọng %s quá hạn/lỗi: %r", chosen_voice, exc)
        print(f"DEBUG ERROR edge-tts: {exc!r} -> chuyển Google Translate TTS siêu tốc")

    # --- Tầng 2: Google Translate TTS thô (~150ms) — Zero-Failure Backup ---
    print(f"🔄 edge-tts lỗi, chuyển Google Translate TTS (voice={chosen_voice})...")
    google_audio = await _synthesize_google_translate_tts(speech_text)
    if google_audio:
        return {
            "audio_base64": google_audio,
            "words": [],  # endpoint thô không có word boundary -> Frontend tự đồng bộ
            "client_fallback": False,
            "voice": chosen_voice,
        }

    # --- Tầng 3 (cực hiếm): cả 2 tầng đều sập -> Frontend tự đọc Web Speech API ---
    logger.error("TTS giọng %s sập cả 2 tầng — Frontend tự đọc.", chosen_voice)
    return _client_fallback()


async def text_to_speech_base64(text: str, voice: Optional[str] = None) -> Optional[str]:
    """API tương thích ngược: chỉ lấy audio Base64 Data URL (hoặc None)."""
    result = await text_to_speech(text, voice)
    return result["audio_base64"]
