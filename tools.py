"""
Các hàm công cụ (Function Calling / Tools) tích hợp cho trợ lý ảo Bibo.

Google Gemini sẽ đọc tên hàm, kiểu dữ liệu tham số và docstring của từng hàm bên dưới
để tự động quyết định khi nào cần gọi công cụ nào nhằm trả lời chính xác cho trẻ em.
"""

from __future__ import annotations

import ast
import math
import operator
import unicodedata
from datetime import datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from config import DEFAULT_TIMEZONE, WEATHER_TIMEOUT_SECONDS, WIKIPEDIA_TIMEOUT_SECONDS

# ==============================================================================
# CÁC HẰNG SỐ PHỤC VỤ TÍNH TOÁN AN TOÀN (KHÔNG DÙNG eval() TRỰC TIẾP)
# ==============================================================================
_MAX_EXPRESSION_LENGTH = 200
_MAX_AST_NODES = 100
_MAX_EXPONENT = 100
_MAX_ABS_RESULT = 1e100

_BINARY_OPERATORS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPERATORS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_ALLOWED_MATH_FUNCTIONS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "round": round,
    "sqrt": math.sqrt,
    "pow": math.pow,
    "floor": math.floor,
    "ceil": math.ceil,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "min": min,
    "max": max,
}

_ALLOWED_MATH_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}

_VIETNAMESE_WEEKDAYS: dict[int, str] = {
    0: "Thứ Hai",
    1: "Thứ Ba",
    2: "Thứ Tư",
    3: "Thứ Năm",
    4: "Thứ Sáu",
    5: "Thứ Bảy",
    6: "Chủ Nhật",
}

_WIKIPEDIA_API_URL = "https://vi.wikipedia.org/w/api.php"
_WIKIPEDIA_HEADERS = {
    "User-Agent": "BiboKidsAssistant/1.0 (Vietnamese Educational AI Assistant)",
    "Accept": "application/json",
}


def _safe_eval_ast(node: ast.AST) -> float:
    """Đánh giá đệ quy cây cú pháp toán học AST một cách an toàn tuyệt đối."""
    if isinstance(node, ast.Expression):
        return _safe_eval_ast(node.body)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        raise ValueError("Chỉ chấp nhận giá trị số.")

    if isinstance(node, ast.Name):
        key = node.id.lower()
        if key in _ALLOWED_MATH_CONSTANTS:
            return _ALLOWED_MATH_CONSTANTS[key]
        raise ValueError(f"Không hỗ trợ hằng số hoặc biến '{node.id}'.")

    if isinstance(node, ast.UnaryOp):
        op_func = _UNARY_OPERATORS.get(type(node.op))
        if op_func is None:
            raise ValueError("Phép toán một ngôi không được hỗ trợ.")
        return op_func(_safe_eval_ast(node.operand))

    if isinstance(node, ast.BinOp):
        op_func = _BINARY_OPERATORS.get(type(node.op))
        if op_func is None:
            raise ValueError("Phép toán không được hỗ trợ.")
        left = _safe_eval_ast(node.left)
        right = _safe_eval_ast(node.right)

        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ZeroDivisionError("Không thể chia cho 0.")

        if isinstance(node.op, ast.Pow):
            # Chặn phép lũy thừa quá lớn gây treo CPU hoặc tràn bộ nhớ
            if abs(right) > _MAX_EXPONENT:
                raise OverflowError("Số mũ quá lớn.")
            if left == 0 and right < 0:
                raise ZeroDivisionError("Không thể chia cho 0.")
            if left < 0 and not float(right).is_integer():
                raise ValueError("Không hỗ trợ lũy thừa phân số của số âm.")

        result = op_func(left, right)
        if not math.isfinite(result) or abs(result) > _MAX_ABS_RESULT:
            raise OverflowError("Kết quả quá lớn.")
        return float(result)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.keywords:
            raise ValueError("Lời gọi hàm không hợp lệ.")
        func_name = node.func.id.lower()
        func = _ALLOWED_MATH_FUNCTIONS.get(func_name)
        if func is None:
            raise ValueError(f"Không hỗ trợ hàm '{node.func.id}'.")
        args = [_safe_eval_ast(arg) for arg in node.args]
        if func_name == "pow" and len(args) == 2 and abs(args[1]) > _MAX_EXPONENT:
            raise OverflowError("Số mũ quá lớn.")
        if func_name == "round" and len(args) == 2:
            result = round(args[0], int(args[1]))
        else:
            result = func(*args)
        if not math.isfinite(result) or abs(result) > _MAX_ABS_RESULT:
            raise OverflowError("Kết quả quá lớn.")
        return float(result)

    raise ValueError("Biểu thức chứa thành phần không được phép.")


