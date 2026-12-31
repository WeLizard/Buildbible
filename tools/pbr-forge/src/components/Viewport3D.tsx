import { OrbitControls, roomEnvironment } from 'bb-viewer';
import { Canvas, type ThreeEvent, useThree, useFrame } from '@react-three/fiber';
import { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { createInspectionShaderMaterial } from '../engine/customShaders';
import { computeCollisionFreeExplodeOffsets, extractPhysicalSubShells } from '../engine/explodeLayout';
import type { CompositedPBRMaps } from '../engine/layerCompositor';
import { getRegisteredCanvas } from '../engine/textureRegistry';
import type {
  LightingConfig,
  MeshBundle,
  ReferenceBackdropConfig,
  ReferenceImageItem,
  ReferenceViewSlot,
  ShaderPreviewMode,
  UVCheckerDensity,
} from '../types/studio';

export interface CameraTargetRequest {
  position: [number, number, number];
  target: [number, number, number];
  nonce: number;
}

interface Viewport3DProps {
  paused: boolean;
  bundle: MeshBundle | null;
  activeMaterialSlotId: string | null;
  maps: CompositedPBRMaps | null;
  curvatureCanvas: HTMLCanvasElement | null;
  uncertaintyCanvas: HTMLCanvasElement | null;
  anomalyCanvas: HTMLCanvasElement | null;
  textureVersion: number;
  shaderMode: ShaderPreviewMode;
  checkerDensity: UVCheckerDensity;
  lighting: LightingConfig;
  explodeAmount: number;
  tool: 'orbit' | 'brush';
  cameraRequest: CameraTargetRequest | null;
  references: Partial<Record<ReferenceViewSlot, ReferenceImageItem>>;
  referenceBackdrop: ReferenceBackdropConfig;
  onPaintUV: (u: number, v: number, isStart: boolean) => void;
  onEndStroke: () => void;
}

function detectSoftwareWebGL(): boolean {
  if (typeof document === 'undefined') return false;
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
    if (!gl) return true;
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    if (ext) {
      const renderer = String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) || '');
      if (/SwiftShader|llvmpipe|softpipe|Software|Basic Render/i.test(renderer)) {
        return true;
      }
    }
  } catch {
    return false;
  }
  return false;
}

function makeFlatTexture(r: number, g: number, b: number): THREE.DataTexture {
  const data = new Uint8Array([r, g, b, 255]);
  const tex = new THREE.DataTexture(data, 1, 1);
  tex.needsUpdate = true;
  return tex;
}

function StudioEnvironmentRig({ lighting, isSoftwareGl }: { lighting: LightingConfig; isSoftwareGl: boolean }) {
  const { gl, scene, invalidate } = useThree();

  useEffect(() => {
    const environment = roomEnvironment(gl);
    scene.environment = environment;
    invalidate();
    return () => {
      scene.environment = null;
      environment.dispose();
    };
  }, [gl, scene, invalidate]);

  useEffect(() => {
    gl.toneMapping = THREE.ACESFilmicToneMapping;
    gl.toneMappingExposure = lighting.exposure;
    scene.background = new THREE.Color(lighting.backgroundHex);
    scene.fog = new THREE.Fog(lighting.backgroundHex, 10.0, 28.0);
    scene.environmentIntensity = lighting.envIntensity;
    invalidate();
  }, [gl, scene, lighting, invalidate]);

  const keyPos = useMemo<[number, number, number]>(() => {
    const az = (lighting.keyAzimuthDeg * Math.PI) / 180;
    const el = (lighting.keyElevationDeg * Math.PI) / 180;
    const dist = 5.2;
    return [
      dist * Math.cos(el) * Math.sin(az),
      Math.max(0.8, dist * Math.sin(el)),
      dist * Math.cos(el) * Math.cos(az),
    ];
  }, [lighting.keyAzimuthDeg, lighting.keyElevationDeg]);

  const rimPos = useMemo<[number, number, number]>(() => {
    const az = ((lighting.keyAzimuthDeg + 150) * Math.PI) / 180;
    return [Math.sin(az) * 4.5, 2.6, Math.cos(az) * 4.5];
  }, [lighting.keyAzimuthDeg]);

  return (
    <>
      <hemisphereLight
        args={[lighting.fillSkyColor, lighting.fillGroundColor, lighting.fillIntensity]}
      />
      <directionalLight
        position={keyPos}
        intensity={lighting.keyIntensity}
        color={lighting.keyColor}
        castShadow={!isSoftwareGl}
        shadow-mapSize-width={2048}
        shadow-mapSize-height={2048}
        shadow-bias={-0.00035}
      />
      <directionalLight
        position={rimPos}
        intensity={lighting.rimIntensity}
        color={lighting.rimColor}
      />
    </>
  );
}

