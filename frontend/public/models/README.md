Model 3D của Bibo: `little_chick.glb` (đã có sẵn trong thư mục này).

Frontend tự động nạp bằng `useGLTF("/models/little_chick.glb")`.

Nếu bạn muốn thay bằng model khác:
1. Đổi tên file mới thành `little_chick.glb` và ghi đè vào đây, HOẶC
2. Sửa hằng `MODEL_URL` trong `frontend/src/components/Avatar3D.jsx`.

Nếu file không tồn tại hoặc bị lỗi, app sẽ tự chuyển sang chú gà con 3D
dựng bằng code (procedural fallback) mà KHÔNG bị crash.

Lưu ý: file .glb nên nhẹ (< 10 MB) để trang web tải nhanh.