def _format_number(value: float) -> str:
    """Định dạng số đẹp mắt cho trẻ em (bỏ phần .0 thừa nếu là số nguyên)."""
    if math.isclose(value, round(value), rel_tol=1e-12, abs_tol=1e-12):
        return str(int(round(value)))
    return f"{value:.6f}".rstrip("0").rstrip(".")


# ==============================================================================
# TOOL 1: TÍNH TOÁN TOÁN HỌC
# ==============================================================================
def calculate_math(expression: str) -> str:
    """Tính toán giá trị của một biểu thức toán học chính xác và an toàn.

    Sử dụng công cụ này khi bé hỏi các phép tính cộng, trừ, nhân, chia,
    lũy thừa, căn bậc hai hoặc bài toán số học.

    Args:
        expression: Biểu thức toán học cần tính, ví dụ '12 * 8 + 5',
            '(45 - 9) / 6', '2 ** 5', hoặc 'sqrt(144)'.

    Returns:
        Chuỗi tiếng Việt chứa kết quả phép tính hoặc thông báo lỗi thân thiện.
    """
    raw = (expression or "").strip()
    if not raw:
        return "Lỗi: Biểu thức toán học đang bị trống."
    if len(raw) > _MAX_EXPRESSION_LENGTH:
        return "Lỗi: Biểu thức toán học quá dài, hãy chia nhỏ phép tính nhé."

    # Chuẩn hóa các ký hiệu toán học phổ biến sang cú pháp Python
    normalized = (
        raw.replace("×", "*")
        .replace("÷", "/")
        .replace("−", "-")
        .replace("–", "-")
        .replace("^", "**")
    )

    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError:
        return f"Lỗi: Không thể hiểu biểu thức '{raw}'. Hãy kiểm tra lại phép tính nhé."

    if sum(1 for _ in ast.walk(tree)) > _MAX_AST_NODES:
        return "Lỗi: Biểu thức quá phức tạp, hãy chia thành từng bước nhỏ nhé."

    try:
        value = _safe_eval_ast(tree)
    except ZeroDivisionError:
        return "Lỗi: Trong toán học không thể chia cho số 0 được đâu nhé!"
    except OverflowError:
        return "Lỗi: Kết quả của phép tính này quá lớn để hiển thị."
    except ValueError as exc:
        return f"Lỗi: Không thể tính '{raw}' ({exc})."

    formatted = _format_number(value)
    return f"Kết quả của {raw} là {formatted}."


# ==============================================================================
# TOOL 2: LẤY THỜI GIAN HIỆN TẠI
# ==============================================================================
def _vietnamese_period_of_day(hour: int) -> str:
    """Xác định buổi trong ngày theo thói quen tiếng Việt."""
    if 5 <= hour < 11:
        return "buổi sáng"
    if 11 <= hour < 13:
        return "buổi trưa"
    if 13 <= hour < 18:
        return "buổi chiều"
    if 18 <= hour < 22:
        return "buổi tối"
    return "đêm khuya"


