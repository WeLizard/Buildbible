import { Circle, ImagePlus, Upload } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { loadModel, disposeHierarchy } from 'bb-viewer';
import { checkEmbedded } from './engine/embedded';
import { changedUvs, channels, decodeMap, encodeMap, isFile, mapChannels, mapMark, sharedLayer, withSharedMaps, type MapChannel, type ModePacket } from './engine/modeExchange';
import { BottomViewportDock } from './components/BottomViewportDock';
import { StageLayersPanel } from './components/StageLayersPanel';
import { StageLightingExportPanel } from './components/StageLightingExportPanel';
import { StageProPBRPanel } from './components/StageProPBRPanel';
import { StageUVPanel } from './components/StageUVPanel';
import { TopHeader } from './components/TopHeader';
import { UVInspector2D } from './components/UVInspector2D';
import { type CameraTargetRequest, Viewport3D } from './components/Viewport3D';
import {
  encodeCanvasToFormat,
  exportModelGLTF,
  exportPBRMaterialPackZip,
  renderUVWireframeCanvas,
  triggerBinaryDownload,
} from './engine/exporters';
import {
  createCalibrationSphereBundle,
  extractMeshBundleWithTextures,
} from './engine/glbExtractor';
import {
  canRedo,
  canUndo,
  createHistory,
  type HistoryRecord,
  pushHistory,
  redoHistory,
  replacePresentHistory,
  undoHistory,
} from './engine/history';
import {
  type CompositedPBRMaps,
  compositeLayerStack,
  type PaintChannelCanvases,
  stampChannelAwareBrushDabOnCanvases,
} from './engine/layerCompositor';
import {
  clearUnusedCanvasAssets,
  getRegisteredCanvas,
  isCanvasAssetUrl,
  registerCanvasAsset,
} from './engine/textureRegistry';
import {
  CAMERA_PRESET_VECTORS,
  createBlankLayer,
  createSmartMaterialPreset,
  DEFAULT_BRUSH_SETTINGS,
  DEFAULT_DECAL_CONFIG,
  DEFAULT_EXPORT_SELECTION,
  DEFAULT_UV_SETTINGS,
  LIGHTING_PRESETS,
} from './engine/presets';
import {
  bakeMeshGeometryOnly,
  DEFAULT_PROPBR_FLAGS,
  type ExistingAlbedoInput,
  type ProPBRBakeOutput,
  type ReferenceViewPixelMap,
  type runProPBRPipeline,
  type UVGeometryBuffers,
} from './engine/proPbrPainter';
import {
  analyzeSurfaceAnomalies,
  DEFAULT_SURFACE_ANOMALY_FILTER,
  renderSurfaceAnomalyRgba,
  type SurfaceAnomalyAnalysis,
} from './engine/surfaceAnomaly';
import { unwrapMeshBundle } from './engine/uvUnwrapper';
import { computeTopologyHash, validateUVs } from './engine/uvValidator';
import type {
  BrushSettings,
  CameraPreset,
  ExportImageFormat,
  ExportMapSelection,
  ExportResolution,
  LightingConfig,
  MeshBundle,
  MeshPartData,
  ProPBRBakeReport,
  ProPBRDecalConfig,
  ProPBRFlags,
  ProPBRPalettePreset,
  ReferenceBackdropConfig,
  ReferenceImageItem,
  ReferenceViewSlot,
  ShaderPreviewMode,
  StudioHistoryState,
  StudioStage,
  SurfaceAnomalyFilter,
  TextureLayer,
  UVCheckerDensity,
  UVUnwrapSettings,
  UVValidationReport,
} from './types/studio';

function rgbaToCanvas(rgba: Uint8ClampedArray, res: number): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = res;
  c.height = res;
  const ctx = c.getContext('2d')!;
  const img = ctx.createImageData(res, res);
  img.data.set(rgba);
  ctx.putImageData(img, 0, 0);
  return c;
}

function cloneCanvas(src: HTMLCanvasElement): HTMLCanvasElement {
  const copy = document.createElement('canvas');
  copy.width = src.width;
  copy.height = src.height;
  const ctx = copy.getContext('2d');
  if (ctx) {
    ctx.drawImage(src, 0, 0);
  }
  return copy;
}

function clonePartsSnapshot(parts: MeshPartData[]): MeshPartData[] {
  return parts.map((p) => ({
    ...p,
    positions: new Float32Array(p.positions),
    normals: new Float32Array(p.normals),
    uvs: new Float32Array(p.uvs),
    indices: new Uint32Array(p.indices),
  }));
}

function collectReferencedCanvasUrls(
  hist: HistoryRecord<StudioHistoryState>,
  currentBundle: MeshBundle | null,
  liveKeys: string[],
): Set<string> {
  const keep = new Set<string>();
  const add = (url?: string | null) => {
    if (isCanvasAssetUrl(url)) keep.add(url);
  };

  for (const key of liveKeys) add(key);

  const states = [...hist.past, hist.present, ...hist.future];
  for (const st of states) {
    for (const layer of st.layers) {
      add(layer.imageDataUrl);
      add(layer.normalDataUrl);
      add(layer.roughnessDataUrl);
      add(layer.metallicDataUrl);
      add(layer.aoDataUrl);
      add(layer.emissionDataUrl);
    }
  }

  const addEmbedded = (emb?: MeshBundle['embeddedTextures']) => {
    if (!emb) return;
    add(emb.baseColorDataUrl);
    add(emb.normalDataUrl);
    add(emb.roughnessDataUrl);
    add(emb.metallicDataUrl);
    add(emb.aoDataUrl);
    add(emb.emissionDataUrl);
  };

  if (currentBundle) {
    addEmbedded(currentBundle.embeddedTextures);
    for (const slot of currentBundle.materialSlots ?? []) {
      addEmbedded(slot.embeddedTextures);
    }
  }

  return keep;
}

function buildInitialHistoryState(): StudioHistoryState {
  const paintLayer = createBlankLayer('paint');
  paintLayer.id = 'layer-paint-top';
  paintLayer.name = 'Hand Paint Overlays';

  return {
    layers: [paintLayer],
    activeLayerId: paintLayer.id,
    uvSettings: DEFAULT_UV_SETTINGS,
    lighting: LIGHTING_PRESETS['studio-neutral'].config,
    proPbrFlags: DEFAULT_PROPBR_FLAGS,
    label: 'Initial Studio State',
  };
}

function getSlotPartIndices(bundle: MeshBundle | null, slotId: string | null): number[] | undefined {
  if (!bundle || !slotId || !bundle.materialSlots || bundle.materialSlots.length <= 1) {
    return undefined;
  }
  const slot = bundle.materialSlots.find((s) => s.id === slotId);
  return slot ? slot.partIndices : undefined;
}

function detectOptimalViewportRes(bundle: MeshBundle, slotId: string | null): 1024 | 2048 | 4096 {
  const activeSlot =
    slotId && bundle.materialSlots
      ? bundle.materialSlots.find((s) => s.id === slotId) ?? null
      : null;
  const nativeRes =
    activeSlot?.embeddedTextures?.nativeResolution ??
    bundle.embeddedTextures?.nativeResolution ??
    1024;
  if (nativeRes >= 3072) return 4096;
  if (nativeRes >= 1536) return 2048;
  return 1024;
}

function createEmbeddedGlbLayer(bundle: MeshBundle, slotId?: string | null): TextureLayer | null {
  const activeSlot =
    slotId && bundle.materialSlots
      ? bundle.materialSlots.find((s) => s.id === slotId) ?? null
      : null;
  const emb = activeSlot?.embeddedTextures ?? bundle.embeddedTextures;
  if (!emb || emb.extractedChannels.length === 0) return null;
  return {
    id: `layer-glb-embedded-${Date.now().toString(36)}`,
    name: activeSlot
      ? `GLB: ${activeSlot.name}`
      : emb.sourceMaterialName
        ? `GLB: ${emb.sourceMaterialName}`
        : 'Embedded GLB Material',
    type: 'glb-embedded',
    visible: true,
    opacity: 1.0,
    blendMode: 'normal',
    affectBaseColor: Boolean(emb.baseColorDataUrl),
    affectRoughness: Boolean(emb.roughnessDataUrl),
    affectMetallic: Boolean(emb.metallicDataUrl),
    affectNormal: Boolean(emb.normalDataUrl),
    affectEmission: Boolean(emb.emissionDataUrl),
    color: '#CCCCCC',
    secondaryColor: '#CCCCCC',
    roughness: 0.55,
    metallic: 0.08,
    normalStrength: 1.0,
    emissionColor: emb.emissionDataUrl ? '#FFFFFF' : '#000000',
    emissionIntensity: emb.emissionDataUrl ? 1.0 : 0,
    smartMask: 'none',
    maskThreshold: 0.3,
    maskContrast: 1.5,
    imageDataUrl: emb.baseColorDataUrl,
    normalDataUrl: emb.normalDataUrl,
    roughnessDataUrl: emb.roughnessDataUrl,
    metallicDataUrl: emb.metallicDataUrl,
    aoDataUrl: emb.aoDataUrl,
    emissionDataUrl: emb.emissionDataUrl,
  };
}

function extractExistingAlbedoInput(
  bundle: MeshBundle,
  slotId: string | null,
  maps: CompositedPBRMaps | null,
  targetRes = 1024,
): ExistingAlbedoInput | null {
  const activeSlot =
    slotId && bundle.materialSlots
      ? bundle.materialSlots.find((s) => s.id === slotId) ?? null
      : null;
  const emb = activeSlot?.embeddedTextures ?? bundle.embeddedTextures;
  const srcCanvas = getRegisteredCanvas(emb?.baseColorDataUrl) ?? maps?.baseColor ?? null;
  if (!srcCanvas) return null;

  const off = document.createElement('canvas');
  off.width = targetRes;
  off.height = targetRes;
  const ctx = off.getContext('2d');
  if (!ctx) return null;
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(srcCanvas, 0, 0, targetRes, targetRes);
  const imgData = ctx.getImageData(0, 0, targetRes, targetRes);
  return { rgba: imgData.data, width: targetRes, height: targetRes };
}

