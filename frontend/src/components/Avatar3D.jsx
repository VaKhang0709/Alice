/**
 * Avatar3D.jsx - Nhân vật Bibo 3D "face-to-face" với khung xương thật (SkinnedMesh).
 *
 * Model chính: `frontend/public/models/bibo.glb` (đã rig 20 khớp xương SmartRig).
 * Model KHÔNG có animation clip sẵn nên mọi chuyển động được tạo bằng code trong
 * useFrame, điều khiển CẢ khung xương lẫn toàn thân:
 *   - Bone_013: cổ/đầu -> nhìn theo con trỏ chuột (state.pointer)
 *   - Bone_016 / Bone_019: cánh trái / cánh phải -> vỗ cánh khi nói
 *   - Bone_005: đuôi -> vẫy vui vẻ
 *
 * Nếu file .glb thiếu/lỗi -> tự động dùng chú gà con dựng bằng mesh cơ bản
 * (BiboChick) làm fallback, app không bao giờ crash.
 */

import { Component, Suspense, useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { Environment, OrbitControls, useGLTF } from "@react-three/drei";
import { Box3, MathUtils, SRGBColorSpace, Vector3 } from "three";
import { getMouthLevel } from "../utils/audioAnalyzer";

const MODEL_URL = "/models/bibo.glb";

// Biên độ nảy TỐI ĐA theo trục Y (tính từ vị trí gốc): Bibo là gà con nhỏ xíu,
// nhảy cute thôi — TUYỆT ĐỐI không vọt khỏi khung hình camera face-to-face.
const Y_OFFSET_MIN = -0.02;
const Y_OFFSET_MAX = 0.15;
const clampYOffset = (value) => Math.min(Y_OFFSET_MAX, Math.max(Y_OFFSET_MIN, value));

// Biên độ vẫy cánh tối đa ~15 độ (0.26 rad): gà con vẫy nhẹ nhàng,
// không vung tay múa may quá đà gây vỡ hình dạng SkinnedMesh.
const WING_FLAP_MAX = 0.26;

/**
 * Quét TỰ ĐỘNG cây xương (THREE.Bone) của model rigged để tìm:
 * đầu/cổ (head), cánh trái (wingL), cánh phải (wingR), đuôi (tail), thân (spine).
 *
 * Chiến lược 3 lớp:
 * 1. Khớp theo TÊN chuẩn (head/neck/wing/spine...) nếu rig đặt tên rõ ràng.
 * 2. Suy luận theo TỌA ĐỘ THẾ GIỚI: đầu = xương cao nhất có con; cánh = 2 xương
 *    xa trục giữa nhất về 2 phía trái/phải (ưu tiên xương gốc của chuỗi);
 *    đuôi = xương nằm lùi ra sau nhất (z âm).
 * 3. Fallback cứng cho rig SmartRig của bibo.glb (Bone_013/016/019/005/001).
 */
function scanRigBones(scene) {
  const bones = [];
  scene.traverse((object3d) => {
    if (object3d.isBone) bones.push(object3d);
  });
  if (!bones.length) return null;

  // Đo tọa độ thế giới + độ sâu trong cây xương của từng khớp
  scene.updateWorldMatrix(true, true);
  const temp = new Vector3();
  const entries = bones.map((bone) => {
    bone.getWorldPosition(temp);
    let depth = 0;
    for (let p = bone.parent; p; p = p.parent) depth += 1;
    const hasBoneChild = (bone.children || []).some((child) => child.isBone);
    return { bone, x: temp.x, y: temp.y, z: temp.z, depth, hasBoneChild };
  });

  const byName = (regex) =>
    entries.find((entry) => regex.test(entry.bone.name))?.bone || null;

  // --- Lớp 1 + 2: tên chuẩn, rồi suy luận tọa độ ---
  let head = byName(/head|neck/i);
  if (!head) {
    // Đầu = xương CAO NHẤT còn có con (đỉnh chuỗi cổ->đầu)
    head =
      entries
        .filter((entry) => entry.hasBoneChild)
        .reduce((best, entry) => (entry.y > best.y ? entry : best))?.bone || null;
  }

  let wingL = byName(/wing.*(l|left)|left.*wing/i);
  let wingR = byName(/wing.*(r|right)|right.*wing/i);
  if (!wingL || !wingR) {
    // Cánh = xương xa trục giữa nhất mỗi phía, ưu tiên xương GỐC của chuỗi (depth nhỏ)
    const leftSide = entries.filter((entry) => entry.x < -0.2);
    const rightSide = entries.filter((entry) => entry.x > 0.2);
    const pickWingRoot = (side) =>
      side.sort((a, b) => Math.abs(b.x) - Math.abs(a.x) || a.depth - b.depth)[0]?.bone ||
      null;
    wingL = wingL || pickWingRoot(leftSide);
    wingR = wingR || pickWingRoot(rightSide);
  }

  let tail = byName(/tail/i);
  if (!tail) {
    // Đuôi = xương nằm lùi ra sau nhất (z nhỏ nhất)
    tail = entries.reduce((best, entry) => (entry.z < best.z ? entry : best))?.bone || null;
  }

  let spine = byName(/spine|body|hips|root/i);

  // --- Lớp 3: fallback cứng đúng tên xương của rig SmartRig trong bibo.glb ---
  const byExactName = (name) => scene.getObjectByName(name) || null;
  return {
    head: head || byExactName("Bone_013"),
    wingL: wingL || byExactName("Bone_016"),
    wingR: wingR || byExactName("Bone_019"),
    tail: tail || byExactName("Bone_005"),
    spine: spine || byExactName("Bone_001"),
  };
}

/**
 * Hook animation thủ tục DÙNG CHUNG cho cả model .glb lẫn gà con fallback.
 * Mọi chuyển động đều dùng MathUtils.damp nên mượt ở mọi tốc độ khung hình.
 *
 * @param {React.RefObject} bodyRef - ref của <group> gốc chứa nhân vật
 * @param {string} status - "idle" | "listening" | "thinking" | "speaking"
 *   | "celebrate" | "dancing" | "storytelling"
 * @param {object} options - { bones: {head, wingL, wingR, tail}, baseY: vị trí Y gốc }
 */
function useProceduralMotion(bodyRef, status, options = {}) {
  const { bones = null, baseY = 0 } = options;
  const voiceLevelRef = useRef(0); // Mức giọng nói hiện tại (0 = im lặng, 1 = đang nói)
  const prevVoiceRef = useRef(0); // Mức giọng khung trước — phát hiện cạnh lên (từ mới)
  const pulseStartRef = useRef(null); // Mốc bắt đầu xung squash & stretch của từ hiện tại
  const celebrateStartRef = useRef(null); // Mốc bắt đầu điệu nhảy ăn mừng
  const restPoseRef = useRef(null); // Tư thế xoay GỐC của các khớp xương
  const headTiltTargetRef = useRef(0); // Góc nghiêng đầu tò mò ngẫu nhiên (idle)
  const headTiltHoldRef = useRef(0); // Thời điểm giữ góc nghiêng hiện tại
  const nextTiltAtRef = useRef(2); // Thời điểm chọn góc nghiêng tò mò tiếp theo

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;
    const body = bodyRef.current;
    if (!body) return;

    // Ghi nhớ tư thế gốc của khung xương đúng 1 lần (animation cộng dồn từ gốc này)
    if (bones && !restPoseRef.current) {
      const rest = {};
      for (const [key, bone] of Object.entries(bones)) {
        if (bone) rest[key] = bone.rotation.clone();
      }
      restPoseRef.current = rest;
    }

    // ---------- NHỊP THỞ IDLE: Bibo luôn "sống", không bao giờ đứng im như pho tượng ----------
    // Sóng sin 2.2 chu kỳ/giây: scale.y phồng-xẹp ±1.5%, scale.x/z bù ±0.8% (vô thức).
    const breathe = Math.sin(t * 2.2) * 0.015;
    let scaleY = 1 + breathe;
    let scaleXZ = 1 - breathe * (0.008 / 0.015); // tỉ lệ bù 0.008/0.015

    // Vị trí con trỏ chuột (chuẩn hóa -1 -> 1) để Bibo nhìn theo người dùng
    const pointerX = state.pointer?.x ?? 0;
    const pointerY = state.pointer?.y ?? 0;

    // ---------- CELEBRATE (vui vẻ): xoay trọn 360 độ + nhảy vút lên rồi đáp xuống ----------
    if (status === "celebrate") {
      if (celebrateStartRef.current === null) celebrateStartRef.current = t;
      const progress = Math.min(1, (t - celebrateStartRef.current) / 1.6);
      const hop = Math.sin(progress * Math.PI); // đường cong lên-xuống mượt

      body.rotation.x = MathUtils.damp(body.rotation.x, 0, 8, delta);
      body.rotation.z = MathUtils.damp(body.rotation.z, 0, 8, delta);
      body.rotation.y = progress * Math.PI * 2; // quay đúng 1 vòng 360 độ
      body.position.y = baseY + clampYOffset(hop * 0.18); // nhảy nhẹ, không vọt khung hình

      scaleY += hop * 0.06; // hơi duỗi dọc khi bật lên
      scaleXZ -= hop * 0.04;
      body.scale.set(scaleXZ, scaleY, scaleXZ);
      return;
    }
    if (celebrateStartRef.current !== null) {
      // Vừa nhảy xong: gập góc xoay về [-π, π] để chuyển cảnh mượt, không bị quay ngược
      celebrateStartRef.current = null;
      body.rotation.y = Math.atan2(Math.sin(body.rotation.y), Math.cos(body.rotation.y));
    }

    // ---------- DANCING / SINGING: nhịp điệu LIÊN TỤC, mượt như phim hoạt hình ----------
    // Khử hoàn toàn rời rạc/giật khựng: mọi chuyển động là sóng sin điều hòa và
    // TẤT CẢ đều truyền qua MathUtils.damp(current, target, 8, delta) để từng
    // khung hình chuyển tiếp mềm mại, liên kết nhịp điệu (không nhảy cóc theo
    // năng lượng âm thanh — vốn gây khựng mỗi khi bài hát có khoảng nghỉ).
    if (status === "dancing") {
      // Nghiêng người nhịp nhàng qua lại ~0.64 nhịp/giây, biên độ ~4.6°
      const targetRotZ = Math.sin(t * 4.0) * 0.08;
      // Nhún nảy hình sin êm ái: 0.02 -> 0.08, luôn trong vùng an toàn của clamp
      const targetPosY = baseY + clampYOffset(0.02 + Math.abs(Math.sin(t * 4.0)) * 0.06);
      // Quay người duyên dáng theo nhịp chậm
      const targetRotYDance = Math.sin(t * 2.0) * 0.25;

      body.rotation.x = MathUtils.damp(body.rotation.x, 0, 8, delta);
      body.rotation.z = MathUtils.damp(body.rotation.z, targetRotZ, 8, delta);
      body.rotation.y = MathUtils.damp(body.rotation.y, targetRotYDance, 8, delta);
      body.position.y = MathUtils.damp(body.position.y, targetPosY, 8, delta);

      // Nhịp thở/bung ngực theo câu hát: sóng sin nhanh gấp đôi, biên độ ±4%
      scaleY = 1.0 + Math.sin(t * 8.0) * 0.04;
      scaleXZ = 1 - (scaleY - 1) * 0.6; // bù trừ cho thân không bị méo
      body.scale.set(scaleXZ, scaleY, scaleXZ);

      // Khung xương: vỗ cánh tí hon + đầu nhún + đuôi vẫy — tất cả qua damp(8)
      const rest = restPoseRef.current;
      if (bones && rest) {
        // Vỗ cánh tí hon theo bài hát: 0.1 ± 0.08 rad (~5.7° ± 4.6°)
        const targetWingRot = 0.1 + Math.sin(t * 6.0) * 0.08;
        if (bones.wingL && rest.wingL) {
          bones.wingL.rotation.z = MathUtils.damp(
            bones.wingL.rotation.z, rest.wingL.z + targetWingRot, 8, delta,
          );
        }
        if (bones.wingR && rest.wingR) {
          bones.wingR.rotation.z = MathUtils.damp(
            bones.wingR.rotation.z, rest.wingR.z - targetWingRot, 8, delta,
          );
        }
        if (bones.head && rest.head) {
          bones.head.rotation.x = MathUtils.damp(
            bones.head.rotation.x, rest.head.x + Math.sin(t * 4.0) * 0.12, 8, delta,
          );
        }
        if (bones.tail && rest.tail) {
          bones.tail.rotation.y = MathUtils.damp(
            bones.tail.rotation.y, rest.tail.y + Math.sin(t * 6.0) * 0.2, 8, delta,
          );
        }
      }
      return;
    }

    // ---------- IDLE: luôn có chuyển động vi mô nhẹ nhàng, không đứng im ----------
    // Đu dây thân: sóng sin 1.1Hz biên độ 0.02 rad (~1.1°) — như đu đưa thong thả.
    // Quay mặt nhẹ theo con trỏ chuột (Bibo luôn nhìn bé), position.y giữ đúng baseY.
    const bodySway = Math.sin(t * 1.1) * 0.02;
    let targetRotX = 0;
    let targetRotY = pointerX * 0.15; // quay mặt nhẹ theo chuột — dấu hiệu sự sống tối thiểu
    let targetRotZ = bodySway; // đu dây thân idle nhẹ nhàng
    let targetY = baseY; // y = baseY: không nhấp nhô theo chu kỳ

    // Nghiêng đầu TÒ MÒ ngẫu nhiên: mỗi 3-5 giây chọn góc 4-6° (0.07-0.10 rad),
    // giữ ~1.2 giây rồi êm về 0 (khung xương đầu đọc giá trị này ở dưới).
    if (status === "idle" && t > nextTiltAtRef.current) {
      const magnitude = 0.07 + Math.random() * 0.03; // 4-6 độ
      headTiltTargetRef.current = (Math.random() < 0.5 ? -1 : 1) * magnitude;
      headTiltHoldRef.current = t + 1.2; // giữ nghiêng 1.2s rồi thả về 0
      nextTiltAtRef.current = t + 3 + Math.random() * 2; // 3-5s sau nghiêng tiếp
    }
    const idleTilt =
      status === "idle" && t < headTiltHoldRef.current ? headTiltTargetRef.current : 0;

    // ---------- LISTENING: nghiêng người về phía trước, chăm chú nhìn bé ----------
    if (status === "listening") {
      targetRotX = 0.16;
      targetRotY = pointerX * 0.3; // Quay mặt theo đúng vị trí bé đang ngồi
    }

    // ---------- THINKING: nghiêng đầu sang một bên, đăm chiêu suy nghĩ ----------
    if (status === "thinking") {
      targetRotZ = 0.14;
      targetRotY = pointerX * 0.1;
      targetRotX = -0.04;
    }

    // ---------- STORYTELLING: đung đưa CHỈ khi đang cất lời (xử lý ở khối speaking) ----------

    body.rotation.x = MathUtils.damp(body.rotation.x, targetRotX, 4, delta);
    body.rotation.y = MathUtils.damp(body.rotation.y, targetRotY, 4, delta);
    body.rotation.z = MathUtils.damp(body.rotation.z, targetRotZ, 4, delta);
    body.position.y = MathUtils.damp(
      body.position.y,
      baseY + clampYOffset(targetY - baseY), // kẹp độ cao: không bao giờ lọt khỏi khung
      5,
      delta,
    );

    // ---------- SPEAKING: nhún ĐÚNG LÚC từng từ phát ra, hết từ thì đứng yên ----------
    // getMouthLevel() ưu tiên Word Boundary Timestamps của edge-tts (kênh 0):
    //   - Đang phát 1 từ -> 1 | giữa 2 từ / khoảng lặng dấu câu -> 0 (đứng yên).
    //   - Fallback: năng lượng dải giọng 100-3500Hz có noise gate.
    // Mỗi cạnh lên (0 -> 1) kích hoạt MỘT xung squash & stretch ~0.24s:
    //   nén nhẹ scale.y = 0.94 -> bung scale.y = 1.05 -> êm về 1.0 (mượt bằng damp).
    const speakingNow = status === "speaking" || status === "storytelling";
    const voice = speakingNow ? getMouthLevel() : 0;

    // Phát hiện cạnh lên: bắt đầu 1 từ mới -> khởi động xung nhún
    if (voice > 0 && prevVoiceRef.current <= 0) {
      pulseStartRef.current = t;
    }
    prevVoiceRef.current = voice;
    voiceLevelRef.current = voice;

    // Đường cong xung 0.24s: 40% đầu NÉN (squash), 60% sau BUNG (stretch) rồi tắt dần
    let pulse = 0; // -1 (nén mạnh nhất) .. +1 (bung mạnh nhất), 0 = đứng yên
    if (pulseStartRef.current !== null) {
      const progress = (t - pulseStartRef.current) / 0.24;
      if (progress < 1) {
        pulse =
          progress < 0.4
            ? -Math.sin((progress / 0.4) * Math.PI)
            : Math.sin(((progress - 0.4) / 0.6) * Math.PI);
      } else {
        pulseStartRef.current = null; // hết xung -> đứng yên tự nhiên
      }
    }

    if (speakingNow && (pulse !== 0 || voice > 0)) {
      // Squash & Stretch theo xung từ: nén 6% (0.94) / bung 4% (1.04)
      const squashAmount = pulse < 0 ? pulse * 0.06 : pulse * 0.04;
      scaleY = 1 + squashAmount;
      scaleXZ = 1 - squashAmount * 0.6;
      // Nảy nhẹ lên khi bung, kẹp cứng trong [-0.02, 0.15], damp lambda 10 mượt êm
      const hopTarget = pulse > 0 ? pulse * 0.05 : 0;
      body.position.y = MathUtils.damp(
        body.position.y,
        baseY + clampYOffset(hopTarget),
        10,
        delta,
      );
    } else {
      // Không nói / hết từ -> êm về tư thế chuẩn, mượt như kẹo kéo (không khựng)
      body.position.y = MathUtils.damp(body.position.y, baseY, 10, delta);
    }

    // ---------- STORYTELLING: đung đưa ấm áp CHỈ trong lúc đang kể ----------
    if (status === "storytelling" && voice > 0) {
      const sway = Math.min(1, voice * 2.5); // im lặng -> sway = 0
      targetRotZ = Math.sin(t * 1.1) * 0.09 * sway;
      targetRotY = Math.sin(t * 0.6) * 0.12 * sway;
      targetRotX = 0.03 * sway;
    }

    // Nếu là storytelling thì áp lại target đã tính ở trên (xoay mượt về tư thế kể chuyện)
    if (status === "storytelling") {
      body.rotation.x = MathUtils.damp(body.rotation.x, targetRotX, 4, delta);
      body.rotation.y = MathUtils.damp(body.rotation.y, targetRotY, 4, delta);
      body.rotation.z = MathUtils.damp(body.rotation.z, targetRotZ, 4, delta);
    }

    body.scale.set(scaleXZ, scaleY, scaleXZ);

    // ---------- ĐIỀU KHIỂN KHUNG XƯƠNG (chỉ model rigged, fallback bỏ qua) ----------
    const rest = restPoseRef.current;
    if (bones && rest) {
      // ĐẦU: luôn nhìn theo con trỏ chuột (Bibo đang nhìn thẳng vào bé).
      // Khi nói: gật đầu VI MÔ (~2-4°) theo đúng năng lượng âm tiết — im lặng thì yên.
      if (bones.head && rest.head) {
        const headTargetY = rest.head.y + pointerX * 0.5;
        let headTargetX = rest.head.x - pointerY * 0.3;
        let headTargetZ = rest.head.z;
        if (speakingNow && pulse > 0) {
          headTargetX += pulse * 0.07; // gật đầu nhẹ 3-5° đúng nhịp từ phát ra
        }
        if (status === "storytelling") {
          headTargetZ += 0.14 * Math.min(1, voice * 3); // nghiêng đầu chỉ khi đang kể
        }
        headTargetZ += idleTilt; // nghiêng đầu tò mò ngẫu nhiên 4-6° khi rảnh
        bones.head.rotation.y = MathUtils.damp(bones.head.rotation.y, headTargetY, 6, delta);
        bones.head.rotation.x = MathUtils.damp(bones.head.rotation.x, headTargetX, 6, delta);
        bones.head.rotation.z = MathUtils.damp(bones.head.rotation.z, headTargetZ, 5, delta);
      }

      // Cánh: nói -> vỗ theo năng lượng giọng (tối đa WING_FLAP_MAX);
      // idle -> vỗ siêu nhẹ 5-8° (0.09-0.14 rad) chậm rãi 1.1Hz, không bao giờ im cứng.
      const wingFlap = speakingNow
        ? voice > 0
          ? Math.sin(t * 12) * Math.min(WING_FLAP_MAX, voice * 0.35)
          : 0
        : status === "idle"
          ? Math.sin(t * 1.1) * 0.115 // vỗ nhẹ ~6.6°
          : 0;
      if (bones.wingL && rest.wingL) {
        bones.wingL.rotation.z = MathUtils.damp(
          bones.wingL.rotation.z,
          rest.wingL.z + wingFlap,
          10,
          delta,
        );
      }
      if (bones.wingR && rest.wingR) {
        bones.wingR.rotation.z = MathUtils.damp(
          bones.wingR.rotation.z,
          rest.wingR.z - wingFlap,
          10,
          delta,
        );
      }

      // ĐUÔI: chỉ vẫy khi đang nói, im lặng thì đứng yên
      if (bones.tail && rest.tail) {
        const tailTarget =
          rest.tail.y + (speakingNow && voice > 0 ? Math.sin(t * 9) * voice * 0.3 : 0);
        bones.tail.rotation.y = MathUtils.damp(bones.tail.rotation.y, tailTarget, 10, delta);
      }
    }
  });

  return voiceLevelRef;
}