def get_current_time(timezone_name: str = DEFAULT_TIMEZONE) -> str:
    """Lấy ngày, thứ và giờ hiện tại theo múi giờ chỉ định (mặc định giờ Việt Nam).

    Sử dụng công cụ này khi bé hỏi bây giờ là mấy giờ, hôm nay là thứ mấy,
    ngày tháng năm hiện tại hoặc giờ ở một quốc gia/thành phố khác.

    Args:
        timezone_name: Tên múi giờ chuẩn IANA, mặc định là 'Asia/Ho_Chi_Minh'
            (giờ Việt Nam, UTC+7). Ví dụ khác: 'Asia/Tokyo', 'Europe/London'.

    Returns:
        Chuỗi tiếng Việt mô tả rõ giờ, phút, buổi, thứ và ngày/tháng/năm hiện tại.
    """
    tz_key = (timezone_name or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    fallback_note = ""
    try:
        tz = ZoneInfo(tz_key)
    except ZoneInfoNotFoundError:
        tz_key = DEFAULT_TIMEZONE
        tz = ZoneInfo(DEFAULT_TIMEZONE)
        fallback_note = (
            f" (Không nhận diện được múi giờ '{timezone_name}', "
            f"đã chuyển sang giờ Việt Nam {DEFAULT_TIMEZONE}.)"
        )

    now = datetime.now(tz)
    weekday = _VIETNAMESE_WEEKDAYS[now.weekday()]
    period = _vietnamese_period_of_day(now.hour)
    utc_offset = now.strftime("%z")
    utc_label = f"UTC{utc_offset[:3]}:{utc_offset[3:]}" if len(utc_offset) == 5 else "UTC"

    return (
        f"Hiện tại theo múi giờ {tz_key} ({utc_label}) là "
        f"{now.hour} giờ {now.minute:02d} phút {now.second:02d} giây ({period}), "
        f"{weekday}, ngày {now.day:02d}/{now.month:02d}/{now.year}."
        f"{fallback_note}"
    )


# ==============================================================================
# TOOL 3: TÌM KIẾM THÔNG TIN TRÊN WIKIPEDIA TIẾNG VIỆT
# ==============================================================================
def search_vietnamese_wikipedia(query: str, sentences: int = 3) -> str:
    """Tìm kiếm và tóm tắt kiến thức phổ thông từ Wikipedia tiếng Việt.

    Sử dụng công cụ này khi bé hỏi kiến thức về khoa học, động vật, thực vật,
    thiên văn, địa lý, lịch sử, danh nhân hoặc các hiện tượng tự nhiên.

    Args:
        query: Từ khóa hoặc chủ đề cần tìm bằng tiếng Việt, ví dụ 'Mặt Trời',
            'Khủng long', 'Vịnh Hạ Long', 'Vòng tuần hoàn của nước'.
        sentences: Số câu tóm tắt muốn lấy từ bài viết (từ 1 đến 5, mặc định 3).

    Returns:
        Chuỗi tiếng Việt gồm tiêu đề bài viết, đoạn tóm tắt ngắn và nguồn Wikipedia,
        hoặc thông báo khi không tìm thấy kết quả.
    """
    clean_query = (query or "").strip()
    if not clean_query:
        return "Không có từ khóa để tìm kiếm trên Wikipedia tiếng Việt."

    clamped_sentences = max(1, min(int(sentences), 5))

    try:
        with httpx.Client(
            headers=_WIKIPEDIA_HEADERS,
            timeout=WIKIPEDIA_TIMEOUT_SECONDS,
            follow_redirects=True,
        ) as client:
            # Bước 1: Tìm các bài viết phù hợp nhất trên Wikipedia tiếng Việt
            search_resp = client.get(
                _WIKIPEDIA_API_URL,
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": clean_query,
                    "srlimit": 3,
                    "utf8": 1,
                    "format": "json",
                },
            )
            search_resp.raise_for_status()
            search_results = search_resp.json().get("query", {}).get("search", [])

            if not search_results:
                return (
                    f"Không tìm thấy bài viết nào về '{clean_query}' "
                    "trên Wikipedia tiếng Việt."
                )

            # Bước 2: Lấy đoạn mở đầu dạng văn bản thuần từ bài viết phù hợp đầu tiên có nội dung
            for item in search_results:
                title = item.get("title", "").strip()
                if not title:
                    continue

                summary_resp = client.get(
                    _WIKIPEDIA_API_URL,
                    params={
                        "action": "query",
                        "prop": "extracts|info",
                        "inprop": "url",
                        "exintro": 1,
                        "explaintext": 1,
                        "exsentences": clamped_sentences,
                        "redirects": 1,
                        "titles": title,
                        "format": "json",
                    },
                )
                summary_resp.raise_for_status()
                pages = summary_resp.json().get("query", {}).get("pages", {})

                for page in pages.values():
                    extract = (page.get("extract") or "").strip()
                    if not extract:
                        continue
                    page_title = page.get("title", title)
                    page_url = page.get("fullurl", "")
                    # Giới hạn độ dài để giữ câu trả lời ngắn gọn, dễ hiểu với trẻ em
                    if len(extract) > 1200:
                        extract = extract[:1197].rstrip() + "..."
                    source_suffix = f"\nNguồn: {page_url}" if page_url else ""
                    return f"Chủ đề: {page_title}\nNội dung tóm tắt: {extract}{source_suffix}"

            return (
                f"Đã tìm thấy chủ đề liên quan đến '{clean_query}' nhưng chưa có "
                "đoạn tóm tắt phù hợp trên Wikipedia tiếng Việt."
            )

    except httpx.TimeoutException:
        return "Kết nối tới Wikipedia tiếng Việt đang hơi chậm, bé thử hỏi lại sau nhé."
    except httpx.HTTPError:
        return "Hiện chưa thể kết nối tới Wikipedia tiếng Việt để tra cứu."
    except Exception:
        return "Đã xảy ra lỗi nhỏ khi tra cứu Wikipedia tiếng Việt."


