import {
  Camera,
  ChevronDown,
  ChevronUp,
  Grid2x2,
  MousePointer2,
  Paintbrush,
  Sliders,
} from 'lucide-react';
import { useState } from 'react';
import { CAMERA_PRESET_VECTORS, SHADER_PREVIEW_OPTIONS } from '../engine/presets';
import type { CameraPreset, ShaderPreviewMode, UVCheckerDensity } from '../types/studio';

interface BottomViewportDockProps {
  shaderMode: ShaderPreviewMode;
  onShaderModeChange: (mode: ShaderPreviewMode) => void;
  checkerDensity: UVCheckerDensity;
  onCheckerDensityChange: (density: UVCheckerDensity) => void;
  tool: 'orbit' | 'brush';
  onToolChange: (tool: 'orbit' | 'brush') => void;
  explodeAmount: number;
  onExplodeChange: (val: number) => void;
  showUvInspector: boolean;
  onToggleUvInspector: () => void;
  onSelectCameraPreset: (preset: CameraPreset) => void;
}

const PRESET_KEYS: CameraPreset[] = ['perspective', 'front', 'outer', 'inner', 'back', 'top55'];
const CHECKER_DENSITIES: UVCheckerDensity[] = [32, 64, 128, 256];

export function BottomViewportDock({
  shaderMode,
  onShaderModeChange,
  checkerDensity,
  onCheckerDensityChange,
  tool,
  onToolChange,
  explodeAmount,
  onExplodeChange,
  showUvInspector,
  onToggleUvInspector,
  onSelectCameraPreset,
}: BottomViewportDockProps) {
  const [collapsed, setCollapsed] = useState(false);

  if (collapsed) {
    return (
      <div className="absolute bottom-3 left-3 z-20">
        <button
          type="button"
          onClick={() => setCollapsed(false)}
          className="h-8 px-2.5 rounded bg-bb-panel/95 border border-bb-line text-xs text-bb-paper hover:text-white flex items-center gap-1.5 cursor-pointer"
        >
          <Sliders className="w-3.5 h-3.5 text-bb-link" />
          <span>Viewport Controls</span>
          <ChevronUp className="w-3.5 h-3.5" />
        </button>
      </div>
    );
  }

  return (
    <div className="absolute bottom-3 left-3 right-3 z-20 flex flex-col items-center gap-1.5 pointer-events-none">
      {/* Contextual NI-Tex UQ Scientific Heatmap Legend */}
      {shaderMode === 'uqUncertainty' && (
        <div
          data-testid="uq-heatmap-legend"
          className="pointer-events-auto bg-bb-panel/95 border border-bb-line rounded px-2.5 py-1 flex items-center gap-2 text-xs text-bb-paper shadow"
        >
          <span className="font-semibold text-bb-paper">NI-Tex UQ:</span>
          <span className="font-mono text-[#4CD4B0]">0% OK</span>
          <div
            className="w-28 h-2 rounded-xs border border-white/15"
            style={{
              background:
                'linear-gradient(90deg, #0D3354 0%, #1F997A 25%, #E6D238 55%, #FA731E 80%, #E01E28 100%)',
            }}
          />
          <span className="font-mono text-[#F56A6A]">100% Blind / Grazing</span>
        </div>
      )}

      {/* Contextual Surface Anomaly Diagnostic Legend */}
      {shaderMode === 'surfaceAnomaly' && (
        <div
          data-testid="surface-anomaly-legend"
          className="pointer-events-auto bg-bb-panel/95 border border-bb-line rounded px-2.5 py-1 flex items-center flex-wrap gap-3 text-xs text-bb-paper shadow"
        >
          <span className="font-semibold text-bb-paper">Surface Anomaly:</span>
          <span className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-xs bg-[#FF2A94] inline-block" />
            <span>Non-Manifold</span>
          </span>
          <span className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-xs bg-[#FF362E] inline-block" />
            <span>Self-Intersect</span>
          </span>
          <span className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-xs bg-[#FF9F10] inline-block" />
            <span>UV Stretch &gt;2.0×</span>
          </span>
          <span className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-xs bg-[#0CD4FF] inline-block" />
            <span>Curv+UQ Pinch Fold</span>
          </span>
        </div>
      )}

      <div className="pointer-events-auto bg-bb-panel/95 border border-bb-line rounded-md px-2 py-1 flex items-center justify-center flex-wrap gap-1.5 shadow-lg max-w-full overflow-x-auto">
        {/* Orbit vs 3D Brush tool */}
        <div className="flex items-center bg-bb-ground border border-bb-line rounded p-0.5 shrink-0">
          <button
            type="button"
            data-testid="tool-orbit"
            onClick={() => onToolChange('orbit')}
            title="Вращение камеры (Orbit)"
            className={`px-2 py-1 rounded text-xs font-medium flex items-center gap-1 whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
              tool === 'orbit' ? 'bg-bb-field text-white' : 'text-bb-muted hover:text-bb-paper'
            }`}
          >
            <MousePointer2 className="w-3.5 h-3.5 shrink-0" />
            <span>Обзор</span>
          </button>
          <button
            type="button"
            data-testid="tool-brush"
            onClick={() => onToolChange('brush')}
            title="Рисование кистью по 3D-модели"
            className={`px-2 py-1 rounded text-xs font-medium flex items-center gap-1 whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
              tool === 'brush' ? 'bg-bb-link text-[#0F1115]' : 'text-bb-muted hover:text-bb-paper'
            }`}
          >
            <Paintbrush className="w-3.5 h-3.5 shrink-0" />
            <span>Кисть</span>
          </button>
        </div>

        {/* Custom GLSL Shader Preview selector */}
        <label className="flex items-center gap-1.5 text-xs text-bb-muted shrink-0">
          <span className="hidden lg:inline">Вид</span>
          <select
            data-testid="select-shader-mode"
            value={shaderMode}
            onChange={(e) => onShaderModeChange(e.target.value as ShaderPreviewMode)}
            className="h-7 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper focus:outline-none focus:border-bb-link"
          >
            {SHADER_PREVIEW_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>

        {/* UV Checker Grid Density selector when UV Texel Checker is active */}
        {shaderMode === 'uvChecker' && (
          <div
            data-testid="uv-checker-density-group"
            className="flex items-center bg-bb-ground border border-bb-line rounded p-0.5 gap-0.5"
            title="Плотность сетки UV Texel Checker (ячеек на UV-тайл)"
          >
            {CHECKER_DENSITIES.map((d) => (
              <button
                key={d}
                type="button"
                data-testid={`btn-checker-${d}`}
                onClick={() => onCheckerDensityChange(d)}
                className={`px-1.5 py-0.5 rounded text-xs font-mono cursor-pointer transition-colors ${
                  checkerDensity === d
                    ? 'bg-bb-link text-[#0F1115] font-semibold'
                    : 'text-bb-muted hover:text-white'
                }`}
              >
                {d}×
              </button>
            ))}
          </div>
        )}

        {/* Camera Presets */}
        <div className="hidden md:flex flex-wrap items-center gap-1 border-l border-bb-line pl-2.5">
          <Camera className="w-3.5 h-3.5 text-bb-muted mr-0.5" />
          {PRESET_KEYS.map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => onSelectCameraPreset(key)}
              className="px-1.5 py-1 rounded text-xs text-bb-muted hover:text-white hover:bg-bb-field transition-colors cursor-pointer whitespace-nowrap"
            >
              {CAMERA_PRESET_VECTORS[key].label}
            </button>
          ))}
        </div>

        {/* Exploded Parts Slider (3-axis collision-free exploded assembly preview) */}
        <div
          className="flex items-center gap-1.5 border-l border-bb-line pl-2.5"
          title="Разнесение деталей по всем 3 осям (X, Y, Z) без пересечений"
        >
          <span className="text-xs text-bb-muted whitespace-nowrap">Разнести</span>
          <input
            type="range"
            data-testid="slider-explode"
            min={0}
            max={1}
            step={0.01}
            value={explodeAmount}
            onChange={(e) => onExplodeChange(parseFloat(e.target.value))}
            aria-label="Explode mesh parts"
            className="w-16"
          />
          <span className="text-xs font-mono text-bb-paper w-8 text-right">
            {Math.round(explodeAmount * 100)}%
          </span>
        </div>

        {/* 2D UV Inspector split toggle */}
        <button
          type="button"
          data-testid="btn-toggle-uv2d"
          onClick={onToggleUvInspector}
          className={`h-7 px-2 rounded text-xs font-medium border flex items-center gap-1.5 cursor-pointer transition-colors whitespace-nowrap ${
            showUvInspector
              ? 'bg-bb-field border-bb-link/70 text-bb-paper'
              : 'bg-bb-ground border-bb-line text-bb-muted hover:text-white'
          }`}
        >
          <Grid2x2 className="w-3.5 h-3.5" />
          <span>2D UV</span>
        </button>

        {/* Collapse Dock */}
        <button
          type="button"
          onClick={() => setCollapsed(true)}
          title="Свернуть панель вьюпорта"
          className="h-7 w-7 rounded flex items-center justify-center text-bb-muted hover:text-white hover:bg-bb-field cursor-pointer"
        >
          <ChevronDown className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
}
