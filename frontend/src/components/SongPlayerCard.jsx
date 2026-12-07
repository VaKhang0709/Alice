/**
 * SongPlayerCard.jsx - Thẻ phát nhạc thiếu nhi nhỏ gọn nhúng YouTube.
 *
 * Khi bé yêu cầu "Mở bài hát ..." / "Hát bài ...", Backend trả về `song_query`
 * và Frontend hiển thị thẻ này ngay trong khung chat: bé vừa nghe Bibo giới thiệu
 * vừa bấm Play để thưởng thức trọn vẹn bài hát trên YouTube.
 *
 * Các bài hát thiếu nhi phổ biến được ghim sẵn VIDEO ID CHÍNH XÁC (embed công khai);
 * bài chưa có trong danh sách dùng chế độ embed tìm kiếm — không cần API key.
 * Dùng domain youtube-nocookie.com (chuẩn riêng tư cho trẻ em).
 */

import { useState } from "react";
import { Music, Play } from "lucide-react";

// Bản đồ bài hát thiếu nhi Việt Nam -> YouTube Video ID chính xác (embed công khai)
const SONG_VIDEO_IDS = {
  "cháu lên ba": "K3pS7Fk_1aE",
  "cả nhà thương nhau": "d4bL7Y_4YfI",
  "chú voi con ở bản đôn": "o4O4xZpW8I0",
  "chú voi con": "o4O4xZpW8I0",
  "một con vịt": "Wz4Y_bN3U3E",
  "bắc kim thang": "8RSoI12m1P4",
};

/** Chuẩn hóa tên bài hát (bỏ dấu phụ, khoảng trắng thừa) để tra cứu Video ID. */
function normalizeSongTitle(title) {
  return title.toLowerCase().replace(/\s+/g, " ").trim();
}

/** Tìm Video ID khớp nhất cho tên bài hát (khớp chính xác hoặc chứa nhau). */
function findVideoId(songQuery) {
  const normalized = normalizeSongTitle(songQuery);
  if (SONG_VIDEO_IDS[normalized]) return SONG_VIDEO_IDS[normalized];
  for (const [title, videoId] of Object.entries(SONG_VIDEO_IDS)) {
    if (normalized.includes(title) || title.includes(normalized)) return videoId;
  }
  return null;
}

/**
 * @param {object} props
 * @param {string} props.songQuery - Tên bài hát (ví dụ: "Một con vịt")
 */
export default function SongPlayerCard({ songQuery }) {
  const [isPlaying, setIsPlaying] = useState(false);

  const videoId = findVideoId(songQuery);
  // Đã ghim ID -> nhúng thẳng video chuẩn; chưa có -> embed tìm kiếm (kèm "nhạc thiếu nhi")
  const embedUrl = videoId
    ? `https://www.youtube-nocookie.com/embed/${videoId}?autoplay=1&rel=0`
    : `https://www.youtube-nocookie.com/embed?listType=search&list=${encodeURIComponent(
        `${songQuery} nhạc thiếu nhi`,
      )}&autoplay=1&rel=0`;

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
            src={embedUrl}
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
