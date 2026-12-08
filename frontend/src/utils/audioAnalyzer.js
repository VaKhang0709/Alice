/**
 * audioAnalyzer.js - Bộ phát giọng nói Bibo + phân tích năng lượng giọng nói
 * THỜI GIAN THỰC để Bibo nhún đúng từng từ (syllable-sync), đứng yên khi im lặng.
 *
 * Luồng âm thanh (KHÔNG dùng thẻ <audio> để tránh lỗi CORS/analyser trả toàn số 0):
 *   data URL (MP3 hoặc WAV)
 *     -> fetch -> ArrayBuffer
 *     -> AudioContext.decodeAudioData
 *     -> AudioBufferSourceNode
 *     -> AnalyserNode (fftSize 512, phân tích dải tần giọng người 100Hz–3500Hz)
 *     -> Loa (destination)
 *
 * Avatar3D gọi getMouthLevel() mỗi khung hình (60fps qua useFrame):
 *   - Năng lượng giọng > ngưỡng -> Bibo nhún 1 nhịp khớp âm tiết đang nói.
 *   - Khoảng lặng (dấu chấm/phẩy, lấy hơi, giữa các từ) -> mức về 0 NGAY,
 *     Bibo đứng yên hoàn toàn — không còn nhún đều như cái máy.
 */

let audioContext = null;   // AudioContext SINGLETON dùng chung cho cả app
let analyser = null;       // AnalyserNode SINGLETON — tạo 1 lần duy nhất
let freqData = null;       // Mảng đệm dữ liệu tần số
let currentSource = null;  // AudioBufferSourceNode đang phát
let currentHandle = null;  // Handle của bản đang phát (để stopVoice gọi onended)
let smoothedLevel = 0;     // Biên độ đã làm mượt (attack nhanh, release vừa)
let wordPulseUntil = 0;    // Mốc thời gian xung "từ" cuối cùng (Web Speech fallback)

// --- ĐỒNG BỘ TỪNG TỪ bằng Word Boundary Timestamps từ edge-tts (Backend gửi kèm) ---
let wordTimings = [];          // [{word, start_ms, duration_ms}, ...]
let playbackStartCtxTime = null; // ctx.currentTime tại thời điểm source.start()
let wordCursor = 0;            // Con trỏ từ đang phát (tăng dần, không quay lại)

/**
 * Nhận danh sách mốc thời gian từng từ từ Backend (edge-tts WordBoundary).
 * Gọi TRƯỚC khi playVoice() để Bibo nhún chính xác 100% theo từng từ phát ra.
 */
export function setWordTimings(words) {
  wordTimings = Array.isArray(words) ? words : [];
  wordCursor = 0;
}

/** Thời điểm phát hiện tại của audio (ms), tính từ đồng hồ AudioContext. */
function getPlaybackTimeMs() {
  if (!audioContext || playbackStartCtxTime === null || !currentSource) return null;
  return (audioContext.currentTime - playbackStartCtxTime) * 1000;
}

/** Kiểm tra thời điểm `ms` có đang nằm TRONG một từ đang phát không. */
function isWordActiveAt(ms) {
  if (!wordTimings.length) return false;
  // Tua con trỏ tới vùng gần thời điểm hiện tại (words đã sắp xếp tăng dần)
  while (
    wordCursor < wordTimings.length - 1 &&
    wordTimings[wordCursor].start_ms + wordTimings[wordCursor].duration_ms < ms - 40
  ) {
    wordCursor += 1;
  }
  // Quét nhỏ quanh con trỏ để bắt đúng từ (trừ hao sai số ghép câu)
  for (let i = wordCursor; i < Math.min(wordCursor + 3, wordTimings.length); i += 1) {
    const w = wordTimings[i];
    if (ms >= w.start_ms - 30 && ms <= w.start_ms + w.duration_ms + 30) {
      return true;
    }
  }
  return false;
}

// Ngưỡng im lặng (noise gate): năng lượng dải giọng dưới mức này coi như KHOẢNG LẶNG
const SILENCE_GATE = 0.018;
// Dải tần giọng người nói (Hz): trầm nam ~100Hz đến âm sắc sáng ~3500Hz
const VOICE_BAND_LOW_HZ = 100;
const VOICE_BAND_HIGH_HZ = 3500;

/** Lấy (hoặc tạo) AudioContext dùng chung; tự resume nếu trình duyệt đang khóa autoplay. */
export function getSharedAudioContext() {
  if (!audioContext) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return null;
    audioContext = new AudioContextClass();
  }
  if (audioContext.state === "suspended") {
    audioContext.resume();
  }
  return audioContext;
}

