import { X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { CompositedPBRMaps } from '../engine/layerCompositor';
import type { MeshBundle } from '../types/studio';

interface UVInspector2DProps {
  bundle: MeshBundle;
  activePartIndices?: number[];
  maps: CompositedPBRMaps | null;
  textureVersion?: number;
  curvatureCanvas: HTMLCanvasElement | null;
  anomalyCanvas?: HTMLCanvasElement | null;
  canPaint: boolean;
  onPaintUV: (u: number, v: number, isStart: boolean) => void;
  onEndStroke: () => void;
  onClose: () => void;
}

type UVBackdrop =
  | 'baseColor'
  | 'normal'
  | 'roughness'
  | 'metallic'
  | 'ao'
  | 'emission'
  | 'curvature'
  | 'anomaly'
  | 'checker';

export function UVInspector2D({
  bundle,
  activePartIndices,
  maps,
  textureVersion = 0,
  curvatureCanvas,
  anomalyCanvas,
  canPaint,
  onPaintUV,
  onEndStroke,
  onClose,
}: UVInspector2DProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wireCacheRef = useRef<HTMLCanvasElement | null>(null);
  const paintingRef = useRef(false);
  const [backdrop, setBackdrop] = useState<UVBackdrop>('baseColor');
  const [showWireframe, setShowWireframe] = useState(true);

  // Cache wireframe overlay on an offscreen canvas so 50K+ triangles never redraw on every paint dab
  useEffect(() => {
    const size = 512;
    const off = document.createElement('canvas');
    off.width = size;
    off.height = size;
    const wctx = off.getContext('2d');
    if (wctx) {
      const partList =
        activePartIndices && activePartIndices.length > 0
          ? activePartIndices.map((idx) => bundle.parts[idx]).filter(Boolean)
          : bundle.parts;
      wctx.strokeStyle = 'rgba(229, 160, 13, 0.58)';
      wctx.lineWidth = 0.85;
      for (const part of partList) {
        const uv = part.uvs;
        const idx = part.indices;
        wctx.beginPath();
        for (let t = 0; t < idx.length; t += 3) {
          const i0 = idx[t], i1 = idx[t + 1], i2 = idx[t + 2];
          const x0 = uv[i0 * 2] * size, y0 = (1 - uv[i0 * 2 + 1]) * size;
          const x1 = uv[i1 * 2] * size, y1 = (1 - uv[i1 * 2 + 1]) * size;
          const x2 = uv[i2 * 2] * size, y2 = (1 - uv[i2 * 2 + 1]) * size;
          wctx.moveTo(x0, y0);
          wctx.lineTo(x1, y1);
          wctx.lineTo(x2, y2);
          wctx.closePath();
        }
        wctx.stroke();
      }
    }
    wireCacheRef.current = off;
  }, [bundle, activePartIndices]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const size = canvas.width;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.fillStyle = '#0D1016';
    ctx.fillRect(0, 0, size, size);

    if (backdrop === 'checker') {
      const cells = 16;
      const step = size / cells;
      for (let y = 0; y < cells; y++) {
        for (let x = 0; x < cells; x++) {
          ctx.fillStyle = (x + y) % 2 === 0 ? '#1C212C' : '#2C3343';
          ctx.fillRect(x * step, y * step, step, step);
        }
      }
    } else if (backdrop === 'curvature' && curvatureCanvas) {
      ctx.drawImage(curvatureCanvas, 0, 0, size, size);
    } else if (backdrop === 'anomaly' && anomalyCanvas) {
      ctx.drawImage(anomalyCanvas, 0, 0, size, size);
    } else if (maps) {
      const src =
        backdrop === 'baseColor'
          ? maps.baseColor
          : backdrop === 'normal'
            ? maps.normal
            : backdrop === 'roughness'
              ? maps.roughness
              : backdrop === 'metallic'
                ? maps.metallic
                : backdrop === 'emission'
                  ? maps.emission
                  : maps.ao;
      ctx.drawImage(src, 0, 0, size, size);
    }

    if (showWireframe && wireCacheRef.current) {
      ctx.drawImage(wireCacheRef.current, 0, 0, size, size);
    }
  }, [bundle, activePartIndices, maps, textureVersion, curvatureCanvas, anomalyCanvas, backdrop, showWireframe]);

  const computeUv = (e: React.PointerEvent<HTMLCanvasElement>): [number, number] | null => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    const u = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const v = Math.max(0, Math.min(1, 1 - (e.clientY - rect.top) / rect.height));
    return [u, v];
  };

  return (
    <div
      data-testid="uv-inspector-2d"
      className="absolute top-3 left-3 z-20 w-[300px] sm:w-[330px] rounded-md bg-bb-panel/95 border border-bb-line shadow-xl overflow-hidden flex flex-col"
    >
      <div className="px-2.5 py-1.5 border-b border-bb-line flex items-center justify-between gap-2">
        <span className="text-xs font-semibold text-bb-paper">2D UV Atlas Inspector</span>
        <div className="flex items-center gap-1.5">
          <select
            value={backdrop}
            onChange={(e) => setBackdrop(e.target.value as UVBackdrop)}
            className="h-6 px-1.5 rounded bg-bb-ground border border-bb-line text-xs text-bb-paper"
          >
            <option value="baseColor">BaseColor</option>
            <option value="normal">Normal</option>
            <option value="roughness">Roughness</option>
            <option value="metallic">Metallic</option>
            <option value="ao">Mesh AO</option>
            <option value="emission">Emission</option>
            <option value="curvature">Curvature</option>
            <option value="anomaly">Surface Anomaly</option>
            <option value="checker">UV Grid</option>
          </select>
          <button
            type="button"
            onClick={() => setShowWireframe((s) => !s)}
            className={`h-6 px-1.5 rounded text-xs border cursor-pointer ${
              showWireframe
                ? 'bg-bb-field border-bb-link/60 text-bb-paper'
                : 'bg-bb-ground border-bb-line text-bb-muted'
            }`}
          >
            Wire
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close 2D UV Inspector"
            className="h-6 w-6 rounded flex items-center justify-center text-bb-muted hover:text-white hover:bg-bb-field cursor-pointer"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <div className="p-2 bg-bb-ground">
        <canvas
          ref={canvasRef}
          width={512}
          height={512}
          onPointerDown={(e) => {
            if (!canPaint) return;
            const uv = computeUv(e);
            if (!uv) return;
            paintingRef.current = true;
            e.currentTarget.setPointerCapture(e.pointerId);
            onPaintUV(uv[0], uv[1], true);
          }}
          onPointerMove={(e) => {
            if (!paintingRef.current || !canPaint) return;
            const uv = computeUv(e);
            if (!uv) return;
            onPaintUV(uv[0], uv[1], false);
          }}
          onPointerUp={() => {
            if (paintingRef.current) {
              paintingRef.current = false;
              onEndStroke();
            }
          }}
          onPointerCancel={() => {
            if (paintingRef.current) {
              paintingRef.current = false;
              onEndStroke();
            }
          }}
          className={`w-full aspect-square rounded border border-bb-line block ${
            canPaint ? 'cursor-crosshair' : 'cursor-default'
          }`}
        />
        <div className="mt-1.5 flex items-center justify-between text-xs text-bb-muted">
          <span>Parts: {bundle.parts.length} · Tris: {bundle.totalTriangles.toLocaleString()}</span>
          <span className="text-bb-link">
            {canPaint ? 'Click/drag to paint UV' : 'Select 3D Paint to draw'}
          </span>
        </div>
      </div>
    </div>
  );
}