/**
 * Model .glb rigged của Bibo: căn giữa bằng Box3 (đo kích thước + tâm THỰC TẾ),
 * tự SCALE vừa khung nhìn, chuẩn hóa màu sRGB (chống xám) cho mọi material.
 */
function GlbBibo({ status }) {
  const { scene } = useGLTF(MODEL_URL);
  const bodyRef = useRef();

  // Quét tự động toàn bộ cây xương để tìm đầu / 2 cánh / đuôi / thân
  const bones = useMemo(() => scanRigBones(scene), [scene]);

  // "Đánh thức" material để giữ nguyên màu vàng kem gốc + đo Box3 để CENTER + SCALE
  const normalization = useMemo(() => {
    scene.traverse((object3d) => {
      if (object3d.isMesh && object3d.material) {
        const materials = Array.isArray(object3d.material)
          ? object3d.material
          : [object3d.material];
        materials.forEach((material) => {
          // Texture (nếu có) phải ở không gian màu sRGB mới hiển thị đúng màu gốc
          if (material.map) {
            material.map.colorSpace = SRGBColorSpace;
            material.map.needsUpdate = true;
          }
          // KHÔNG ghi đè màu/texture gốc của model, chỉ nạp lại shader
          material.needsUpdate = true;
        });
      }
    });

    // Đo kích thước & tâm điểm thực tế của model bằng Bounding Box
    const box = new Box3().setFromObject(scene);
    const size = box.getSize(new Vector3());
    const center = box.getCenter(new Vector3());
    // Tự động scale vừa vặn khung nhìn theo cạnh dài nhất
    const maxDim = Math.max(size.x, size.y, size.z);
    const scale = 2.2 / (maxDim || 1);
    return { scale, center };
  }, [scene]);

  useProceduralMotion(bodyRef, status, { bones, baseY: 0 });

  return (
    <group ref={bodyRef}>
      <group scale={normalization.scale}>
        {/* Dịch tâm model về đúng gốc tọa độ, hạ nhẹ 0.2 để Bibo đứng vững trên sàn */}
        <group
          position={[
            -normalization.center.x,
            -normalization.center.y - 0.2,
            -normalization.center.z,
          ]}
        >
          <primitive object={scene} />
        </group>
      </group>
    </group>
  );
}

