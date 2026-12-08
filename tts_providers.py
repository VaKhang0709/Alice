"""
Kiến trúc TTS tách provider rõ ràng cho trợ lý ảo Bibo.

Mỗi provider là một class cài đặt giao ước `TTSProvider` với hàm
`synthesize(text, voice)` trả về `ProviderResult` kèm METADATA ĐẦY ĐỦ
(provider thực tế, voice thực tế, giới tính, lý do fallback, elapsed_ms).

Thứ tự ưu tiên (cấu hình qua TTS_PROVIDER = "azure" | "edge" | "auto"):
  1. **Azure AI Speech** (chính thức, cần AZURE_SPEECH_KEY + AZURE_SPEECH_REGION):
     hỗ trợ đúng 2 voice vi-VN-NamMinhNeural (nam) / vi-VN-HoaiMyNeural (nữ)
     kèm word boundary timestamps. Azure SDK `azure-cognitiveservices-speech`
     1.53.1 — API đã kiểm chứng bằng import thật (SpeechConfig, SpeechSynthesizer,
     synthesis_word_boundary, SpeechSynthesisOutputFormat.Audio16Khz32KBitRateMonoMp3).
  2. **edge-tts** (best-effort/development): MỘT lần thử với deadline 4 giây,
     KHÔNG retry, có CIRCUIT BREAKER — sau 1 lỗi thì "ngắt mạch" 120 giây để
     không bao giờ tạo retry storm treo hệ thống.
  3. **Google Translate TTS** (chỉ cho giọng NỮ khi thực sự cần): endpoint thô
     translate_tts ~150ms. TUYỆT ĐỐI không dùng để giả giọng nam — orchestrator
     loại provider này khỏi chuỗi khi bé chọn "Anh Bibo".

Nguyên tắc tuyệt đối:
  - Không retry vòng lặp edge-tts (Microsoft chặn IP -> 1006 hàng loạt).
  - Không bỏ qua chunk lỗi khiến truyện bị thiếu nội dung — chunk hỏng thì cả
    provider đó thất bại và chuyển sang provider tiếp theo.
  - Không asyncio.gather mở hàng loạt kết nối — truyện dài chia theo câu và
    tổng hợp TUẦN TỰ.
  - Metadata luôn ghi ĐÚNG provider/voice thực tế — không bao giờ ghi
    actual_voice="vi-VN-NamMinhNeural" cho audio không phải NamMinh.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import socket
import time
import unicodedata
import re
from dataclasses import dataclass, field
from typing import Optional, Protocol
from urllib.parse import quote

import aiohttp
import edge_tts
import httpx

from config import (
    AZURE_SPEECH_KEY,
    AZURE_SPEECH_REGION,
    AZURE_TTS_TIMEOUT_SECONDS,
    GTTS_TIMEOUT_SECONDS,
    TTS_CHUNK_MAX_CHARS,
    TTS_PROVIDER,
    TTS_PITCH,
    TTS_RATE,
    TTS_TIMEOUT_SECONDS,
)

logger = logging.getLogger(__name__)

# Giọng chuẩn theo giới tính (đúng 2 voice tiếng Việt của Azure/Microsoft)
VOICE_BY_GENDER = {
    "male": "vi-VN-NamMinhNeural",
    "female": "vi-VN-HoaiMyNeural",
}

# Circuit breaker của edge-tts: sau 1 lỗi thì ngắt mạch 2 phút (IP bị Microsoft
# chặn thường kéo dài — thử lại ngay chỉ tạo retry storm)
_EDGE_CIRCUIT_OPEN_SECONDS = 120.0

# edge-tts xuất MP3 CBR 48kbps (audio-24khz-48kbitrate-mono-mp3):
# 48000 bits/s = 6 bytes/ms -> suy ra thời lượng audio từ số byte khi ghép
# mốc thời gian từ của các câu tổng hợp tuần tự.
_MP3_BYTES_PER_MS = 6.0


class WordTiming(dict):
    """Mốc thời gian của MỘT TỪ trong audio — {"word", "start_ms", "duration_ms"}."""


def gender_of_voice(voice: str) -> str:
    """Suy ra giới tính từ mã giọng: NamMinh -> male, còn lại -> female."""
    return "male" if "nam" in (voice or "").lower() else "female"


@dataclass
class ProviderResult:
    """Kết quả tổng hợp của MỘT provider kèm metadata đầy đủ.

    status:
      - "success": có audio hợp lệ.
      - "error": provider được thử nhưng lỗi (fallback_reason ghi rõ).
      - "missing_credentials": provider chưa được cấu hình (thiếu key/region).
      - "circuit_open": edge-tts đang bị ngắt mạch do lỗi gần đây.
      - "skipped": provider bị loại khỏi chuỗi (vd: Google TTS cho giọng nam).
    """

    audio_base64: Optional[str] = None
    audio_mime: str = "audio/mpeg"
    words: list = field(default_factory=list)
    provider: str = ""
    requested_voice: str = ""
    actual_voice: Optional[str] = None
    gender: str = "female"
    status: str = "error"
    fallback_reason: Optional[str] = None
    elapsed_ms: int = 0

    def metadata(self) -> dict:
        """Metadata gửi kèm response /chat (đúng schema nghiệm thu)."""
        return {
            "status": self.status,
            "provider": self.provider,
            "requested_voice": self.requested_voice,
            "actual_voice": self.actual_voice,
            "gender": self.gender,
            "fallback_reason": self.fallback_reason,
            "elapsed_ms": self.elapsed_ms,
        }


class TTSProvider(Protocol):
    """Giao ước chung của mọi provider TTS."""

    name: str

    async def synthesize(self, text: str, voice: str) -> ProviderResult:
        """Tổng hợp `text` bằng `voice`. KHÔNG throw — lỗi trả ProviderResult(status=...)."""
        ...


# ==============================================================================
# XỬ LÝ VĂN BẢN TRƯỚC KHI ĐỌC (chuyển nguyên văn từ tts_service.py — giữ hành vi)
# ==============================================================================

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
    """Tách văn bản dài thành các câu/đoạn nhỏ để edge-tts tổng hợp TUẦN TỰ.

    Chỉ dùng khi thực sự cần (truyện dài): một request cho cả bài truyện 500+
    chữ rất chậm và dễ timeout. Các đoạn được tổng hợp TUẦN TỰ (không song song)
    rồi ghép bytes MP3 lại (MP3 frame-based nên ghép vẫn phát mượt). Không bao
    giờ làm mất nội dung: mọi ký tự đều nằm trong đúng một đoạn.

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