# ==============================================================================
# TOOL 4: TRA CỨU THỜI TIẾT (OPEN-METEO — MIỄN PHÍ, KHÔNG CẦN API KEY)
# ==============================================================================
_OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_OPEN_METEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

# Tọa độ sẵn có của các thành phố lớn ở Việt Nam: tên (đã bỏ dấu, viết thường)
# -> (vĩ độ, kinh độ, tên hiển thị đẹp)
_VIETNAM_CITY_COORDS: dict[str, tuple[float, float, str]] = {
    "ha noi": (21.03, 105.85, "Hà Nội"),
    "ho chi minh": (10.82, 106.63, "TP. Hồ Chí Minh"),
    "sai gon": (10.82, 106.63, "TP. Hồ Chí Minh"),
    "da nang": (16.05, 108.21, "Đà Nẵng"),
    "can tho": (10.03, 105.79, "Cần Thơ"),
    "hai phong": (20.86, 106.68, "Hải Phòng"),
    "hue": (16.46, 107.60, "Huế"),
    "nha trang": (12.24, 109.19, "Nha Trang"),
    "da lat": (11.94, 108.44, "Đà Lạt"),
    "vinh": (18.67, 105.69, "Vinh"),
    "quy nhon": (13.78, 109.22, "Quy Nhơn"),
    "vung tau": (10.35, 107.08, "Vũng Tàu"),
}

# Mã thời tiết WMO của Open-Meteo -> mô tả tiếng Việt dễ hiểu cho trẻ em
_WMO_VIETNAMESE: dict[int, str] = {
    0: "trời quang, nắng đẹp",
    1: "trời nắng nhẹ",
    2: "nắng và mây xen kẽ",
    3: "trời nhiều mây, hơi u ám",
    45: "có sương mù",
    48: "có sương mù lạnh",
    51: "mưa phùn nhẹ",
    53: "mưa phùn",
    55: "mưa phùn dày đặc",
    61: "mưa nhỏ",
    63: "mưa vừa",
    65: "mưa to",
    66: "mưa lạnh",
    67: "mưa lạnh rất to",
    71: "tuyết rơi nhẹ",
    73: "tuyết rơi vừa",
    75: "tuyết rơi dày",
    77: "hạt tuyết",
    80: "mưa rào nhẹ",
    81: "mưa rào",
    82: "mưa rào rất to",
    85: "tuyết rào nhẹ",
    86: "tuyết rào dày",
    95: "dông bão có sấm sét",
    96: "dông bão kèm mưa đá",
    99: "dông bão lớn kèm mưa đá",
}


