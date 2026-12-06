/**
 * SongPlayerCard.jsx - Thẻ phát nhạc thiếu nhi nhỏ gọn nhúng YouTube.
 *
 * Khi bé yêu cầu "Mở bài hát ..." / "Hát bài ...", Backend trả về `song_query`
 * và Frontend hiển thị thẻ này ngay trong khung chat: bé vừa nghe Bibo giới thiệu
 * vừa bấm Play để thưởng thức trọn vẹn bài hát trên YouTube.
 *
 * Dùng chế độ embed tìm kiếm (listType=search) — KHÔNG cần YouTube API key.
 */

import { useState } from "react";
import { Music, Play } from "lucide-react";

/**
 * @param {object} props
 * @param {string} props.songQuery - Tên bài hát (ví dụ: "Một con vịt")
 */
export default function SongPlayerCard({ songQuery }) {
  const [isPlaying, setIsPlaying] = useState(false);

  // Nhúng kết quả tìm kiếm YouTube: tự phát bài đầu tiên khớp nhất, kèm từ khóa
  // "nhạc thiếu nhi" để kết quả luôn an toàn & phù hợp với trẻ em
  const embedUrl = `https://www.youtube.com/embed?listType=search&list=${encodeURIComponent(
    `${songQuery} nhạc thiếu nhi`,
  )}&rel=0`;

  return (
    <div className="mt-2 overflow-hidden rounded-2xl border-2 border-pink-200 bg-gradient-to-br from-pink-50 to-amber-50 shadow-sm">
      {/* Dòng tiêu đề của thẻ nhạc */}
      <div className="flex items-center gap-2 px-3 py-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-pink-400 text-white">
          <Music className="h-4 w-4" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-bold text-pink-700">{songQuery}</p>
          <p className="text-xs text-pink-400">Nhạc thiếu nhi trên YouTube</p>
        </div>
        {!isPlaying && (
          <button
            type="button"
            onClick={() => setIsPlaying(true)}
            className="flex items-center gap-1 rounded-full bg-pink-400 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-pink-500 active:scale-95"
            aria-label={`Phát bài hát ${songQuery}`}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            Phát nhạc
          </button>
        )}
      </div>

      {/* Chỉ tải iframe YouTube SAU KHI bé bấm nút (tiết kiệm dữ liệu + autoplay policy) */}
      {isPlaying && (
        <div className="aspect-video w-full bg-black/5">
          <iframe
            src={`${embedUrl}&autoplay=1`}
            title={`Bài hát ${songQuery}`}
            className="h-full w-full"
            allow="accelerometer; autoplay; encrypted-media; picture-in-picture"
            allowFullScreen
            loading="lazy"
          />
        </div>
      )}
    </div>
  );
}
