import { RefreshCw, Send } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { chatWithBibo, resetSession } from "./api";
import Avatar3D from "./components/Avatar3D";
import ChatBubble from "./components/ChatBubble";
import MicButton from "./components/MicButton";
import StatusIndicator from "./components/StatusIndicator";
import { playVoice, speakBrowserVoice, stopVoice } from "./utils/audioAnalyzer";
import { playBlip, playPop } from "./utils/sound";

// API nhận diện giọng nói của trình duyệt (Chrome/Edge hỗ trợ tốt nhất)
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

// Lời chào đầu tiên khi bé mở app
const WELCOME_MESSAGE = {
  id: "welcome",
  role: "bibo",
  text: "Chào bé yêu! Mình là Bibo 🐥 Bé có thể nói hoặc gõ câu hỏi cho mình — ví dụ: «15 nhân 4 bằng mấy?», «Bây giờ là mấy giờ?», «Thời tiết Hà Nội thế nào?» hay «Con cá voi lớn cỡ nào?» nhé!",
  audio: null,
  toolsUsed: [],
};

// Các giọng đọc bé có thể chọn (đồng bộ với TTS_AVAILABLE_VOICES ở Backend)
const VOICE_OPTIONS = [
  {
    id: "vi-VN-HoaiMyNeural",
    label: "Chị Bibo",
    icon: "👩",
    hint: "Giọng trong trẻo, vui vẻ",
  },
  {
    id: "vi-VN-NamMinhNeural",
    label: "Anh Bibo",
    icon: "🧑",
    hint: "Giọng ấm áp, hợp kể chuyện cổ tích",
  },
];

// Từ khóa vui vẻ: khi câu trả lời chứa chúng, Bibo nhảy mừng xoay 360 độ
const CELEBRATE_RE =
  /(chúc mừng|sinh nhật|giỏi quá|tuyệt vời|hoan hô|xuất sắc|đúng rồi|thông minh quá)/i;
