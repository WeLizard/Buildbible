import { Archive, Box, Download, Sun } from 'lucide-react';
import { LIGHTING_PRESETS } from '../engine/presets';
import type {
  ExportImageFormat,
  ExportMapSelection,
  ExportResolution,
  LightingConfig,
  LightingPresetId,
} from '../types/studio';

interface StageLightingExportPanelProps {
  lighting: LightingConfig;
  exportFormat: ExportImageFormat;
  exportRes: ExportResolution;
  exportSelection: ExportMapSelection;
  isExporting: boolean;
  exportMessage: string | null;
  onLightingChange: (next: LightingConfig, commitHistory?: boolean) => void;
  onExportFormatChange: (fmt: ExportImageFormat) => void;
  onExportResChange: (res: ExportResolution) => void;
  onExportSelectionChange: (sel: ExportMapSelection) => void;
  onExportGLB: () => void;
  onExportGLTF: () => void;
  onExportSingleMap: (mapKey: keyof ExportMapSelection) => void;
  onExportZipPack: () => void;
}

const FORMAT_OPTIONS: { value: ExportImageFormat; label: string }[] = [
  { value: 'png', label: 'PNG (Lossless 8-bit)' },
  { value: 'tga', label: 'TGA (Uncompressed 32-bit BGRA)' },
  { value: 'bmp', label: 'BMP (Uncompressed 24-bit)' },
  { value: 'webp', label: 'WebP (High-Efficiency)' },
  { value: 'jpeg', label: 'JPEG (94% Quality)' },
];

const RESOLUTIONS: ExportResolution[] = [512, 1024, 2048, 4096];

const MAP_ITEMS: { key: keyof ExportMapSelection; label: string; tag: string }[] = [
  { key: 'baseColor', label: 'BaseColor (Albedo)', tag: 'sRGB' },
  { key: 'normal', label: 'Tangent Normal', tag: '+Y OpenGL' },
  { key: 'roughness', label: 'Roughness', tag: 'Linear' },
  { key: 'metallic', label: 'Metallic', tag: 'Linear' },
  { key: 'ao', label: 'Ambient Occlusion', tag: 'Mesh AO' },
  { key: 'orm', label: 'Packed ORM (glTF)', tag: 'R/G/B' },
  { key: 'emission', label: 'Emission', tag: 'sRGB' },
  { key: 'uvWireframe', label: 'UV Wireframe Layout', tag: 'Guide' },
];

