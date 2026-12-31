export type StudioStage = 'uv' | 'propbr' | 'layers' | 'export';

export type BuiltinModelId = 'street-sneaker' | 'cybercat-visor' | 'mech-valve';

export interface MeshPartData {
  id: string;
  name: string;
  partIndex: number;
  positions: Float32Array; // length = vCount * 3
  normals: Float32Array;   // length = vCount * 3
  uvs: Float32Array;       // length = vCount * 2
  originalUvs: Float32Array; // canonical UV snapshot for preservation contract
  indices: Uint32Array;    // length = tCount * 3
  defaultColor: string;
  defaultRoughness: number;
  defaultMetalness: number;
  defaultEmission?: string;
  materialName?: string;
  embeddedTextures?: EmbeddedTextureSet;
}

export interface EmbeddedTextureSet {
  baseColorDataUrl?: string;
  normalDataUrl?: string;
  roughnessDataUrl?: string;
  metallicDataUrl?: string;
  aoDataUrl?: string;
  emissionDataUrl?: string;
  sourceMaterialName?: string;
  nativeResolution?: number;
  extractedChannels: string[];
}

export interface MaterialSlotInfo {
  id: string;
  gltfMaterial?: number;
  name: string;
  partIndices: number[];
  embeddedTextures?: EmbeddedTextureSet;
}

export interface MeshBundle {
  id: string;
  name: string;
  source: 'procedural' | 'uploaded' | 'calibration';
  parts: MeshPartData[];
  originalPartsSnapshot?: MeshPartData[]; // exact pre-unwrap snapshot for lossless Restore Original UVs
  totalVertices: number;
  totalTriangles: number;
  boundsMin: [number, number, number];
  boundsMax: [number, number, number];
  topologyHash: string;
  hasEmbeddedUvs?: boolean;
  embeddedTextures?: EmbeddedTextureSet;
  materialSlots?: MaterialSlotInfo[];
}

export type ReferenceViewSlot = 'front' | 'side' | 'back';

export interface ReferenceImageItem {
  slot: ReferenceViewSlot;
  label: string;
  fileName: string;
  dataUrl: string;
  width: number;
  height: number;
}

export interface ReferenceBackdropConfig {
  showInViewport: boolean;
  opacity: number; // 0.15..1
  useInProPbr: boolean;
}

export type UVUnwrapMethod =
  | 'canonical'
  | 'smart-angle'
  | 'box-triplanar'
  | 'cylindrical-organic'
  | 'pack-only';

export interface UVUnwrapSettings {
  method: UVUnwrapMethod;
  angleLimitDeg: number; // 20..85
  islandPaddingPx: number; // 0..64 px explicit island padding to prevent mipmap texture bleeding
  islandMarginPx: number; // legacy alias synced with islandPaddingPx
  paddingAtlasRes?: 1024 | 2048 | 4096; // reference atlas resolution for pixel padding conversion
  lockOrientation: boolean; // keep upright orientation for directional prints
  normalizeTexelDensity: boolean;
  canonicalMode: boolean; // protect authored UVs / lock topology for canonical & pack-only
}

export interface UVValidationReport {
  status: 'pass' | 'warn' | 'fail';
  topologyPreserved: boolean;
  positionsPreserved: boolean;
  uvCoverageComplete: boolean;
  totalTriangles: number;
  validUvTriangles: number;
  flippedTriangles: number;
  collapsedTriangles: number;
  anisotropyMedian: number;
  anisotropyP95: number;
  areaDistortionP95: number;
  islandCount: number;
  seamLength3D: number;
  occupancyFullTilePct: number;
  minGapEstimatePx: number;
  warnings: string[];
  elapsedMs: number;
}

export type SurfaceAnomalyCategory = 'non-manifold' | 'self-intersect' | 'uv-stretch' | 'curv-uq-fold';

export interface SurfaceAnomalyHotspot {
  category: SurfaceAnomalyCategory;
  label: string;
  count: number;
  severity: number; // 0..1
  centroid: [number, number, number];
  direction: [number, number, number];
  span: number;
}

export interface SurfaceAnomalyFilter {
  showNonManifold: boolean;
  showSelfIntersecting: boolean;
  showUvStretch: boolean;
  showCurvUqFolds: boolean;
}

export interface SurfaceAnomalyReport {
  status: 'clean' | 'warn' | 'critical';
  stretchThreshold: number;
  nonManifoldEdges: number;
  nonManifoldWindingEdges: number;
  nonManifoldTriangles: number;
  selfIntersectingPairs: number;
  selfIntersectingTriangles: number;
  stretchedTriangles: number;
  stretchedAreaPct: number;
  maxUvStretch: number;
  curvUqFoldTexels: number;
  curvUqFoldPct: number;
  uncertaintySource: 'nitex-uq' | 'geo-ao-estimate';
  selfIntersectionScanCapped?: boolean;
  totalTriangles: number;
  hotspots: SurfaceAnomalyHotspot[];
  elapsedMs: number;
}

