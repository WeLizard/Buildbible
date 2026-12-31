import type { BrushSettings, CurvatureMaskChannel, CurvatureMaskChannels } from '../types/studio';
import type { UVGeometryBuffers } from './proPbrPainter';

export const DEFAULT_CURVATURE_MASK_CHANNELS: CurvatureMaskChannels = {
  albedo: true,
  roughness: true,
  metallic: true,
  normal: true,
};

export interface CurvatureBrushMaskConfig {
  enabled: boolean;
  sensitivity: number; // 0.1..1.0 (higher = stricter stopping at gentler edges/folds)
  hardness: number;    // 1.0..6.0 (edge-stop falloff sharpness)
  channelExclusionEnabled?: boolean; // when true, honor per-channel mask flags below
  channels?: CurvatureMaskChannels;  // true = apply curvature masking, false = excluded (unmasked)
}

export const DEFAULT_CURVATURE_BRUSH_MASK: CurvatureBrushMaskConfig = {
  enabled: false,
  sensitivity: 0.55,
  hardness: 3.2,
  channelExclusionEnabled: false,
  channels: { ...DEFAULT_CURVATURE_MASK_CHANNELS },
};

/**
 * Returns true if curvature-based brush masking should be applied to the given PBR channel.
 * When channelExclusionEnabled is false, all channels receive curvature masking whenever enabled is true.
 * When channelExclusionEnabled is true, only channels with channels[channel] === true are masked;
 * excluded channels (false) paint freely across hard edges and sharp geometry folds.
 */
export function shouldMaskChannel(
  config: CurvatureBrushMaskConfig | null | undefined,
  channel: CurvatureMaskChannel,
): boolean {
  if (!config?.enabled) return false;
  if (!config.channelExclusionEnabled) return true;
  if (!config.channels) return true;
  return Boolean(config.channels[channel]);
}

function clamp(v: number, lo: number, hi: number): number {
  return v < lo ? lo : v > hi ? hi : v;
}

