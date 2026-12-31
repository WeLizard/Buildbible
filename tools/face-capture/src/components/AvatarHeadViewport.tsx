import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import {
  Eye,
  RotateCcw,
  ScanEye,
  Sparkles,
  Grid3X3,
  SlidersHorizontal,
  ChevronDown,
  ChevronUp,
  AlertTriangle,
  Loader2,
} from 'lucide-react';
import {
  OPENXR_IDX,
  openXr68ToArkit52,
  type Tongue5DofMetrics,
} from '../services/openxrShapes';
import { FACECAP_SHAPES } from '../services/arkitShapes';
import type { TrackingEngineMode } from '../services/faceTracker';
import { createAnatomicalTongueRig } from '../services/anatomicalTongue3d';
import { BASE_URL } from '../services/buildbible';

export type AvatarShadingMode = 'pbr' | 'clay' | 'xray' | 'wireframe';
export type AvatarCameraPreset = 'front' | 'threeQuarter' | 'mouth';

interface AvatarHeadViewportProps {
  openxrWeights: number[]; // 68 OpenXR blendshapes
  rotation: [number, number, number]; // [yaw, pitch, roll] deg
  tongueMetrics: Tongue5DofMetrics;
  engine: TrackingEngineMode;
  hasFace: boolean;
  replaying: boolean;
}

const CAMERA_PRESETS: Record<
  AvatarCameraPreset,
  { pos: [number, number, number]; target: [number, number, number]; label: string }
> = {
  front: { pos: [0, 0.06, 2.55], target: [0, 0.0, 0.0], label: 'Анфас' },
  threeQuarter: { pos: [1.18, 0.22, 2.18], target: [0, 0.0, 0.0], label: '3/4' },
  mouth: { pos: [0.16, -0.26, 1.32], target: [0, -0.26, 0.22], label: 'Рот и язык' },
};

/**
 * Generates a subtle radial studio vignette backdrop texture (like Blender / Marmoset viewport).
 */
function createStudioBackdropTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 512;
  canvas.height = 512;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const grad = ctx.createRadialGradient(256, 224, 30, 256, 256, 360);
    const theme = getComputedStyle(document.documentElement);
    grad.addColorStop(0, theme.getPropertyValue('--sheet-up').trim() || '#243440');
    grad.addColorStop(1, theme.getPropertyValue('--ink-deep').trim() || '#0d151b');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 512, 512);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