export type ProPBRCameraRig =
  | 'capsule-macro-swarm'
  | '5-view'
  | '8-cam-uniform'
  | '16-cam-dome'
  | '24-cam-geodesic'
  | '32-cam-ultra';

export type ProPBRCameraResolution = 384 | 512 | 768 | 1024;

export type ProPBRPipelineMode = 'refine-existing' | 'generate-multiview';

export type UVCheckerDensity = 32 | 64 | 128 | 256;

export interface ProPBRFlags {
  pipelineMode: ProPBRPipelineMode;
  cameraRig: ProPBRCameraRig;
  cameraResolution: ProPBRCameraResolution; // 384..1024px high-res camera frame capture
  useLabHarmonize: boolean;
  useUraCull: boolean;
  uraMinDot: number;
  uraCliffErodePx: number;
  useMultiband: boolean;
  useGeodesicUvInpaint: boolean;
  geodesicIters: number;
  use3dSeamBridge: boolean;
  useBevelCleaner: boolean;
  onlyUpwardRims: boolean;
  useFlatNormalRimClean: boolean;
  useLabMaterialDelight: boolean;
  useAoDelight: boolean;
  useDualScaleNormal: boolean;
  useBilateralPostFilter: boolean; // edge-preserving bilateral denoise before applying to material stack
  bilateralRadius: 1 | 2; // 1 = 3x3 lightweight, 2 = 5x5 smooth
  bilateralSigmaColor: number; // 6..48 photometric edge threshold
  bilateralSigmaSpace: number; // 0.6..3.0 spatial sigma
  useActiveScanner: boolean;
  activeScannerMaxCams: number; // 0..12 extra blind-spot cameras
  activeScannerCandidates: number; // 24..96 Fibonacci sphere directions
  activeScannerTargetCov: number; // 0.85..0.99
  useGhostCleanup: boolean; // refine-mode bleed-through / silhouette ghost removal
  ghostCleanStrength: number; // 0..1
  useCreaseEdgeAlign: boolean; // refine-mode curvature-guided edge & crease alignment
  useMicroDetailSharpen: boolean; // refine-mode Lab L* micro-detail sharpening
  detailSharpenAmount: number; // 0..1
  useCurvatureAwareBrushMask: boolean; // dynamically filter 3D/2D paint brushes using pre-baked curvature map
  curvatureMaskSensitivity: number; // 0.1..1.0 edge/fold barrier sensitivity
  curvatureMaskHardness: number; // 1.0..6.0 edge-stop sharpness
  useCurvatureChannelExclusion: boolean; // enable per-channel PBR inclusion/exclusion for curvature brush masking
  curvatureMaskChannels: CurvatureMaskChannels; // which PBR channels curvature-based brush masking applies to
}

export type CurvatureMaskChannel = 'albedo' | 'roughness' | 'metallic' | 'normal';

export interface CurvatureMaskChannels {
  albedo: boolean;
  roughness: boolean;
  metallic: boolean;
  normal: boolean;
}

export type ProPBRPalettePreset =
  | 'neutral-studio'
  | 'stylized-character'
  | 'hard-surface-metal'
  | 'organic-fabric'
  | 'ceramic-studio';

export interface ProPBRDecalConfig {
  enabled: boolean;
  text: string;
  accentColor: string;
  bgColor: string;
  viewAxis: 'front' | 'outer' | 'top' | 'back';
  scale: number;
}

export interface CameraSuggestion {
  direction: [number, number, number];
  badTexels: number;
  badPct: number;
  wouldCoverTexels: number;
  wouldCoverPct: number;
  centroid: [number, number, number];
  label?: string;
}

export interface ActiveScannerStep {
  step: number;
  label: string;
  coveragePct: number;
  addedPct: number;
  direction: [number, number, number] | null;
}

export interface ProPBRViewThumb {
  name: string;
  label: string;
  segment?: string;
  direction: [number, number, number];
  target?: [number, number, number];
  span?: number;
  macroZoom?: number;
  resolution?: number;
  clayDataUrl: string;
  paintedDataUrl: string;
  validPct: number;
  isBlindSpotCam?: boolean;
  dL: number;
  da: number;
  db: number;
}

