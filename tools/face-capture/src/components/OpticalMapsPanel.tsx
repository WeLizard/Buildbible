import React, { useEffect, useRef, useState } from 'react';
import {
  Grid2X2,
  Mountain,
  Compass,
  Contrast,
  Wind,
  Smile,
  Activity,
  Download,
  RotateCcw,
  Target,
  Eye,
  Sliders,
  CheckCircle2,
} from 'lucide-react';
import type { OpticalMapKind, OpticalMapsFrame } from '../services/opticalMapsEngine';

export type CameraOverlayMapOption = 'off' | Exclude<OpticalMapKind, 'quad'>;

interface OpticalMapsPanelProps {
  opticalMaps?: OpticalMapsFrame;
  hasFace: boolean;
  mirror: boolean;
  mapsEnabled: boolean;
  fusionEnabled: boolean;
  onToggleMapsEnabled: (enabled: boolean) => void;
  onToggleFusionEnabled: (enabled: boolean) => void;
  onCalibrateBaseline: () => boolean;
  onResetBaseline: () => void;
  cameraOverlayMap: CameraOverlayMapOption;
  onCameraOverlayMapChange: (map: CameraOverlayMapOption) => void;
}

const MAP_TABS: Array<{
  id: OpticalMapKind;
  shortLabel: string;
  icon: React.FC<{ className?: string }>;
}> = [
  { id: 'quad', shortLabel: '4 карты', icon: Grid2X2 },
  { id: 'depth', shortLabel: 'Глубина', icon: Mountain },
  { id: 'wrinkles', shortLabel: 'Морщины', icon: Activity },
  { id: 'shadow', shortLabel: 'Тень', icon: Contrast },
  { id: 'cheekRelief', shortLabel: 'Щёки ±', icon: Wind },
  { id: 'oralSeg', shortLabel: 'Язык/Рот', icon: Smile },
  { id: 'normals', shortLabel: 'Нормали', icon: Compass },
];

export const OPTICAL_OVERLAY_LABELS: Record<CameraOverlayMapOption, string> = {
  off: 'Выкл',
  depth: 'Глубина',
  wrinkles: 'Морщины',
  shadow: 'Тень',
  cheekRelief: 'Щёки',
  oralSeg: 'Рот',
  normals: 'Нормали',
};
const OVERLAY_OPTIONS = (Object.keys(OPTICAL_OVERLAY_LABELS) as CameraOverlayMapOption[])
  .map(id => ({ id, label: OPTICAL_OVERLAY_LABELS[id] }));

function formatPct(val: number): string {
  return `${Math.round(Math.max(0, Math.min(1, val)) * 100)}%`;
}

