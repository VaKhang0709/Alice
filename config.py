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

# Model mặc định: gemini-3.8-flash (model Flash ổn định mới nhất, hỗ trợ Function Calling).
# LƯU Ý QUAN TRỌNG:
# - Yêu cầu ban đầu dùng gemini-1.5-flash, nhưng Google đã ngừng hỗ trợ model này từ 29/09/2025.
# - KHÔNG dùng alias "gemini-flash-latest": SDK google-genai v3.x mặc định gọi API v1,
#   trong khi các alias -latest chỉ tồn tại trên v1beta nên sẽ báo lỗi 404.
# - Nếu gemini-3.8-flash báo 503 (quá tải trên gói miễn phí), hãy đổi sang gemini-3.5-flash-lite.
# Có thể đổi nhanh qua biến môi trường GEMINI_MODEL trong file .env (không cần sửa code),
# nhưng nhớ KHỞI ĐỘNG LẠI server sau khi sửa .env.
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()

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
    "Nếu trẻ hỏi những điều không phù hợp, hãy khéo léo từ chối và hướng trẻ sang chủ đề học tập."
)

# ==============================================================================
# 3. SAFETY SETTINGS Ở MỨC CAO NHẤT (BLOCK_LOW_AND_ABOVE) ĐỂ BẢO VỆ TRẺ EM
# ==============================================================================
# Áp dụng ngưỡng chặn nghiêm ngặt nhất (BLOCK_LOW_AND_ABOVE) trên cả 4 danh mục
# an toàn được Gemini Developer API hỗ trợ:
# - HARASSMENT: quấy rối, bắt nạt, xúc phạm
# - HATE_SPEECH: ngôn từ thù ghét, phân biệt đối xử
# - SEXUALLY_EXPLICIT: nội dung tình dục, nội dung người lớn
# - DANGEROUS_CONTENT: bạo lực, vũ khí, tự gây hại, hành vi nguy hiểm
SAFETY_SETTINGS: list[types.SafetySetting] = [
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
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
DEFAULT_TIMEZONE: str = "Asia/Ho_Chi_Minh"

# ==============================================================================
# 5. CẤU HÌNH TEXT-TO-SPEECH (GIỌNG NÓI CHO BIBO QUA EDGE-TTS)
# ==============================================================================
# Giọng nữ tiếng Việt "vi-VN-HoaiMyNeural": ấm áp, phát âm rõ ràng, phù hợp trẻ em.
# Một số giọng tiếng Việt khác có thể thử: vi-VN-NamMinhNeural (nam).
TTS_VOICE: str = os.getenv("TTS_VOICE", "vi-VN-HoaiMyNeural").strip()
# Giọng dự phòng tự động dùng khi giọng chính bị dịch vụ Microsoft từ chối/quá tải
TTS_FALLBACK_VOICE: str = os.getenv("TTS_FALLBACK_VOICE", "vi-VN-NamMinhNeural").strip()
TTS_RATE: str = os.getenv("TTS_RATE", "+0%").strip()        # Tốc độ đọc (ví dụ: +10%, -5%)
TTS_PITCH: str = os.getenv("TTS_PITCH", "+5Hz").strip()     # Cao độ hơi cao cho giọng trẻ trung
TTS_TIMEOUT_SECONDS: float = float(os.getenv("TTS_TIMEOUT_SECONDS", "20"))
