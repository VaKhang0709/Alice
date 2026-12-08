/**
 * SongPlayerCard.jsx - Thẻ bài hát thiếu nhi dùng YouTube IFrame Player API.
 *
 * NGUYÊN TẮC (chống "Video không có sẵn" màn hình đen):
 * - Backend chỉ trả `video_id` khi video ĐÃ xác minh embeddable (YouTube Data
 *   API). Không có video_id -> thẻ chỉ hiện nút "Tìm bài trên YouTube".
 * - Chỉ tạo player SAU khi bé bấm nút Phát (tránh autoplay policy).
 * - Player chính thức: origin=window.location.origin, playsinline=1, rel=0,
 *   KHÔNG autoplay. (youtube-nocookie KHÔNG thể sửa video bị chủ cấm nhúng.)
 * - Bắt onReady/onStateChange/onError; onError 100/101/150 -> gỡ player đen,
 *   hiện thumbnail + nút mở/tìm trên YouTube. Không retry vô hạn, không bypass.
 * - Đổi bài/unmount -> destroy player cũ, dọn listener.
 * - Khi YouTube PHÁT -> dừng TTS + BGM để không chồng âm thanh.
 */

import { useEffect, useRef, useState } from "react";
import { ExternalLink, Music, Play, Search } from "lucide-react";
import { stopVoice } from "../utils/audioAnalyzer";
import { stopBgm } from "../utils/bgm";
import { buildCardMedia, playerErrorToAction, thumbnailUrl } from "../utils/songMedia";

// Nạp script IFrame Player API đúng 1 lần cho toàn app (singleton promise)
let youtubeApiPromise = null;
function loadYouTubeIframeAPI() {
  if (youtubeApiPromise) return youtubeApiPromise;
  youtubeApiPromise = new Promise((resolve) => {
    if (window.YT && window.YT.Player) {
      resolve(window.YT);
      return;
    }
    const tag = document.createElement("script");
    tag.src = "https://www.youtube.com/iframe_api";
    const previousCallback = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      if (previousCallback) previousCallback();
      resolve(window.YT);
    };
    document.head.appendChild(tag);
  });
  return youtubeApiPromise;
}

/**
 * @param {object} props
 * @param {object|null} props.media - Structured media từ Backend
 *   {type, song_id, title, video_id, watch_url, search_url}
 * @param {string|null} props.songQuery - Tên bài hát (tương thích tin nhắn cũ)
 */
export default function SongPlayerCard({ media, songQuery }) {
  const [isPlaying, setIsPlaying] = useState(false);
  const [embedError, setEmbedError] = useState(null); // {reason, viMessage}
  const playerContainerRef = useRef(null);
  const playerRef = useRef(null);

  const { title, videoId, watchUrl, searchUrl } = buildCardMedia(media, songQuery);

  // Đổi bài -> hủy player cũ, dọn trạng thái (không giữ iframe của bài trước)
  useEffect(() => {
    setIsPlaying(false);
    setEmbedError(null);
    return () => {
      if (playerRef.current) {
        try {
          playerRef.current.destroy();
        } catch {
          /* player đã hủy */
        }
        playerRef.current = null;
      }
    };
  }, [videoId, title]);

  // Tạo player IFrame API SAU khi bé bấm nút Phát
  useEffect(() => {
    if (!isPlaying || !videoId || !playerContainerRef.current) return undefined;
    let cancelled = false;

    loadYouTubeIframeAPI().then((YT) => {
      if (cancelled || !playerContainerRef.current) return;
      playerRef.current = new YT.Player(playerContainerRef.current, {
        videoId,
        playerVars: {
          autoplay: 0, // không tự động phát — bé bấm Play trong khung
          controls: 1,
          rel: 0,
          modestbranding: 1,
          playsinline: 1,
          origin: window.location.origin,
        },
        events: {
          onStateChange: (event) => {
            // YouTube đang phát -> dừng TTS + BGM để không chồng âm thanh
            if (event.data === YT.PlayerState.PLAYING) {
              stopVoice();
              stopBgm();
            }
          },
          onError: (event) => {
            const action = playerErrorToAction(event.data);
            console.warn(
              `[YouTube] onError code=${event.data} -> ${action.reason} (${action.kind})`,
            );
            // 100/101/150 (và 2): gỡ màn hình đen, hiện thumbnail + nút fallback
            if (playerRef.current) {
              try {
                playerRef.current.destroy();
              } catch {
                /* bỏ qua */
              }
              playerRef.current = null;
            }
            setIsPlaying(false);
            setEmbedError(action);
          },
        },
      });
    });

    return () => {
      cancelled = true;
    };
  }, [isPlaying, videoId]);

  return (
    <div className="mt-2 overflow-hidden rounded-2xl border-2 border-pink-200 bg-gradient-to-br from-pink-50 to-amber-50 shadow-sm">
      {/* Dòng tiêu đề của thẻ nhạc */}
      <div className="flex items-center gap-2 px-3 py-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-pink-400 text-white">
          <Music className="h-4 w-4" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-bold text-pink-700 capitalize">{title}</p>
          <p className="text-xs text-pink-400">Nhạc thiếu nhi trên YouTube</p>
        </div>
        {videoId && !isPlaying && !embedError && (
          <button
            type="button"
            onClick={() => setIsPlaying(true)}
            className="flex items-center gap-1 rounded-full bg-pink-400 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-pink-500 active:scale-95"
            aria-label={`Phát bài hát ${title}`}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            Phát nhạc
          </button>
        )}
      </div>

      {/* Player IFrame API (chỉ sau khi bé bấm Phát) */}
      {isPlaying && videoId && !embedError && (
        <div className="aspect-video w-full bg-black/5">
          <div ref={playerContainerRef} className="h-full w-full" />
        </div>
      )}

      {/* Lỗi embed (100/101/150/2): thumbnail + thông báo thân thiện thay màn hình đen */}
      {embedError && videoId && (
        <div className="relative">
          <img
            src={thumbnailUrl(videoId)}
            alt={`Ảnh bìa bài hát ${title}`}
            className="aspect-video w-full object-cover opacity-60"
            loading="lazy"
          />
          <p className="absolute inset-x-2 bottom-2 rounded-lg bg-white/85 px-2 py-1 text-center text-xs font-semibold text-rose-600">
            {embedError.viMessage}
          </p>
        </div>
      )}

      {/* Nút fallback: mở video đã xác minh / tìm bài trên YouTube
          (đề phòng mạng trường học chặn iframe hoặc video chưa xác minh) */}
      <div className="flex divide-x divide-pink-100 border-t border-pink-100">
        {watchUrl && (
          <a
            href={watchUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="flex flex-1 items-center justify-center gap-1 px-3 py-1.5 text-xs font-semibold text-pink-500 transition hover:bg-pink-100/60"
          >
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
            Mở xem trên YouTube
          </a>
        )}
        <a
          href={searchUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="flex flex-1 items-center justify-center gap-1 px-3 py-1.5 text-xs font-semibold text-pink-500 transition hover:bg-pink-100/60"
        >
          <Search className="h-3 w-3" aria-hidden="true" />
          Tìm bài trên YouTube
        </a>
      </div>
    </div>
  );
}
