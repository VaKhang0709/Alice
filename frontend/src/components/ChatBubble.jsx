/**
 * ChatBubble - Bong bóng chat vui nhộn cho từng tin nhắn của bé và của Bibo.
 *
 * Props:
 * - message: { id, role: "user" | "bibo", text, audio, toolsUsed, isError }
 * - onReplayAudio: hàm phát lại giọng nói của Bibo cho tin nhắn này
 */

import { Volume2 } from "lucide-react";
import SongPlayerCard from "./SongPlayerCard";
import { renderMessageText } from "../utils/formatMessage";

// Biểu tượng dễ thương cho từng công cụ Bibo đã dùng để trả lời
const TOOL_BADGES = {
  calculate_math: { icon: "🧮", label: "Bibo vừa tính toán" },
  get_current_time: { icon: "⏰", label: "Bibo vừa xem giờ" },
  search_vietnamese_wikipedia: { icon: "📚", label: "Bibo vừa tra Wikipedia" },
  get_current_weather: { icon: "🌦️", label: "Bibo vừa xem thời tiết" },
};

export default function ChatBubble({ message, onReplayAudio, onReplayText }) {
  const isUser = message.role === "user";

  return (
    <div className={`bubble-in flex w-full ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`flex max-w-[85%] items-end gap-2 sm:max-w-[75%] ${
          isUser ? "flex-row-reverse" : "flex-row"
        }`}
      >
        {/* Avatar nhỏ tròn của từng bên */}
        <div
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-2xl shadow-md ${
            isUser ? "bg-sky-300" : "float-slow bg-amber-300"
          }`}
          aria-hidden="true"
        >
          {isUser ? "🧒" : "🐥"}
        </div>

        <div
          className={`rounded-3xl px-5 py-3 text-lg leading-relaxed shadow-md backdrop-blur-sm sm:text-xl ${
            isUser
              ? "rounded-br-md bg-sky-400/90 text-white"
              : message.isError
                ? "rounded-bl-md border-2 border-rose-300 bg-rose-50/85 text-rose-700"
                : "rounded-bl-md border-2 border-amber-300/80 bg-white/75 text-slate-700"
          }`}
        >
          {/* Nội dung tin nhắn (giữ nguyên xuống dòng) */}
          <p className="whitespace-pre-wrap">{message.text}</p>

          {/* Thẻ phát nhạc YouTube mini khi Bibo vừa hát/mở bài hát cho bé */}
          {!isUser && message.songQuery && (
            <SongPlayerCard
              songQuery={message.songQuery}
              replyText={message.text} // quét lời bài hát để khớp ĐÚNG video
            />
          )}

          {/* Huy hiệu nhỏ cho biết Bibo đã dùng công cụ nào */}
          {!isUser && message.toolsUsed?.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {message.toolsUsed.map((tool) => {
                const badge = TOOL_BADGES[tool];
                if (!badge) return null;
                return (
                  <span
                    key={tool}
                    className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-700"
                  >
                    <span aria-hidden="true">{badge.icon}</span> {badge.label}
                  </span>
                );
              })}
            </div>
          )}

          {/* Nút nghe lại giọng Bibo: có audio thì phát lại audio,
              không có audio thì đọc lại bằng giọng trình duyệt */}
          {!isUser && !message.isError && (message.audio || onReplayText) && (
            <button
              type="button"
              onClick={() =>
                message.audio
                  ? onReplayAudio(message.audio, message.ttsWords)
                  : onReplayText(message.text)
              }
              className="mt-2 inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-sky-100 px-3 py-1 text-sm font-bold text-sky-700 transition-colors hover:bg-sky-200 active:scale-95"
              aria-label="Nghe lại giọng Bibo"
            >
              <Volume2 size={16} strokeWidth={2.5} aria-hidden="true" /> Nghe lại
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
