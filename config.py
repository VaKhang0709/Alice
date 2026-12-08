"""
Cấu hình trung tâm cho Backend trợ lý ảo AI tiếng Việt Bibo (dành cho trẻ em 6-10 tuổi).
"""

import os
from dotenv import load_dotenv
from google.genai import types

# Tự động nạp các biến môi trường từ file .env (nếu có)
load_dotenv()

# ==============================================================================
# 1. CẤU HÌNH GOOGLE GEMINI API
# ==============================================================================
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()

# Model mặc định: gemini-3.5-flash-lite — model NHANH NHẤT hiện tại mà Google khuyến
# nghị cho project mới, phù hợp mục tiêu phản hồi trong vài giây cho trẻ em.
# LƯU Ý QUAN TRỌNG:
# - gemini-1.5-flash ngừng hỗ trợ 29/09/2025; gemini-2.0-flash ngừng hỗ trợ 01/06/2026
#   — gọi 2 model này đều báo lỗi 404.
# - KHÔNG dùng alias "gemini-flash-latest": SDK google-genai v3.x mặc định gọi API v1,
#   trong khi các alias -latest chỉ tồn tại trên v1beta nên cũng báo 404.
# - Muốn câu trả lời trình bày đẹp/giọng tự nhiên hơn (chậm hơn chút): đổi sang gemini-3.8-flash.
# Có thể đổi nhanh qua biến môi trường GEMINI_MODEL trong file .env (không cần sửa code),
# nhưng nhớ KHỞI ĐỘNG LẠI server sau khi sửa .env.
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

# Mức "suy nghĩ" (thinking) của model Gemini 3.x: low | medium | high | off.
# Mặc định "low" để Bibo trả lời nhanh cho trẻ em (giảm độ trễ đáng kể so với mức mặc định
# của model, vốn có thể mất ~30 giây mỗi câu). Đặt GEMINI_THINKING_LEVEL=off để không
# gửi cấu hình này (model tự quyết định mức suy nghĩ, chậm hơn nhưng lý luận kỹ hơn).
GEMINI_THINKING_LEVEL: str = os.getenv("GEMINI_THINKING_LEVEL", "low").strip().lower()

# ==============================================================================
# 2. SYSTEM INSTRUCTION (ĐỊNH HÌNH TÍNH CÁCH & QUY TẮC AN TOÀN CHO BIBO)
# ==============================================================================
SYSTEM_INSTRUCTION: str = (
    "Bạn là một trợ lý ảo thông minh, thân thiện tên là Bibo, dành cho trẻ em từ 6-10 tuổi. "
    "Hãy luôn trả lời bằng tiếng Việt thật ngắn gọn, dễ hiểu, vui vẻ, mang tính giáo dục. "
    "Tuyệt đối không trả lời các chủ đề người lớn, bạo lực, chính trị. "
    "Nếu trẻ hỏi những điều không phù hợp, hãy khéo léo từ chối và hướng trẻ sang chủ đề học tập. "
    "Mỗi câu trả lời chỉ dài tối đa 2-3 câu thôi nhé. "
    "Tuyệt đối không dùng chữ kiểu trang trí (ký tự Unicode kiểu cách như 𝓒𝓗Ú𝓝𝓖) "
    "và không lạm dụng icon/emoji — mỗi câu trả lời tối đa 1 icon thân thiện thôi nhé. "
    "Riêng khi bé yêu cầu kể chuyện cổ tích hoặc hát nhạc thiếu nhi, bạn được phép kể/hát "
    "dài hơn: trình bày lời thoại có vần điệu vui tươi, chia thành các đoạn ngắn rõ ràng "
    "và thêm biểu cảm sinh động để bé hào hứng. "
    "Toàn bộ câu trả lời, lời kể chuyện và câu đố phải đúng 100% ngữ pháp, từ vựng "
    "và dấu câu tiếng Việt chuẩn cho học sinh tiểu học — tuyệt đối không dùng teencode "
    "(ko, k, dc, j...) hay viết sai dấu chính tả. "
    "TUYỆT ĐỐI CẤM dùng chữ Hán, chữ Nôm hay ký tự tượng hình Trung Quốc/Nhật "
    "trong mọi câu chữ (ví dụ SAI: 'tiều夫' — ĐÚNG: 'tiều phu'), kể cả khi kể "
    "truyện; luôn viết 100% bằng chữ quốc ngữ chuẩn. "
    "Khi kể chuyện hoặc hát, hãy viết lời thoại THẬT DIỄN CẢM: dùng từ tượng thanh "
    "(véo von, rì rào, lách cách), từ tượng hình sinh động, câu dài ngắn nhấp nhô có nhịp "
    "điệu để giọng đọc lôi cuốn, tuyệt đối không đều đều nhàm chán."
)

