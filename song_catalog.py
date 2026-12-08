"""
Catalog bài hát thiếu nhi + xác minh video YouTube cho Bibo.

NGUYÊN TẮC TUYỆT ĐỐI:
  - KHÔNG bịa hoặc đoán YouTube video ID. Mọi ID trong catalog đều là
    ỨNG VIÊN CHƯA XÁC MINH (verified=False) — backend chỉ trả `video_id`
    cho Frontend khi video đã qua kiểm tra (xem verify_video_embeddable).
  - KHÔNG suy ra video từ một hai câu lời hát rồi gắn vào bài khác:
    từ khóa lời bài hát chỉ dùng để NHẬN DIỆN bài hát trong catalog
    (chọn đúng `song_id`/tiêu đề), tuyệt đối không dùng để gán video.
  - Khi bé yêu cầu bài không có trong catalog -> trả `search_url` để tự tìm
    trên YouTube, KHÔNG phát một bài khác thay thế.

Cách xác minh (2 tầng):
  1. Có YOUTUBE_API_KEY (chỉ đặt ở backend, KHÔNG bao giờ dùng VITE_*):
     - Nếu bài có ứng viên video_id: gọi videos.list (part=status,contentDetails)
       kiểm tra privacyStatus=="public", status.embeddable==True, không bị
       regionRestriction chặn tại Việt Nam.
     - Nếu ứng viên hỏng/không có: gọi search.list (type=video,
       videoEmbeddable=true, safeSearch=strict, relevanceLanguage=vi,
       regionCode=VN) rồi kiểm tra lại bằng videos.list.
     - Kết quả xác minh được cache lâu dài theo video_id (không gọi API
       trong mỗi request chat — tốn quota và tăng độ trễ).
  2. Không có API key: mọi ứng viên giữ trạng thái chưa xác minh ->
     Frontend chỉ hiện nút "Tìm bài trên YouTube", không nhúng iframe đen.

Lưu ý: oEmbed chỉ kiểm tra metadata tồn tại ở mức nhất định, KHÔNG bảo chứng
100% video được phép embed — vì vậy không dùng oEmbed làm căn cứ xác minh.
"""

from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import quote_plus

import httpx

from config import YOUTUBE_API_KEY

logger = logging.getLogger(__name__)

# ==============================================================================
# CATALOG: video_id là ỨNG VIÊN CHƯA XÁC MINH (verified=False cho tới khi
# qua kiểm tra YouTube Data API). Không tự ý thêm ID đoán được vào đây.
# ==============================================================================

SONG_CATALOG: list[dict] = [
    {
        "song_id": "mot-con-vit",
        "title": "Một con vịt",
        "aliases": ["mot con vit", "con vit", "một con vịt"],
        "lyric_keywords": ["quặp quặp", "hai cái cánh", "hồ nước"],
        "video_id": "Wz4Y_bN3U3E",  # ứng viên CHƯA XÁC MINH
    },
    {
        "song_id": "ca-nha-thuong-nhau",
        "title": "Cả nhà thương nhau",
        "aliases": ["ca nha thuong nhau", "cả nhà thương nhau"],
        "lyric_keywords": ["ba thương con", "mẹ thương con"],
        "video_id": "TfLp3mH28E0",  # ứng viên CHƯA XÁC MINH
    },
    {
        "song_id": "chu-voi-con-o-ban-don",
        "title": "Chú voi con ở Bản Đôn",
        "aliases": ["chu voi con", "chú voi con", "bản đôn"],
        "lyric_keywords": ["bản đôn", "chưa có ngà"],
        "video_id": "kU7eT9G_p2c",  # ứng viên CHƯA XÁC MINH (log cũ báo unavailable)
    },
    {
        "song_id": "tap-dem",
        "title": "Tập đếm",
        "aliases": ["tap dem", "tập đếm"],
        "lyric_keywords": ["xòe bàn tay", "ngón tay"],
        "video_id": "iLOnZk_tI6M",  # ứng viên CHƯA XÁC MINH
    },
    {
        "song_id": "chau-len-ba",
        "title": "Cháu lên ba",
        "aliases": ["chau len ba", "cháu lên ba"],
        "lyric_keywords": ["cháu lên ba", "mùng một"],
        "video_id": "o4O4xZpW8I0",  # ứng viên CHƯA XÁC MINH
    },
    {
        "song_id": "bac-kim-thang",
        "title": "Bắc kim thang",
        "aliases": ["bac kim thang", "bắc kim thang"],
        "lyric_keywords": ["bắc kim thang", "cọng cà chua"],
        "video_id": "8RSoI12m1P4",  # ứng viên CHƯA XÁC MINH
    },
    {
        "song_id": "di-hoc-ve",
        "title": "Đi học về",
        "aliases": ["di hoc ve", "đi học về"],
        "lyric_keywords": ["đi học về", "chào cha mẹ"],
        "video_id": None,  # chưa có ứng viên nào — chỉ trả search_url
    },
    {
        "song_id": "bong-hong-tang-co",
        "title": "Bông hồng tặng cô",
        "aliases": ["bong hong tang co", "bông hồng tặng cô"],
        "lyric_keywords": ["bông hồng tặng cô"],
        "video_id": None,  # chưa có ứng viên nào — chỉ trả search_url
    },
]


