/**
 * bgm.js - Nhạc nền (BGM) kiểu "hộp âm nhạc thiếu nhi" tạo hoàn toàn bằng
 * Web Audio API: giai điệu pentatonic nhẹ nhàng, không cần file nhạc ngoài.
 *
 * - startBgm(): fade-in êm tới ~13% âm lượng khi Bibo bắt đầu nói/kể/hát.
 * - stopBgm(): fade-out mượt khi Bibo nói xong.
 */

import { getSharedAudioContext } from "./audioAnalyzer";

const BGM_VOLUME = 0.13; // 12-15% theo thiết kế: đủ ấm áp, không lấn giọng Bibo
const NOTE_SECONDS = 0.42; // nhịp nhẹ nhàng ~140 note/phút

// Giai điệu hộp âm nhạc: thang C major pentatonic (C5 D5 E5 G5 A5), vui vẻ hiền hòa
const MELODY = [
  523.25, 659.25, 783.99, 659.25,
  880.0, 783.99, 659.25, 587.33,
  523.25, 587.33, 659.25, 587.33,
  523.25, 440.0, 523.25, 587.33,
];
// Nốt trầm đệm mỗi nhịp 4 (C4, G3, A3, F3) cho ấm
const BASS = [261.63, 196.0, 220.0, 174.61];

let bgmGain = null; // Gain tổng của BGM (để fade in/out)
let bgmTimer = null; // Đồng hồ gọi từng nốt
let noteIndex = 0; // Vị trí nốt hiện tại trong giai điệu
let bgmContext = null; // AudioContext đang dùng

/** Phát 1 nốt "hộp âm nhạc": tam giác + bao hình decay nhanh, ngân nhẹ. */
function playMusicBoxNote(frequency, volumeScale = 1) {
  if (!bgmContext || !bgmGain) return;
  const now = bgmContext.currentTime;

  const osc = bgmContext.createOscillator();
  osc.type = "triangle";
  osc.frequency.value = frequency;

  const envelope = bgmContext.createGain();
  envelope.gain.setValueAtTime(0.0001, now);
  envelope.gain.exponentialRampToValueAtTime(0.9 * volumeScale, now + 0.015);
  envelope.gain.exponentialRampToValueAtTime(0.0001, now + 1.1); // ngân rồi tắt dần

  osc.connect(envelope);
  envelope.connect(bgmGain);
  osc.start(now);
  osc.stop(now + 1.15);
}

/** Bắt đầu nhạc nền, fade-in êm tới mức âm lượng thiết kế. */
export function startBgm() {
  const ctx = getSharedAudioContext();
  if (!ctx || bgmTimer) return; // đã chạy rồi thì thôi
  bgmContext = ctx;

  bgmGain = ctx.createGain();
  bgmGain.gain.setValueAtTime(0.0001, ctx.currentTime);
  // Fade-in từ từ trong 1.2 giây — không giật mình
  bgmGain.gain.exponentialRampToValueAtTime(BGM_VOLUME, ctx.currentTime + 1.2);
  bgmGain.connect(ctx.destination);

  noteIndex = 0;
  bgmTimer = setInterval(() => {
    playMusicBoxNote(MELODY[noteIndex % MELODY.length]);
    // Mỗi 4 nốt thêm 1 nốt trầm đệm cho ấm áp
    if (noteIndex % 4 === 0) {
      playMusicBoxNote(BASS[(noteIndex / 4) % BASS.length], 0.55);
    }
    noteIndex += 1;
  }, NOTE_SECONDS * 1000);
}

/** Tắt nhạc nền, fade-out mượt trong ~1.4 giây rồi dọn dẹp. */
export function stopBgm() {
  if (bgmTimer) {
    clearInterval(bgmTimer);
    bgmTimer = null;
  }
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