export interface ProPBRBakeReport {
  elapsedMs: number;
  resolution: number;
  cameraResolution: number;
  uvPaddingPx: number;
  pipelineMode: ProPBRPipelineMode;
  cameraRig: ProPBRCameraRig;
  uraCoveragePct: number;
  unpaintedPct: number;
  culledTexels: number;
  totalValidTexels: number;
  geodesicFilledTexels: number;
  remainingIsolatedHoles: number;
  ghostCleanedTexels: number;
  creaseAlignedTexels: number;
  bilateralDenoisedTexels: number;
  bilateralNoiseReductionPct: number;
  seamBridgedTexels: number;
  seamRgbJumpBefore: number;
  seamRgbJumpAfter: number;
  bevelStripsFound: number;
  bevelTrisCleaned: number;
  bevelCleanedPx: number;
  delightStdBefore: number;
  delightStdAfter: number;
  meanUncertainty: number;
  nextCamera: CameraSuggestion | null;
  blindZones: CameraSuggestion[];
  activeScannerLog: ActiveScannerStep[];
  views: ProPBRViewThumb[];
}

export type LayerType = 'fill' | 'procedural' | 'paint' | 'pbr-bake' | 'glb-embedded' | 'decal' | 'ai-image';
export type BlendMode = 'normal' | 'multiply' | 'screen' | 'overlay' | 'add';
export type ProceduralPattern =
  | 'leather-grain'
  | 'brushed-metal'
  | 'carbon-weave'
  | 'fabric-twill'
  | 'edge-wear'
  | 'crevice-ao'
  | 'anodized-speckle';

export type SmartMaskMode = 'none' | 'curvature-convex' | 'curvature-concave' | 'ao-crevices' | 'part-only';

export interface TextureLayer {
  id: string;
  name: string;
  type: LayerType;
  visible: boolean;
  opacity: number; // 0..1
  blendMode: BlendMode;
  affectBaseColor: boolean;
  affectRoughness: boolean;
  affectMetallic: boolean;
  affectNormal: boolean;
  affectEmission: boolean;
  color: string;
  secondaryColor: string;
  roughness: number; // 0..1
  metallic: number; // 0..1
  normalStrength: number; // 0..2
  emissionColor: string;
  emissionIntensity: number; // 0..2
  pattern?: ProceduralPattern;
  patternScale?: number;
  smartMask: SmartMaskMode;
  maskThreshold: number; // 0..1
  maskContrast: number; // 0.5..5
  targetPartIndex?: number; // when smartMask === 'part-only'
  imageDataUrl?: string; // for paint / pbr-bake / decal / ai-image / glb-embedded
  normalDataUrl?: string; // baked dual-scale or GLB normal map
  roughnessDataUrl?: string; // baked or GLB roughness map
  metallicDataUrl?: string; // baked or GLB metallic map
  aoDataUrl?: string; // baked or GLB AO map
  emissionDataUrl?: string; // embedded GLB emission map
}

export interface BrushSettings {
  sizePx: number; // 4..96
  hardness: number; // 0.1..1
  opacity: number; // 0.05..1
  color: string;
  roughness: number;
  metallic: number;
  eraser: boolean;
  mirrorX: boolean;
}

export type ShaderPreviewMode =
  | 'pbr'
  | 'baseColor'
  | 'normal'
  | 'roughness'
  | 'metallic'
  | 'ao'
  | 'curvature'
  | 'uvChecker'
  | 'uqUncertainty'
  | 'surfaceAnomaly'
  | 'clayGuide'
  | 'matcapRim';

export type CameraPreset = 'perspective' | 'front' | 'outer' | 'inner' | 'back' | 'top55';

export type LightingPresetId = 'studio-neutral' | 'warm-workshop' | 'cool-daylight' | 'dramatic-rim' | 'softbox-flat';

export interface LightingConfig {
  preset: LightingPresetId;
  keyIntensity: number;
  keyColor: string;
  keyAzimuthDeg: number;
  keyElevationDeg: number;
  fillIntensity: number;
  fillSkyColor: string;
  fillGroundColor: string;
  rimIntensity: number;
  rimColor: string;
  envIntensity: number;
  exposure: number;
  backgroundHex: string;
}

export type ExportImageFormat = 'png' | 'jpeg' | 'webp' | 'tga' | 'bmp';
export type ExportResolution = 512 | 1024 | 2048 | 4096;

export interface ExportMapSelection {
  baseColor: boolean;
  normal: boolean;
  roughness: boolean;
  metallic: boolean;
  ao: boolean;
  orm: boolean;
  emission: boolean;
  uvWireframe: boolean;
}

export interface StudioHistoryState {
  layers: TextureLayer[];
  activeLayerId: string;
  uvSettings: UVUnwrapSettings;
  uvPartsSnapshot?: MeshPartData[];
  lighting: LightingConfig;
  proPbrFlags: ProPBRFlags;
  label: string;
}