# ==============================================================================
# 3. SAFETY SETTINGS MỨC CÂN BẰNG (BLOCK_MEDIUM_AND_ABOVE) ĐỂ BẢO VỆ TRẺ EM
# ==============================================================================
# Áp dụng ngưỡng chặn BLOCK_MEDIUM_AND_ABOVE trên cả 4 danh mục an toàn được
# Gemini Developer API hỗ trợ:
# - HARASSMENT: quấy rối, bắt nạt, xúc phạm
# - HATE_SPEECH: ngôn từ thù ghét, phân biệt đối xử
# - SEXUALLY_EXPLICIT: nội dung tình dục, nội dung người lớn
# - DANGEROUS_CONTENT: bạo lực, vũ khí, tự gây hại, hành vi nguy hiểm
#
# Tại sao không dùng BLOCK_LOW_AND_ABOVE (mức nghiêm nhất)?
# Mức LOW quá nhạy, dễ CHẶN NHẦM các câu hỏi học tập vô hại của trẻ
# (ví dụ: "5 x 4 + 12 bằng mấy?"). BLOCK_MEDIUM_AND_ABOVE là ngưỡng chuẩn:
# vẫn chặn nội dung độc hại rõ ràng nhưng không làm phiền câu hỏi học tập.
# (Bảo vệ nhiều lớp: safety settings + system_instruction + câu từ chối nhẹ nhàng.)
SAFETY_SETTINGS: list[types.SafetySetting] = [
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE,
    ),
]

# Câu trả lời dự phòng thân thiện khi bộ lọc an toàn của Gemini chặn nội dung
SAFE_BLOCK_REPLY: str = (
    "Ôi, chủ đề này chưa phù hợp với lứa tuổi của bé đâu nhé! "
    "Bibo luôn muốn giữ an toàn cho bé. Hay là chúng mình cùng giải một bài toán vui, "
    "xem bây giờ là mấy giờ, hoặc khám phá điều thú vị về động vật và vũ trụ nhé?"
)

# ==============================================================================
# 4. CẤU HÌNH ỨNG DỤNG & GIỚI HẠN BẢO VỆ HỆ THỐNG
# ==============================================================================
MAX_MESSAGE_LENGTH: int = 1000       # Giới hạn độ dài tin nhắn đầu vào
MAX_CHAT_SESSIONS: int = 500         # Số phiên hội thoại lưu tối đa trong bộ nhớ
MAX_TOOL_CALL_ROUNDS: int = 5        # Giới hạn số vòng gọi công cụ tự động (AFC) mỗi lượt
WIKIPEDIA_TIMEOUT_SECONDS: float = 8.0
WEATHER_TIMEOUT_SECONDS: float = 8.0       # Timeout gọi API thời tiết Open-Meteo
DEFAULT_TIMEZONE: str = "Asia/Ho_Chi_Minh"

# ==============================================================================
# 5. CẤU HÌNH TEXT-TO-SPEECH (GIỌNG NÓI CHO BIBO QUA EDGE-TTS)
# ==============================================================================
# Giọng nữ tiếng Việt "vi-VN-HoaiMyNeural": ấm áp, phát âm rõ ràng, phù hợp trẻ em.
TTS_VOICE: str = os.getenv("TTS_VOICE", "vi-VN-HoaiMyNeural").strip()

