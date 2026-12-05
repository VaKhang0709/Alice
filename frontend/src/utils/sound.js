/**
 * sound.js - Âm thanh phản hồi TỨC THÌ cho bé bằng Web Audio API.
 *
 * Không cần file âm thanh nào — "bíp" được tổng hợp trực tiếp bằng oscillator,
 * nên phát ngay lập tức (0ms tải) để bé biết hệ thống đã nhận lệnh.
 */

let audioContext = null;

/** Lấy (hoặc tạo) AudioContext dùng chung; tự resume nếu trình duyệt đang tạm khóa. */
function getAudioContext() {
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

/**
 * Phát một nốt nhạc hình sin ngắn, êm tai.
 * @param {number} frequency - Tần số (Hz). Cao = trong trẻo.
 * @param {number} duration - Độ dài nốt (giây).
 * @param {number} delay - Trễ trước khi phát (giây) để xếp chồng giai điệu.
 */
function playTone(frequency, duration, delay = 0) {
  try {
    const ctx = getAudioContext();
    if (!ctx) return;

    const startAt = ctx.currentTime + delay;
    const oscillator = ctx.createOscillator();
    const volume = ctx.createGain();

    oscillator.type = "sine";
    oscillator.frequency.value = frequency;

    // Đường bao âm lượng: lên nhanh rồi tắt dần mềm (tránh tiếng "tách" khó chịu)
    volume.gain.setValueAtTime(0.0001, startAt);
    volume.gain.exponentialRampToValueAtTime(0.18, startAt + 0.02);
    volume.gain.exponentialRampToValueAtTime(0.0001, startAt + duration);

    oscillator.connect(volume).connect(ctx.destination);
    oscillator.start(startAt);
    oscillator.stop(startAt + duration + 0.05);
  } catch {
    /* Nếu trình duyệt chặn âm thanh thì bỏ qua — không ảnh hưởng trải nghiệm chat */
  }
}

/** "Bíp!" nhẹ khi bé bấm micro / vừa dứt lời / bấm gửi — báo hệ thống đã nhận lệnh. */
export function playBlip() {
  playTone(880, 0.15);
}

/** "Ting-tong" vui vẻ khi Bibo vừa trả lời xong. */
export function playPop() {
  playTone(660, 0.12);
  playTone(990, 0.2, 0.1);
}