export function StageLightingExportPanel({
  lighting,
  exportFormat,
  exportRes,
  exportSelection,
  isExporting,
  exportMessage,
  onLightingChange,
  onExportFormatChange,
  onExportResChange,
  onExportSelectionChange,
  onExportGLB,
  onExportGLTF,
  onExportSingleMap,
  onExportZipPack,
}: StageLightingExportPanelProps) {
  return (
    <div className="space-y-4">
      {/* 1. Studio Lighting Rig */}
      <section className="space-y-2.5">
        <div className="flex items-center gap-1.5">
          <Sun className="w-3.5 h-3.5 text-bb-link" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            Studio Lighting Rig
          </h2>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          {(Object.keys(LIGHTING_PRESETS) as LightingPresetId[]).map((presetKey) => {
            const active = lighting.preset === presetKey;
            return (
              <button
                key={presetKey}
                type="button"
                data-testid={`lighting-preset-${presetKey}`}
                onClick={() => onLightingChange(LIGHTING_PRESETS[presetKey].config, true)}
                className={`h-7 px-2 rounded text-xs font-medium border text-left truncate cursor-pointer transition-colors ${
                  active
                    ? 'bg-bb-field border-bb-link/70 text-bb-paper'
                    : 'bg-bb-ground border-bb-line text-bb-muted hover:text-white'
                }`}
              >
                {LIGHTING_PRESETS[presetKey].label}
              </button>
            );
          })}
        </div>

        <div className="space-y-2 pt-1">
          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Key Light</span>
                <span className="font-mono text-bb-paper">{lighting.keyIntensity.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0.2}
                max={4.5}
                step={0.05}
                value={lighting.keyIntensity}
                onChange={(e) =>
                  onLightingChange({ ...lighting, keyIntensity: parseFloat(e.target.value) }, false)
                }
                className="w-full"
              />
            </div>
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Key Azimuth</span>
                <span className="font-mono text-bb-paper">{Math.round(lighting.keyAzimuthDeg)}°</span>
              </div>
              <input
                type="range"
                min={-180}
                max={180}
                step={2}
                value={lighting.keyAzimuthDeg}
                onChange={(e) =>
                  onLightingChange({ ...lighting, keyAzimuthDeg: Number(e.target.value) }, false)
                }
                className="w-full"
              />
            </div>
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Fill Hemi</span>
                <span className="font-mono text-bb-paper">{lighting.fillIntensity.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0.1}
                max={2.4}
                step={0.05}
                value={lighting.fillIntensity}
                onChange={(e) =>
                  onLightingChange({ ...lighting, fillIntensity: parseFloat(e.target.value) }, false)
                }
                className="w-full"
              />
            </div>
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Rim Backlight</span>
                <span className="font-mono text-bb-paper">{lighting.rimIntensity.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0}
                max={3.5}
                step={0.05}
                value={lighting.rimIntensity}
                onChange={(e) =>
                  onLightingChange({ ...lighting, rimIntensity: parseFloat(e.target.value) }, false)
                }
                className="w-full"
              />
            </div>
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">IBL Env</span>
                <span className="font-mono text-bb-paper">{lighting.envIntensity.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0.1}
                max={2.0}
                step={0.05}
                value={lighting.envIntensity}
                onChange={(e) =>
                  onLightingChange({ ...lighting, envIntensity: parseFloat(e.target.value) }, false)
                }
                className="w-full"
              />
            </div>
            <div className="space-y-0.5">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">ACES Exposure</span>
                <span className="font-mono text-bb-paper">{lighting.exposure.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0.5}
                max={1.8}
                step={0.02}
                value={lighting.exposure}
                onChange={(e) =>
                  onLightingChange({ ...lighting, exposure: parseFloat(e.target.value) }, false)
                }
                className="w-full"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <label className="flex items-center justify-between bg-bb-ground border border-bb-line rounded px-2 h-7 text-xs text-bb-muted">
              <span>Key Tint</span>
              <input
                type="color"
                value={lighting.keyColor}
                onChange={(e) => onLightingChange({ ...lighting, keyColor: e.target.value }, true)}
                className="w-5 h-5 bg-transparent border-0 cursor-pointer"
              />
            </label>
            <label className="flex items-center justify-between bg-bb-ground border border-bb-line rounded px-2 h-7 text-xs text-bb-muted">
              <span>Backdrop</span>
              <input
                type="color"
                value={lighting.backgroundHex}
                onChange={(e) =>
                  onLightingChange({ ...lighting, backgroundHex: e.target.value }, true)
                }
                className="w-5 h-5 bg-transparent border-0 cursor-pointer"
              />
            </label>
          </div>
        </div>
      </section>

      {/* 2. 3D GLTF / GLB Asset Export */}
      <section className="space-y-2 pt-3 border-t border-bb-line">
        <div className="flex items-center gap-1.5">
          <Box className="w-3.5 h-3.5 text-bb-link" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            3D Scene Export (glTF 2.0)
          </h2>
        </div>

        <p className="text-xs text-amber-300">Сохраняется статическая копия в масштабе редактора без рига,
          анимации и морфов. Чтобы сохранить исходную модель, скачай карты материала отдельно.</p>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            data-testid="btn-export-glb"
            disabled={isExporting}
            onClick={onExportGLB}
            className="h-8 rounded bg-bb-link hover:bg-bb-hover text-[#0F1115] font-semibold text-xs flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Скачать GLB</span>
          </button>
          <button
            type="button"
            data-testid="btn-export-gltf"
            disabled={isExporting}
            onClick={onExportGLTF}
            className="h-8 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-xs font-medium text-bb-paper flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5 text-bb-link" />
            <span>Скачать glTF</span>
          </button>
        </div>
      </section>

      {/* 3. Multi-Format PBR Material Maps Export */}
      <section className="space-y-2.5 pt-3 border-t border-bb-line">
        <div className="flex items-center gap-1.5">
          <Archive className="w-3.5 h-3.5 text-bb-link" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            PBR Graphics Material Export
          </h2>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1">
            <span className="text-xs text-bb-muted">Image Format</span>
            <select
              data-testid="select-export-format"
              value={exportFormat}
              onChange={(e) => onExportFormatChange(e.target.value as ExportImageFormat)}
              className="w-full h-8 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
            >
              {FORMAT_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-xs text-bb-muted">Resolution</span>
            <select
              data-testid="select-export-res"
              value={exportRes}
              onChange={(e) => onExportResChange(Number(e.target.value) as ExportResolution)}
              className="w-full h-8 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
            >
              {RESOLUTIONS.map((r) => (
                <option key={r} value={r}>
                  {r} × {r} px
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="rounded bg-bb-ground border border-bb-line divide-y divide-[#1C212C]">
          {MAP_ITEMS.map((item) => (
            <div key={item.key} className="px-2.5 py-1.5 flex items-center justify-between gap-2">
              <label className="flex items-center gap-2 text-xs text-bb-paper cursor-pointer flex-1 min-w-0">
                <input
                  type="checkbox"
                  checked={exportSelection[item.key]}
                  onChange={(e) =>
                    onExportSelectionChange({ ...exportSelection, [item.key]: e.target.checked })
                  }
                  className="accent-bb-link"
                />
                <span className="truncate">{item.label}</span>
                <span className="text-xs font-mono text-bb-muted shrink-0">{item.tag}</span>
              </label>
              <button
                type="button"
                disabled={isExporting}
                onClick={() => onExportSingleMap(item.key)}
                title={`Скачать ${item.label} в формате ${exportFormat.toUpperCase()}`}
                className="h-6 px-2 rounded bg-bb-field hover:bg-bb-field text-xs font-mono text-bb-paper cursor-pointer disabled:opacity-40"
              >
                .{exportFormat}
              </button>
            </div>
          ))}
        </div>

        <button
          type="button"
          data-testid="btn-export-zip"
          disabled={isExporting}
          onClick={onExportZipPack}
          className="w-full h-8 rounded bg-bb-field hover:bg-[#2E384D] border border-[#3E4C66] text-xs font-semibold text-bb-paper flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
        >
          <Archive className="w-3.5 h-3.5 text-bb-link" />
          <span>Download PBR Material Pack (.ZIP)</span>
        </button>

        {exportMessage && (
          <p
            data-testid="export-status-message"
            className={`text-xs rounded px-2.5 py-1.5 border ${
              /ошибка|failed|error/i.test(exportMessage)
                ? 'text-[#F87171] bg-[#251316] border-[#52242B]'
                : 'text-bb-ok bg-[#12221B] border-[#214635]'
            }`}
          >
            {exportMessage}
          </p>
        )}
      </section>
    </div>
  );
}
