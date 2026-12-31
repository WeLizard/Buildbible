import { Camera, Crosshair, Play, Radar, Sparkles, ZoomIn } from 'lucide-react';
import { useMemo, useState } from 'react';
import type {
  CurvatureMaskChannel,
  ProPBRBakeReport,
  ProPBRCameraResolution,
  ProPBRCameraRig,
  ProPBRDecalConfig,
  ProPBRFlags,
  ProPBRPalettePreset,
  ProPBRPipelineMode,
} from '../types/studio';
import { CameraFrameModal } from './CameraFrameModal';

interface StageProPBRPanelProps {
  hasModel: boolean;
  hasExistingAlbedo: boolean;
  hasCurvatureMap: boolean;
  activeRefCount: number;
  useRefsInProPbr: boolean;
  flags: ProPBRFlags;
  palette: ProPBRPalettePreset;
  decal: ProPBRDecalConfig;
  bakeReport: ProPBRBakeReport | null;
  isBaking: boolean;
  onFlagsChange: (next: ProPBRFlags) => void;
  onPaletteChange: (next: ProPBRPalettePreset) => void;
  onDecalChange: (next: ProPBRDecalConfig) => void;
  onRunBake: () => void;
  onFocusNextCamera: (
    dir: [number, number, number],
    target?: [number, number, number],
    span?: number,
  ) => void;
}

const CAMERA_RIGS: { value: ProPBRCameraRig; label: string; shortLabel: string; countLabel: string }[] = [
  {
    value: 'capsule-macro-swarm',
    label: '3D-Scanner Macro Capsule (30–36 Segment Macro Cams)',
    shortLabel: 'Macro Capsule',
    countLabel: '30–36',
  },
  { value: '32-cam-ultra', label: '32-Cam Ultra Fibonacci (Full-Body + Overhangs)', shortLabel: '32-Cam', countLabel: '32' },
  { value: '24-cam-geodesic', label: '24-Cam Geodesic Sphere (High/Mid/Low + Zenith/Nadir)', shortLabel: '24-Cam', countLabel: '24' },
  { value: '16-cam-dome', label: '16-Cam Full Dome (+4 Under-Cut -38°)', shortLabel: '16-Cam', countLabel: '16' },
  { value: '8-cam-uniform', label: '9-Cam 360° Ring (4×45° + Cardinals + Top)', shortLabel: '9-Cam', countLabel: '9' },
  { value: '5-view', label: '5-Cam Classic (Cardinals + Top 55°)', shortLabel: '5-Cam', countLabel: '5' },
];

const CAMERA_RESOLUTIONS: { value: ProPBRCameraResolution; label: string }[] = [
  { value: 384, label: '384px' },
  { value: 512, label: '512px HD' },
  { value: 768, label: '768px' },
  { value: 1024, label: '1024px' },
];

const PALETTES: { value: ProPBRPalettePreset; label: string }[] = [
  { value: 'neutral-studio', label: 'Neutral Clay & Studio Albedo' },
  { value: 'stylized-character', label: 'Stylized Character (Soft Matte)' },
  { value: 'hard-surface-metal', label: 'Hard-Surface Alloy & Brushed Metal' },
  { value: 'organic-fabric', label: 'Organic Fabric & Matte Leather' },
  { value: 'ceramic-studio', label: 'Ceramic & Porcelain Studio' },
];

