import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Cấu hình Vite cho Frontend Bibo:
// - plugin-react: hỗ trợ JSX / Fast Refresh khi dev
// - @tailwindcss/vite: biên dịch Tailwind CSS v4 (không cần tailwind.config.js)
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: true, // Cho phép truy cập từ thiết bị khác trong cùng mạng LAN (máy tính bảng của bé)
    port: 5173, // Cổng mặc định của Vite (Backend đã mở CORS cho origin này)
  },
  build: {
    rollupOptions: {
      output: {
        // Tách thư viện 3D nặng ra chunk riêng: tải song song + cache lâu,
        // lần sau mở app gần như tức thì
        manualChunks: {
          three: ["three"],
          "react-three": ["@react-three/fiber", "@react-three/drei"],
        },
      },
    },
  },
});
