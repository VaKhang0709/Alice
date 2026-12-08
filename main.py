"""
Ứng dụng FastAPI Backend cho trợ lý ảo AI tiếng Việt Bibo (dành cho trẻ em 6-10 tuổi).

Tính năng chính:
- Endpoint POST /chat nhận văn bản tiếng Việt và trả lời ngắn gọn, vui vẻ, giáo dục.
- Bộ lọc an toàn trẻ em mức cao nhất (BLOCK_MEDIUM_AND_ABOVE) từ Google Gemini API.
- Tích hợp Function Calling (Tools): tính toán toán học, xem giờ hiện tại,
  và tra cứu Wikipedia tiếng Việt.
"""

from __future__ import annotations

import logging
import re
import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from config import MAX_MESSAGE_LENGTH, TTS_AVAILABLE_VOICES, TTS_VOICE
from gemini_service import BiboAssistantService, BiboServiceError
from tts_service import text_to_speech
from song_catalog import resolve_song_media

# Logger riêng cho Bibo, in ra console của uvicorn để dễ quan sát hiệu năng
logger = logging.getLogger("bibo")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _console_handler = logging.StreamHandler()
    _console_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_console_handler)


# ==============================================================================
# 1. VÒNG ĐỜI ỨNG DỤNG (LIFESPAN) & DEPENDENCY INJECTION
# ==============================================================================
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Khởi tạo và dọn dẹp tài nguyên dịch vụ Gemini cùng vòng đời FastAPI."""
    service = BiboAssistantService()
    app.state.bibo_service = service
    try:
        yield
    finally:
        await service.aclose()


def get_bibo_service(request: Request) -> BiboAssistantService:
    """Dependency cung cấp instance BiboAssistantService cho các route."""
    return request.app.state.bibo_service


# ==============================================================================
# 2. KHỞI TẠO ỨNG DỤNG FASTAPI
# ==============================================================================
app = FastAPI(
    title="Bibo - Trợ lý ảo AI tiếng Việt cho trẻ em (6-10 tuổi)",
    description=(
        "Backend FastAPI tích hợp Google Gemini API với bộ lọc an toàn "
        "BLOCK_MEDIUM_AND_ABOVE và Function Calling (toán học, thời gian, Wikipedia tiếng Việt)."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# Bật CORS để Frontend (Web / Mobile app) dễ dàng kết nối.
# Cho phép rõ ràng các origin của Frontend dev server (tránh dùng "*" để an toàn hơn):
# - http://localhost:5173 : React + Vite (mặc định)
# - http://localhost:3000 : React CRA / Next.js (phổ biến khác)
ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:3000",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==============================================================================
# 3. CÁC SCHEMA PYDANTIC (ĐẦU VÀO / ĐẦU RA)
# ==============================================================================
class ChatRequest(BaseModel):
    """Dữ liệu đầu vào cho endpoint /chat."""

    message: str = Field(
        ...,
        min_length=1,
        max_length=MAX_MESSAGE_LENGTH,
        description="Câu hỏi hoặc tin nhắn bằng tiếng Việt từ bé.",
    )
    session_id: Optional[str] = Field(
        default=None,
        max_length=128,
        description=(
            "Mã phiên trò chuyện (tùy chọn). Gửi lại session_id nhận được từ lượt trước "
            "để Bibo nhớ ngữ cảnh cuộc hội thoại."
        ),
    )
    voice: Optional[str] = Field(
        default=None,
        max_length=64,
        description=(
            "Giọng đọc TTS bé chọn trên giao diện: 'vi-VN-HoaiMyNeural' (Chị Bibo) "
            "hoặc 'vi-VN-NamMinhNeural' (Anh Bibo). Bỏ trống -> giọng mặc định."
        ),
    )

    @field_validator("message")
    @classmethod
    def validate_non_blank_message(cls, value: str) -> str:
        """Loại bỏ khoảng trắng thừa và từ chối tin nhắn chỉ gồm khoảng trắng."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Tin nhắn không được để trống.")
        return cleaned

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "message": "Bibo ơi, 25 nhân 4 cộng 10 bằng mấy và bây giờ là mấy giờ rồi?",
                    "session_id": "be-an-001",
                }
            ]
        }
    }


