import {
  ChevronLeft,
  ChevronRight,
  Crosshair,
  RotateCcw,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { ProPBRViewThumb } from '../types/studio';

interface CameraFrameModalProps {
  views: ProPBRViewThumb[];
  initialIndex: number;
  onClose: () => void;
  onAimCamera: (
    dir: [number, number, number],
    target?: [number, number, number],
    span?: number,
  ) => void;
}

type FrameDisplayMode = 'painted' | 'clay' | 'split';

const ZOOM_PRESETS = [1, 2, 3, 4] as const;

export function CameraFrameModal({
  views,
  initialIndex,
  onClose,
  onAimCamera,
}: CameraFrameModalProps) {
  const [index, setIndex] = useState(() => Math.max(0, Math.min(views.length - 1, initialIndex)));
  const [segmentFilter, setSegmentFilter] = useState<string>('ALL');
  const [mode, setMode] = useState<FrameDisplayMode>('painted');
  const [zoom, setZoom] = useState<number>(1);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const dragRef = useRef<{ active: boolean; startX: number; startY: number; origX: number; origY: number }>({
    active: false,
    startX: 0,
    startY: 0,
    origX: 0,
    origY: 0,
  });

  const segments = useMemo(() => {
    const uniq: string[] = [];
    for (const v of views) {
      const seg = v.segment || 'Full Model';
      if (!uniq.includes(seg)) uniq.push(seg);
    }
    return uniq;
  }, [views]);

  const filteredEntries = useMemo(() => {
    return views
      .map((v, origIdx) => ({ v, origIdx }))
      .filter(({ v }) => segmentFilter === 'ALL' || (v.segment || 'Full Model') === segmentFilter);
  }, [views, segmentFilter]);

  const view = views[index];

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      } else if (e.key === 'ArrowLeft') {
        setIndex((i) => (i - 1 + views.length) % views.length);
      } else if (e.key === 'ArrowRight') {
        setIndex((i) => (i + 1) % views.length);
      } else if (e.key === '+' || e.key === '=') {
        setZoom((z) => Math.min(5, Number((z + 0.5).toFixed(2))));
      } else if (e.key === '-' || e.key === '_') {
        setZoom((z) => {
          const next = Math.max(1, Number((z - 0.5).toFixed(2)));
          if (next <= 1) setPan({ x: 0, y: 0 });
          return next;
        });
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, views.length]);

  if (!view) return null;

  const setZoomClamped = (nextZoom: number) => {
    const clamped = Math.max(1, Math.min(5, Number(nextZoom.toFixed(2))));
    setZoom(clamped);
    if (clamped <= 1) setPan({ x: 0, y: 0 });
  };

  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (zoom <= 1) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      origX: pan.x,
      origY: pan.y,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    setPan({
      x: Math.max(-520, Math.min(520, dragRef.current.origX + dx)),
      y: Math.max(-520, Math.min(520, dragRef.current.origY + dy)),
    });
  };

  const handlePointerUp = () => {
    dragRef.current.active = false;
  };

  const handleWheel = (e: React.WheelEvent<HTMLDivElement>) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.35 : -0.35;
    setZoomClamped(zoom + delta);
  };

  const imgTransform = {
    transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
    transformOrigin: 'center center',
    imageRendering: 'auto' as const,
  };

  const isMacro = (view.macroZoom ?? 1) > 1.25;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Camera frame ${view.label}`}
      data-testid="camera-frame-modal"
      className="fixed inset-0 z-50 bg-black/80 backdrop-blur-xs flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl max-h-[92vh] rounded-lg bg-bb-panel border border-bb-line shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="px-4 py-2.5 border-b border-bb-line bg-bb-ground flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2 min-w-0 flex-wrap">
            <span className="text-sm font-semibold text-bb-paper truncate">
              {view.label}
            </span>
            <span className="text-xs font-mono text-bb-muted">
              #{index + 1} / {views.length}
            </span>
            {view.segment && view.segment !== 'Full Model' && (
              <span
                data-testid="modal-segment-badge"
                className="px-1.5 py-0.5 rounded bg-bb-field border border-[#2C4568] text-xs font-medium text-[#7FC4FF]"
              >
                {view.segment}
              </span>
            )}
            {isMacro && (
              <span
                data-testid="modal-macro-badge"
                className="px-1.5 py-0.5 rounded bg-[#152920] border border-[#24543F] text-xs font-mono text-[#4BE09B]"
              >
                Macro {view.macroZoom}× · {view.resolution ?? 512}px
              </span>
            )}
            {!isMacro && view.resolution && (
              <span className="px-1.5 py-0.5 rounded bg-bb-field border border-bb-line text-xs font-mono text-[#B7C3D8]">
                {view.resolution}×{view.resolution}px
              </span>
            )}
            {view.isBlindSpotCam && (
              <span className="px-1.5 py-0.5 rounded bg-[#2C2312] border border-[#5B451B] text-xs font-medium text-bb-link">
                Blind-Spot Cam
              </span>
            )}
            <span className="hidden md:inline text-xs font-mono text-bb-muted">
              Valid {view.validPct}% · ΔL {view.dL >= 0 ? '+' : ''}
              {view.dL}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="btn-modal-aim-viewport"
              onClick={() => {
                onAimCamera(view.direction, view.target, view.span);
                onClose();
              }}
              className="h-7 px-2.5 rounded bg-bb-link hover:bg-bb-hover text-[#0F1115] font-semibold text-xs flex items-center gap-1.5 cursor-pointer"
            >
              <Crosshair className="w-3.5 h-3.5" />
              <span>Навести 3D-вьюпорт</span>
            </button>
            <button
              type="button"
              data-testid="btn-close-camera-modal"
              aria-label="Close camera preview"
              onClick={onClose}
              className="h-7 w-7 rounded bg-bb-field hover:bg-bb-field border border-bb-line text-[#B8C2D4] hover:text-white flex items-center justify-center cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Toolbar: Mode + Zoom Controls */}
        <div className="px-4 py-2 border-b border-bb-line bg-bb-panel flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-1 bg-bb-ground border border-bb-line rounded p-0.5">
            {(
              [
                ['painted', 'Textured / Paint'],
                ['clay', 'Clay + AO'],
                ['split', 'Split Compare'],
              ] as [FrameDisplayMode, string][]
            ).map(([m, label]) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`px-2 py-1 rounded text-xs font-medium cursor-pointer transition-colors ${
                  mode === m
                    ? 'bg-bb-field text-white'
                    : 'text-bb-muted hover:text-bb-paper'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              aria-label="Zoom out"
              onClick={() => setZoomClamped(zoom - 0.5)}
              disabled={zoom <= 1}
              className="h-7 w-7 rounded bg-bb-ground border border-bb-line text-bb-paper hover:text-white disabled:opacity-40 flex items-center justify-center cursor-pointer"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <div className="flex items-center gap-0.5 bg-bb-ground border border-bb-line rounded p-0.5">
              {ZOOM_PRESETS.map((z) => (
                <button
                  key={z}
                  type="button"
                  data-testid={`btn-modal-zoom-${z}x`}
                  onClick={() => setZoomClamped(z)}
                  className={`px-1.5 py-0.5 rounded text-xs font-mono cursor-pointer transition-colors ${
                    Math.abs(zoom - z) < 0.05
                      ? 'bg-bb-link text-[#0F1115] font-semibold'
                      : 'text-bb-muted hover:text-white'
                  }`}
                >
                  {z}×
                </button>
              ))}
            </div>
            <button
              type="button"
              aria-label="Zoom in"
              onClick={() => setZoomClamped(zoom + 0.5)}
              disabled={zoom >= 5}
              className="h-7 w-7 rounded bg-bb-ground border border-bb-line text-bb-paper hover:text-white disabled:opacity-40 flex items-center justify-center cursor-pointer"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              aria-label="Reset zoom and pan"
              onClick={resetView}
              className="h-7 px-2 rounded bg-bb-ground border border-bb-line text-xs text-[#AEB8CA] hover:text-white flex items-center gap-1 cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" />
              <span className="font-mono">{zoom.toFixed(1)}×</span>
            </button>
          </div>
        </div>

        {/* Zoomable / Pannable Image Canvas */}
        <div
          className={`relative flex-1 min-h-[340px] max-h-[58vh] bg-bb-ground overflow-hidden flex items-center justify-center select-none ${
            zoom > 1 ? 'cursor-grab active:cursor-grabbing' : 'cursor-zoom-in'
          }`}
          onWheel={handleWheel}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          onDoubleClick={() => setZoomClamped(zoom > 1.2 ? 1 : 2.5)}
        >
          {mode === 'split' ? (
            <div className="grid grid-cols-2 gap-3 p-4 w-full h-full items-center justify-items-center">
              <div className="relative w-full h-full flex items-center justify-center overflow-hidden rounded border border-bb-line bg-bb-ground">
                {view.paintedDataUrl && (
                  <img
                    src={view.paintedDataUrl}
                    alt={`${view.label} painted`}
                    draggable={false}
                    style={imgTransform}
                    className="max-h-[50vh] max-w-full object-contain transition-transform duration-75"
                  />
                )}
                <span className="absolute top-2 left-2 px-1.5 py-0.5 rounded bg-black/70 text-xs font-mono text-bb-paper">
                  Textured / Paint
                </span>
              </div>
              <div className="relative w-full h-full flex items-center justify-center overflow-hidden rounded border border-bb-line bg-bb-ground">
                {view.clayDataUrl && (
                  <img
                    src={view.clayDataUrl}
                    alt={`${view.label} clay`}
                    draggable={false}
                    style={imgTransform}
                    className="max-h-[50vh] max-w-full object-contain transition-transform duration-75"
                  />
                )}
                <span className="absolute top-2 left-2 px-1.5 py-0.5 rounded bg-black/70 text-xs font-mono text-bb-paper">
                  Clay + AO
                </span>
              </div>
            </div>
          ) : (
            <img
              src={mode === 'clay' ? view.clayDataUrl : view.paintedDataUrl}
              alt={`${view.label} ${mode}`}
              draggable={false}
              style={imgTransform}
              className="max-h-[54vh] max-w-[90%] object-contain rounded shadow-lg transition-transform duration-75"
            />
          )}

          {/* Prev / Next Overlay Buttons */}
          {views.length > 1 && (
            <>
              <button
                type="button"
                aria-label="Previous camera frame"
                onClick={() => setIndex((i) => (i - 1 + views.length) % views.length)}
                className="absolute left-3 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-bb-panel/90 hover:bg-bb-field border border-bb-line text-bb-paper flex items-center justify-center cursor-pointer"
              >
                <ChevronLeft className="w-5 h-5" />
              </button>
              <button
                type="button"
                aria-label="Next camera frame"
                onClick={() => setIndex((i) => (i + 1) % views.length)}
                className="absolute right-3 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-bb-panel/90 hover:bg-bb-field border border-bb-line text-bb-paper flex items-center justify-center cursor-pointer"
              >
                <ChevronRight className="w-5 h-5" />
              </button>
            </>
          )}

          <div className="absolute bottom-2 right-3 px-2 py-0.5 rounded bg-black/65 text-xs text-bb-muted pointer-events-none">
            Колесо мыши / двойной клик — зум · Перетаскивание — панорама · ←/→ — кадры
          </div>
        </div>

        {/* Segment Filter Strip (when macro capsule swarm has multiple segments) */}
        {segments.length > 1 && (
          <div className="px-3 py-1.5 border-t border-bb-line bg-bb-panel flex items-center gap-1 overflow-x-auto">
            <button
              type="button"
              onClick={() => setSegmentFilter('ALL')}
              className={`shrink-0 px-2 py-0.5 rounded text-xs font-medium cursor-pointer transition-colors ${
                segmentFilter === 'ALL'
                  ? 'bg-bb-link text-[#0F1115] font-semibold'
                  : 'bg-bb-field text-bb-muted hover:text-white'
              }`}
            >
              All ({views.length})
            </button>
            {segments.map((seg) => {
              const count = views.filter((v) => (v.segment || 'Full Model') === seg).length;
              return (
                <button
                  key={seg}
                  type="button"
                  onClick={() => {
                    setSegmentFilter(seg);
                    const firstIdx = views.findIndex((v) => (v.segment || 'Full Model') === seg);
                    if (firstIdx >= 0) setIndex(firstIdx);
                  }}
                  className={`shrink-0 px-2 py-0.5 rounded text-xs font-medium cursor-pointer transition-colors ${
                    segmentFilter === seg
                      ? 'bg-bb-link text-[#0F1115] font-semibold'
                      : 'bg-bb-field text-bb-muted hover:text-white'
                  }`}
                >
                  {seg} ({count})
                </button>
              );
            })}
          </div>
        )}

        {/* Bottom Filmstrip for Quick Camera Switching */}
        <div className="px-3 py-2 border-t border-bb-line bg-bb-ground flex items-center gap-1.5 overflow-x-auto">
          {filteredEntries.map(({ v, origIdx }) => {
            const active = origIdx === index;
            return (
              <button
                key={`${v.name}-${origIdx}`}
                type="button"
                onClick={() => setIndex(origIdx)}
                className={`shrink-0 w-16 rounded p-1 border transition-colors cursor-pointer ${
                  active
                    ? 'bg-bb-field border-bb-link'
                    : 'bg-bb-panel border-bb-line hover:border-[#42506B]'
                }`}
              >
                {v.paintedDataUrl && (
                  <img
                    src={v.paintedDataUrl}
                    alt={v.label}
                    className="w-full aspect-square object-cover rounded-xs"
                  />
                )}
                <div className="text-xs text-center text-[#B8C2D4] truncate mt-0.5">
                  {v.label}
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
