import type {
  BlendMode,
  BrushSettings,
  ProceduralPattern,
  TextureLayer,
} from '../types/studio';
import type { UVGeometryBuffers } from './proPbrPainter';
import { synthesizeDualScaleNormal } from './proPbrPainter';
import {
  type CurvatureBrushMaskConfig,
  computeBrushDomeNormalRgb,
  computeCurvatureMaskWeight,
  shouldMaskChannel,
} from './curvatureBrushMask';
import { getRegisteredCanvas, isCanvasAssetUrl, registerCanvasAsset } from './textureRegistry';

export interface CompositedPBRMaps {
  res: number;
  baseColor: HTMLCanvasElement;
  normal: HTMLCanvasElement;
  roughness: HTMLCanvasElement;
  metallic: HTMLCanvasElement;
  ao: HTMLCanvasElement;
  orm: HTMLCanvasElement; // glTF standard: R=AO, G=Roughness, B=Metallic (packed on demand or lightweight)
  emission: HTMLCanvasElement;
  hasExplicitNormal: boolean;
  hasExplicitAo: boolean;
}

function clamp(v: number, lo: number, hi: number): number {
  return v < lo ? lo : v > hi ? hi : v;
}

function hexToRgb(hex: string): [number, number, number] {
  const c = hex.replace('#', '');
  const n = parseInt(c.length === 3 ? c.split('').map((x) => x + x).join('') : c, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function hash2d(x: number, y: number): number {
  const h = Math.sin(x * 127.1 + y * 311.7) * 43758.5453123;
  return h - Math.floor(h);
}

function valueNoise(x: number, y: number): number {
  const xi = Math.floor(x);
  const yi = Math.floor(y);
  const xf = x - xi;
  const yf = y - yi;
  const u = xf * xf * (3 - 2 * xf);
  const v = yf * yf * (3 - 2 * yf);
  const a = hash2d(xi, yi);
  const b = hash2d(xi + 1, yi);
  const c = hash2d(xi, yi + 1);
  const d = hash2d(xi + 1, yi + 1);
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}

function evalProceduralPattern(pattern: ProceduralPattern, u: number, v: number, scale: number): number {
  const sx = u * scale;
  const sy = v * scale;
  switch (pattern) {
    case 'brushed-metal': {
      const streak = valueNoise(sx * 0.8, sy * 16.0);
      const fine = valueNoise(sx * 2.0, sy * 44.0);
      return clamp(streak * 0.65 + fine * 0.35, 0, 1);
    }
    case 'leather-grain': {
      const n1 = valueNoise(sx * 12, sy * 12);
      const n2 = valueNoise(sx * 26 + 4.3, sy * 26 - 1.9);
      const cell = Math.abs(Math.sin(sx * 18 + n1 * 3.1) * Math.cos(sy * 18 + n2 * 3.1));
      return clamp(cell * 0.7 + n2 * 0.3, 0, 1);
    }
    case 'carbon-weave': {
      const gx = Math.floor(sx * 18);
      const gy = Math.floor(sy * 18);
      const fx = sx * 18 - gx;
      const fy = sy * 18 - gy;
      const dir = (gx + gy) % 2 === 0;
      const ridge = dir ? Math.sin(fx * Math.PI) : Math.sin(fy * Math.PI);
      return clamp(0.15 + ridge * 0.85, 0, 1);
    }
    case 'fabric-twill': {
      const diag = Math.sin((sx * 24 + sy * 24) * Math.PI) * 0.5 + 0.5;
      const weft = Math.sin(sy * 48 * Math.PI) * 0.5 + 0.5;
      return clamp(diag * 0.65 + weft * 0.35, 0, 1);
    }
    case 'anodized-speckle': {
      const n = hash2d(Math.floor(sx * 64), Math.floor(sy * 64));
      return clamp(0.35 + n * 0.65, 0, 1);
    }
    case 'edge-wear':
    case 'crevice-ao': {
      const n1 = valueNoise(sx * 8, sy * 8);
      const n2 = valueNoise(sx * 22, sy * 22);
      return clamp(n1 * 0.65 + n2 * 0.35, 0, 1);
    }
  }
}

function mapBlendMode(mode: BlendMode): GlobalCompositeOperation {
  switch (mode) {
    case 'multiply':
      return 'multiply';
    case 'screen':
      return 'screen';
    case 'overlay':
      return 'overlay';
    case 'add':
      return 'lighter';
    default:
      return 'source-over';
  }
}

type DrawableSource = HTMLCanvasElement | HTMLImageElement;
const imageCache = new Map<string, HTMLImageElement>();

export function resolveTextureSource(url: string | undefined): Promise<DrawableSource | null> {
  if (!url) return Promise.resolve(null);
  const reg = getRegisteredCanvas(url);
  if (reg) return Promise.resolve(reg);
  if (isCanvasAssetUrl(url)) {
    // Never pass internal canvas-asset:// URLs to HTMLImageElement
    return Promise.resolve(null);
  }
  if (imageCache.has(url)) {
    return Promise.resolve(imageCache.get(url)!);
  }
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      imageCache.set(url, img);
      resolve(img);
    };
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

function makeCanvas(res: number, rgba: Uint8ClampedArray): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = res;
  c.height = res;
  const ctx = c.getContext('2d', { willReadFrequently: true })!;
  const imgData = ctx.createImageData(res, res);
  imgData.data.set(rgba);
  ctx.putImageData(imgData, 0, 0);
  return c;
}

function makeFilledCanvas(res: number, fillStyle: string): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = res;
  c.height = res;
  const ctx = c.getContext('2d', { willReadFrequently: true })!;
  ctx.fillStyle = fillStyle;
  ctx.fillRect(0, 0, res, res);
  return c;
}