# ==============================================================================# 
# 3.5. NHẬN DIỆN CHẾ ĐỘ NỘI DUNG (TRUYỆN / BÀI HÁT) ĐỂ FRONTEND PHÁT NHẠC PHÙ HỢP
# ==============================================================================
# Từ khóa kích hoạt chế độ KỂ CHUYỆN
_STORY_KEYWORDS = ("kể chuyện", "truyện cổ tích", "truyện ngụ ngôn", "câu chuyện", "kể cho bé")
# Từ khóa kích hoạt chế độ HÁT / PHÁT NHẠC
_SONG_KEYWORDS = ("hát bài", "mở bài", "hát cho bé", "hát đi", "mở nhạc", "hát một bài")
# Nhạc nền đa dạng theo thể loại truyện (3 mood):
#   - gentle (hộp nhạc/Harp): cổ tích êm dịu, ru ngủ — Tấm Cám, Ba cô gái...
#   - adventure (mạo hiểm vui tươi): phiêu lưu, thần thoại — Alibaba, Thạch Sanh...
#   - playful (marimba dí dỏm): ngụ ngôn, động vật — Rùa và Thỏ, Dê con và Sói...
_GENTLE_STORY_HINTS = ("cổ tích", "ru", "êm", "ngủ", "tấm cám", "ba cô gái", "cây khế", "bạch tuyết", "quàng khăn đỏ")
_ADVENTURE_HINTS = ("phiêu lưu", "thần thoại", "alibaba", "thạch sanh", "thánh gióng", "mạo hiểm", "dũng sĩ")
_PLAYFUL_HINTS = ("ngụ ngôn", "động vật", "rùa và thỏ", "dê con", "sói", "vui nhộn", "cáo", "kiến")

# Regex bóc tên bài hát sau các cụm "hát bài ...", "mở bài hát ...", "hát ..."
# Các cụm không phải tên bài hát (bóc nhầm từ câu yêu cầu chung chung)
_SONG_STOPWORDS = {"cho bé", "cho bé nghe", "cho em", "cho em nghe", "đi", "nhé", "nha"}

_SONG_TITLE_RE = re.compile(
    r"(?:mở\s+(?:bài\s+hát|bài|nhạc)|hát\s+(?:cho\s+bé\s+nghe\s+)?bài\s*(?:hát)?|hát)\s+(.+?)"
    r"(?:\s+(?:cho\s+bé(?:\s+nghe)?|đi|nhé|nha|nghe|ạ))*[!?.,~]*\s*$",
    re.IGNORECASE,
)


def detect_content_mode(message: str) -> dict:
    """Phân tích tin nhắn của bé để gắn nhãn chế độ nội dung cho Frontend.

    Returns dict gồm:
        mode: "story" | "song" | None
        song_query: tên bài hát (để Frontend nhúng thẻ YouTube mini) hoặc None
        bgm_mood: "gentle" | "adventure" | "playful" | None — thể loại nhạc nền phù hợp
    """
    lowered = message.lower()

    if any(keyword in lowered for keyword in _SONG_KEYWORDS):
        title_match = _SONG_TITLE_RE.search(message)
        song_query = title_match.group(1).strip(" !?.,~") if title_match else None
        # Loại các cụm vô nghĩa bóc nhầm (vd "Hát cho bé nghe" -> "cho bé")
        if song_query and (len(song_query) < 2 or song_query.lower() in _SONG_STOPWORDS):
            song_query = None
        return {"mode": "song", "song_query": song_query, "bgm_mood": "playful"}

    if any(keyword in lowered for keyword in _STORY_KEYWORDS):
        # Ưu tiên: phiêu lưu/thần thoại -> adventure; ngụ ngôn/động vật -> playful;
        # còn lại (cổ tích êm dịu, ru ngủ) -> gentle
        if any(hint in lowered for hint in _ADVENTURE_HINTS):
            bgm_mood = "adventure"
        elif any(hint in lowered for hint in _PLAYFUL_HINTS):
            bgm_mood = "playful"
        else:
            bgm_mood = "gentle"
        return {"mode": "story", "song_query": None, "bgm_mood": bgm_mood}

    return {"mode": None, "song_query": None, "bgm_mood": None}