const CELEBRATE_DURATION_MS = 3400; // thời gian nhảy mừng trước khi về trạng thái thường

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
  const [isSpeaking, setIsSpeaking] = useState(false); // Bibo đang đọc câu trả lời
  const [isCelebrating, setIsCelebrating] = useState(false); // Bibo đang nhảy mừng
  // Giọng đọc bé chọn (Chị Bibo / Anh Bibo) — lưu lại cho lần mở app sau
  const [voice, setVoice] = useState(
    () => localStorage.getItem("bibo_voice") || VOICE_OPTIONS[0].id,
  );

  const recognitionRef = useRef(null); // Giữ đối tượng SpeechRecognition
  const chatEndRef = useRef(null); // Neo cuộn xuống cuối khung chat
  const celebrateTimerRef = useRef(null); // Timer tắt trạng thái nhảy mừng

  const speechSupported = Boolean(SpeechRecognition);

  // Lưu session_id mỗi khi đổi để lần sau mở app vẫn giữ ngữ cảnh
  useEffect(() => {
    localStorage.setItem("bibo_session_id", sessionId);
  }, [sessionId]);

  // Lưu lựa chọn giọng đọc
  useEffect(() => {
    localStorage.setItem("bibo_voice", voice);
  }, [voice]);

  // Tự động cuộn xuống tin nhắn mới nhất
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, status]);

  // Dọn dẹp khi đóng trang: dừng nghe, dừng phát âm thanh, hủy timer nhảy mừng
  useEffect(() => {
    return () => {
      recognitionRef.current?.abort();
      stopVoice();
      clearTimeout(celebrateTimerRef.current);
    };
  }, []);

  // ------------------------- PHÁT GIỌNG NÓI BIBO (KÈM LIP-SYNC) -------------------------
  // Audio chạy qua AnalyserNode của audioAnalyzer để nhân vật 3D nhép miệng theo tiếng nói
  const playVoiceReply = useCallback((dataUrl) => {
    const audio = playVoice(dataUrl);
    if (!audio) return;
    setIsSpeaking(true);
    const handleDone = () => setIsSpeaking(false);
    audio.onended = handleDone;
    audio.onerror = handleDone;
  }, []);

  // CỨU CÁNH: khi Backend không trả audio (edge-tts timeout), đọc bằng giọng
  // trình duyệt (Web Speech API) — Bibo luôn phát ra tiếng nói, không bao giờ câm
  const speakFallbackReply = useCallback((text) => {
    const utterance = speakBrowserVoice(text);
    if (!utterance) return;
    setIsSpeaking(true);
    const handleDone = () => setIsSpeaking(false);
    utterance.onend = handleDone;
    utterance.onerror = handleDone;
  }, []);

  // Bibo nhảy mừng xoay vòng khi câu trả lời chứa lời chúc mừng / khen ngợi
  const triggerCelebration = useCallback((replyText) => {
    if (!CELEBRATE_RE.test(replyText)) return;
    setIsCelebrating(true);
    clearTimeout(celebrateTimerRef.current);
    celebrateTimerRef.current = setTimeout(
      () => setIsCelebrating(false),
      CELEBRATE_DURATION_MS,
    );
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
        // Gửi kèm giọng đọc bé đã chọn để Backend tạo đúng giọng edge-tts
        const data = await chatWithBibo(text, sessionId, voice);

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

        // Tự động phát giọng nói của Bibo ngay khi nhận được (avatar nhép miệng theo)
        playPop(); // "ting" báo Bibo vừa trả lời xong
        if (data.audio_base64) {
          playVoiceReply(data.audio_base64); // Giọng edge-tts thật (có lip-sync chính xác)
        } else {
          speakFallbackReply(data.reply); // Dự phòng: giọng trình duyệt vi-VN
        }

        // Câu trả lời có lời chúc mừng/khen ngợi -> Bibo nhảy mừng xoay 360 độ
        triggerCelebration(data.reply);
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
    [playVoiceReply, sessionId, speakFallbackReply, status, triggerCelebration, voice],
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

    // Bắt đầu nghe -> dừng giọng Bibo đang phát để lắng nghe bé
    stopVoice();
    setIsSpeaking(false);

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
    stopVoice();
    setIsSpeaking(false);
    setIsCelebrating(false);
    clearTimeout(celebrateTimerRef.current);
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
  // Trạng thái cho nhân vật 3D: nhảy mừng ưu tiên cao nhất, rồi tới lip-sync nói
  const avatarStatus = isCelebrating ? "celebrate" : isSpeaking ? "speaking" : status;

  return (
    <div className="flex h-dvh flex-col bg-gradient-to-b from-sky-200 via-amber-50 to-pink-100">
      {/* Thanh tiêu đề rực rỡ + bộ chọn giọng đọc */}
      <header className="shrink-0 bg-gradient-to-r from-amber-300 via-orange-300 to-pink-300 shadow-lg">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-3">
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

          <div className="flex flex-wrap items-center gap-2">
            {/* Bộ chọn giọng đọc: Chị Bibo / Anh Bibo */}
            <div
              className="flex items-center gap-1 rounded-full bg-white/80 p-1 shadow-md"
              role="group"
              aria-label="Chọn giọng đọc của Bibo"
            >
              {VOICE_OPTIONS.map((option) => (
                <button
                  key={option.id}
                  type="button"
                  onClick={() => setVoice(option.id)}
                  title={option.hint}
                  aria-pressed={voice === option.id}
                  className={`flex cursor-pointer items-center gap-1 rounded-full px-3 py-1.5 text-sm font-bold transition-all sm:text-base ${
                    voice === option.id
                      ? "bg-amber-400 text-white shadow"
                      : "text-slate-500 hover:bg-amber-100 active:scale-95"
                  }`}
                >
                  <span aria-hidden="true">{option.icon}</span> {option.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={handleNewChat}
              className="flex cursor-pointer items-center gap-1.5 rounded-full bg-white/90 px-4 py-2 text-sm font-bold text-orange-500 shadow-md transition-all hover:scale-105 hover:bg-white active:scale-95 sm:text-base"
              aria-label="Bắt đầu cuộc trò chuyện mới"
            >
              <RefreshCw size={18} strokeWidth={2.5} aria-hidden="true" /> Chơi lại từ đầu
            </button>
          </div>
        </div>
      </header>

      {/* Bố cục SPLIT-SCREEN: trái = avatar cố định, phải = chat cuộn tự do */}
      <main className="mx-auto flex min-h-0 w-full max-w-6xl flex-1 flex-col gap-4 px-4 lg:flex-row">
        {/* CỘT TRÁI (~42%): khung avatar 3D lớn, CỐ ĐỊNH — không bao giờ bị cuộn mất */}
        <section
          className="mt-4 h-52 shrink-0 overflow-hidden rounded-3xl border-4 border-amber-200 bg-gradient-to-b from-sky-100 via-white to-amber-50 shadow-lg sm:h-64 lg:sticky lg:top-4 lg:h-[calc(100dvh-8rem)] lg:w-[42%] lg:self-start"
          aria-label="Nhân vật Bibo"
        >
          <Avatar3D status={avatarStatus} />
        </section>

        {/* CỘT PHẢI: khung chat cuộn tự do + thanh nhập liệu + micro ở dưới cùng */}
        <section className="flex min-h-0 flex-1 flex-col">
          {/* Khung hội thoại */}
          <div className="chat-scroll mt-4 flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto pb-4 pr-1">
            {messages.map((message) => (
              <ChatBubble
                key={message.id}
                message={message}
                onReplayAudio={playVoiceReply}
                onReplayText={speakFallbackReply}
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
          </div>

          {/* Thanh điều khiển: micro to tròn + trạng thái + ô gõ chữ */}
          <div className="shrink-0 rounded-t-3xl border-t-4 border-amber-200 bg-white/80 px-2 py-3 backdrop-blur">
            <div className="flex flex-col items-center gap-2">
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
                  className="flex h-12 w-12 shrink-0 cursor-pointer items-center justify-center rounded-full bg-gradient-to-br from-sky-400 to-blue-500 text-white shadow-md transition-all hover:scale-105 active:scale-95 disabled:cursor-not-allowed disabled:opacity-40 sm:w-auto sm:px-5"
                  aria-label="Gửi câu hỏi"
                >
                  <Send size={22} strokeWidth={2.5} aria-hidden="true" />
                  <span className="ml-1.5 hidden font-bold sm:inline">Gửi</span>
                </button>
              </form>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