/**
 * Converts RGBA pixels into a zero-copy registered canvas asset URL for instant full-res rendering.
 */
export function rgbaToDataUrl(rgba: Uint8ClampedArray, res: number): string {
  if (typeof document === 'undefined') return '';
  return registerCanvasAsset(makeCanvas(res, rgba));
}

/**
 * Packs AO (R), Roughness (G), and Metallic (B) canvases into a glTF 2.0 compliant ORM canvas
 * at the requested resolution (used on export so 4K viewport compositing stays zero-stall).
 */
export function packOrmCanvas(
  aoCanvas: HTMLCanvasElement,
  roughCanvas: HTMLCanvasElement,
  metalCanvas: HTMLCanvasElement,
  targetRes: number,
): HTMLCanvasElement {
  const sample = (src: HTMLCanvasElement): Uint8ClampedArray => {
    if (src.width === targetRes && src.height === targetRes) {
      return src.getContext('2d')!.getImageData(0, 0, targetRes, targetRes).data;
    }
    const tmp = document.createElement('canvas');
    tmp.width = targetRes;
    tmp.height = targetRes;
    const tctx = tmp.getContext('2d')!;
    tctx.imageSmoothingEnabled = true;
    tctx.imageSmoothingQuality = 'high';
    tctx.drawImage(src, 0, 0, targetRes, targetRes);
    return tctx.getImageData(0, 0, targetRes, targetRes).data;
  };

  const aoD = sample(aoCanvas);
  const rD = sample(roughCanvas);
  const mD = sample(metalCanvas);
  const N = targetRes * targetRes;
  const out = new Uint8ClampedArray(N * 4);
  for (let i = 0; i < N; i++) {
    const i4 = i * 4;
    out[i4] = aoD[i4];
    out[i4 + 1] = rD[i4];
    out[i4 + 2] = mD[i4];
    out[i4 + 3] = 255;
  }
  return makeCanvas(targetRes, out);
}

/**
 * Builds a grayscale smart-mask + procedural-pattern layer canvas at maskRes (512..1024),
 * which is then GPU-composited cleanly onto the full-resolution (up to 4K!) PBR stack.
 */
interface LoadedLayerSources {
  color: DrawableSource | null;
  rough: DrawableSource | null;
  metal: DrawableSource | null;
  normal: DrawableSource | null;
  ao: DrawableSource | null;
  emission: DrawableSource | null;
}

function readSourcePixels(src: DrawableSource | null, size: number): Uint8ClampedArray | null {
  if (!src) return null;
  const tmp = document.createElement('canvas');
  tmp.width = size;
  tmp.height = size;
  const tctx = tmp.getContext('2d', { willReadFrequently: true });
  if (!tctx) return null;
  tctx.drawImage(src, 0, 0, size, size);
  return tctx.getImageData(0, 0, size, size).data;
}

