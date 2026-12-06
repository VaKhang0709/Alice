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
    icon: "👧",
    hint: "Giọng trong trẻo, vui vẻ",
  },
  {
    id: "vi-VN-NamMinhNeural",
    label: "Anh Bibo",
    icon: "👦",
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
  // trình duyệt (Web Speech API) — Bibo luôn phát ra tiếng nói, không bao giờ câm.
  // pitch/rate tự đổi theo giọng bé chọn: Chị Bibo trong trẻo / Anh Bibo trầm ấm.
  const speakFallbackReply = useCallback(
    (text) => {
      const utterance = speakBrowserVoice(text, voice);
      if (!utterance) return;
      setIsSpeaking(true);
      const handleDone = () => setIsSpeaking(false);
      utterance.onend = handleDone;
      utterance.onerror = handleDone;
    },
    [voice],
  );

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

  // ------------------------- GIAO DIỆN FACE-TO-FACE -------------------------
  // Trạng thái cho nhân vật 3D: nhảy mừng ưu tiên cao nhất, rồi tới lip-sync nói
  const avatarStatus = isCelebrating ? "celebrate" : isSpeaking ? "speaking" : status;

  return (
    <div className="relative flex h-dvh flex-col bg-gradient-to-b from-sky-200 via-amber-50 to-pink-100">
      {/* Header nổi: logo Bibo + nút chơi lại (đè nhẹ lên sân khấu 3D) */}
      <header className="absolute inset-x-0 top-0 z-20 flex items-start justify-between px-4 py-3">
        <div className="flex items-center gap-2 rounded-full bg-white/80 py-2 pr-5 pl-3 shadow-lg backdrop-blur">
          <span className="float-slow text-3xl" aria-hidden="true">
            🐥
          </span>
          <div>
            <h1 className="text-xl leading-tight font-extrabold text-amber-500">Bibo</h1>
            <p className="text-xs leading-tight font-semibold text-slate-500">
              Bạn đồng hành của bé
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={handleNewChat}
          className="flex cursor-pointer items-center gap-1.5 rounded-full bg-white/90 px-4 py-2 text-sm font-bold text-orange-500 shadow-lg transition-all hover:scale-105 hover:bg-white active:scale-95 sm:text-base"
          aria-label="Bắt đầu cuộc trò chuyện mới"
        >
          <RefreshCw size={18} strokeWidth={2.5} aria-hidden="true" /> Chơi lại từ đầu
        </button>
      </header>

      {/* SÂN KHẤU 3D: Bibo luôn đứng trung tâm nửa trên màn hình (~52vh),
          không bao giờ bị bong bóng chat đẩy trôi */}
      <section className="relative h-[52dvh] shrink-0" aria-label="Nhân vật Bibo">
        <Avatar3D status={avatarStatus} />
      </section>

      {/* SUBTITLE: bong bóng hội thoại nằm ngay DƯỚI Bibo, bo tròn viền sáng,
          tự động cuộn tới câu mới nhất */}
      <section className="flex min-h-0 flex-1 justify-center px-3">
        <div className="chat-scroll w-full max-w-2xl overflow-y-auto rounded-3xl border-2 border-amber-200/70 bg-white/45 px-3 py-3 shadow-inner backdrop-blur-sm">
          <div className="flex flex-col gap-2.5">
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
                  <div className="flex items-center gap-1.5 rounded-3xl rounded-bl-md border-2 border-amber-300 bg-white/95 px-5 py-4 shadow-md">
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
        </div>
      </section>

      {/* FLOATING BOTTOM BAR: dòng trạng thái + thanh điều khiển nổi */}
      <footer className="flex shrink-0 flex-col items-center gap-1 px-3 pt-1 pb-3">
        <StatusIndicator status={status} speechSupported={speechSupported} />

        <div className="flex w-full max-w-3xl items-end gap-2 rounded-[2rem] bg-white/85 p-2 pl-3 shadow-2xl backdrop-blur">
          {/* Ô nhập chữ bo tròn + nút gửi nằm gọn bên trong */}
          <form
            className="flex min-w-0 flex-1 items-center gap-2 pb-1"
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
              className="h-12 min-w-0 flex-1 rounded-full border-2 border-amber-300 bg-white px-5 text-lg text-slate-700 shadow-inner placeholder:text-slate-400 focus:border-sky-400 focus:outline-none"
              aria-label="Ô nhập câu hỏi cho Bibo"
            />
            <button
              type="submit"
              disabled={!inputText.trim() || status === "thinking"}
              className="flex h-12 w-12 shrink-0 cursor-pointer items-center justify-center rounded-full bg-gradient-to-br from-sky-400 to-blue-500 text-white shadow-md transition-all hover:scale-105 active:scale-95 disabled:cursor-not-allowed disabled:opacity-40"
              aria-label="Gửi câu hỏi"
            >
              <Send size={22} strokeWidth={2.5} aria-hidden="true" />
            </button>
          </form>

          {/* NÚT MICRO TO TRÒN ẤN TƯỢNG ở giữa thanh điều khiển */}
          <div className="-mt-10 shrink-0">
            <MicButton
              isListening={status === "listening"}
              disabled={status === "thinking"}
              onClick={handleMicClick}
            />
          </div>

          {/* 2 nút chuyển giọng nói: Chị Bibo / Anh Bibo */}
          <div
            className="flex shrink-0 items-center gap-1 self-center rounded-full bg-amber-100/80 p-1"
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
                className={`flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1.5 text-sm font-bold whitespace-nowrap transition-all ${
                  voice === option.id
                    ? "bg-amber-400 text-white shadow"
                    : "text-slate-500 hover:bg-amber-200/70 active:scale-95"
                }`}
              >
                <span aria-hidden="true">{option.icon}</span>
                <span className="hidden sm:inline">{option.label}</span>
              </button>
            ))}
          </div>
        </div>
      </footer>
    </div>
  );
}