function StudioFloor({ backgroundHex, hasModel }: { backgroundHex: string; hasModel: boolean }) {
  const shadowTex = useMemo(() => {
    const size = 128;
    const c = document.createElement('canvas');
    c.width = size;
    c.height = size;
    const ctx = c.getContext('2d')!;
    const g = ctx.createRadialGradient(size / 2, size / 2, 6, size / 2, size / 2, size / 2);
    g.addColorStop(0, 'rgba(0,0,0,0.45)');
    g.addColorStop(0.55, 'rgba(0,0,0,0.16)');
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, size, size);
    const tex = new THREE.CanvasTexture(c);
    tex.needsUpdate = true;
    return tex;
  }, []);

  useEffect(() => {
    return () => {
      shadowTex.dispose();
    };
  }, [shadowTex]);

  return (
    <group position={[0, -0.002, 0]}>
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[20, 20]} />
        <meshStandardMaterial color={backgroundHex} roughness={0.94} metalness={0.0} />
      </mesh>
      {hasModel && (
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.003, 0]}>
          <planeGeometry args={[2.5, 2.5]} />
          <meshBasicMaterial map={shadowTex} transparent depthWrite={false} />
        </mesh>
      )}
      <gridHelper args={[10, 20, '#2C3444', '#1E2430']} position={[0, 0.004, 0]} />
    </group>
  );
}

/**
 * 3-Panel Studio Reference Wall positioned cleanly in the background behind the 3D asset.
 * Uses subtle angled triptych framing (Side | Front | Back) with user-controlled opacity.
 */
function ReferenceBackdropPanel({
  item,
  position,
  rotationY,
  opacity,
}: {
  item: ReferenceImageItem;
  position: [number, number, number];
  rotationY: number;
  opacity: number;
}) {
  const { invalidate } = useThree();
  const [texture, setTexture] = useState<THREE.Texture | null>(null);

  useEffect(() => {
    let active = true;
    const loader = new THREE.TextureLoader();
    loader.load(item.dataUrl, (tex) => {
      if (!active) {
        tex.dispose();
        return;
      }
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.needsUpdate = true;
      setTexture(tex);
      invalidate();
    });
    return () => {
      active = false;
    };
  }, [item.dataUrl, invalidate]);

  useEffect(() => {
    return () => {
      texture?.dispose();
    };
  }, [texture]);

  useEffect(() => {
    invalidate();
  }, [opacity, invalidate]);

  if (!texture) return null;
  const aspect = item.width > 0 && item.height > 0 ? item.width / item.height : 1;
  const height = 1.65;
  const width = Math.min(2.1, Math.max(0.85, height * aspect));

  return (
    <group position={position} rotation={[0, rotationY, 0]}>
      {/* Subtle studio frame */}
      <mesh position={[0, 0, -0.012]}>
        <planeGeometry args={[width + 0.05, height + 0.05]} />
        <meshBasicMaterial
          color="#262D3B"
          transparent
          opacity={opacity * 0.75}
          depthWrite={false}
          side={THREE.DoubleSide}
        />
      </mesh>
      <mesh>
        <planeGeometry args={[width, height]} />
        <meshBasicMaterial
          map={texture}
          transparent
          opacity={opacity}
          depthWrite={false}
          toneMapped={false}
          side={THREE.DoubleSide}
        />
      </mesh>
    </group>
  );
}