function rasterizeProceduralOrMaskedLayer(
  layer: TextureLayer,
  maskRes: number,
  uvGeo: UVGeometryBuffers | null,
  sources: LoadedLayerSources,
): {
  baseCanvas: HTMLCanvasElement;
  roughCanvas: HTMLCanvasElement | null;
  metalCanvas: HTMLCanvasElement | null;
  aoCanvas: HTMLCanvasElement | null;
  emisCanvas: HTMLCanvasElement | null;
  normalCanvas: HTMLCanvasElement | null;
} {
  const N = maskRes * maskRes;
  const baseRgba = new Uint8ClampedArray(N * 4);
  const roughRgba = layer.affectRoughness ? new Uint8ClampedArray(N * 4) : null;
  const metalRgba = layer.affectMetallic ? new Uint8ClampedArray(N * 4) : null;
  const aoRgba = sources.ao ? new Uint8ClampedArray(N * 4) : null;
  const hasEmisOutput = layer.affectEmission && (Boolean(sources.emission) || layer.emissionIntensity > 0.01);
  const emisRgba = hasEmisOutput ? new Uint8ClampedArray(N * 4) : null;
  const explicitNormalRgba = layer.affectNormal && sources.normal ? new Uint8ClampedArray(N * 4) : null;
  const heightBuf = layer.affectNormal && !sources.normal ? new Float32Array(N) : null;

  const srcPixels = readSourcePixels(sources.color, maskRes);
  const roughSrcPx = roughRgba ? readSourcePixels(sources.rough, maskRes) : null;
  const metalSrcPx = metalRgba ? readSourcePixels(sources.metal, maskRes) : null;
  const aoSrcPx = aoRgba ? readSourcePixels(sources.ao, maskRes) : null;
  const emisSrcPx = emisRgba ? readSourcePixels(sources.emission, maskRes) : null;
  const normSrcPx = explicitNormalRgba ? readSourcePixels(sources.normal, maskRes) : null;

  const [c1r, c1g, c1b] = hexToRgb(layer.color);
  const [c2r, c2g, c2b] = hexToRgb(layer.secondaryColor || layer.color);
  const [emR, emG, emB] = hexToRgb(layer.emissionColor || '#000000');
  const pScale = layer.patternScale ?? 4.0;
  const geoRatio = uvGeo ? uvGeo.res / maskRes : 1;

  for (let y = 0; y < maskRes; y++) {
    const v = y / (maskRes - 1);
    const gy = uvGeo ? Math.min(uvGeo.res - 1, Math.floor(y * geoRatio)) : 0;
    for (let x = 0; x < maskRes; x++) {
      const u = x / (maskRes - 1);
      const i = y * maskRes + x;
      const i4 = i * 4;

      let smartMaskVal = 1.0;
      if (uvGeo && layer.smartMask !== 'none') {
        const gx = Math.min(uvGeo.res - 1, Math.floor(x * geoRatio));
        const gIdx = gy * uvGeo.res + gx;
        if (layer.smartMask === 'curvature-convex') {
          const c = Math.max(0, uvGeo.curv[gIdx]);
          smartMaskVal = clamp((c - layer.maskThreshold * 0.6) * layer.maskContrast * 2.2, 0, 1);
        } else if (layer.smartMask === 'curvature-concave') {
          const c = Math.max(0, -uvGeo.curv[gIdx]);
          smartMaskVal = clamp((c - layer.maskThreshold * 0.5) * layer.maskContrast * 2.4, 0, 1);
        } else if (layer.smartMask === 'ao-crevices') {
          const invAo = 1 - uvGeo.ao[gIdx];
          smartMaskVal = clamp((invAo - layer.maskThreshold * 0.55) * layer.maskContrast * 2.2, 0, 1);
        } else if (layer.smartMask === 'part-only') {
          smartMaskVal = uvGeo.partId[gIdx] === (layer.targetPartIndex ?? 0) ? 1.0 : 0.0;
        }
      }
      if (smartMaskVal <= 0.002) continue;

      let sr = c1r;
      let sg = c1g;
      let sb = c1b;
      let alpha = smartMaskVal;
      let sRough = layer.roughness;
      let patVal = 0.5;

      if (srcPixels) {
        const imgA = srcPixels[i4 + 3] / 255;
        if (imgA > 0.002) {
          sr = srcPixels[i4];
          sg = srcPixels[i4 + 1];
          sb = srcPixels[i4 + 2];
          alpha *= imgA;
        } else {
          alpha = 0;
        }
      } else if (layer.type === 'procedural' && layer.pattern) {
        patVal = evalProceduralPattern(layer.pattern, u, v, pScale);
        sr = c1r * (1 - patVal) + c2r * patVal;
        sg = c1g * (1 - patVal) + c2g * patVal;
        sb = c1b * (1 - patVal) + c2b * patVal;
        sRough = clamp(layer.roughness + (patVal - 0.5) * 0.22, 0.04, 0.98);
        if (layer.pattern === 'edge-wear' || layer.pattern === 'crevice-ao') {
          alpha *= clamp(patVal * 1.4, 0, 1);
        }
      }

      const aByte = clamp(Math.round(alpha * 255), 0, 255);
      if (aByte > 0) {
        baseRgba[i4] = clamp(Math.round(sr), 0, 255);
        baseRgba[i4 + 1] = clamp(Math.round(sg), 0, 255);
        baseRgba[i4 + 2] = clamp(Math.round(sb), 0, 255);
        baseRgba[i4 + 3] = aByte;
      }

      if (roughRgba) {
        if (roughSrcPx) {
          const rA = clamp(Math.round((roughSrcPx[i4 + 3] / 255) * smartMaskVal * 255), 0, 255);
          if (rA > 0) {
            roughRgba[i4] = roughSrcPx[i4];
            roughRgba[i4 + 1] = roughSrcPx[i4 + 1];
            roughRgba[i4 + 2] = roughSrcPx[i4 + 2];
            roughRgba[i4 + 3] = rA;
          }
        } else if (aByte > 0) {
          const rB = clamp(Math.round(sRough * 255), 0, 255);
          roughRgba[i4] = rB;
          roughRgba[i4 + 1] = rB;
          roughRgba[i4 + 2] = rB;
          roughRgba[i4 + 3] = aByte;
        }
      }

      if (metalRgba) {
        if (metalSrcPx) {
          const mA = clamp(Math.round((metalSrcPx[i4 + 3] / 255) * smartMaskVal * 255), 0, 255);
          if (mA > 0) {
            metalRgba[i4] = metalSrcPx[i4];
            metalRgba[i4 + 1] = metalSrcPx[i4 + 1];
            metalRgba[i4 + 2] = metalSrcPx[i4 + 2];
            metalRgba[i4 + 3] = mA;
          }
        } else if (aByte > 0) {
          const mB = clamp(Math.round(layer.metallic * 255), 0, 255);
          metalRgba[i4] = mB;
          metalRgba[i4 + 1] = mB;
          metalRgba[i4 + 2] = mB;
          metalRgba[i4 + 3] = aByte;
        }
      }

      if (aoRgba && aoSrcPx) {
        const aoA = clamp(Math.round((aoSrcPx[i4 + 3] / 255) * smartMaskVal * 255), 0, 255);
        if (aoA > 0) {
          aoRgba[i4] = aoSrcPx[i4];
          aoRgba[i4 + 1] = aoSrcPx[i4 + 1];
          aoRgba[i4 + 2] = aoSrcPx[i4 + 2];
          aoRgba[i4 + 3] = aoA;
        }
      }

      if (emisRgba) {
        if (emisSrcPx) {
          const eA = clamp(Math.round((emisSrcPx[i4 + 3] / 255) * smartMaskVal * 255), 0, 255);
          if (eA > 0) {
            emisRgba[i4] = emisSrcPx[i4];
            emisRgba[i4 + 1] = emisSrcPx[i4 + 1];
            emisRgba[i4 + 2] = emisSrcPx[i4 + 2];
            emisRgba[i4 + 3] = eA;
          }
        } else if (aByte > 0) {
          const mul = layer.emissionIntensity;
          emisRgba[i4] = clamp(Math.round(emR * mul), 0, 255);
          emisRgba[i4 + 1] = clamp(Math.round(emG * mul), 0, 255);
          emisRgba[i4 + 2] = clamp(Math.round(emB * mul), 0, 255);
          emisRgba[i4 + 3] = aByte;
        }
      }

      if (explicitNormalRgba && normSrcPx) {
        const nA = clamp(Math.round((normSrcPx[i4 + 3] / 255) * smartMaskVal * 255), 0, 255);
        if (nA > 0) {
          explicitNormalRgba[i4] = normSrcPx[i4];
          explicitNormalRgba[i4 + 1] = normSrcPx[i4 + 1];
          explicitNormalRgba[i4 + 2] = normSrcPx[i4 + 2];
          explicitNormalRgba[i4 + 3] = nA;
        }
      } else if (heightBuf && aByte > 0) {
        heightBuf[i] = (patVal - 0.5) * layer.normalStrength * alpha;
      }
    }
  }

  let normalCanvas: HTMLCanvasElement | null = null;
  if (explicitNormalRgba) {
    normalCanvas = makeCanvas(maskRes, explicitNormalRgba);
  } else if (heightBuf && layer.normalStrength > 0.02) {
    const nRgba = new Uint8ClampedArray(N * 4);
    let anyNormal = false;
    for (let y = 1; y < maskRes - 1; y++) {
      for (let x = 1; x < maskRes - 1; x++) {
        const i = y * maskRes + x;
        const dx = (heightBuf[i + 1] - heightBuf[i - 1]) * 1.8;
        const dy = (heightBuf[i + maskRes] - heightBuf[i - maskRes]) * 1.8;
        if (Math.abs(dx) < 1e-4 && Math.abs(dy) < 1e-4) continue;
        anyNormal = true;
        const nx = -dx;
        const ny = dy;
        const nz = 1.0;
        const nl = Math.hypot(nx, ny, nz) || 1;
        const i4 = i * 4;
        nRgba[i4] = clamp(Math.round(((nx / nl) * 0.5 + 0.5) * 255), 0, 255);
        nRgba[i4 + 1] = clamp(Math.round(((ny / nl) * 0.5 + 0.5) * 255), 0, 255);
        nRgba[i4 + 2] = clamp(Math.round(((nz / nl) * 0.5 + 0.5) * 255), 0, 255);
        nRgba[i4 + 3] = baseRgba[i4 + 3];
      }
    }
    if (anyNormal) normalCanvas = makeCanvas(maskRes, nRgba);
  }

  return {
    baseCanvas: makeCanvas(maskRes, baseRgba),
    roughCanvas: roughRgba ? makeCanvas(maskRes, roughRgba) : null,
    metalCanvas: metalRgba ? makeCanvas(maskRes, metalRgba) : null,
    aoCanvas: aoRgba ? makeCanvas(maskRes, aoRgba) : null,
    emisCanvas: emisRgba ? makeCanvas(maskRes, emisRgba) : null,
    normalCanvas,
  };
}

