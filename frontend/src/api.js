/**
 * Tầng gọi API tới Backend FastAPI của Bibo.
 *
 * Mặc định gọi http://localhost:8000 (Backend chạy bằng uvicorn).
 * Có thể đổi bằng biến môi trường VITE_API_URL trong file frontend/.env
 */

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(
  /\/$/,
  "",
);

/**
 * Gửi tin nhắn tiếng Việt của bé lên Backend và nhận câu trả lời + giọng nói.
 * @param {string} message - Tin nhắn của bé (từ gõ phím hoặc giọng nói STT).
 * @param {string} sessionId - Mã phiên để Bibo nhớ ngữ cảnh hội thoại.
 * @param {string} voice - Giọng đọc bé chọn: "vi-VN-HoaiMyNeural" (Chị Bibo)
 *   hoặc "vi-VN-NamMinhNeural" (Anh Bibo).
 * @returns {Promise<{reply: string, audio_base64: string|null, session_id: string, blocked: boolean, tools_used: string[]}>}
 */
export async function chatWithBibo(message, sessionId, voice) {
  const response = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, session_id: sessionId, voice }),
  });

  if (!response.ok) {
    // Cố gắng đọc thông báo lỗi thân thiện từ Backend (FastAPI trả về {detail: "..."})
    let detail = `Máy chủ báo lỗi ${response.status}`;
    try {
      const errorData = await response.json();
      if (typeof errorData.detail === "string") {
        detail = errorData.detail;
      }
    } catch {
      /* Bỏ qua nếu response không phải JSON */
    }
    throw new Error(detail);
  }

  return response.json();
}

/**
 * Xóa lịch sử hội thoại của phiên hiện tại trên Backend (bắt đầu cuộc chơi mới).
 * @param {string} sessionId
 */
export async function resetSession(sessionId) {
  const response = await fetch(`${API_URL}/chat/${sessionId}`, { method: "DELETE" });
  return response.ok;
}

/**
 * Dò vị trí QUA BACKEND (chống spam ipapi.co -> HTTP 429):
 * backend cache theo IP 6 giờ và tôn trọng Retry-After.
 * Frontend chỉ gọi TỐI ĐA 1 LẦN mỗi phiên (sessionStorage).
 *
 * @returns {Promise<{city: string|null, default_city: string, source: string}>}
 */
export async function fetchLocation() {
  const SESSION_KEY = "bibo_location_fetched";
  try {
    if (sessionStorage.getItem(SESSION_KEY)) return null; // đã dò trong phiên này
    sessionStorage.setItem(SESSION_KEY, "1");
    const response = await fetch(`${API_URL}/location`);
    if (!response.ok) return null;
    return await response.json();
  } catch {
    return null; // lỗi định vị không bao giờ được phép làm hỏng chat/TTS
  }
}

/**
 * Thử lại TTS cho một câu (nút "Thử lại" khi Anh Bibo chưa sẵn sàng).
 * Backend có cache nên câu đã tổng hợp được sẽ trả về tức thì.
 *
 * @param {string} text - Câu cần tổng hợp giọng
 * @param {string} voice - Giọng bé đang chọn
 * @returns {Promise<{audio_base64: string|null, tts: object, tts_words: Array}>}
 */
export async function retryTts(text, voice) {
  const response = await fetch(`${API_URL}/tts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, voice }),
  });
  if (!response.ok) {
    throw new Error(`Máy chủ báo lỗi ${response.status}`);
  }
  return response.json();
}