function ReferenceBackdropWall({
  references,
  config,
}: {
  references: Partial<Record<ReferenceViewSlot, ReferenceImageItem>>;
  config: ReferenceBackdropConfig;
}) {
  if (!config.showInViewport) return null;
  const entries: { item: ReferenceImageItem; pos: [number, number, number]; rotY: number }[] = [];
  if (references.side) {
    entries.push({ item: references.side, pos: [-2.05, 1.05, -2.15], rotY: 0.24 });
  }
  if (references.front) {
    entries.push({ item: references.front, pos: [0, 1.05, -2.5], rotY: 0 });
  }
  if (references.back) {
    entries.push({ item: references.back, pos: [2.05, 1.05, -2.15], rotY: -0.24 });
  }
  if (entries.length === 0) return null;

  return (
    <group name="studio-reference-backdrop">
      {entries.map((e) => (
        <ReferenceBackdropPanel
          key={e.item.slot}
          item={e.item}
          position={e.pos}
          rotationY={e.rotY}
          opacity={config.opacity}
        />
      ))}
    </group>
  );
}

function CameraRig({
  request,
  tool,
  isSoftwareGl,
  defaultTargetY,
}: {
  request: CameraTargetRequest | null;
  tool: 'orbit' | 'brush';
  isSoftwareGl: boolean;
  defaultTargetY: number;
}) {
  const { camera, invalidate } = useThree();
  const gl = useThree(state => state.gl);
  const controlsRef = useRef<OrbitControls | null>(null);
  useEffect(() => {
    const controls = new OrbitControls(camera, gl.domElement);
    Object.assign(controls, {enableDamping: !isSoftwareGl, dampingFactor: 0.08,
      minDistance: 0.08, maxDistance: 15, maxPolarAngle: Math.PI * 0.88});
    const redraw = () => invalidate();
    controls.addEventListener('change', redraw);
    controlsRef.current = controls;
    return () => {
      controls.removeEventListener('change', redraw);
      controls.dispose();
      controlsRef.current = null;
    };
  }, [camera, gl, isSoftwareGl, invalidate]);
  useEffect(() => {
    if (controlsRef.current) controlsRef.current.enabled = tool === 'orbit';
  }, [tool, camera, gl]);
  useFrame(() => { controlsRef.current?.update(); });

  useEffect(() => {
    if (!controlsRef.current) return;
    controlsRef.current.target.set(0, defaultTargetY, 0);
    controlsRef.current.update();
    invalidate();
  }, [defaultTargetY, invalidate]);

  useEffect(() => {
    if (!request) return;
    camera.position.set(...request.position);
    if (controlsRef.current) {
      controlsRef.current.target.set(...request.target);
      controlsRef.current.update();
    } else {
      camera.lookAt(...request.target);
    }
    invalidate();
  }, [request, camera, invalidate]);

  return null;
}