/**
 * Tangent-space Whiteout normal blending for combining detail/painted normal layers onto
 * a base normal map without overwriting underlying normal detail.
 */
function blendNormalOverlayOntoTarget(
  targetCanvas: HTMLCanvasElement,
  overlaySrc: DrawableSource,
  opacity: number,
  strength = 1.0,
): void {
  const res = targetCanvas.width;
  const workRes = Math.min(res, 1024);
  const dstTmp = document.createElement('canvas');
  dstTmp.width = workRes;
  dstTmp.height = workRes;
  const dstCtx = dstTmp.getContext('2d', { willReadFrequently: true });
  const srcTmp = document.createElement('canvas');
  srcTmp.width = workRes;
  srcTmp.height = workRes;
  const srcCtx = srcTmp.getContext('2d', { willReadFrequently: true });
  if (!dstCtx || !srcCtx) return;

  dstCtx.drawImage(targetCanvas, 0, 0, workRes, workRes);
  srcCtx.drawImage(overlaySrc, 0, 0, workRes, workRes);

  const dstImg = dstCtx.getImageData(0, 0, workRes, workRes);
  const srcPx = srcCtx.getImageData(0, 0, workRes, workRes).data;
  const dstPx = dstImg.data;
  const effStrength = clamp(strength, 0.1, 2.0);
  const total = workRes * workRes;

  for (let i = 0; i < total; i++) {
    const i4 = i * 4;
    const w = (srcPx[i4 + 3] / 255) * opacity;
    if (w <= 0.002) continue;

    const n1x = (dstPx[i4] / 255) * 2 - 1;
    const n1y = (dstPx[i4 + 1] / 255) * 2 - 1;
    const n1z = Math.max(0.05, (dstPx[i4 + 2] / 255) * 2 - 1);

    const n2x = ((srcPx[i4] / 255) * 2 - 1) * effStrength;
    const n2y = ((srcPx[i4 + 1] / 255) * 2 - 1) * effStrength;
    const n2z = Math.max(0.05, (srcPx[i4 + 2] / 255) * 2 - 1);

    // Whiteout blend: (n1.xy + n2.xy, n1.z * n2.z) normalized, lerped by alpha weight
    const bx = n1x + n2x * w;
    const by = n1y + n2y * w;
    const bz = n1z * (1 - w + w * n2z);
    const len = Math.hypot(bx, by, bz) || 1;

    dstPx[i4] = clamp(Math.round(((bx / len) * 0.5 + 0.5) * 255), 0, 255);
    dstPx[i4 + 1] = clamp(Math.round(((by / len) * 0.5 + 0.5) * 255), 0, 255);
    dstPx[i4 + 2] = clamp(Math.round(((bz / len) * 0.5 + 0.5) * 255), 0, 255);
    dstPx[i4 + 3] = 255;
  }

  dstCtx.putImageData(dstImg, 0, 0);
  const outCtx = targetCanvas.getContext('2d');
  if (outCtx) {
    outCtx.save();
    outCtx.globalAlpha = 1;
    outCtx.globalCompositeOperation = 'source-over';
    outCtx.drawImage(dstTmp, 0, 0, res, res);
    outCtx.restore();
  }
}

