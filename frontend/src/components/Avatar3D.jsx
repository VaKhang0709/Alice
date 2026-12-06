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
import { ContactShadows, Environment, OrbitControls, useGLTF } from "@react-three/drei";
import { Box3, MathUtils, SRGBColorSpace, Vector3 } from "three";
import { getMouthLevel } from "../utils/audioAnalyzer";

const MODEL_URL = "/models/bibo.glb";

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
  const voiceLevelRef = useRef(0); // Biên độ giọng nói đã làm mượt
  const celebrateStartRef = useRef(null); // Mốc bắt đầu điệu nhảy ăn mừng
  const restPoseRef = useRef(null); // Tư thế xoay GỐC của các khớp xương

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

    // ---------- HIỆU ỨNG THỞ: Scale Y phồng nhẹ, X/Z thu nhẹ (nhịp chậm) ----------
    const breathe = Math.sin(t * 2.2);
    let scaleY = 1 + breathe * 0.015;
    let scaleXZ = 1 - breathe * 0.01;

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
      body.position.y = baseY + hop * 0.85; // nhảy vút lên cao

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

    // ---------- DANCING / SINGING: nhảy múa tưng bừng theo nhịp hát ----------
    if (status === "dancing") {
      const beat = Math.abs(Math.sin(t * 4.2)); // nhịp nhảy đều đặn

      body.rotation.x = MathUtils.damp(body.rotation.x, 0, 8, delta);
      body.rotation.z = Math.sin(t * 4.2) * 0.08; // lắc người theo nhịp
      body.rotation.y = Math.sin(t * 2.1) * 0.45; // xoay nhẹ thân mình qua lại
      body.position.y = baseY + beat * 0.4; // nhún chân nhảy lên cao liên tục

      scaleY = 1 + beat * 0.08;
      scaleXZ = 1 - beat * 0.05;
      body.scale.set(scaleXZ, scaleY, scaleXZ);

      // Khung xương: vỗ 2 cánh liên tục rất vui mắt + đầu nhún theo nhịp
      const rest = restPoseRef.current;
      if (bones && rest) {
        const wingFlap = Math.sin(t * 9) * 0.55;
        if (bones.wingL && rest.wingL) bones.wingL.rotation.z = rest.wingL.z + wingFlap;
        if (bones.wingR && rest.wingR) bones.wingR.rotation.z = rest.wingR.z - wingFlap;
        if (bones.head && rest.head) {
          bones.head.rotation.x = rest.head.x + Math.sin(t * 4.2) * 0.18;
        }
        if (bones.tail && rest.tail) {
          bones.tail.rotation.y = rest.tail.y + Math.sin(t * 9) * 0.3;
        }
      }
      return;
    }

    // ---------- IDLE: bập bênh lơ lửng theo nhịp thở + thân hơi xoay theo chuột ----------
    const floatY = Math.sin(t * 2) * 0.05; // Lơ lửng theo nhịp sin
    let targetRotX = 0;
    let targetRotY = Math.sin(t * 0.7) * 0.07 + pointerX * 0.15;
    let targetRotZ = Math.sin(t * 1.5) * 0.03; // Nghiêng nhẹ qua lại cho sinh động
    let targetY = baseY + floatY;

    // ---------- LISTENING: nghiêng đầu về phía trước, nhìn thẳng vào bé ----------
    if (status === "listening") {
      targetRotX = 0.16;
      targetRotY = pointerX * 0.3; // Quay mặt theo đúng vị trí bé đang ngồi
      targetRotZ = 0;
      targetY = baseY + floatY + 0.04; // Rướn nhẹ lên như đang chăm chú nghe
    }

    // ---------- THINKING: nghiêng đầu sang một bên + xoay nhẹ đăm chiêu ----------
    if (status === "thinking") {
      targetRotZ = 0.14;
      targetRotY = Math.sin(t * 1.5) * 0.16;
      targetRotX = -0.04;
    }

    // ---------- STORYTELLING (kể chuyện): đung đưa chậm rãi, ấm áp, lắng đọng ----------
    if (status === "storytelling") {
      targetRotZ = Math.sin(t * 1.1) * 0.09; // thân hình đung đưa chậm rãi
      targetRotY = Math.sin(t * 0.6) * 0.12;
      targetRotX = 0.03; // hơi cúi nhẹ như đang kể cho bé nghe
      targetY = baseY + Math.sin(t * 1.4) * 0.04;
    }

    body.rotation.x = MathUtils.damp(body.rotation.x, targetRotX, 4, delta);
    body.rotation.y = MathUtils.damp(body.rotation.y, targetRotY, 4, delta);
    body.rotation.z = MathUtils.damp(body.rotation.z, targetRotZ, 4, delta);
    body.position.y = MathUtils.damp(body.position.y, targetY, 5, delta);

    // ---------- SPEAKING: nhún nhảy + Squash & Stretch theo biên độ giọng nói ----------
    let targetVoice = status === "speaking" ? getMouthLevel() : 0;
    if (status === "speaking" && targetVoice < 0.05) {
      // Khi Bibo đọc bằng giọng trình duyệt (Web Speech API) thì AnalyserNode không
      // đo được biên độ -> GIẢ LẬP nhịp nói để Bibo vẫn ríu rít nảy tưng bừng
      targetVoice = Math.abs(Math.sin(t * 11)) * (0.55 + 0.45 * Math.sin(t * 3.7)) * 0.85;
    }
    voiceLevelRef.current = Math.max(targetVoice, voiceLevelRef.current * 0.72);
    const voice = voiceLevelRef.current;
    if (status === "speaking") {
      body.position.y += voice * 0.16; // Nảy lên theo tiếng nói
      scaleY = 1 + voice * 0.15; // Duỗi dọc lên tới ~1.15
      scaleXZ = 1 - voice * 0.1; // Co ngang xuống còn ~0.9 -> squash & stretch đàn hồi
    }

    body.scale.set(scaleXZ, scaleY, scaleXZ);

    // ---------- ĐIỀU KHIỂN KHUNG XƯƠNG (chỉ model rigged, fallback bỏ qua) ----------
    const rest = restPoseRef.current;
    if (bones && rest) {
      // ĐẦU nhìn theo con trỏ chuột: cảm giác Bibo đang nhìn thẳng vào bé
      if (bones.head && rest.head) {
        const headTargetY = rest.head.y + pointerX * 0.5;
        // Nói chuyện: đầu GẬT GÙ theo nhịp nói; Kể chuyện: NGHIÊNG ĐẦU lắng đọng
        let headTargetX = rest.head.x - pointerY * 0.3;
        let headTargetZ = rest.head.z;
        if (status === "speaking") {
          headTargetX += Math.sin(t * 8) * voice * 0.3;
        }
        if (status === "storytelling") {
          headTargetZ += 0.14;
        }
        bones.head.rotation.y = MathUtils.damp(bones.head.rotation.y, headTargetY, 6, delta);
        bones.head.rotation.x = MathUtils.damp(bones.head.rotation.x, headTargetX, 6, delta);
        bones.head.rotation.z = MathUtils.damp(bones.head.rotation.z, headTargetZ, 5, delta);
      }

      // CÁNH: idle lắc lư nhẹ, speaking đập cánh nhẹ nhàng theo biên độ giọng nói
      const wingFlap =
        status === "speaking" ? voice * 0.7 : Math.sin(t * 2.2) * 0.08;
      if (bones.wingL && rest.wingL) {
        bones.wingL.rotation.z = rest.wingL.z + wingFlap;
      }
      if (bones.wingR && rest.wingR) {
        bones.wingR.rotation.z = rest.wingR.z - wingFlap;
      }

      // ĐUÔI: vẫy nhanh khi nói chuyện, lắc nhẹ lúc rảnh
      if (bones.tail && rest.tail) {
        bones.tail.rotation.y =
          rest.tail.y +
          (status === "speaking" ? Math.sin(t * 9) * voice * 0.35 : Math.sin(t * 1.6) * 0.06);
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

  // Tìm các khớp xương quan trọng theo tên (đã khảo sát cấu trúc file bibo.glb)
  const bones = useMemo(
    () => ({
      head: scene.getObjectByName("Bone_013"), // cổ/đầu trên cùng
      wingL: scene.getObjectByName("Bone_016"), // cánh bên trái (x âm)
      wingR: scene.getObjectByName("Bone_019"), // cánh bên phải (x dương)
      tail: scene.getObjectByName("Bone_005"), // đuôi phía sau
    }),
    [scene],
  );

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

/** Gà con Bibo dựng bằng mesh cơ bản — fallback khi chưa có file .glb. */
function BiboChick({ status }) {
  const bodyRef = useRef();
  const eyesRef = useRef(); // Cụm 2 mắt (chớp mắt = bóp scale Y)
  const pupilsRef = useRef(); // Cụm 2 đồng tử (đảo mắt khi suy nghĩ)
  const lowerBeakRef = useRef(); // Mỏ dưới (lip-sync)

  const nextBlinkAtRef = useRef(2.0);
  const blinkUntilRef = useRef(0);

  // Toàn thân: lơ lửng / thở / nghiêng / nhún nhảy theo giọng nói
  const voiceLevelRef = useProceduralMotion(bodyRef, status);

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;

    // ---------- CHỚP MẮT NGẪU NHIÊN (2-5 giây/lần) ----------
    if (t > nextBlinkAtRef.current) {
      blinkUntilRef.current = t + 0.14;
      nextBlinkAtRef.current = t + 2 + Math.random() * 3.5;
    }
    const isBlinking = t < blinkUntilRef.current;
    if (eyesRef.current) {
      eyesRef.current.scale.y = MathUtils.damp(
        eyesRef.current.scale.y,
        isBlinking ? 0.08 : 1,
        18,
        delta,
      );
    }

    // ---------- THINKING: đồng tử đảo qua lại ----------
    if (pupilsRef.current) {
      const lookX = status === "thinking" ? Math.sin(t * 2.6) * 0.05 : 0;
      const lookY = status === "thinking" ? Math.cos(t * 1.9) * 0.02 : 0;
      pupilsRef.current.position.x = MathUtils.damp(
        pupilsRef.current.position.x,
        lookX,
        6,
        delta,
      );
      pupilsRef.current.position.y = MathUtils.damp(
        pupilsRef.current.position.y,
        lookY,
        6,
        delta,
      );
    }

    // ---------- LIP-SYNC MỎ (fallback): mỏ dưới mở theo biên độ giọng nói ----------
    if (lowerBeakRef.current) {
      const open = voiceLevelRef.current;
      lowerBeakRef.current.rotation.x = open * 0.85;
      lowerBeakRef.current.position.y = -0.16 - open * 0.05;
    }
  });

  return (
    <group ref={bodyRef}>
      {/* Thân tròn vàng */}
      <mesh>
        <sphereGeometry args={[1.05, 48, 48]} />
        <meshStandardMaterial color="#FFD54F" roughness={0.55} />
      </mesh>

      {/* Bụng trắng kem */}
      <mesh position={[0, -0.38, 0.6]} scale={[1, 0.85, 0.6]}>
        <sphereGeometry args={[0.68, 32, 32]} />
        <meshStandardMaterial color="#FFF3D6" roughness={0.7} />
      </mesh>

      {/* Cụm lông nhọn trên đầu */}
      <mesh position={[0, 1.12, 0]} rotation={[0.15, 0, 0.12]}>
        <coneGeometry args={[0.15, 0.34, 20]} />
        <meshStandardMaterial color="#FFB300" roughness={0.6} />
      </mesh>

      {/* 2 cánh */}
      <mesh position={[-1.02, -0.08, 0.05]} rotation={[0, 0, 0.3]} scale={[0.28, 0.55, 0.72]}>
        <sphereGeometry args={[1, 24, 24]} />
        <meshStandardMaterial color="#FFCA28" roughness={0.6} />
      </mesh>
      <mesh position={[1.02, -0.08, 0.05]} rotation={[0, 0, -0.3]} scale={[0.28, 0.55, 0.72]}>
        <sphereGeometry args={[1, 24, 24]} />
        <meshStandardMaterial color="#FFCA28" roughness={0.6} />
      </mesh>

      {/* 2 chân nhỏ màu cam */}
      <mesh position={[-0.34, -1.02, 0.3]} scale={[1.15, 0.45, 1.35]}>
        <sphereGeometry args={[0.17, 20, 20]} />
        <meshStandardMaterial color="#FF8F00" roughness={0.6} />
      </mesh>
      <mesh position={[0.34, -1.02, 0.3]} scale={[1.15, 0.45, 1.35]}>
        <sphereGeometry args={[0.17, 20, 20]} />
        <meshStandardMaterial color="#FF8F00" roughness={0.6} />
      </mesh>

      {/* Cụm mắt (scale Y để chớp mắt) */}
      <group ref={eyesRef}>
        <mesh position={[-0.37, 0.3, 0.8]}>
          <sphereGeometry args={[0.21, 24, 24]} />
          <meshStandardMaterial color="#FFFFFF" roughness={0.2} />
        </mesh>
        <mesh position={[0.37, 0.3, 0.8]}>
          <sphereGeometry args={[0.21, 24, 24]} />
          <meshStandardMaterial color="#FFFFFF" roughness={0.2} />
        </mesh>

        {/* Cụm đồng tử (đảo khi suy nghĩ) */}
        <group ref={pupilsRef}>
          <mesh position={[-0.37, 0.3, 0.94]}>
            <sphereGeometry args={[0.105, 20, 20]} />
            <meshStandardMaterial color="#263238" roughness={0.15} />
          </mesh>
          <mesh position={[0.37, 0.3, 0.94]}>
            <sphereGeometry args={[0.105, 20, 20]} />
            <meshStandardMaterial color="#263238" roughness={0.15} />
          </mesh>
          <mesh position={[-0.33, 0.35, 1.02]}>
            <sphereGeometry args={[0.038, 12, 12]} />
            <meshBasicMaterial color="#FFFFFF" />
          </mesh>
          <mesh position={[0.41, 0.35, 1.02]}>
            <sphereGeometry args={[0.038, 12, 12]} />
            <meshBasicMaterial color="#FFFFFF" />
          </mesh>
        </group>
      </group>

      {/* Má hồng ửng */}
      <mesh position={[-0.66, -0.02, 0.68]} scale={[1, 0.7, 0.5]}>
        <sphereGeometry args={[0.15, 20, 20]} />
        <meshStandardMaterial color="#FF8A80" roughness={0.8} />
      </mesh>
      <mesh position={[0.66, -0.02, 0.68]} scale={[1, 0.7, 0.5]}>
        <sphereGeometry args={[0.15, 20, 20]} />
        <meshStandardMaterial color="#FF8A80" roughness={0.8} />
      </mesh>

      {/* Mỏ trên (cố định) */}
      <mesh position={[0, -0.1, 0.98]} rotation={[Math.PI / 2, 0, 0]}>
        <coneGeometry args={[0.18, 0.3, 24]} />
        <meshStandardMaterial color="#FF8F00" roughness={0.5} />
      </mesh>

      {/* Mỏ dưới (LIP-SYNC): xoay mở xuống theo biên độ âm thanh */}
      <group ref={lowerBeakRef} position={[0, -0.16, 0.96]}>
        <mesh rotation={[Math.PI / 2, 0, 0]}>
          <coneGeometry args={[0.13, 0.2, 24]} />
          <meshStandardMaterial color="#F57F00" roughness={0.5} />
        </mesh>
      </group>
    </group>
  );
}

