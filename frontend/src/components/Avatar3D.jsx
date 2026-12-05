/**
 * Avatar3D.jsx - Nhân vật Bibo (gà con 3D dễ thương) với lip-sync theo giọng nói.
 *
 * - Dựng hoàn toàn bằng các mesh cơ bản của Three.js (Sphere, Cone) qua
 *   @react-three/fiber — không cần tải model ngoài, nhẹ và nhanh.
 *   (Nếu muốn dùng model .glb riêng: đặt file vào frontend/public/models/bibo.glb
 *    và dùng useGLTF("/models/bibo.glb") từ @react-three/drei thay cho BiboChick.)
 * - Lip-sync thời gian thực: mỏ dưới mở theo biên độ âm thanh từ audioAnalyzer.
 * - 4 trạng thái biểu cảm: idle (lơ lửng + chớp mắt), listening (nghiêng người tới),
 *   thinking (mắt đảo + lắc nhẹ), speaking (nhép mỏ + nảy người theo nhịp nói).
 */

import { Component, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { ContactShadows, OrbitControls } from "@react-three/drei";
import { MathUtils } from "three";
import { getMouthLevel } from "../utils/audioAnalyzer";

/** Nhân vật gà con Bibo — toàn bộ animation chạy trong useFrame (60 FPS). */
function BiboChick({ status }) {
  const bodyRef = useRef(); // Toàn thân (lơ lửng, nghiêng, xoay)
  const eyesRef = useRef(); // Cụm 2 mắt (chớp mắt = bóp scale Y)
  const pupilsRef = useRef(); // Cụm 2 đồng tử (đảo mắt khi suy nghĩ)
  const lowerBeakRef = useRef(); // Mỏ dưới (lip-sync)

  const nextBlinkAtRef = useRef(2.0); // Thời điểm chớp mắt tiếp theo
  const blinkUntilRef = useRef(0); // Thời điểm kết thúc cái chớp mắt
  const mouthLevelRef = useRef(0); // Mức mở miệng đã làm mượt

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;
    const body = bodyRef.current;
    if (!body) return;

    // ---------- 1. IDLE: lơ lửng & lắc lư nhẹ như đang thở ----------
    const floatY = Math.sin(t * 1.6) * 0.06;
    let targetRotX = 0;
    let targetRotY = Math.sin(t * 0.7) * 0.07;
    let targetY = floatY;

    // ---------- 2. LISTENING: nghiêng người về phía trước chăm chú nghe ----------
    if (status === "listening") {
      targetRotX = 0.16;
      targetRotY = Math.sin(t * 1.1) * 0.04;
      targetY = floatY + 0.04;
    }

    // ---------- 3. THINKING: lắc nhẹ 2 bên như đang trầm tư ----------
    if (status === "thinking") {
      targetRotY = Math.sin(t * 1.5) * 0.16;
      targetRotX = -0.04;
    }

    // Dùng damp để mọi chuyển động mượt mà theo thời gian thực (không phụ thuộc FPS)
    body.rotation.x = MathUtils.damp(body.rotation.x, targetRotX, 4, delta);
    body.rotation.y = MathUtils.damp(body.rotation.y, targetRotY, 4, delta);
    body.position.y = MathUtils.damp(body.position.y, targetY - 0.05, 5, delta);

    // ---------- 4. CHỚP MẮT NGẪU NHIÊN (2-5 giây/lần) ----------
    if (t > nextBlinkAtRef.current) {
      blinkUntilRef.current = t + 0.14; // Chớp trong 0.14 giây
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

    // ---------- 5. THINKING: đồng tử đảo qua lại ----------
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

    // ---------- 6. LIP-SYNC: mỏ dưới mở theo biên độ giọng nói ----------
    const targetMouth = status === "speaking" ? getMouthLevel() : 0;
    mouthLevelRef.current = Math.max(targetMouth, mouthLevelRef.current * 0.72);
    const open = mouthLevelRef.current;
    if (lowerBeakRef.current) {
      lowerBeakRef.current.rotation.x = open * 0.85; // Xoay mỏ dưới xuống dưới
      lowerBeakRef.current.position.y = -0.06 - open * 0.05;
    }
    // Nhảy nhót nhẹ theo nhịp nói cho sinh động
    if (status === "speaking") {
      body.position.y += open * 0.04;
    }
  });

  return (
    <group ref={bodyRef} position={[0, -0.05, 0]}>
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
        {/* Tròng trắng 2 bên */}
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
          {/* Tia sáng long lanh trên đồng tử */}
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

      {/* Mỏ trên (cố định) — hình nón xoay 90° chỉa về phía trước */}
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

/** Fallback khi trình duyệt/máy không hỗ trợ WebGL: vẫn hiện gà con 2D dễ thương. */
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
        {/* Ánh sáng tươi sáng, dịu nhẹ cho trẻ em */}
        <ambientLight intensity={0.85} />
        <directionalLight position={[3, 5, 4]} intensity={1.15} />
        <directionalLight position={[-3, 2, -2]} intensity={0.35} />

        <BiboChick status={status} />

        {/* Đổ bóng mềm dưới chân — nhẹ hơn shadow map truyền thống rất nhiều */}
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
