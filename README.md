# Bibo — Trợ Lý Ảo AI Tiếng Việt Cho Trẻ Em (6–10 Tuổi)

Dự án full-stack gồm **Backend Python + FastAPI + Google Gemini API (`google-genai`)** và **Frontend React + Vite + Tailwind CSS**, xây dựng trợ lý ảo **Bibo** an toàn, vui vẻ, giàu tính giáo dục cho trẻ em Việt Nam từ 6 đến 10 tuổi — có thể trò chuyện bằng cả **giọng nói** lẫn **văn bản**.

## Tính năng chính

1. **Endpoint `POST /chat`**: Nhận văn bản tiếng Việt (kèm `session_id` tùy chọn để giữ ngữ cảnh hội thoại nhiều lượt) và trả về câu trả lời thân thiện từ Bibo.
2. **Bảo vệ trẻ em nhiều lớp (`BLOCK_MEDIUM_AND_ABOVE`)**: Cấu hình `safety_settings` ở ngưỡng cân bằng trên cả 4 danh mục an toàn (`HARASSMENT`, `HATE_SPEECH`, `SEXUALLY_EXPLICIT`, `DANGEROUS_CONTENT`) — vẫn chặn nội dung độc hại nhưng không chặn nhầm câu hỏi học tập/toán học — kèm phản hồi dự phòng nhẹ nhàng khi nội dung bị chặn.
3. **Tính cách giáo dục (`system_instruction`)**: Định hình trợ lý ảo **Bibo** trả lời ngắn gọn, dễ hiểu, vui vẻ, tuyệt đối tránh chủ đề người lớn, bạo lực, chính trị và khéo léo hướng bé sang học tập.
4. **Function Calling (Tools) tự động** với 4 hàm:
   - `calculate_math`: Tính toán biểu thức toán học an toàn bằng cây cú pháp AST (không dùng `eval()`).
   - `get_current_time`: Lấy thứ, ngày/tháng/năm và giờ hiện tại theo giờ Việt Nam (`Asia/Ho_Chi_Minh`) hoặc múi giờ khác.
   - `search_vietnamese_wikipedia`: Tra cứu và tóm tắt kiến thức từ Wikipedia tiếng Việt (`vi.wikipedia.org`).
   - `get_current_weather`: Xem thời tiết hiện tại (Open-Meteo, miễn phí không cần API key) kèm lời khuyên đáng yêu cho bé.
5. **Giao diện split-screen hiện đại**: cột trái avatar 3D cố định luôn trước mắt bé, cột phải chat cuộn tự do; bé có thể chọn giọng **Chị Bibo** (HoaiMy) hoặc **Anh Bibo** (NamMinh) ngay trên thanh tiêu đề; Bibo nhảy mừng xoay 360 độ khi câu trả lời có lời chúc mừng/khen ngợi.
5. **Giọng nói Text-to-Speech (`edge-tts`)**: Câu trả lời của Bibo được chuyển thành giọng nữ tiếng Việt `vi-VN-HoaiMyNeural` (MP3) và trả về dạng Base64 Data URL trong trường `audio_base64` — Frontend phát trực tiếp bằng HTML5 Audio, không cần lưu file trên server.
6. **Giao diện Web cho bé (`frontend/`)**: React + Vite + Tailwind CSS với micro nhận diện giọng nói tiếng Việt (STT), hiệu ứng sóng âm khi lắng nghe, tự động phát giọng Bibo và bong bóng chat vui nhộn.
7. **Nhân vật gà con Bibo 3D (`three` + `@react-three/fiber`)**: Bibo hiện diện giữa màn hình với **lip-sync thời gian thực** — mỏ nhép theo biên độ giọng nói (Web Audio `AnalyserNode`), chớp mắt ngẫu nhiên, lơ lửng khi rảnh, nghiêng người khi lắng nghe, đảo mắt khi suy nghĩ. OrbitControls được khóa góc quay an toàn cho bé.

## Cấu trúc thư mục

```text
.
├── main.py              # Khởi tạo FastAPI và các endpoint (/, /health, /chat)
├── config.py            # Biến môi trường, system_instruction, safety_settings, TTS
├── tools.py             # 4 hàm Function Calling (toán học, thời gian, Wikipedia, thời tiết)
├── gemini_service.py    # Kết nối Google Gemini API, quản lý session & bộ lọc an toàn
├── tts_service.py       # Text-to-Speech edge-tts -> MP3 -> Base64 Data URL
├── requirements.txt     # Danh sách thư viện Python cần cài đặt
├── .env.example         # File mẫu biến môi trường
├── pytest.ini           # Cấu hình kiểm thử pytest
├── tests/
│   └── test_app.py      # Bộ test tự động cho tools, safety settings, TTS và /chat
└── frontend/            # Giao diện Web React + Vite + Tailwind CSS cho trẻ em
    ├── package.json     # Dependencies & scripts (dev/build)
    ├── vite.config.js   # Cấu hình Vite + Tailwind v4
    ├── index.html       # Trang HTML gốc (font Baloo 2, favicon 🐥)
    └── src/
        ├── main.jsx     # Entry point React
        ├── App.jsx      # Component chính: quản lý chat, STT, phát audio
        ├── api.js       # Gọi API Backend /chat
        ├── index.css    # Tailwind v4 + hiệu ứng tùy chỉnh (sóng âm, bong bóng...)
        ├── components/  # Avatar3D (nhân vật 3D lip-sync), MicButton, ChatBubble, StatusIndicator
        └── utils/       # audioAnalyzer (phát + phân tích âm thanh), sound (hiệu ứng bíp), formatMessage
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
GEMINI_MODEL=gemini-3.5-flash-lite
```

