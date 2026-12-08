#!/usr/bin/env node
/**
 * Test logic thuần của thẻ bài hát YouTube (songMedia.js) — chạy bằng Node:
 *
 *   node frontend/scripts/test-song-player.mjs
 *
 * Kiểm tra:
 *  - Ánh xạ ĐÚNG mã lỗi IFrame Player API: 2 / 5 / 100 / 101 / 150.
 *  - 100/101/150 -> "unavailable" (gỡ màn hình đen, hiện fallback).
 *  - buildCardMedia: media không có video_id -> KHÔNG bịa video, chỉ search_url.
 *  - Tin nhắn cũ (chỉ có songQuery) -> không tự gán video.
 */

import { buildCardMedia, playerErrorToAction, thumbnailUrl } from "../src/utils/songMedia.js";

let passed = 0;
let failed = 0;
function check(name, condition) {
  if (condition) {
    passed += 1;
    console.log(`  ✅ ${name}`);
  } else {
    failed += 1;
    console.error(`  ❌ ${name}`);
  }
}

console.log("== Mã lỗi IFrame Player API ==");
check("code 100 (video xóa/riêng tư) -> unavailable/not_found",
  playerErrorToAction(100).kind === "unavailable" && playerErrorToAction(100).reason === "not_found");
check("code 101 (chủ cấm nhúng) -> unavailable/embed_blocked",
  playerErrorToAction(101).kind === "unavailable" && playerErrorToAction(101).reason === "embed_blocked");
check("code 150 (chủ cấm nhúng, tương đương 101) -> unavailable/embed_blocked",
  playerErrorToAction(150).kind === "unavailable" && playerErrorToAction(150).reason === "embed_blocked");
check("code 2 (tham số sai) -> unavailable/invalid_param",
  playerErrorToAction(2).kind === "unavailable" && playerErrorToAction(2).reason === "invalid_param");
check("code 5 (lỗi HTML5) -> retryable/html5_error",
  playerErrorToAction(5).kind === "retryable" && playerErrorToAction(5).reason === "html5_error");
check("mọi mã đều có thông báo tiếng Việt thân thiện",
  [2, 5, 100, 101, 150, 999].every((c) => playerErrorToAction(c).viMessage.length > 0));

console.log("== buildCardMedia: không bịa video ID ==");
const verified = buildCardMedia(
  {
    type: "song",
    song_id: "mot-con-vit",
    title: "Một con vịt",
    video_id: "Wz4Y_bN3U3E",
    watch_url: "https://www.youtube.com/watch?v=Wz4Y_bN3U3E",
    search_url: "https://www.youtube.com/results?search_query=x",
  },
  null,
);
check("media có video_id đã xác minh -> dùng đúng ID đó", verified.videoId === "Wz4Y_bN3U3E");
check("thumbnail đúng chuẩn i.ytimg.com", thumbnailUrl("Wz4Y_bN3U3E").includes("i.ytimg.com/vi/Wz4Y_bN3U3E"));

const unverified = buildCardMedia(
  { type: "song", song_id: "tap-dem", title: "Tập đếm", video_id: null, watch_url: null,
    search_url: "https://www.youtube.com/results?search_query=Tap+dem" },
  null,
);
check("media chưa xác minh -> videoId=null (không nhúng iframe đen)", unverified.videoId === null);
check("media chưa xác minh -> vẫn có searchUrl", unverified.searchUrl.includes("results?search_query="));

const legacy = buildCardMedia(null, "Bài hát lạ chưa từng thấy");
check("tin nhắn cũ chỉ có songQuery -> KHÔNG tự gán video", legacy.videoId === null);
check("tin nhắn cũ -> searchUrl mã hóa đúng tên bài", legacy.searchUrl.includes(encodeURIComponent("Bài hát lạ chưa từng thấy")));

console.log(`\nKết quả: ${passed} đạt, ${failed} không đạt.`);
process.exit(failed > 0 ? 1 : 0);
