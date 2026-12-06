/**
 * bgm.js - Nhạc nền (BGM) thông minh tạo bằng Web Audio API (không cần file nhạc).
 *
 * QUY TẮC BẬT/TẮT (theo thiết kế sản phẩm):
 *   - CHỈ phát khi Bibo KỂ CHUYỆN (mood "gentle") hoặc HÁT (mood "playful").
 *   - TẮT khi Bibo nói chuyện thường, giải toán, báo thời tiết, tra Wikipedia...
 *
 * 2 thể loại nhạc nền:
 *   - "gentle": hộp âm nhạc êm dịu (truyện cổ tích, ru ngủ) — nốt chậm, âm tam giác.
 *   - "playful": marimba vui nhộn (truyện phiêu lưu, bài hát thiếu nhi) — nhịp nhanh rộn ràng.
 *
 * Âm lượng ducking ở mức ~22% (20-30%) để không bao giờ át giọng nói của Bibo.
 */

import { getSharedAudioContext } from "./audioAnalyzer";

const BGM_VOLUME = 0.22; // Ducking 22%: đủ ấm áp, không lấn giọng Bibo

// --- 2 bản giai điệu ---
const MOODS = {
  // Hộp âm nhạc êm dịu: thang C major pentatonic, nhịp chậm ~125 nốt/phút
  gentle: {
    noteSeconds: 0.48,
    oscType: "triangle",
    decaySeconds: 1.2,
    melody: [
      523.25, 659.25, 783.99, 659.25,
      880.0, 783.99, 659.25, 587.33,
      523.25, 587.33, 659.25, 587.33,
      523.25, 440.0, 523.25, 587.33,
    ],
    bass: [261.63, 196.0, 220.0, 174.61],
    bassVolume: 0.5,
  },
  // Marimba vui nhộn: nhịp nhanh ~180 nốt/phút, giai điệu nhảy cóc rộn ràng
  playful: {
    noteSeconds: 0.33,
    oscType: "sine",
    decaySeconds: 0.55,
    melody: [
      523.25, 523.25, 783.99, 783.99,
      880.0, 880.0, 783.99, 783.99,
      698.46, 698.46, 659.25, 659.25,
      587.33, 587.33, 523.25, 659.25,
    ],
    bass: [261.63, 261.63, 349.23, 392.0],
    bassVolume: 0.45,
  },
};

let bgmGain = null; // Gain tổng của BGM (để fade in/out + ducking)
let bgmTimer = null; // Đồng hồ gọi từng nốt
let noteIndex = 0; // Vị trí nốt hiện tại trong giai điệu
let bgmContext = null; // AudioContext đang dùng
let currentMood = null; // "gentle" | "playful" đang phát

/** Phát 1 nốt nhạc: bao hình attack nhanh + decay ngân dài (kiểu hộp âm nhạc/marimba). */
function playNote(frequency, mood, volumeScale = 1) {
  if (!bgmContext || !bgmGain) return;
  const now = bgmContext.currentTime;

  const osc = bgmContext.createOscillator();
  osc.type = mood.oscType;
  osc.frequency.value = frequency;

  const envelope = bgmContext.createGain();
  envelope.gain.setValueAtTime(0.0001, now);
  envelope.gain.exponentialRampToValueAtTime(0.9 * volumeScale, now + 0.015);
  envelope.gain.exponentialRampToValueAtTime(0.0001, now + mood.decaySeconds);

  osc.connect(envelope);
  envelope.connect(bgmGain);
  osc.start(now);
  osc.stop(now + mood.decaySeconds + 0.05);
}

/**
 * Bắt đầu nhạc nền theo thể loại, fade-in êm tới mức ducking ~22%.
 * Gọi lại với mood khác trong khi đang phát -> chuyển giai điệu mượt mà.
 *
 * @param {"gentle"|"playful"} mood - "gentle" cho truyện cổ tích, "playful" cho hát/phiêu lưu
 */
export function startBgm(mood = "gentle") {
  const moodConfig = MOODS[mood] || MOODS.gentle;
  const ctx = getSharedAudioContext();
  if (!ctx) return;

  // Đang phát đúng mood rồi -> không làm gì
  if (bgmTimer && currentMood === mood) return;

  // Đang phát mood khác -> dừng giai điệu cũ, chuyển sang giai điệu mới
  if (bgmTimer) {
    clearInterval(bgmTimer);
    bgmTimer = null;
  }

  bgmContext = ctx;
  currentMood = mood;

  if (!bgmGain) {
    bgmGain = ctx.createGain();
    bgmGain.gain.setValueAtTime(0.0001, ctx.currentTime);
    bgmGain.connect(ctx.destination);
  }
  // Fade-in / duck về đúng mức 22% trong 1.2 giây — không giật mình
  bgmGain.gain.cancelScheduledValues(ctx.currentTime);
  bgmGain.gain.setValueAtTime(Math.max(bgmGain.gain.value, 0.0001), ctx.currentTime);
  bgmGain.gain.exponentialRampToValueAtTime(BGM_VOLUME, ctx.currentTime + 1.2);

  noteIndex = 0;
  bgmTimer = setInterval(() => {
    playNote(moodConfig.melody[noteIndex % moodConfig.melody.length], moodConfig);
    // Mỗi 4 nốt thêm 1 nốt trầm đệm cho ấm áp
    if (noteIndex % 4 === 0) {
      playNote(
        moodConfig.bass[(noteIndex / 4) % moodConfig.bass.length],
        moodConfig,
        moodConfig.bassVolume,
      );
    }
    noteIndex += 1;
  }, moodConfig.noteSeconds * 1000);
}

/** Tắt nhạc nền, fade-out mượt trong ~1.4 giây rồi dọn dẹp tài nguyên. */
export function stopBgm() {
  if (bgmTimer) {
    clearInterval(bgmTimer);
    bgmTimer = null;
  }
  currentMood = null;
  if (bgmGain && bgmContext) {
    const gainNode = bgmGain;
    const now = bgmContext.currentTime;
    gainNode.gain.cancelScheduledValues(now);
    gainNode.gain.setValueAtTime(Math.max(gainNode.gain.value, 0.0001), now);
    gainNode.gain.exponentialRampToValueAtTime(0.0001, now + 1.4);
    // Ngắt hẳn kết nối sau khi fade xong để giải phóng tài nguyên
    setTimeout(() => gainNode.disconnect(), 1600);
  }
  bgmGain = null;
}