/** Gà con Bibo fallback — ĐÃ XÓA HOÀN TOÀN theo yêu cầu người dùng.
 * Nếu /models/bibo.glb thiếu/hỏng, GlbErrorBoundary sẽ hiển thị thông báo lỗi thay thế. */

/** Bắt lỗi nạp .glb (thiếu file / file hỏng) -> hiển thị thông báo lỗi thân thiện. */
class GlbErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error) {
    console.error(
      "LỖI NGHIÊM TRỌNG: Không thể nạp model Bibo từ /models/bibo.glb!",
      error,
    );
  }

  render() {
    if (this.state.hasError) {
      // Thay vì hiển thị con gà dự phòng xấu xí, hiển thị thông báo lỗi nhẹ nhàng
      return (
        <div className="flex h-full w-full flex-col items-center justify-center rounded-3xl bg-amber-50/80 p-6 text-center backdrop-blur-sm">
          <div className="text-6xl">😢</div>
          <p className="mt-4 text-lg font-semibold text-amber-800">
            Bibo đang bị lạc!
          </p>
          <p className="mt-2 text-sm text-amber-600">
            Không tìm thấy file model 3D.
            <br />
            Vui lòng kiểm tra lại đường dẫn{" "}
            <code className="rounded bg-amber-100 px-1 font-mono">/models/bibo.glb</code>
          </p>
        </div>
      );
    }
    return this.props.children;
  }
}

