Model 3D chính của Bibo: `bibo.glb` — chú gà con ĐÃ ĐƯỢC GẮN KHUNG XƯƠNG
(SkinnedMesh, 20 khớp SmartRig: Bone_000 -> Bone_019).

Frontend tự động nạp bằng `useGLTF("/models/bibo.glb")` và điều khiển các khớp:
- Bone_013 (cổ/đầu): nhìn theo con trỏ chuột của bé
- Bone_016 / Bone_019 (2 cánh): vỗ cánh khi Bibo nói
- Bone_005 (đuôi): vẫy vui vẻ

`little_chick.glb` là bản cũ không có khung xương, giữ lại làm dự phòng.

Nếu bạn muốn thay bằng model khác:
1. Đổi tên file mới thành `bibo.glb` và ghi đè vào đây, HOẶC
2. Sửa hằng `MODEL_URL` trong `frontend/src/components/Avatar3D.jsx`.

Nếu file không tồn tại hoặc bị lỗi, app sẽ tự chuyển sang chú gà con 3D
dựng bằng code (procedural fallback) mà KHÔNG bị crash.

Lưu ý: file .glb nên nhẹ (< 10 MB) để trang web tải nhanh.