function drawTintedByAlphaMask(
  targetCtx: CanvasRenderingContext2D,
  maskSrc: DrawableSource,
  fillStyle: string,
  res: number,
  opacity: number,
): void {
  const tmp = document.createElement('canvas');
  tmp.width = res;
  tmp.height = res;
  const tctx = tmp.getContext('2d')!;
  tctx.drawImage(maskSrc, 0, 0, res, res);
  tctx.globalCompositeOperation = 'source-in';
  tctx.fillStyle = fillStyle;
  tctx.fillRect(0, 0, res, res);
  targetCtx.save();
  targetCtx.globalAlpha = opacity;
  targetCtx.globalCompositeOperation = 'source-over';
  targetCtx.drawImage(tmp, 0, 0, res, res);
  targetCtx.restore();
}

function clearAndFillCanvas(canvas: HTMLCanvasElement, fillStyle: string): CanvasRenderingContext2D {
  const ctx = canvas.getContext('2d')!;
  ctx.save();
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  ctx.fillStyle = fillStyle;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.restore();
  return ctx;
}

/**
 * Composites the full non-destructive PBR layer stack at native studio resolution (up to 4K 4096x4096!)
 * using GPU-accelerated Canvas2D for crisp 4K embedded GLB textures + hybrid Smart Mask layers.
 * Accepts an optional reuseTarget to update existing canvases in-place without 4K RAM reallocations.
 */