function ModelScene({
  bundle,
  activeMaterialSlotId,
  maps,
  curvatureCanvas,
  uncertaintyCanvas,
  anomalyCanvas,
  textureVersion,
  shaderMode,
  checkerDensity,
  explodeAmount,
  tool,
  onPaintUV,
  onEndStroke,
  onFocusPoint,
}: {
  bundle: MeshBundle;
  activeMaterialSlotId: string | null;
  maps: CompositedPBRMaps | null;
  curvatureCanvas: HTMLCanvasElement | null;
  uncertaintyCanvas: HTMLCanvasElement | null;
  anomalyCanvas: HTMLCanvasElement | null;
  textureVersion: number;
  shaderMode: ShaderPreviewMode;
  checkerDensity: UVCheckerDensity;
  explodeAmount: number;
  tool: 'orbit' | 'brush';
  onPaintUV: (u: number, v: number, isStart: boolean) => void;
  onEndStroke: () => void;
  onFocusPoint: (pt: [number, number, number]) => void;
}) {
  const { gl, invalidate } = useThree();
  const paintingRef = useRef(false);
  const maxAnisotropy = useMemo(
    () => Math.min(16, Math.max(4, gl.capabilities.getMaxAnisotropy())),
    [gl],
  );

  const fallbackMaps = useMemo(
    () => ({
      base: makeFlatTexture(185, 190, 200),
      normal: makeFlatTexture(128, 128, 255),
      rough: makeFlatTexture(140, 140, 140),
      metal: makeFlatTexture(20, 20, 20),
      ao: makeFlatTexture(255, 255, 255),
      curv: makeFlatTexture(128, 128, 128),
      uq: makeFlatTexture(30, 140, 220),
      anomaly: makeFlatTexture(78, 86, 98),
      emis: makeFlatTexture(0, 0, 0),
    }),
    [],
  );

  useEffect(() => {
    return () => {
      Object.values(fallbackMaps).forEach((t) => t.dispose());
    };
  }, [fallbackMaps]);

  const gpuTextures = useMemo(() => {
    if (!maps) return null;
    const makeTex = (canvas: HTMLCanvasElement, srgb = false) => {
      const t = new THREE.CanvasTexture(canvas);
      t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
      t.wrapS = THREE.ClampToEdgeWrapping;
      t.wrapT = THREE.ClampToEdgeWrapping;
      t.generateMipmaps = true;
      t.minFilter = THREE.LinearMipmapLinearFilter;
      t.magFilter = THREE.LinearFilter;
      t.anisotropy = maxAnisotropy;
      t.needsUpdate = true;
      return t;
    };
    const base = makeTex(maps.baseColor, true);
    const normal = makeTex(maps.normal, false);
    const rough = makeTex(maps.roughness, false);
    const metal = makeTex(maps.metallic, false);
    const ao = makeTex(maps.ao, false);
    const emis = makeTex(maps.emission, true);
    const curv = curvatureCanvas ? makeTex(curvatureCanvas, false) : null;
    const uq = uncertaintyCanvas ? makeTex(uncertaintyCanvas, true) : null;
    const anomaly = anomalyCanvas ? makeTex(anomalyCanvas, false) : null;
    return { base, normal, rough, metal, ao, emis, curv, uq, anomaly };
  }, [maps, curvatureCanvas, uncertaintyCanvas, anomalyCanvas, maxAnisotropy]);

  // Fast in-place GPU texture upload when canvas pixels mutate during live painting (zero material teardown!)
  useEffect(() => {
    if (!gpuTextures) return;
    gpuTextures.base.needsUpdate = true;
    gpuTextures.normal.needsUpdate = true;
    gpuTextures.rough.needsUpdate = true;
    gpuTextures.metal.needsUpdate = true;
    gpuTextures.ao.needsUpdate = true;
    gpuTextures.emis.needsUpdate = true;
    if (gpuTextures.curv) gpuTextures.curv.needsUpdate = true;
    if (gpuTextures.uq) gpuTextures.uq.needsUpdate = true;
    if (gpuTextures.anomaly) gpuTextures.anomaly.needsUpdate = true;
    invalidate();
  }, [textureVersion, gpuTextures, invalidate]);

  useEffect(() => {
    invalidate();
    return () => {
      if (!gpuTextures) return;
      gpuTextures.base.dispose();
      gpuTextures.normal.dispose();
      gpuTextures.rough.dispose();
      gpuTextures.metal.dispose();
      gpuTextures.ao.dispose();
      gpuTextures.emis.dispose();
      gpuTextures.curv?.dispose();
      gpuTextures.uq?.dispose();
      gpuTextures.anomaly?.dispose();
    };
  }, [gpuTextures, invalidate]);

  const material = useMemo(() => {
    const texPack = {
      baseColorMap: gpuTextures?.base ?? fallbackMaps.base,
      normalMap: gpuTextures?.normal ?? fallbackMaps.normal,
      roughnessMap: gpuTextures?.rough ?? fallbackMaps.rough,
      metallicMap: gpuTextures?.metal ?? fallbackMaps.metal,
      aoMap: gpuTextures?.ao ?? fallbackMaps.ao,
      curvatureMap: gpuTextures?.curv ?? fallbackMaps.curv,
      uncertaintyMap: gpuTextures?.uq ?? fallbackMaps.uq,
      anomalyMap: gpuTextures?.anomaly ?? fallbackMaps.anomaly,
      checkerScale: checkerDensity,
    };

    if (shaderMode === 'pbr') {
      // Authentic glTF 2.0 Metallic-Roughness PBR without artificial plastic clearcoat glaze;
      // binds full-resolution (up to 4K) BaseColor, Normal, Roughness, Metallic, AO, and Emission maps directly!
      return new THREE.MeshStandardMaterial({
        color: 0xffffff,
        map: texPack.baseColorMap,
        normalMap: texPack.normalMap,
        normalScale: new THREE.Vector2(1.0, 1.0),
        roughnessMap: texPack.roughnessMap,
        metalnessMap: texPack.metallicMap,
        aoMap: texPack.aoMap,
        aoMapIntensity: maps?.hasExplicitAo ? 1.0 : 0.58,
        emissive: new THREE.Color(0xffffff),
        emissiveMap: gpuTextures?.emis ?? fallbackMaps.emis,
        emissiveIntensity: 1.0,
        roughness: 1.0,
        metalness: 1.0,
        side: THREE.DoubleSide,
      });
    }

    return createInspectionShaderMaterial(shaderMode, texPack);
  }, [shaderMode, checkerDensity, gpuTextures, fallbackMaps, maps?.hasExplicitAo]);

  useEffect(() => {
    invalidate();
    return () => {
      material.dispose();
    };
  }, [material, invalidate]);

  // Build per-slot embedded 4K materials for multi-atlas character GLBs (so inactive slots keep their crisp native atlases!)
  const [slotMaterials, setSlotMaterials] = useState<Map<number, THREE.MeshStandardMaterial>>(new Map());

  useEffect(() => {
    const slots = bundle.materialSlots;
    if (!slots || slots.length <= 1 || !activeMaterialSlotId) {
      setSlotMaterials(new Map());
      return;
    }

    let cancelled = false;
    const loader = new THREE.TextureLoader();
    const createdTextures: THREE.Texture[] = [];
    const nextMap = new Map<number, THREE.MeshStandardMaterial>();

    const loadTex = (url: string | undefined, srgb: boolean): THREE.Texture | null => {
      if (!url) return null;
      const regCanvas = getRegisteredCanvas(url);
      let t: THREE.Texture;
      if (regCanvas) {
        t = new THREE.CanvasTexture(regCanvas);
        t.needsUpdate = true;
      } else {
        t = loader.load(url, () => {
          if (!cancelled) invalidate();
        });
      }
      t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
      t.wrapS = THREE.ClampToEdgeWrapping;
      t.wrapT = THREE.ClampToEdgeWrapping;
      t.generateMipmaps = true;
      t.minFilter = THREE.LinearMipmapLinearFilter;
      t.magFilter = THREE.LinearFilter;
      t.anisotropy = maxAnisotropy;
      createdTextures.push(t);
      return t;
    };

    for (const slot of slots) {
      if (slot.id === activeMaterialSlotId) continue;
      const emb = slot.embeddedTextures;
      const samplePart = bundle.parts[slot.partIndices[0]];
      const mat = new THREE.MeshStandardMaterial({
        color: emb?.baseColorDataUrl ? 0xffffff : new THREE.Color(samplePart?.defaultColor ?? '#C4CBD8'),
        map: loadTex(emb?.baseColorDataUrl, true),
        normalMap: loadTex(emb?.normalDataUrl, false),
        normalScale: new THREE.Vector2(1.0, 1.0),
        roughnessMap: loadTex(emb?.roughnessDataUrl, false),
        metalnessMap: loadTex(emb?.metallicDataUrl, false),
        aoMap: loadTex(emb?.aoDataUrl, false),
        aoMapIntensity: emb?.aoDataUrl ? 1.0 : 0.0,
        emissive: emb?.emissionDataUrl ? new THREE.Color(0xffffff) : new THREE.Color(0x000000),
        emissiveMap: loadTex(emb?.emissionDataUrl, true),
        emissiveIntensity: emb?.emissionDataUrl ? 1.0 : 0.0,
        roughness: emb?.roughnessDataUrl ? 1.0 : (samplePart?.defaultRoughness ?? 0.55),
        metalness: emb?.metallicDataUrl ? 1.0 : (samplePart?.defaultMetalness ?? 0.08),
        side: THREE.DoubleSide,
      });
      for (const pIdx of slot.partIndices) {
        nextMap.set(pIdx, mat);
      }
    }

    setSlotMaterials(nextMap);
    invalidate();

    return () => {
      cancelled = true;
      const uniqueMats = new Set(nextMap.values());
      uniqueMats.forEach((m) => m.dispose());
      createdTextures.forEach((t) => t.dispose());
    };
  }, [bundle, activeMaterialSlotId, invalidate, maxAnisotropy]);

  const partMeshes = useMemo(() => {
    const visualUnits =
      bundle.parts.length === 1
        ? extractPhysicalSubShells(bundle.parts[0]) ?? bundle.parts
        : bundle.parts;
    const layout = computeCollisionFreeExplodeOffsets(visualUnits);

    return visualUnits.map((unit, idx) => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(unit.positions, 3));
      geo.setAttribute('normal', new THREE.BufferAttribute(unit.normals, 3));
      geo.setAttribute('uv', new THREE.BufferAttribute(unit.uvs, 2));
      geo.setAttribute('uv2', new THREE.BufferAttribute(unit.uvs, 2));
      geo.setIndex(new THREE.BufferAttribute(unit.indices, 1));
      geo.computeBoundingSphere();

      const explodeOffset = layout.offsets[idx] ?? [0, 0, 0];
      return { id: unit.id, name: unit.name, partIdx: unit.partIndex, geo, explodeOffset };
    });
  }, [bundle]);

  useEffect(() => {
    invalidate();
    return () => {
      partMeshes.forEach((p) => p.geo.dispose());
    };
  }, [partMeshes, invalidate]);

  useEffect(() => {
    invalidate();
  }, [explodeAmount, invalidate]);

  // Always commit active 3D brush stroke if pointer is released anywhere outside the mesh/canvas
  useEffect(() => {
    const finishStroke = () => {
      if (paintingRef.current) {
        paintingRef.current = false;
        onEndStroke();
      }
    };
    window.addEventListener('pointerup', finishStroke);
    window.addEventListener('pointercancel', finishStroke);
    return () => {
      window.removeEventListener('pointerup', finishStroke);
      window.removeEventListener('pointercancel', finishStroke);
    };
  }, [onEndStroke]);

  const handlePointerDown = (e: ThreeEvent<PointerEvent>, canPaintPart: boolean) => {
    if (tool !== 'brush' || !canPaintPart || !e.uv) return;
    e.stopPropagation();
    paintingRef.current = true;
    onPaintUV(e.uv.x, e.uv.y, true);
  };

  const handlePointerMove = (e: ThreeEvent<PointerEvent>, canPaintPart: boolean) => {
    if (tool !== 'brush' || !canPaintPart || !paintingRef.current || !e.uv) return;
    e.stopPropagation();
    onPaintUV(e.uv.x, e.uv.y, false);
  };

  const handlePointerUp = () => {
    if (paintingRef.current) {
      paintingRef.current = false;
      onEndStroke();
    }
  };

  const handleDoubleClick = (e: ThreeEvent<MouseEvent>) => {
    if (tool !== 'orbit') return;
    e.stopPropagation();
    onFocusPoint([e.point.x, e.point.y, e.point.z]);
  };

  return (
    <group onPointerUp={handlePointerUp}>
      {partMeshes.map((pm) => {
        const isInactiveSlotPart = slotMaterials.has(pm.partIdx);
        const altMat = shaderMode === 'pbr' ? slotMaterials.get(pm.partIdx) : undefined;
        const canPaintPart = !isInactiveSlotPart;
        return (
          <mesh
            key={pm.id}
            name={pm.name}
            geometry={pm.geo}
            material={altMat ?? material}
            castShadow
            receiveShadow
            position={[
              pm.explodeOffset[0] * explodeAmount,
              pm.explodeOffset[1] * explodeAmount,
              pm.explodeOffset[2] * explodeAmount,
            ]}
            onPointerDown={(e) => handlePointerDown(e, canPaintPart)}
            onPointerMove={(e) => handlePointerMove(e, canPaintPart)}
            onDoubleClick={handleDoubleClick}
          />
        );
      })}
    </group>
  );
}

