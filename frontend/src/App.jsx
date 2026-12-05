import { useCallback, useEffect, useRef, useState } from "react";
import { chatWithBibo, resetSession } from "./api";
import ChatBubble from "./components/ChatBubble";
import MicButton from "./components/MicButton";
import StatusIndicator from "./components/StatusIndicator";
import { playBlip, playPop } from "./utils/sound";

// API nhận diện giọng nói của trình duyệt (Chrome/Edge hỗ trợ tốt nhất)
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

// Lời chào đầu tiên khi bé mở app
const WELCOME_MESSAGE = {
  id: "welcome",
  role: "bibo",
  text: "Chào bé yêu! Mình là Bibo 🐥 Bé có thể nói hoặc gõ câu hỏi cho mình — ví dụ: «15 nhân 4 bằng mấy?», «Bây giờ là mấy giờ?» hay «Con cá voi lớn cỡ nào?» nhé!",
  audio: null,
  toolsUsed: [],
};

/** Tạo mã phiên mới và lưu vào localStorage để Bibo nhớ ngữ cảnh giữa các lần mở app */
function createSessionId() {
  return crypto.randomUUID();
}

export default function App() {
  // ------------------------- TRẠNG THÁI (STATE) -------------------------
  const [messages, setMessages] = useState([WELCOME_MESSAGE]);
  const [inputText, setInputText] = useState("");
  // idle = rảnh | listening = đang nghe bé nói | thinking = đang chờ Backend
  const [status, setStatus] = useState("idle");
  const [sessionId, setSessionId] = useState(
    () => localStorage.getItem("bibo_session_id") || createSessionId(),
  );

  const recognitionRef = useRef(null); // Giữ đối tượng SpeechRecognition
  const audioRef = useRef(null); // Giữ audio đang phát để dừng khi cần
  const chatEndRef = useRef(null); // Neo cuộn xuống cuối khung chat

  const speechSupported = Boolean(SpeechRecognition);

  // Lưu session_id mỗi khi đổi để lần sau mở app vẫn giữ ngữ cảnh
  useEffect(() => {
    localStorage.setItem("bibo_session_id", sessionId);
  }, [sessionId]);

  // Tự động cuộn xuống tin nhắn mới nhất
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, status]);

  // Dọn dẹp khi đóng trang: dừng nghe & dừng phát âm thanh
  useEffect(() => {
    return () => {
      recognitionRef.current?.abort();
      audioRef.current?.pause();
    };
  }, []);

  // ------------------------- PHÁT GIỌNG NÓI BIBO -------------------------
  const playAudio = useCallback((dataUrl) => {
    try {
      audioRef.current?.pause(); // Dừng câu trước nếu đang phát
      const audio = new Audio(dataUrl);
      audioRef.current = audio;
      // Autoplay có thể bị trình duyệt chặn — khi đó bé bấm nút "Nghe lại" trên bong bóng
      audio.play().catch(() => {});
    } catch {
      /* Bỏ qua lỗi phát âm thanh để không ảnh hưởng trải nghiệm chat */
    }
  }, []);

  // ------------------------- GỬI TIN NHẮN LÊN BACKEND -------------------------
  const sendMessage = useCallback(
    async (rawText) => {
      const text = rawText.trim();
      if (!text || status === "thinking") return;

      // PHẢN HỒI TỨC THÌ: "bíp" nhẹ để bé biết hệ thống đã nhận câu hỏi,
      // đồng thời bong bóng "Bibo đang suy nghĩ..." hiện ra ngay (không chờ mạng)
      playBlip();

      // Nếu đang nghe thì dừng micro lại trước khi gửi
      recognitionRef.current?.stop();
      setStatus("thinking");
      setInputText("");
      setMessages((prev) => [
        ...prev,
        { id: crypto.randomUUID(), role: "user", text },
      ]);

      try {
        const data = await chatWithBibo(text, sessionId);

        // Đồng bộ lại session_id nếu Backend tạo mới
        if (data.session_id && data.session_id !== sessionId) {
          setSessionId(data.session_id);
        }

        setMessages((prev) => [
          ...prev,
          {
            id: crypto.randomUUID(),
            role: "bibo",
            text: data.reply,
            audio: data.audio_base64,
            toolsUsed: data.tools_used || [],
          },
        ]);

        // Tự động phát giọng nói của Bibo ngay khi nhận được
        playPop(); // "ting" báo Bibo vừa trả lời xong
        if (data.audio_base64) {
          playAudio(data.audio_base64);
        }
      } catch (error) {
        setMessages((prev) => [
          ...prev,
          {
            id: crypto.randomUUID(),
            role: "bibo",
            text: `Ôi, Bibo chưa kết nối được tới máy chủ rồi! 😢 Ba mẹ kiểm tra giúp bé: đã chạy Backend chưa nhé? (Chi tiết: ${error.message})`,
            isError: true,
          },
        ]);
      } finally {
        setStatus("idle");
      }
    },
    [playAudio, sessionId, status],
  );

  // ------------------------- NHẬN DIỆN GIỌNG NÓI (STT) -------------------------
  const handleMicClick = useCallback(() => {
    if (status === "thinking") return;

    // Đang nghe -> bấm lần nữa để dừng
    if (status === "listening") {
      recognitionRef.current?.stop();
      setStatus("idle");
      return;
    }

    if (!speechSupported) return;

    const recognition = new SpeechRecognition();
    recognition.lang = "vi-VN"; // Nhận diện tiếng Việt
    recognition.interimResults = false; // Chỉ lấy kết quả cuối cùng
    recognition.maxAlternatives = 1;

    // Khi nhận diện xong câu nói -> tự động gửi lên Backend
    recognition.onresult = (event) => {
      const transcript = event.results[0][0].transcript;
      if (transcript) {
        sendMessage(transcript);
      }
    };

    recognition.onerror = (event) => {
      setStatus("idle");
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        setMessages((prev) => [
          ...prev,
          {
            id: crypto.randomUUID(),
            role: "bibo",
            text: "Bibo chưa được phép nghe micro! 🎤 Ba mẹ hãy bấm «Cho phép» (Allow) khi trình duyệt hỏi quyền micro giúp bé nhé.",
            isError: true,
          },
        ]);
      }
    };

    recognition.onend = () => {
      // Khi nghe xong, quay về trạng thái rảnh (trừ khi đang chờ Backend trả lời)
      setStatus((current) => (current === "listening" ? "idle" : current));
    };

    recognitionRef.current = recognition;
    recognition.start();
    playBlip(); // "bíp" báo micro đã bật, bé bắt đầu nói được rồi
    setStatus("listening");
  }, [sendMessage, speechSupported, status]);

  // ------------------------- CUỘC TRÒ CHUYỆN MỚI -------------------------
  const handleNewChat = useCallback(async () => {
    recognitionRef.current?.abort();
    audioRef.current?.pause();
    setStatus("idle");
    try {
      await resetSession(sessionId); // Xóa ngữ cảnh trên Backend
    } catch {
      /* Backend có thể đang tắt — vẫn cho tạo phiên mới ở giao diện */
    }
    setSessionId(createSessionId());
    setMessages([WELCOME_MESSAGE]);
  }, [sessionId]);

  // ------------------------- GIAO DIỆN -------------------------
  return (
    <div className="flex min-h-screen flex-col bg-gradient-to-b from-sky-200 via-amber-50 to-pink-100">
      {/* Thanh tiêu đề rực rỡ */}
      <header className="sticky top-0 z-10 bg-gradient-to-r from-amber-300 via-orange-300 to-pink-300 shadow-lg">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-3">
            <span
              className="float-slow flex h-14 w-14 items-center justify-center rounded-full bg-white text-4xl shadow-md"
              aria-hidden="true"
            >
              🐥
            </span>
            <div>
              <h1 className="text-2xl font-extrabold text-white drop-shadow-md sm:text-3xl">
                Bibo
              </h1>
              <p className="text-sm font-semibold text-white/90 sm:text-base">
                Bạn đồng hành học tập vui vẻ của bé
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleNewChat}
            className="cursor-pointer rounded-full bg-white/90 px-4 py-2 text-sm font-bold text-orange-500 shadow-md transition-all hover:scale-105 hover:bg-white active:scale-95 sm:text-base"
            aria-label="Bắt đầu cuộc trò chuyện mới"
          >
            ✨ Chơi lại từ đầu
          </button>
        </div>
      </header>

      {/* Khung hội thoại */}
      <main className="chat-scroll mx-auto flex w-full max-w-3xl flex-1 flex-col gap-4 overflow-y-auto px-4 py-6">
        {messages.map((message) => (
          <ChatBubble
            key={message.id}
            message={message}
            onReplayAudio={playAudio}
          />
        ))}

        {/* Bong bóng chờ khi Bibo đang suy nghĩ */}
        {status === "thinking" && (
          <div className="bubble-in flex justify-start">
            <div className="flex items-end gap-2">
              <span
                className="flex h-10 w-10 items-center justify-center rounded-full bg-amber-300 text-2xl shadow-md"
                aria-hidden="true"
              >
                🐥
              </span>
              <div className="flex items-center gap-1.5 rounded-3xl rounded-bl-md border-2 border-amber-300 bg-white px-5 py-4 shadow-md">
                {[0, 1, 2].map((index) => (
                  <span
                    key={index}
                    className="dot-bounce inline-block h-2.5 w-2.5 rounded-full bg-amber-400"
                    style={{ animationDelay: `${index * 0.18}s` }}
                  />
                ))}
              </div>
            </div>
          </div>
        )}
        <div ref={chatEndRef} />
      </main>

      {/* Bảng điều khiển dưới cùng: micro + trạng thái + ô gõ chữ */}
      <footer className="sticky bottom-0 border-t-4 border-amber-200 bg-white/80 px-4 py-4 backdrop-blur">
        <div className="mx-auto flex max-w-3xl flex-col items-center gap-3">
          <MicButton
            isListening={status === "listening"}
            disabled={status === "thinking"}
            onClick={handleMicClick}
          />

          <StatusIndicator status={status} speechSupported={speechSupported} />

          {/* Ô nhập văn bản cho phụ huynh hoặc bé khi cần gõ phím */}
          <form
            className="flex w-full items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              sendMessage(inputText);
            }}
          >
            <input
              type="text"
              value={inputText}
              onChange={(event) => setInputText(event.target.value)}
              placeholder="Gõ câu hỏi cho Bibo ở đây nhé bé..."
              maxLength={1000}
              className="h-12 flex-1 rounded-full border-2 border-amber-300 bg-white px-5 text-lg text-slate-700 shadow-inner placeholder:text-slate-400 focus:border-sky-400 focus:outline-none"
              aria-label="Ô nhập câu hỏi cho Bibo"
            />
            <button
              type="submit"
              disabled={!inputText.trim() || status === "thinking"}
              className="flex h-12 w-12 shrink-0 cursor-pointer items-center justify-center rounded-full bg-gradient-to-br from-sky-400 to-blue-500 text-2xl text-white shadow-md transition-all hover:scale-105 active:scale-95 disabled:cursor-not-allowed disabled:opacity-40 sm:w-auto sm:px-5"
              aria-label="Gửi câu hỏi"
            >
              <span aria-hidden="true">🚀</span>
              <span className="ml-1.5 hidden font-bold sm:inline">Gửi</span>
            </button>
          </form>
        </div>
      </footer>
    </div>
  );
}