export async function compositeLayerStack(
  layers: TextureLayer[],
  res: number,
  uvGeo: UVGeometryBuffers | null,
  reuseTarget?: CompositedPBRMaps | null,
): Promise<CompositedPBRMaps> {
  const canReuse = Boolean(reuseTarget && reuseTarget.res === res);
  const baseCanvas = canReuse ? reuseTarget!.baseColor : makeFilledCanvas(res, '#B4BAC4');
  const roughCanvas = canReuse ? reuseTarget!.roughness : makeFilledCanvas(res, 'rgb(140, 140, 140)');
  const metalCanvas = canReuse ? reuseTarget!.metallic : makeFilledCanvas(res, 'rgb(13, 13, 13)');
  const aoCanvas = canReuse ? reuseTarget!.ao : makeFilledCanvas(res, 'rgb(255, 255, 255)');
  const normalCanvas = canReuse ? reuseTarget!.normal : makeFilledCanvas(res, 'rgb(128, 128, 255)');
  const emisCanvas = canReuse ? reuseTarget!.emission : makeFilledCanvas(res, '#000000');

  const baseCtx = canReuse ? clearAndFillCanvas(baseCanvas, '#B4BAC4') : baseCanvas.getContext('2d')!;
  const roughCtx = canReuse ? clearAndFillCanvas(roughCanvas, 'rgb(140, 140, 140)') : roughCanvas.getContext('2d')!;
  const metalCtx = canReuse ? clearAndFillCanvas(metalCanvas, 'rgb(13, 13, 13)') : metalCanvas.getContext('2d')!;
  const aoCtx = canReuse ? clearAndFillCanvas(aoCanvas, 'rgb(255, 255, 255)') : aoCanvas.getContext('2d')!;
  const normalCtx = canReuse ? clearAndFillCanvas(normalCanvas, 'rgb(128, 128, 255)') : normalCanvas.getContext('2d')!;
  const emisCtx = canReuse ? clearAndFillCanvas(emisCanvas, '#000000') : emisCanvas.getContext('2d')!;

  baseCtx.imageSmoothingEnabled = true;
  baseCtx.imageSmoothingQuality = 'high';
  normalCtx.imageSmoothingEnabled = true;
  normalCtx.imageSmoothingQuality = 'high';

  const visibleLayers = layers.filter((l) => l.visible && l.opacity > 0.001);

  // Preload all drawable sources (zero-copy instant lookup for registered 4K GLB canvas assets!)
  const loaded = new Map<string, LoadedLayerSources>();

  let anyLayerHasAo = false;
  let anyFullCoverageNormal = false;
  let hasDrawnNormalBase = false;

  for (const layer of visibleLayers) {
    const [color, rough, metal, normal, ao, emission] = await Promise.all([
      resolveTextureSource(layer.imageDataUrl),
      resolveTextureSource(layer.roughnessDataUrl),
      resolveTextureSource(layer.metallicDataUrl),
      resolveTextureSource(layer.normalDataUrl),
      resolveTextureSource(layer.aoDataUrl),
      resolveTextureSource(layer.emissionDataUrl),
    ]);
    if (ao) anyLayerHasAo = true;
    if (normal && layer.affectNormal && layer.type !== 'paint' && layer.type !== 'decal') {
      anyFullCoverageNormal = true;
    }
    loaded.set(layer.id, { color, rough, metal, normal, ao, emission });
  }

  // Seed baked 3D Mesh AO ONLY when no layer brings its own authored GLB AO map
  if (!anyLayerHasAo && uvGeo) {
    const gRes = uvGeo.res;
    const gRgba = new Uint8ClampedArray(gRes * gRes * 4);
    for (let i = 0; i < gRes * gRes; i++) {
      const a = clamp(Math.round(uvGeo.ao[i] * 255), 25, 255);
      gRgba[i * 4] = a;
      gRgba[i * 4 + 1] = a;
      gRgba[i * 4 + 2] = a;
      gRgba[i * 4 + 3] = 255;
    }
    aoCtx.drawImage(makeCanvas(gRes, gRgba), 0, 0, res, res);
  }

  // Composite layers bottom -> top at full native resolution
  for (const layer of visibleLayers) {
    const imgs = loaded.get(layer.id);
    if (!imgs) continue;

    if (
      (layer.type === 'paint' ||
        layer.type === 'pbr-bake' ||
        layer.type === 'glb-embedded' ||
        layer.type === 'decal' ||
        layer.type === 'ai-image') &&
      !imgs.color &&
      !imgs.normal &&
      !imgs.rough &&
      !imgs.metal &&
      !imgs.ao &&
      !imgs.emission
    ) {
      continue;
    }

    const needsMaskOrProcedural = layer.type === 'procedural' || layer.smartMask !== 'none';

    if (needsMaskOrProcedural) {
      const maskRes = Math.min(res, 512);
      const baked = rasterizeProceduralOrMaskedLayer(layer, maskRes, uvGeo, imgs);
      if (layer.affectBaseColor) {
        baseCtx.save();
        baseCtx.globalAlpha = layer.opacity;
        baseCtx.globalCompositeOperation = mapBlendMode(layer.blendMode);
        baseCtx.drawImage(baked.baseCanvas, 0, 0, res, res);
        baseCtx.restore();
      }
      if (baked.roughCanvas) {
        roughCtx.save();
        roughCtx.globalAlpha = layer.opacity;
        roughCtx.drawImage(baked.roughCanvas, 0, 0, res, res);
        roughCtx.restore();
      }
      if (baked.metalCanvas) {
        metalCtx.save();
        metalCtx.globalAlpha = layer.opacity;
        metalCtx.drawImage(baked.metalCanvas, 0, 0, res, res);
        metalCtx.restore();
      }
      if (baked.aoCanvas) {
        aoCtx.save();
        aoCtx.globalAlpha = layer.opacity;
        aoCtx.drawImage(baked.aoCanvas, 0, 0, res, res);
        aoCtx.restore();
      }
      if (baked.emisCanvas) {
        emisCtx.save();
        emisCtx.globalAlpha = layer.opacity;
        emisCtx.globalCompositeOperation = 'lighter';
        emisCtx.drawImage(baked.emisCanvas, 0, 0, res, res);
        emisCtx.restore();
      }
      if (baked.normalCanvas) {
        if (hasDrawnNormalBase) {
          blendNormalOverlayOntoTarget(normalCanvas, baked.normalCanvas, layer.opacity, layer.normalStrength || 1.0);
        } else {
          normalCtx.save();
          normalCtx.globalAlpha = layer.opacity;
          normalCtx.drawImage(baked.normalCanvas, 0, 0, res, res);
          normalCtx.restore();
          hasDrawnNormalBase = true;
        }
        if (layer.type === 'procedural' && layer.smartMask === 'none') {
          anyFullCoverageNormal = true;
        }
      }
      continue;
    }

    // Fast Native-Resolution GPU Canvas2D Path (true 2K / 4K pixel-exact compositing!)
    if (layer.affectBaseColor) {
      baseCtx.save();
      baseCtx.globalAlpha = layer.opacity;
      baseCtx.globalCompositeOperation = mapBlendMode(layer.blendMode);
      if (imgs.color) {
        baseCtx.drawImage(imgs.color, 0, 0, res, res);
      } else {
        baseCtx.fillStyle = layer.color;
        baseCtx.fillRect(0, 0, res, res);
      }
      baseCtx.restore();
    }

    if (layer.affectRoughness) {
      if (imgs.rough) {
        roughCtx.save();
        roughCtx.globalAlpha = layer.opacity;
        roughCtx.drawImage(imgs.rough, 0, 0, res, res);
        roughCtx.restore();
      } else {
        const rB = clamp(Math.round(layer.roughness * 255), 0, 255);
        if (imgs.color && layer.type === 'paint') {
          drawTintedByAlphaMask(roughCtx, imgs.color, `rgb(${rB},${rB},${rB})`, res, layer.opacity);
        } else if (layer.type === 'fill') {
          roughCtx.save();
          roughCtx.globalAlpha = layer.opacity;
          roughCtx.fillStyle = `rgb(${rB},${rB},${rB})`;
          roughCtx.fillRect(0, 0, res, res);
          roughCtx.restore();
        }
      }
    }

    if (layer.affectMetallic) {
      if (imgs.metal) {
        metalCtx.save();
        metalCtx.globalAlpha = layer.opacity;
        metalCtx.drawImage(imgs.metal, 0, 0, res, res);
        metalCtx.restore();
      } else {
        const mB = clamp(Math.round(layer.metallic * 255), 0, 255);
        if (imgs.color && layer.type === 'paint') {
          drawTintedByAlphaMask(metalCtx, imgs.color, `rgb(${mB},${mB},${mB})`, res, layer.opacity);
        } else if (layer.type === 'fill') {
          metalCtx.save();
          metalCtx.globalAlpha = layer.opacity;
          metalCtx.fillStyle = `rgb(${mB},${mB},${mB})`;
          metalCtx.fillRect(0, 0, res, res);
          metalCtx.restore();
        }
      }
    }

    if (imgs.ao) {
      aoCtx.save();
      aoCtx.globalAlpha = layer.opacity;
      aoCtx.drawImage(imgs.ao, 0, 0, res, res);
      aoCtx.restore();
    }

    if (layer.affectNormal && imgs.normal) {
      if (hasDrawnNormalBase && (layer.type === 'paint' || layer.type === 'decal' || layer.opacity < 0.999)) {
        blendNormalOverlayOntoTarget(normalCanvas, imgs.normal, layer.opacity, layer.normalStrength || 1.0);
      } else {
        normalCtx.save();
        normalCtx.globalAlpha = layer.opacity;
        normalCtx.drawImage(imgs.normal, 0, 0, res, res);
        normalCtx.restore();
      }
      hasDrawnNormalBase = true;
    }

    if (layer.affectEmission) {
      if (imgs.emission) {
        emisCtx.save();
        emisCtx.globalAlpha = layer.opacity;
        emisCtx.globalCompositeOperation = 'lighter';
        emisCtx.drawImage(imgs.emission, 0, 0, res, res);
        emisCtx.restore();
      } else if (layer.emissionIntensity > 0.01) {
        const [emR, emG, emB] = hexToRgb(layer.emissionColor || '#000000');
        const r = clamp(Math.round(emR * layer.emissionIntensity), 0, 255);
        const g = clamp(Math.round(emG * layer.emissionIntensity), 0, 255);
        const b = clamp(Math.round(emB * layer.emissionIntensity), 0, 255);
        if (imgs.color && layer.type === 'paint') {
          drawTintedByAlphaMask(emisCtx, imgs.color, `rgb(${r},${g},${b})`, res, layer.opacity);
        } else if (layer.type === 'fill') {
          emisCtx.save();
          emisCtx.globalAlpha = layer.opacity;
          emisCtx.globalCompositeOperation = 'lighter';
          emisCtx.fillStyle = `rgb(${r},${g},${b})`;
          emisCtx.fillRect(0, 0, res, res);
          emisCtx.restore();
        }
      }
    }
  }

  // Only synthesize micro-normal from albedo when NO full-coverage layer supplied an explicit Normal Map
  // (never blur or overwrite a crisp 4K GLB normal map or ProPBR dual-scale normal; sparse paint normals blend on top!)
  if (!anyFullCoverageNormal && visibleLayers.length > 0) {
    const sRes = Math.min(res, 512);
    const tmp = document.createElement('canvas');
    tmp.width = sRes;
    tmp.height = sRes;
    const tctx = tmp.getContext('2d')!;
    tctx.drawImage(baseCanvas, 0, 0, sRes, sRes);
    const bPx = tctx.getImageData(0, 0, sRes, sRes).data;
    const rgbF = new Float32Array(sRes * sRes * 3);
    for (let i = 0; i < sRes * sRes; i++) {
      rgbF[i * 3] = bPx[i * 4];
      rgbF[i * 3 + 1] = bPx[i * 4 + 1];
      rgbF[i * 3 + 2] = bPx[i * 4 + 2];
    }
    const synthCanvas = makeCanvas(sRes, synthesizeDualScaleNormal(rgbF, sRes, null, null, 0.28, 0.0));
    if (hasDrawnNormalBase) {
      blendNormalOverlayOntoTarget(normalCanvas, synthCanvas, 0.7, 1.0);
    } else {
      normalCtx.drawImage(synthCanvas, 0, 0, res, res);
    }
  }

  // Keep a lightweight packed ORM preview (up to 1024px) for inspection; exporters call packOrmCanvas() at full targetRes!
  const ormPreviewRes = Math.min(res, 1024);
  const ormCanvas = packOrmCanvas(aoCanvas, roughCanvas, metalCanvas, ormPreviewRes);

  if (canReuse && reuseTarget) {
    reuseTarget.orm = ormCanvas;
    reuseTarget.hasExplicitNormal = anyFullCoverageNormal || hasDrawnNormalBase;
    reuseTarget.hasExplicitAo = anyLayerHasAo;
    return reuseTarget;
  }

  return {
    res,
    baseColor: baseCanvas,
    normal: normalCanvas,
    roughness: roughCanvas,
    metallic: metalCanvas,
    ao: aoCanvas,
    orm: ormCanvas,
    emission: emisCanvas,
    hasExplicitNormal: anyFullCoverageNormal || hasDrawnNormalBase,
    hasExplicitAo: anyLayerHasAo,
  };
}



