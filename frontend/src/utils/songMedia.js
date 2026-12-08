/**
 * songMedia.js — Logic thuần cho thẻ bài hát YouTube (tách khỏi React để test
 * độc lập bằng Node: `node frontend/scripts/test-song-player.mjs`).
 *
 * NGUYÊN TẮC:
 * - Backend chỉ trả `video_id` khi video ĐÃ xác minh embeddable (YouTube Data
 *   API). Không có video_id -> UI chỉ hiện nút "Tìm bài trên YouTube",
 *   KHÔNG nhúng iframe màn hình đen.
 * - onError của IFrame Player API phải được xử lý đúng mã lỗi chính thức:
 *     2   : tham số/video ID không hợp lệ
 *     5   : lỗi HTML5 player
 *     100 : video không tìm thấy / bị xóa / riêng tư
 *     101 & 150 : chủ video KHÔNG cho phép phát trong player nhúng
 *   Với 100/101/150: gỡ màn hình đen, hiện thumbnail + nút mở/tìm trên
 *   YouTube. KHÔNG retry vô hạn, KHÔNG cố bypass khi chủ video cấm nhúng.
 */

/**
 * Ánh xạ mã lỗi IFrame Player API -> hành động UI.
 *
 * @param {number} code - Mã lỗi từ event.data của onError
 * @returns {{kind: "unavailable"|"retryable", reason: string, viMessage: string}}
 */
export function playerErrorToAction(code) {
  switch (code) {
    case 100:
      return {
        kind: "unavailable",
        reason: "not_found",
        viMessage: "Video này đã bị xóa hoặc để chế độ riêng tư.",
      };
    case 101:
    case 150:
      return {
        kind: "unavailable",
        reason: "embed_blocked",
        viMessage: "Chủ video không cho phép phát trong khung nhúng.",
      };
    case 2:
      return {
        kind: "unavailable",
        reason: "invalid_param",
        viMessage: "Mã video không hợp lệ.",
      };
    case 5:
      return {
        kind: "retryable",
        reason: "html5_error",
        viMessage: "Trình phát HTML5 gặp lỗi — thử lại hoặc mở trên YouTube.",
      };
    default:
      return {
        kind: "retryable",
        reason: "unknown",
        viMessage: "Có lỗi khi phát video — thử lại hoặc mở trên YouTube.",
      };
  }
}

/**
 * Chuẩn hóa media từ Backend thành dữ liệu hiển thị của thẻ nhạc.
 *
 * @param {object|null} media - Structured media từ /chat {type, song_id, title,
 *   video_id, watch_url, search_url}
 * @param {string|null} legacyQuery - song_query cũ (tương thích tin nhắn trước)
 * @returns {{title: string, videoId: string|null, watchUrl: string|null, searchUrl: string}}
 */
export function buildCardMedia(media, legacyQuery) {
  if (media && typeof media === "object") {
    const title = media.title || legacyQuery || "Bài hát thiếu nhi";
    return {
      title,
      videoId: media.video_id || null,
      watchUrl:
        media.watch_url ||
        (media.video_id ? `https://www.youtube.com/watch?v=${media.video_id}` : null),
      searchUrl:
        media.search_url ||
        `https://www.youtube.com/results?search_query=${encodeURIComponent(
          `${title} nhạc thiếu nhi`,
        )}`,
    };
  }
  // Tin nhắn cũ chưa có media có cấu trúc -> KHÔNG đoán video, chỉ tìm kiếm
  const title = legacyQuery || "Bài hát thiếu nhi";
  return {
    title,
    videoId: null,
    watchUrl: null,
    searchUrl: `https://www.youtube.com/results?search_query=${encodeURIComponent(
      `${title} nhạc thiếu nhi`,
    )}`,
  };
}

/** URL thumbnail chính thức của YouTube cho một video đã xác minh. */
export function thumbnailUrl(videoId) {
  return `https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`;
}
