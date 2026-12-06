"""
Dịch vụ chuyển văn bản thành giọng nói (Text-to-Speech) cho trợ lý ảo Bibo.

Sử dụng thư viện `edge-tts` (giọng đọc Microsoft Edge Neural, miễn phí) với giọng nữ
tiếng Việt mặc định "vi-VN-HoaiMyNeural" — ấm áp, rõ ràng, phù hợp với trẻ em 6-10 tuổi.

Luồng xử lý:
1. Làm sạch văn bản (bỏ Markdown, LaTeX, emoji) để giọng đọc tự nhiên, không đọc ký hiệu lạ.
2. Gọi edge-tts để tổng hợp âm thanh MP3 (stream từng gói dữ liệu, có timeout bảo vệ).
3. Mã hóa MP3 thành chuỗi Base64 dạng Data URL ("data:audio/mp3;base64,...") để
   Frontend phát trực tiếp bằng HTML5 Audio mà không cần lưu file trên server.

Mọi lỗi TTS đều được "nuốt" an toàn (trả về None) để không làm hỏng endpoint /chat —
trẻ em vẫn nhận được câu trả lời dạng chữ kể cả khi dịch vụ giọng nói gặp sự cố.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import unicodedata
from typing import Optional

import edge_tts
from gtts import gTTS

from config import (
    TTS_MAX_ATTEMPTS,
    TTS_PITCH,
    TTS_RATE,
    TTS_TIMEOUT_SECONDS,
    TTS_VOICE,
)

logger = logging.getLogger(__name__)

# --- Hằng số cấu hình Fallback gTTS ---
# KHÔNG dùng pydub/ffmpeg: giọng Nam thật do edge-tts (vi-VN-NamMinhNeural) đảm nhiệm;
# gTTS chỉ là lớp dự phòng "không bao giờ câm" khi edge-tts sập mạng.
GTTS_TIMEOUT_SECONDS: float = 5.0  # Thời gian chờ tối đa cho gTTS
MALE_VOICE_NAME = "vi-VN-NamMinhNeural"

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


async def _synthesize_to_data_url(speech_text: str, voice: str) -> Optional[str]:
    """Gọi edge-tts tổng hợp MP3 và mã hóa Base64 Data URL với một giọng cụ thể."""
    communicate = edge_tts.Communicate(
        speech_text,
        voice,
        rate=TTS_RATE,
        pitch=TTS_PITCH,
        # Giảm retry nội bộ của edge-tts để thất bại thật nhanh (fail-fast)
        # — trẻ em không nên chờ lâu, Frontend có Web Speech API đọc dự phòng
        max_retries=1,
        retry_delay=0.3,
    )
    audio_bytes = bytearray()
    async for chunk in communicate.stream():
        # edge-tts stream nhiều loại gói: "audio" (dữ liệu MP3) và "WordBoundary" (metadata)
        if chunk.get("type") == "audio":
            audio_bytes.extend(chunk["data"])

    if not audio_bytes:
        logger.warning("edge-tts không trả về dữ liệu âm thanh nào.")
        return None

    encoded = base64.b64encode(bytes(audio_bytes)).decode("ascii")
    return f"data:audio/mp3;base64,{encoded}"


async def _synthesize_gtts_to_data_url(speech_text: str, voice: str) -> Optional[str]:
    """
    TẠO AUDIO DỰ PHÒNG bằng Google Translate TTS (gTTS) khi edge-tts gặp sự cố mạng.

    gTTS chậm hơn nhưng cực kỳ ổn định (kết nối Google). Không cần ffmpeg/pydub —
    ghi MP3 thẳng vào io.BytesIO rồi encode Base64. Khi mạng ổn định trở lại,
    edge-tts sẽ tự phục hồi ở request sau (giọng NamMinh thật cho "Anh Bibo").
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
        logger.warning("gTTS fallback thất bại: %s", exc)
        return None


async def text_to_speech_base64(text: str, voice: Optional[str] = None) -> Optional[str]:
    """Chuyển câu trả lời của Bibo thành audio Base64 Data URL (hoặc None nếu thất bại).

    Args:
        text: Câu trả lời dạng chữ (có thể chứa Markdown/emoji) từ Gemini.
        voice: Mã giọng edge-tts bé chọn trên giao diện (ví dụ vi-VN-NamMinhNeural).
            None -> dùng giọng mặc định TTS_VOICE.

    Returns:
        Chuỗi "data:audio/mp3;base64,..." nếu thành công, ngược lại trả về None
        (endpoint /chat vẫn hoạt động bình thường, chỉ thiếu phần âm thanh).
    """
    speech_text = clean_text_for_speech(text)
    if not speech_text:
        return None

    chosen_voice = (voice or TTS_VOICE).strip() or TTS_VOICE
    print(f"🎤 Đang tạo giọng: {chosen_voice}")

    # Thử tối đa TTS_MAX_ATTEMPTS lần với ĐÚNG giọng bé đã chọn (mạng hay chập chờn).
    # Mỗi lần tối đa TTS_TIMEOUT_SECONDS giây.
    for attempt in range(1, TTS_MAX_ATTEMPTS + 1):
        try:
            return await asyncio.wait_for(
                _synthesize_to_data_url(speech_text, chosen_voice),
                timeout=TTS_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "TTS giọng %s quá thời gian chờ (%.1fs, lần %d/%d).",
                chosen_voice,
                TTS_TIMEOUT_SECONDS,
                attempt,
                TTS_MAX_ATTEMPTS,
            )
        except Exception as exc:
            logger.warning(
                "TTS giọng %s thất bại (lần %d/%d): %s",
                chosen_voice,
                attempt,
                TTS_MAX_ATTEMPTS,
                exc,
            )

    # Nếu edge-tts lỗi hoàn toàn -> CHUYỂN SANG CƠ CHẾ DỰ PHÒNG BẰNG gTTS
    logger.warning("edge-tts thất bại. Chuyển sang dùng gTTS (giọng Google) dự phòng...")
    print(f"🔄 Đang thử lại bằng Google TTS dự phòng (voice={chosen_voice})...")
    
    gtts_result = await _synthesize_gtts_to_data_url(speech_text, chosen_voice)
    if gtts_result:
        return gtts_result

    logger.error("TTS giọng %s thất bại trên mọi nền tảng — trả về chỉ văn bản.", chosen_voice)
    return None