def _strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt để so khớp tên bài hát dễ dàng."""
    import unicodedata

    decomposed = unicodedata.normalize("NFD", text)
    without_marks = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return without_marks.replace("đ", "d").replace("Đ", "D")


def _normalize(text: str) -> str:
    return " ".join(_strip_accents(text or "").lower().split())


def _find_song(query: Optional[str], reply_text: Optional[str]) -> Optional[dict]:
    """Nhận diện bài hát trong catalog.

    Lớp 1: khớp tên bài (song_query) với title/aliases.
    Lớp 2: khớp từ khóa ĐẶC TRƯNG trong lời bài hát Bibo vừa hát (reply_text)
           — chỉ để chọn đúng song_id, KHÔNG để gán video.
    """
    normalized_query = _normalize(query or "")
    if normalized_query:
        for song in SONG_CATALOG:
            candidates = [_normalize(song["title"])] + [
                _normalize(alias) for alias in song["aliases"]
            ]
            if any(
                normalized_query == cand
                or normalized_query in cand
                or cand in normalized_query
                for cand in candidates
                if cand
            ):
                return song

    lyrics = _normalize(reply_text or "")
    if lyrics:
        for song in SONG_CATALOG:
            if any(_normalize(kw) in lyrics for kw in song["lyric_keywords"]):
                return song
    return None


# ==============================================================================
# XÁC MINH VIDEO QUA YOUTUBE DATA API v3 (cache lâu dài theo video_id)
# ==============================================================================

_YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
_VERIFY_CACHE: dict[str, bool] = {}  # video_id -> embeddable hay không
_SEARCH_CACHE: dict[str, Optional[str]] = {}  # song_id -> video_id tìm được


def _is_vn_blocked(content_details: dict) -> bool:
    """True nếu video bị chặn tại Việt Nam bởi regionRestriction."""
    restriction = content_details.get("regionRestriction") or {}
    blocked = [c.upper() for c in restriction.get("blocked", [])]
    allowed = [c.upper() for c in restriction.get("allowed", [])]
    if "VN" in blocked:
        return True
    if allowed and "VN" not in allowed:
        return True
    return False


def verify_video_embeddable(video_id: str) -> bool:
    """Kiểm tra video có public + embeddable + không bị chặn VN (cache lâu dài).

    Chỉ gọi YouTube Data API khi có YOUTUBE_API_KEY ở backend; kết quả cache
    theo video_id nên KHÔNG tốn quota trong mỗi request chat.
    Không có key -> coi như chưa xác minh (False), không đoán.
    """
    if not YOUTUBE_API_KEY:
        return False
    if video_id in _VERIFY_CACHE:
        return _VERIFY_CACHE[video_id]

    ok = False
    try:
        response = httpx.get(
            f"{_YOUTUBE_API_BASE}/videos",
            params={
                "part": "status,contentDetails",
                "id": video_id,
                "key": YOUTUBE_API_KEY,
            },
            timeout=3.0,
        )
        response.raise_for_status()
        items = response.json().get("items") or []
        if items:
            status = items[0].get("status") or {}
            content_details = items[0].get("contentDetails") or {}
            ok = (
                status.get("privacyStatus") == "public"
                and status.get("embeddable") is True
                and status.get("uploadStatus") in ("processed", None)
                and not _is_vn_blocked(content_details)
            )
    except Exception as exc:
        logger.warning("YouTube videos.list xác minh %s lỗi: %r", video_id, exc)
        print(f"DEBUG ERROR YouTube verify: {exc!r}")
    _VERIFY_CACHE[video_id] = ok
    return ok


def search_verified_video(song: dict) -> Optional[str]:
    """Tìm video embeddable cho bài hát bằng search.list + kiểm tra videos.list.

    Chỉ chạy khi có YOUTUBE_API_KEY; kết quả cache theo song_id.
    """
    if not YOUTUBE_API_KEY:
        return None
    song_id = song["song_id"]
    if song_id in _SEARCH_CACHE:
        return _SEARCH_CACHE[song_id]

    found: Optional[str] = None
    try:
        response = httpx.get(
            f"{_YOUTUBE_API_BASE}/search",
            params={
                "part": "snippet",
                "q": f"{song['title']} nhạc thiếu nhi",
                "type": "video",
                "videoEmbeddable": "true",
                "safeSearch": "strict",
                "relevanceLanguage": "vi",
                "regionCode": "VN",
                "maxResults": 5,
                "key": YOUTUBE_API_KEY,
            },
            timeout=3.0,
        )
        response.raise_for_status()
        items = response.json().get("items") or []
        for item in items:
            candidate = (item.get("id") or {}).get("videoId")
            if candidate and verify_video_embeddable(candidate):
                found = candidate
                break
    except Exception as exc:
        logger.warning("YouTube search.list cho %s lỗi: %r", song_id, exc)
        print(f"DEBUG ERROR YouTube search: {exc!r}")
    _SEARCH_CACHE[song_id] = found
    return found


# ==============================================================================
# API CHÍNH: trả structured media cho endpoint /chat
# ==============================================================================


def resolve_song_media(
    song_query: Optional[str], reply_text: Optional[str] = None
) -> dict:
    """Trả structured media cho bài hát bé yêu cầu.

    Schema:
      {"type": "song", "song_id", "title", "video_id", "watch_url", "search_url"}

    - `video_id` CHỈ khác None khi video đã xác minh embeddable (YouTube Data
      API). Chưa xác minh -> video_id=None, Frontend hiện nút tìm trên YouTube.
    - Bài không có trong catalog -> title=song_query, video_id=None, chỉ có
      search_url — TUYỆT ĐỐI không phát một bài khác thay thế.
    """
    song = _find_song(song_query, reply_text)

    if song is None:
        title = (song_query or "").strip() or "Bài hát thiếu nhi"
        return {
            "type": "song",
            "song_id": None,
            "title": title,
            "video_id": None,
            "watch_url": None,
            "search_url": (
                "https://www.youtube.com/results?search_query="
                + quote_plus(f"{title} nhạc thiếu nhi")
            ),
        }

    video_id: Optional[str] = None
    candidate = song.get("video_id")
    if candidate and verify_video_embeddable(candidate):
        video_id = candidate
    elif video_id is None:
        # Ứng viên hỏng/không có -> tìm video khác ĐÃ XÁC MINH (nếu có API key)
        video_id = search_verified_video(song)

    return {
        "type": "song",
        "song_id": song["song_id"],
        "title": song["title"],
        "video_id": video_id,
        "watch_url": f"https://www.youtube.com/watch?v={video_id}" if video_id else None,
        "search_url": (
            "https://www.youtube.com/results?search_query="
            + quote_plus(f"{song['title']} nhạc thiếu nhi")
        ),
    }