class ChatResponse(BaseModel):
    """Dữ liệu đầu ra trả về từ endpoint /chat."""

    reply: str = Field(..., description="Câu trả lời bằng tiếng Việt từ trợ lý ảo Bibo.")
    audio_base64: Optional[str] = Field(
        default=None,
        description=(
            "Giọng nói của Bibo dưới dạng Data URL Base64 (data:audio/mp3;base64,...). "
            "Frontend có thể phát trực tiếp bằng HTML5 Audio. "
            "Có thể null nếu dịch vụ TTS tạm thời gặp sự cố."
        ),
    )
    session_id: str = Field(..., description="Mã phiên hội thoại hiện tại.")
    blocked: bool = Field(
        default=False,
        description="True nếu nội dung bị bộ lọc an toàn trẻ em chặn và chuyển sang câu từ chối nhẹ nhàng.",
    )
    tools_used: list[str] = Field(
        default_factory=list,
        description="Danh sách các hàm công cụ (Function Calling) Bibo đã sử dụng để trả lời.",
    )
    mode: Optional[str] = Field(
        default=None,
        description=(
            "Chế độ nội dung Backend nhận diện: 'story' (kể chuyện), 'song' (hát/phát nhạc) "
            "hoặc null (trò chuyện thường). Frontend dùng để bật nhạc nền + animation phù hợp."
        ),
    )
    song_query: Optional[str] = Field(
        default=None,
        description=(
            "Tên bài hát bé yêu cầu (nếu mode='song'). Frontend nhúng thẻ YouTube mini "
            "để bé vừa nghe Bibo vừa thưởng thức trọn vẹn bài hát."
        ),
    )
    bgm_mood: Optional[str] = Field(
        default=None,
        description=(
            "Thể loại nhạc nền gợi ý: 'gentle' (cổ tích êm dịu/ru ngủ), "
            "'adventure' (phiêu lưu/thần thoại) hoặc 'playful' (ngụ ngôn động vật / bài hát)."
        ),
    )
    tts_words: list[dict] = Field(
        default_factory=list,
        description=(
            "Mốc thời gian từng từ trong audio (edge-tts WordBoundary): "
            "[{word, start_ms, duration_ms}, ...]. Frontend dùng để Bibo nhún "
            "đúng lúc từng từ phát ra."
        ),
    )
    client_fallback: bool = Field(
        default=False,
        description=(
            "True nếu Backend không tạo được audio trong 2 giây -> Frontend phải "
            "tự đọc bằng Web Speech API ngay lập tức (độ trễ bằng 0)."
        ),
    )
    voice: str = Field(
        default="",
        description="Mã giọng TTS đã dùng cho request này (để Frontend fallback đúng giọng).",
    )
    tts: Optional[dict] = Field(
        default=None,
        description=(
            "Metadata TTS bắt buộc: {status, provider, requested_voice, "
            "actual_voice, gender, fallback_reason, elapsed_ms}. status="
            "'male_unavailable' nghĩa là không còn provider giọng nam thật — "
            "Frontend phải hiển thị 'Anh Bibo tạm thời chưa sẵn sàng' + nút "
            "thử lại, TUYỆT ĐỐI không phát giọng nữ thay thế."
        ),
    )
    media: Optional[dict] = Field(
        default=None,
        description=(
            "Media có cấu trúc cho bài hát (nếu mode='song'): {type, song_id, "
            "title, video_id, watch_url, search_url}. video_id chỉ khác null "
            "khi video đã xác minh embeddable; nếu null Frontend chỉ hiện nút "
            "'Tìm bài trên YouTube'."
        ),
    )


class HealthResponse(BaseModel):
    """Thông tin trạng thái hoạt động của Backend."""

    status: str
    assistant: str
    model: str
    api_key_configured: bool