export function Viewport3D(props: Viewport3DProps) {
  const [contextLost, setContextLost] = useState(false);
  const [focusRequest, setFocusRequest] = useState<CameraTargetRequest | null>(null);
  const isSoftwareGl = useMemo(() => detectSoftwareWebGL(), []);

  const effectiveCameraRequest = useMemo(() => {
    if (!focusRequest) return props.cameraRequest;
    if (!props.cameraRequest) return focusRequest;
    return focusRequest.nonce > props.cameraRequest.nonce ? focusRequest : props.cameraRequest;
  }, [focusRequest, props.cameraRequest]);

  if (contextLost) {
    return (
      <div className="w-full h-full flex flex-col items-center justify-center bg-bb-ground text-bb-paper gap-3 p-6">
        <p className="text-sm font-medium">WebGL context was interrupted.</p>
        <button
          type="button"
          onClick={() => setContextLost(false)}
          className="px-3 py-1.5 rounded bg-bb-link text-[#0F1115] text-xs font-semibold cursor-pointer"
        >
          Restore 3D Viewport
        </button>
      </div>
    );
  }

  const targetY = props.bundle
    ? 0.5 * (props.bundle.boundsMin[1] + props.bundle.boundsMax[1])
    : 0.72;

  return (
    <div
      data-testid="viewport-3d-canvas"
      className={`w-full h-full relative ${props.tool === 'brush' && props.bundle ? 'cursor-crosshair' : 'cursor-grab active:cursor-grabbing'}`}
    >
      <Canvas
        frameloop={props.paused ? 'never' : 'demand'}
        shadows={!isSoftwareGl}
        dpr={isSoftwareGl ? 1 : [1, 2]}
        camera={{ position: [2.75, 1.75, 3.15], fov: 38, near: 0.005, far: 80 }}
        gl={{
          antialias: !isSoftwareGl,
          preserveDrawingBuffer: true,
          powerPreference: 'high-performance',
          toneMapping: THREE.ACESFilmicToneMapping,
        }}
        onCreated={({ gl }) => {
          gl.domElement.addEventListener('webglcontextlost', (e) => {
            e.preventDefault();
            setContextLost(true);
          });
        }}
      >
        <StudioEnvironmentRig lighting={props.lighting} isSoftwareGl={isSoftwareGl} />
        <StudioFloor backgroundHex={props.lighting.backgroundHex} hasModel={Boolean(props.bundle)} />
        <ReferenceBackdropWall references={props.references} config={props.referenceBackdrop} />
        {props.bundle && (
          <ModelScene
            bundle={props.bundle}
            activeMaterialSlotId={props.activeMaterialSlotId}
            maps={props.maps}
            curvatureCanvas={props.curvatureCanvas}
            uncertaintyCanvas={props.uncertaintyCanvas}
            anomalyCanvas={props.anomalyCanvas}
            textureVersion={props.textureVersion}
            shaderMode={props.shaderMode}
            checkerDensity={props.checkerDensity}
            explodeAmount={props.explodeAmount}
            tool={props.tool}
            onPaintUV={props.onPaintUV}
            onEndStroke={props.onEndStroke}
            onFocusPoint={(pt) => {
              setFocusRequest({
                position: [pt[0] + 0.35, pt[1] + 0.12, pt[2] + 0.55],
                target: pt,
                nonce: Date.now(),
              });
            }}
          />
        )}
        <CameraRig
          request={effectiveCameraRequest}
          tool={props.tool}
          isSoftwareGl={isSoftwareGl}
          defaultTargetY={targetY}
        />
      </Canvas>
    </div>
  );
}
