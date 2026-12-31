import {
  ArrowDown,
  ArrowUp,
  Copy,
  Eye,
  EyeOff,
  Paintbrush,
  Plus,
  Trash2,
} from 'lucide-react';
import type {
  BlendMode,
  BrushSettings,
  CurvatureMaskChannel,
  CurvatureMaskChannels,
  MeshPartData,
  ProceduralPattern,
  ReferenceImageItem,
  ReferenceViewSlot,
  SmartMaskMode,
  TextureLayer,
} from '../types/studio';

interface StageLayersPanelProps {
  layers: TextureLayer[];
  activeLayerId: string;
  parts: MeshPartData[];
  brush: BrushSettings;
  tool: 'orbit' | 'brush';
  references: Partial<Record<ReferenceViewSlot, ReferenceImageItem>>;
  onSelectLayer: (id: string) => void;
  onAddLayer: (type: 'fill' | 'paint' | 'procedural') => void;
  onAddSmartPreset: (
    preset: 'edge-wear' | 'ao-grime' | 'carbon-fiber' | 'brushed-titanium' | 'tech-leather' | 'emissive-trim',
  ) => void;
  onUpdateLayer: (id: string, patch: Partial<TextureLayer>, commitHistory?: boolean) => void;
  onMoveLayer: (id: string, delta: -1 | 1) => void;
  onDuplicateLayer: (id: string) => void;
  onDeleteLayer: (id: string) => void;
  onBrushChange: (next: BrushSettings) => void;
  onSetTool: (tool: 'orbit' | 'brush') => void;
  curvatureMaskEnabled: boolean;
  onToggleCurvatureMask: () => void;
  curvatureChannelExclusionEnabled: boolean;
  curvatureMaskChannels: CurvatureMaskChannels;
  onToggleCurvatureMaskChannel: (ch: CurvatureMaskChannel) => void;
}

const PATTERNS: { value: ProceduralPattern; label: string }[] = [
  { value: 'leather-grain', label: 'Leather Grain' },
  { value: 'brushed-metal', label: 'Brushed Metal' },
  { value: 'carbon-weave', label: 'Carbon Weave' },
  { value: 'fabric-twill', label: 'Fabric Twill' },
  { value: 'anodized-speckle', label: 'Anodized Speckle' },
  { value: 'edge-wear', label: 'Edge Wear Noise' },
  { value: 'crevice-ao', label: 'Crevice Grime' },
];

const BLEND_MODES: BlendMode[] = ['normal', 'multiply', 'screen', 'overlay', 'add'];