# ==============================================================================
# 4. CÁC ENDPOINT API
# ==============================================================================
@app.get("/", tags=["Hệ thống"])
async def root() -> dict[str, str]:
    """Trang chào mừng và đường dẫn nhanh tới tài liệu API."""
    return {
        "message": "Chào mừng đến với Backend trợ lý ảo Bibo dành cho trẻ em 6-10 tuổi!",
        "chat_endpoint": "POST /chat",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", response_model=HealthResponse, tags=["Hệ thống"])
async def health_check(
    service: BiboAssistantService = Depends(get_bibo_service),
) -> HealthResponse:
    """Kiểm tra tình trạng hoạt động và cấu hình model hiện tại."""
    return HealthResponse(
        status="ok",
        assistant="Bibo",
        model=service.model_name,
        api_key_configured=service.is_configured,
    )


# ==============================================================================
# /location — Dò vị trí QUA BACKEND để chống spam ipapi.co (HTTP 429)
# ==============================================================================
# Quy tắc:
#   - ipapi.co được gọi QUA BACKEND với IP của client (X-Forwarded-For /
#     request.client), cache theo IP với TTL 6 giờ -> tối đa 1 lần/IP/6h.
#   - Tôn trọng HTTP 429: đọc Retry-After, bật "đèn đỏ" toàn cục trong khoảng
#     thời gian đó -> KHÔNG retry liên tục.
#   - Timeout ngắn 2.5s; lỗi định vị KHÔNG BAO GIỜ làm hỏng chat/TTS.
#   - Không xác định được -> trả city=None + default_city="Hà Nội" ghi rõ là
#     địa điểm MẶC ĐỊNH, không ngụ ý đó là vị trí thật của bé.

_LOCATION_CACHE_TTL_SECONDS = 6 * 3600  # cache theo IP trong 6 giờ
_location_cache: dict[str, tuple[float, dict]] = {}
_ipapi_blocked_until = 0.0  # time.time() mốc hết "đèn đỏ" 429


class LocationResponse(BaseModel):
    """Kết quả dò vị trí cho gợi ý thời tiết."""

    city: Optional[str] = Field(
        default=None, description="Tỉnh/thành dò được, None nếu không xác định."
    )
    default_city: str = Field(
        default="Hà Nội",
        description="Địa điểm MẶC ĐỊNH khi không dò được (ghi rõ, không ngụ ý là vị trí thật).",
    )
    source: str = Field(
        default="default",
        description="Nguồn vị trí: 'ipapi' | 'cache' | 'default' (không dò được).",
    )


@app.get("/location", response_model=LocationResponse, tags=["Tiện ích"])
async def detect_location(request: Request) -> LocationResponse:
    """Dò tỉnh/thành của bé qua ipapi.co — tối đa 1 lần/IP/6 giờ, tôn trọng 429."""
    global _ipapi_blocked_until

    # IP client: ưu tiên X-Forwarded-For (khi chạy sau proxy), fallback socket
    forwarded = request.headers.get("x-forwarded-for", "")
    client_ip = forwarded.split(",")[0].strip() or (request.client.host if request.client else "")
    if not client_ip or client_ip in ("127.0.0.1", "::1", "localhost"):
        # IP nội bộ không dò được vị trí -> trả mặc định, KHÔNG gọi ipapi
        return LocationResponse(city=None, source="default")

    # Cache theo IP — mỗi IP chỉ gọi ipapi tối đa 1 lần mỗi 6 giờ
    cached = _location_cache.get(client_ip)
    if cached and time.time() - cached[0] < _LOCATION_CACHE_TTL_SECONDS:
        return LocationResponse(city=cached[1].get("city"), source="cache")

    # Tôn trọng HTTP 429 / Retry-After: đang "đèn đỏ" thì không gọi nữa
    if time.time() < _ipapi_blocked_until:
        return LocationResponse(city=None, source="default")

    try:
        response = httpx.get(f"https://ipapi.co/json/{client_ip}/", timeout=2.5)
        if response.status_code == 429:
            # Đọc Retry-After (giây); mặc định chặn 10 phút nếu header thiếu
            retry_after = int(response.headers.get("Retry-After", "600"))
            _ipapi_blocked_until = time.time() + retry_after
            logger.warning("ipapi.co trả 429 — tạm ngừng gọi %d giây.", retry_after)
            print(f"DEBUG ERROR ipapi 429: Retry-After={retry_after}s")
            return LocationResponse(city=None, source="default")
        response.raise_for_status()
        data = response.json()
        city = data.get("city") or data.get("region")
        if isinstance(city, str) and city.strip():
            _location_cache[client_ip] = (time.time(), {"city": city.strip()})
            return LocationResponse(city=city.strip(), source="ipapi")
    except Exception as exc:
        logger.warning("Dò vị trí qua ipapi thất bại: %r", exc)
        print(f"DEBUG ERROR /location: {exc!r}")
    return LocationResponse(city=None, source="default")


class TtsRetryRequest(BaseModel):
    """Yêu cầu thử lại TTS (nút "Thử lại" khi Anh Bibo chưa sẵn sàng)."""

    text: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH * 4)
    voice: str = Field(default=TTS_VOICE)