/** Bắt lỗi nạp .glb (thiếu file / file hỏng) -> chuyển mượt sang gà con fallback. */
class GlbErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error) {
    console.info(
      "Không nạp được /models/bibo.glb -> dùng gà con dựng bằng code làm fallback.",
      error,
    );
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback;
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

        {/* Ưu tiên model .glb rigged thật; thiếu file thì dùng gà con dựng bằng code */}
        <GlbErrorBoundary fallback={<BiboChick status={status} />}>
          <Suspense fallback={null}>
            <GlbBibo status={status} />
          </Suspense>
        </GlbErrorBoundary>

        {/* BỤC SÂN KHẤU tròn phát sáng nhẹ dưới chân Bibo */}
        <mesh position={[0, -1.34, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <circleGeometry args={[1.55, 48]} />
          <meshBasicMaterial color="#ffd166" transparent opacity={0.28} />
        </mesh>
        <mesh position={[0, -1.335, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[1.55, 1.78, 48]} />
          <meshBasicMaterial color="#fbbf24" transparent opacity={0.5} />
        </mesh>

        {/* Đổ bóng mềm dưới chân — tạo cảm giác chân thực, mềm mại */}
        <ContactShadows
          position={[0, -1.37, 0]}
          opacity={0.4}
          scale={5}
          blur={2.4}
          far={3}
          color="#d97706"
        />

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