export interface PaintChannelCanvases {
  albedo: HTMLCanvasElement;
  roughness: HTMLCanvasElement;
  metallic: HTMLCanvasElement;
  normal: HTMLCanvasElement;
}

export interface ChannelDabOptions {
  affectBaseColor: boolean;
  affectRoughness: boolean;
  affectMetallic: boolean;
  affectNormal: boolean;
  roughnessValue: number;
  metallicValue: number;
  normalStrength: number;
}

/**
 * Stamps a 3D/2D paint brush dab simultaneously across Albedo, Roughness, Metallic, and Normal canvases,
 * applying or bypassing Curvature-Aware Masking independently per PBR channel via Texture Channel Exclusion.
 */
export function stampChannelAwareBrushDabOnCanvases(
  canvases: PaintChannelCanvases,
  u: number,
  v: number,
  brush: BrushSettings,
  uvGeo: UVGeometryBuffers | null,
  curvatureMask: CurvatureBrushMaskConfig | null,
  options: ChannelDabOptions,
): void {
  const w = canvases.albedo.width;
  const h = canvases.albedo.height;
  const albCtx = options.affectBaseColor ? canvases.albedo.getContext('2d', { willReadFrequently: true }) : null;
  const rghCtx = options.affectRoughness ? canvases.roughness.getContext('2d', { willReadFrequently: true }) : null;
  const metCtx = options.affectMetallic ? canvases.metallic.getContext('2d', { willReadFrequently: true }) : null;
  const nrmCtx = options.affectNormal ? canvases.normal.getContext('2d', { willReadFrequently: true }) : null;
  if (!albCtx && !rghCtx && !metCtx && !nrmCtx) return;

  const [br, bg, bb] = hexToRgb(brush.color);
  const rByte = clamp(Math.round(options.roughnessValue * 255), 0, 255);
  const mByte = clamp(Math.round(options.metallicValue * 255), 0, 255);
  const normalStrength = clamp(options.normalStrength || 0.85, 0.1, 2.0);
  const alpha = clamp(brush.opacity, 0.05, 1);
  const innerFrac = clamp(brush.hardness, 0.05, 0.98);
  const radius = Math.max(2, (brush.sizePx / 512) * w * 0.5);

  const maskAlb = Boolean(uvGeo && shouldMaskChannel(curvatureMask, 'albedo'));
  const maskRgh = Boolean(uvGeo && shouldMaskChannel(curvatureMask, 'roughness'));
  const maskMet = Boolean(uvGeo && shouldMaskChannel(curvatureMask, 'metallic'));
  const maskNrm = Boolean(uvGeo && shouldMaskChannel(curvatureMask, 'normal'));
  const needsCurvEval =
    (Boolean(albCtx) && maskAlb) ||
    (Boolean(rghCtx) && maskRgh) ||
    (Boolean(metCtx) && maskMet) ||
    (Boolean(nrmCtx) && maskNrm);

  const blendIntoPatch = (
    data: Uint8ClampedArray,
    i4: number,
    sr: number,
    sg: number,
    sb: number,
    srcA: number,
  ) => {
    if (brush.eraser) {
      const curA = data[i4 + 3] / 255;
      data[i4 + 3] = clamp(Math.round(curA * (1 - srcA) * 255), 0, 255);
      return;
    }
    const dstA = data[i4 + 3] / 255;
    const outA = srcA + dstA * (1 - srcA);
    if (outA > 1e-5) {
      const invOut = 1 / outA;
      data[i4] = clamp(Math.round((sr * srcA + data[i4] * dstA * (1 - srcA)) * invOut), 0, 255);
      data[i4 + 1] = clamp(Math.round((sg * srcA + data[i4 + 1] * dstA * (1 - srcA)) * invOut), 0, 255);
      data[i4 + 2] = clamp(Math.round((sb * srcA + data[i4 + 2] * dstA * (1 - srcA)) * invOut), 0, 255);
      data[i4 + 3] = clamp(Math.round(outA * 255), 0, 255);
    }
  };

  const drawAt = (uu: number, vv: number) => {
    const cx = uu * w;
    const cy = (1 - vv) * h;
    const minX = Math.max(0, Math.floor(cx - radius));
    const maxX = Math.min(w - 1, Math.ceil(cx + radius));
    const minY = Math.max(0, Math.floor(cy - radius));
    const maxY = Math.min(h - 1, Math.ceil(cy + radius));
    const bw = maxX - minX + 1;
    const bh = maxY - minY + 1;
    if (bw <= 0 || bh <= 0) return;

    const albPatch = albCtx ? albCtx.getImageData(minX, minY, bw, bh) : null;
    const rghPatch = rghCtx ? rghCtx.getImageData(minX, minY, bw, bh) : null;
    const metPatch = metCtx ? metCtx.getImageData(minX, minY, bw, bh) : null;
    const nrmPatch = nrmCtx ? nrmCtx.getImageData(minX, minY, bw, bh) : null;

    for (let ly = 0; ly < bh; ly++) {
      const py = minY + ly;
      const dy = py + 0.5 - cy;
      const targetV = 1 - (py + 0.5) / h;
      const rowOff = ly * bw;

      for (let lx = 0; lx < bw; lx++) {
        const px = minX + lx;
        const dx = px + 0.5 - cx;
        const dist = Math.hypot(dx, dy);
        if (dist >= radius) continue;

        const normDist = dist / radius;
        const radialFalloff =
          normDist <= innerFrac
            ? 1.0
            : clamp(1.0 - (normDist - innerFrac) / Math.max(1e-4, 1.0 - innerFrac), 0, 1);
        const baseA = radialFalloff * alpha;
        if (baseA <= 0.002) continue;

        let curvWeight = 1.0;
        if (needsCurvEval && uvGeo && curvatureMask) {
          const targetU = (px + 0.5) / w;
          curvWeight = computeCurvatureMaskWeight(uvGeo, uu, vv, targetU, targetV, curvatureMask);
        }

        const i4 = (rowOff + lx) * 4;

        if (albPatch) {
          const wCh = maskAlb ? curvWeight : 1.0;
          if (wCh >= 0.02) blendIntoPatch(albPatch.data, i4, br, bg, bb, baseA * wCh);
        }
        if (rghPatch) {
          const wCh = maskRgh ? curvWeight : 1.0;
          if (wCh >= 0.02) blendIntoPatch(rghPatch.data, i4, rByte, rByte, rByte, baseA * wCh);
        }
        if (metPatch) {
          const wCh = maskMet ? curvWeight : 1.0;
          if (wCh >= 0.02) blendIntoPatch(metPatch.data, i4, mByte, mByte, mByte, baseA * wCh);
        }
        if (nrmPatch) {
          const wCh = maskNrm ? curvWeight : 1.0;
          if (wCh >= 0.02) {
            const [nr, ng, nb] = computeBrushDomeNormalRgb(dx, dy, radius, normalStrength);
            blendIntoPatch(nrmPatch.data, i4, nr, ng, nb, baseA * wCh);
          }
        }
      }
    }

    if (albCtx && albPatch) albCtx.putImageData(albPatch, minX, minY);
    if (rghCtx && rghPatch) rghCtx.putImageData(rghPatch, minX, minY);
    if (metCtx && metPatch) metCtx.putImageData(metPatch, minX, minY);
    if (nrmCtx && nrmPatch) nrmCtx.putImageData(nrmPatch, minX, minY);
  };

  drawAt(u, v);
  if (brush.mirrorX) {
    drawAt(1 - u, v);
  }
}
