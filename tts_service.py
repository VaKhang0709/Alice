"""
Dịch vụ chuyển văn bản thành giọng nói (Text-to-Speech) cho trợ lý ảo Bibo.

File này là ORCHESTRATOR: chọn provider, chạy chuỗi fallback ĐÚNG GIỚI TÍNH,
gắn metadata đầy đủ vào response. Toàn bộ logic provider nằm ở tts_providers.py.

Chuỗi fallback (giới tính bé chọn quyết định chuỗi):
  - Anh Bibo (male): Azure (nếu cấu hình) -> edge-tts best-effort (circuit
    breaker, 1 lần thử, deadline 4s) -> KHÔNG CÒN NỮA. Tuyệt đối không dùng
    Google Translate TTS/gTTS để giả giọng nam, không hạ pitch giọng nữ.
    Hết cách -> status="male_unavailable", audio_base64=None, lý do rõ ràng;
    Frontend hiển thị "Anh Bibo tạm thời chưa sẵn sàng" + nút thử lại.
  - Chị Bibo (female): Azure -> edge-tts -> Google Translate TTS (~150ms,
    metadata ghi đúng provider, actual_voice="google-translate-vi").

Cache audio theo (provider + voice + văn bản đã chuẩn hóa) để nút "Nghe lại"
không gọi TTS lại. Mọi lỗi đều log bằng repr(e) (str(TimeoutError()) in ra
chuỗi rỗng) và không bao giờ làm sập endpoint /chat.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections import OrderedDict
from typing import Optional, TypedDict

from config import TTS_VOICE
from config import TTS_CHUNK_MAX_CHARS  # noqa: F401  (re-export cho test cũ)
from tts_providers import (
    GTTS_TIMEOUT_SECONDS,  # noqa: F401  (tương thích test cũ)
    _MP3_BYTES_PER_MS,  # noqa: F401
    _synthesize_edge_chunk,  # noqa: F401
    _synthesize_google_translate_tts,  # noqa: F401
    clean_text_for_speech,  # noqa: F401
    gender_of_voice,
    get_provider_chain,
    split_into_sentences,  # noqa: F401
)

logger = logging.getLogger(__name__)

# Mốc thời gian từng từ: {"word": str, "start_ms": float, "duration_ms": float}
WordTiming = dict


class TtsResult(TypedDict):
    """Kết quả tổng hợp giọng nói trả về cho endpoint /chat.

    tts: metadata bắt buộc theo schema nghiệm thu:
      {"status", "provider", "requested_voice", "actual_voice", "gender",
       "fallback_reason", "elapsed_ms"}
    """

    audio_base64: Optional[str]
    audio_mime: str
    words: list
    client_fallback: bool
    voice: str
    tts: dict


# ==============================================================================
# CACHE AUDIO: nút "Nghe lại" / câu lặp lại không gọi TTS lần nữa
# ==============================================================================

_TTS_CACHE_MAX = 64  # tối đa 64 bản audio trong bộ nhớ
_TTS_CACHE_TTL_SECONDS = 3600.0  # giữ cache 1 giờ
_tts_cache: "OrderedDict[str, tuple[float, TtsResult]]" = OrderedDict()


def _cache_key(provider_chain_signature: str, voice: str, text: str) -> str:
    """Khóa cache = chữ ký chuỗi provider + voice + văn bản đã chuẩn hóa."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]
    return f"{provider_chain_signature}|{voice}|{digest}"


def _cache_get(key: str) -> Optional[TtsResult]:
    entry = _tts_cache.get(key)
    if not entry:
        return None
    created_at, result = entry
    if time.monotonic() - created_at > _TTS_CACHE_TTL_SECONDS:
        _tts_cache.pop(key, None)
        return None
    _tts_cache.move_to_end(key)  # LRU: vừa dùng thì đẩy lên đầu
    return result


def _cache_put(key: str, result: TtsResult) -> None:
    _tts_cache[key] = (time.monotonic(), result)
    _tts_cache.move_to_end(key)
    while len(_tts_cache) > _TTS_CACHE_MAX:
        _tts_cache.popitem(last=False)  # bỏ mục cũ nhất


