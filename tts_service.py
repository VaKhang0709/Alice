"""
Dịch vụ chuyển văn bản thành giọng nói (Text-to-Speech) cho trợ lý ảo Bibo.

Kiến trúc 3 lớp (ưu tiên từ trên xuống, lớp nào lỗi tự rớt xuống lớp dưới):

1. **edge-tts** (giọng Microsoft Edge Neural, miễn phí, chất lượng cao):
   - Chị Bibo = vi-VN-HoaiMyNeural (nữ) | Anh Bibo = vi-VN-NamMinhNeural (nam THẬT).
   - Kết nối ép IPv4 (TCPConnector family=AF_INET) — tránh treo DNS IPv6 trên Windows.
   - Câu dài (truyện cổ tích) được TÁCH thành từng câu nhỏ tổng hợp SONG SONG
     (asyncio.gather) rồi ghép bytes MP3 lại — không còn cảnh chờ 9s cho 1 request
     khổng lồ rồi timeout.
2. **Gemini Native TTS** (model gemini-2.5-flash-preview-tts, dùng GEMINI_API_KEY sẵn có):
   - Giọng Charon (nam trầm) cho Anh Bibo / Kore (nữ ấm) cho Chị Bibo — GIỌNG THẬT,
     đúng giới tính, không bao giờ dùng giọng nữ giả giọng nam.
   - Trả về PCM 24kHz 16-bit mono -> bọc header WAV chuẩn (stdlib `wave`) -> Base64.
3. **gTTS** (Google Translate): chỉ áp dụng cho giọng NỮ (Chị Bibo) làm lớp cứu cánh
   cuối cùng, vì gTTS chỉ có 1 giọng nữ tiếng Việt.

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
import wave
from typing import Optional

import aiohttp
import edge_tts
from gtts import gTTS

from config import (
    GEMINI_API_KEY,
    GEMINI_TTS_MODEL,
    GEMINI_TTS_TIMEOUT_SECONDS,
    GEMINI_TTS_VOICE_MAP,
    TTS_CHUNK_MAX_CHARS,
    TTS_LONG_TIMEOUT_SECONDS,
    TTS_PITCH,
    TTS_RATE,
    TTS_TIMEOUT_SECONDS,
    TTS_VOICE,
)

logger = logging.getLogger(__name__)

GTTS_TIMEOUT_SECONDS: float = 5.0  # Thời gian chờ tối đa cho gTTS (lớp cuối, chỉ giọng nữ)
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


async def _synthesize_edge_chunk(sentence: str, voice: str) -> bytes:
    """Tổng hợp MỘT câu ngắn bằng edge-tts, ép IPv4 để tránh treo DNS trên Windows.

    Trả về bytes MP3 (throw exception nếu lỗi — caller tự bắt và log repr).
    """
    # Windows + aiohttp đôi khi treo khi phân giải IPv6 trước -> ép IPv4 luôn.
    connector = aiohttp.TCPConnector(family=socket.AF_INET)
    try:
        communicate = edge_tts.Communicate(
            sentence,
            voice,
            rate=TTS_RATE,
            pitch=TTS_PITCH,
            connector=connector,
            connect_timeout=4.0,   # kết nối WebSocket tối đa 4s
            receive_timeout=8.0,   # chờ dữ liệu audio tối đa 8s/câu
            max_retries=1,         # fail nhanh, không retry vòng vòng
        )
        audio_bytes = bytearray()
        async for chunk in communicate.stream():
            # edge-tts stream nhiều loại gói: "audio" (MP3) và "WordBoundary" (metadata)
            if chunk.get("type") == "audio":
                audio_bytes.extend(chunk["data"])
        if not audio_bytes:
            raise RuntimeError("edge-tts stream kết thúc nhưng không có byte audio nào")
        return bytes(audio_bytes)
    finally:
        await connector.close()


async def _synthesize_with_edge_tts(speech_text: str, voice: str) -> Optional[str]:
    """Tổng hợp toàn bộ văn bản bằng edge-tts (tách câu song song nếu dài)."""
    chunks = split_into_sentences(speech_text)

    if len(chunks) == 1:
        # Câu ngắn: 1 request duy nhất, timeout vừa đủ cho mạng chập chờn
        audio_bytes = await asyncio.wait_for(
            _synthesize_edge_chunk(chunks[0], voice),
            timeout=TTS_TIMEOUT_SECONDS,
        )
    else:
        # Truyện dài: tổng hợp SONG SONG từng câu -> ghép lại theo đúng thứ tự.
        # Tổng thời gian ≈ câu chậm nhất thay vì tổng tất cả các câu.
        logger.info("edge-tts: tách %d câu, tổng hợp song song (giọng %s)", len(chunks), voice)
        results = await asyncio.wait_for(
            asyncio.gather(
                *(_synthesize_edge_chunk(chunk, voice) for chunk in chunks)
            ),
            timeout=TTS_LONG_TIMEOUT_SECONDS,
        )
        audio_bytes = b"".join(results)

    encoded = base64.b64encode(audio_bytes).decode("ascii")
    return f"data:audio/mp3;base64,{encoded}"


def _pcm_to_wav_bytes(pcm_data: bytes, sample_rate: int = 24000) -> bytes:
    """Bọc PCM 16-bit mono thô của Gemini TTS thành file WAV chuẩn (stdlib `wave`).

    Trình duyệt (decodeAudioData) đọc WAV native 100%, không cần ffmpeg.
    """
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)        # mono
        wav_file.setsampwidth(2)        # 16-bit
        wav_file.setframerate(sample_rate)  # Gemini TTS mặc định 24kHz
        wav_file.writeframes(pcm_data)
    buffer.seek(0)
    return buffer.read()


async def _synthesize_gemini_tts(speech_text: str, voice: str) -> Optional[str]:
    """LỚP DỰ PHÒNG 2: Gemini Native TTS — giọng NAM/NỮ THẬT theo đúng lựa chọn.

    Dùng chính GEMINI_API_KEY của dự án. Anh Bibo -> Charon (nam trầm),
    Chị Bibo -> Kore (nữ ấm). Output PCM 24kHz -> WAV -> Base64 data URL.
    """
    if not GEMINI_API_KEY:
        logger.warning("Bỏ qua Gemini TTS fallback: chưa có GEMINI_API_KEY.")
        return None

    gemini_voice = GEMINI_TTS_VOICE_MAP.get(voice, "Kore")
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=GEMINI_API_KEY)
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=GEMINI_TTS_MODEL,
                contents=f"Đọc diễn cảm, ấm áp cho trẻ em nghe: {speech_text}",
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                voice_name=gemini_voice,
                            )
                        )
                    ),
                ),
            ),
            timeout=GEMINI_TTS_TIMEOUT_SECONDS,
        )

        # Lấy khối audio đầu tiên trong response
        parts = response.candidates[0].content.parts
        pcm_data = next(
            (part.inline_data.data for part in parts if part.inline_data),
            None,
        )
        if not pcm_data:
            raise RuntimeError("Gemini TTS không trả về dữ liệu audio")

        wav_bytes = _pcm_to_wav_bytes(pcm_data)
        encoded = base64.b64encode(wav_bytes).decode("ascii")
        return f"data:audio/wav;base64,{encoded}"
    except Exception as exc:
        # Dùng repr(e): TimeoutError() in str() ra CHUỖI RỖNG gây khó debug
        logger.warning("Gemini TTS fallback (%s) thất bại: %r", gemini_voice, exc)
        print(f"DEBUG ERROR Gemini TTS: {exc!r}")
        return None


async def _synthesize_gtts_to_data_url(speech_text: str) -> Optional[str]:
    """LỚP CỨU CÁNH CUỐI (CHỈ GIỌNG NỮ): Google Translate TTS qua gTTS.

    gTTS chỉ có 1 giọng nữ tiếng Việt nên TUYỆT ĐỐI không dùng cho "Anh Bibo"
    (không bao giờ dùng giọng nữ giả giọng nam).
    """
    loop = asyncio.get_running_loop()

    def _create_gtts_audio() -> bytes:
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
        logger.warning("gTTS fallback thất bại: %r", exc)
        print(f"DEBUG ERROR gTTS: {exc!r}")
        return None


async def text_to_speech_base64(text: str, voice: Optional[str] = None) -> Optional[str]:
    """Chuyển câu trả lời của Bibo thành audio Base64 Data URL (hoặc None nếu thất bại).

    Chuỗi fallback: edge-tts (giọng thật) -> Gemini TTS (giọng thật Charon/Kore)
    -> gTTS (chỉ giọng nữ). Trả về None chỉ khi mọi lớp đều sập.
    """
    speech_text = clean_text_for_speech(text)
    if not speech_text:
        return None

    chosen_voice = (voice or TTS_VOICE).strip() or TTS_VOICE
    print(f"🎤 Đang tạo giọng: {chosen_voice}")

    # --- Lớp 1: edge-tts (giọng Microsoft thật, nhanh) ---
    try:
        result = await _synthesize_with_edge_tts(speech_text, chosen_voice)
        if result:
            return result
    except Exception as exc:
        # repr(e) để không bao giờ log chuỗi rỗng như str(TimeoutError())
        logger.warning("edge-tts giọng %s thất bại: %r", chosen_voice, exc)
        print(f"DEBUG ERROR edge-tts: {exc!r}")

    # --- Lớp 2: Gemini Native TTS (giọng nam/nữ THẬT, đúng giới tính) ---
    print(f"🔄 edge-tts lỗi, chuyển Gemini TTS dự phòng (voice={chosen_voice})...")
    gemini_result = await _synthesize_gemini_tts(speech_text, chosen_voice)
    if gemini_result:
        return gemini_result

    # --- Lớp 3 (CHỈ GIỌNG NỮ): gTTS cứu cánh — tuyệt đối không giả giọng nam ---
    if chosen_voice != MALE_VOICE_NAME:
        print("🔄 Gemini TTS lỗi, chuyển gTTS cứu cánh cuối cùng...")
        gtts_result = await _synthesize_gtts_to_data_url(speech_text)
        if gtts_result:
            return gtts_result
    else:
        logger.warning(
            "Bỏ qua gTTS cho giọng nam %s (gTTS chỉ có giọng nữ — không giả giọng nam).",
            chosen_voice,
        )

    logger.error("TTS giọng %s thất bại trên mọi lớp — trả về chỉ văn bản.", chosen_voice)
    return None