function hexToRgb(hex: string): [number, number, number] {
  const c = hex.replace('#', '');
  const n = parseInt(c.length === 3 ? c.split('').map((x) => x + x).join('') : c, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/**
 * Computes a dynamic [0..1] brush mask weight for painting at (targetU, targetV)
 * given the brush stroke center (seedU, seedV) and the pre-baked UV curvature/normal/part buffers.
 *
 * Marches a line-of-sight ray in UV space from seed -> target so paint cannot jump OVER
 * a hard edge, sharp convex bevel, concave crease fold, or part boundary even when the
 * brush radius is wider than the crease itself.
 */
export function computeCurvatureMaskWeight(
  uvGeo: UVGeometryBuffers,
  seedU: number,
  seedV: number,
  targetU: number,
  targetV: number,
  config: CurvatureBrushMaskConfig,
): number {
  if (!config.enabled) return 1.0;

  const gRes = uvGeo.res;
  const gResM1 = gRes - 1;
  const sx = clamp(Math.round(seedU * gResM1), 0, gResM1);
  const sy = clamp(Math.round((1 - seedV) * gResM1), 0, gResM1);
  const tx = clamp(Math.round(targetU * gResM1), 0, gResM1);
  const ty = clamp(Math.round((1 - targetV) * gResM1), 0, gResM1);

  const sIdx = sy * gRes + sx;
  const tIdx = ty * gRes + tx;

  if (!uvGeo.valMask[sIdx] || !uvGeo.valMask[tIdx]) {
    return uvGeo.valMask[tIdx] ? 1.0 : 0.0;
  }

  const seedPart = uvGeo.partId[sIdx];
  const targetPart = uvGeo.partId[tIdx];
  if (seedPart !== 255 && targetPart !== 255 && seedPart !== targetPart) {
    return 0.0;
  }

  const sensitivity = clamp(config.sensitivity, 0.1, 1.0);
  const hardness = clamp(config.hardness, 1.0, 6.0);

  // Curvature ridge/fold threshold: higher sensitivity = lower curvature needed to block paint bleed
  const edgeThreshold = 0.08 + (1.0 - sensitivity) * 0.52; // [0.08 .. 0.55]
  const normalCosThreshold = 0.30 + sensitivity * 0.62;    // [0.36 .. 0.92]

  const seedCurv = uvGeo.curv[sIdx];
  const seedAbsCurv = Math.abs(seedCurv);
  const snx = uvGeo.N[sIdx * 3];
  const sny = uvGeo.N[sIdx * 3 + 1];
  const snz = uvGeo.N[sIdx * 3 + 2];
  const hasSeedNormal = snx * snx + sny * sny + snz * snz > 0.25;

  const dx = tx - sx;
  const dy = ty - sy;
  const distPx = Math.hypot(dx, dy);
  const steps = clamp(Math.ceil(distPx), 1, 12);

  let maxExcess = 0;

  for (let k = 1; k <= steps; k++) {
    const frac = k / steps;
    const gx = clamp(Math.round(sx + dx * frac), 0, gResM1);
    const gy = clamp(Math.round(sy + dy * frac), 0, gResM1);
    const idx = gy * gRes + gx;

    // Stop at UV island boundary gaps (don't leap across empty UV gutter onto another island)
    if (!uvGeo.valMask[idx]) {
      return 0.0;
    }

    // Stop at part-ID boundary
    const pId = uvGeo.partId[idx];
    if (seedPart !== 255 && pId !== 255 && pId !== seedPart) {
      return 0.0;
    }

    const curv = uvGeo.curv[idx];
    const absCurv = Math.abs(curv);

    // 1. Curvature difference relative to seed (stops bleeding from flat face onto edge or across polarity flip)
    const curvJump = Math.abs(curv - seedCurv);
    if (curvJump > edgeThreshold) {
      const ex = (curvJump - edgeThreshold) / Math.max(0.12, 1.0 - edgeThreshold);
      if (ex > maxExcess) maxExcess = ex;
    }

    // 2. Ridge / crease barrier crossing: if seed is on a smooth surface and ray crosses a sharp ridge/fold
    if (seedAbsCurv < edgeThreshold * 0.85 && absCurv > edgeThreshold) {
      const ex = (absCurv - edgeThreshold) / Math.max(0.12, 1.0 - edgeThreshold);
      if (ex > maxExcess) maxExcess = ex;
    }

    // 3. Sharp geometric normal fold barrier (catches 90° hard edges even when curvature smooths slightly)
    if (hasSeedNormal) {
      const nx = uvGeo.N[idx * 3];
      const ny = uvGeo.N[idx * 3 + 1];
      const nz = uvGeo.N[idx * 3 + 2];
      if (nx * nx + ny * ny + nz * nz > 0.25) {
        const ndot = snx * nx + sny * ny + snz * nz;
        if (ndot < normalCosThreshold) {
          const ex = ((normalCosThreshold - ndot) / Math.max(0.12, normalCosThreshold)) * 1.45;
          if (ex > maxExcess) maxExcess = ex;
        }
      }
    }

    if (maxExcess >= 1.5) return 0.0;
  }

  if (maxExcess <= 0) return 1.0;
  const w = Math.exp(-maxExcess * (4.0 + hardness * 3.8));
  return w < 0.015 ? 0.0 : w;
}

function blendRgbaPixel(
  rgba: Uint8ClampedArray,
  i4: number,
  sr: number,
  sg: number,
  sb: number,
  srcA: number,
  eraser: boolean,
): void {
  if (eraser) {
    const curA = rgba[i4 + 3] / 255;
    rgba[i4 + 3] = clamp(Math.round(curA * (1 - srcA) * 255), 0, 255);
    return;
  }
  const dstA = rgba[i4 + 3] / 255;
  const outA = srcA + dstA * (1 - srcA);
  if (outA > 1e-5) {
    const invOut = 1 / outA;
    rgba[i4] = clamp(Math.round((sr * srcA + rgba[i4] * dstA * (1 - srcA)) * invOut), 0, 255);
    rgba[i4 + 1] = clamp(Math.round((sg * srcA + rgba[i4 + 1] * dstA * (1 - srcA)) * invOut), 0, 255);
    rgba[i4 + 2] = clamp(Math.round((sb * srcA + rgba[i4 + 2] * dstA * (1 - srcA)) * invOut), 0, 255);
    rgba[i4 + 3] = clamp(Math.round(outA * 255), 0, 255);
  }
}

/**
 * Computes a tangent-space dome normal RGB for a brush dab pixel at offset (dx, dy) from dab center.
 */
export function computeBrushDomeNormalRgb(
  dx: number,
  dy: number,
  radius: number,
  normalStrength = 0.85,
): [number, number, number] {
  const invR = 1 / Math.max(1e-4, radius);
  const ux = dx * invR;
  const uy = dy * invR;
  const r2 = ux * ux + uy * uy;
  const slope = Math.exp(-r2 * 1.4) * clamp(normalStrength, 0.05, 2.0) * 0.75;
  const nx = -ux * slope;
  const ny = uy * slope; // +Y upward in tangent space
  const nz = 1.0;
  const len = Math.hypot(nx, ny, nz) || 1;
  return [
    clamp(Math.round(((nx / len) * 0.5 + 0.5) * 255), 0, 255),
    clamp(Math.round(((ny / len) * 0.5 + 0.5) * 255), 0, 255),
    clamp(Math.round(((nz / len) * 0.5 + 0.5) * 255), 0, 255),
  ];
}

/**
 * Stamps a brush dab directly into an RGBA pixel buffer with optional dynamic Curvature-Aware Masking.
 * Pure typed-array implementation so it is both unit-testable in Node and fast (<2ms) in Browser Canvas2D.
 */
export function applyCurvatureMaskedDabToRgba(
  rgba: Uint8ClampedArray,
  width: number,
  height: number,
  u: number,
  v: number,
  brush: BrushSettings,
  uvGeo: UVGeometryBuffers | null,
  maskConfig: CurvatureBrushMaskConfig,
): { paintedPixels: number; blockedPixels: number } {
  const [br, bg, bb] = hexToRgb(brush.color);
  const baseOpacity = clamp(brush.opacity, 0.05, 1.0);
  const innerFrac = clamp(brush.hardness, 0.05, 0.98);
  const radius = Math.max(2, (brush.sizePx / 512) * width * 0.5);
  const useMask = Boolean(maskConfig.enabled && uvGeo);

  let paintedPixels = 0;
  let blockedPixels = 0;

  const stampOne = (uu: number, vv: number) => {
    const cx = uu * width;
    const cy = (1 - vv) * height;
    const minX = Math.max(0, Math.floor(cx - radius));
    const maxX = Math.min(width - 1, Math.ceil(cx + radius));
    const minY = Math.max(0, Math.floor(cy - radius));
    const maxY = Math.min(height - 1, Math.ceil(cy + radius));

    for (let py = minY; py <= maxY; py++) {
      const dy = py + 0.5 - cy;
      const row = py * width;
      const targetV = 1 - (py + 0.5) / height;

      for (let px = minX; px <= maxX; px++) {
        const dx = px + 0.5 - cx;
        const dist = Math.hypot(dx, dy);
        if (dist >= radius) continue;

        const normDist = dist / radius;
        const radialFalloff =
          normDist <= innerFrac
            ? 1.0
            : clamp(1.0 - (normDist - innerFrac) / Math.max(1e-4, 1.0 - innerFrac), 0, 1);

        let curvWeight = 1.0;
        if (useMask && uvGeo) {
          const targetU = (px + 0.5) / width;
          curvWeight = computeCurvatureMaskWeight(uvGeo, uu, vv, targetU, targetV, maskConfig);
          if (curvWeight < 0.05) {
            blockedPixels++;
            continue;
          }
        }

        const srcA = radialFalloff * baseOpacity * curvWeight;
        if (srcA <= 0.002) continue;

        blendRgbaPixel(rgba, (row + px) * 4, br, bg, bb, srcA, brush.eraser);
        paintedPixels++;
      }
    }
  };

  stampOne(u, v);
  if (brush.mirrorX) {
    stampOne(1 - u, v);
  }

  return { paintedPixels, blockedPixels };
}

export interface ChannelPaintBuffers {
  albedo?: Uint8ClampedArray | null;
  roughness?: Uint8ClampedArray | null;
  metallic?: Uint8ClampedArray | null;
  normal?: Uint8ClampedArray | null;
}

export interface ChannelPaintValues {
  roughness?: number;
  metallic?: number;
  normalStrength?: number;
}

export interface ChannelPaintStats {
  albedo: { painted: number; blocked: number };
  roughness: { painted: number; blocked: number };
  metallic: { painted: number; blocked: number };
  normal: { painted: number; blocked: number };
}

/**
 * Stamps a single brush dab simultaneously across Albedo, Roughness, Metallic, and Normal RGBA buffers,
 * computing the curvature mask weight at most ONCE per pixel and applying or bypassing it independently
 * per PBR channel according to `shouldMaskChannel(maskConfig, channel)`.
 */
export function applyChannelAwareBrushDabToBuffers(
  buffers: ChannelPaintBuffers,
  width: number,
  height: number,
  u: number,
  v: number,
  brush: BrushSettings,
  uvGeo: UVGeometryBuffers | null,
  maskConfig: CurvatureBrushMaskConfig,
  values: ChannelPaintValues = {},
): ChannelPaintStats {
  const [br, bg, bb] = hexToRgb(brush.color);
  const rByte = clamp(Math.round((values.roughness ?? brush.roughness) * 255), 0, 255);
  const mByte = clamp(Math.round((values.metallic ?? brush.metallic) * 255), 0, 255);
  const normalStrength = values.normalStrength ?? 0.85;
  const baseOpacity = clamp(brush.opacity, 0.05, 1.0);
  const innerFrac = clamp(brush.hardness, 0.05, 0.98);
  const radius = Math.max(2, (brush.sizePx / 512) * width * 0.5);

  const maskAlb = Boolean(uvGeo && shouldMaskChannel(maskConfig, 'albedo'));
  const maskRgh = Boolean(uvGeo && shouldMaskChannel(maskConfig, 'roughness'));
  const maskMet = Boolean(uvGeo && shouldMaskChannel(maskConfig, 'metallic'));
  const maskNrm = Boolean(uvGeo && shouldMaskChannel(maskConfig, 'normal'));
  const needsCurvEval =
    (Boolean(buffers.albedo) && maskAlb) ||
    (Boolean(buffers.roughness) && maskRgh) ||
    (Boolean(buffers.metallic) && maskMet) ||
    (Boolean(buffers.normal) && maskNrm);

  const stats: ChannelPaintStats = {
    albedo: { painted: 0, blocked: 0 },
    roughness: { painted: 0, blocked: 0 },
    metallic: { painted: 0, blocked: 0 },
    normal: { painted: 0, blocked: 0 },
  };

  const stampOne = (uu: number, vv: number) => {
    const cx = uu * width;
    const cy = (1 - vv) * height;
    const minX = Math.max(0, Math.floor(cx - radius));
    const maxX = Math.min(width - 1, Math.ceil(cx + radius));
    const minY = Math.max(0, Math.floor(cy - radius));
    const maxY = Math.min(height - 1, Math.ceil(cy + radius));

    for (let py = minY; py <= maxY; py++) {
      const dy = py + 0.5 - cy;
      const row = py * width;
      const targetV = 1 - (py + 0.5) / height;

      for (let px = minX; px <= maxX; px++) {
        const dx = px + 0.5 - cx;
        const dist = Math.hypot(dx, dy);
        if (dist >= radius) continue;

        const normDist = dist / radius;
        const radialFalloff =
          normDist <= innerFrac
            ? 1.0
            : clamp(1.0 - (normDist - innerFrac) / Math.max(1e-4, 1.0 - innerFrac), 0, 1);

        const baseA = radialFalloff * baseOpacity;
        if (baseA <= 0.002) continue;

        let curvWeight = 1.0;
        if (needsCurvEval && uvGeo) {
          const targetU = (px + 0.5) / width;
          curvWeight = computeCurvatureMaskWeight(uvGeo, uu, vv, targetU, targetV, maskConfig);
        }

        const i4 = (row + px) * 4;

        if (buffers.albedo) {
          const w = maskAlb ? curvWeight : 1.0;
          if (w < 0.05) {
            stats.albedo.blocked++;
          } else {
            blendRgbaPixel(buffers.albedo, i4, br, bg, bb, baseA * w, brush.eraser);
            stats.albedo.painted++;
          }
        }

        if (buffers.roughness) {
          const w = maskRgh ? curvWeight : 1.0;
          if (w < 0.05) {
            stats.roughness.blocked++;
          } else {
            blendRgbaPixel(buffers.roughness, i4, rByte, rByte, rByte, baseA * w, brush.eraser);
            stats.roughness.painted++;
          }
        }

        if (buffers.metallic) {
          const w = maskMet ? curvWeight : 1.0;
          if (w < 0.05) {
            stats.metallic.blocked++;
          } else {
            blendRgbaPixel(buffers.metallic, i4, mByte, mByte, mByte, baseA * w, brush.eraser);
            stats.metallic.painted++;
          }
        }

        if (buffers.normal) {
          const w = maskNrm ? curvWeight : 1.0;
          if (w < 0.05) {
            stats.normal.blocked++;
          } else {
            const [nr, ng, nb] = computeBrushDomeNormalRgb(dx, dy, radius, normalStrength);
            blendRgbaPixel(buffers.normal, i4, nr, ng, nb, baseA * w, brush.eraser);
            stats.normal.painted++;
          }
        }
      }
    }
  };

  stampOne(u, v);
  if (brush.mirrorX) {
    stampOne(1 - u, v);
  }

  return stats;
}