export const AvatarHeadViewport: React.FC<AvatarHeadViewportProps> = ({
  openxrWeights,
  rotation,
  tongueMetrics,
  engine,
  hasFace, replaying,
}) => {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [shadingMode, setShadingMode] = useState<AvatarShadingMode>('pbr');
  const [cameraPreset, setCameraPreset] = useState<AvatarCameraPreset>('front');
  const [syncHeadPose, setSyncHeadPose] = useState<boolean>(true);
  const [dockExpanded, setDockExpanded] = useState<boolean>(true);
  const [isLoadingMesh, setIsLoadingMesh] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Live refs read inside Three.js RAF loop (zero React re-init overhead)
  const weightsRef = useRef<number[]>(openxrWeights);
  const rotationRef = useRef<[number, number, number]>(rotation);
  const tongueRef = useRef<Tongue5DofMetrics>(tongueMetrics);
  const shadingRef = useRef<AvatarShadingMode>(shadingMode);
  const syncPoseRef = useRef<boolean>(syncHeadPose);
  const presetTriggerRef = useRef<{ preset: AvatarCameraPreset; version: number }>({
    preset: 'front',
    version: 0,
  });

  weightsRef.current = openxrWeights;
  rotationRef.current = rotation;
  tongueRef.current = tongueMetrics;
  shadingRef.current = shadingMode;
  syncPoseRef.current = syncHeadPose;

  const applyPreset = (preset: AvatarCameraPreset) => {
    setCameraPreset(preset);
    presetTriggerRef.current = {
      preset,
      version: presetTriggerRef.current.version + 1,
    };
  };

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    let disposed = false;
    let renderer: THREE.WebGLRenderer | null = null;

    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: false,
        powerPreference: 'high-performance',
      });
    } catch (err) {
      setIsLoadingMesh(false);
      setLoadError(
        err instanceof Error ? err.message : 'WebGL недоступен в текущем браузере'
      );
      return;
    }

    // Detect software WebGL (SwiftShader / llvmpipe / Mesa) to guard frame cost
    const gl = renderer.getContext();
    const debugInfo = gl.getExtension('WEBGL_debug_renderer_info');
    const rendererStr = debugInfo
      ? String(gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL) || '')
      : '';
    const isSoftwareGl = /SwiftShader|llvmpipe|Software|Mesa/i.test(rendererStr);

    renderer.setPixelRatio(isSoftwareGl ? 1 : Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(container.clientWidth || 400, container.clientHeight || 360);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.02;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const handleContextLost = (e: Event) => {
      e.preventDefault();
      setLoadError('Потерян контекст WebGL — восстановление...');
    };
    const handleContextRestored = () => {
      setLoadError(null);
    };
    renderer.domElement.addEventListener('webglcontextlost', handleContextLost, false);
    renderer.domElement.addEventListener('webglcontextrestored', handleContextRestored, false);

    // Scene & Studio Environment
    const scene = new THREE.Scene();
    const backdropTex = createStudioBackdropTexture();
    scene.background = backdropTex;

    const pmremGenerator = new THREE.PMREMGenerator(renderer);
    const roomEnv = new RoomEnvironment();
    const envTarget = pmremGenerator.fromScene(roomEnv, 0.04);
    scene.environment = envTarget.texture;
    scene.environmentIntensity = 0.42;
    roomEnv.dispose();
    pmremGenerator.dispose();

    // Camera & OrbitControls
    const camera = new THREE.PerspectiveCamera(
      32,
      (container.clientWidth || 400) / Math.max(1, container.clientHeight || 360),
      0.08,
      40
    );
    camera.position.set(...CAMERA_PRESETS.front.pos);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 0.95;
    controls.maxDistance = 4.5;
    controls.maxPolarAngle = Math.PI * 0.72;
    controls.minPolarAngle = Math.PI * 0.22;
    controls.target.set(...CAMERA_PRESETS.front.target);
    controls.update();

    // Sculpted 3-Point Studio Lighting (balanced contrast — never blown out)
    const hemiLight = new THREE.HemisphereLight('#cbd5e1', '#0f172a', 0.45);
    scene.add(hemiLight);

    const keyLight = new THREE.DirectionalLight('#fff3e4', 1.65);
    keyLight.position.set(2.1, 2.2, 2.7);
    scene.add(keyLight);

    const fillLight = new THREE.DirectionalLight('#7dd3fc', 0.62);
    fillLight.position.set(-2.6, 0.5, 1.9);
    scene.add(fillLight);

    const rimLight = new THREE.DirectionalLight('#60a5fa', 1.25);
    rimLight.position.set(-0.5, 1.9, -2.5);
    scene.add(rimLight);

    // Subtle Studio Turntable Ring under head
    const ringGeo = new THREE.RingGeometry(0.56, 0.585, 64);
    const ringMat = new THREE.MeshBasicMaterial({
      color: '#38bdf8',
      transparent: true,
      opacity: 0.2,
      side: THREE.DoubleSide,
    });
    const ring = new THREE.Mesh(ringGeo, ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(0, -0.92, 0);
    scene.add(ring);

    // Root transform rotated by head tracking pose
    const headRoot = new THREE.Group();
    scene.add(headRoot);

    // References populated once /models/facecap.glb loads
    let headMorphMesh: THREE.Mesh | null = null;
    let morphIndexByArkitIdx: Int32Array | null = null;
    let eyeLeftNode: THREE.Object3D | null = null;
    let eyeRightNode: THREE.Object3D | null = null;
    let eyeLeftBaseRot = new THREE.Euler();
    let eyeRightBaseRot = new THREE.Euler();
    let headOriginalMap: THREE.Texture | null = null;
    let teethMeshRef: THREE.Mesh | null = null;
    let eyeMeshes: THREE.Mesh[] = [];

    // Dedicated Materials for Shading Modes (DoubleSide matches facecap.glb's doubleSided: true)
    const headPbrMat = new THREE.MeshStandardMaterial({
      color: '#ffffff',
      roughness: 0.6,
      metalness: 0.02,
      envMapIntensity: 0.52,
      side: THREE.DoubleSide,
    });

    const headClayMat = new THREE.MeshStandardMaterial({
      color: '#ccb9ab',
      roughness: 0.68,
      metalness: 0.04,
      envMapIntensity: 0.48,
      side: THREE.DoubleSide,
    });

    const headXrayMat = new THREE.MeshPhysicalMaterial({
      color: '#38bdf8',
      roughness: 0.25,
      metalness: 0.05,
      transparent: true,
      opacity: 0.22,
      depthWrite: false,
      side: THREE.DoubleSide,
    });

    const headWireMat = new THREE.MeshStandardMaterial({
      color: '#22d3ee',
      emissive: '#083344',
      roughness: 0.45,
      wireframe: true,
      side: THREE.DoubleSide,
    });

    const eyePbrMat = new THREE.MeshPhysicalMaterial({
      color: '#ffffff',
      roughness: 0.08,
      metalness: 0.0,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
      envMapIntensity: 0.85,
      side: THREE.DoubleSide,
    });

    const teethPbrMat = new THREE.MeshPhysicalMaterial({
      color: '#f7f4ec',
      roughness: 0.22,
      metalness: 0.0,
      clearcoat: 0.8,
      clearcoatRoughness: 0.16,
      side: THREE.DoubleSide,
    });

    // Sculpted Anatomical 5-DOF Tongue (mounted & scaled precisely to facecap.glb's dental arch)
    const tongueRig = createAnatomicalTongueRig(
      Math.min(8, renderer.capabilities.getMaxAnisotropy())
    );
    const tongueAnchorPos = new THREE.Vector3(0, -0.34, 0.28);
    let tongueBaseScale = 0.36;
    tongueRig.root.position.copy(tongueAnchorPos);
    tongueRig.root.visible = false;
    headRoot.add(tongueRig.root);

    // The sculpted 3D head (models/facecap.glb, Meshopt). Its texture was KTX2; scripts/head-png.mjs turns it
    // into PNG at build time, because the KTX2 transcoder needs string eval, which tool pages may not run.
    const gltfLoader = new GLTFLoader();
    gltfLoader.setMeshoptDecoder(MeshoptDecoder);

    setIsLoadingMesh(true);
    setLoadError(null);

    gltfLoader.load(
      `${BASE_URL}models/facecap.glb`,
      (gltf) => {
        if (disposed) return;

        const model = gltf.scene;
        model.updateMatrixWorld(true);

        // Normalize model scale and center perfectly inside the studio viewport
        const rawBox = new THREE.Box3().setFromObject(model);
        const rawSize = new THREE.Vector3();
        const rawCenter = new THREE.Vector3();
        rawBox.getSize(rawSize);
        rawBox.getCenter(rawCenter);

        const targetHeight = 1.62;
        const scaleFactor = rawSize.y > 0.0001 ? targetHeight / rawSize.y : 1.0;

        const wrapper = new THREE.Group();
        model.scale.multiplyScalar(scaleFactor);
        model.position.set(
          -rawCenter.x * scaleFactor,
          -rawCenter.y * scaleFactor,
          -rawCenter.z * scaleFactor
        );
        wrapper.add(model);
        headRoot.add(wrapper);
        headRoot.updateMatrixWorld(true);

        // Locate Head Morph Mesh, Eyeballs, and Teeth inside facecap.glb
        eyeMeshes = [];
        model.traverse((obj) => {
          const nameLower = (obj.name || '').toLowerCase();

          if (nameLower === 'eyeleft') {
            eyeLeftNode = obj;
            eyeLeftBaseRot.copy(obj.rotation);
          } else if (nameLower === 'eyeright') {
            eyeRightNode = obj;
            eyeRightBaseRot.copy(obj.rotation);
          }

          if (obj instanceof THREE.Mesh) {
            // Preserve the albedo texture of the original facecap material
            const origMat = Array.isArray(obj.material) ? obj.material[0] : obj.material;
            const origMap =
              origMat && 'map' in origMat
                ? ((origMat as THREE.MeshStandardMaterial).map as THREE.Texture | null)
                : null;

            if (obj.morphTargetDictionary && obj.morphTargetInfluences) {
              headMorphMesh = obj;
              if (origMap) {
                origMap.colorSpace = THREE.SRGBColorSpace;
                headOriginalMap = origMap;
                headPbrMat.map = origMap;
                headPbrMat.color.set('#ffffff');
                headPbrMat.needsUpdate = true;
              } else {
                headPbrMat.color.set('#e5c1ac');
              }
              obj.material = headPbrMat;

              // Map all 52 canonical Face Cap / ARKit blendshapes to this mesh's morphTargetDictionary
              const dict = obj.morphTargetDictionary;
              const lookup = new Map<string, number>();
              for (const [k, idx] of Object.entries(dict)) {
                const clean = k.replace(/^.*\./, '').toLowerCase();
                lookup.set(clean, idx);
                lookup.set(k.toLowerCase(), idx);
              }
              const mapping = new Int32Array(52).fill(-1);
              for (const shape of FACECAP_SHAPES) {
                const found =
                  lookup.get(shape.name.toLowerCase()) ??
                  lookup.get(shape.mediapipeName.toLowerCase());
                if (found !== undefined) {
                  mapping[shape.index] = found;
                }
              }
              morphIndexByArkitIdx = mapping;
            } else {
              // Identify parent node name for teeth vs eyeballs
              const parentName = (obj.parent?.name || '').toLowerCase();
              if (parentName.includes('eye') || nameLower.includes('eye')) {
                if (origMap) {
                  origMap.colorSpace = THREE.SRGBColorSpace;
                  eyePbrMat.map = origMap;
                  eyePbrMat.needsUpdate = true;
                }
                obj.material = eyePbrMat;
                eyeMeshes.push(obj);
              } else if (parentName.includes('teeth') || nameLower.includes('teeth')) {
                teethMeshRef = obj;
                if (origMap) {
                  origMap.colorSpace = THREE.SRGBColorSpace;
                  teethPbrMat.map = origMap;
                  teethPbrMat.needsUpdate = true;
                }
                obj.material = teethPbrMat;
              }
            }
          }
        });

        // Anchor and scale the sculpted 5-DOF Tongue precisely inside the real teeth dental arch
        if (teethMeshRef) {
          const teethBox = new THREE.Box3().setFromObject(teethMeshRef);
          const teethCenter = new THREE.Vector3();
          const teethSize = new THREE.Vector3();
          teethBox.getCenter(teethCenter);
          teethBox.getSize(teethSize);

          tongueBaseScale = Math.max(0.22, Math.min(0.46, teethSize.x * 1.18));
          tongueAnchorPos.set(
            teethCenter.x,
            teethCenter.y - teethSize.y * 0.22,
            teethCenter.z - teethSize.z * 0.05
          );
          tongueRig.root.position.copy(tongueAnchorPos);

          // Update mouth close-up preset target dynamically to the exact teeth/mouth position
          CAMERA_PRESETS.mouth.target = [teethCenter.x, teethCenter.y - 0.02, teethCenter.z];
          CAMERA_PRESETS.mouth.pos = [
            teethCenter.x + 0.16,
            teethCenter.y - 0.04,
            teethCenter.z + 1.05,
          ];
        }

        setIsLoadingMesh(false);
      },
      undefined,
      (err) => {
        if (disposed) return;
        console.error('[AvatarHeadViewport] Failed to load /models/facecap.glb:', err);
        setIsLoadingMesh(false);
        setLoadError(
          err instanceof Error
            ? `Ошибка загрузки 3D-головы: ${err.message}`
            : 'Не удалось загрузить 3D-модель головы'
        );
      }
    );

    // Apply Shading Mode Switch cleanly
    let lastAppliedShading: AvatarShadingMode | null = null;
    const applyShading = (mode: AvatarShadingMode) => {
      if (lastAppliedShading === mode || !headMorphMesh) return;
      lastAppliedShading = mode;

      if (mode === 'pbr') {
        headMorphMesh.material = headPbrMat;
        if (teethMeshRef) teethMeshRef.material = teethPbrMat;
        eyeMeshes.forEach((m) => (m.material = eyePbrMat));
      } else if (mode === 'clay') {
        headMorphMesh.material = headClayMat;
        if (teethMeshRef) teethMeshRef.material = teethPbrMat;
        eyeMeshes.forEach((m) => (m.material = eyePbrMat));
      } else if (mode === 'xray') {
        headMorphMesh.material = headXrayMat;
        if (teethMeshRef) teethMeshRef.material = teethPbrMat;
        eyeMeshes.forEach((m) => (m.material = eyePbrMat));
      } else {
        headMorphMesh.material = headWireMat;
        if (teethMeshRef) teethMeshRef.material = teethPbrMat;
        eyeMeshes.forEach((m) => (m.material = eyePbrMat));
      }
    };

    // Camera preset lerp state
    let lastPresetVer = presetTriggerRef.current.version;
    let camLerpActive = false;
    const desiredCamPos = new THREE.Vector3(...CAMERA_PRESETS.front.pos);
    const desiredCamTarget = new THREE.Vector3(...CAMERA_PRESETS.front.target);

    // Smoothed head rotation
    const curRot = { yaw: 0, pitch: 0, roll: 0 };

    // ResizeObserver for crisp responsive viewport
    const resizeObserver = new ResizeObserver((entries) => {
      if (!renderer) return;
      for (const entry of entries) {
        const w = Math.max(100, entry.contentRect.width);
        const h = Math.max(100, entry.contentRect.height);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
      }
    });
    resizeObserver.observe(container);

    // 60 FPS Animation Loop
    let animId = 0;
    const animate = () => {
      animId = requestAnimationFrame(animate);

      applyShading(shadingRef.current);

      // Smooth camera preset transition
      if (presetTriggerRef.current.version !== lastPresetVer) {
        lastPresetVer = presetTriggerRef.current.version;
        const p = CAMERA_PRESETS[presetTriggerRef.current.preset];
        desiredCamPos.set(...p.pos);
        desiredCamTarget.set(...p.target);
        camLerpActive = true;
      }
      if (camLerpActive) {
        camera.position.lerp(desiredCamPos, 0.14);
        controls.target.lerp(desiredCamTarget, 0.14);
        if (
          camera.position.distanceTo(desiredCamPos) < 0.012 &&
          controls.target.distanceTo(desiredCamTarget) < 0.012
        ) {
          camLerpActive = false;
        }
      }

      const oxr = weightsRef.current;
      const g = (idx: number) => {
        const v = oxr[idx];
        return Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0;
      };

      // 1. Head Orientation
      const [rawYaw, rawPitch, rawRoll] = rotationRef.current;
      const targetYaw = syncPoseRef.current ? THREE.MathUtils.degToRad(-rawYaw * 0.72) : 0;
      const targetPitch = syncPoseRef.current ? THREE.MathUtils.degToRad(rawPitch * 0.62) : 0;
      const targetRoll = syncPoseRef.current ? THREE.MathUtils.degToRad(-rawRoll * 0.58) : 0;
      curRot.yaw += (targetYaw - curRot.yaw) * 0.22;
      curRot.pitch += (targetPitch - curRot.pitch) * 0.22;
      curRot.roll += (targetRoll - curRot.roll) * 0.22;
      headRoot.rotation.set(curRot.pitch, curRot.yaw, curRot.roll);

      // 2. Drive All 52 Sculpted Morph Targets on facecap.glb
      if (headMorphMesh && headMorphMesh.morphTargetInfluences && morphIndexByArkitIdx) {
        const arkit52 = openXr68ToArkit52(oxr);
        const influences = headMorphMesh.morphTargetInfluences;
        for (let i = 0; i < 52; i++) {
          const targetIdx = morphIndexByArkitIdx[i];
          if (targetIdx >= 0 && targetIdx < influences.length) {
            influences[targetIdx] = arkit52[i];
          }
        }
      }

      // 3. Drive Real Sculpted Eyeballs Gaze (OpenXR Eyes Look)
      // Note: under facecap.glb's +90° X grp_scale, local X = vertical pitch, local Z = horizontal yaw
      if (eyeLeftNode) {
        const yawL = (g(OPENXR_IDX.EYES_LOOK_LEFT_L) - g(OPENXR_IDX.EYES_LOOK_RIGHT_L)) * 0.3;
        const pitchL = (g(OPENXR_IDX.EYES_LOOK_DOWN_L) - g(OPENXR_IDX.EYES_LOOK_UP_L)) * 0.22;
        eyeLeftNode.rotation.set(
          eyeLeftBaseRot.x + pitchL,
          eyeLeftBaseRot.y,
          eyeLeftBaseRot.z + yawL
        );
      }
      if (eyeRightNode) {
        const yawR = (g(OPENXR_IDX.EYES_LOOK_LEFT_R) - g(OPENXR_IDX.EYES_LOOK_RIGHT_R)) * 0.3;
        const pitchR = (g(OPENXR_IDX.EYES_LOOK_DOWN_R) - g(OPENXR_IDX.EYES_LOOK_UP_R)) * 0.22;
        eyeRightNode.rotation.set(
          eyeRightBaseRot.x + pitchR,
          eyeRightBaseRot.y,
          eyeRightBaseRot.z + yawR
        );
      }

      // 4. Sculpted Continuous Spline-Deformed 5-DOF 3D Tongue inside oral cavity (OpenXR 63..67)
      const jawDrop = g(OPENXR_IDX.JAW_DROP);
      const tOut = Math.max(g(OPENXR_IDX.TONGUE_OUT), tongueRef.current.out);
      const tLeft = Math.max(g(OPENXR_IDX.TONGUE_LEFT), tongueRef.current.left);
      const tRight = Math.max(g(OPENXR_IDX.TONGUE_RIGHT), tongueRef.current.right);
      const tUp = Math.max(g(OPENXR_IDX.TONGUE_UP), tongueRef.current.up);
      const tDown = Math.max(g(OPENXR_IDX.TONGUE_DOWN), tongueRef.current.down);

      tongueRig.updatePose(
        {
          jawDrop,
          out: tOut,
          left: tLeft,
          right: tRight,
          up: tUp,
          down: tDown,
        },
        tongueAnchorPos,
        tongueBaseScale,
        shadingRef.current === 'xray'
      );

      controls.update();
      renderer?.render(scene, camera);
    };

    animId = requestAnimationFrame(animate);

    return () => {
      disposed = true;
      cancelAnimationFrame(animId);
      resizeObserver.disconnect();
      controls.dispose();
      renderer?.domElement.removeEventListener('webglcontextlost', handleContextLost);
      renderer?.domElement.removeEventListener('webglcontextrestored', handleContextRestored);

      scene.traverse((obj) => {
        if (obj instanceof THREE.Mesh) {
          obj.geometry?.dispose();
        }
      });
      headPbrMat.dispose();
      headClayMat.dispose();
      headXrayMat.dispose();
      headWireMat.dispose();
      eyePbrMat.dispose();
      teethPbrMat.dispose();
      tongueRig.dispose();
      ringGeo.dispose();
      ringMat.dispose();
      headOriginalMap?.dispose();
      backdropTex.dispose();
      envTarget.dispose();
      renderer?.dispose();
    };
  }, []);

  const tongueOutVal = Math.max(
    openxrWeights[OPENXR_IDX.TONGUE_OUT] || 0,
    tongueMetrics.out
  );

  return (
    <div className="k-panel capture-head">
      <div className="k-panel-head">
        <h2>3D-голова · {replaying ? 'Дубль' : engine === 'glr-v4' ? 'GLR v4' : 'MediaPipe'}</h2>
        {hasFace && tongueOutVal > 0.14 && <small>Язык {Math.round(tongueOutVal * 100)}%</small>}
        <button className="k-btn is-sign" onClick={() => setDockExpanded(v => !v)} aria-expanded={dockExpanded}
          title={dockExpanded ? 'Свернуть панель 3D-вьюпорта' : 'Показать панель 3D-вьюпорта'}>
          {dockExpanded ? <ChevronDown size={16}/> : <ChevronUp size={16}/>}
        </button>
      </div>
      <div className="head-scene">
      {/* WebGL Canvas Mount */}
      <div ref={mountRef} className="w-full h-full cursor-grab active:cursor-grabbing" />

      {/* Mesh Loading Overlay */}
      {isLoadingMesh && !loadError && (
        <div className="absolute inset-0 bg-slate-950/75 backdrop-blur-xs flex flex-col items-center justify-center z-20 pointer-events-none">
          <Loader2 className="w-7 h-7 text-cyan-400 animate-spin mb-2" />
          <span className="text-xs font-medium text-slate-300">
            Загрузка 3D-головы (52 ARKit + OpenXR 68)...
          </span>
        </div>
      )}

      {/* WebGL / Asset Error Fallback */}
      {loadError && (
        <div className="absolute inset-0 bg-slate-950/95 flex flex-col items-center justify-center p-6 text-center z-20">
          <AlertTriangle className="w-8 h-8 text-amber-400 mb-2" />
          <p className="text-xs font-semibold text-white mb-1">3D-вьюпорт недоступен</p>
          <p className="text-[11px] text-slate-400 max-w-xs">{loadError}</p>
        </div>
      )}

      </div>
      {dockExpanded && (
        <div className="head-dock">
          {/* Shading / Inspection Modes */}
          <div className="flex items-center gap-1">
            {(
              [
                { id: 'pbr', label: 'Студия PBR', icon: Sparkles },
                { id: 'clay', label: 'Глина', icon: Eye },
                { id: 'xray', label: 'Рентген рта', icon: ScanEye },
                { id: 'wireframe', label: 'Сетка', icon: Grid3X3 },
              ] as const
            ).map((m) => {
              const Icon = m.icon;
              const active = shadingMode === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  aria-label={m.label} title={m.label}
                  aria-pressed={active}
                  onClick={() => setShadingMode(m.id)}
                  className="k-btn is-small"
                >
                  <Icon className="w-3 h-3" />

                </button>
              );
            })}
          </div>

          {/* Camera Presets & Pose Sync */}
          <div className="flex items-center gap-1">
            {(Object.keys(CAMERA_PRESETS) as AvatarCameraPreset[]).map((pKey) => (
              <button
                key={pKey}
                type="button"
                aria-pressed={cameraPreset === pKey} onClick={() => applyPreset(pKey)}
                className="k-btn is-small"
              >
                {CAMERA_PRESETS[pKey].label}
              </button>
            ))}

            <button
              type="button"
              onClick={() => setSyncHeadPose((v) => !v)}
              className={`p-1.5 rounded-lg border transition ${
                syncHeadPose
                  ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                  : 'bg-slate-800/70 text-slate-400 border-slate-700/60 hover:text-white'
              }`}
              title={
                syncHeadPose
                  ? 'Синхронизация поворота головы включена'
                  : 'Голова зафиксирована анфас (только мимика)'
              }
            >
              <SlidersHorizontal className="w-3 h-3" />
            </button>

            <button
              type="button"
              onClick={() => applyPreset('front')}
              className="p-1.5 rounded-lg bg-slate-800/70 hover:bg-slate-700 text-slate-300 hover:text-white transition"
              title="Сбросить ракурс камеры"
            >
              <RotateCcw className="w-3 h-3" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
