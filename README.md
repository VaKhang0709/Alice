# Bibo — Backend Trợ Lý Ảo AI Tiếng Việt Cho Trẻ Em (6–10 Tuổi)

Backend viết bằng **Python + FastAPI + Google Gemini API (`google-genai`)** xây dựng trợ lý ảo **Bibo** an toàn, vui vẻ, giàu tính giáo dục cho trẻ em Việt Nam từ 6 đến 10 tuổi.

## Tính năng chính

1. **Endpoint `POST /chat`**: Nhận văn bản tiếng Việt (kèm `session_id` tùy chọn để giữ ngữ cảnh hội thoại nhiều lượt) và trả về câu trả lời thân thiện từ Bibo.
2. **Bảo vệ trẻ em tối đa (`BLOCK_LOW_AND_ABOVE`)**: Cấu hình `safety_settings` ở ngưỡng chặn cao nhất trên cả 4 danh mục an toàn (`HARASSMENT`, `HATE_SPEECH`, `SEXUALLY_EXPLICIT`, `DANGEROUS_CONTENT`), kèm phản hồi dự phòng nhẹ nhàng khi nội dung bị chặn.
3. **Tính cách giáo dục (`system_instruction`)**: Định hình trợ lý ảo **Bibo** trả lời ngắn gọn, dễ hiểu, vui vẻ, tuyệt đối tránh chủ đề người lớn, bạo lực, chính trị và khéo léo hướng bé sang học tập.
4. **Function Calling (Tools) tự động** với 3 hàm:
   - `calculate_math`: Tính toán biểu thức toán học an toàn bằng cây cú pháp AST (không dùng `eval()`).
   - `get_current_time`: Lấy thứ, ngày/tháng/năm và giờ hiện tại theo giờ Việt Nam (`Asia/Ho_Chi_Minh`) hoặc múi giờ khác.
   - `search_vietnamese_wikipedia`: Tra cứu và tóm tắt kiến thức từ Wikipedia tiếng Việt (`vi.wikipedia.org`).

## Cấu trúc thư mục

```text
.
├── main.py              # Khởi tạo FastAPI và các endpoint (/, /health, /chat)
├── config.py            # Biến môi trường, system_instruction, safety_settings
├── tools.py             # 3 hàm Function Calling (toán học, thời gian, Wikipedia)
├── gemini_service.py    # Kết nối Google Gemini API, quản lý session & bộ lọc an toàn
├── requirements.txt     # Danh sách thư viện Python cần cài đặt
├── .env.example         # File mẫu biến môi trường
├── pytest.ini           # Cấu hình kiểm thử pytest
└── tests/
    └── test_app.py      # Bộ test tự động cho tools, safety settings và /chat
```

## Hướng dẫn cài đặt & chạy

### 1. Tạo môi trường ảo Python (khuyến nghị Python 3.10+)

```bash
python3 -m venv .venv

# Trên Linux / macOS:
source .venv/bin/activate

# Trên Windows (PowerShell):
# .venv\Scripts\Activate.ps1
```

### 2. Cài đặt thư viện

```bash
pip install -r requirements.txt
```

### 3. Cấu hình API Key

Lấy Gemini API Key tại [Google AI Studio](https://aistudio.google.com/apikey), sau đó tạo file `.env` từ `.env.example`:

```bash
cp .env.example .env
```

Mở file `.env` và điền khóa của bạn:

```env
GEMINI_API_KEY=your_actual_gemini_api_key
GEMINI_MODEL=gemini-3.8-flash
```

> **Lưu ý quan trọng về model Gemini (cập nhật 11/2026):**
> Yêu cầu ban đầu của dự án là `gemini-1.5-flash`, nhưng Google đã chính thức ngừng hỗ trợ model này trên Gemini API từ ngày **29/09/2025** (gọi sẽ báo lỗi `404`). Ngoài ra, **đừng dùng alias `gemini-flash-latest`**: SDK `google-genai` v3.x mặc định gọi API `v1`, trong khi các alias `-latest` chỉ tồn tại trên `v1beta` nên cũng báo `404`.
>
> Hãy dùng tên model ổn định cụ thể: **`gemini-3.8-flash`** (khuyên dùng) hoặc **`gemini-3.5-flash-lite`** (dự phòng khi 3.8 báo `503` quá tải trên gói miễn phí). Sau khi đổi `GEMINI_MODEL` trong `.env`, nhớ **khởi động lại server**.
>
> **Về tốc độ phản hồi:** `gemini-3.8-flash` mặc định "suy nghĩ" (thinking) sâu nên có thể mất ~30 giây/câu trả lời. Project đã đặt sẵn `GEMINI_THINKING_LEVEL=low` trong `.env` để Bibo phản hồi nhanh hơn nhiều (phù hợp trẻ em). Đổi thành `medium`/`high` nếu muốn lý luận kỹ hơn, hoặc `off` để model tự quyết định. Lưu ý: `gemini-3.5-flash-lite` nhanh nhưng đôi khi trả công thức toán dạng LaTeX (`$25 \times 4$`) — khó đọc với trẻ em hơn `gemini-3.8-flash`.

### 4. Khởi chạy Backend FastAPI

```bash
uvicorn main:app --reload
```

> Mặc định server lắng nghe tại `127.0.0.1:8000` (chỉ truy cập từ chính máy của bạn).
> Nếu cần cho thiết bị khác trong cùng mạng truy cập, dùng thêm `--host 0.0.0.0`.
>
> **Lưu ý:** `0.0.0.0` chỉ là địa chỉ *lắng nghe* của server, **không phải địa chỉ để gõ vào trình duyệt** — gõ `http://0.0.0.0:8000` vào trình duyệt sẽ báo lỗi `ERR_ADDRESS_INVALID`.

Sau khi chạy, mở trình duyệt tại `http://localhost:8000/docs` (hoặc `http://127.0.0.1:8000/docs`) để thử trực tiếp trên Swagger UI.

## Ví dụ gọi API `/chat`

```bash
# Hỏi phép toán (gọi tool calculate_math)
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Bibo ơi, 15 nhân 4 cộng 8 bằng bao nhiêu?", "session_id": "be-an"}'

# Hỏi giờ hiện tại (gọi tool get_current_time)
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Bây giờ là mấy giờ rồi Bibo?", "session_id": "be-an"}'

# Tra cứu Wikipedia tiếng Việt (gọi tool search_vietnamese_wikipedia)
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Mặt Trời là gì vậy Bibo?", "session_id": "be-an"}'
```

## Chạy kiểm thử tự động

```bash
pytest -v
```