def reset_tts_cache() -> None:
    """Dọn sạch cache — dùng trong test."""
    _tts_cache.clear()


# ==============================================================================
# ORCHESTRATOR
# ==============================================================================


async def text_to_speech(text: str, voice: Optional[str] = None) -> TtsResult:
    """Chuyển câu trả lời của Bibo thành audio Base64 + metadata provider đầy đủ.

    Nguyên tắc:
      - Provider đầu tiên trả status="success" sẽ được dùng; metadata luôn ghi
        ĐÚNG provider và voice thực tế (không bao giờ ghi NamMinh cho audio
        không phải NamMinh).
      - Giọng nam: KHÔNG fallback sang giọng nữ. Hết provider nam thật ->
        status="male_unavailable", audio_base64=None.
      - Không retry storm: mỗi provider được gọi đúng 1 lần (edge-tts có
        circuit breaker ngắt 120s sau lỗi).

    Returns:
        TtsResult {"audio_base64", "audio_mime", "words", "client_fallback",
                   "voice", "tts": {metadata}}
    """
    requested_voice = (voice or TTS_VOICE).strip() or TTS_VOICE
    gender = gender_of_voice(requested_voice)

    speech_text = clean_text_for_speech(text or "")
    chain = get_provider_chain(gender)
    chain_signature = "+".join(p.name for p in chain) or "none"

    def _empty_result(status: str, reason: str) -> TtsResult:
        return TtsResult(
            audio_base64=None,
            audio_mime="audio/mpeg",
            words=[],
            client_fallback=True,  # Frontend tự xử lý (voice check nghiêm cho nam)
            voice=requested_voice,
            tts={
                "status": status,
                "provider": None,
                "requested_voice": requested_voice,
                "actual_voice": None,
                "gender": gender,
                "fallback_reason": reason,
                "elapsed_ms": 0,
            },
        )

    if not speech_text:
        return _empty_result("empty_text", "Văn bản rỗng sau khi làm sạch.")
    if not chain:
        return _empty_result("no_provider", "Không có provider TTS nào khả dụng.")

    # Cache: provider chain + voice + văn bản chuẩn hóa -> "Nghe lại" tức thì
    cache_key = _cache_key(chain_signature, requested_voice, speech_text)
    cached = _cache_get(cache_key)
    if cached is not None:
        logger.info("TTS cache HIT (%s)", cache_key)
        return cached

    print(f"🎤 Đang tạo giọng: {requested_voice} (chuỗi: {chain_signature})")

    failure_reasons: list[str] = []
    for provider in chain:
        result = await provider.synthesize(speech_text, requested_voice)
        logger.info(
            "TTS provider=%s status=%s actual_voice=%s elapsed=%dms",
            result.provider,
            result.status,
            result.actual_voice,
            result.elapsed_ms,
        )
        if result.status == "success" and result.audio_base64:
            tts_result = TtsResult(
                audio_base64=result.audio_base64,
                audio_mime=result.audio_mime,
                words=result.words,
                client_fallback=False,
                voice=requested_voice,
                tts=result.metadata(),
            )
            _cache_put(cache_key, tts_result)
            return tts_result
        # Provider thất bại -> ghi lý do, chuyển provider kế tiếp (không retry)
        failure_reasons.append(f"{result.provider}: {result.status} ({result.fallback_reason})")

    # Hết mọi provider
    combined_reason = " | ".join(failure_reasons)
    if gender == "male":
        logger.error("Giọng nam thật không khả dụng: %s", combined_reason)
        print("⚠️ Anh Bibo tạm thời chưa sẵn sàng (không có provider giọng nam thật).")
        return _empty_result(
            "male_unavailable",
            f"Không còn provider giọng nam thật nào khả dụng. {combined_reason}",
        )
    return _empty_result("unavailable", combined_reason)


async def text_to_speech_base64(text: str, voice: Optional[str] = None) -> Optional[str]:
    """API tương thích ngược: chỉ lấy audio Base64 Data URL (hoặc None)."""
    result = await text_to_speech(text, voice)
    return result["audio_base64"]