# ==============================================================================
# PROVIDER 1: AZURE AI SPEECH (CHÍNH THỨC)
# ==============================================================================


class AzureSpeechProvider:
    """Azure AI Speech — provider CHÍNH THỨC cho cả 2 giọng Việt Nam.

    Yêu cầu cấu hình qua biến môi trường backend (không hardcode, không commit):
      - AZURE_SPEECH_KEY
      - AZURE_SPEECH_REGION (region của resource người dùng tự tạo)

    API (azure-cognitiveservices-speech 1.53.1, đã kiểm chứng bằng import thật):
      SpeechConfig(subscription=..., region=...) -> speech_synthesis_voice_name
      -> set_speech_synthesis_output_format(Audio16Khz32KBitRateMonoMp3)
      -> SpeechSynthesizer(audio_config=None) lấy audio in-memory
      -> synthesis_word_boundary.connect(...) thu thập mốc thời gian từng từ.
    """

    name = "azure"

    def __init__(self, key: str = AZURE_SPEECH_KEY, region: str = AZURE_SPEECH_REGION):
        self._key = (key or "").strip()
        self._region = (region or "").strip()

    @property
    def configured(self) -> bool:
        return bool(self._key and self._region)

    async def synthesize(self, text: str, voice: str) -> ProviderResult:
        gender = gender_of_voice(voice)
        started = time.perf_counter()

        if not self.configured:
            return ProviderResult(
                provider=self.name,
                requested_voice=voice,
                gender=gender,
                status="missing_credentials",
                fallback_reason=(
                    "Thiếu AZURE_SPEECH_KEY/AZURE_SPEECH_REGION — tạo Azure Speech "
                    "resource rồi điền vào .env backend (xem .env.example)."
                ),
            )

        def _run_azure_sdk() -> tuple[bytes, list]:
            # Import lười: thiếu package không làm sập cả ứng dụng
            import azure.cognitiveservices.speech as speechsdk

            speech_config = speechsdk.SpeechConfig(
                subscription=self._key, region=self._region
            )
            speech_config.speech_synthesis_voice_name = voice
            # MP3 16kHz 32kbps mono — nhẹ, đủ rõ cho giọng trẻ em
            speech_config.set_speech_synthesis_output_format(
                speechsdk.SpeechSynthesisOutputFormat.Audio16Khz32KBitRateMonoMp3
            )
            # audio_config=None -> audio nằm trong result.audio_data (in-memory)
            synthesizer = speechsdk.SpeechSynthesizer(
                speech_config=speech_config, audio_config=None
            )

            words: list = []

            def _on_word_boundary(evt: "object") -> None:
                # audio_offset/duration tính bằng tick 100-nanosecond -> mili giây
                words.append(
                    WordTiming(
                        word=str(getattr(evt, "text", "")),
                        start_ms=round(getattr(evt, "audio_offset", 0) / 10_000, 1),
                        duration_ms=round(getattr(evt, "duration", 0) / 10_000, 1),
                    )
                )

            # Word boundary: giữ đồng bộ nhún từng từ cho Bibo
            synthesizer.synthesis_word_boundary.connect(_on_word_boundary)
            result = synthesizer.speak_text_async(text).get()

            if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
                return bytes(result.audio_data), words
            if result.reason == speechsdk.ResultReason.Canceled:
                details = result.cancellation_details
                raise RuntimeError(
                    f"Azure TTS bị hủy: reason={details.reason}, "
                    f"error={details.error_details}"
                )
            raise RuntimeError(f"Azure TTS trả về reason bất thường: {result.reason}")

        try:
            # SDK đồng bộ -> chạy trong thread để không chặn event loop,
            # kèm deadline tổng để không bao giờ treo request
            audio_bytes, words = await asyncio.wait_for(
                asyncio.to_thread(_run_azure_sdk),
                timeout=AZURE_TTS_TIMEOUT_SECONDS,
            )
            if not audio_bytes:
                raise RuntimeError("Azure TTS trả về 0 byte audio")
            encoded = base64.b64encode(audio_bytes).decode("ascii")
            return ProviderResult(
                audio_base64=f"data:audio/mp3;base64,{encoded}",
                audio_mime="audio/mpeg",
                words=words,
                provider=self.name,
                requested_voice=voice,
                actual_voice=voice,  # Azure đảm bảo đúng voice đã yêu cầu
                gender=gender,
                status="success",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
        except Exception as exc:
            logger.warning("Azure TTS lỗi: %r", exc)
            print(f"DEBUG ERROR Azure TTS: {exc!r}")
            return ProviderResult(
                provider=self.name,
                requested_voice=voice,
                gender=gender,
                status="error",
                fallback_reason=f"azure_error: {exc!r}",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )


# ==============================================================================
# PROVIDER 2: EDGE-TTS (BEST-EFFORT / DEVELOPMENT, CÓ CIRCUIT BREAKER)
# ==============================================================================


async def _synthesize_edge_chunk(sentence: str, voice: str) -> tuple[bytes, list]:
    """Tổng hợp MỘT câu ngắn bằng edge-tts + trích xuất mốc thời gian TỪNG TỪ.

    - Kết nối ép IPv4 (tránh treo DNS IPv6 trên Windows).
    - connect_timeout / receive_timeout BẮT BUỘC kiểu int — edge-tts 7.x ném
      `TypeError('connect_timeout must be int')` nếu truyền float như 4.0.
    - edge_tts.SubMaker() nhận các gói "WordBoundary" để thu thập mốc thời gian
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
            connect_timeout=int(4),  # BẮT BUỘC int: kết nối WebSocket tối đa 4 giây
            receive_timeout=int(4),  # BẮT BUỘC int: chờ dữ liệu audio tối đa 4 giây
            max_retries=0,  # TUYỆT ĐỐI không retry nội bộ — lỗi là chuyển provider
        )
        submaker = edge_tts.SubMaker()  # thu thập WordBoundary -> mốc thời gian từng từ
        audio_bytes = bytearray()
        words: list = []

        async for chunk in communicate.stream():
            # edge-tts stream 2 loại gói: "audio" (dữ liệu MP3) + "WordBoundary" (metadata)
            if chunk.get("type") == "audio":
                audio_bytes.extend(chunk["data"])
            elif chunk.get("type") == "WordBoundary":
                submaker.feed(chunk)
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


class EdgeTTSProvider:
    """edge-tts — giọng Microsoft Edge Neural miễn phí (KHÔNG phải dịch vụ chính thức).

    Chỉ là tùy chọn best-effort/development:
      - ĐÚNG MỘT lần thử với deadline TTS_TIMEOUT_SECONDS (4 giây).
      - CIRCUIT BREAKER: sau 1 lỗi -> ngắt mạch 120 giây, không thử lại trong
        thời gian đó (tránh retry storm khi Microsoft đang chặn IP).
      - Truyện dài: chia theo câu và tổng hợp TUẦN TỰ (không asyncio.gather);
        chunk nào lỗi thì CẢ provider thất bại — không bỏ qua chunk (tránh
        phát một câu chuyện thiếu nội dung).
    """

    name = "edge"

    def __init__(self) -> None:
        self._circuit_open_until = 0.0  # time.monotonic() mốc hết ngắt mạch

    def _circuit_open(self) -> bool:
        return time.monotonic() < self._circuit_open_until

    def _record_failure(self) -> None:
        self._circuit_open_until = time.monotonic() + _EDGE_CIRCUIT_OPEN_SECONDS
        logger.warning(
            "edge-tts CIRCUIT BREAKER mở %.0fs — tạm ngừng thử edge-tts.",
            _EDGE_CIRCUIT_OPEN_SECONDS,
        )

    def _record_success(self) -> None:
        self._circuit_open_until = 0.0

    def reset_circuit_breaker(self) -> None:
        """Dùng cho test/dev: đóng mạch lại ngay."""
        self._circuit_open_until = 0.0

    async def synthesize(self, text: str, voice: str) -> ProviderResult:
        gender = gender_of_voice(voice)
        started = time.perf_counter()

        if self._circuit_open():
            return ProviderResult(
                provider=self.name,
                requested_voice=voice,
                gender=gender,
                status="circuit_open",
                fallback_reason="edge-tts đang bị ngắt mạch do lỗi gần đây (Microsoft chặn IP).",
            )

        try:
            sentences = split_into_sentences(text)
            audio_parts: list[bytes] = []
            all_words: list = []
            offset_ms = 0.0

            # TUẦN TỰ, một kết nối tại một thời điểm — không song song
            for sentence in sentences:
                chunk_bytes, chunk_words = await asyncio.wait_for(
                    _synthesize_edge_chunk(sentence, voice),
                    timeout=TTS_TIMEOUT_SECONDS,  # deadline 4 giây mỗi câu
                )
                # Ghép mốc thời gian từ: cộng dồn theo độ dài audio trước đó
                # (MP3 CBR 48kbps = 6 bytes/ms)
                for word in chunk_words:
                    word["start_ms"] = round(word["start_ms"] + offset_ms, 1)
                all_words.extend(chunk_words)
                audio_parts.append(chunk_bytes)
                offset_ms += len(chunk_bytes) / _MP3_BYTES_PER_MS

            audio_bytes = b"".join(audio_parts)
            self._record_success()
            encoded = base64.b64encode(audio_bytes).decode("ascii")
            return ProviderResult(
                audio_base64=f"data:audio/mp3;base64,{encoded}",
                audio_mime="audio/mpeg",
                words=all_words,
                provider=self.name,
                requested_voice=voice,
                actual_voice=voice,  # edge-tts dùng đúng voice đã yêu cầu
                gender=gender,
                status="success",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
        except Exception as exc:
            self._record_failure()  # 1 lỗi -> ngắt mạch, KHÔNG retry
            logger.warning("edge-tts giọng %s lỗi: %r", voice, exc)
            print(f"DEBUG ERROR edge-tts: {exc!r}")
            return ProviderResult(
                provider=self.name,
                requested_voice=voice,
                gender=gender,
                status="error",
                fallback_reason=f"edge_error: {exc!r}",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )


# ==============================================================================
# PROVIDER 3: GOOGLE TRANSLATE TTS (CHỈ GIỌNG NỮ, KHI THỰC SỰ CẦN)
# ==============================================================================


async def _synthesize_google_translate_tts(speech_text: str) -> Optional[str]:
    """Gọi thẳng endpoint Google Translate TTS (~150ms), trả Data URL hoặc None.

    Giới hạn: tối đa 200 ký tự mỗi lần gọi, KHÔNG chọn được giọng nam,
    không có word boundary timestamps.
    """
    url = (
        "https://translate.google.com/translate_tts"
        f"?ie=UTF-8&q={quote(speech_text[:200])}&tl=vi&client=tw-ob"
    )
    try:
        async with httpx.AsyncClient(
            timeout=GTTS_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            follow_redirects=True,
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            audio_bytes = response.content
        if not audio_bytes:
            return None
        encoded = base64.b64encode(audio_bytes).decode("ascii")
        return f"data:audio/mp3;base64,{encoded}"
    except Exception as exc:
        logger.warning("Google Translate TTS thất bại: %r", exc)
        print(f"DEBUG ERROR Google Translate TTS: {exc!r}")
        return None


class GoogleTranslateTTSProvider:
    """Google Translate TTS — CHỈ dùng làm fallback cho giọng NỮ.

    Endpoint này không hỗ trợ chọn giọng nam NamMinh. Orchestrator loại provider
    này khỏi chuỗi khi bé chọn "Anh Bibo" — TUYỆT ĐỐI không dùng nó để giả
    giọng nam, và metadata luôn ghi đúng actual_voice="google-translate-vi".
    """

    name = "google_translate"
    actual_voice_id = "google-translate-vi"  # giọng nữ mặc định của endpoint

    async def synthesize(self, text: str, voice: str) -> ProviderResult:
        gender = gender_of_voice(voice)
        started = time.perf_counter()

        if gender == "male":
            # Không bao giờ giả giọng nam
            return ProviderResult(
                provider=self.name,
                requested_voice=voice,
                gender=gender,
                status="skipped",
                fallback_reason=(
                    "Google Translate TTS không có giọng nam NamMinh — "
                    "không dùng nó để giả giọng 'Anh Bibo'."
                ),
            )

        audio_url = await _synthesize_google_translate_tts(text)
        if not audio_url:
            return ProviderResult(
                provider=self.name,
                requested_voice=voice,
                gender=gender,
                status="error",
                fallback_reason="google_translate_error",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
        return ProviderResult(
            audio_base64=audio_url,
            audio_mime="audio/mpeg",
            words=[],  # endpoint thô không có word boundary
            provider=self.name,
            requested_voice=voice,
            actual_voice=self.actual_voice_id,  # ghi ĐÚNG voice thực tế, không giả NamMinh
            gender="female",
            status="success",
            fallback_reason="voice_thay_the_giong_nu",  # audio là giọng nữ thay thế
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )


# ==============================================================================
# SINGLETON + CHUỖI PROVIDER
# ==============================================================================

azure_provider = AzureSpeechProvider()
edge_provider = EdgeTTSProvider()
google_translate_provider = GoogleTranslateTTSProvider()


def get_provider_chain(gender: str) -> list[TTSProvider]:
    """Xây chuỗi provider theo cấu hình TTS_PROVIDER và giới tính giọng.

    - "azure": Azure (nếu thiếu credentials -> trạng thái missing_credentials rõ ràng),
      sau đó edge-tts best-effort để app không câm trong lúc dev.
    - "edge": chỉ edge-tts (môi trường development không có Azure).
    - "auto" (mặc định): Azure nếu đã cấu hình -> edge-tts.
    - Google Translate TTS CHỈ xuất hiện trong chuỗi của giọng NỮ.
    """
    mode = (TTS_PROVIDER or "auto").strip().lower()
    chain: list[TTSProvider] = []
    if mode == "azure":
        chain.append(azure_provider)
        chain.append(edge_provider)  # best-effort, metadata ghi rõ nếu dùng
    elif mode == "edge":
        chain.append(edge_provider)
    else:  # auto
        if azure_provider.configured:
            chain.append(azure_provider)
        chain.append(edge_provider)
    if gender == "female":
        chain.append(google_translate_provider)
    return chain