/** Tạo AnalyserNode (chỉ 1 lần) và nối sẵn ra loa. */
function ensureAnalyser() {
  const ctx = getSharedAudioContext();
  if (!ctx) return null;
  if (!analyser) {
    analyser = ctx.createAnalyser();
    analyser.fftSize = 512; // Đủ độ phân giải để tách dải giọng nói 100–3500Hz
    analyser.smoothingTimeConstant = 0.4; // Mượt nhẹ, vẫn bám sát từng âm tiết
    analyser.connect(ctx.destination);
    freqData = new Uint8Array(analyser.frequencyBinCount);
  }
  return analyser;
}

/** Dừng giọng nói đang phát (cả audio Backend lẫn giọng trình duyệt) và reset mức miệng. */
export function stopVoice() {
  if (currentSource) {
    try {
      currentSource.onended = null; // Ngắt tay: không bắn sự kiện kết thúc nữa
      currentSource.stop();
    } catch {
      /* source đã dừng trước đó thì bỏ qua */
    }
    currentSource = null;
  }
  currentHandle = null;
  // Hủy cả giọng đọc dự phòng của trình duyệt nếu đang nói
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
  smoothedLevel = 0;
  wordPulseUntil = 0;
  wordTimings = [];
  playbackStartCtxTime = null;
  wordCursor = 0;
}

/**
 * Chuẩn hóa văn bản trước khi đọc bằng giọng trình duyệt:
 * - Gập chữ kiểu trang trí Unicode (Mathematical Alphanumeric Symbols như
 *   𝓒𝓗Ú𝓝𝓖, 𝐁𝐢𝐛𝐨 hoặc fullwidth ＢＩＢＯ) về chữ cái thông thường.
 * - Loại bỏ toàn bộ emoji/icon để giọng đọc không thốt tên icon ngớ ngẩn.
 */
export function normalizeForSpeech(text) {
  if (!text) return "";
  let normalized = "";
  for (const char of text) {
    const codePoint = char.codePointAt(0);
    if (codePoint >= 0x1d400 && codePoint <= 0x1d7ff) {
      // Chữ kiểu toán học: NFKC gập về đúng chữ cái/số gốc
      normalized += char.normalize("NFKC");
    } else if (codePoint >= 0xff01 && codePoint <= 0xff5e) {
      // Ký tự fullwidth -> ASCII thường
      normalized += String.fromCharCode(codePoint - 0xfee0);
    } else {
      normalized += char;
    }
  }
  // Bỏ emoji/icon (🎉, 🎂, 🐥...) khỏi chuỗi đọc
  normalized = normalized.replace(
    /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B50}\u{2728}\u{203C}\u{2049}\u{FE0F}]/gu,
    " ",
  );
  return normalized.replace(/\s+/g, " ").trim();
}

// Thông số giọng trình duyệt tương ứng với 2 nhân cách giọng của Bibo
const BROWSER_VOICE_PROFILES = {
  // Hồ sơ giọng đọc dự phòng bằng trình duyệt: giữ TỰ NHIÊN, KHÔNG hạ pitch giả giọng nam
  // (giọng nam thật do Backend edge-tts vi-VN-NamMinhNeural / Gemini Charon đảm nhiệm;
  // trình duyệt chỉ đọc thay khi mọi lớp Backend đều lỗi mạng).
  "vi-VN-HoaiMyNeural": { pitch: 1.05, rate: 1.0 }, // Chị Bibo: giọng trong trẻo, vui vẻ
  "vi-VN-NamMinhNeural": { pitch: 0.95, rate: 1.0 }, // Anh Bibo: trầm ấm, tốc độ tự nhiên
};

// Cache danh sách giọng của trình duyệt: getVoices() trên Windows/Chrome nạp
// BẤT ĐỒNG BỘ — lần gọi đầu thường trả về mảng rỗng khiến "Anh Bibo" bị câm.
// Bắt buộc đăng ký onvoiceschanged để nạp lại ngay khi trình duyệt sẵn sàng.
let cachedVoices = [];
function loadVoices() {
  try {
    cachedVoices = window.speechSynthesis.getVoices() || [];
  } catch {
    cachedVoices = [];
  }
}
if (typeof window !== "undefined" && "speechSynthesis" in window) {
  loadVoices();
  window.speechSynthesis.onvoiceschanged = loadVoices;
}

