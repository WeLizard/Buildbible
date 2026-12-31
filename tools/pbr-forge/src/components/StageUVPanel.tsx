import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Crosshair,
  Eye,
  Layers,
  RefreshCw,
  Upload,
  XCircle,
} from 'lucide-react';
import { useRef } from 'react';
import type {
  MeshBundle,
  ReferenceBackdropConfig,
  ReferenceImageItem,
  ReferenceViewSlot,
  SurfaceAnomalyFilter,
  SurfaceAnomalyReport,
  UVUnwrapMethod,
  UVUnwrapSettings,
  UVValidationReport,
} from '../types/studio';
import { ReferenceViewsSection } from './ReferenceViewsSection';

interface StageUVPanelProps {
  bundle: MeshBundle | null;
  activeMaterialSlotId: string | null;
  viewportRes: 1024 | 2048 | 4096;
  uvSettings: UVUnwrapSettings;
  validation: UVValidationReport | null;
  uploadError: string | null;
  isBusy: boolean;
  references: Partial<Record<ReferenceViewSlot, ReferenceImageItem>>;
  referenceBackdrop: ReferenceBackdropConfig;
  onUploadModelFile: (file: File) => void;
  onSelectMaterialSlot: (slotId: string | null) => void;
  onViewportResChange: (res: 1024 | 2048 | 4096) => void;
  onRestoreEmbeddedTextures: () => void;
  onUvSettingsChange: (next: UVUnwrapSettings) => void;
  onRunUnwrap: () => void;
  onRestoreOriginalUvs: () => void;
  onUploadReference: (slot: ReferenceViewSlot, file: File) => void;
  onRemoveReference: (slot: ReferenceViewSlot) => void;
  onReferenceBackdropChange: (next: ReferenceBackdropConfig) => void;
  anomalyReport: SurfaceAnomalyReport | null;
  anomalyStretchThreshold: number;
  anomalyFilter: SurfaceAnomalyFilter;
  isAnomalyHighlighted: boolean;
  isScanningAnomalies: boolean;
  onRunAnomalyScan: () => void;
  onToggleAnomalyHighlight: () => void;
  onAnomalyStretchThresholdChange: (val: number) => void;
  onAnomalyFilterChange: (next: SurfaceAnomalyFilter) => void;
  onFocusAnomalyHotspot: (
    dir: [number, number, number],
    target: [number, number, number],
    span: number,
  ) => void;
}

const UNWRAP_METHODS: { value: UVUnwrapMethod; label: string; hint: string }[] = [
  { value: 'canonical', label: 'Canonical UVs (Preserve / Restore GLB)', hint: 'Сохраняет или восстанавливает оригинальную UV-развёртку и геометрию GLB без потерь' },
  { value: 'smart-angle', label: 'Smart Angle Charts + Pack', hint: 'Чистое разбиение по двугранному углу с разрезом швов (без растяжек через атлас)' },
  { value: 'box-triplanar', label: 'Triplanar Box Projection', hint: '6-осевая проекция с разрезом швов для твёрдотельных деталей' },
  { value: 'cylindrical-organic', label: 'Cylindrical Organic Unwrap', hint: 'Цилиндрическая развёртка для органических форм' },
  { value: 'pack-only', label: 'Pack-Only Existing Islands', hint: 'Переупаковка текущих UV-островов с отступами' },
];

