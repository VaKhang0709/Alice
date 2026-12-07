"""
Dịch vụ chuyển văn bản thành giọng nói (Text-to-Speech) cho trợ lý ảo Bibo.

Chuỗi fallback chuẩn xác 3 lớp:

1. **edge-tts** (giọng Microsoft Edge Neural, miễn phí, chất lượng cao):
   - Chị Bibo = vi-VN-HoaiMyNeural (nữ) | Anh Bibo = vi-VN-NamMinhNeural (nam THẬT).
   - Timeout 20 giây + retry 2 lần; `connect_timeout`/`receive_timeout` ép kiểu int
     (edge-tts 7.x ném TypeError nếu truyền float như 4.0).
   - Kết nối ép IPv4 (TCPConnector family=AF_INET) — tránh treo DNS IPv6 trên Windows.
   - Câu dài (truyện cổ tích) được TÁCH thành từng câu nhỏ tổng hợp SONG SONG
     (asyncio.gather) rồi ghép bytes MP3 lại — hết cảnh chờ 9s rồi timeout.
   - Đồng thời trích xuất WORD BOUNDARY TIMESTAMPS qua edge_tts.SubMaker():
     words = [{"word": "Chào", "start_ms": 120, "duration_ms": 250}, ...]
     để Frontend đồng bộ nhịp nhún của Bibo chính xác tới TỪNG TỪ.
2. **gTTS** (Google Translate, lang='vi'): khi edge-tts nghẽn mạng — chậm nhưng ổn định,
   ghi MP3 thẳng vào io.BytesIO -> Base64 (không cần ffmpeg/pydub).
3. **Trả về text (None audio)**: Frontend kích hoạt Web Speech API của trình duyệt.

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

import aiohttp
import edge_tts
from gtts import gTTS

from config import (
    TTS_CHUNK_MAX_CHARS,
    TTS_LONG_TIMEOUT_SECONDS,
    TTS_MAX_ATTEMPTS,
    TTS_PITCH,
    TTS_RATE,
    TTS_TIMEOUT_SECONDS,
    TTS_VOICE,
)

logger = logging.getLogger(__name__)

GTTS_TIMEOUT_SECONDS: float = 8.0  # Thời gian chờ tối đa cho gTTS (lớp dự phòng)

# edge-tts xuất MP3 CBR 48kbps (audio-24khz-48kbitrate-mono-mp3):
# 48000 bits/s = 6 bytes/ms -> suy ra thời lượng audio từ số byte để ghép
# mốc thời gian từ của các câu tổng hợp song song.
_MP3_BYTES_PER_MS = 6.0


class WordTiming(TypedDict):
    """Mốc thời gian của MỘT TỪ trong audio — Frontend nhún đúng lúc từ phát ra."""

    word: str
    start_ms: float
    duration_ms: float


class TtsResult(TypedDict):
    """Kết quả tổng hợp giọng nói: audio + danh sách mốc thời gian từng từ."""

    audio_base64: Optional[str]
    words: list[WordTiming]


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
            connect_timeout=int(20),   # BẮT BUỘC int: kết nối WebSocket tối đa 20s
            receive_timeout=int(20),   # BẮT BUỘC int: chờ dữ liệu audio tối đa 20s/câu
            max_retries=2,             # retry nội bộ 2 lần khi WebSocket sụp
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


async def _synthesize_chunk_safe(
    sentence: str, voice: str, index: int
) -> tuple[bytes, list[WordTiming], bool]:
    """FAST-FAILOVER cho 1 chunk: timeout tối đa 3.5s.

    Nếu chunk bị ConnectionClosedBeforeAudio (close code 1006) hoặc quá hạn,
    BỎ QUA chunk đó ngay lập tức (trả failed=True) để các chunk khác vẫn phát —
    tuyệt đối không để 1 WebSocket hỏng treo cả request tới 26 giây.
    """
    try:
        audio, words = await asyncio.wait_for(
            _synthesize_edge_chunk(sentence, voice),
            timeout=TTS_TIMEOUT_SECONDS,  # 3.5s mỗi chunk
        )
        return audio, words, False
    except Exception as exc:
        logger.warning("Chunk %d lỗi, bỏ qua và tiếp tục: %r", index, exc)
        print(f"DEBUG ERROR edge-tts chunk {index}: {exc!r}")
        return b"", [], True


async def _synthesize_with_edge_tts(
    speech_text: str, voice: str
) -> tuple[str, list[WordTiming]]:
    """Tổng hợp toàn bộ văn bản bằng edge-tts (tách câu SONG SONG, mỗi câu 1 WebSocket).

    - Lỗi 1006 xảy ra khi nhồi văn bản quá dài vào 1 WebSocket đơn lẻ -> mỗi câu
      (≤140 ký tự) dùng 1 kết nối riêng, tổng hợp song song -> độ trễ ~1-2s.
    - Chunk nào hỏng thì bỏ qua, ghép các chunk còn lại (pure binary concatenation
      bằng bytes join — MP3 frame-based nên ghép vẫn phát mượt, không cần pydub).
    - Mốc từ (word timings) cộng dồn theo thời lượng audio các chunk THÀNH CÔNG
      trước đó (MP3 CBR 48kbps -> 6 bytes/ms).

    Trả về (data URL MP3 Base64, danh sách WordTiming). Raise nếu TẤT CẢ chunk hỏng.
    """
    chunks = split_into_sentences(speech_text)
    logger.info("edge-tts: tách %d câu, tổng hợp song song (giọng %s)", len(chunks), voice)

    results = await asyncio.wait_for(
        asyncio.gather(
            *(
                _synthesize_chunk_safe(chunk, voice, index)
                for index, chunk in enumerate(chunks)
            )
        ),
        timeout=TTS_LONG_TIMEOUT_SECONDS,
    )

    # Ghép các chunk THÀNH CÔNG theo đúng thứ tự câu (pure binary concat)
    audio_bytes = bytearray()
    words: list[WordTiming] = []
    cumulative_ms = 0.0
    failed_count = 0
    for chunk_audio, chunk_words, failed in results:
        if failed or not chunk_audio:
            failed_count += 1
            continue
        audio_bytes.extend(chunk_audio)
        for word in chunk_words:
            words.append(
                WordTiming(
                    word=word["word"],
                    start_ms=round(word["start_ms"] + cumulative_ms, 1),
                    duration_ms=word["duration_ms"],
                )
            )
        cumulative_ms += len(chunk_audio) / _MP3_BYTES_PER_MS

    if failed_count == len(chunks) or not audio_bytes:
        raise RuntimeError(
            f"edge-tts: tất cả {len(chunks)} chunk đều lỗi (1006/timeout) — chuyển lớp dự phòng"
        )
    if failed_count:
        logger.warning(
            "edge-tts: %d/%d chunk lỗi đã bị bỏ qua, phát phần audio còn lại.",
            failed_count,
            len(chunks),
        )

    encoded = base64.b64encode(bytes(audio_bytes)).decode("ascii")
    return f"data:audio/mp3;base64,{encoded}", words


async def _synthesize_gtts_to_data_url(speech_text: str) -> Optional[str]:
    """LỚP DỰ PHÒNG 2: Google Translate TTS (gTTS) khi edge-tts nghẽn mạng.

    gTTS chậm hơn nhưng cực kỳ ổn định (kết nối Google). Không cần ffmpeg/pydub —
    ghi MP3 thẳng vào io.BytesIO rồi encode Base64.
    """
    loop = asyncio.get_running_loop()

    def _create_gtts_audio() -> bytes:
        # gTTS chỉ chạy đồng bộ -> đưa vào thread pool để không chặn event loop
        tts = gTTS(text=speech_text, lang="vi", slow=False)
        mp3_io = io.BytesIO()
        tts.write_to_fp(mp3_io)
        mp3_io.seek(0)
        return mp3_io.read()

    try:
        audio_bytes = await asyncio.wait_for(
            loop.run_in_executor(None, _create_gtts_audio),
            timeout=GTTS_TIMEOUT_SECONDS,
        )
        encoded = base64.b64encode(audio_bytes).decode("ascii")
        return f"data:audio/mp3;base64,{encoded}"
    except Exception as exc:
        # repr(e): str(TimeoutError()) in ra CHUỖI RỖNG gây khó debug
        logger.warning("gTTS fallback thất bại: %r", exc)
        print(f"DEBUG ERROR gTTS: {exc!r}")
        return None


async def text_to_speech(text: str, voice: Optional[str] = None) -> TtsResult:
    """Chuyển câu trả lời của Bibo thành audio Base64 + mốc thời gian từng từ.

    Chuỗi fallback 3 lớp:
      Lớp 1: edge-tts (timeout 20s, retry 2 lần) — giọng nam/nữ thật + word timings.
      Lớp 2: gTTS lang='vi' — khi edge-tts nghẽn mạng (không có word timings).
      Lớp 3: trả về audio None — Frontend kích hoạt Web Speech API.

    Returns:
        TtsResult {"audio_base64": data URL hoặc None, "words": [WordTiming, ...]}
    """
    empty: TtsResult = {"audio_base64": None, "words": []}

    speech_text = clean_text_for_speech(text)
    if not speech_text:
        return empty

    chosen_voice = (voice or TTS_VOICE).strip() or TTS_VOICE
    print(f"🎤 Đang tạo giọng: {chosen_voice}")

    # --- Lớp 1: edge-tts (giọng Microsoft thật, timeout 20s, retry 2 lần) ---
    for attempt in range(1, TTS_MAX_ATTEMPTS + 1):
        try:
            data_url, words = await _synthesize_with_edge_tts(speech_text, chosen_voice)
            return {"audio_base64": data_url, "words": words}
        except Exception as exc:
            # repr(e) để không bao giờ log chuỗi rỗng như str(TimeoutError())
            logger.warning(
                "edge-tts giọng %s thất bại (lần %d/%d): %r",
                chosen_voice,
                attempt,
                TTS_MAX_ATTEMPTS,
                exc,
            )
            print(f"DEBUG ERROR edge-tts (lần {attempt}/{TTS_MAX_ATTEMPTS}): {exc!r}")

    # --- Lớp 2: gTTS dự phòng (không có word boundary -> Frontend tự đồng bộ
    #     bằng AnalyserNode năng lượng âm thanh thời gian thực) ---
    print(f"🔄 edge-tts lỗi, chuyển gTTS dự phòng (voice={chosen_voice})...")
    gtts_result = await _synthesize_gtts_to_data_url(speech_text)
    if gtts_result:
        return {"audio_base64": gtts_result, "words": []}

    # --- Lớp 3: trả về text, Frontend dùng Web Speech API ---
    logger.error(
        "TTS giọng %s thất bại trên mọi lớp — trả về chỉ văn bản.", chosen_voice
    )
    return empty


async def text_to_speech_base64(text: str, voice: Optional[str] = None) -> Optional[str]:
    """API tương thích ngược: chỉ lấy audio Base64 Data URL (hoặc None)."""
    result = await text_to_speech(text, voice)
    return result["audio_base64"]