export const OpticalMapsPanel: React.FC<OpticalMapsPanelProps> = ({
  opticalMaps,
  hasFace,
  mirror,
  mapsEnabled,
  fusionEnabled,
  onToggleMapsEnabled,
  onToggleFusionEnabled,
  onCalibrateBaseline,
  onResetBaseline,
  cameraOverlayMap,
  onCameraOverlayMapChange,
}) => {
  const [selectedMap, setSelectedMap] = useState<OpticalMapKind>('quad');
  const [calibratedFlash, setCalibratedFlash] = useState(false);

  const displayCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const scratchCanvasRef = useRef<HTMLCanvasElement | null>(null);

  // Render live RGBA buffers onto the crisp 256x256 inspection canvas
  useEffect(() => {
    const canvas = displayCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const W = canvas.width;
    const H = canvas.height;

    ctx.fillStyle = '#080c16';
    ctx.fillRect(0, 0, W, H);

    if (!mapsEnabled || !hasFace || !opticalMaps) {
      ctx.fillStyle = 'rgba(148, 163, 184, 0.55)';
      ctx.font = '600 11px ui-sans-serif, system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(
        !mapsEnabled ? 'Расчёт карт отключён' : 'Ожидание лица в кадре...',
        W / 2,
        H / 2
      );
      return;
    }

    const srcW = opticalMaps.width;
    const srcH = opticalMaps.height;

    if (!scratchCanvasRef.current) {
      scratchCanvasRef.current = document.createElement('canvas');
    }
    const scratch = scratchCanvasRef.current;
    if (scratch.width !== srcW || scratch.height !== srcH) {
      scratch.width = srcW;
      scratch.height = srcH;
    }
    const sCtx = scratch.getContext('2d');
    if (!sCtx) return;

    const drawBuffer = (
      rgba: Uint8ClampedArray,
      dx: number,
      dy: number,
      dw: number,
      dh: number,
      caption?: string
    ) => {
      const imgData = new ImageData(new Uint8ClampedArray(rgba), srcW, srcH);
      sCtx.putImageData(imgData, 0, 0);

      ctx.save();
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';
      if (mirror) {
        ctx.translate(dx + dw, dy);
        ctx.scale(-1, 1);
        ctx.drawImage(scratch, 0, 0, dw, dh);
      } else {
        ctx.drawImage(scratch, dx, dy, dw, dh);
      }
      ctx.restore();

      if (caption) {
        ctx.save();
        ctx.font = '600 10px ui-sans-serif, system-ui, sans-serif';
        const textW = ctx.measureText(caption).width;
        ctx.fillStyle = 'rgba(2, 6, 23, 0.72)';
        ctx.fillRect(dx + 5, dy + 5, textW + 10, 16);
        ctx.fillStyle = '#e2e8f0';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(caption, dx + 10, dy + 13.5);
        ctx.restore();
      }
    };

    if (selectedMap === 'quad') {
      const halfW = W / 2;
      const halfH = H / 2;
      drawBuffer(opticalMaps.depthRgba, 0, 0, halfW, halfH, 'Глубина');
      drawBuffer(opticalMaps.wrinklesRgba, halfW, 0, halfW, halfH, 'Морщины');
      drawBuffer(opticalMaps.shadowRgba, 0, halfH, halfW, halfH, 'Тень / AO');
      drawBuffer(opticalMaps.oralSegRgba, halfW, halfH, halfW, halfH, 'Язык / Рот');

      ctx.strokeStyle = 'rgba(51, 65, 85, 0.9)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(halfW, 0);
      ctx.lineTo(halfW, H);
      ctx.moveTo(0, halfH);
      ctx.lineTo(W, halfH);
      ctx.stroke();
    } else {
      const mapEntry: Record<
        Exclude<OpticalMapKind, 'quad'>,
        { rgba: Uint8ClampedArray; caption: string }
      > = {
        depth: { rgba: opticalMaps.depthRgba, caption: 'Карта глубины (3D + SfS)' },
        normals: { rgba: opticalMaps.normalsRgba, caption: 'Карта нормалей (XYZ)' },
        shadow: { rgba: opticalMaps.shadowRgba, caption: 'Тень и полость рта (AO)' },
        cheekRelief: { rgba: opticalMaps.cheekReliefRgba, caption: 'Рельеф щёк (+/-)' },
        oralSeg: { rgba: opticalMaps.oralSegRgba, caption: 'Сегментация рта + кончик языка' },
        wrinkles: { rgba: opticalMaps.wrinklesRgba, caption: 'Динамические морщины и гримасы' },
      };
      const target = mapEntry[selectedMap];
      drawBuffer(target.rgba, 0, 0, W, H, target.caption);
    }
  }, [opticalMaps, hasFace, mapsEnabled, selectedMap, mirror]);

  const handleExportPng = () => {
    const canvas = displayCanvasRef.current;
    if (!canvas) return;
    const link = document.createElement('a');
    link.download = `faceit_optical_${selectedMap}_${Date.now()}.png`;
    link.href = canvas.toDataURL('image/png');
    link.click();
  };

  const handleCalibrateClick = () => {
    if (!onCalibrateBaseline()) return;
    setCalibratedFlash(true);
    window.setTimeout(() => setCalibratedFlash(false), 1400);
  };

  const m = opticalMaps?.metrics;
  const w = m?.wrinkles;

  // Match screen left/right display with camera mirroring
  const displayCheekPuffL = m ? (mirror ? m.cheekPuffR : m.cheekPuffL) : 0;
  const displayCheekPuffR = m ? (mirror ? m.cheekPuffL : m.cheekPuffR) : 0;
  const displayCheekSuckL = m ? (mirror ? m.cheekSuckR : m.cheekSuckL) : 0;
  const displayCheekSuckR = m ? (mirror ? m.cheekSuckL : m.cheekSuckR) : 0;
  const displayCrowsL = w ? (mirror ? w.crowsFeetR : w.crowsFeetL) : 0;
  const displayCrowsR = w ? (mirror ? w.crowsFeetL : w.crowsFeetR) : 0;
  const displayNasoL = w ? (mirror ? w.nasolabialFoldR : w.nasolabialFoldL) : 0;
  const displayNasoR = w ? (mirror ? w.nasolabialFoldL : w.nasolabialFoldR) : 0;

  return (
    <section className="k-panel capture-maps">
      <div className="k-panel-head">
        <h2 title="Глубина, рельеф щёк, морщины и положение языка">Оптические карты и микрорельеф</h2>
        {m && mapsEnabled && hasFace && <small>{m.resolution}×{m.resolution} · {m.computeMs.toFixed(1)} мс</small>}
        {/* Real Feature Switches */}
        <div className="flex items-center gap-1.5">
          {mapsEnabled && <button
            type="button"
            onClick={() => onToggleFusionEnabled(!fusionEnabled)}
            aria-pressed={fusionEnabled && mapsEnabled}
            className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition cursor-pointer disabled:opacity-40 ${
              fusionEnabled && mapsEnabled
                ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                : 'bg-slate-800/80 text-slate-400 border-slate-700/70 hover:text-slate-200'
            }`}
            title="Уточнять каналы ARKit 52 и OpenXR 68 по картам после калибровки"
          >
            <Sliders className="w-3 h-3" />
            <span>Уточнение мимики {fusionEnabled && mapsEnabled ? 'вкл' : 'выкл'}</span>
          </button>}

          <button
            type="button"
            onClick={() => onToggleMapsEnabled(!mapsEnabled)}
            aria-pressed={mapsEnabled}
            className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition cursor-pointer ${
              mapsEnabled
                ? 'bg-indigo-500/20 text-indigo-300 border-indigo-500/40'
                : 'bg-slate-800/80 text-slate-400 border-slate-700/70 hover:text-slate-200'
            }`}
            title="Включить или отключить расчёт оптических карт"
          >
            {mapsEnabled ? 'Карты вкл' : 'Карты выкл'}
          </button>
        </div>
      </div>

      {mapsEnabled && <>
      {fusionEnabled && !m?.baselineCalibrated && (
        <p className="mb-3 text-xs text-amber-200">Расслабь лицо и нажми «Нейтр. рельеф».</p>
      )}

      {/* Segmented Map Selector */}
      <div className="map-tabs">
        {MAP_TABS.map((tab) => {
          const Icon = tab.icon;
          const active = selectedMap === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setSelectedMap(tab.id)}
              aria-pressed={active}
              className={`flex items-center justify-center gap-1 px-1.5 py-1.5 rounded-lg text-[10px] font-medium border transition cursor-pointer ${
                active
                  ? tab.id === 'wrinkles'
                    ? 'bg-amber-500/25 text-amber-200 border-amber-400/50 shadow-sm'
                    : 'bg-indigo-500/25 text-indigo-200 border-indigo-400/50 shadow-sm'
                  : 'bg-slate-950/60 text-slate-400 border-slate-800 hover:text-slate-200 hover:bg-slate-800/70'
              }`}
            >
              <Icon className="w-3 h-3 shrink-0" />
              <span className="truncate">{tab.shortLabel}</span>
            </button>
          );
        })}
      </div>

      {/* Main Split: Live Map Canvas (Left) + Quantitative Metrics (Right) */}
      <div className="map-content">
        {/* Live Map Canvas + Legend + Actions */}
        <div className="space-y-2">
          <div className="relative aspect-square w-full rounded-xl overflow-hidden bg-slate-950 border border-slate-800 shadow-inner">
            <canvas
              ref={displayCanvasRef}
              width={256}
              height={256}
              className="w-full h-full block"
            />
          </div>

          {/* Contextual Color Legend */}
          <div className="bg-slate-950/70 border border-slate-800/90 rounded-lg px-2.5 py-1.5 text-[10px]">
            {selectedMap === 'oralSeg' ? (
              <div className="flex flex-wrap items-center justify-between gap-1.5 text-slate-300">
                <span className="flex items-center gap-1">
                  <span className="w-2 h-2 rounded-xs bg-indigo-500" /> Тень
                </span>
                <span className="flex items-center gap-1">
                  <span className="w-2 h-2 rounded-xs bg-slate-100" /> Зубы
                </span>
                <span className="flex items-center gap-1">
                  <span className="w-2 h-2 rounded-xs bg-rose-500" /> Язык
                </span>
                <span className="flex items-center gap-1">
                  <span className="w-2 h-2 rounded-xs bg-amber-600" /> Губы
                </span>
              </div>
            ) : selectedMap === 'wrinkles' ? (
              <div className="space-y-1">
                <div className="h-1.5 rounded-full bg-gradient-to-r from-slate-800 via-amber-500 to-yellow-100" />
                <div className="flex justify-between text-slate-400">
                  <span>Гладкая кожа</span>
                  <span>Динамические складки / морщины</span>
                </div>
              </div>
            ) : selectedMap === 'cheekRelief' ? (
              <div className="space-y-1">
                <div className="h-1.5 rounded-full bg-gradient-to-r from-cyan-400 via-slate-700 to-orange-500" />
                <div className="flex justify-between text-slate-400">
                  <span>Втягивание (−)</span>
                  <span>Нейтр.</span>
                  <span>Надувание (+)</span>
                </div>
              </div>
            ) : selectedMap === 'shadow' ? (
              <div className="flex items-center justify-between text-slate-300">
                <span className="flex items-center gap-1">
                  <span className="w-2 h-2 rounded-xs bg-violet-600" /> Тень во рту
                </span>
                <span className="text-slate-400">
                  Кожа {m?.skinLuminance ?? 0} / Рот {m?.oralCavityLuminance ?? 0}
                </span>
              </div>
            ) : selectedMap === 'normals' ? (
              <div className="flex items-center justify-between text-slate-400 font-mono">
                <span className="text-rose-400">R: ±X</span>
                <span className="text-emerald-400">G: ±Y</span>
                <span className="text-sky-400">B: +Z (к камере)</span>
              </div>
            ) : (
              <div className="space-y-1">
                <div className="h-1.5 rounded-full bg-gradient-to-r from-indigo-950 via-fuchsia-600 via-orange-500 to-amber-200" />
                <div className="flex justify-between text-slate-400">
                  <span>Глубже / тень</span>
                  <span>Ближе к камере</span>
                </div>
              </div>
            )}
          </div>

          {/* Action Buttons */}
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={handleCalibrateClick}
              disabled={!mapsEnabled || !hasFace || !opticalMaps}
              className={`flex-1 flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px] font-semibold border transition cursor-pointer disabled:opacity-40 ${
                calibratedFlash
                  ? 'bg-emerald-500/25 text-emerald-200 border-emerald-400/50'
                  : 'bg-slate-800/80 hover:bg-slate-700 text-slate-200 border-slate-700/80'
              }`}
              title="Запомнить спокойное лицо как нулевой рельеф (отсеивает статичные складки и калибрует щёки и морщины)"
            >
              {calibratedFlash ? (
                <>
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                  <span>База снята</span>
                </>
              ) : (
                <>
                  <Target className="w-3.5 h-3.5 text-cyan-400" />
                  <span>Нейтр. рельеф</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={onResetBaseline}
              disabled={!mapsEnabled}
              aria-label="Сбросить базу нейтрального рельефа"
              className="p-1.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 text-slate-400 hover:text-white border border-slate-700/80 transition cursor-pointer disabled:opacity-40"
              title="Сбросить базу нейтрального рельефа"
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>

            <button
              type="button"
              onClick={handleExportPng}
              disabled={!mapsEnabled || !hasFace || !opticalMaps}
              aria-label="Сохранить текущую оптическую карту в PNG"
              className="p-1.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 text-slate-300 hover:text-white border border-slate-700/80 transition cursor-pointer disabled:opacity-40"
              title="Сохранить текущую оптическую карту в PNG"
            >
              <Download className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Right Side: Live Quantitative Measurements */}
        <div className="space-y-2">
          {/* Dynamic Wrinkles & Complex Grimaces Group */}
          <div className="bg-slate-950/60 border border-slate-800/90 rounded-xl p-2.5 space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold text-amber-200">
                Морщины и сложные гримасы
              </span>
              <span className="text-[10px] font-mono text-amber-400">
                Гримаса: {formatPct(w?.grimaceIntensity ?? 0)}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-x-2.5 gap-y-1.5">
              <MetricBar
                label="Лоб (удивление)"
                value={w?.foreheadWrinkles ?? 0}
                barClass="bg-gradient-to-r from-amber-500 to-yellow-300"
              />
              <MetricBar
                label="Межбровье (хмур.)"
                value={w?.glabellaFurrow ?? 0}
                barClass="bg-gradient-to-r from-orange-500 to-amber-400"
              />
              <MetricBar
                label="Переносица (нос)"
                value={w?.noseBridgeWrinkles ?? 0}
                barClass="bg-gradient-to-r from-rose-500 to-amber-400"
              />
              <MetricBar
                label="Подбородок"
                value={w?.chinDimple ?? 0}
                barClass="bg-gradient-to-r from-amber-600 to-amber-400"
              />
              <MetricBar
                label="Глаза Л / П"
                value={Math.max(displayCrowsL, displayCrowsR)}
                barClass="bg-gradient-to-r from-yellow-500 to-amber-300"
              />
              <MetricBar
                label="Носогубки Л / П"
                value={Math.max(displayNasoL, displayNasoR)}
                barClass="bg-gradient-to-r from-orange-500 to-yellow-400"
              />
            </div>
          </div>

          {/* Cheek Inflation & Suction Group */}
          <div className="bg-slate-950/60 border border-slate-800/90 rounded-xl p-2.5 space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold text-slate-200">
                Щёки (надувание / втягивание)
              </span>
              <span
                className={`text-[10px] font-mono ${
                  m?.baselineCalibrated ? 'text-emerald-400' : 'text-amber-400'
                }`}
              >
                {m?.baselineCalibrated ? 'База готова' : 'Ожидание базы'}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-x-2.5 gap-y-1.5">
              <MetricBar
                label="Надув Л"
                value={displayCheekPuffL}
                barClass="bg-gradient-to-r from-amber-500 to-orange-400"
              />
              <MetricBar
                label="Надув П"
                value={displayCheekPuffR}
                barClass="bg-gradient-to-r from-amber-500 to-orange-400"
              />
              <MetricBar
                label="Втягив. Л"
                value={displayCheekSuckL}
                barClass="bg-gradient-to-r from-sky-500 to-cyan-400"
              />
              <MetricBar
                label="Втягив. П"
                value={displayCheekSuckR}
                barClass="bg-gradient-to-r from-sky-500 to-cyan-400"
              />
            </div>
          </div>

          {/* Oral Cavity Depth, Shadow, Teeth & BFS 5-DOF Tongue Group */}
          <div className="bg-slate-950/60 border border-slate-800/90 rounded-xl p-2.5 space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold text-slate-200">
                Рот, тень и оценка положения языка
              </span>
              <span className="text-[10px] font-mono text-slate-400">
                Язык: {m?.tongue5Dof.blobPixels ?? 0}px ({formatPct(m?.tongue5Dof.confidence ?? 0)})
              </span>
            </div>

            <div className="grid grid-cols-2 gap-x-2.5 gap-y-1.5">
              <MetricBar
                label="Глубина рта"
                value={m?.mouthOpenDepth ?? 0}
                barClass="bg-gradient-to-r from-violet-500 to-fuchsia-400"
              />
              <MetricBar
                label="Тень во рту"
                value={m?.mouthShadowDensity ?? 0}
                barClass="bg-gradient-to-r from-indigo-500 to-violet-400"
              />
              <MetricBar
                label="Зубы"
                value={m?.teethVisibility ?? 0}
                barClass="bg-gradient-to-r from-slate-300 to-sky-200"
              />
              <MetricBar
                label="Выступ губ"
                value={m?.lipProtrusion ?? 0}
                barClass="bg-gradient-to-r from-amber-500 to-yellow-400"
              />
              <MetricBar
                label="Язык (вылет)"
                value={m?.tongue5Dof.out ?? 0}
                barClass="bg-gradient-to-r from-rose-500 to-pink-400"
              />
              <MetricBar
                label="Вниз / Вверх"
                value={Math.max(m?.tongue5Dof.down ?? 0, m?.tongue5Dof.up ?? 0)}
                barClass="bg-gradient-to-r from-rose-600 to-rose-400"
              />
            </div>
          </div>

          {/* Camera Projection Selector */}
          <div className="bg-slate-950/60 border border-slate-800/90 rounded-xl p-2">
            <div className="flex items-center gap-1.5 text-[10px] text-slate-400 mb-1.5">
              <Eye className="w-3 h-3 text-cyan-400 shrink-0" />
              <span className="font-semibold text-slate-300">Проекция карты на камеру:</span>
            </div>
            <div className="grid grid-cols-4 gap-1">
              {OVERLAY_OPTIONS.map((opt) => {
                const active = cameraOverlayMap === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => onCameraOverlayMapChange(opt.id)}
                    className={`px-1 py-1 rounded-md text-[10px] font-medium border transition cursor-pointer disabled:opacity-40 ${
                      active
                        ? 'bg-cyan-500/20 text-cyan-200 border-cyan-400/50'
                        : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>
      </>}
    </section>
  );
};

interface MetricBarProps {
  label: string;
  value: number;
  barClass: string;
}

const MetricBar: React.FC<MetricBarProps> = ({ label, value, barClass }) => {
  const clamped = Math.max(0, Math.min(1, value));
  return (
    <div>
      <div className="flex items-center justify-between text-[10px] mb-0.5">
        <span className="text-slate-400 truncate pr-1">{label}</span>
        <span className="font-mono font-semibold text-slate-200">{formatPct(clamped)}</span>
      </div>
      <div className="w-full h-1.5 bg-slate-800/90 rounded-full overflow-hidden">
        <div
          className={`h-full rounded-full transition-[width] duration-75 ${barClass}`}
          style={{ width: `${Math.round(clamped * 100)}%` }}
        />
      </div>
    </div>
  );
};