export function StageProPBRPanel({
  hasModel,
  hasExistingAlbedo,
  hasCurvatureMap,
  activeRefCount,
  useRefsInProPbr,
  flags,
  palette,
  decal,
  bakeReport,
  isBaking,
  onFlagsChange,
  onPaletteChange,
  onDecalChange,
  onRunBake,
  onFocusNextCamera,
}: StageProPBRPanelProps) {
  const [modalViewIdx, setModalViewIdx] = useState<number | null>(null);
  const [segmentFilter, setSegmentFilter] = useState<string>('ALL');

  const toggleFlag = (key: keyof ProPBRFlags) => {
    const val = flags[key];
    if (typeof val === 'boolean') {
      onFlagsChange({ ...flags, [key]: !val });
    }
  };

  const setPipelineMode = (mode: ProPBRPipelineMode) => {
    onFlagsChange({ ...flags, pipelineMode: mode });
  };

  const activeRigMeta = CAMERA_RIGS.find((r) => r.value === flags.cameraRig) ?? CAMERA_RIGS[0];
  const isRefine = flags.pipelineMode === 'refine-existing';

  const availableSegments = useMemo(() => {
    if (!bakeReport) return [];
    const uniq: string[] = [];
    for (const v of bakeReport.views) {
      const seg = v.segment || 'Full Model';
      if (!uniq.includes(seg)) uniq.push(seg);
    }
    return uniq;
  }, [bakeReport]);

  const filteredThumbEntries = useMemo(() => {
    if (!bakeReport) return [];
    return bakeReport.views
      .map((v, idx) => ({ v, idx }))
      .filter(({ v }) => segmentFilter === 'ALL' || (v.segment || 'Full Model') === segmentFilter);
  }, [bakeReport, segmentFilter]);

  return (
    <div className="space-y-4">
      {/* 1. Workflow Mode & Run */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            ProPBRPainter v4.2 Pipeline
          </h2>
          {bakeReport && (
            <span className="text-xs font-mono text-bb-muted">{bakeReport.elapsedMs} ms</span>
          )}
        </div>

        {!hasModel && (
          <p className="text-xs text-bb-link bg-[#211B11] border border-[#44351B] rounded px-2.5 py-1.5">
            Сначала загрузите .GLB / .GLTF / .OBJ на этапе 01 (UV &amp; Mesh).
          </p>
        )}

        {/* Mode Switcher: Refine Existing Albedo vs Multi-View Generate */}
        <div className="space-y-1">
          <span className="text-xs text-bb-muted">Pipeline Mode</span>
          <div className="grid grid-cols-2 gap-1 p-0.5 rounded bg-bb-ground border border-bb-line">
            <button
              type="button"
              data-testid="btn-mode-refine"
              onClick={() => setPipelineMode('refine-existing')}
              className={`h-7 px-2 rounded text-xs font-medium flex items-center justify-center gap-1 cursor-pointer transition-colors ${
                isRefine
                  ? 'bg-bb-link text-[#0F1115] font-semibold'
                  : 'text-bb-muted hover:text-white'
              }`}
            >
              <Sparkles className="w-3 h-3" />
              <span>Refine Albedo</span>
            </button>
            <button
              type="button"
              data-testid="btn-mode-generate"
              onClick={() => setPipelineMode('generate-multiview')}
              className={`h-7 px-2 rounded text-xs font-medium flex items-center justify-center gap-1 cursor-pointer transition-colors ${
                !isRefine
                  ? 'bg-bb-link text-[#0F1115] font-semibold'
                  : 'text-bb-muted hover:text-white'
              }`}
            >
              <Camera className="w-3 h-3" />
              <span>Multi-View Paint</span>
            </button>
          </div>
          {isRefine ? (
            <p className="text-xs leading-snug text-bb-muted">
              {hasExistingAlbedo
                ? 'Сохраняет встроенную UV и Albedo модели: чистит сквозные фантомы, выравнивает стыки/кромки, сшивает 3D UV-швы и синтезирует Normal/Roughness/AO.'
                : 'У модели нет встроенной Albedo-текстуры: будет использована текущая композитная база либо переключитесь на Multi-View Paint.'}
            </p>
          ) : (
            <p className="text-xs leading-snug text-bb-muted">
              Проецирует сферический массив камер + референсы на чистую геометрию с URA Z-Cliff защитой и Geodesic Inpainting.
            </p>
          )}
        </div>

        {activeRefCount > 0 && useRefsInProPbr && (
          <p className="text-xs text-bb-ok bg-[#12221B] border border-[#214635] rounded px-2.5 py-1.5">
            Активна проекция референсов ({activeRefCount}/3 ракурса) в {activeRigMeta.shortLabel} пайплайн.
          </p>
        )}

        {!isRefine && (
          <label className="block space-y-1">
            <span className="text-xs text-bb-muted">Base Material Template</span>
            <select
              data-testid="select-propbr-palette"
              value={palette}
              onChange={(e) => onPaletteChange(e.target.value as ProPBRPalettePreset)}
              className="w-full h-8 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper focus:outline-none focus:border-bb-link"
            >
              {PALETTES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>
        )}

        <button
          type="button"
          data-testid="btn-run-propbr-bake"
          disabled={isBaking || !hasModel}
          onClick={onRunBake}
          className="w-full h-8 rounded bg-bb-link hover:bg-bb-hover text-[#0F1115] font-semibold text-xs flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
        >
          <Play className="w-3.5 h-3.5" />
          <span>
            {isBaking
              ? `Processing ${activeRigMeta.shortLabel}...`
              : isRefine
                ? `Run Albedo & UV Refinement (${activeRigMeta.shortLabel})`
                : `Run ${activeRigMeta.shortLabel} Multi-View Bake`}
          </span>
        </button>
      </section>

      {/* 2. Multi-Camera Array & Blind-Spot Hunter */}
      <section className="space-y-2.5 pt-3 border-t border-bb-line">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            3D-Scanner Camera Rig &amp; Quality
          </h3>
          <span className="text-xs font-mono text-bb-link">
            {activeRigMeta.countLabel}
            {flags.useActiveScanner ? ` + ≤${flags.activeScannerMaxCams}` : ''} cams
          </span>
        </div>

        <label className="block space-y-1">
          <span className="text-xs text-bb-muted">Projection Camera Rig</span>
          <select
            data-testid="select-propbr-rig"
            value={flags.cameraRig}
            onChange={(e) => {
              setSegmentFilter('ALL');
              onFlagsChange({ ...flags, cameraRig: e.target.value as ProPBRCameraRig });
            }}
            className="w-full h-8 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper focus:outline-none focus:border-bb-link"
          >
            {CAMERA_RIGS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
          {flags.cameraRig === 'capsule-macro-swarm' && (
            <p className="text-xs leading-snug text-[#7DA8D8]">
              Капсульный 3D-сканер снимает каждый сегмент модели отдельно в макрорежиме (Голова, Торс, Пояс/Юбка, Ноги/Обувь + Руки и слепые карманы).
            </p>
          )}
        </label>

        {/* Camera Capture Resolution Selector */}
        <div className="space-y-1">
          <div className="flex items-center justify-between text-xs">
            <span className="text-bb-muted">Camera Capture Resolution</span>
            <span className="font-mono text-bb-paper">{flags.cameraResolution ?? 512}×{flags.cameraResolution ?? 512}px</span>
          </div>
          <div
            data-testid="camera-resolution-selector"
            className="grid grid-cols-4 gap-1 p-0.5 rounded bg-bb-ground border border-bb-line"
          >
            {CAMERA_RESOLUTIONS.map((opt) => {
              const active = (flags.cameraResolution ?? 512) === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  data-testid={`btn-cam-res-${opt.value}`}
                  onClick={() => onFlagsChange({ ...flags, cameraResolution: opt.value })}
                  className={`h-6 rounded text-xs font-mono cursor-pointer transition-colors ${
                    active
                      ? 'bg-bb-link text-[#0F1115] font-semibold'
                      : 'text-bb-muted hover:text-white'
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
        </div>

        <label className="flex items-center justify-between text-xs text-bb-paper cursor-pointer">
          <span>Active Blind-Spot Hunter (360° + Under-Cut)</span>
          <input
            type="checkbox"
            checked={flags.useActiveScanner}
            onChange={() => toggleFlag('useActiveScanner')}
            className="accent-bb-link"
          />
        </label>

        {flags.useActiveScanner && (
          <div className="rounded bg-bb-ground border border-bb-line p-2 space-y-2">
            <div className="grid grid-cols-2 gap-2.5">
              <div className="space-y-0.5">
                <div className="flex justify-between text-xs">
                  <span className="text-bb-muted">Extra Blind Cams</span>
                  <span className="font-mono text-bb-paper">{flags.activeScannerMaxCams}</span>
                </div>
                <input
                  type="range"
                  data-testid="slider-extra-cams"
                  min={0}
                  max={12}
                  step={1}
                  value={flags.activeScannerMaxCams}
                  onChange={(e) =>
                    onFlagsChange({ ...flags, activeScannerMaxCams: Number(e.target.value) })
                  }
                  className="w-full"
                />
              </div>
              <div className="space-y-0.5">
                <div className="flex justify-between text-xs">
                  <span className="text-bb-muted">Sphere Scan Pts</span>
                  <span className="font-mono text-bb-paper">{flags.activeScannerCandidates}</span>
                </div>
                <input
                  type="range"
                  min={24}
                  max={96}
                  step={8}
                  value={flags.activeScannerCandidates}
                  onChange={(e) =>
                    onFlagsChange({ ...flags, activeScannerCandidates: Number(e.target.value) })
                  }
                  className="w-full"
                />
              </div>
            </div>
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Target Surface Coverage</span>
                <span className="font-mono text-bb-ok">
                  {Math.round(flags.activeScannerTargetCov * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={0.85}
                max={0.99}
                step={0.01}
                value={flags.activeScannerTargetCov}
                onChange={(e) =>
                  onFlagsChange({ ...flags, activeScannerTargetCov: parseFloat(e.target.value) })
                }
                className="w-full"
              />
            </div>
          </div>
        )}
      </section>

      {/* 3. Pipeline Stages (Mode-aware) */}
      <section className="space-y-2 pt-3 border-t border-bb-line">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
          {isRefine ? 'Albedo & UV Refinement Passes' : 'Multi-View Projection Stages'}
        </h3>

        {isRefine ? (
          <div className="space-y-2">
            <div className="space-y-1.5 text-xs text-bb-paper">
              {(
                [
                  ['useGhostCleanup', 'Ghost & Bleed-Through Cleanup (Z-Cliff)'],
                  ['useCreaseEdgeAlign', 'Crease & Hard-Edge Alignment'],
                  ['use3dSeamBridge', '3D UV Seam Bridge (Same-Part)'],
                  ['useBevelCleaner', 'Bevel & Rim Artifact Cleaner'],
                  ['useLabMaterialDelight', 'Chroma-Safe Local CIELAB De-Lighting'],
                  ['useMicroDetailSharpen', 'Micro-Detail Lab Unsharp Detail'],
                  ['useDualScaleNormal', 'Dual-Scale Tangent Normal Synthesis'],
                ] as [keyof ProPBRFlags, string][]
              ).map(([key, label]) => (
                <label key={key} className="flex items-center justify-between cursor-pointer">
                  <span>{label}</span>
                  <input
                    type="checkbox"
                    checked={Boolean(flags[key])}
                    onChange={() => toggleFlag(key)}
                    className="accent-bb-link"
                  />
                </label>
              ))}
            </div>

            <div className="grid grid-cols-2 gap-2.5 pt-1">
              <div className="space-y-1">
                <div className="flex justify-between text-xs">
                  <span className="text-bb-muted">Ghost Clean</span>
                  <span className="font-mono text-bb-paper">
                    {Math.round(flags.ghostCleanStrength * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  min={0.1}
                  max={1.0}
                  step={0.05}
                  value={flags.ghostCleanStrength}
                  onChange={(e) =>
                    onFlagsChange({ ...flags, ghostCleanStrength: parseFloat(e.target.value) })
                  }
                  className="w-full"
                />
              </div>
              <div className="space-y-1">
                <div className="flex justify-between text-xs">
                  <span className="text-bb-muted">Micro Sharpen</span>
                  <span className="font-mono text-bb-paper">
                    {Math.round(flags.detailSharpenAmount * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  min={0.0}
                  max={0.85}
                  step={0.05}
                  value={flags.detailSharpenAmount}
                  onChange={(e) =>
                    onFlagsChange({ ...flags, detailSharpenAmount: parseFloat(e.target.value) })
                  }
                  className="w-full"
                />
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="space-y-1.5 text-xs text-bb-paper">
              {(
                [
                  ['useLabHarmonize', 'CIELAB Cross-View Harmonization'],
                  ['useUraCull', 'MVPaint URA Z-Cliff & Oblique Cull'],
                  ['useMultiband', 'Edge-Aware Multi-Band LF/HF Blend'],
                  ['useGeodesicUvInpaint', 'Geodesic Curvature-Barrier UV Inpaint'],
                  ['use3dSeamBridge', 'TSMD / DirectUV 3D UV Seam Bridge'],
                  ['useBevelCleaner', 'Smooth-Strip Union-Find Bevel Cleaner'],
                  ['onlyUpwardRims', 'Bevel Cleaner: Upward Rims Only'],
                  ['useFlatNormalRimClean', 'Flat-Normal Rim Cleaning'],
                  ['useLabMaterialDelight', 'CIELAB Per-Material De-Lighting'],
                  ['useAoDelight', 'Soft 3D Mesh AO De-Lighting'],
                  ['useDualScaleNormal', 'Dual-Scale Tangent Normal Synthesis'],
                ] as [keyof ProPBRFlags, string][]
              ).map(([key, label]) => (
                <label key={key} className="flex items-center justify-between cursor-pointer">
                  <span>{label}</span>
                  <input
                    type="checkbox"
                    checked={Boolean(flags[key])}
                    onChange={() => toggleFlag(key)}
                    className="accent-bb-link"
                  />
                </label>
              ))}
            </div>

            <div className="grid grid-cols-2 gap-2.5 pt-1">
              <div className="space-y-1">
                <div className="flex justify-between text-xs">
                  <span className="text-bb-muted">URA Min Dot</span>
                  <span className="font-mono text-bb-paper">{flags.uraMinDot.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min={0.12}
                  max={0.6}
                  step={0.01}
                  value={flags.uraMinDot}
                  onChange={(e) =>
                    onFlagsChange({ ...flags, uraMinDot: parseFloat(e.target.value) })
                  }
                  className="w-full"
                />
              </div>
              <div className="space-y-1">
                <div className="flex justify-between text-xs">
                  <span className="text-bb-muted">Geodesic Iters</span>
                  <span className="font-mono text-bb-paper">{flags.geodesicIters}</span>
                </div>
                <input
                  type="range"
                  min={10}
                  max={80}
                  step={2}
                  value={flags.geodesicIters}
                  onChange={(e) =>
                    onFlagsChange({ ...flags, geodesicIters: Number(e.target.value) })
                  }
                  className="w-full"
                />
              </div>
            </div>
          </div>
        )}

        {/* Post-Processing Lightweight Bilateral Denoise Filter (applies before material stack) */}
        <div
          data-testid="bilateral-filter-section"
          className="mt-2.5 rounded bg-bb-ground border border-bb-line p-2.5 space-y-2"
        >
          <label className="flex items-center justify-between text-xs text-bb-paper cursor-pointer">
            <span className="font-medium">Bilateral Post-Process Denoise</span>
            <input
              type="checkbox"
              data-testid="toggle-bilateral-filter"
              checked={Boolean(flags.useBilateralPostFilter)}
              onChange={() => toggleFlag('useBilateralPostFilter')}
              className="accent-bb-link"
            />
          </label>
          <p className="text-xs leading-snug text-bb-muted">
            Лёгкий edge-preserving биlateral-фильтр убирает шум запекания до применения в стек материалов, сохраняя чёткие кромки и границы UV-островов.
          </p>
          {flags.useBilateralPostFilter && (
            <div className="space-y-2 pt-0.5">
              <div className="grid grid-cols-2 gap-1">
                {([
                  [1, '3×3 Lightweight'],
                  [2, '5×5 Smooth'],
                ] as [1 | 2, string][]).map(([rad, lbl]) => (
                  <button
                    key={rad}
                    type="button"
                    data-testid={`btn-bilateral-r${rad}`}
                    onClick={() => onFlagsChange({ ...flags, bilateralRadius: rad })}
                    className={`h-6 rounded text-xs font-mono cursor-pointer transition-colors border ${
                      (flags.bilateralRadius ?? 1) === rad
                        ? 'bg-bb-field border-bb-link text-white'
                        : 'bg-bb-panel border-bb-line text-bb-muted hover:text-white'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div className="space-y-0.5">
                  <div className="flex justify-between text-xs">
                    <span className="text-bb-muted">Edge σ_r</span>
                    <span className="font-mono text-bb-paper">
                      {flags.bilateralSigmaColor ?? 18}
                    </span>
                  </div>
                  <input
                    type="range"
                    data-testid="slider-bilateral-sigma-color"
                    min={6}
                    max={48}
                    step={2}
                    value={flags.bilateralSigmaColor ?? 18}
                    onChange={(e) =>
                      onFlagsChange({ ...flags, bilateralSigmaColor: Number(e.target.value) })
                    }
                    className="w-full"
                  />
                </div>
                <div className="space-y-0.5">
                  <div className="flex justify-between text-xs">
                    <span className="text-bb-muted">Spatial σ_s</span>
                    <span className="font-mono text-bb-paper">
                      {(flags.bilateralSigmaSpace ?? 1.4).toFixed(1)}
                    </span>
                  </div>
                  <input
                    type="range"
                    data-testid="slider-bilateral-sigma-space"
                    min={0.6}
                    max={3.0}
                    step={0.1}
                    value={flags.bilateralSigmaSpace ?? 1.4}
                    onChange={(e) =>
                      onFlagsChange({ ...flags, bilateralSigmaSpace: parseFloat(e.target.value) })
                    }
                    className="w-full"
                  />
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Curvature-Aware Masking for Interactive 3D / 2D Paint Brushes */}
        <div
          data-testid="curvature-masking-section"
          className="mt-2.5 rounded bg-bb-ground border border-bb-line p-2.5 space-y-2"
        >
          <div className="flex items-center justify-between gap-2">
            <label className="flex-1 flex items-center justify-between text-xs text-bb-paper cursor-pointer">
              <span className="font-medium">Curvature-Aware Masking</span>
              <input
                type="checkbox"
                data-testid="toggle-curvature-masking"
                checked={Boolean(flags.useCurvatureAwareBrushMask)}
                onChange={() => toggleFlag('useCurvatureAwareBrushMask')}
                className="accent-bb-link"
              />
            </label>
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-bb-muted">Pre-baked Curvature Brush Guard</span>
            <span
              data-testid="curvature-masking-status"
              className={`font-mono px-1.5 py-0.5 rounded ${
                flags.useCurvatureAwareBrushMask
                  ? hasCurvatureMap
                    ? 'bg-[#12261D] text-bb-ok'
                    : 'bg-[#261E10] text-bb-link'
                  : 'bg-bb-panel text-bb-muted'
              }`}
            >
              {flags.useCurvatureAwareBrushMask
                ? hasCurvatureMap
                  ? 'ACTIVE · Curv Map Ready'
                  : 'ON · Bake/Load Mesh'
                : 'OFF'}
            </span>
          </div>
          <p className="text-xs leading-snug text-bb-muted">
            Динамически фильтрует кисти рисования (3D и 2D UV) по запечённой карте кривизны и нормалей — автоматически блокирует затекание краски через жёсткие рёбра и острые складки геометрии.
          </p>
          {flags.useCurvatureAwareBrushMask && (
            <div className="space-y-2.5 pt-0.5">
              <div className="grid grid-cols-2 gap-2.5">
                <div className="space-y-0.5">
                  <div className="flex justify-between text-xs">
                    <span className="text-bb-muted">Edge Sensitivity</span>
                    <span className="font-mono text-bb-paper">
                      {Math.round((flags.curvatureMaskSensitivity ?? 0.55) * 100)}%
                    </span>
                  </div>
                  <input
                    type="range"
                    data-testid="slider-curv-mask-sensitivity"
                    min={0.1}
                    max={1.0}
                    step={0.05}
                    value={flags.curvatureMaskSensitivity ?? 0.55}
                    onChange={(e) =>
                      onFlagsChange({
                        ...flags,
                        curvatureMaskSensitivity: parseFloat(e.target.value),
                      })
                    }
                    className="w-full"
                  />
                </div>
                <div className="space-y-0.5">
                  <div className="flex justify-between text-xs">
                    <span className="text-bb-muted">Fold Barrier</span>
                    <span className="font-mono text-bb-paper">
                      {(flags.curvatureMaskHardness ?? 3.2).toFixed(1)}
                    </span>
                  </div>
                  <input
                    type="range"
                    data-testid="slider-curv-mask-hardness"
                    min={1.0}
                    max={6.0}
                    step={0.2}
                    value={flags.curvatureMaskHardness ?? 3.2}
                    onChange={(e) =>
                      onFlagsChange({
                        ...flags,
                        curvatureMaskHardness: parseFloat(e.target.value),
                      })
                    }
                    className="w-full"
                  />
                </div>
              </div>

              {/* Texture Channel Exclusion Sub-Section */}
              {(() => {
                const channels = flags.curvatureMaskChannels ?? {
                  albedo: true,
                  roughness: true,
                  metallic: true,
                  normal: true,
                };
                const channelEntries: [CurvatureMaskChannel, string][] = [
                  ['albedo', 'Albedo'],
                  ['roughness', 'Roughness'],
                  ['metallic', 'Metallic'],
                  ['normal', 'Normal'],
                ];
                const maskedCount = channelEntries.filter(([k]) => channels[k]).length;
                const excludedCount = channelEntries.length - maskedCount;

                return (
                  <div
                    data-testid="curvature-channel-exclusion-section"
                    className="pt-2 border-t border-bb-line space-y-2"
                  >
                    <label className="flex items-center justify-between text-xs text-bb-paper cursor-pointer">
                      <span className="font-medium">Texture Channel Exclusion</span>
                      <input
                        type="checkbox"
                        data-testid="toggle-curvature-channel-exclusion"
                        checked={Boolean(flags.useCurvatureChannelExclusion)}
                        onChange={() =>
                          onFlagsChange({
                            ...flags,
                            useCurvatureChannelExclusion: !flags.useCurvatureChannelExclusion,
                            curvatureMaskChannels: channels,
                          })
                        }
                        className="accent-bb-link"
                      />
                    </label>

                    {flags.useCurvatureChannelExclusion && (
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-bb-muted">Curvature Mask Target Channels</span>
                          <span
                            data-testid="curvature-channel-summary"
                            className="font-mono text-bb-link"
                          >
                            {maskedCount}/4 Masked
                            {excludedCount > 0 ? ` · ${excludedCount} Excluded` : ''}
                          </span>
                        </div>
                        <div
                          data-testid="curvature-channel-grid"
                          className="grid grid-cols-2 gap-1.5"
                        >
                          {channelEntries.map(([chKey, chLabel]) => {
                            const isMasked = Boolean(channels[chKey]);
                            return (
                              <button
                                key={chKey}
                                type="button"
                                aria-pressed={isMasked}
                                data-testid={`btn-curv-channel-${chKey}`}
                                onClick={() =>
                                  onFlagsChange({
                                    ...flags,
                                    curvatureMaskChannels: {
                                      ...channels,
                                      [chKey]: !isMasked,
                                    },
                                  })
                                }
                                className={`px-2 py-1 rounded border text-xs flex items-center justify-between cursor-pointer transition-colors ${
                                  isMasked
                                    ? 'bg-[#15241D] border-[#285E45] text-[#7BE0AC]'
                                    : 'bg-bb-panel border-bb-line text-bb-muted'
                                }`}
                              >
                                <span className="font-medium">{chLabel}</span>
                                <span
                                  className={`font-mono text-xs uppercase ${
                                    isMasked ? 'text-[#4BE09B]' : 'text-bb-link'
                                  }`}
                                >
                                  {isMasked ? 'Masked' : 'Excluded'}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                        <p className="text-xs leading-snug text-bb-muted">
                          Каналы в статусе <span className="text-bb-link">Excluded</span> рисуются свободно без остановки на жёстких рёбрах (например, цвет Albedo держит кромку, а Roughness ложится плавно).
                        </p>
                      </div>
                    )}
                  </div>
                );
              })()}
            </div>
          )}
        </div>
      </section>

      {/* 4. Orthogonal Planar Decal */}
      <section className="space-y-2 pt-3 border-t border-bb-line">
        <label className="flex items-center justify-between cursor-pointer">
          <span className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            Orthogonal Planar Decal
          </span>
          <input
            type="checkbox"
            checked={decal.enabled}
            onChange={(e) => onDecalChange({ ...decal, enabled: e.target.checked })}
            className="accent-bb-link"
          />
        </label>

        {decal.enabled && (
          <div className="grid grid-cols-2 gap-2">
            <input
              type="text"
              maxLength={12}
              value={decal.text}
              onChange={(e) => onDecalChange({ ...decal, text: e.target.value })}
              placeholder="Decal text"
              className="h-7 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
            />
            <select
              value={decal.viewAxis}
              onChange={(e) =>
                onDecalChange({
                  ...decal,
                  viewAxis: e.target.value as ProPBRDecalConfig['viewAxis'],
                })
              }
              className="h-7 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
            >
              <option value="outer">Outer +X</option>
              <option value="front">Front +Z</option>
              <option value="top">Top +Y</option>
              <option value="back">Back -Z</option>
            </select>
            <label className="flex items-center justify-between bg-bb-ground border border-bb-line rounded px-2 h-7 text-xs text-bb-muted">
              <span>Accent</span>
              <input
                type="color"
                value={decal.accentColor}
                onChange={(e) => onDecalChange({ ...decal, accentColor: e.target.value })}
                className="w-5 h-5 bg-transparent border-0 cursor-pointer"
              />
            </label>
            <div className="flex items-center gap-1.5 px-1">
              <span className="text-xs text-bb-muted">Scale</span>
              <input
                type="range"
                min={0.2}
                max={0.75}
                step={0.02}
                value={decal.scale}
                onChange={(e) =>
                  onDecalChange({ ...decal, scale: parseFloat(e.target.value) })
                }
                className="w-full"
              />
            </div>
          </div>
        )}
      </section>

      {/* 5. Bake Diagnostics, Blind Zones & Zoomable Multi-View Strip */}
      {bakeReport && (
        <section
          data-testid="propbr-bake-report"
          className="space-y-2.5 pt-3 border-t border-bb-line"
        >
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
              Bake Telemetry &amp; NI-Tex UQ
            </h3>
            <span className="text-xs font-mono px-1.5 py-0.5 rounded bg-bb-field text-bb-paper">
              {bakeReport.pipelineMode === 'refine-existing' ? 'REFINE' : 'MULTI-VIEW'}
            </span>
          </div>

          <div className="rounded bg-bb-ground border border-bb-line p-2.5 grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-bb-muted">Coverage</span>
              <span className="font-mono text-bb-ok">{bakeReport.uraCoveragePct}%</span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Unpainted</span>
              <span
                className={`font-mono ${
                  bakeReport.unpaintedPct > 5 ? 'text-bb-link' : 'text-bb-ok'
                }`}
              >
                {bakeReport.unpaintedPct}%
              </span>
            </div>
            {bakeReport.pipelineMode === 'refine-existing' ? (
              <>
                <div className="flex justify-between">
                  <span className="text-bb-muted">Ghost Fixed</span>
                  <span className="font-mono text-bb-paper">
                    {bakeReport.ghostCleanedTexels.toLocaleString()} px
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-bb-muted">Crease Align</span>
                  <span className="font-mono text-bb-paper">
                    {bakeReport.creaseAlignedTexels.toLocaleString()} px
                  </span>
                </div>
              </>
            ) : (
              <>
                <div className="flex justify-between">
                  <span className="text-bb-muted">Geo Filled</span>
                  <span className="font-mono text-bb-paper">
                    {bakeReport.geodesicFilledTexels.toLocaleString()} px
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-bb-muted">Bevel/Rim</span>
                  <span className="font-mono text-bb-paper">
                    {bakeReport.bevelStripsFound} ({bakeReport.bevelCleanedPx}px)
                  </span>
                </div>
              </>
            )}
            <div className="flex justify-between">
              <span className="text-bb-muted">Seam Jump</span>
              <span className="font-mono text-bb-ok">
                {bakeReport.seamRgbJumpBefore} → {bakeReport.seamRgbJumpAfter}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Mean UQ</span>
              <span className="font-mono text-bb-paper">{bakeReport.meanUncertainty}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Bilateral</span>
              <span data-testid="telemetry-bilateral" className="font-mono text-[#4BE09B]">
                -{bakeReport.bilateralNoiseReductionPct}% noise
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Cam Res / Pad</span>
              <span className="font-mono text-bb-paper">
                {bakeReport.cameraResolution}px · {bakeReport.uvPaddingPx}px
              </span>
            </div>
          </div>

          {/* Active Blind-Spot Scanner Log */}
          {bakeReport.activeScannerLog.length > 0 && (
            <div className="rounded bg-bb-panel border border-bb-line p-2.5 space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-bb-paper flex items-center gap-1.5">
                  <Radar className="w-3.5 h-3.5 text-bb-link" />
                  Active Blind-Spot Hunter Log
                </span>
                <span className="font-mono text-bb-ok">
                  {bakeReport.activeScannerLog[bakeReport.activeScannerLog.length - 1].coveragePct}% cov
                </span>
              </div>
              <div className="space-y-1 max-h-36 overflow-y-auto pr-0.5">
                {bakeReport.activeScannerLog.map((s) => (
                  <div
                    key={s.step}
                    className="flex items-center justify-between gap-2 text-xs py-0.5 border-t border-bb-line first:border-t-0"
                  >
                    <div className="min-w-0 truncate">
                      <span className="text-bb-paper font-medium">{s.label}</span>
                      {s.direction && (
                        <span className="ml-1.5 font-mono text-bb-muted">
                          [{s.direction.join(', ')}]
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className="font-mono text-bb-muted">
                        {s.step === 0 ? `${s.coveragePct}%` : `+${s.addedPct}% → ${s.coveragePct}%`}
                      </span>
                      {s.direction && (
                        <button
                          type="button"
                          onClick={() => onFocusNextCamera(s.direction!)}
                          className="px-1.5 py-0.5 rounded bg-bb-field hover:bg-[#2C364A] text-bb-link cursor-pointer"
                        >
                          Aim
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Top Remaining Unpainted / Blind-Spot Pockets */}
          {bakeReport.blindZones.length > 0 && (
            <div
              data-testid="blind-zones-card"
              className="rounded bg-bb-panel border border-bb-line p-2.5 space-y-1.5"
            >
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-bb-paper">
                  Непрокрашенные / сложные зоны ({bakeReport.blindZones.length})
                </span>
                <span className="font-mono text-bb-link">
                  {bakeReport.blindZones[0].badPct}% high-UQ
                </span>
              </div>
              <div className="space-y-1">
                {bakeReport.blindZones.map((zone, idx) => (
                  <div
                    key={`${zone.label}-${idx}`}
                    className="flex items-center justify-between gap-2 text-xs py-1 border-t border-bb-line first:border-t-0"
                  >
                    <div className="min-w-0">
                      <div className="text-bb-paper font-medium truncate">{zone.label}</div>
                      <div className="font-mono text-bb-muted">
                        [{zone.direction.join(', ')}] · +{zone.wouldCoverPct}% gain
                      </div>
                    </div>
                    <button
                      type="button"
                      data-testid={idx === 0 ? 'btn-focus-next-camera' : `btn-focus-blind-${idx}`}
                      onClick={() => onFocusNextCamera(zone.direction)}
                      className="px-2 py-1 rounded bg-bb-field hover:bg-[#2E384C] border border-[#39455B] text-xs text-bb-paper flex items-center gap-1 shrink-0 cursor-pointer"
                    >
                      <Crosshair className="w-3 h-3 text-bb-link" />
                      <span>Aim</span>
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Clickable Multi-View Macro Camera Frames (opens zoomable Lightbox) */}
          {bakeReport.views.length > 0 && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="text-bb-muted">
                  {bakeReport.views.length} Camera Frames ({bakeReport.cameraResolution}px)
                </span>
                <span className="text-xs text-bb-muted">Клик → 1×–5× Zoom</span>
              </div>

              {availableSegments.length > 1 && (
                <div
                  data-testid="camera-segment-filters"
                  className="flex flex-wrap gap-1 pb-0.5"
                >
                  <button
                    type="button"
                    onClick={() => setSegmentFilter('ALL')}
                    className={`px-1.5 py-0.5 rounded text-xs font-medium cursor-pointer transition-colors ${
                      segmentFilter === 'ALL'
                        ? 'bg-bb-link text-[#0F1115] font-semibold'
                        : 'bg-bb-panel border border-bb-line text-bb-muted hover:text-white'
                    }`}
                  >
                    All ({bakeReport.views.length})
                  </button>
                  {availableSegments.map((seg) => (
                    <button
                      key={seg}
                      type="button"
                      onClick={() => setSegmentFilter(seg)}
                      className={`px-1.5 py-0.5 rounded text-xs font-medium cursor-pointer transition-colors ${
                        segmentFilter === seg
                          ? 'bg-bb-link text-[#0F1115] font-semibold'
                          : 'bg-bb-panel border border-bb-line text-bb-muted hover:text-white'
                      }`}
                    >
                      {seg}
                    </button>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-3 gap-1.5 max-h-72 overflow-y-auto pr-0.5">
                {filteredThumbEntries.map(({ v, idx }) => (
                  <button
                    key={`${v.name}-${idx}`}
                    type="button"
                    data-testid={`camera-thumb-${idx}`}
                    aria-label={`Inspect camera ${v.label}`}
                    onClick={() => setModalViewIdx(idx)}
                    className={`group relative rounded bg-bb-ground border p-1 space-y-0.5 text-left transition-colors cursor-pointer ${
                      v.isBlindSpotCam
                        ? 'border-[#54401B] hover:border-bb-link'
                        : 'border-bb-line hover:border-bb-link'
                    }`}
                  >
                    <div className="relative overflow-hidden rounded-xs">
                      {v.paintedDataUrl && (
                        <img
                          src={v.paintedDataUrl}
                          alt={`${v.label} painted`}
                          className="w-full aspect-square object-cover"
                        />
                      )}
                      <div className="absolute inset-0 bg-black/0 group-hover:bg-black/45 transition-colors flex items-center justify-center">
                        <ZoomIn className="w-4 h-4 text-white opacity-0 group-hover:opacity-100 transition-opacity" />
                      </div>
                      {v.isBlindSpotCam ? (
                        <span className="absolute top-0.5 right-0.5 px-1 rounded bg-bb-link text-[#0F1115] text-xs font-bold">
                          BLIND
                        </span>
                      ) : (v.macroZoom ?? 1) > 1.25 ? (
                        <span className="absolute top-0.5 right-0.5 px-1 rounded bg-black/75 border border-[#2F5B48] text-[#56E3A0] text-xs font-mono">
                          {v.macroZoom}×
                        </span>
                      ) : null}
                    </div>
                    <div className="text-xs text-center text-[#B3BDD0] truncate">{v.label}</div>
                    <div className="text-xs font-mono text-center text-bb-muted">
                      {v.validPct}% · ΔL {v.dL >= 0 ? '+' : ''}
                      {v.dL}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {modalViewIdx !== null && bakeReport && bakeReport.views.length > 0 && (
        <CameraFrameModal
          views={bakeReport.views}
          initialIndex={modalViewIdx}
          onClose={() => setModalViewIdx(null)}
          onAimCamera={onFocusNextCamera}
        />
      )}
    </div>
  );
}