export function StageUVPanel({
  bundle,
  activeMaterialSlotId,
  viewportRes,
  uvSettings,
  validation,
  uploadError,
  isBusy,
  references,
  referenceBackdrop,
  onUploadModelFile,
  onSelectMaterialSlot,
  onViewportResChange,
  onRestoreEmbeddedTextures,
  onUvSettingsChange,
  onRunUnwrap,
  onRestoreOriginalUvs,
  onUploadReference,
  onRemoveReference,
  onReferenceBackdropChange,
  anomalyReport,
  anomalyStretchThreshold,
  anomalyFilter,
  isAnomalyHighlighted,
  isScanningAnomalies,
  onRunAnomalyScan,
  onToggleAnomalyHighlight,
  onAnomalyStretchThresholdChange,
  onAnomalyFilterChange,
  onFocusAnomalyHotspot,
}: StageUVPanelProps) {
  const fileRef = useRef<HTMLInputElement | null>(null);

  const StatusIcon =
    validation?.status === 'pass'
      ? CheckCircle2
      : validation?.status === 'warn'
        ? AlertTriangle
        : XCircle;
  const statusColor =
    validation?.status === 'pass'
      ? 'text-bb-ok'
      : validation?.status === 'warn'
        ? 'text-bb-link'
        : 'text-[#EB5757]';

  return (
    <div className="space-y-4">
      {/* 1. 3D Asset Upload & Embedded GLB Inspection */}
      <section hidden={!bundle && !uploadError} className="space-y-2.5">
        <div className="flex items-center justify-between">
          {bundle && (
            <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
              Модель
            </h2>
          )}
          {bundle && (
            <span className="text-xs font-mono text-bb-muted">
              Частей {bundle.parts.length} · треугольников {bundle.totalTriangles.toLocaleString('ru-RU')}
            </span>
          )}
        </div>

        <input
          ref={fileRef}
          type="file"
          accept=".glb,.gltf,.obj"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onUploadModelFile(f);
            e.target.value = '';
          }}
        />

        {bundle && (
          <button
            type="button"
            data-testid="btn-upload-model"
            onClick={() => fileRef.current?.click()}
            className="w-full py-2.5 px-3 rounded border border-dashed border-[#3E495F] hover:border-bb-link bg-bb-ground text-xs text-bb-paper hover:text-white flex items-center justify-center gap-2 transition-colors cursor-pointer"
          >
            <Upload className="w-4 h-4 text-bb-link" />
            <span className="font-medium">
              Заменить GLB / glTF / OBJ
            </span>
          </button>
        )}

        {bundle && (
          <div
            data-testid="loaded-model-summary"
            className="rounded bg-bb-ground border border-bb-line p-2.5 space-y-2"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-bb-paper truncate" title={bundle.name}>
                {bundle.name}
              </span>
              <span className="text-xs font-mono text-bb-muted shrink-0">
                Вершин {bundle.totalVertices.toLocaleString('ru-RU')}
              </span>
            </div>

            <div className="flex items-center justify-between text-xs">
              <span className="text-bb-muted">Координаты UV</span>
              <span className={`font-mono ${bundle.hasEmbeddedUvs ? 'text-bb-ok' : 'text-bb-link'}`}>
                {bundle.hasEmbeddedUvs ? 'UV из модели' : 'Авторазвёртка'}
              </span>
            </div>

            {bundle.materialSlots && bundle.materialSlots.length > 1 && (
              <div className="pt-1.5 border-t border-bb-line space-y-1">
                <span className="text-xs text-bb-muted">
                  Active Material Slot ({bundle.materialSlots.length} atlases)
                </span>
                <select
                  data-testid="select-material-slot"
                  value={activeMaterialSlotId ?? '__all__'}
                  onChange={(e) =>
                    onSelectMaterialSlot(e.target.value === '__all__' ? null : e.target.value)
                  }
                  className="w-full h-7 px-2 rounded bg-bb-panel border border-bb-line text-xs text-bb-paper focus:outline-none focus:border-bb-link"
                >
                  {bundle.materialSlots.map((slot) => (
                    <option key={slot.id} value={slot.id}>
                      {slot.name} ({slot.partIndices.length}{' '}
                      {slot.partIndices.length === 1 ? 'part' : 'parts'}
                      {slot.embeddedTextures
                        ? ` · ${slot.embeddedTextures.extractedChannels.join('/')}`
                        : ''}
                      )
                    </option>
                  ))}
                  <option value="__all__">All Parts (Unified Studio Atlas)</option>
                </select>
              </div>
            )}

            {(() => {
              const activeSlot = bundle.materialSlots?.find((s) => s.id === activeMaterialSlotId);
              const emb = activeSlot?.embeddedTextures ?? bundle.embeddedTextures;
              if (emb && emb.extractedChannels.length > 0) {
                return (
                  <div className="pt-1.5 border-t border-bb-line space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-bb-muted flex items-center gap-1">
                        <Layers className="w-3 h-3 text-bb-link" />
                        Текстуры
                        {emb.nativeResolution && (
                          <span
                            data-testid="native-texture-res"
                            className="ml-1 px-1.5 py-0.2 rounded bg-[#142921] border border-[#245943] text-xs font-mono text-bb-ok"
                          >
                            {emb.nativeResolution}px
                          </span>
                        )}
                      </span>
                      <button
                        type="button"
                        onClick={onRestoreEmbeddedTextures}
                        className="text-xs text-bb-link hover:underline cursor-pointer"
                      >
                        Вернуть слой
                      </button>
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {emb.extractedChannels.map((ch) => (
                        <span
                          key={ch}
                          className="px-1.5 py-0.5 rounded bg-bb-field border border-bb-line text-xs font-mono text-bb-paper"
                        >
                          {ch}
                        </span>
                      ))}
                    </div>
                  </div>
                );
              }
              return (
                <div className="flex items-center justify-between text-xs pt-1 border-t border-bb-line">
                  <span className="text-bb-muted">Текстуры</span>
                  <span className="font-mono text-bb-muted">Нет в слоте</span>
                </div>
              );
            })()}

            <div className="pt-1.5 border-t border-bb-line flex items-center justify-between gap-2">
              <span className="text-xs text-bb-muted">Разрешение</span>
              <div
                data-testid="viewport-res-selector"
                className="flex items-center rounded bg-bb-panel border border-bb-line p-0.5 gap-0.5"
              >
                {([1024, 2048, 4096] as const).map((res) => {
                  const active = viewportRes === res;
                  return (
                    <button
                      key={res}
                      type="button"
                      data-testid={`btn-viewport-res-${res}`}
                      onClick={() => onViewportResChange(res)}
                      className={`px-1.5 py-0.5 rounded text-xs font-mono cursor-pointer transition-colors ${
                        active
                          ? 'bg-bb-link text-[#0F1115] font-semibold'
                          : 'text-bb-muted hover:text-white'
                      }`}
                    >
                      {res === 1024 ? '1K' : res === 2048 ? '2K' : '4K'}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {uploadError && (
          <p className="text-xs text-[#F27474] bg-[#2A161A] border border-[#52242C] rounded px-2.5 py-1.5">
            {uploadError}
          </p>
        )}
      </section>

      {/* 2. 3-View Reference Images (Viewport Backdrop + ProPBR + Neural Model) */}
      <ReferenceViewsSection
        references={references}
        backdrop={referenceBackdrop}
        onUploadReference={onUploadReference}
        onRemoveReference={onRemoveReference}
        onBackdropChange={onReferenceBackdropChange}
      />

      {/* 3. Local Развёртка UV */}
      {bundle && (
        <section className="space-y-2.5 pt-3 border-t border-bb-line">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            Развёртка UV
          </h2>

          <label className="block space-y-1">
            <span className="text-xs text-bb-muted">Метод развёртки</span>
            <select
              data-testid="select-uv-method"
              value={uvSettings.method}
              onChange={(e) =>
                onUvSettingsChange({ ...uvSettings, method: e.target.value as UVUnwrapMethod })
              }
              className="w-full h-8 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper focus:outline-none focus:border-bb-link"
            >
              {UNWRAP_METHODS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
            <p className="text-xs text-bb-muted">
              {UNWRAP_METHODS.find((m) => m.value === uvSettings.method)?.hint}
            </p>
          </label>

          {uvSettings.method === 'smart-angle' && (
            <div className="space-y-1">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Dihedral Angle Limit</span>
                <span className="font-mono text-bb-paper">{uvSettings.angleLimitDeg}°</span>
              </div>
              <input
                type="range"
                min={20}
                max={85}
                step={1}
                value={uvSettings.angleLimitDeg}
                onChange={(e) =>
                  onUvSettingsChange({ ...uvSettings, angleLimitDeg: Number(e.target.value) })
                }
                className="w-full"
              />
            </div>
          )}

          <div
            data-testid="uv-island-padding-control"
            className="rounded bg-bb-ground border border-bb-line p-2.5 space-y-2"
          >
            <div className="flex items-center justify-between text-xs">
              <span className="text-bb-paper font-medium">
                UV Island Padding (Mipmap Guard)
              </span>
              <span data-testid="uv-padding-value" className="font-mono text-bb-link font-semibold">
                {uvSettings.islandPaddingPx ?? uvSettings.islandMarginPx} px
              </span>
            </div>
            <input
              type="range"
              data-testid="slider-uv-island-padding"
              min={0}
              max={64}
              step={1}
              value={uvSettings.islandPaddingPx ?? uvSettings.islandMarginPx}
              onChange={(e) => {
                const px = Number(e.target.value);
                onUvSettingsChange({
                  ...uvSettings,
                  islandPaddingPx: px,
                  islandMarginPx: px,
                  paddingAtlasRes: uvSettings.paddingAtlasRes ?? viewportRes,
                });
              }}
              className="w-full"
            />
            <div className="flex items-center justify-between gap-1">
              <div className="flex items-center gap-1">
                {([4, 8, 16, 32] as const).map((presetPx) => {
                  const active = (uvSettings.islandPaddingPx ?? uvSettings.islandMarginPx) === presetPx;
                  return (
                    <button
                      key={presetPx}
                      type="button"
                      data-testid={`btn-uv-pad-${presetPx}`}
                      onClick={() =>
                        onUvSettingsChange({
                          ...uvSettings,
                          islandPaddingPx: presetPx,
                          islandMarginPx: presetPx,
                          paddingAtlasRes: uvSettings.paddingAtlasRes ?? viewportRes,
                        })
                      }
                      className={`px-1.5 py-0.5 rounded text-xs font-mono cursor-pointer transition-colors ${
                        active
                          ? 'bg-bb-link text-[#0F1115] font-semibold'
                          : 'bg-bb-panel border border-bb-line text-bb-muted hover:text-white'
                      }`}
                    >
                      {presetPx}px
                    </button>
                  );
                })}
              </div>
              <span className="text-xs font-mono text-bb-muted">
                @{uvSettings.paddingAtlasRes ?? 1024}px atlas
              </span>
            </div>
            <p className="text-xs leading-snug text-bb-muted">
              Автоматически раздвигает UV-острова на заданное число пикселей и синхронизирует UV-дилатацию в ProPBR, исключая кровотечение текстур (bleeding) в мипмапах.
            </p>
          </div>

          <div className="space-y-1.5 pt-0.5">
            <label className="flex items-center justify-between text-xs text-bb-paper cursor-pointer">
              <span>Lock Upright Orientation</span>
              <input
                type="checkbox"
                checked={uvSettings.lockOrientation}
                onChange={(e) =>
                  onUvSettingsChange({ ...uvSettings, lockOrientation: e.target.checked })
                }
                className="accent-bb-link"
              />
            </label>
            <label className="flex items-center justify-between text-xs text-bb-paper cursor-pointer">
              <span>Normalize Texel Density</span>
              <input
                type="checkbox"
                checked={uvSettings.normalizeTexelDensity}
                onChange={(e) =>
                  onUvSettingsChange({ ...uvSettings, normalizeTexelDensity: e.target.checked })
                }
                className="accent-bb-link"
              />
            </label>
          </div>

          {bundle.hasEmbeddedUvs && (
            <div className="rounded bg-[#11201A] border border-[#214536] px-2.5 py-1.5 text-xs text-[#7BE0AC] leading-snug">
              У модели есть встроенная UV-развёртка GLB. При переразвёртке оригинал сохраняется в снимке — его всегда можно вернуть в 1 клик.
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <button
              type="button"
              data-testid="btn-run-uv-unwrap"
              disabled={isBusy}
              onClick={onRunUnwrap}
              className="w-full h-8 rounded bg-bb-link hover:bg-bb-hover text-[#0F1115] font-semibold text-xs flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isBusy ? 'animate-spin' : ''}`} />
              <span>Run UV Unwrap &amp; Validate</span>
            </button>

            {(bundle.originalPartsSnapshot || (bundle.hasEmbeddedUvs && uvSettings.method !== 'canonical')) && (
              <button
                type="button"
                data-testid="btn-restore-original-uvs"
                disabled={isBusy}
                onClick={onRestoreOriginalUvs}
                className="w-full h-7 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-xs font-medium text-bb-paper flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
              >
                <span>Restore Original GLB UVs</span>
              </button>
            )}
          </div>
        </section>
      )}

      {/* 4. UV Validation Quality Gate Report */}
      {bundle && validation && (
        <section
          data-testid="uv-validation-report"
          className="space-y-2 pt-3 border-t border-bb-line"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
              UV Quality Gate
            </h2>
            <span className={`flex items-center gap-1 text-xs font-semibold uppercase ${statusColor}`}>
              <StatusIcon className="w-3.5 h-3.5" />
              {validation.status}
            </span>
          </div>

          <div className="rounded bg-bb-ground border border-bb-line p-2.5 grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
            <div className="flex justify-between">
              <span className="text-bb-muted">Topology</span>
              <span className="font-mono text-bb-paper">
                {validation.topologyPreserved ? 'LOCKED' : 'MODIFIED'}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Hash</span>
              <span className="font-mono text-bb-muted">{bundle.topologyHash.slice(0, 8)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Islands</span>
              <span className="font-mono text-bb-paper">{validation.islandCount}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Occupancy</span>
              <span className="font-mono text-bb-paper">{validation.occupancyFullTilePct}%</span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Aniso Med/P95</span>
              <span className="font-mono text-bb-paper">
                {validation.anisotropyMedian} / {validation.anisotropyP95}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Area Dist P95</span>
              <span className="font-mono text-bb-paper">{validation.areaDistortionP95}x</span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Flipped Tris</span>
              <span className={`font-mono ${validation.flippedTriangles > 0 ? 'text-bb-link' : 'text-bb-ok'}`}>
                {validation.flippedTriangles}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">Min Island Gap</span>
              <span
                data-testid="uv-min-gap-px"
                className={`font-mono ${validation.minGapEstimatePx >= 4 ? 'text-bb-ok' : 'text-bb-link'}`}
              >
                {validation.minGapEstimatePx} px
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-bb-muted">3D Seam Len</span>
              <span className="font-mono text-bb-paper">{validation.seamLength3D}m</span>
            </div>
          </div>

          {validation.warnings.length > 0 && (
            <ul className="space-y-1 text-xs text-[#E8B858] bg-[#211B11] border border-[#44351B] rounded p-2">
              {validation.warnings.map((w, idx) => (
                <li key={idx}>• {w}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* 5. Surface Anomaly Diagnostic Tool (Curvature + Uncertainty + Topology + UV Stretch > 2.0) */}
      {bundle && (
        <section
          data-testid="surface-anomaly-panel"
          className="space-y-2.5 pt-3 border-t border-bb-line"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted flex items-center gap-1.5">
              <Activity className="w-3.5 h-3.5 text-bb-link" />
              <span>Surface Anomaly</span>
            </h2>
            {anomalyReport && (
              <span
                data-testid="surface-anomaly-status"
                className={`text-xs font-mono font-semibold uppercase px-1.5 py-0.5 rounded border ${
                  anomalyReport.status === 'clean'
                    ? 'bg-[#12261D] border-[#245940] text-bb-ok'
                    : anomalyReport.status === 'warn'
                      ? 'bg-[#261E10] border-[#574118] text-bb-link'
                      : 'bg-[#2B141B] border-[#662637] text-[#FF5E7A]'
                }`}
              >
                {anomalyReport.status}
              </span>
            )}
          </div>

          <p className="text-xs leading-snug text-bb-muted">
            Использует буферы кривизны и неопределённости (UQ), выявляя non-manifold рёбра, самопересечения граней и растяжение UV-текселей выше порога {anomalyStretchThreshold.toFixed(1)}×.
          </p>

          <div className="space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-bb-muted">UV Stretch Threshold</span>
              <span data-testid="anomaly-stretch-threshold-val" className="font-mono text-bb-link">
                {anomalyStretchThreshold.toFixed(1)}×
              </span>
            </div>
            <input
              type="range"
              data-testid="slider-anomaly-stretch-threshold"
              min={1.4}
              max={4.0}
              step={0.1}
              value={anomalyStretchThreshold}
              onChange={(e) => onAnomalyStretchThresholdChange(parseFloat(e.target.value))}
              className="w-full"
            />
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            <button
              type="button"
              data-testid="btn-run-anomaly-scan"
              disabled={isBusy || isScanningAnomalies}
              onClick={onRunAnomalyScan}
              className="h-8 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-xs font-medium text-bb-paper flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50 transition-colors"
            >
              <RefreshCw className={`w-3.5 h-3.5 text-bb-link ${isScanningAnomalies ? 'animate-spin' : ''}`} />
              <span>{isScanningAnomalies ? 'Scanning...' : 'Scan Surface'}</span>
            </button>
            <button
              type="button"
              data-testid="btn-toggle-anomaly-3d"
              disabled={isBusy || isScanningAnomalies}
              onClick={onToggleAnomalyHighlight}
              className={`h-8 rounded text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition-colors disabled:opacity-50 ${
                isAnomalyHighlighted
                  ? 'bg-bb-link text-[#0F1115]'
                  : 'bg-bb-panel hover:bg-bb-field border border-bb-line text-bb-paper'
              }`}
            >
              <Eye className="w-3.5 h-3.5" />
              <span>{isAnomalyHighlighted ? '3D Overlay ON' : 'Highlight in 3D'}</span>
            </button>
          </div>

          {/* Interactive Color-Coded Layer Toggles */}
          <div className="grid grid-cols-2 gap-1">
            {(
              [
                ['showNonManifold', 'Non-Manifold', '#FF2A94'],
                ['showSelfIntersecting', 'Self-Intersect', '#FF362E'],
                ['showUvStretch', `Stretch >${anomalyStretchThreshold.toFixed(1)}×`, '#FF9F10'],
                ['showCurvUqFolds', 'Curv+UQ Folds', '#0CD4FF'],
              ] as [keyof SurfaceAnomalyFilter, string, string][]
            ).map(([key, label, dotHex]) => {
              const active = anomalyFilter[key];
              return (
                <button
                  key={key}
                  type="button"
                  data-testid={`btn-anomaly-filter-${key}`}
                  onClick={() => onAnomalyFilterChange({ ...anomalyFilter, [key]: !active })}
                  className={`px-2 py-1 rounded text-xs font-medium border flex items-center gap-1.5 cursor-pointer transition-colors ${
                    active
                      ? 'bg-bb-panel border-bb-line text-bb-paper'
                      : 'bg-bb-ground border-bb-line text-bb-muted line-through'
                  }`}
                >
                  <span
                    className="w-2 h-2 rounded-xs shrink-0"
                    style={{ backgroundColor: dotHex, opacity: active ? 1 : 0.35 }}
                  />
                  <span className="truncate">{label}</span>
                </button>
              );
            })}
          </div>

          {anomalyReport && (
            <div
              data-testid="surface-anomaly-report"
              className="rounded bg-bb-ground border border-bb-line p-2.5 space-y-2"
            >
              <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
                <div className="flex justify-between">
                  <span className="text-bb-muted">Non-Manifold</span>
                  <span
                    data-testid="anomaly-nonmanifold-count"
                    className={`font-mono ${
                      anomalyReport.nonManifoldEdges + anomalyReport.nonManifoldWindingEdges > 0
                        ? 'text-[#FF4FA8]'
                        : 'text-bb-ok'
                    }`}
                  >
                    {anomalyReport.nonManifoldEdges + anomalyReport.nonManifoldWindingEdges} edg
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-bb-muted">Self-Intersect</span>
                  <span
                    data-testid="anomaly-selfintersect-count"
                    className={`font-mono ${
                      anomalyReport.selfIntersectingPairs > 0 ? 'text-[#FF5A52]' : 'text-bb-ok'
                    }`}
                  >
                    {anomalyReport.selfIntersectingPairs} pairs
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-bb-muted">UV &gt;{anomalyReport.stretchThreshold}×</span>
                  <span
                    data-testid="anomaly-stretched-count"
                    className={`font-mono ${
                      anomalyReport.stretchedTriangles > 0 ? 'text-[#FFAD2B]' : 'text-bb-ok'
                    }`}
                  >
                    Треугольников {anomalyReport.stretchedTriangles.toLocaleString('ru-RU')}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-bb-muted">Max Stretch</span>
                  <span className="font-mono text-bb-paper">{anomalyReport.maxUvStretch}×</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-bb-muted">Curv+UQ Folds</span>
                  <span
                    data-testid="anomaly-folds-pct"
                    className={`font-mono ${
                      anomalyReport.curvUqFoldPct > 2.5 ? 'text-[#33DBFF]' : 'text-bb-muted'
                    }`}
                  >
                    {anomalyReport.curvUqFoldPct}%
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-bb-muted">UQ Source</span>
                  <span className="font-mono text-xs text-bb-muted">
                    {anomalyReport.uncertaintySource === 'nitex-uq' ? 'NI-Tex UQ' : 'Geo+AO'}
                  </span>
                </div>
              </div>

              {anomalyReport.selfIntersectionScanCapped && (
                <p className="text-xs text-bb-link/90 bg-[#241E12] border border-[#3E3219] rounded px-2 py-1">
                  Очень плотная сетка: проверка самопересечений ограничена лимитом безопасности (85 000 пар), часть пересечений может быть не показана.
                </p>
              )}

              {anomalyReport.hotspots.length > 0 && (
                <div className="pt-1.5 border-t border-bb-line space-y-1">
                  <div className="flex items-center justify-between text-xs text-bb-muted">
                    <span>Detected Hotspots ({anomalyReport.hotspots.length})</span>
                    <span className="font-mono">{anomalyReport.elapsedMs} ms</span>
                  </div>
                  {anomalyReport.hotspots.map((spot, idx) => (
                    <div
                      key={`${spot.category}-${idx}`}
                      className="flex items-center justify-between gap-2 text-xs py-0.5"
                    >
                      <div className="min-w-0 truncate">
                        <span className="text-bb-paper font-medium">{spot.label}</span>
                        <span className="ml-1.5 font-mono text-bb-muted">({spot.count})</span>
                      </div>
                      <button
                        type="button"
                        data-testid={`btn-aim-anomaly-${idx}`}
                        onClick={() => onFocusAnomalyHotspot(spot.direction, spot.centroid, spot.span)}
                        className="px-1.5 py-0.5 rounded bg-bb-field hover:bg-[#2A3448] border border-bb-line text-bb-link flex items-center gap-1 shrink-0 cursor-pointer"
                      >
                        <Crosshair className="w-2.5 h-2.5" />
                        <span>Aim</span>
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