/** Tìm voice tiếng Việt của trình duyệt khớp giới tính giọng đã chọn (nếu có). */
function pickBrowserVoice(voiceId) {
  try {
    if (!cachedVoices.length) loadVoices(); // nạp lại nếu cache còn rỗng
    const viVoices = cachedVoices.filter((v) =>
      (v.lang || "").toLowerCase().startsWith("vi"),
    );
    if (!viVoices.length) return null;
    if (voiceId === "vi-VN-NamMinhNeural") {
      // "Anh Bibo": CHỈ chấp nhận voice NAM tiếng Việt thật ("Microsoft NamMinh
      // Online (Natural) - Vietnamese (Vietnam)" trên Windows). TUYỆT ĐỐI không
      // chọn đại một voice vi-VN (thường là HoaiMy nữ) rồi gọi đó là giọng nam —
      // trả null để Frontend hiển thị "Anh Bibo tạm thời chưa sẵn sàng".
      return (
        viVoices.find((v) => /namminh/i.test(v.name)) ||
        viVoices.find((v) => /nam/i.test(v.name)) ||
        viVoices.find((v) => /minh/i.test(v.name)) ||
        viVoices.find((v) => /male|an\b/i.test(v.name) && !/female/i.test(v.name)) ||
        null
      );
    }
    // "Chị Bibo": ưu tiên voice nữ tiếng Việt (HoaiMy / "Nữ" / Nu / Female)
    return (
      viVoices.find((v) => /hoaimy/i.test(v.name)) ||
      viVoices.find((v) => /hoai|my\b|nữ|\bnu\b|female/i.test(v.name)) ||
      viVoices[0]
    );
  } catch {
    return null;
  }
}

/**
 * Kiểm tra trình duyệt có sẵn giọng NAM tiếng Việt thật không (dùng cho quyết
 * định hiển thị "Anh Bibo tạm thời chưa sẵn sàng" thay vì giả giọng nam).
 */
export function hasMaleVietnameseVoice() {
  return pickBrowserVoice("vi-VN-NamMinhNeural") !== null;
}

/**
 * CỨU CÁNH KHI mọi lớp TTS Backend thất bại: đọc bằng Web Speech API của trình duyệt.
 *
 * ĐỒNG BỘ TỪNG TỪ: lắng nghe utterance.onboundary (event.name === 'word') để tạo
 * xung nhún ngắn ~140ms đúng lúc từng từ được đọc — hết xung thì Bibo đứng yên.
 *
 * @param {string} text - Câu trả lời cần đọc
 * @param {string} voiceId - Mã giọng bé đang chọn
 * @returns {SpeechSynthesisUtterance|null} utterance để App gắn onend/onerror
 */
export function speakBrowserVoice(text, voiceId) {
  if (!("speechSynthesis" in window) || !text) return null;
  const cleanText = normalizeForSpeech(text); // Lọc chữ kiểu & emoji trước khi đọc
  if (!cleanText) return null;
  window.speechSynthesis.cancel(); // Dừng mọi câu đang đọc dở
  const profile =
    BROWSER_VOICE_PROFILES[voiceId] || BROWSER_VOICE_PROFILES["vi-VN-HoaiMyNeural"];
  const utterance = new SpeechSynthesisUtterance(cleanText);
  utterance.lang = "vi-VN"; // Giọng tiếng Việt của trình duyệt
  utterance.rate = profile.rate;
  utterance.pitch = profile.pitch;
  // Nếu trình duyệt có voice tiếng Việt đúng giới tính (nam/nữ) thì gán luôn
  const matchedVoice = pickBrowserVoice(voiceId);
  if (matchedVoice) utterance.voice = matchedVoice;

  // XUNG TỪNG TỪ: mỗi lần bắt đầu đọc 1 từ -> đặt xung nhún ~140ms.
  // (Giữ lại handler onend/onerror mà App gắn sau bằng cách không đụng vào chúng.)
  utterance.onboundary = (event) => {
    if (event.name === "word") {
      wordPulseUntil = performance.now() + 140;
    }
  };

  window.speechSynthesis.speak(utterance);
  return utterance;
}

/**
 * Phát giọng Bibo từ Base64 Data URL (MP3 hoặc WAV) bằng Web Audio API thuần:
 * fetch -> decodeAudioData -> AudioBufferSourceNode -> AnalyserNode -> loa.
 *
 * Trả về NGAY một handle đồng bộ để App gắn sự kiện:
 *   handle.onended = fn  (gọi khi phát xong hoặc bị dừng)
 *   handle.onerror = fn  (gọi khi decode/phát lỗi)
 *   handle.stop()        (dừng phát)
 *
 * @param {string} dataUrl - "data:audio/mp3;base64,..." hoặc "data:audio/wav;base64,..."
 */