/** Bắt lỗi WebGL toàn cục (máy quá cũ không hỗ trợ) -> hiện emoji 2D. */
class WebGLFallback extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error) {
    console.warn("WebGL không khả dụng, dùng ảnh 2D thay thế:", error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex h-full w-full items-center justify-center text-8xl" aria-hidden="true">
          🐥
        </div>
      );
    }
    return this.props.children;
  }
}

/** Environment tải HDR từ CDN — nếu mạng chậm/lỗi thì bỏ qua, ánh sáng tay vẫn đủ đẹp. */
class EnvironmentFallback extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error) {
    console.info("Không tải được Environment preset, dùng ánh sáng tay thay thế:", error);
  }

  render() {
    if (this.state.hasError) return null;
    return this.props.children;
  }
}

/**
 * Khung Canvas 3D face-to-face chính của Bibo.
 * Props: status = "idle" | "listening" | "thinking" | "speaking"
 *   | "celebrate" | "dancing" | "storytelling"
 */
export default function Avatar3D({ status = "idle" }) {
  return (
    <WebGLFallback>
      <Canvas
        // Giới hạn pixel ratio để giữ 60 FPS trên máy phổ thông
        dpr={[1, 1.75]}
        camera={{ position: [0, 0.3, 4.0], fov: 45 }}
        gl={{ antialias: true, alpha: true }}
        // Bật không gian màu sRGB cho kết xuất -> giữ nguyên màu vàng óng gốc của model
        onCreated={(state) => {
          state.gl.outputColorSpace = SRGBColorSpace;
        }}
        aria-label="Nhân vật Bibo 3D"
      >
        {/* Ánh sáng ấm áp dịu nhẹ: đủ sáng để model vàng kem, không cháy trắng */}
        <ambientLight intensity={0.8} color="#fff4e0" />
        <hemisphereLight args={["#bfe3ff", "#ffe8c9", 0.35]} />
        <directionalLight position={[3, 5, 2]} intensity={1.2} color="#fff1d6" />
        <directionalLight position={[-3, 2, -3]} intensity={0.3} color="#ffe9d0" />

        {/* Ánh sáng môi trường "sunset": phản chiếu tự nhiên, giúp màu model tươi */}
        <EnvironmentFallback>
          <Suspense fallback={null}>
            <Environment preset="sunset" />
          </Suspense>
        </EnvironmentFallback>

        {/* Model Bibo 3D rigged thật (bắt buộc /models/bibo.glb tồn tại) */}
        <GlbErrorBoundary>
          <Suspense fallback={null}>
            <GlbBibo status={status} />
          </Suspense>
        </GlbErrorBoundary>

        {/* KHÔNG có sàn/bục đứng: Bibo lơ lửng tự nhiên giữa màn hình,
            đúng chất video call face-to-face với bé */}

        {/* Khóa góc quay để bé không xoay lộn ngược nhân vật */}
        <OrbitControls
          enableZoom={false}
          enablePan={false}
          enableDamping
          dampingFactor={0.08}
          minPolarAngle={Math.PI / 2.7}
          maxPolarAngle={Math.PI / 1.85}
          minAzimuthAngle={-Math.PI / 3.2}
          maxAzimuthAngle={Math.PI / 3.2}
        />
      </Canvas>
    </WebGLFallback>
  );
}
