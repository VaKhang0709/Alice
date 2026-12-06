/**
 * audioAnalyzer.js - Bộ phát giọng nói Bibo + phân tích biên độ âm thanh thời gian thực.
 *
 * Luồng âm thanh:  HTMLAudioElement (từ audio_base64)
 *                  -> MediaElementAudioSourceNode
 *                  -> AnalyserNode (đo biên độ để lip-sync)
 *                  -> Loa (destination)
 *
 * Avatar3D gọi getMouthLevel() mỗi khung hình (requestAnimationFrame qua useFrame)
 * để biết Bibo đang "nói to" cỡ nào và nhép miệng tương ứng.
 */

let audioContext = null;   // AudioContext dùng chung cho cả app (cả sound.js)
let analyser = null;       // Bộ phân tích âm thanh
let timeDomainData = null; // Mảng đệm dữ liệu dạng sóng
let currentAudio = null;   // Thẻ <audio> đang phát
let smoothedLevel = 0;     // Biên độ đã làm mượt (chống giật)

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
    analyser.fftSize = 128; // Đủ mịn để bắt nhịp nói, nhẹ CPU
    analyser.smoothingTimeConstant = 0.55;
    analyser.connect(ctx.destination);
    timeDomainData = new Uint8Array(analyser.fftSize);
  }
  return analyser;
}

/** Dừng giọng nói đang phát (cả audio edge-tts lẫn giọng trình duyệt) và reset mức miệng. */
export function stopVoice() {
  if (currentAudio) {
    currentAudio.pause();
    currentAudio = null;
  }
  // Hủy cả giọng đọc dự phòng của trình duyệt nếu đang nói
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
  smoothedLevel = 0;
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
  // (giọng nam thật do Backend edge-tts vi-VN-NamMinhNeural đảm nhiệm; trình duyệt chỉ
  // đọc thay khi cả edge-tts lẫn gTTS đều lỗi mạng).
  "vi-VN-HoaiMyNeural": { pitch: 1.05, rate: 1.0 }, // Chị Bibo: giọng trong trẻo, vui vẻ
  "vi-VN-NamMinhNeural": { pitch: 1.0, rate: 0.95 }, // Anh Bibo: tự nhiên, không pitch-shift
};

/** Tìm voice tiếng Việt của trình duyệt khớp giới tính giọng đã chọn (nếu có). */
function pickBrowserVoice(voiceId) {
  try {
    const viVoices = window.speechSynthesis
      .getVoices()
      .filter((v) => (v.lang || "").toLowerCase().startsWith("vi"));
    if (!viVoices.length) return null;
    if (voiceId === "vi-VN-NamMinhNeural") {
      // Ưu tiên voice NAM tiếng Việt (ví dụ "Microsoft NamMinh Online...") nếu có
      return (
        viVoices.find((v) => /nam/i.test(v.name)) ||
        viVoices.find((v) => /\bmale\b/i.test(v.name) && !/female/i.test(v.name)) ||
        viVoices[0]
      );
    }
    // Chị Bibo: ưu tiên voice nữ tiếng Việt (HoaiMy / "Nữ" / Female)
    return (
      viVoices.find((v) => /hoai|my\b|nữ|female/i.test(v.name)) || viVoices[0]
    );
  } catch {
    return null;
  }
}

/**
 * CỨU CÁNH KHI edge-tts THẤT BẠI: đọc câu trả lời bằng Web Speech API của
 * chính trình duyệt (không cần mạng tới Microsoft), đảm bảo Bibo luôn "có tiếng".
 *
 * Lưu ý: giọng này KHÔNG đi qua AnalyserNode nên getMouthLevel() không đo được
 * biên độ thật — Avatar3D sẽ tự GIẢ LẬP nhịp ríu rít khi đang speaking.
 *
 * @param {string} text - Câu trả lời cần đọc
 * @param {string} voiceId - Mã giọng bé đang chọn ("vi-VN-HoaiMyNeural" / "vi-VN-NamMinhNeural")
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
  window.speechSynthesis.speak(utterance);
  return utterance;
}

/**
 * Phát giọng Bibo từ chuỗi Base64 Data URL, đồng thời nối qua AnalyserNode
 * để phục vụ lip-sync. Trả về thẻ audio để App gắn sự kiện onended.
 * @param {string} dataUrl - "data:audio/mp3;base64,..."
 * @returns {HTMLAudioElement}
 */
export function playVoice(dataUrl) {
  const ctx = getSharedAudioContext();
  const analyserNode = ensureAnalyser();
  stopVoice();

  const audio = new Audio(dataUrl);
  currentAudio = audio;

  if (ctx && analyserNode) {
    try {
      // Data URL là same-origin nên an toàn tuyệt đối với Web Audio (không lỗi CORS)
      const source = ctx.createMediaElementSource(audio);
      source.connect(analyserNode);
    } catch {
      /* Nếu không nối được thì vẫn phát âm thanh bình thường, chỉ thiếu lip-sync */
    }
  }

  audio.play().catch(() => {});
  return audio;
}

/**
 * Đọc mức "mở miệng" hiện tại (0.0 -> 1.0) từ biên độ âm thanh đang phát.
 * Dùng RMS (Root Mean Square) trên tín hiệu dạng sóng + làm mượt attack/release
 * để miệng mở nhanh theo tiếng nói nhưng khép lại mềm mại, tự nhiên.
 */
export function getMouthLevel() {
  // Không có audio đang phát -> miệng khép dần về 0
  if (!analyser || !timeDomainData || !currentAudio || currentAudio.paused) {
    smoothedLevel *= 0.7;
    return smoothedLevel < 0.02 ? 0 : smoothedLevel;
  }

  analyser.getByteTimeDomainData(timeDomainData);

  // Tính RMS: trung bình bình phương biên độ quanh mức giữa (128)
  let sumSquares = 0;
  for (let i = 0; i < timeDomainData.length; i += 1) {
    const centered = (timeDomainData[i] - 128) / 128;
    sumSquares += centered * centered;
  }
  const rms = Math.sqrt(sumSquares / timeDomainData.length);

  // Khuếch đại vừa đủ để miệng mở rõ ràng khi Bibo nói
  const rawLevel = Math.min(1, rms * 3.2);

  // Attack nhanh (mở ngay khi có tiếng), release mềm (khép từ từ)
  smoothedLevel = Math.max(rawLevel, smoothedLevel * 0.65);
  return smoothedLevel;
}
