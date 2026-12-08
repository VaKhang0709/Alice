import { RefreshCw, Send, Volume2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { chatWithBibo, fetchLocation, resetSession, retryTts } from "./api";
import Avatar3D from "./components/Avatar3D";
import ChatBubble from "./components/ChatBubble";
import MicButton from "./components/MicButton";
import StatusIndicator from "./components/StatusIndicator";
import {
  hasMaleVietnameseVoice,
  playVoice,
  setWordTimings,
  speakBrowserVoice,
  stopVoice,
} from "./utils/audioAnalyzer";
import { startBgm, stopBgm } from "./utils/bgm";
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

// Câu chào mẫu để nghe thử giọng ngay khi bấm đổi giọng
const VOICE_SAMPLES = {
  "vi-VN-HoaiMyNeural": "Chị Bibo chào bé nhé!",
  "vi-VN-NamMinhNeural": "Anh Bibo chào bé nha!",
};

// Kho truyện cổ tích/ngụ ngôn Việt Nam & thế giới phong phú (20+ truyện)
const STORY_POOL = [
  "Tấm Cám",
  "Ba chú heo con",
  "Cây khế",
  "Alibaba và bốn mươi tên cướp",
  "Cậu bé chăn cừu",
  "Nàng Bạch Tuyết và bảy chú lùn",
  "Thánh Gióng",
  "Sự tích quả dưa hấu",
  "Rùa và Thỏ",
  "Cô bé quàng khăn đỏ",
  "Sự tích hồ Ba Bể",
  "Thạch Sanh",
  "Cây tre trăm đốt",
  "Sọ Dừa",
  "Truyện Cổ tích Con Rồng cháu Tiên",
  "Đầm ếch kiêu căng",
  "Cáo và Chó",
  "Dê con và Sói",
  "Bác Lươn và Cá Chình",
  "Kiến và Chim bồ câu",
  "Chuột nhà và Chuột đồng",
  "Truyện ngụ ngôn Người bán thuốc",
];

// Kho bài hát thiếu nhi Việt Nam nổi tiếng (20+ bài)
const SONG_POOL = [
  "Một con vịt",
  "Bắc Kim Thang",
  "Cháu lên ba",
  "Cả nhà thương nhau",
  "Con cào cào",
  "Chú ếch con",
  "Rửa mặt như mèo",
  "Em là hoa hồng nhỏ",
  "Đội kèn tí hon",
  "Con chim non",
  "Cháu vẽ ông mặt trời",
  "Bà ơi bà cháu",
  "Tập đếm",
  "Con bướm xinh",
  "Quê hương tươi đẹp",
  "Đi cấy",
  "Bông hồng tặng cô",
  "Thiếu nhi thế giới",
  "Nụ cười em",
  "Lớp chúng mình",
  "Chuỗi hạt yêu thương",
  "Con cáo và chùm nho",
];
const randomOf = (pool) => pool[Math.floor(Math.random() * pool.length)];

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
  // "song" = Bibo đang hát -> nhảy múa | "story" = đang kể chuyện -> đung đưa ấm áp
  const [speakingMood, setSpeakingMood] = useState(null);
  // Thể loại nhạc nền Backend gợi ý: "gentle" (truyện êm) | "playful" (hát/phiêu lưu)
  const [bgmMood, setBgmMood] = useState("gentle");
  // Tỉnh/thành phố thực tế của bé (tự dò qua geolocation / IP)
  const [city, setCity] = useState("");
  // Truyện/bài hát đang được gợi ý trên nút bấm (đổi ngẫu nhiên sau mỗi lần bấm)
  const [storyPick, setStoryPick] = useState(() => randomOf(STORY_POOL));
  const [songPick, setSongPick] = useState(() => randomOf(SONG_POOL));
  // Giọng đọc bé chọn (Chị Bibo / Anh Bibo) — lưu lại cho lần mở app sau
  const [voice, setVoice] = useState(
    () => localStorage.getItem("bibo_voice") || VOICE_OPTIONS[0].id,
  );

  const recognitionRef = useRef(null); // Giữ đối tượng SpeechRecognition
  const chatEndRef = useRef(null); // Neo cuộn xuống cuối khung chat
  const celebrateTimerRef = useRef(null); // Timer tắt trạng thái nhảy mừng
  const pendingMoodRef = useRef(null); // Mood chờ áp dụng cho câu trả lời sắp tới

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

  // Dọn dẹp khi đóng trang: dừng nghe, dừng phát âm thanh, tắt nhạc nền, hủy timer
  useEffect(() => {
    return () => {
      recognitionRef.current?.abort();
      stopVoice();
      stopBgm();
      clearTimeout(celebrateTimerRef.current);
    };
  }, []);

  // NHẠC NỀN THÔNG MINH: CHỈ phát khi Bibo kể chuyện (storytelling) hoặc hát (dancing).
  // Nói chuyện thường, giải toán, báo thời tiết, tra Wikipedia, nghe bé nói -> TẮT
  // để giọng Bibo luôn rõ ràng, không bị nhạc át.
  // Trạng thái tổng hợp cho nhân vật 3D: nhảy mừng ưu tiên cao nhất,
  // rồi hát (dancing) / kể chuyện (storytelling), rồi lip-sync, cuối cùng trạng thái nền
  const avatarStatus = isCelebrating
    ? "celebrate"
    : isSpeaking && speakingMood === "song"
      ? "dancing"
      : isSpeaking && speakingMood === "story"
        ? "storytelling"
        : isSpeaking
          ? "speaking"
          : status;

  useEffect(() => {
    if (avatarStatus === "dancing") {
      startBgm("playful"); // Bài hát thiếu nhi -> nhạc marimba vui nhộn
    } else if (avatarStatus === "storytelling") {
      startBgm(bgmMood); // gentle = cổ tích êm / adventure = phiêu lưu / playful = ngụ ngôn
    } else {
      stopBgm();
    }
  }, [avatarStatus, bgmMood]);

  // TỰ DÒ VỊ TRÍ BÉ — QUA BACKEND để chống spam ipapi.co (HTTP 429):
  // backend cache theo IP 6 giờ + tôn trọng Retry-After; Frontend chỉ gọi
  // TỐI ĐA 1 LẦN mỗi phiên (sessionStorage). Browser Geolocation chỉ là fallback
  // (tự xin quyền của bé). Không dò được -> giữ địa điểm mặc định, ghi rõ.
  useEffect(() => {
    let cancelled = false;
    fetchLocation().then((location) => {
      if (cancelled || !location) return;
      if (location.city) {
        setCity(location.city);
      }
      // Không có city -> giữ "" để chip hiển thị "Thời tiết (mặc định Hà Nội)"
    });
    return () => {
      cancelled = true;
    };
  }, []);

  // ------------------------- PHÁT GIỌNG NÓI BIBO (KÈM LIP-SYNC) -------------------------
  // Audio chạy qua AnalyserNode của audioAnalyzer để nhân vật 3D nhép miệng theo tiếng nói
  const playVoiceReply = useCallback((dataUrl, words) => {
    stopVoice(); // Dừng MP3 + hủy utterance cũ trước khi phát — không chồng âm
    if (words) setWordTimings(words); // Nạp lại mốc từ khi bé bấm "nghe lại"
    const audio = playVoice(dataUrl);
    if (!audio) {
      // Backend báo thành công nhưng Frontend KHÔNG phát được -> log lỗi cụ thể
      console.error("[TTS] Không phát được audio (decode/play lỗi?) — dataUrl hợp lệ:",
        typeof dataUrl === "string" && dataUrl.startsWith("data:audio"));
      return;
    }
    setIsSpeaking(true);
    const handleDone = () => {
      setIsSpeaking(false);
      setSpeakingMood(null); // Hết nói/hát -> Bibo về tư thế thường
    };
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
      const handleDone = () => {
        setIsSpeaking(false);
        setSpeakingMood(null); // Hết nói/hát -> Bibo về tư thế thường
      };
      utterance.onend = handleDone;
      utterance.onerror = handleDone;
    },
    [voice],
  );

  // NGHE THỬ GIỌNG: phát ngay câu chào mẫu bằng giọng vừa chọn để xác nhận
  const previewVoice = useCallback((voiceId) => {
    const sample = VOICE_SAMPLES[voiceId] || VOICE_SAMPLES["vi-VN-HoaiMyNeural"];
    speakBrowserVoice(sample, voiceId);
  }, []);

  const handleSelectVoice = useCallback(
    (voiceId) => {
      stopVoice(); // Dừng MP3 + hủy utterance + dọn queue trước khi đổi giọng
      setIsSpeaking(false);
      setSpeakingMood(null);
      setVoice(voiceId);
      previewVoice(voiceId); // Bấm đổi giọng là nghe thử luôn
    },
    [previewVoice],
  );

  // NÚT "THỬ LẠI" khi Anh Bibo chưa sẵn sàng: gọi POST /tts (backend có cache)
  const handleRetryTts = useCallback(
    async (messageId, text) => {
      try {
        const data = await retryTts(text, voice);
        console.log(
          `[TTS retry] provider=${data.tts?.provider} actual_voice=${data.tts?.actual_voice} ` +
            `status=${data.tts?.status} elapsed=${data.tts?.elapsed_ms}ms`,
        );
        if (data.audio_base64) {
          // Thành công: gắn audio vào tin nhắn và phát luôn
          setMessages((prev) =>
            prev.map((m) =>
              m.id === messageId
                ? { ...m, audio: data.audio_base64, ttsWords: data.tts_words || [], maleUnavailable: false }
                : m,
            ),
          );
          setWordTimings(data.tts_words || []);
          playVoiceReply(data.audio_base64);
        } else if (data.tts?.status !== "male_unavailable") {
          // Giọng nữ fallback: đọc bằng trình duyệt như thường
          setMessages((prev) =>
            prev.map((m) => (m.id === messageId ? { ...m, maleUnavailable: false } : m)),
          );
          speakFallbackReply(text);
        }
        // Vẫn male_unavailable -> giữ nguyên thông báo + nút thử lại
      } catch (error) {
        console.error("[TTS retry] lỗi mạng:", error.message);
      }
    },
    [playVoiceReply, speakFallbackReply, voice],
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

        // Metadata TTS: provider/voice THỰC TẾ (dev log; production không lộ key)
        const ttsMeta = data.tts || null;
        if (ttsMeta) {
          console.log(
            `[TTS] provider=${ttsMeta.provider} | actual_voice=${ttsMeta.actual_voice} ` +
              `| status=${ttsMeta.status} | elapsed=${ttsMeta.elapsed_ms}ms`,
          );
        }
        // Giọng nam thật không khả dụng: KHÔNG tự động phát giọng nữ thay thế
        const maleUnavailable =
          ttsMeta?.status === "male_unavailable" && !hasMaleVietnameseVoice();

        setMessages((prev) => [
          ...prev,
          {
            id: crypto.randomUUID(),
            role: "bibo",
            text: data.reply,
            audio: data.audio_base64,
            ttsWords: data.tts_words || [], // mốc từng từ cho nút "nghe lại"
            toolsUsed: data.tools_used || [],
            // Thẻ nhạc YouTube: media có cấu trúc (video_id CHỈ khi đã xác minh)
            media: data.mode === "song" ? data.media || null : null,
            songQuery: data.mode === "song" ? data.song_query || null : null,
            // "Anh Bibo tạm thời chưa sẵn sàng" + nút thử lại (không giả giọng nam)
            maleUnavailable,
          },
        ]);

        // Tự động phát giọng nói của Bibo ngay khi nhận được (avatar nhép miệng theo)
        playPop(); // "ting" báo Bibo vừa trả lời xong
        // Áp dụng mood: ưu tiên mood từ nút gợi ý nhanh, nếu không thì dùng
        // chế độ Backend nhận diện (bé tự gõ "hát bài..." vẫn nhảy múa đúng điệu)
        const backendMood =
          data.mode === "song" ? "song" : data.mode === "story" ? "story" : null;
        setSpeakingMood(pendingMoodRef.current ?? backendMood);
        if (data.bgm_mood) setBgmMood(data.bgm_mood); // gentle / adventure / playful
        pendingMoodRef.current = null;
        if (data.audio_base64) {
          // Backend trả MP3 hợp lệ -> PHÁT ĐÚNG audio đó, không chuyển Web Speech
          // Nạp mốc thời gian từng từ (WordBoundary) TRƯỚC khi phát:
          // Bibo nhún chính xác 100% theo từng từ — hết từ là đứng yên tự nhiên
          setWordTimings(data.tts_words || []);
          playVoiceReply(data.audio_base64);
        } else if (ttsMeta?.status === "male_unavailable") {
          // Giọng nam thật hết cách: chỉ đọc bằng Web Speech nếu trình duyệt có
          // ĐÚNG giọng nam tiếng Việt; nếu không -> im lặng + UI báo chưa sẵn sàng
          if (!maleUnavailable) {
            speakFallbackReply(data.reply);
          }
        } else {
          speakFallbackReply(data.reply); // Dự phòng giọng nữ: trình duyệt vi-VN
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

  // ------------------------- GỢI Ý NHANH (QUICK PROMPTS) -------------------------
  // Danh sách nút gợi ý: truyện/bài hát NGẪU NHIÊN từ kho 20+, thời tiết theo VỊ TRÍ THẬT
  const quickPrompts = [
    {
      icon: "🌦️",
      label: city ? `Thời tiết tại ${city}` : "Thời tiết (mặc định Hà Nội)",
      text: city
        ? `Bibo ơi, thời tiết ở ${city} hôm nay thế nào?`
        : "Bibo ơi, thời tiết hôm nay thế nào?",
      mood: null,
    },
    {
      icon: "📖",
      label: `Kể chuyện: ${storyPick}`,
      text: `Bibo kể cho bé nghe chuyện ${storyPick} nhé!`,
      mood: "story",
    },
    {
      icon: "🎵",
      label: `Hát bài: ${songPick}`,
      text: `Bibo hát bài ${songPick} cho bé nghe đi!`,
      mood: "song",
    },
    {
      icon: "💡",
      label: "Đố vui thông minh",
      text: "Bibo đố bé một câu đố vui thật thông minh đi!",
      mood: null,
    },
  ];

  const handleQuickPrompt = useCallback(
    (prompt) => {
      pendingMoodRef.current = prompt.mood; // "song" -> Bibo nhảy múa khi hát
      sendMessage(prompt.text);
      // Đổi truyện/bài hát mới cho lần gợi ý sau (luôn mới mẻ với bé)
      if (prompt.mood === "story") setStoryPick(randomOf(STORY_POOL));
      if (prompt.mood === "song") setSongPick(randomOf(SONG_POOL));
    },
    [sendMessage],
  );

  // ------------------------- GIAO DIỆN FACE-TO-FACE -------------------------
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
                onRetryTts={handleRetryTts}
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

      {/* FLOATING BOTTOM BAR: trạng thái + gợi ý nhanh + thanh điều khiển nổi */}
      <footer className="flex shrink-0 flex-col items-center gap-1.5 px-3 pt-1 pb-3">
        <StatusIndicator status={status} speechSupported={speechSupported} />

        {/* THANH GỢI Ý NHANH: kể chuyện / hát / đố toán / thời tiết */}
        <div
          className="chat-scroll flex w-full max-w-3xl justify-start gap-2 overflow-x-auto pb-0.5 sm:justify-center"
          aria-label="Gợi ý nhanh cho bé"
        >
          {quickPrompts.map((prompt) => (
            <button
              key={prompt.label}
              type="button"
              onClick={() => handleQuickPrompt(prompt)}
              disabled={status === "thinking"}
              className="flex shrink-0 cursor-pointer items-center gap-1.5 rounded-full border-2 border-amber-200 bg-white/90 px-3.5 py-1.5 text-sm font-bold whitespace-nowrap text-amber-700 shadow-md transition-all hover:scale-105 hover:bg-amber-50 active:scale-95 disabled:opacity-50"
            >
              <span aria-hidden="true">{prompt.icon}</span> {prompt.label}
            </button>
          ))}
        </div>

        {/* Thanh điều khiển chính */}
        <div className="flex w-full max-w-3xl flex-col items-center gap-1 rounded-[2rem] bg-white/85 p-2 shadow-2xl backdrop-blur">
          {/* NÚT MICRO TO TRÒN nổi bật chính giữa, nhô lên khỏi thanh */}
          <div className="-mt-9 shrink-0">
            <MicButton
              isListening={status === "listening"}
              disabled={status === "thinking"}
              onClick={handleMicClick}
            />
          </div>

          <div className="flex w-full items-center gap-2">
            {/* Ô nhập chữ bo tròn + nút gửi nằm gọn bên trong */}
            <form
              className="flex min-w-0 flex-1 items-center gap-2"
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

            {/* 2 nút chuyển giọng + nút loa nghe thử giọng đang chọn */}
            <div
              className="flex shrink-0 items-center gap-1 rounded-full bg-amber-100/80 p-1"
              role="group"
              aria-label="Chọn giọng đọc của Bibo"
            >
              {VOICE_OPTIONS.map((option) => (
                <button
                  key={option.id}
                  type="button"
                  onClick={() => handleSelectVoice(option.id)}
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
              <button
                type="button"
                onClick={() => previewVoice(voice)}
                title="Nghe thử giọng đang chọn"
                aria-label="Nghe thử giọng đang chọn"
                className="flex cursor-pointer items-center justify-center rounded-full p-1.5 text-slate-500 transition-all hover:bg-amber-200/70 active:scale-95"
              >
                <Volume2 size={18} strokeWidth={2.5} aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