> **Lưu ý quan trọng về model Gemini (cập nhật 11/2026):**
> Yêu cầu ban đầu của dự án là `gemini-1.5-flash`, nhưng model này đã ngừng hỗ trợ từ **29/09/2025**; `gemini-2.0-flash` cũng đã ngừng từ **01/06/2026** (gọi đều báo lỗi `404`). Ngoài ra, **đừng dùng alias `gemini-flash-latest`**: SDK `google-genai` v3.x mặc định gọi API `v1`, trong khi các alias `-latest` chỉ tồn tại trên `v1beta` nên cũng báo `404`.
>
> Hãy dùng tên model ổn định cụ thể: **`gemini-3.5-flash-lite`** (mặc định — nhanh nhất, Google khuyến nghị cho project mới) hoặc **`gemini-3.8-flash`** (trình bày đẹp hơn nhưng chậm hơn). Sau khi đổi `GEMINI_MODEL` trong `.env`, nhớ **khởi động lại server**.
>
> **Về tốc độ phản hồi (tối ưu cho trẻ em):** project đã tối ưu sẵn gồm `GEMINI_THINKING_LEVEL=low` (giảm thời gian "suy nghĩ" của model), system instruction giới hạn trả lời **tối đa 2-3 câu**, và `TTS_TIMEOUT_SECONDS=2` (chỉ thử 1 giọng TTS, quá 2 giây thì trả về chữ ngay — Frontend sẽ tự dùng Web Speech API của trình duyệt đọc thay, Bibo không bao giờ bị "câm"). Xem log `⏱️ /chat | Gemini... | TTS... | Tổng...` trong terminal Backend để biết chính xác thời gian từng bước.

### 4. Khởi chạy Backend FastAPI

```bash
uvicorn main:app --reload
```

> Mặc định server lắng nghe tại `127.0.0.1:8000` (chỉ truy cập từ chính máy của bạn).
> Nếu cần cho thiết bị khác trong cùng mạng truy cập, dùng thêm `--host 0.0.0.0`.
>
> **Lưu ý:** `0.0.0.0` chỉ là địa chỉ *lắng nghe* của server, **không phải địa chỉ để gõ vào trình duyệt** — gõ `http://0.0.0.0:8000` vào trình duyệt sẽ báo lỗi `ERR_ADDRESS_INVALID`.

Sau khi chạy, mở trình duyệt tại `http://localhost:8000/docs` (hoặc `http://127.0.0.1:8000/docs`) để thử trực tiếp trên Swagger UI.

### 5. Khởi chạy Frontend (React + Vite)

> Yêu cầu: **Node.js 18+** (tải tại [nodejs.org](https://nodejs.org)). Backend ở Bước 4 phải đang chạy.

```bash
cd frontend
npm install       # Cài đặt thư viện (chỉ cần làm 1 lần đầu)
npm run dev       # Khởi chạy giao diện tại http://localhost:5173
```

Mở trình duyệt **Chrome hoặc Edge** (để dùng được micro nhận diện giọng nói) tại `http://localhost:5173` và bắt đầu trò chuyện với Bibo:

- 🎤 **Bấm nút micro to tròn** → nói câu hỏi bằng tiếng Việt → Bibo tự trả lời và **đọc to** câu trả lời.
- ⌨️ Hoặc **gõ chữ** vào khung bên dưới rồi bấm Gửi.
- 🔊 Bấm **"Nghe lại"** trên bong bóng của Bibo để phát lại giọng nói.
- ✨ **"Chơi lại từ đầu"** để bắt đầu cuộc trò chuyện mới.

Nếu Backend chạy ở địa chỉ khác, tạo file `frontend/.env` từ `frontend/.env.example` và sửa `VITE_API_URL` cho đúng.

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

Response trả về gồm: `reply` (chữ), `audio_base64` (giọng nói Bibo dạng `data:audio/mp3;base64,...`), `session_id`, `blocked` và `tools_used`.

## Chạy kiểm thử tự động

```bash
pytest -v
```