def _strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt để so khớp tên thành phố linh hoạt (Hà Nội ~ ha noi)."""
    decomposed = unicodedata.normalize("NFD", text)
    without_marks = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    # Chữ đ/Đ là trường hợp đặc biệt không nằm trong nhóm dấu Mn
    return without_marks.replace("đ", "d").replace("Đ", "D")


def _weather_advice(temperature: float, weather_code: int) -> str:
    """Lời khuyên đáng yêu cho trẻ em dựa trên nhiệt độ và mã thời tiết."""
    if weather_code >= 95:
        return "Trời đang dông bão, bé ở yên trong nhà với ba mẹ nhé!"
    if 51 <= weather_code <= 86:
        return "Trời đang mưa, bé nhớ mang ô và mặc áo mưa khi ra ngoài nhé!"
    if weather_code in (45, 48):
        return "Ngoài trời có sương mù, bé đi chơi nhớ đi chậm và cẩn thận nhé!"
    if temperature >= 33:
        return "Trời nóng lắm, bé nhớ uống thật nhiều nước và đội mũ khi ra nắng nhé!"
    if temperature <= 18:
        return "Trời hơi lạnh, bé nhớ mặc áo ấm thật kỹ trước khi ra ngoài nhé!"
    if weather_code in (0, 1, 2):
        return "Trời đẹp lắm, bé có thể ra ngoài chơi và vận động thoải mái nhé!"
    return "Bé nhớ ăn uống đầy đủ và chơi đùa an toàn nhé!"


# Cache tọa độ geocode để không phải gọi API lặp lại cho cùng một địa danh
# (giảm độ trễ phản hồi xuống 1-2 giây như bé mong đợi)
_GEOCODE_CACHE: dict[str, tuple[float, float, str]] = {}


def get_current_weather(location: str = "Hà Nội") -> str:
    """Lấy thời tiết hiện tại (nhiệt độ, nắng/mưa/nhiều mây) tại một địa danh.

    Sử dụng công cụ này khi bé hỏi thời tiết hôm nay, trời nắng hay mưa,
    nhiệt độ nóng lạnh ở một thành phố hoặc địa danh nào đó.

    Args:
        location: Tên địa danh cần xem thời tiết, ví dụ 'Hà Nội', 'TP.HCM',
            'Đà Nẵng'. Mặc định là 'Hà Nội' nếu bé không nói rõ.

    Returns:
        Chuỗi tiếng Việt mô tả thời tiết hiện tại kèm lời khuyên thân thiện,
        hoặc thông báo lỗi nhẹ nhàng khi không tra cứu được.
    """
    raw_location = (location or "").strip() or "Hà Nội"
    lookup_key = _strip_accents(raw_location).lower()
    lookup_key = " ".join(lookup_key.split())  # gom khoảng trắng thừa

    # Gỡ các tiền tố hay gặp để khớp tên thành phố dễ hơn ("thành phố Hà Nội" -> "ha noi")
    for prefix in ("thanh pho ", "tinh ", "tp. ", "tp "):
        if lookup_key.startswith(prefix):
            lookup_key = lookup_key[len(prefix):].strip()
            break

    latitude: Optional[float] = None
    longitude: Optional[float] = None
    display_name: str = raw_location

    known_city = _VIETNAM_CITY_COORDS.get(lookup_key)
    if known_city is not None:
        latitude, longitude, display_name = known_city

    try:
        with httpx.Client(
            headers=_WIKIPEDIA_HEADERS,
            timeout=2.5,  # tối đa 2.5 giây mỗi request — không để bé chờ lâu
            follow_redirects=True,
        ) as client:
            # Nếu địa danh không có trong danh sách sẵn -> tra cache, rồi mới hỏi
            # geocoding của Open-Meteo
            if latitude is None:
                cached = _GEOCODE_CACHE.get(lookup_key)
                if cached is not None:
                    latitude, longitude, display_name = cached
                geo_resp = client.get(
                    _OPEN_METEO_GEOCODING_URL,
                    params={"name": raw_location, "count": 1, "language": "vi", "format": "json"},
                )
                geo_resp.raise_for_status()
                geo_results = geo_resp.json().get("results") or []
                if not geo_results:
                    known_list = ", ".join(
                        sorted({label for _, _, label in _VIETNAM_CITY_COORDS.values()})
                    )
                    return (
                        f"Bibo chưa tìm thấy địa danh '{raw_location}'. "
                        f"Bé thử hỏi một thành phố lớn hơn nhé, ví dụ: {known_list}."
                    )
                first = geo_results[0]
                latitude = float(first["latitude"])
                longitude = float(first["longitude"])
                display_name = first.get("name", raw_location)
                _GEOCODE_CACHE[lookup_key] = (latitude, longitude, display_name)

            # Gọi API dự báo thời tiết Open-Meteo (miễn phí, không cần API key)
            weather_resp = client.get(
                _OPEN_METEO_FORECAST_URL,
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                    "timezone": "auto",
                },
            )
            weather_resp.raise_for_status()
            current = weather_resp.json().get("current") or {}

        temperature = float(current.get("temperature_2m"))
        weather_code = int(current.get("weather_code", 0))
        humidity = int(current.get("relative_humidity_2m", 0))
        wind_speed = float(current.get("wind_speed_10m", 0.0))

        description = _WMO_VIETNAMESE.get(weather_code, "thời tiết đang thay đổi")
        advice = _weather_advice(temperature, weather_code)

        return (
            f"Thời tiết tại {display_name} lúc này: {description}, "
            f"nhiệt độ khoảng {temperature:.0f} độ C, độ ẩm {humidity}%, "
            f"gió {wind_speed:.0f} km/h. {advice}"
        )
    except httpx.TimeoutException:
        return "Kết nối tới trạm thời tiết đang hơi chậm, bé thử hỏi lại sau nhé."
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return "Hiện chưa thể xem thời tiết được, bé thử hỏi lại sau một chút nhé."
    except Exception:
        return "Đã xảy ra lỗi nhỏ khi xem thời tiết, bé hỏi lại giúp Bibo nhé."


# Danh sách tất cả các công cụ (Function Calling) cấp cho Gemini
BIBO_TOOLS = [
    calculate_math,
    get_current_time,
    search_vietnamese_wikipedia,
    get_current_weather,
]