function loadReferenceFileToItem(
  slot: ReferenceViewSlot,
  file: File,
): Promise<{ item: ReferenceImageItem; pixels: ReferenceViewPixelMap }> {
  const slotLabels: Record<ReferenceViewSlot, string> = {
    front: 'Front',
    side: 'Side',
    back: 'Back / 3/4',
  };
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Не удалось прочитать изображение референса.'));
    reader.onload = () => {
      const dataUrl = String(reader.result || '');
      const img = new Image();
      img.onerror = () => reject(new Error('Неподдерживаемый формат изображения.'));
      img.onload = () => {
        // Sample down to max 256px for fast ProPBR projection while keeping original dataUrl for 3D backdrop & AI
        const maxSide = 256;
        const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
        const pw = Math.max(16, Math.round(img.width * scale));
        const ph = Math.max(16, Math.round(img.height * scale));
        const c = document.createElement('canvas');
        c.width = pw;
        c.height = ph;
        const ctx = c.getContext('2d')!;
        ctx.drawImage(img, 0, 0, pw, ph);
        const rgba = ctx.getImageData(0, 0, pw, ph).data;
        resolve({
          item: {
            slot,
            label: slotLabels[slot],
            fileName: file.name,
            dataUrl,
            width: img.width,
            height: img.height,
          },
          pixels: { rgba, width: pw, height: ph },
        });
      };
      img.src = dataUrl;
    };
    reader.readAsDataURL(file);
  });
}

