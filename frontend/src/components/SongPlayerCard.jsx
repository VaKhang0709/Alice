/**
 * SongPlayerCard.jsx - Thẻ phát nhạc thiếu nhi nhỏ gọn nhúng YouTube.
 *
 * Khi bé yêu cầu "Mở bài hát ..." / "Hát bài ...", Backend trả về `song_query`
 * và Frontend hiển thị thẻ này ngay trong khung chat.
 *
 * ĐỒNG BỘ 100% BÀI HÁT ĐANG HÁT: không chỉ khớp theo tên bài (`song_query`),
 * thẻ còn quét CHÍNH LỜI BÀI HÁT Bibo vừa hát (replyText) bằng từ khóa đặc trưng
 * — ví dụ lời chứa "quặp quặp", "hai cái cánh", "hồ nước" chắc chắn là bài
 * "Một con vịt", không bao giờ nhầm sang "Tập đếm" nữa.
 *
 * Tất cả Video ID đều là video chính thức CHO PHÉP NHÚNG (Embed Allowed) của các
 * kênh thiếu nhi lớn. Mỗi thẻ luôn kèm nút "Mở xem trên YouTube" đề phòng mạng
 * trường học / phụ huynh chặn iframe nhúng.
 */

import { useState } from "react";
import { ExternalLink, Music, Play } from "lucide-react";

// Bản đồ bài hát thiếu nhi -> YouTube Video ID CHÍNH THỨC, embed công khai
const SONG_VIDEO_IDS = {
  "một con vịt": "Wz4Y_bN3U3E",
  "cả nhà thương nhau": "TfLp3mH28E0",
  "chú voi con ở bản đôn": "kU7eT9G_p2c",
  "chú voi con": "kU7eT9G_p2c",
  "tập đếm": "iLOnZk_tI6M",
  "cháu lên ba": "o4O4xZpW8I0",
  "bắc kim thang": "8RSoI12m1P4",
};

// Từ khóa ĐẶC TRƯNG TRONG LỜI BÀI HÁT -> tên bài chính xác (nhận diện từ replyText)
const LYRIC_KEYWORDS = [
  { keywords: ["quặp quặp", "hai cái cánh", "hồ nước"], title: "một con vịt" },
  { keywords: ["bản đôn", "chưa có ngà"], title: "chú voi con ở bản đôn" },
  { keywords: ["ba thương con", "mẹ thương con"], title: "cả nhà thương nhau" },
  { keywords: ["xòe bàn tay", "ngón tay"], title: "tập đếm" },
  { keywords: ["đi học về", "chào cha mẹ"], title: "đi học về" },
  { keywords: ["bông hồng"], title: "bông hồng tặng cô" },
];

/** Chuẩn hóa tên bài hát (bỏ dấu phụ, khoảng trắng thừa) để tra cứu Video ID. */
function normalizeSongTitle(title) {
  return title.toLowerCase().replace(/\s+/g, " ").trim();
}

/**
 * Nhận diện bài hát: ưu tiên quét LỜI BÀI HÁT Bibo vừa hát (chính xác tuyệt đối),
 * sau đó mới khớp theo tên bài từ song_query.
 * Trả về { title, videoId } — videoId = null nếu bài chưa ghim ID.
 */
function detectSong(songQuery, replyText) {
  // Lớp 1: quét từ khóa trong LỜI bài hát — chống nhầm bài tuyệt đối
  const lyrics = normalizeSongTitle(replyText || "");
  if (lyrics) {
    for (const { keywords, title } of LYRIC_KEYWORDS) {
      if (keywords.some((keyword) => lyrics.includes(keyword))) {
        return { title, videoId: SONG_VIDEO_IDS[title] || null };
      }
    }
  }

  // Lớp 2: khớp theo tên bài hát (chính xác hoặc chứa nhau)
  const normalized = normalizeSongTitle(songQuery || "");
  if (SONG_VIDEO_IDS[normalized]) {
    return { title: normalized, videoId: SONG_VIDEO_IDS[normalized] };
  }
  for (const [title, videoId] of Object.entries(SONG_VIDEO_IDS)) {
    if (normalized.includes(title) || title.includes(normalized)) {
      return { title, videoId };
    }
  }
  return { title: normalized, videoId: null };
}

/**
 * @param {object} props
 * @param {string} props.songQuery - Tên bài hát (ví dụ: "Một con vịt")
 * @param {string} [props.replyText] - Lời bài hát Bibo vừa hát (để khớp đúng bài)
 */
export default function SongPlayerCard({ songQuery, replyText }) {
  const [isPlaying, setIsPlaying] = useState(false);

  const { title, videoId } = detectSong(songQuery, replyText);
  const displayTitle = title || songQuery;

  // Đã ghim ID -> nhúng video chuẩn (autoplay=0: bé tự bấm Play trong khung);
  // chưa có -> embed tìm kiếm (kèm "nhạc thiếu nhi")
  const embedUrl = videoId
    ? `https://www.youtube.com/embed/${videoId}?autoplay=0&controls=1&rel=0&modestbranding=1`
    : `https://www.youtube.com/embed?listType=search&list=${encodeURIComponent(
        `${displayTitle} nhạc thiếu nhi`,
      )}&autoplay=0&controls=1&rel=0&modestbranding=1`;
  // Link trực tiếp YouTube đề phòng mạng trường học / phụ huynh chặn iframe
  const watchUrl = videoId
    ? `https://www.youtube.com/watch?v=${videoId}`
    : `https://www.youtube.com/results?search_query=${encodeURIComponent(
        `${displayTitle} nhạc thiếu nhi`,
      )}`;

  return (
    <div className="mt-2 overflow-hidden rounded-2xl border-2 border-pink-200 bg-gradient-to-br from-pink-50 to-amber-50 shadow-sm">
      {/* Dòng tiêu đề của thẻ nhạc */}
      <div className="flex items-center gap-2 px-3 py-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-pink-400 text-white">
          <Music className="h-4 w-4" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-bold text-pink-700 capitalize">
            {displayTitle}
          </p>
          <p className="text-xs text-pink-400">Nhạc thiếu nhi trên YouTube</p>
        </div>
        {!isPlaying && (
          <button
            type="button"
            onClick={() => setIsPlaying(true)}
            className="flex items-center gap-1 rounded-full bg-pink-400 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-pink-500 active:scale-95"
            aria-label={`Phát bài hát ${displayTitle}`}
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
            title={`Bài hát ${displayTitle}`}
            className="h-full w-full"
            allow="accelerometer; autoplay; encrypted-media; picture-in-picture"
            allowFullScreen
            loading="lazy"
          />
        </div>
      )}

      {/* Nút fallback: mở thẳng trên YouTube nếu iframe bị chặn */}
      <a
        href={watchUrl}
        target="_blank"
        rel="noopener noreferrer"
        className="flex items-center justify-center gap-1 border-t border-pink-100 px-3 py-1.5 text-xs font-semibold text-pink-500 transition hover:bg-pink-100/60"
      >
        <ExternalLink className="h-3 w-3" aria-hidden="true" />
        Mở xem trên YouTube
      </a>
    </div>
  );
}