@app.post("/tts", tags=["Giọng nói"])
async def retry_tts(payload: TtsRetryRequest) -> dict:
    """Tổng hợp lại giọng nói cho một câu (nút "Thử lại" ở Frontend).

    Cache theo (provider + voice + văn bản chuẩn hóa) nên câu đã tổng hợp
    thành công trước đó được trả về TỨC THÌ mà không gọi lại provider.
    """
    tts_voice = payload.voice if payload.voice in TTS_AVAILABLE_VOICES else TTS_VOICE
    result = await text_to_speech(payload.text, voice=tts_voice)
    return {
        "audio_base64": result["audio_base64"],
        "audio_mime": result["audio_mime"],
        "tts_words": result["words"],
        "client_fallback": result["client_fallback"],
        "voice": result["voice"],
        "tts": result["tts"],
    }


@app.post("/chat", response_model=ChatResponse, tags=["Trò chuyện"])
async def chat_with_bibo(
    payload: ChatRequest,
    service: BiboAssistantService = Depends(get_bibo_service),
) -> ChatResponse:
    """Nhận câu hỏi tiếng Việt của trẻ em và trả về câu trả lời an toàn từ Bibo.

    Bibo có thể tự động gọi các công cụ:
    - `calculate_math`: Tính toán biểu thức toán học.
    - `get_current_time`: Xem ngày và giờ hiện tại.
    - `search_vietnamese_wikipedia`: Tra cứu kiến thức trên Wikipedia tiếng Việt.
    """
    # Bắt đầu bấm giờ toàn bộ request để đo hiệu năng (profiling)
    request_start = time.perf_counter()

    try:
        result = await service.chat(
            message=payload.message,
            session_id=payload.session_id,
        )
    except BiboServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # Thời gian Gemini xử lý (bao gồm cả thời gian chạy các công cụ Function Calling)
    gemini_seconds = time.perf_counter() - request_start

    # Tổng hợp giọng nói theo chuỗi fallback 3 lớp (edge-tts -> Gemini TTS -> gTTS nữ).
    # Truyện dài được tách câu tổng hợp song song; mọi lớp đều lỗi mới trả về None.
    tts_voice = payload.voice if payload.voice in TTS_AVAILABLE_VOICES else TTS_VOICE
    tts_start = time.perf_counter()
    tts_result = await text_to_speech(result.reply, voice=tts_voice)
    audio_base64 = tts_result["audio_base64"]
    tts_words = tts_result["words"]
    client_fallback = tts_result.get("client_fallback", audio_base64 is None)
    tts_seconds = time.perf_counter() - tts_start

    total_seconds = time.perf_counter() - request_start

    # In log đo hiệu năng ra terminal Backend để dễ dàng xác định bottleneck
    logger.info(
        "⏱️  /chat | Gemini (gồm tools): %.2fs | TTS: %.2fs | Tổng: %.2fs | tools=%s | audio=%s",
        gemini_seconds,
        tts_seconds,
        total_seconds,
        ", ".join(result.tools_used) if result.tools_used else "không",
        "có" if audio_base64 else "không",
    )

    # Nhận diện chế độ nội dung (truyện/bài hát) để Frontend bật nhạc nền & thẻ YouTube
    content_mode = detect_content_mode(payload.message)
    # Structured media: video_id CHỈ khi đã xác minh embeddable (YouTube Data API);
    # bài không có trong catalog -> chỉ trả search_url, KHÔNG phát bài khác thay thế
    media = (
        resolve_song_media(content_mode["song_query"], result.reply)
        if content_mode["mode"] == "song"
        else None
    )

    return ChatResponse(
        reply=result.reply,
        audio_base64=audio_base64,
        session_id=result.session_id,
        blocked=result.blocked,
        tools_used=result.tools_used,
        mode=content_mode["mode"],
        song_query=content_mode["song_query"],
        bgm_mood=content_mode["bgm_mood"],
        tts_words=tts_words,
        client_fallback=client_fallback,
        voice=tts_voice,
        tts=tts_result.get("tts"),
        media=media,
    )


@app.delete("/chat/{session_id}", tags=["Trò chuyện"])
async def reset_chat_session(
    session_id: str,
    service: BiboAssistantService = Depends(get_bibo_service),
) -> dict[str, str | bool]:
    """Xóa lịch sử hội thoại của một phiên trò chuyện để bắt đầu lại từ đầu."""
    removed = service.reset_session(session_id)
    return {
        "session_id": session_id,
        "reset": removed,
        "message": (
            "Đã làm mới cuộc trò chuyện với Bibo."
            if removed
            else "Không tìm thấy phiên trò chuyện cần xóa."
        ),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
