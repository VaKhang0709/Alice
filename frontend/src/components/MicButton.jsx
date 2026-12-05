import { Mic } from "lucide-react";

/**
 * MicButton - Nút micro to tròn, rực rỡ cho bé bấm để nói chuyện với Bibo.
 *
 * Props:
 * - isListening: đang ở trạng thái lắng nghe giọng nói hay không
 * - disabled: khóa nút khi Bibo đang suy nghĩ trả lời
 * - onClick: hàm xử lý khi bé bấm nút
 */
export default function MicButton({ isListening, disabled, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={isListening ? "Bibo đang nghe bé nói" : "Bấm để nói chuyện với Bibo"}
      className={`
        relative flex h-24 w-24 items-center justify-center rounded-full
        text-4xl text-white shadow-xl transition-all duration-200 select-none
        focus:outline-none focus-visible:ring-4 focus-visible:ring-amber-300
        ${
          isListening
            ? "mic-pulse-ring scale-110 bg-gradient-to-br from-rose-500 to-red-500"
            : "bg-gradient-to-br from-pink-400 to-rose-400 hover:scale-105 active:scale-95"
        }
        ${disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"}
      `}
    >
      {isListening ? (
        /* 5 cột sóng âm nhảy múa thể hiện trạng thái "đang nghe" */
        <span className="flex h-10 items-center gap-1.5" aria-hidden="true">
          {[0, 1, 2, 3, 4].map((index) => (
            <span
              key={index}
              className="wave-bar block h-10 w-2 rounded-full bg-white"
              style={{ animationDelay: `${index * 0.12}s` }}
            />
          ))}
        </span>
      ) : (
        <Mic size={38} strokeWidth={2.4} aria-hidden="true" />
      )}
    </button>
  );
}