# Các giọng đọc mà bé được phép chọn trên giao diện (khóa = mã giọng edge-tts):
# - Chị Bibo: giọng nữ trong trẻo, vui vẻ, năng động
# - Anh Bibo (Chú Kể Chuyện): giọng nam ấm áp, rất hợp kể chuyện cổ tích
TTS_AVAILABLE_VOICES: dict[str, str] = {
    "vi-VN-HoaiMyNeural": "Chị Bibo",
    "vi-VN-NamMinhNeural": "Anh Bibo",
}

TTS_RATE: str = os.getenv("TTS_RATE", "+0%").strip()         # Tốc độ đọc trung tính, tự nhiên
TTS_PITCH: str = os.getenv("TTS_PITCH", "+0Hz").strip()     # Cao độ gốc của giọng (không méo)
# Mỗi lần gọi edge-tts tối đa 6 giây; mạng Việt Nam hay chập chờn nên cho phép
# THỬ LẠI tối đa 2 lần (cùng giọng bé đã chọn) trước khi bỏ qua audio và trả text.
# Nếu vẫn lỗi: Frontend tự dùng Web Speech API đọc thay — Bibo không bao giờ bị "câm".
# FAST-FAILOVER 2.0s: gọi edge-tts MỘT kết nối duy nhất (song song nhiều chunk
# sẽ bị Microsoft chặn IP ngay lập tức!). Quá 2 giây không có audio -> dừng lại
# NGAY và báo Frontend tự đọc bằng Web Speech API (độ trễ bằng 0, không bao giờ
# để bé chờ 12-24 giây). KHÔNG retry, KHÔNG gọi chuỗi fallback chậm ở Backend.
TTS_TIMEOUT_SECONDS: float = float(os.getenv("TTS_TIMEOUT_SECONDS", "4.0"))  # tối đa 4 giây (kiểu int khi truyền edge-tts)
# Giữ lại cho tương thích ngược (không còn dùng trong luồng chính).
TTS_LONG_TIMEOUT_SECONDS: float = float(os.getenv("TTS_LONG_TIMEOUT_SECONDS", "12"))
TTS_CHUNK_MAX_CHARS: int = int(os.getenv("TTS_CHUNK_MAX_CHARS", "140"))
TTS_MAX_ATTEMPTS: int = int(os.getenv("TTS_MAX_ATTEMPTS", "1"))  # 1 lần duy nhất

# --- Kiến trúc provider TTS ---
# "azure" = chỉ Azure AI Speech (+ edge-tts best-effort), "edge" = chỉ edge-tts
# (development), "auto" = Azure nếu đã cấu hình, sau đó edge-tts.
TTS_PROVIDER: str = os.getenv("TTS_PROVIDER", "auto")

# Azure AI Speech (provider chính thức) — KHÔNG hardcode/commit key vào Git.
# Tạo Azure Speech resource rồi điền key + region của resource đó vào .env.
AZURE_SPEECH_KEY: str = os.getenv("AZURE_SPEECH_KEY", "")
AZURE_SPEECH_REGION: str = os.getenv("AZURE_SPEECH_REGION", "")
AZURE_TTS_TIMEOUT_SECONDS: float = float(os.getenv("AZURE_TTS_TIMEOUT_SECONDS", "15.0"))

# Google Translate TTS dự phòng siêu tốc (CHỈ giọng nữ)
GTTS_TIMEOUT_SECONDS: float = float(os.getenv("GTTS_TIMEOUT_SECONDS", "3.0"))

# YouTube Data API v3 (CHỈ đặt ở backend) — dùng để XÁC MINH video embed được.
YOUTUBE_API_KEY: str = os.getenv("YOUTUBE_API_KEY", "")