export function playVoice(dataUrl) {
  const ctx = getSharedAudioContext();
  const analyserNode = ensureAnalyser();
  stopVoice();

  const handle = {
    onended: null,
    onerror: null,
    stop() {
      stopVoice();
    },
  };
  currentHandle = handle;

  if (!ctx || !analyserNode) {
    // Không có Web Audio (hiếm gặp) -> báo lỗi để App dùng giọng trình duyệt
    setTimeout(() => handle.onerror?.(), 0);
    return handle;
  }

  (async () => {
    try {
      // Data URL là same-origin nên fetch + decodeAudioData an toàn tuyệt đối,
      // KHÔNG bị lỗi CORS khiến AnalyserNode trả toàn số 0 như <audio> ngoài domain
      const response = await fetch(dataUrl);
      const arrayBuffer = await response.arrayBuffer();
      const audioBuffer = await ctx.decodeAudioData(arrayBuffer);

      if (currentHandle !== handle) return; // Đã bị thay bởi bản mới hơn

      const source = ctx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(analyserNode); // analyser SINGLETON đã nối sẵn ra loa
      currentSource = source;
      // Đồng hồ tham chiếu để suy ra "đang phát tới mili giây thứ mấy"
      playbackStartCtxTime = ctx.currentTime;
      wordCursor = 0;

      source.onended = () => {
        if (currentHandle === handle) {
          currentSource = null;
          currentHandle = null;
          playbackStartCtxTime = null;
        }
        smoothedLevel = 0; // Nói xong -> mức về 0 ngay, Bibo đứng yên
        handle.onended?.();
      };

      source.start();
    } catch (error) {
      console.warn("Không phát được audio từ Backend:", error);
      if (currentHandle === handle) {
        currentHandle = null;
      }
      handle.onerror?.(error);
    }
  })();

  return handle;
}

/**
 * Đọc mức năng lượng GIỌNG NÓI hiện tại (0.0 -> 1.0):
 *
 * - Phân tích miền TẦN SỐ, chỉ lấy dải giọng người 100Hz–3500Hz (loại nhiễm nền,
 *   tiếng nhạc trầm/chuông gây nhún giả).
 * - CỔNG IM LẶNG (noise gate): dưới ngưỡng -> trả về đúng 0, Bibo đứng yên tuyệt đối
 *   trong khoảng nghỉ dấu câu / giữa các từ / lúc lấy hơi.
 * - Attack tức thì (âm tiết vừa phát ra là nhún ngay), release mềm 0.75/khung hình
 *   (~100ms) — tiếng Việt đơn âm tiết nên mỗi tiếng tạo đúng MỘT nhịp nhún rõ rệt.
 * - Trường hợp giọng trình duyệt (không qua được AnalyserNode): dùng xung
 *   word-boundary 140ms thay thế.
 */
export function getMouthLevel() {
  // --- Kênh 0 (CHÍNH XÁC NHẤT): Word Boundary Timestamps từ edge-tts ---
  // Đang ở trong một từ -> 1 (nhún); giữa hai từ / khoảng lặng -> 0 (đứng yên).
  const playbackMs = getPlaybackTimeMs();
  if (playbackMs !== null && wordTimings.length > 0) {
    return isWordActiveAt(playbackMs) ? 1 : 0;
  }

  // --- Kênh 1: audio Backend qua AnalyserNode (năng lượng dải giọng thời gian thực) ---
  if (analyser && freqData && currentSource) {
    analyser.getByteFrequencyData(freqData);

    const ctx = audioContext;
    const binHz = ctx.sampleRate / analyser.fftSize;
    const lowBin = Math.max(1, Math.floor(VOICE_BAND_LOW_HZ / binHz));
    const highBin = Math.min(freqData.length - 1, Math.ceil(VOICE_BAND_HIGH_HZ / binHz));

    let sum = 0;
    for (let i = lowBin; i <= highBin; i += 1) {
      sum += freqData[i];
    }
    const rawLevel = sum / ((highBin - lowBin + 1) * 255);

    // Cổng im lặng: khoảng nghỉ -> về 0 NGAY LẬP TỨC (đứng yên hoàn toàn)
    if (rawLevel < SILENCE_GATE) {
      smoothedLevel = 0;
      return 0;
    }

    // Khuếch đại vừa đủ để nhịp nhún rõ ràng theo từng âm tiết
    const boosted = Math.min(1, rawLevel * 4.5);
    // Attack tức thì / release mềm (~100ms ở 60fps)
    smoothedLevel = boosted > smoothedLevel ? boosted : smoothedLevel * 0.75;
    return smoothedLevel;
  }

  // --- Kênh 2: giọng trình duyệt -> xung theo từng TỪ (word boundary 140ms) ---
  if (performance.now() < wordPulseUntil) {
    return 0.85; // Xung nhún ngắn, đủ rõ
  }

  // Không có gì đang phát -> 0 tuyệt đối
  smoothedLevel = 0;
  return 0;
}