export default function App() {
  const [stage, setStage] = useState<StudioStage>('uv');
  const [paused, setPaused] = useState(false);
  const [shared, setShared] = useState<TextureLayer | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [bundle, setBundle] = useState<MeshBundle | null>(null);
  const [activeMaterialSlotId, setActiveMaterialSlotId] = useState<string | null>(null);
  const [validation, setValidation] = useState<UVValidationReport | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);

  const [history, setHistory] = useState<HistoryRecord<StudioHistoryState>>(() =>
    createHistory(buildInitialHistoryState(), 40),
  );
  const present = history.present;

  const [references, setReferences] = useState<Partial<Record<ReferenceViewSlot, ReferenceImageItem>>>({});
  const [referenceBackdrop, setReferenceBackdrop] = useState<ReferenceBackdropConfig>({
    showInViewport: true,
    opacity: 0.82,
    useInProPbr: true,
  });
  const referencePixelsRef = useRef<Partial<Record<ReferenceViewSlot, ReferenceViewPixelMap>>>({});

  const [palette, setPalette] = useState<ProPBRPalettePreset>('neutral-studio');
  const [decal, setDecal] = useState<ProPBRDecalConfig>({ ...DEFAULT_DECAL_CONFIG, enabled: false });
  const [bakeReport, setBakeReport] = useState<ProPBRBakeReport | null>(null);
  const [uvGeo, setUvGeo] = useState<UVGeometryBuffers | null>(null);
  const [uqBuffer, setUqBuffer] = useState<Float32Array | null>(null);
  const [curvatureCanvas, setCurvatureCanvas] = useState<HTMLCanvasElement | null>(null);
  const [uncertaintyCanvas, setUncertaintyCanvas] = useState<HTMLCanvasElement | null>(null);
  const [anomalyAnalysis, setAnomalyAnalysis] = useState<SurfaceAnomalyAnalysis | null>(null);
  const [anomalyCanvas, setAnomalyCanvas] = useState<HTMLCanvasElement | null>(null);
  const [anomalyStretchThreshold, setAnomalyStretchThreshold] = useState<number>(2.0);
  const [anomalyFilter, setAnomalyFilter] = useState<SurfaceAnomalyFilter>(DEFAULT_SURFACE_ANOMALY_FILTER);
  const [isScanningAnomalies, setIsScanningAnomalies] = useState(false);
  const [isBaking, setIsBaking] = useState(false);

  const [maps, setMaps] = useState<CompositedPBRMaps | null>(null);
  const [viewportRes, setViewportRes] = useState<1024 | 2048 | 4096>(1024);
  const [textureVersion, setTextureVersion] = useState(0);
  const [shaderMode, setShaderMode] = useState<ShaderPreviewMode>('pbr');
  const [checkerDensity, setCheckerDensity] = useState<UVCheckerDensity>(64);
  const [tool, setTool] = useState<'orbit' | 'brush'>('orbit');
  const [brush, setBrush] = useState<BrushSettings>(DEFAULT_BRUSH_SETTINGS);
  const [explodeAmount, setExplodeAmount] = useState(0);
  const [showUvInspector, setShowUvInspector] = useState(false);
  const [cameraRequest, setCameraRequest] = useState<CameraTargetRequest | null>(null);

  const [exportFormat, setExportFormat] = useState<ExportImageFormat>('png');
  const [exportRes, setExportRes] = useState<ExportResolution>(1024);
  const [exportSelection, setExportSelection] = useState<ExportMapSelection>(DEFAULT_EXPORT_SELECTION);
  const [isExporting, setIsExporting] = useState(false);
  const [exportMessage, setExportMessage] = useState<string | null>(null);


  const emptyFileInputRef = useRef<HTMLInputElement | null>(null);
  const paintCanvasesRef = useRef<Map<string, PaintChannelCanvases>>(new Map());
  const paintLiveKeysByLayerRef = useRef<
    Map<string, { albedo: string; roughness: string; metallic: string; normal: string }>
  >(new Map());
  const strokeStartSnapshotRef = useRef<StudioHistoryState | null>(null);
  const activePaintStrokeLayerRef = useRef<string | null>(null);
  const mapsRef = useRef<CompositedPBRMaps | null>(null);
  const compositeRafRef = useRef<number | null>(null);
  const anomalyDebounceRef = useRef<number | null>(null);
  const bundleRef = useRef<MeshBundle | null>(null);
  const sourceFile = useRef<File | undefined>(undefined);
  const originalUvs = useRef<MeshPartData[] | undefined>(undefined);
  const originalLayers = useRef<TextureLayer[]>([]);
  const exchangeGeneration = useRef(0);
  const received = useRef<Partial<Record<MapChannel, File>>>({});
  const sent = useRef<Partial<Record<MapChannel, { mark: string; file: File }>>>({});
  const sharedRef = useRef<TextureLayer | null>(null);
  const activeSlotRef = useRef<string | null>(null);
  const lastSyncedUvPartsRef = useRef<MeshPartData[] | undefined>(undefined);

  bundleRef.current = bundle;
  activeSlotRef.current = activeMaterialSlotId;

  const getActiveLivePaintKeys = useCallback((): string[] => {
    const keys: string[] = [];
    for (const entry of paintLiveKeysByLayerRef.current.values()) {
      keys.push(entry.albedo, entry.roughness, entry.metallic, entry.normal);
    }
    return keys;
  }, []);

  const clearPaintCaches = useCallback(() => {
    paintCanvasesRef.current.clear();
    paintLiveKeysByLayerRef.current.clear();
    strokeStartSnapshotRef.current = null;
    activePaintStrokeLayerRef.current = null;
  }, []);

  // Release unreferenced canvas assets from the in-memory texture registry so 4K maps never leak RAM
  useEffect(() => {
    const keep = collectReferencedCanvasUrls(history, bundle, getActiveLivePaintKeys());
    if (shared) for (const channel of mapChannels) {
      const source = shared[channels[channel].source];
      if (source) keep.add(source);
    }
    clearUnusedCanvasAssets(keep);
  }, [history, bundle, shared, getActiveLivePaintKeys]);

  // Clean up any pending anomaly debounce timer on unmount
  useEffect(() => {
    return () => {
      if (anomalyDebounceRef.current !== null) {
        window.clearTimeout(anomalyDebounceRef.current);
      }
      if (compositeRafRef.current !== null) {
        window.cancelAnimationFrame(compositeRafRef.current);
      }
    };
  }, []);

  // Synchronize UV geometry when Undo/Redo navigates to a history state with a different UV snapshot
  useEffect(() => {
    const snap = present.uvPartsSnapshot;
    const curBundle = bundleRef.current;
    if (!snap || !curBundle || snap === lastSyncedUvPartsRef.current) return;
    lastSyncedUvPartsRef.current = snap;
    const restoredParts = clonePartsSnapshot(snap);
    let totalVertices = 0;
    let totalTriangles = 0;
    for (const p of restoredParts) {
      totalVertices += p.positions.length / 3;
      totalTriangles += p.indices.length / 3;
    }
    const syncedBundle: MeshBundle = {
      ...curBundle,
      parts: restoredParts,
      totalVertices,
      totalTriangles,
      topologyHash: computeTopologyHash(restoredParts),
    };
    const partFilter = getSlotPartIndices(syncedBundle, activeSlotRef.current);
    invalidateGeometry();
    setBundle(syncedBundle);
    setValidation(validateUVs(syncedBundle, syncedBundle.topologyHash, present.uvSettings.paddingAtlasRes ?? 1024));
    const geoOnly = bakeMeshGeometryOnly(syncedBundle, 512, partFilter);
    setUvGeo(geoOnly.uvGeo);
    setCurvatureCanvas(rgbaToCanvas(geoOnly.curvatureRgba, 512));
  }, [present.uvPartsSnapshot, present.uvSettings.paddingAtlasRes]);

  // Apply ProPBRPainter bake output into layers & diagnostic buffers
  const applyBakeOutput = useCallback((out: ProPBRBakeOutput, commitToHistory: boolean) => {
    setUvGeo(out.uvGeo);
    setUqBuffer(out.uqBuffer);
    setBakeReport(out.report);
    setCurvatureCanvas(rgbaToCanvas(out.curvatureRgba, out.res));
    setUncertaintyCanvas(rgbaToCanvas(out.uncertaintyRgba, out.res));

    const baseUrl = registerCanvasAsset(rgbaToCanvas(out.baseColorRgba, out.res));
    const normalUrl = registerCanvasAsset(rgbaToCanvas(out.normalRgba, out.res));
    const roughUrl = registerCanvasAsset(rgbaToCanvas(out.roughnessRgba, out.res));
    const metalUrl = registerCanvasAsset(rgbaToCanvas(out.metallicRgba, out.res));
    const aoUrl = registerCanvasAsset(rgbaToCanvas(out.aoRgba, out.res));

    const isRefine = out.report.pipelineMode === 'refine-existing';
    const bakeLayerName = isRefine ? 'ProPBR Refined Albedo & PBR' : 'ProPBR Multi-View Bake';

    setHistory((prev) => {
      const cur = prev.present;
      const existingIdx = cur.layers.findIndex((l) => l.type === 'pbr-bake');
      let nextLayers: TextureLayer[];
      if (existingIdx >= 0) {
        nextLayers = cur.layers.map((l, idx) =>
          idx === existingIdx
            ? {
                ...l,
                name: bakeLayerName,
                visible: true,
                imageDataUrl: baseUrl,
                normalDataUrl: normalUrl,
                roughnessDataUrl: roughUrl,
                metallicDataUrl: metalUrl,
                aoDataUrl: aoUrl,
              }
            : l,
        );
      } else {
        const newBakeLayer: TextureLayer = {
          id: `layer-propbr-${Date.now().toString(36)}`,
          name: bakeLayerName,
          type: 'pbr-bake',
          visible: true,
          opacity: 1,
          blendMode: 'normal',
          affectBaseColor: true,
          affectRoughness: true,
          affectMetallic: true,
          affectNormal: true,
          affectEmission: false,
          color: '#2B313D',
          secondaryColor: '#E5A00D',
          roughness: 0.5,
          metallic: 0.12,
          normalStrength: 1,
          emissionColor: '#000000',
          emissionIntensity: 0,
          smartMask: 'none',
          maskThreshold: 0.3,
          maskContrast: 1.5,
          imageDataUrl: baseUrl,
          normalDataUrl: normalUrl,
          roughnessDataUrl: roughUrl,
          metallicDataUrl: metalUrl,
          aoDataUrl: aoUrl,
        };
        // Insert above glb-embedded if present, otherwise at bottom
        const embIdx = cur.layers.findIndex((l) => l.type === 'glb-embedded');
        if (embIdx >= 0) {
          nextLayers = [
            ...cur.layers.slice(0, embIdx + 1),
            newBakeLayer,
            ...cur.layers.slice(embIdx + 1),
          ];
        } else {
          nextLayers = [newBakeLayer, ...cur.layers];
        }
      }
      const nextState: StudioHistoryState = {
        ...cur,
        layers: nextLayers,
        label: bakeLayerName,
      };
      return commitToHistory ? pushHistory(prev, nextState) : replacePresentHistory(prev, nextState);
    });
  }, []);

  const painter = useRef<Worker | null>(null);
  const modelGeneration = useRef(0);
  const inputGeneration = useRef(0);
  const deferGeometry = useCallback((run: () => void, delay: number) => {
    const generation = modelGeneration.current;
    window.setTimeout(() => {
      if (generation === modelGeneration.current) run();
    }, delay);
  }, []);
  const [bakeError, setBakeError] = useState('');
  const stopBake = useCallback(() => {
    painter.current?.terminate();
    painter.current = null;
    setIsBaking(false);
  }, []);
  const invalidateGeometry = useCallback(() => {
    ++modelGeneration.current;
    ++inputGeneration.current;
    stopBake();
    setBakeError('');
    if (anomalyDebounceRef.current !== null) window.clearTimeout(anomalyDebounceRef.current);
    setIsScanningAnomalies(false);
    setAnomalyAnalysis(null);
    setAnomalyCanvas(null);
    setShaderMode('pbr');
  }, [stopBake]);
  useEffect(() => () => {
    ++modelGeneration.current;
    ++inputGeneration.current;
    painter.current?.terminate();
  }, []);

  // A single disposable worker owns all the intermediate camera and texture buffers.
  const executeProPBRBake = useCallback(
    (
      targetBundle: MeshBundle,
      targetFlags: ProPBRFlags,
      targetPalette: ProPBRPalettePreset,
      targetDecal: ProPBRDecalConfig,
      commitToHistory: boolean,
      slotId?: string | null,
      existingAlbedoOverride?: ExistingAlbedoInput | null,
    ) => {
      setIsBaking(true);
      const partFilter = getSlotPartIndices(targetBundle, slotId ?? null);
      const bakeTexRes =
        targetFlags.pipelineMode === 'refine-existing'
          ? Math.min(2048, Math.max(1024, viewportRes))
          : 1024;
      const existingAlbedo =
        existingAlbedoOverride !== undefined
          ? existingAlbedoOverride
          : targetFlags.pipelineMode === 'refine-existing'
            ? extractExistingAlbedoInput(targetBundle, slotId ?? null, maps, bakeTexRes)
            : null;
      const camViewSize = targetFlags.cameraResolution ?? 512;
      const uvPadPx = present.uvSettings.islandPaddingPx ?? present.uvSettings.islandMarginPx ?? 8;
      setBakeError('');
      painter.current?.terminate();
      try {
        const worker = new Worker(new URL('./bake.worker.ts', import.meta.url), {type: 'module'});
        painter.current = worker;
        worker.onerror = event => {
          if (painter.current !== worker) return;
          setBakeError(event.message || 'Не удалось запустить расчёт');
          stopBake();
        };
        worker.onmessage = ({ data }) => {
          if (painter.current !== worker) return;
          stopBake();
          if (data.error) setBakeError(data.error);
          else {
            applyBakeOutput(data.result, commitToHistory);
            setShaderMode('pbr');
          }
        };
        const refs = referencePixelsRef.current;
        const args: Parameters<typeof runProPBRPipeline> = [
          targetBundle, targetFlags, targetPalette, targetDecal, bakeTexRes, camViewSize,
          referenceBackdrop.useInProPbr ? {front: refs.front, outer: refs.side, back: refs.back} : undefined,
          partFilter, existingAlbedo, uvPadPx,
        ];
        worker.postMessage(args);
      } catch (error) {
        stopBake();
        setBakeError(String(error));
      }
    },
    [applyBakeOutput, referenceBackdrop.useInProPbr, maps, viewportRes, present.uvSettings],
  );

  // Re-composite layer stack in-place at full viewport resolution (1K / 2K / 4K) coalesced on rAF
  useEffect(() => {
    if (!bundle) {
      mapsRef.current = null;
      setMaps(null);
      return;
    }
    let cancelled = false;
    if (compositeRafRef.current !== null) {
      window.cancelAnimationFrame(compositeRafRef.current);
    }
    compositeRafRef.current = window.requestAnimationFrame(() => {
      compositeRafRef.current = null;
      compositeLayerStack(withSharedMaps(present.layers, shared), viewportRes, uvGeo, mapsRef.current).then((result) => {
        if (cancelled) return;
        mapsRef.current = result;
        setMaps(result);
        setTextureVersion((v) => v + 1);
      });
    });
    return () => {
      cancelled = true;
      if (compositeRafRef.current !== null) {
        window.cancelAnimationFrame(compositeRafRef.current);
        compositeRafRef.current = null;
      }
    };
  }, [bundle, present.layers, shared, uvGeo, viewportRes]);

  // Global keyboard shortcuts (Ctrl+Z, Ctrl+Y, Ctrl+Shift+Z, H for Zen Mode)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (painter.current) return;
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT');
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
        if (inInput) return;
        e.preventDefault();
        clearPaintCaches();
        if (e.shiftKey) {
          setHistory((h) => redoHistory(h));
        } else {
          setHistory((h) => undoHistory(h));
        }
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
        if (inInput) return;
        e.preventDefault();
        clearPaintCaches();
        setHistory((h) => redoHistory(h));
      } else if (!inInput && !e.ctrlKey && !e.metaKey && !e.altKey && e.key.toLowerCase() === 'h') {
        setInspectorOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [clearPaintCaches]);

  // Activate a loaded MeshBundle (uploaded GLB/GLTF/OBJ or neutral calibration sphere)
  const activateLoadedBundle = useCallback(
    (nextBundle: MeshBundle, file?: File, material?: number) => {
      const carryShared = file && !sourceFile.current;
      sourceFile.current = file;
      if (!carryShared) {
        sharedRef.current = null;
        setShared(null);
        received.current = {};
      }
      sent.current = {};
      const texturedSlots = (nextBundle.materialSlots ?? []).filter(
        (s) => Boolean(s.embeddedTextures && s.embeddedTextures.extractedChannels.length > 0),
      );
      const transferredSlot = material === undefined ? undefined : nextBundle.materialSlots?.find(slot => slot.gltfMaterial === material);
      const initialSlotId = transferredSlot?.id ?? (texturedSlots.length > 1 ? texturedSlots[0].id : null);
      const partFilter = getSlotPartIndices(nextBundle, initialSlotId);

      const autoRes = detectOptimalViewportRes(nextBundle, initialSlotId);
      invalidateGeometry();
      setBundle(nextBundle);
      setActiveMaterialSlotId(initialSlotId);
      setViewportRes(autoRes);
      setExportRes(autoRes);
      setExplodeAmount(0);
      setValidation(validateUVs(nextBundle, nextBundle.topologyHash));
      setBakeReport(null);
      setUqBuffer(null);
      setUncertaintyCanvas(null);
      setAnomalyAnalysis(null);
      setAnomalyCanvas(null);
      clearPaintCaches();
      mapsRef.current = null;

      const initialUvSnapshot = clonePartsSnapshot(nextBundle.parts);
      lastSyncedUvPartsRef.current = initialUvSnapshot;
      originalUvs.current = initialUvSnapshot;

      const embeddedLayer = createEmbeddedGlbLayer(nextBundle, initialSlotId);
      const paintLayer = createBlankLayer('paint');
      paintLayer.id = 'layer-paint-top';
      paintLayer.name = 'Hand Paint Overlays';

      if (embeddedLayer) {
        originalLayers.current = [embeddedLayer, paintLayer];
        // Preserve embedded GLB textures immediately & start a fresh Undo/Redo history for the newly loaded model
        setHistory((h) =>
          createHistory(
            {
              ...h.present,
              layers: [embeddedLayer, paintLayer],
              activeLayerId: paintLayer.id,
              uvSettings: { ...h.present.uvSettings, method: 'canonical', canonicalMode: false },
              proPbrFlags: { ...h.present.proPbrFlags, pipelineMode: 'refine-existing' },
              uvPartsSnapshot: initialUvSnapshot,
              label: `Load ${nextBundle.name}`,
            },
            40,
          ),
        );
        setIsBaking(true);
        deferGeometry(() => {
          try {
            const geoOnly = bakeMeshGeometryOnly(nextBundle, 512, partFilter);
            setUvGeo(geoOnly.uvGeo);
            setCurvatureCanvas(rgbaToCanvas(geoOnly.curvatureRgba, 512));
          } finally {
            setIsBaking(false);
          }
        }, 20);
      } else {
        // No embedded textures in file -> load immediately with neutral clay base & geometry bake
        const baseClay = createBlankLayer('fill');
        baseClay.id = 'layer-neutral-base';
        baseClay.name = 'Neutral Studio Clay';
        baseClay.color = '#c8ccd2';
        baseClay.roughness = 0.58;
        baseClay.metallic = 0.04;
        const edgeWear = createSmartMaterialPreset('edge-wear');
        edgeWear.id = 'layer-smart-edge-wear';
        edgeWear.opacity = 0.24;
        originalLayers.current = [baseClay, edgeWear, paintLayer];
        setHistory((h) =>
          createHistory(
            {
              ...h.present,
              layers: [baseClay, edgeWear, paintLayer],
              activeLayerId: paintLayer.id,
              uvSettings: { ...h.present.uvSettings, method: 'canonical', canonicalMode: false },
              proPbrFlags: { ...h.present.proPbrFlags, pipelineMode: 'generate-multiview' },
              uvPartsSnapshot: initialUvSnapshot,
              label: `Load ${nextBundle.name}`,
            },
            40,
          ),
        );
        setIsBaking(true);
        deferGeometry(() => {
          try {
            const geoOnly = bakeMeshGeometryOnly(nextBundle, 512, partFilter);
            setUvGeo(geoOnly.uvGeo);
            setCurvatureCanvas(rgbaToCanvas(geoOnly.curvatureRgba, 512));
          } finally {
            setIsBaking(false);
          }
        }, 20);
      }
    },
    [clearPaintCaches],
  );

  const handleUploadModelFile = async (file: File, material?: number) => {
    if (file === sourceFile.current) return true;
    const serial = ++inputGeneration.current;
    setUploadError(null);
    try {
      const lower = file.name.toLowerCase();
      const ext = lower.slice(lower.lastIndexOf('.'));
      if (!['.glb', '.gltf', '.obj'].includes(ext)) throw new Error('Выбери GLB, glTF или OBJ');
      if (ext !== '.obj') checkEmbedded(await file.arrayBuffer());
      const url = URL.createObjectURL(file);
      try {
        const model = await loadModel(url, ext, () => { throw new Error('Внешняя ссылка в модели'); });
        try {
          await model.ready;
          if (serial !== inputGeneration.current) return false;
          const loaded = extractMeshBundleWithTextures(model.root, file.name, ext !== '.obj');
          if (material !== undefined && !loaded.materialSlots?.some(slot => slot.gltfMaterial === material)) {
            throw new Error('В исходной модели не найден переданный материал glTF.');
          }
          activateLoadedBundle(loaded, file, material);
          return true;
        } finally {
          disposeHierarchy(model.root);
        }
      } finally {
        URL.revokeObjectURL(url);
      }
    } catch (err) {
      if (serial === inputGeneration.current) setUploadError(err instanceof Error ? err.message : 'Не удалось загрузить 3D-модель.');
      return false;
    }
  };

  useEffect(() => {
    if (window.parent === window) return;
    function receive(event: MessageEvent) {
      if (event.origin !== location.origin || event.source !== window.parent) return;
      if (event.data?.type !== 'bb-forge-file' || !isFile(event.data.file)) return;
      const file = event.data.file;
      const current = sourceFile.current;
      if (current && file.name === current.name && file.size === current.size && file.lastModified === current.lastModified) return;
      void handleUploadModelFile(file);
    }
    window.addEventListener('message', receive);
    window.parent.postMessage({type: 'bb-forge-ready'}, location.origin);
    return () => window.removeEventListener('message', receive);
  }, []);

  const handleLoadCalibrationSphere = () => {
    setUploadError(null);
    activateLoadedBundle(createCalibrationSphereBundle());
  };

  const handleSelectMaterialSlot = (slotId: string | null) => {
    if (!bundle || slotId === activeSlotRef.current) return;
    if ((bundle.materialSlots?.length ?? 0) > 1) {
      sharedRef.current = null;
      setShared(null);
      received.current = {};
      sent.current = {};
    }
    invalidateGeometry();
    setActiveMaterialSlotId(slotId);
    setViewportRes(detectOptimalViewportRes(bundle, slotId));
    const partFilter = getSlotPartIndices(bundle, slotId);
    const embeddedLayer = createEmbeddedGlbLayer(bundle, slotId);
    const slotLabel =
      bundle.materialSlots?.find((s) => s.id === slotId)?.name ?? 'All Material Slots';
    const initial = originalLayers.current.filter(layer => layer.type !== 'glb-embedded');
    originalLayers.current = embeddedLayer ? [embeddedLayer, ...initial] : initial;
    setHistory((h) => {
      const withoutOld = h.present.layers.filter(layer => layer.type !== 'glb-embedded' && layer.type !== 'pbr-bake');
      const layers = embeddedLayer ? [embeddedLayer, ...withoutOld] : withoutOld;
      return pushHistory(h, {
        ...h.present,
        layers,
        activeLayerId: layers[0]?.id ?? '',
        label: `Switch Material Slot: ${slotLabel}`,
      });
    });

    setIsBaking(true);
    deferGeometry(() => {
      try {
        const geoOnly = bakeMeshGeometryOnly(bundle, 512, partFilter);
        setUvGeo(geoOnly.uvGeo);
        setCurvatureCanvas(rgbaToCanvas(geoOnly.curvatureRgba, 512));
      } finally {
        setIsBaking(false);
      }
    }, 20);
  };

  const handleRestoreEmbeddedTextures = () => {
    if (!bundle) return;
    const embeddedLayer = createEmbeddedGlbLayer(bundle, activeMaterialSlotId);
    if (!embeddedLayer) return;
    setHistory((h) => {
      const withoutOld = h.present.layers.filter((l) => l.type !== 'glb-embedded');
      return pushHistory(h, {
        ...h.present,
        layers: [embeddedLayer, ...withoutOld],
        activeLayerId: embeddedLayer.id,
        label: 'Restore Embedded GLB Material',
      });
    });
  };

  // 3-View Reference Image Upload & Removal
  const handleUploadReference = async (slot: ReferenceViewSlot, file: File) => {
    setUploadError(null);
    try {
      const { item, pixels } = await loadReferenceFileToItem(slot, file);
      referencePixelsRef.current[slot] = pixels;
      setReferences((prev) => ({ ...prev, [slot]: item }));
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Не удалось загрузить референс.');
    }
  };

  const handleRemoveReference = (slot: ReferenceViewSlot) => {
    delete referencePixelsRef.current[slot];
    setReferences((prev) => {
      const next = { ...prev };
      delete next[slot];
      return next;
    });
  };

  // Stage 1: UV Unwrap
  const handleUvSettingsChange = (next: UVUnwrapSettings) => {
    setHistory((h) => replacePresentHistory(h, { ...h.present, uvSettings: next }));
  };

  const handleRunUnwrap = () => {
    if (!bundle) return;
    invalidateGeometry();
    const targetBundle = bundle;
    const targetSettings = present.uvSettings;
    const targetFlags = present.proPbrFlags;
    const targetSlot = activeMaterialSlotId;
    const prevHash = targetBundle.topologyHash;
    const partFilter = getSlotPartIndices(targetBundle, targetSlot);
    setUploadError(null);
    setIsBaking(true);

    deferGeometry(() => {
      try {
        const unwrapped = unwrapMeshBundle(targetBundle, targetSettings, partFilter);
        const report = validateUVs(unwrapped, prevHash, targetSettings.paddingAtlasRes ?? 1024);
        const uvSnapshot = clonePartsSnapshot(unwrapped.parts);
        lastSyncedUvPartsRef.current = uvSnapshot;
        setBundle(unwrapped);
        setValidation(report);
        setHistory((h) =>
          pushHistory(h, {
            ...h.present,
            uvSettings: targetSettings,
            uvPartsSnapshot: uvSnapshot,
            label: `UV Unwrap (${targetSettings.method})`,
          }),
        );

        if (unwrapped.embeddedTextures && targetSettings.method === 'canonical') {
          const geoOnly = bakeMeshGeometryOnly(unwrapped, 512, partFilter);
          setUvGeo(geoOnly.uvGeo);
          setCurvatureCanvas(rgbaToCanvas(geoOnly.curvatureRgba, 512));
          setIsBaking(false);
        } else if (targetSettings.method !== 'canonical') {
          const bakeFlags: ProPBRFlags = unwrapped.embeddedTextures
            ? { ...targetFlags, pipelineMode: 'generate-multiview' }
            : targetFlags;
          executeProPBRBake(unwrapped, bakeFlags, palette, decal, false, targetSlot, null);
        } else {
          executeProPBRBake(unwrapped, targetFlags, palette, decal, false, targetSlot);
        }
      } catch (err) {
        setUploadError(err instanceof Error ? err.message : 'Ошибка UV-развёртки.');
        setIsBaking(false);
      }
    }, 24);
  };

  const handleRestoreOriginalUvs = () => {
    if (!bundle) return;
    invalidateGeometry();
    const canonicalSettings: UVUnwrapSettings = {
      ...present.uvSettings,
      method: 'canonical',
      canonicalMode: false,
    };
    const partFilter = getSlotPartIndices(bundle, activeMaterialSlotId);
    const restored = unwrapMeshBundle(bundle, canonicalSettings, partFilter);
    const report = validateUVs(restored, restored.topologyHash);
    const uvSnapshot = clonePartsSnapshot(restored.parts);
    lastSyncedUvPartsRef.current = uvSnapshot;
    setBundle(restored);
    setValidation(report);
    setHistory((h) =>
      pushHistory(h, {
        ...h.present,
        uvSettings: canonicalSettings,
        uvPartsSnapshot: uvSnapshot,
        label: 'Restore Original GLB UVs',
      }),
    );
    const geoOnly = bakeMeshGeometryOnly(restored, 512, partFilter);
    setUvGeo(geoOnly.uvGeo);
    setCurvatureCanvas(rgbaToCanvas(geoOnly.curvatureRgba, 512));
  };

  // Stage 1: Surface Anomaly Diagnostic Runner (uses curvature + uncertainty buffers + topology + UV stretch)
  const runSurfaceAnomalyScan = useCallback(
    (
      overrideThreshold?: number,
      overrideFilter?: SurfaceAnomalyFilter,
      enableHighlight = false,
    ) => {
      if (!bundle) return;
      const targetBundle = bundle;
      const targetGeo = uvGeo;
      const targetUq = uqBuffer;
      const partFilter = getSlotPartIndices(targetBundle, activeMaterialSlotId);
      const threshold = overrideThreshold ?? anomalyStretchThreshold;
      const filt = overrideFilter ?? anomalyFilter;
      setIsScanningAnomalies(true);
      deferGeometry(() => {
        try {
          const analysis = analyzeSurfaceAnomalies(targetBundle, targetGeo, targetUq, {
            stretchThreshold: threshold,
            res: 512,
            partFilterIndices: partFilter,
            filter: filt,
          });
          setAnomalyAnalysis(analysis);
          setAnomalyCanvas(rgbaToCanvas(analysis.rgba, analysis.res));
          setTextureVersion((v) => v + 1);
          if (enableHighlight) {
            setShaderMode('surfaceAnomaly');
          }
        } finally {
          setIsScanningAnomalies(false);
        }
      }, 16);
    },
    [bundle, uvGeo, uqBuffer, activeMaterialSlotId, anomalyStretchThreshold, anomalyFilter],
  );

  // Instantaneous filter toggle re-rendering for Surface Anomaly overlay (zero geometry rescan!)
  const handleAnomalyFilterChange = useCallback(
    (nextFilter: SurfaceAnomalyFilter) => {
      setAnomalyFilter(nextFilter);
      if (anomalyAnalysis) {
        const rgba = renderSurfaceAnomalyRgba(
          anomalyAnalysis,
          anomalyAnalysis.report.stretchThreshold,
          nextFilter,
        );
        setAnomalyCanvas(rgbaToCanvas(rgba, anomalyAnalysis.res));
        setTextureVersion((v) => v + 1);
      }
    },
    [anomalyAnalysis],
  );

  const handleToggleAnomalyHighlight = useCallback(() => {
    if (shaderMode === 'surfaceAnomaly') {
      setShaderMode('pbr');
      return;
    }
    if (!anomalyAnalysis) {
      runSurfaceAnomalyScan(anomalyStretchThreshold, anomalyFilter, true);
    } else {
      setShaderMode('surfaceAnomaly');
    }
  }, [shaderMode, anomalyAnalysis, runSurfaceAnomalyScan, anomalyStretchThreshold, anomalyFilter]);

  // Stage 2: ProPBRPainter v4.2
  const handleFlagsChange = (next: ProPBRFlags) => {
    setHistory((h) => pushHistory(h, { ...h.present, proPbrFlags: next, label: 'ProPBR Flags' }));
  };

  const handleFocusNextCamera = (
    dir: [number, number, number],
    targetOverride?: [number, number, number],
    spanOverride?: number,
  ) => {
    if (!bundle) return;
    const len = Math.hypot(dir[0], dir[1], dir[2]) || 1;
    const cx = targetOverride ? targetOverride[0] : 0.5 * (bundle.boundsMin[0] + bundle.boundsMax[0]);
    const cy = targetOverride ? targetOverride[1] : 0.5 * (bundle.boundsMin[1] + bundle.boundsMax[1]);
    const cz = targetOverride ? targetOverride[2] : 0.5 * (bundle.boundsMin[2] + bundle.boundsMax[2]);
    const dist = spanOverride ? Math.max(0.42, spanOverride * 1.48) : 2.35;
    setCameraRequest({
      position: [
        cx + (dir[0] / len) * dist,
        Math.max(0.06, cy + (dir[1] / len) * dist),
        cz + (dir[2] / len) * dist,
      ],
      target: [cx, cy, cz],
      nonce: Date.now(),
    });
  };

  // Stage 3: Layer Stack & Interactive 3D/2D Brush Painting
  const handleSelectLayer = (id: string) => {
    setHistory((h) => replacePresentHistory(h, { ...h.present, activeLayerId: id }));
  };

  const handleAddLayer = (type: 'fill' | 'paint' | 'procedural') => {
    const layer = createBlankLayer(type);
    setHistory((h) =>
      pushHistory(h, {
        ...h.present,
        layers: [...h.present.layers, layer],
        activeLayerId: layer.id,
        label: `Add ${layer.name}`,
      }),
    );
  };

  const handleAddSmartPreset = (
    preset: 'edge-wear' | 'ao-grime' | 'carbon-fiber' | 'brushed-titanium' | 'tech-leather' | 'emissive-trim',
  ) => {
    const layer = createSmartMaterialPreset(preset);
    setHistory((h) =>
      pushHistory(h, {
        ...h.present,
        layers: [...h.present.layers, layer],
        activeLayerId: layer.id,
        label: `Add ${layer.name}`,
      }),
    );
  };

  const handleUpdateLayer = (id: string, patch: Partial<TextureLayer>, commitHistory = false) => {
    setHistory((h) => {
      const nextLayers = h.present.layers.map((l) => (l.id === id ? { ...l, ...patch } : l));
      const nextState: StudioHistoryState = {
        ...h.present,
        layers: nextLayers,
        label: 'Update Layer',
      };
      return commitHistory ? pushHistory(h, nextState) : replacePresentHistory(h, nextState);
    });
  };

  const handleMoveLayer = (id: string, delta: -1 | 1) => {
    setHistory((h) => {
      const idx = h.present.layers.findIndex((l) => l.id === id);
      const target = idx + delta;
      if (idx < 0 || target < 0 || target >= h.present.layers.length) return h;
      const next = [...h.present.layers];
      const [item] = next.splice(idx, 1);
      next.splice(target, 0, item);
      return pushHistory(h, { ...h.present, layers: next, label: 'Reorder Layer' });
    });
  };

  const handleDuplicateLayer = (id: string) => {
    setHistory((h) => {
      const src = h.present.layers.find((l) => l.id === id);
      if (!src) return h;
      const copy: TextureLayer = {
        ...src,
        id: `layer-copy-${Date.now().toString(36)}`,
        name: `${src.name} Copy`,
      };
      return pushHistory(h, {
        ...h.present,
        layers: [...h.present.layers, copy],
        activeLayerId: copy.id,
        label: `Duplicate ${src.name}`,
      });
    });
  };

  const handleDeleteLayer = (id: string) => {
    setHistory((h) => {
      if (h.present.layers.length <= 1) return h;
      const next = h.present.layers.filter((l) => l.id !== id);
      const nextActive = h.present.activeLayerId === id ? next[next.length - 1].id : h.present.activeLayerId;
      return pushHistory(h, {
        ...h.present,
        layers: next,
        activeLayerId: nextActive,
        label: 'Delete Layer',
      });
    });
  };

  const ensurePaintChannelCanvases = (layer: TextureLayer): PaintChannelCanvases => {
    const paintRes = Math.min(2048, Math.max(1024, viewportRes));
    let bundleSet = paintCanvasesRef.current.get(layer.id);
    if (!bundleSet) {
      const makeChannelCanvas = (srcUrl?: string) => {
        const c = document.createElement('canvas');
        c.width = paintRes;
        c.height = paintRes;
        const ctx = c.getContext('2d', { willReadFrequently: true });
        if (srcUrl && ctx) {
          const reg = getRegisteredCanvas(srcUrl);
          if (reg) {
            ctx.drawImage(reg, 0, 0, paintRes, paintRes);
          } else {
            const img = new Image();
            img.onload = () => {
              ctx.drawImage(img, 0, 0, paintRes, paintRes);
              setTextureVersion((v) => v + 1);
            };
            img.src = srcUrl;
            if (img.complete && img.naturalWidth > 0) {
              ctx.drawImage(img, 0, 0, paintRes, paintRes);
            }
          }
        }
        return c;
      };
      bundleSet = {
        albedo: makeChannelCanvas(layer.imageDataUrl),
        roughness: makeChannelCanvas(layer.roughnessDataUrl),
        metallic: makeChannelCanvas(layer.metallicDataUrl),
        normal: makeChannelCanvas(layer.normalDataUrl),
      };
      paintCanvasesRef.current.set(layer.id, bundleSet);
      paintLiveKeysByLayerRef.current.set(layer.id, {
        albedo: registerCanvasAsset(bundleSet.albedo),
        roughness: registerCanvasAsset(bundleSet.roughness),
        metallic: registerCanvasAsset(bundleSet.metallic),
        normal: registerCanvasAsset(bundleSet.normal),
      });
    } else if (bundleSet.albedo.width !== paintRes) {
      const resizeCanvas = (oldCanvas: HTMLCanvasElement) => {
        const c = document.createElement('canvas');
        c.width = paintRes;
        c.height = paintRes;
        const ctx = c.getContext('2d', { willReadFrequently: true });
        if (ctx) {
          ctx.drawImage(oldCanvas, 0, 0, paintRes, paintRes);
        }
        return c;
      };
      bundleSet = {
        albedo: resizeCanvas(bundleSet.albedo),
        roughness: resizeCanvas(bundleSet.roughness),
        metallic: resizeCanvas(bundleSet.metallic),
        normal: resizeCanvas(bundleSet.normal),
      };
      paintCanvasesRef.current.set(layer.id, bundleSet);
      paintLiveKeysByLayerRef.current.set(layer.id, {
        albedo: registerCanvasAsset(bundleSet.albedo),
        roughness: registerCanvasAsset(bundleSet.roughness),
        metallic: registerCanvasAsset(bundleSet.metallic),
        normal: registerCanvasAsset(bundleSet.normal),
      });
    }
    return bundleSet;
  };

  const handlePaintUV = useCallback(
    (u: number, v: number, isStart: boolean) => {
      let targetLayer = present.layers.find((l) => l.id === present.activeLayerId);
      if (!targetLayer || targetLayer.type !== 'paint') {
        targetLayer = [...present.layers].reverse().find((l) => l.type === 'paint');
      }
      if (!targetLayer) return;

      const canvases = ensurePaintChannelCanvases(targetLayer);
      const liveKeys = paintLiveKeysByLayerRef.current.get(targetLayer.id);
      if (!liveKeys) return;

      if (isStart || activePaintStrokeLayerRef.current !== targetLayer.id) {
        if (!strokeStartSnapshotRef.current) {
          strokeStartSnapshotRef.current = present;
        }
        activePaintStrokeLayerRef.current = targetLayer.id;
      }

      const channels = present.proPbrFlags.curvatureMaskChannels ?? {
        albedo: true,
        roughness: true,
        metallic: true,
        normal: true,
      };

      stampChannelAwareBrushDabOnCanvases(
        canvases,
        u,
        v,
        brush,
        uvGeo,
        {
          enabled: Boolean(present.proPbrFlags.useCurvatureAwareBrushMask),
          sensitivity: present.proPbrFlags.curvatureMaskSensitivity ?? 0.55,
          hardness: present.proPbrFlags.curvatureMaskHardness ?? 3.2,
          channelExclusionEnabled: Boolean(present.proPbrFlags.useCurvatureChannelExclusion),
          channels,
        },
        {
          affectBaseColor: targetLayer.affectBaseColor,
          affectRoughness: targetLayer.affectRoughness,
          affectMetallic: targetLayer.affectMetallic,
          affectNormal: targetLayer.affectNormal,
          roughnessValue: targetLayer.roughness,
          metallicValue: targetLayer.metallic,
          normalStrength: targetLayer.normalStrength || 0.85,
        },
      );

      const usePerChannelMaps =
        Boolean(present.proPbrFlags.useCurvatureAwareBrushMask && present.proPbrFlags.useCurvatureChannelExclusion) ||
        Boolean(targetLayer.roughnessDataUrl || targetLayer.metallicDataUrl || targetLayer.normalDataUrl) ||
        targetLayer.affectNormal;

      const liveAlbedo = liveKeys.albedo;
      const liveRough =
        usePerChannelMaps && targetLayer.affectRoughness
          ? liveKeys.roughness
          : targetLayer.roughnessDataUrl;
      const liveMetal =
        usePerChannelMaps && targetLayer.affectMetallic
          ? liveKeys.metallic
          : targetLayer.metallicDataUrl;
      const liveNormal = targetLayer.affectNormal
        ? liveKeys.normal
        : targetLayer.normalDataUrl;

      const targetId = targetLayer.id;
      setHistory((h) =>
        replacePresentHistory(h, {
          ...h.present,
          layers: h.present.layers.map((l) =>
            l.id === targetId
              ? {
                  ...l,
                  imageDataUrl: liveAlbedo,
                  roughnessDataUrl: liveRough,
                  metallicDataUrl: liveMetal,
                  normalDataUrl: liveNormal,
                }
              : l,
          ),
        }),
      );
    },
    [
      present,
      brush,
      uvGeo,
      viewportRes,
    ],
  );

  const handleEndStroke = useCallback(() => {
    const layerId = activePaintStrokeLayerRef.current;
    if (!layerId) return;
    activePaintStrokeLayerRef.current = null;
    const preStrokeState = strokeStartSnapshotRef.current;
    strokeStartSnapshotRef.current = null;

    const canvases = paintCanvasesRef.current.get(layerId);
    if (!canvases) return;
    // Register immutable canvas clones synchronously so Undo/Redo restores strokes cleanly
    const committedAlbedo = registerCanvasAsset(cloneCanvas(canvases.albedo));
    setHistory((h) => {
      const baseHistory = preStrokeState ? replacePresentHistory(h, preStrokeState) : h;
      const committedLayers = h.present.layers.map((l) => {
        if (l.id !== layerId) return l;
        const usePerChannel =
          Boolean(h.present.proPbrFlags.useCurvatureAwareBrushMask && h.present.proPbrFlags.useCurvatureChannelExclusion) ||
          Boolean(l.roughnessDataUrl || l.metallicDataUrl || l.normalDataUrl) ||
          l.affectNormal;
        return {
          ...l,
          imageDataUrl: committedAlbedo,
          roughnessDataUrl:
            usePerChannel && l.affectRoughness
              ? registerCanvasAsset(cloneCanvas(canvases.roughness))
              : l.roughnessDataUrl,
          metallicDataUrl:
            usePerChannel && l.affectMetallic
              ? registerCanvasAsset(cloneCanvas(canvases.metallic))
              : l.metallicDataUrl,
          normalDataUrl: l.affectNormal
            ? registerCanvasAsset(cloneCanvas(canvases.normal))
            : l.normalDataUrl,
        };
      });
      return pushHistory(baseHistory, {
        ...h.present,
        layers: committedLayers,
        label: 'Brush Stroke',
      });
    });
  }, []);

  // Stage 4: Lighting & Export
  const handleLightingChange = (next: LightingConfig, commitHistory = false) => {
    setHistory((h) => {
      const nextState: StudioHistoryState = { ...h.present, lighting: next, label: 'Lighting Update' };
      return commitHistory ? pushHistory(h, nextState) : replacePresentHistory(h, nextState);
    });
  };

  const handleSelectCameraPreset = (preset: CameraPreset) => {
    const cy = bundle ? 0.5 * (bundle.boundsMin[1] + bundle.boundsMax[1]) : 0.72;
    setCameraRequest({
      position: CAMERA_PRESET_VECTORS[preset].pos,
      target: [0, cy, 0],
      nonce: Date.now(),
    });
  };

  const handleExportModel = async (binary: boolean) => {
    if (!bundle || !maps) return;
    setIsExporting(true);
    setExportMessage(null);
    try {
      const res = await exportModelGLTF(bundle, maps, binary, exportRes, activeMaterialSlotId);
      setExportMessage(`Exported ${res.fileName} (${(res.totalBytes / 1024).toFixed(1)} KB)`);
    } catch (err) {
      setExportMessage(err instanceof Error ? err.message : 'GLTF export failed');
    } finally {
      setIsExporting(false);
    }
  };

  const handleExportSingleMap = async (mapKey: keyof ExportMapSelection) => {
    if (!bundle || !maps) return;
    setIsExporting(true);
    setExportMessage(null);
    try {
      const partFilter = getSlotPartIndices(bundle, activeMaterialSlotId);
      const srcCanvas =
        mapKey === 'uvWireframe'
          ? renderUVWireframeCanvas(bundle, exportRes, partFilter)
          : maps[mapKey];
      const encoded = await encodeCanvasToFormat(srcCanvas, exportFormat, exportRes);
      const safeBase = bundle.name.replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'PBR_Asset';
      const fileName = `${safeBase}_${mapKey}_${exportRes}.${encoded.ext}`;
      triggerBinaryDownload(encoded.bytes, fileName, encoded.mime);
      setExportMessage(`Saved ${fileName} (${(encoded.bytes.byteLength / 1024).toFixed(1)} KB)`);
    } catch (err) {
      setExportMessage(`Ошибка экспорта карты: ${err instanceof Error ? err.message : 'неизвестная ошибка'}`);
    } finally {
      setIsExporting(false);
    }
  };

  const handleExportZipPack = async () => {
    if (!bundle || !maps) return;
    setIsExporting(true);
    setExportMessage(null);
    try {
      const partFilter = getSlotPartIndices(bundle, activeMaterialSlotId);
      const res = await exportPBRMaterialPackZip(
        bundle,
        maps,
        exportSelection,
        exportFormat,
        exportRes,
        partFilter,
      );
      setExportMessage(
        `Saved ${res.fileName} (${res.fileCount} files, ${(res.totalBytes / 1024).toFixed(1)} KB)`,
      );
    } catch (err) {
      setExportMessage(`Ошибка экспорта ZIP: ${err instanceof Error ? err.message : 'неизвестная ошибка'}`);
    } finally {
      setIsExporting(false);
    }
  };

  // Drag & Drop handler on viewport (supports .glb/.gltf/.obj AND reference images)
  const handleViewportDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDraggingFile(false);
    const files = Array.from(e.dataTransfer.files);
    if (files.length === 0) return;
    const modelFile = files.find((f) => /\.(glb|gltf|obj)$/i.test(f.name));
    if (modelFile) {
      void handleUploadModelFile(modelFile);
      return;
    }
    const imgFiles = files.filter((f) => /^image\/(png|jpeg|webp)$/.test(f.type));
    if (imgFiles.length > 0) {
      const slots: ReferenceViewSlot[] = ['front', 'side', 'back'];
      const freeSlots = slots.filter((s) => !references[s]);
      imgFiles.slice(0, 3).forEach((file, idx) => {
        const targetSlot = freeSlots[idx] ?? slots[idx % 3];
        void handleUploadReference(targetSlot, file);
      });
    }
  };

  const captureExchange = async (_targetId: string, _mode: string, previous?: ModePacket) => {
    const model = sourceFile.current;
    if (!bundle || (!model && previous?.model)) return previous;
    const foreignModel = previous?.model && previous.model !== model;
    const slots = bundle.materialSlots ?? [];
    const slot = slots.length === 1 ? slots[0] : slots.find(entry => entry.id === activeMaterialSlotId);
    const material = slot?.gltfMaterial;
    const foreignSlot = model && previous?.model === model && previous.material !== undefined && previous.material !== material;
    const packet: ModePacket = { ...previous, maps: foreignModel || foreignSlot ? {} : { ...previous?.maps } };
    if (model) {
      packet.model = model;
      packet.uvEdited = changedUvs(originalUvs.current, present.uvPartsSnapshot);
      if (material === undefined) delete packet.material;
      else packet.material = material;
    }
    let changed = packet.model !== previous?.model || Boolean(packet.uvEdited) !== Boolean(previous?.uvEdited) ||
      packet.material !== previous?.material;
    const pending: [MapChannel, string][] = [];
    const reverted: MapChannel[] = [];
    const generation = modelGeneration.current;
    const run = exchangeGeneration.current;
    for (const channel of mapChannels) {
      const mark = mapMark(present.layers, channel);
      const baseline = mapMark(originalLayers.current, channel);
      const exported = sent.current[channel];
      if (mark === exported?.mark) continue;
      if (mark !== baseline) pending.push([channel, mark]);
      else if (exported?.file === packet.maps[channel] && exported) {
        const original = received.current[channel];
        if (original) packet.maps[channel] = original;
        else delete packet.maps[channel];
        reverted.push(channel);
        changed = true;
      }
    }
    if (pending.length) {
      if (model && slots.length > 1 && material === undefined) {
        throw new Error('Для передачи карт выбери материал исходной модели glTF.');
      }
      const result = await compositeLayerStack(withSharedMaps(present.layers, sharedRef.current), viewportRes, uvGeo);
      const files = await Promise.all(pending.map(([channel]) => encodeMap(result[channels[channel].canvas], channel)));
      if (run !== exchangeGeneration.current || generation !== modelGeneration.current) return previous;
      pending.forEach(([channel, mark], i) => {
        packet.maps[channel] = files[i];
        sent.current[channel] = { mark, file: files[i] };
      });
    }
    for (const channel of reverted) delete sent.current[channel];
    return changed || pending.length ? packet : previous;
  };

  const receiveExchange = async (packet: ModePacket, _mode: string) => {
    const run = ++exchangeGeneration.current;
    const model = isFile(packet.model) ? packet.model : undefined;
    const replacing = Boolean(model && model !== sourceFile.current);
    const generation = modelGeneration.current;
    const inputs = mapChannels.flatMap(channel => {
      const file = packet.maps?.[channel] ?? (channel === 'basecolor' ? packet.maps?.baseColor : channel === 'emissive' ? packet.maps?.emission : undefined);
      return isFile(file) && (replacing || (file !== received.current[channel] && file !== sent.current[channel]?.file)) ? [[channel, file] as const] : [];
    });
    const decoded = await Promise.all(inputs.map(async ([channel, file]): Promise<[MapChannel, HTMLCanvasElement]> => [channel, await decodeMap(file)]));
    if (run !== exchangeGeneration.current || generation !== modelGeneration.current) return;
    if (replacing && (canUndo(history) || canRedo(history)) &&
        !confirm('Заменить модель в «UV и PBR»? Правки и история прежней модели будут сброшены.')) {
      throw new Error('Замена модели отменена.');
    }
    if (model && model !== sourceFile.current) {
      const loaded = await handleUploadModelFile(model, packet.material);
      if (run !== exchangeGeneration.current) return;
      if (!loaded) throw new Error('Не удалось открыть переданную модель.');
    } else if (model && typeof packet.material === 'number' && Number.isInteger(packet.material)) {
      const slot = bundle?.materialSlots?.find(entry => entry.gltfMaterial === packet.material);
      if (!slot) throw new Error('В исходной модели не найден переданный материал glTF.');
      if (slot.id !== activeSlotRef.current) handleSelectMaterialSlot(slot.id);
    }
    if (!inputs.length) return;
    if (!model && !sourceFile.current && !bundleRef.current) activateLoadedBundle(createCalibrationSphereBundle());
    sharedRef.current = sharedLayer(sharedRef.current, decoded);
    for (const [channel, file] of inputs) received.current[channel] = file;
    setShared(sharedRef.current);
  };

  const modeExchange = useRef({ capture: captureExchange, receive: receiveExchange });
  modeExchange.current = { capture: captureExchange, receive: receiveExchange };
  useEffect(() => {
    const hook: NonNullable<Window['BBModeExchange']> = {
      capture: (...args) => modeExchange.current.capture(...args),
      receive: (...args) => modeExchange.current.receive(...args),
      pause: setPaused,
    };
    window.BBModeExchange = hook;
    return () => { if (window.BBModeExchange === hook) delete window.BBModeExchange; };
  }, []);

  const activeRefCount = (['front', 'side', 'back'] as ReferenceViewSlot[]).filter((s) =>
    Boolean(references[s]),
  ).length;

  return (
    <div className="h-screen w-screen overflow-hidden flex flex-col bg-bb-ground text-bb-paper">
      {isBaking && painter.current && (
        <dialog ref={node => { if (node && !node.open) node.showModal(); }} onCancel={stopBake}
          className="m-auto rounded-lg p-5 bg-bb-panel text-white backdrop:bg-black/50">
          <p>Рассчитываем карты материала…</p>
          <button type="button" className="mt-4 rounded px-4 py-2 bg-amber-400 text-black"
            data-testid="cancel-bake" onClick={stopBake}>Отменить расчёт</button>
        </dialog>
      )}
      {bakeError && <p role="alert" className="p-2 text-red-300">{bakeError}</p>}
      <TopHeader
        stage={stage}
        onStageChange={(nextStage) => {
          setStage(nextStage);
          if (!inspectorOpen) setInspectorOpen(true);
        }}
        canUndo={canUndo(history)}
        canRedo={canRedo(history)}
        undoLabel={present.label}
        onUndo={() => {
          clearPaintCaches();
          setHistory((h) => undoHistory(h));
        }}
        onRedo={() => {
          clearPaintCaches();
          setHistory((h) => redoHistory(h));
        }}
        onQuickExportGlb={() => {
          if (window.confirm('Скачать статическую копию GLB в масштабе редактора без рига, морфов и анимации? Для исходной модели можно отдельно скачать карты во вкладке «Свет и экспорт».'))
            void handleExportModel(true);
        }}
        canExport={Boolean(bundle)}
        isExporting={isExporting}
        inspectorOpen={inspectorOpen}
        onToggleInspector={() => setInspectorOpen((v) => !v)}
      />

      <main className="forge-workspace flex-1 min-h-0 flex relative overflow-hidden"
        data-inspector={inspectorOpen ? 'open' : undefined}>
        {/* Central Unobstructed 3D Viewport with Drag & Drop */}
        <div
          className="forge-scene flex-1 min-w-0 h-full relative"
          onDragOver={(e) => {
            e.preventDefault();
            if (!isDraggingFile) setIsDraggingFile(true);
          }}
          onDragLeave={() => setIsDraggingFile(false)}
          onDrop={handleViewportDrop}
        >
          <Viewport3D
            paused={paused}
            bundle={bundle}
            activeMaterialSlotId={activeMaterialSlotId}
            maps={maps}
            curvatureCanvas={curvatureCanvas}
            uncertaintyCanvas={uncertaintyCanvas}
            anomalyCanvas={anomalyCanvas}
            textureVersion={textureVersion}
            shaderMode={shaderMode}
            checkerDensity={checkerDensity}
            lighting={present.lighting}
            explodeAmount={explodeAmount}
            tool={tool}
            cameraRequest={cameraRequest}
            references={references}
            referenceBackdrop={referenceBackdrop}
            onPaintUV={handlePaintUV}
            onEndStroke={handleEndStroke}
          />

          {/* Clean Empty-Stage Dropzone Overlay when no 3D model is loaded yet */}
          {!bundle && (
            <div
              data-testid="empty-viewport-dropzone"
              className="absolute inset-0 z-10 flex items-center justify-center pointer-events-none p-3 lg:p-6"
            >
              <div className="pointer-events-auto max-h-full overflow-auto max-w-md w-full rounded-lg bg-bb-panel/95 border border-bb-line p-3 lg:p-6 text-center space-y-3 shadow-2xl">
                <div className="w-11 h-11 rounded-md bg-bb-field border border-bb-line mx-auto flex items-center justify-center">
                  <Upload className="w-5 h-5 text-bb-link" />
                </div>
                <div className="space-y-1.5">
                  <h1 className="text-base font-semibold text-bb-paper">
                    Загрузите 3D-модель (.GLB / .GLTF / .OBJ)
                  </h1>
                  <p className="text-xs text-bb-muted leading-relaxed">
                    Перетащите файл модели сюда или выберите на диске. Встроенные UV-координаты и PBR-текстуры (BaseColor, Normal, ORM/Roughness/Metallic/AO/Emission) сохранятся автоматически, включая мультиматериальные GLB.
                  </p>
                </div>

                <input
                  ref={emptyFileInputRef}
                  type="file"
                  accept=".glb,.gltf,.obj"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void handleUploadModelFile(f);
                    e.target.value = '';
                  }}
                />

                <div className="flex flex-col sm:flex-row gap-2">
                  <button
                    type="button"
                    data-testid="btn-dropzone-upload-glb"
                    onClick={() => emptyFileInputRef.current?.click()}
                    className="min-h-9 px-3 sm:flex-1 rounded bg-bb-link hover:bg-bb-hover text-[#0F1115] font-semibold text-xs flex items-center justify-center gap-1.5 cursor-pointer"
                  >
                    <Upload className="w-3.5 h-3.5" />
                    <span>Выбрать .GLB / .GLTF / .OBJ</span>
                  </button>
                  <button
                    type="button"
                    data-testid="btn-dropzone-calibration"
                    onClick={handleLoadCalibrationSphere}
                    className="min-h-9 px-3 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-xs text-bb-paper flex items-center justify-center gap-1.5 cursor-pointer whitespace-nowrap"
                  >
                    <Circle className="w-3.5 h-3.5 text-bb-muted" />
                    <span>Shader Ball</span>
                  </button>
                </div>

                <div className="pt-2 border-t border-bb-line flex items-center justify-center gap-2 text-xs text-bb-muted">
                  <ImagePlus className="w-3.5 h-3.5 text-bb-link" />
                  <span>Можно также перетащить до 3 изображений референсов (Front / Side / Back)</span>
                </div>
              </div>
            </div>
          )}

          {/* Drag-over highlight frame */}
          {isDraggingFile && (
            <div className="absolute inset-3 z-30 rounded-lg border-2 border-dashed border-bb-link bg-bb-ground/70 flex items-center justify-center pointer-events-none">
              <div className="px-4 py-2 rounded bg-bb-panel border border-bb-link text-xs font-medium text-bb-paper">
                Отпустите файл (.GLB / .GLTF / .OBJ или референсы PNG/JPG/WebP)
              </div>
            </div>
          )}

          {showUvInspector && bundle && (
            <UVInspector2D
              bundle={bundle}
              activePartIndices={getSlotPartIndices(bundle, activeMaterialSlotId)}
              maps={maps}
              textureVersion={textureVersion}
              curvatureCanvas={curvatureCanvas}
              anomalyCanvas={anomalyCanvas}
              canPaint={tool === 'brush'}
              onPaintUV={handlePaintUV}
              onEndStroke={handleEndStroke}
              onClose={() => setShowUvInspector(false)}
            />
          )}

          {bundle && <BottomViewportDock
            shaderMode={shaderMode}
            onShaderModeChange={setShaderMode}
            checkerDensity={checkerDensity}
            onCheckerDensityChange={setCheckerDensity}
            tool={tool}
            onToolChange={setTool}
            explodeAmount={explodeAmount}
            onExplodeChange={setExplodeAmount}
            showUvInspector={showUvInspector}
            onToggleUvInspector={() => setShowUvInspector((v) => !v)}
            onSelectCameraPreset={handleSelectCameraPreset}
          />}
        </div>

        {/* Single Collapsible Right-Hand Inspector Drawer */}
        {inspectorOpen && (
          <aside
            data-testid="inspector-drawer"
            className="forge-inspector w-[340px] lg:w-[372px] min-w-0 min-h-0 shrink-0 h-full border-l border-bb-line bg-bb-panel overflow-auto p-3.5"
          >
            {stage === 'uv' && (
              <StageUVPanel
                bundle={bundle}
                activeMaterialSlotId={activeMaterialSlotId}
                viewportRes={viewportRes}
                uvSettings={present.uvSettings}
                validation={validation}
                uploadError={uploadError}
                isBusy={isBaking}
                references={references}
                referenceBackdrop={referenceBackdrop}
                onUploadModelFile={handleUploadModelFile}
                onSelectMaterialSlot={handleSelectMaterialSlot}
                onViewportResChange={setViewportRes}
                onRestoreEmbeddedTextures={handleRestoreEmbeddedTextures}
                onUvSettingsChange={handleUvSettingsChange}
                onRunUnwrap={handleRunUnwrap}
                onRestoreOriginalUvs={handleRestoreOriginalUvs}
                onUploadReference={handleUploadReference}
                onRemoveReference={handleRemoveReference}
                onReferenceBackdropChange={setReferenceBackdrop}
                anomalyReport={anomalyAnalysis?.report ?? null}
                anomalyStretchThreshold={anomalyStretchThreshold}
                anomalyFilter={anomalyFilter}
                isAnomalyHighlighted={shaderMode === 'surfaceAnomaly'}
                isScanningAnomalies={isScanningAnomalies}
                onRunAnomalyScan={() => runSurfaceAnomalyScan(anomalyStretchThreshold, anomalyFilter, true)}
                onToggleAnomalyHighlight={handleToggleAnomalyHighlight}
                onAnomalyStretchThresholdChange={(val) => {
                  setAnomalyStretchThreshold(val);
                  if (anomalyDebounceRef.current !== null) {
                    window.clearTimeout(anomalyDebounceRef.current);
                    anomalyDebounceRef.current = null;
                  }
                  if (anomalyAnalysis) {
                    anomalyDebounceRef.current = window.setTimeout(() => {
                      anomalyDebounceRef.current = null;
                      runSurfaceAnomalyScan(val, anomalyFilter, shaderMode === 'surfaceAnomaly');
                    }, 180);
                  }
                }}
                onAnomalyFilterChange={handleAnomalyFilterChange}
                onFocusAnomalyHotspot={handleFocusNextCamera}
              />
            )}

            {stage === 'propbr' && (
              <StageProPBRPanel
                hasModel={Boolean(bundle)}
                hasExistingAlbedo={Boolean(
                  (activeMaterialSlotId
                    ? bundle?.materialSlots?.find((s) => s.id === activeMaterialSlotId)?.embeddedTextures?.baseColorDataUrl
                    : bundle?.embeddedTextures?.baseColorDataUrl) ||
                    present.layers.some((l) => l.type === 'glb-embedded' && l.visible && l.imageDataUrl),
                )}
                hasCurvatureMap={Boolean(uvGeo)}
                activeRefCount={activeRefCount}
                useRefsInProPbr={referenceBackdrop.useInProPbr}
                flags={present.proPbrFlags}
                palette={palette}
                decal={decal}
                bakeReport={bakeReport}
                isBaking={isBaking}
                onFlagsChange={handleFlagsChange}
                onPaletteChange={setPalette}
                onDecalChange={setDecal}
                onRunBake={() => {
                  if (bundle) {
                    executeProPBRBake(
                      bundle,
                      present.proPbrFlags,
                      palette,
                      decal,
                      true,
                      activeMaterialSlotId,
                    );
                  }
                }}
                onFocusNextCamera={handleFocusNextCamera}
              />
            )}

            {stage === 'layers' && (
              <StageLayersPanel
                layers={present.layers}
                activeLayerId={present.activeLayerId}
                parts={bundle?.parts ?? []}
                brush={brush}
                tool={tool}
                references={references}
                onSelectLayer={handleSelectLayer}
                onAddLayer={handleAddLayer}
                onAddSmartPreset={handleAddSmartPreset}
                onUpdateLayer={handleUpdateLayer}
                onMoveLayer={handleMoveLayer}
                onDuplicateLayer={handleDuplicateLayer}
                onDeleteLayer={handleDeleteLayer}
                onBrushChange={setBrush}
                onSetTool={setTool}
                curvatureMaskEnabled={Boolean(present.proPbrFlags.useCurvatureAwareBrushMask)}
                onToggleCurvatureMask={() =>
                  handleFlagsChange({
                    ...present.proPbrFlags,
                    useCurvatureAwareBrushMask: !present.proPbrFlags.useCurvatureAwareBrushMask,
                  })
                }
                curvatureChannelExclusionEnabled={Boolean(present.proPbrFlags.useCurvatureChannelExclusion)}
                curvatureMaskChannels={
                  present.proPbrFlags.curvatureMaskChannels ?? {
                    albedo: true,
                    roughness: true,
                    metallic: true,
                    normal: true,
                  }
                }
                onToggleCurvatureMaskChannel={(ch) => {
                  const cur = present.proPbrFlags.curvatureMaskChannels ?? {
                    albedo: true,
                    roughness: true,
                    metallic: true,
                    normal: true,
                  };
                  handleFlagsChange({
                    ...present.proPbrFlags,
                    curvatureMaskChannels: { ...cur, [ch]: !cur[ch] },
                  });
                }}
              />
            )}

            {stage === 'export' && (
              <StageLightingExportPanel
                lighting={present.lighting}
                exportFormat={exportFormat}
                exportRes={exportRes}
                exportSelection={exportSelection}
                isExporting={isExporting || !bundle}
                exportMessage={exportMessage}
                onLightingChange={handleLightingChange}
                onExportFormatChange={setExportFormat}
                onExportResChange={setExportRes}
                onExportSelectionChange={setExportSelection}
                onExportGLB={() => handleExportModel(true)}
                onExportGLTF={() => handleExportModel(false)}
                onExportSingleMap={handleExportSingleMap}
                onExportZipPack={handleExportZipPack}
              />
            )}
          </aside>
        )}
      </main>
    </div>
  );
}
