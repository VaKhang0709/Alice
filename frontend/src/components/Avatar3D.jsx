/**
 * Avatar3D.jsx - Nhân vật Bibo 3D với animation thủ tục (procedural animation).
 *
 * Ưu tiên nạp model thật từ `frontend/public/models/little_chick.glb` (qua useGLTF).
 * Vì model .glb KHÔNG có rig xương, toàn bộ chuyển động được tạo bằng code
 * trong useFrame (lơ lửng, thở, nghiêng đầu, nhún nhảy squash & stretch theo âm thanh).
 *
 * Nếu file .glb chưa tồn tại / lỗi nạp -> tự động dùng chú gà con dựng bằng
 * mesh cơ bản (BiboChick) làm fallback, app không bao giờ crash.
 */

import { Component, Suspense, useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { ContactShadows, OrbitControls, useGLTF } from "@react-three/drei";
import { Box3, MathUtils, Vector3 } from "three";
import { getMouthLevel } from "../utils/audioAnalyzer";

const MODEL_URL = "/models/little_chick.glb";

/**
 * Hook animation thủ tục DÙNG CHUNG cho cả model .glb lẫn gà con fallback.
 * Mọi chuyển động đều dùng MathUtils.damp nên mượt ở mọi tốc độ khung hình.
 *
 * @param {React.RefObject} bodyRef - ref của <group> gốc chứa nhân vật
 * @param {string} status - "idle" | "listening" | "thinking" | "speaking"
 */
function useProceduralMotion(bodyRef, status) {
  const voiceLevelRef = useRef(0); // Biên độ giọng nói đã làm mượt

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;
    const body = bodyRef.current;
    if (!body) return;

    // ---------- IDLE: lơ lửng hình sin + lắc lư nhẹ ----------
    const floatY = Math.sin(t * 1.6) * 0.06;
    let targetRotX = 0;
    let targetRotY = Math.sin(t * 0.7) * 0.07;
    let targetRotZ = 0;
    let targetY = floatY;

    // ---------- LISTENING: nghiêng người/đầu về phía trước, mắt hướng vào bé ----------
    if (status === "listening") {
      targetRotX = 0.16;
      targetRotY = Math.sin(t * 1.1) * 0.04;
      targetY = floatY + 0.04;
    }

    // ---------- THINKING: nghiêng đầu sang một bên + xoay nhẹ đăm chiêu ----------
    if (status === "thinking") {
      targetRotZ = 0.14;
      targetRotY = Math.sin(t * 1.5) * 0.16;
      targetRotX = -0.04;
    }

    body.rotation.x = MathUtils.damp(body.rotation.x, targetRotX, 4, delta);
    body.rotation.y = MathUtils.damp(body.rotation.y, targetRotY, 4, delta);
    body.rotation.z = MathUtils.damp(body.rotation.z, targetRotZ, 4, delta);
    body.position.y = MathUtils.damp(body.position.y, targetY - 0.05, 5, delta);

    // ---------- HIỆU ỨNG THỞ: Scale Y phồng nhẹ, X/Z thu nhẹ (nhịp chậm) ----------
    const breathe = Math.sin(t * 2.2);
    let scaleY = 1 + breathe * 0.018;
    let scaleXZ = 1 - breathe * 0.012;

    // ---------- SPEAKING: nhún nhảy + Squash & Stretch theo biên độ giọng nói ----------
    // (Lip-sync thay thế cho model không có rig: cả người nhép theo nhịp ríu rít)
    const targetVoice = status === "speaking" ? getMouthLevel() : 0;
    voiceLevelRef.current = Math.max(targetVoice, voiceLevelRef.current * 0.72);
    const voice = voiceLevelRef.current;
    if (status === "speaking") {
      body.position.y += voice * 0.16; // Nảy lên theo tiếng nói
      scaleY += voice * 0.12; // Duỗi dọc
      scaleXZ -= voice * 0.07; // Co ngang -> cảm giác đàn hồi dễ thương
    }

    body.scale.set(scaleXZ, scaleY, scaleXZ);
  });

  return voiceLevelRef;
}

/**
 * Model .glb thật của Bibo: tự động CENTER + SCALE vừa khung nhìn.
 * (Ném lỗi khi file thiếu -> GlbErrorBoundary bên dưới sẽ bắt và dùng fallback.)
 */
function GlbBibo({ status }) {
  const { scene } = useGLTF(MODEL_URL);
  const bodyRef = useRef();

  // Đo bounding box 1 lần để chuẩn hóa kích thước & vị trí model
  const normalization = useMemo(() => {
    const box = new Box3().setFromObject(scene);
    const size = box.getSize(new Vector3());
    const center = box.getCenter(new Vector3());
    // Đưa chiều cao model về ~2.1 đơn vị thế giới cho vừa khung camera
    const scale = 2.1 / (size.y || 1);
    return { scale, center, minY: box.min.y };
  }, [scene]);

  useProceduralMotion(bodyRef, status);

  return (
    <group ref={bodyRef}>
      <group
        scale={normalization.scale}
        position={[
          -normalization.center.x * normalization.scale, // Căn giữa trục X
          -normalization.minY * normalization.scale - 1.15, // Đặt chân chạm "sàn" ảo
          -normalization.center.z * normalization.scale, // Căn giữa trục Z
        ]}
      >
        <primitive object={scene} />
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
      "Không nạp được /models/little_chick.glb -> dùng gà con dựng bằng code làm fallback.",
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

/**
 * Khung Canvas 3D chính của Bibo.
 * Props: status = "idle" | "listening" | "thinking" | "speaking"
 */
export default function Avatar3D({ status = "idle" }) {
  return (
    <WebGLFallback>
      <Canvas
        // Giới hạn pixel ratio để giữ 60 FPS trên máy phổ thông
        dpr={[1, 1.75]}
        camera={{ position: [0, 0.35, 4.4], fov: 38 }}
        gl={{ antialias: true, alpha: true }}
        aria-label="Nhân vật Bibo 3D"
      >
        {/* Soft Studio Lighting: ánh sáng đa hướng dịu mắt, tươi sáng cho trẻ em */}
        <ambientLight intensity={0.7} />
        <hemisphereLight args={["#bfe3ff", "#ffe8c9", 0.5]} />
        <directionalLight position={[3, 5, 4]} intensity={1.1} />
        <directionalLight position={[-3, 3, -3]} intensity={0.4} />
        <directionalLight position={[0, 2, -4]} intensity={0.25} />

        {/* Ưu tiên model .glb thật; thiếu file thì dùng gà con dựng bằng code */}
        <GlbErrorBoundary fallback={<BiboChick status={status} />}>
          <Suspense fallback={null}>
            <GlbBibo status={status} />
          </Suspense>
        </GlbErrorBoundary>

        {/* Đổ bóng mềm dưới chân — tạo cảm giác chân thực, mềm mại */}
        <ContactShadows
          position={[0, -1.3, 0]}
          opacity={0.32}
          scale={6.5}
          blur={2.6}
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
