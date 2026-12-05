/**
 * StatusIndicator - Dòng trạng thái sinh động cho bé biết Bibo đang làm gì.
 *
 * Props:
 * - status: "idle" | "listening" | "thinking"
 * - speechSupported: trình duyệt có hỗ trợ nhận diện giọng nói hay không
 */
export default function StatusIndicator({ status, speechSupported }) {
  if (status === "listening") {
    return (
      <p className="flex animate-pulse items-center justify-center gap-2 text-lg font-bold text-rose-600">
        <span aria-hidden="true">🎤</span> Đang lắng nghe bé nói... Bé nói to rõ nhé!
      </p>
    );
  }

  if (status === "thinking") {
    return (
      <p className="flex items-center justify-center gap-2 text-lg font-bold text-violet-600">
        <span aria-hidden="true">🤔</span> Bibo đang suy nghĩ
        <span className="flex gap-1" aria-hidden="true">
          {[0, 1, 2].map((index) => (
            <span
              key={index}
              className="dot-bounce inline-block h-2 w-2 rounded-full bg-violet-500"
              style={{ animationDelay: `${index * 0.18}s` }}
            />
          ))}
        </span>
      </p>
    );
  }

  // Trạng thái rảnh: hướng dẫn bé cách chơi
  return (
    <p className="text-center text-lg font-semibold text-slate-500">
      {speechSupported ? (
        <>
          Bấm nút <span aria-hidden="true">🎤</span> để <strong>nói</strong>, hoặc{" "}
          <strong>gõ chữ</strong> bên dưới rồi gửi cho Bibo nhé!
        </>
      ) : (
        <>
          Trình duyệt này chưa hỗ trợ nói chuyện bằng giọng nói. Bé hãy dùng{" "}
          <strong>Chrome / Edge</strong>, hoặc gõ chữ bên dưới nhé!
        </>
      )}
    </p>
  );
}