export function StageLayersPanel({
  layers,
  activeLayerId,
  parts,
  brush,
  tool,
  references,
  onSelectLayer,
  onAddLayer,
  onAddSmartPreset,
  onUpdateLayer,
  onMoveLayer,
  onDuplicateLayer,
  onDeleteLayer,
  onBrushChange,
  onSetTool,
  curvatureMaskEnabled,
  onToggleCurvatureMask,
  curvatureChannelExclusionEnabled,
  curvatureMaskChannels,
  onToggleCurvatureMaskChannel,
}: StageLayersPanelProps) {

  const attachedRefList = (['front', 'side', 'back'] as ReferenceViewSlot[])
    .map((s) => references[s])
    .filter((item): item is ReferenceImageItem => Boolean(item));

  const activeLayer = layers.find((l) => l.id === activeLayerId) ?? layers[layers.length - 1];
  // Display top-most layer first (Photoshop / Substance convention)
  const displayLayers = [...layers].reverse();

  return (
    <div className="space-y-4">
      {/* 1. Layer Stack */}
      <section className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            PBR Layer Stack ({layers.length})
          </h2>
          <div className="flex items-center gap-1">
            <button
              type="button"
              data-testid="btn-add-fill-layer"
              onClick={() => onAddLayer('fill')}
              title="Добавить Fill-слой"
              className="h-6 px-1.5 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-xs text-bb-paper flex items-center gap-0.5 cursor-pointer"
            >
              <Plus className="w-3 h-3 text-bb-link" />
              <span>Fill</span>
            </button>
            <button
              type="button"
              data-testid="btn-add-paint-layer"
              onClick={() => onAddLayer('paint')}
              title="Добавить Paint-слой для 3D/2D кисти"
              className="h-6 px-1.5 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-xs text-bb-paper flex items-center gap-0.5 cursor-pointer"
            >
              <Plus className="w-3 h-3 text-bb-link" />
              <span>Paint</span>
            </button>
            <button
              type="button"
              data-testid="btn-add-proc-layer"
              onClick={() => onAddLayer('procedural')}
              title="Добавить процедурный слой"
              className="h-6 px-1.5 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-xs text-bb-paper flex items-center gap-0.5 cursor-pointer"
            >
              <Plus className="w-3 h-3 text-bb-link" />
              <span>Proc</span>
            </button>
          </div>
        </div>

        {/* Layer Rows */}
        <div
          data-testid="layer-stack-list"
          className="rounded bg-bb-ground border border-bb-line divide-y divide-[#1C212C] max-h-48 overflow-y-auto"
        >
          {displayLayers.map((layer) => {
            const isSelected = layer.id === activeLayer?.id;
            const realIndex = layers.findIndex((l) => l.id === layer.id);
            return (
              <div
                key={layer.id}
                onClick={() => onSelectLayer(layer.id)}
                className={`px-2 py-1.5 flex items-center gap-2 cursor-pointer transition-colors ${
                  isSelected ? 'bg-bb-field' : 'hover:bg-bb-panel'
                }`}
              >
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onUpdateLayer(layer.id, { visible: !layer.visible }, true);
                  }}
                  aria-label={`Toggle ${layer.name} visibility`}
                  className="text-bb-muted hover:text-white cursor-pointer"
                >
                  {layer.visible ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5 opacity-45" />}
                </button>

                <span
                  className="w-3.5 h-3.5 rounded-sm border border-white/15 shrink-0"
                  style={{ backgroundColor: layer.color }}
                />

                <div className="min-w-0 flex-1">
                  <div className="text-xs font-medium text-bb-paper truncate">{layer.name}</div>
                  <div className="text-xs text-bb-muted font-mono">
                    {layer.type} · {layer.blendMode} · {Math.round(layer.opacity * 100)}%
                  </div>
                </div>

                <div className="flex items-center gap-0.5 shrink-0">
                  <button
                    type="button"
                    disabled={realIndex >= layers.length - 1}
                    onClick={(e) => {
                      e.stopPropagation();
                      onMoveLayer(layer.id, 1);
                    }}
                    title="Выше"
                    className="p-1 text-bb-muted hover:text-white disabled:opacity-25 cursor-pointer"
                  >
                    <ArrowUp className="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    disabled={realIndex <= 0}
                    onClick={(e) => {
                      e.stopPropagation();
                      onMoveLayer(layer.id, -1);
                    }}
                    title="Ниже"
                    className="p-1 text-bb-muted hover:text-white disabled:opacity-25 cursor-pointer"
                  >
                    <ArrowDown className="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onDuplicateLayer(layer.id);
                    }}
                    title="Дублировать"
                    className="p-1 text-bb-muted hover:text-white cursor-pointer"
                  >
                    <Copy className="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    disabled={layers.length <= 1}
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteLayer(layer.id);
                    }}
                    title="Удалить"
                    className="p-1 text-bb-muted hover:text-[#F27474] disabled:opacity-25 cursor-pointer"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {/* Smart Material Quick Add */}
        <div className="space-y-1">
          <span className="text-xs text-bb-muted">Smart Material Presets</span>
          <div className="grid grid-cols-3 gap-1">
            {(
              [
                ['edge-wear', 'Edge Wear'],
                ['ao-grime', 'AO Crevice'],
                ['carbon-fiber', 'Carbon'],
                ['brushed-titanium', 'Titanium'],
                ['tech-leather', 'Leather'],
                ['emissive-trim', 'Glow Rim'],
              ] as const
            ).map(([presetId, label]) => (
              <button
                key={presetId}
                type="button"
                data-testid={`preset-${presetId}`}
                onClick={() => onAddSmartPreset(presetId)}
                className="h-6 px-1.5 rounded bg-bb-panel hover:bg-bb-field border border-bb-line text-xs text-bb-paper truncate cursor-pointer"
              >
                + {label}
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* 2. Active Layer Inspector */}
      {activeLayer && (
        <section className="space-y-2.5 pt-3 border-t border-bb-line">
          <div className="flex items-center justify-between gap-2">
            <input
              type="text"
              value={activeLayer.name}
              onChange={(e) => onUpdateLayer(activeLayer.id, { name: e.target.value }, false)}
              onBlur={() => onUpdateLayer(activeLayer.id, { name: activeLayer.name }, true)}
              className="flex-1 h-7 px-2 rounded bg-bb-ground border border-bb-line text-xs font-medium text-bb-paper"
            />
            <select
              value={activeLayer.blendMode}
              onChange={(e) =>
                onUpdateLayer(activeLayer.id, { blendMode: e.target.value as BlendMode }, true)
              }
              className="h-7 px-1.5 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
            >
              {BLEND_MODES.map((bm) => (
                <option key={bm} value={bm}>
                  {bm}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <div className="flex justify-between text-xs">
              <span className="text-bb-muted">Layer Opacity</span>
              <span className="font-mono text-bb-paper">{Math.round(activeLayer.opacity * 100)}%</span>
            </div>
            <input
              type="range"
              min={0}
              max={1}
              step={0.01}
              value={activeLayer.opacity}
              onChange={(e) =>
                onUpdateLayer(activeLayer.id, { opacity: parseFloat(e.target.value) }, false)
              }
              onMouseUp={() => onUpdateLayer(activeLayer.id, { opacity: activeLayer.opacity }, true)}
              className="w-full"
            />
          </div>

          {/* PBR Channel Toggles */}
          <div className="flex flex-wrap gap-1">
            {(
              [
                ['affectBaseColor', 'Color'],
                ['affectRoughness', 'Rough'],
                ['affectMetallic', 'Metal'],
                ['affectNormal', 'Normal'],
                ['affectEmission', 'Emis'],
              ] as const
            ).map(([key, label]) => {
              const on = activeLayer[key];
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => onUpdateLayer(activeLayer.id, { [key]: !on }, true)}
                  className={`px-2 py-0.5 rounded text-xs border cursor-pointer ${
                    on
                      ? 'bg-bb-field border-bb-link/60 text-bb-paper'
                      : 'bg-bb-ground border-bb-line text-bb-muted'
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>

          {/* Colors & PBR Sliders */}
          <div className="grid grid-cols-2 gap-2">
            <label className="flex items-center justify-between bg-bb-ground border border-bb-line rounded px-2 h-7 text-xs text-bb-muted">
              <span>Base Color</span>
              <input
                type="color"
                value={activeLayer.color}
                onChange={(e) => onUpdateLayer(activeLayer.id, { color: e.target.value }, true)}
                className="w-5 h-5 bg-transparent border-0 cursor-pointer"
              />
            </label>
            <label className="flex items-center justify-between bg-bb-ground border border-bb-line rounded px-2 h-7 text-xs text-bb-muted">
              <span>Secondary</span>
              <input
                type="color"
                value={activeLayer.secondaryColor}
                onChange={(e) =>
                  onUpdateLayer(activeLayer.id, { secondaryColor: e.target.value }, true)
                }
                className="w-5 h-5 bg-transparent border-0 cursor-pointer"
              />
            </label>
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <div className="space-y-1">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Roughness</span>
                <span className="font-mono text-bb-paper">{activeLayer.roughness.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0.04}
                max={0.98}
                step={0.01}
                value={activeLayer.roughness}
                onChange={(e) =>
                  onUpdateLayer(activeLayer.id, { roughness: parseFloat(e.target.value) }, false)
                }
                onMouseUp={() =>
                  onUpdateLayer(activeLayer.id, { roughness: activeLayer.roughness }, true)
                }
                className="w-full"
              />
            </div>
            <div className="space-y-1">
              <div className="flex justify-between text-xs">
                <span className="text-bb-muted">Metallic</span>
                <span className="font-mono text-bb-paper">{activeLayer.metallic.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.01}
                value={activeLayer.metallic}
                onChange={(e) =>
                  onUpdateLayer(activeLayer.id, { metallic: parseFloat(e.target.value) }, false)
                }
                onMouseUp={() =>
                  onUpdateLayer(activeLayer.id, { metallic: activeLayer.metallic }, true)
                }
                className="w-full"
              />
            </div>
          </div>

          {activeLayer.type === 'procedural' && (
            <div className="grid grid-cols-2 gap-2">
              <select
                value={activeLayer.pattern ?? 'leather-grain'}
                onChange={(e) =>
                  onUpdateLayer(
                    activeLayer.id,
                    { pattern: e.target.value as ProceduralPattern },
                    true,
                  )
                }
                className="h-7 px-1.5 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
              >
                {PATTERNS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
              <div className="flex items-center gap-1.5">
                <span className="text-xs text-bb-muted">Scale</span>
                <input
                  type="range"
                  min={1}
                  max={14}
                  step={0.5}
                  value={activeLayer.patternScale ?? 5}
                  onChange={(e) =>
                    onUpdateLayer(
                      activeLayer.id,
                      { patternScale: parseFloat(e.target.value) },
                      false,
                    )
                  }
                  className="w-full"
                />
              </div>
            </div>
          )}

          {/* Smart Mask driven by Baked Curvature / 3D Mesh AO / Part ID */}
          <div className="space-y-1.5 pt-1">
            <label className="block space-y-1">
              <span className="text-xs text-bb-muted">Geometry Smart Mask</span>
              <select
                value={activeLayer.smartMask}
                onChange={(e) =>
                  onUpdateLayer(
                    activeLayer.id,
                    { smartMask: e.target.value as SmartMaskMode },
                    true,
                  )
                }
                className="w-full h-7 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
              >
                <option value="none">None (Full UV)</option>
                <option value="curvature-convex">Convex Edges (Curvature +)</option>
                <option value="curvature-concave">Concave Creases (Curvature -)</option>
                <option value="ao-crevices">Baked 3D Mesh AO Crevices</option>
                <option value="part-only">Isolate Single Mesh Part</option>
              </select>
            </label>

            {activeLayer.smartMask === 'part-only' && (
              <select
                value={activeLayer.targetPartIndex ?? 0}
                onChange={(e) =>
                  onUpdateLayer(activeLayer.id, { targetPartIndex: Number(e.target.value) }, true)
                }
                className="w-full h-7 px-2 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
              >
                {parts.map((p) => (
                  <option key={p.id} value={p.partIndex}>
                    Part {p.partIndex + 1}: {p.name}
                  </option>
                ))}
              </select>
            )}

            {(activeLayer.smartMask === 'curvature-convex' ||
              activeLayer.smartMask === 'curvature-concave' ||
              activeLayer.smartMask === 'ao-crevices') && (
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-0.5">
                  <span className="text-xs text-bb-muted">
                    Threshold ({activeLayer.maskThreshold.toFixed(2)})
                  </span>
                  <input
                    type="range"
                    min={0.05}
                    max={0.9}
                    step={0.02}
                    value={activeLayer.maskThreshold}
                    onChange={(e) =>
                      onUpdateLayer(
                        activeLayer.id,
                        { maskThreshold: parseFloat(e.target.value) },
                        false,
                      )
                    }
                    className="w-full"
                  />
                </div>
                <div className="space-y-0.5">
                  <span className="text-xs text-bb-muted">
                    Contrast ({activeLayer.maskContrast.toFixed(1)})
                  </span>
                  <input
                    type="range"
                    min={0.5}
                    max={5}
                    step={0.1}
                    value={activeLayer.maskContrast}
                    onChange={(e) =>
                      onUpdateLayer(
                        activeLayer.id,
                        { maskContrast: parseFloat(e.target.value) },
                        false,
                      )
                    }
                    className="w-full"
                  />
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      {/* 3. Interactive 3D / 2D UV Brush */}
      <section className="space-y-2 pt-3 border-t border-bb-line">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-bb-muted">
            3D / 2D UV Brush
          </h3>
          <button
            type="button"
            onClick={() => onSetTool(tool === 'brush' ? 'orbit' : 'brush')}
            className={`h-6 px-2 rounded text-xs font-medium flex items-center gap-1 cursor-pointer ${
              tool === 'brush'
                ? 'bg-bb-link text-[#0F1115]'
                : 'bg-bb-field text-bb-paper hover:text-white'
            }`}
          >
            <Paintbrush className="w-3 h-3" />
            <span>{tool === 'brush' ? 'Brush Active' : 'Enable Brush'}</span>
          </button>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="flex items-center justify-between bg-bb-ground border border-bb-line rounded px-2 h-7 text-xs text-bb-muted">
            <span>Paint Color</span>
            <input
              type="color"
              value={brush.color}
              onChange={(e) => onBrushChange({ ...brush, color: e.target.value })}
              className="w-5 h-5 bg-transparent border-0 cursor-pointer"
            />
          </label>
          <div className="flex items-center gap-1.5">
            <label className="flex-1 flex items-center justify-center gap-1 h-7 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper cursor-pointer">
              <input
                type="checkbox"
                checked={brush.eraser}
                onChange={(e) => onBrushChange({ ...brush, eraser: e.target.checked })}
                className="accent-bb-link"
              />
              <span>Erase</span>
            </label>
            <label className="flex-1 flex items-center justify-center gap-1 h-7 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper cursor-pointer">
              <input
                type="checkbox"
                checked={brush.mirrorX}
                onChange={(e) => onBrushChange({ ...brush, mirrorX: e.target.checked })}
                className="accent-bb-link"
              />
              <span>Sym U</span>
            </label>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2.5">
          <div className="space-y-0.5">
            <div className="flex justify-between text-xs">
              <span className="text-bb-muted">Size</span>
              <span className="font-mono text-bb-paper">{brush.sizePx}px</span>
            </div>
            <input
              type="range"
              min={4}
              max={96}
              step={1}
              value={brush.sizePx}
              onChange={(e) => onBrushChange({ ...brush, sizePx: Number(e.target.value) })}
              className="w-full"
            />
          </div>
          <div className="space-y-0.5">
            <div className="flex justify-between text-xs">
              <span className="text-bb-muted">Opacity</span>
              <span className="font-mono text-bb-paper">{Math.round(brush.opacity * 100)}%</span>
            </div>
            <input
              type="range"
              min={0.05}
              max={1}
              step={0.05}
              value={brush.opacity}
              onChange={(e) => onBrushChange({ ...brush, opacity: parseFloat(e.target.value) })}
              className="w-full"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label
            data-testid="brush-curvature-guard-indicator"
            className={`flex items-center justify-between px-2 py-1.5 rounded border text-xs cursor-pointer transition-colors ${
              curvatureMaskEnabled
                ? 'bg-[#13221C] border-[#265A43] text-[#7BE0AC]'
                : 'bg-bb-ground border-bb-line text-bb-muted'
            }`}
          >
            <span>Curvature-Aware Masking (Hard Edge Guard)</span>
            <input
              type="checkbox"
              checked={curvatureMaskEnabled}
              onChange={onToggleCurvatureMask}
              className="accent-bb-link"
            />
          </label>

          {curvatureMaskEnabled && curvatureChannelExclusionEnabled && (
            <div
              data-testid="brush-channel-mask-summary"
              className="grid grid-cols-4 gap-1"
            >
              {(
                [
                  ['albedo', 'Alb'],
                  ['roughness', 'Rgh'],
                  ['metallic', 'Met'],
                  ['normal', 'Nrm'],
                ] as [CurvatureMaskChannel, string][]
              ).map(([chKey, shortLabel]) => {
                const isMasked = Boolean(curvatureMaskChannels[chKey]);
                return (
                  <button
                    key={chKey}
                    type="button"
                    aria-pressed={isMasked}
                    data-testid={`btn-brush-curv-ch-${chKey}`}
                    onClick={() => onToggleCurvatureMaskChannel(chKey)}
                    title={
                      isMasked
                        ? `${chKey}: Curvature-masked (click to exclude)`
                        : `${chKey}: Excluded from curvature mask (click to mask)`
                    }
                    className={`h-6 rounded border text-xs font-mono cursor-pointer transition-colors ${
                      isMasked
                        ? 'bg-[#13221C] border-[#265A43] text-[#7BE0AC]'
                        : 'bg-bb-panel border-bb-line text-bb-link line-through'
                    }`}
                  >
                    {shortLabel} {isMasked ? '✓' : '✕'}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </section>

    </div>
  );
}
