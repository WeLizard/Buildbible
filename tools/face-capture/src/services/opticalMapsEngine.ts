/**
 * Real-Time Multi-Map Optical, Hybrid Depth, 5-DOF Tongue & Wrinkle Micro-Relief Analyzer
 *
 * Computes 6 live spatial maps directly from a standard RGB webcam + 3D facial landmarks:
 *   1. Hybrid Depth Map (Geometric 3D Mesh Z + Photometric Shape-from-Shading micro-relief)
 *   2. Photometric Surface Normal Map (Tangent-Space XYZ -> RGB)
 *   3. Shadow & Ambient Occlusion Map (Relative Luminance Deficit + Intra-Oral Cavity Shadow)
 *   4. Cheek Inflation / Suction Relief Map (Signed deviation vs calibrated neutral baseline)
 *   5. 4-Class Oral Cavity Segmentation + BFS Connected-Component 5-DOF Tongue Tracker
 *   6. Dynamic Wrinkle & Grimace Micro-Relief Map (Directional Hessian/Crease Valleys vs Neutral Baseline)
 *
 * Outputs real quantitative metrics that directly refine:
 *   - cheekPuff (ARKit #19) & CHEEK_PUFF_L/R / CHEEK_SUCK_L/R (OpenXR #2,3,6,7)
 *   - jawOpen / JAW_DROP (#24) grounded by intra-oral shadow depth
 *   - 5-DOF Tongue (OUT / LEFT / RIGHT / UP / DOWN + Tip/Centroid tracking) via lip-calibrated BFS segmentation
 *   - Complex Grimaces & Wrinkles: Forehead (browInnerUp/OuterUp), Glabella (browDown),
 *     Bunny lines (noseSneer), Crow's feet (eyeSquint/cheekSquint), Nasolabial folds & Chin dimpling (mouthShrugLower)
 */

import type { NormalizedLandmark } from '@mediapipe/tasks-vision';

export type OpticalMapKind =
  | 'quad'
  | 'depth'
  | 'normals'
  | 'shadow'
  | 'cheekRelief'
  | 'oralSeg'
  | 'wrinkles';

export interface OpticalTongue5Dof {
  out: number;
  left: number;
  right: number;
  up: number;
  down: number;
  confidence: number;
  tipNorm: { x: number; y: number } | null;
  centroidNorm: { x: number; y: number } | null;
  blobPixels: number;
}

export interface WrinkleReliefMetrics {
  foreheadWrinkles: number;     // Horizontal creases above brows (surprise / brow raise)
  glabellaFurrow: number;       // Vertical "11" creases between brows (frown / anger)
  noseBridgeWrinkles: number;   // Bunny lines on nose bridge & alae (disgust / sneer)
  crowsFeetL: number;           // Outer eye corner squint creases (image-left)
  crowsFeetR: number;           // Outer eye corner squint creases (image-right)
  nasolabialFoldL: number;      // Nasolabial crease depth (image-left)
  nasolabialFoldR: number;      // Nasolabial crease depth (image-right)
  chinDimple: number;           // Mentalis chin dimpling ("peau d'orange" pout/grimace)
  grimaceIntensity: number;     // Composite dynamic wrinkle activation (0..1)
}

export interface OpticalMapsMetrics {
  // Cheek inflation & suction (independent left/right, 0..1)
  cheekPuffL: number;
  cheekPuffR: number;
  cheekPuff: number;
  cheekSuckL: number;
  cheekSuckR: number;

  // Mouth cavity, depth & lip-calibrated BFS tongue metrics (0..1)
  mouthOpenDepth: number;
  mouthShadowDensity: number;
  teethVisibility: number;
  tongueCoverage: number;
  tongueProtrusionDepth: number;
  tongue5Dof: OpticalTongue5Dof;
  lipProtrusion: number;

  // Dynamic facial micro-relief & wrinkles (complex grimaces)
  wrinkles: WrinkleReliefMetrics;

  // Photometric diagnostics
  skinLuminance: number;
  oralCavityLuminance: number;
  baselineCalibrated: boolean;
  computeMs: number;
  resolution: number;
}

export interface OpticalMapsFrame {
  timestamp: number;
  width: number;
  height: number;
  metrics: OpticalMapsMetrics;
  // RGBA pixel buffers (width * height * 4) ready for putImageData on any canvas
  depthRgba: Uint8ClampedArray;
  normalsRgba: Uint8ClampedArray;
  shadowRgba: Uint8ClampedArray;
  cheekReliefRgba: Uint8ClampedArray;
  oralSegRgba: Uint8ClampedArray;
  wrinklesRgba: Uint8ClampedArray;
  // Crop box in normalized video coordinates [0..1]
  roi: { x: number; y: number; w: number; h: number };
}

interface NeutralBaseline {
  calibrated: boolean;
  cheekReliefL: number;
  cheekReliefR: number;
  cheekWidthRatioL: number;
  cheekWidthRatioR: number;
  cheekLumRatioL: number;
  cheekLumRatioR: number;
  cheekGradL: number;
  cheekGradR: number;
  lipCenterZ: number;
  depthMap: Float32Array;
  creaseHMap: Float32Array;
  creaseVMap: Float32Array;
  creaseIsoMap: Float32Array;
}

const MAP_SIZE = 96; // 96x96 = 9,216 px -> ~2 ms CPU per frame

// MediaPipe inner lip ring polygon indices (clockwise) for exact oral cavity masking
const INNER_LIP_RING = [
  78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95,
];

// Outer lip ring indices for lip/peri-oral classification
const OUTER_LIP_RING = [
  61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146,
];

// Face oval outline indices for clean foreground face masking
export const FACE_OVAL_RING = [
  10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
  152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
];

// Key cheek landmarks (image-left 205/123/213 vs image-right 425/352/433)
const CHEEK_LM_L = { center: 205, outer: 123, lower: 213, upper: 50, boundary: 234 };
const CHEEK_LM_R = { center: 425, outer: 352, lower: 433, upper: 280, boundary: 454 };

// Representative 3D anchor landmarks for fast smooth geometric Z field interpolation
const DEPTH_ANCHOR_INDICES = [
  10, 151, 9, 8, 168, 6, 197, 195, 5, 4, 1, 19, 164, 0, 13, 14, 17, 18, 200, 199, 152,
  70, 105, 107, 336, 334, 300,
  33, 133, 159, 145, 263, 362, 386, 374,
  50, 101, 118, 205, 123, 213, 234, 132, 58,
  280, 330, 347, 425, 352, 433, 454, 361, 288,
  61, 291, 98, 327,
];

const clamp01 = (v: number): number => (v < 0 ? 0 : v > 1 ? 1 : v);

function depthColorRgb(t: number): [number, number, number] {
  const x = clamp01(t);
  if (x < 0.25) {
    const u = x / 0.25;
    return [Math.round(14 + u * 62), Math.round(12 + u * 24), Math.round(42 + u * 116)];
  } else if (x < 0.5) {
    const u = (x - 0.25) / 0.25;
    return [Math.round(76 + u * 124), Math.round(36 + u * 24), Math.round(158 - u * 44)];
  } else if (x < 0.78) {
    const u = (x - 0.5) / 0.28;
    return [Math.round(200 + u * 52), Math.round(60 + u * 120), Math.round(114 - u * 84)];
  } else {
    const u = (x - 0.78) / 0.22;
    return [Math.round(252), Math.round(180 + u * 72), Math.round(30 + u * 190)];
  }
}

function pointInPolygon(px: number, py: number, polyX: Float32Array, polyY: Float32Array, len: number): boolean {
  let inside = false;
  for (let i = 0, j = len - 1; i < len; j = i++) {
    const xi = polyX[i], yi = polyY[i];
    const xj = polyX[j], yj = polyY[j];
    const intersect = (yi > py) !== (yj > py) && px < ((xj - xi) * (py - yi)) / (yj - yi + 1e-6) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

export class OpticalMapsEngine {
  private readonly size = MAP_SIZE;
  private canvas: HTMLCanvasElement | null = null;
  private ctx: CanvasRenderingContext2D | null = null;

  // Reusable typed buffers (zero GC churn at 60 FPS)
  private lumBuf = new Float32Array(MAP_SIZE * MAP_SIZE);
  private depthBuf = new Float32Array(MAP_SIZE * MAP_SIZE);
  private faceMask = new Uint8Array(MAP_SIZE * MAP_SIZE);
  private innerLipMask = new Uint8Array(MAP_SIZE * MAP_SIZE);
  private outerLipMask = new Uint8Array(MAP_SIZE * MAP_SIZE);

  // Oral cavity & BFS tongue segmentation buffers
  private oralClassBuf = new Uint8Array(MAP_SIZE * MAP_SIZE); // 0=none, 1=shadow, 2=teeth, 3=lip
  private tongueCandBuf = new Uint8Array(MAP_SIZE * MAP_SIZE); // 0=no, 1=extension candidate, 2=inner-mouth seed
  private tongueBlobMask = new Uint8Array(MAP_SIZE * MAP_SIZE); // Final connected-component tongue mask
  private bfsVisited = new Uint8Array(MAP_SIZE * MAP_SIZE);
  private bfsQueue = new Int32Array(MAP_SIZE * MAP_SIZE);
  private compPixels = new Int32Array(MAP_SIZE * MAP_SIZE);

  // Directional micro-relief crease buffers (Horizontal, Vertical, Isotropic)
  private creaseHBuf = new Float32Array(MAP_SIZE * MAP_SIZE);
  private creaseVBuf = new Float32Array(MAP_SIZE * MAP_SIZE);
  private creaseIsoBuf = new Float32Array(MAP_SIZE * MAP_SIZE);

  private depthRgba = new Uint8ClampedArray(MAP_SIZE * MAP_SIZE * 4);
  private normalsRgba = new Uint8ClampedArray(MAP_SIZE * MAP_SIZE * 4);
  private shadowRgba = new Uint8ClampedArray(MAP_SIZE * MAP_SIZE * 4);
  private cheekReliefRgba = new Uint8ClampedArray(MAP_SIZE * MAP_SIZE * 4);
  private oralSegRgba = new Uint8ClampedArray(MAP_SIZE * MAP_SIZE * 4);
  private wrinklesRgba = new Uint8ClampedArray(MAP_SIZE * MAP_SIZE * 4);

  // Reusable polygon coordinate buffers
  private ovalX = new Float32Array(FACE_OVAL_RING.length);
  private ovalY = new Float32Array(FACE_OVAL_RING.length);
  private inLipX = new Float32Array(INNER_LIP_RING.length);
  private inLipY = new Float32Array(INNER_LIP_RING.length);
  private outLipX = new Float32Array(OUTER_LIP_RING.length);
  private outLipY = new Float32Array(OUTER_LIP_RING.length);

  private anchorX = new Float32Array(DEPTH_ANCHOR_INDICES.length);
  private anchorY = new Float32Array(DEPTH_ANCHOR_INDICES.length);
  private anchorZ = new Float32Array(DEPTH_ANCHOR_INDICES.length);

  private baseline: NeutralBaseline = {
    calibrated: false,
    cheekReliefL: 0,
    cheekReliefR: 0,
    cheekWidthRatioL: 0.42,
    cheekWidthRatioR: 0.42,
    cheekLumRatioL: 0.96,
    cheekLumRatioR: 0.96,
    cheekGradL: 0.08,
    cheekGradR: 0.08,
    lipCenterZ: 0,
    depthMap: new Float32Array(MAP_SIZE * MAP_SIZE),
    creaseHMap: new Float32Array(MAP_SIZE * MAP_SIZE),
    creaseVMap: new Float32Array(MAP_SIZE * MAP_SIZE),
    creaseIsoMap: new Float32Array(MAP_SIZE * MAP_SIZE),
  };

  private smoothedMetrics = this.emptyMetrics();

  private emptyMetrics(): OpticalMapsMetrics {
    return {
      cheekPuffL: 0,
      cheekPuffR: 0,
      cheekPuff: 0,
      cheekSuckL: 0,
      cheekSuckR: 0,
      mouthOpenDepth: 0,
      mouthShadowDensity: 0,
      teethVisibility: 0,
      tongueCoverage: 0,
      tongueProtrusionDepth: 0,
      tongue5Dof: {
        out: 0,
        left: 0,
        right: 0,
        up: 0,
        down: 0,
        confidence: 0,
        tipNorm: null,
        centroidNorm: null,
        blobPixels: 0,
      },
      lipProtrusion: 0,
      wrinkles: {
        foreheadWrinkles: 0,
        glabellaFurrow: 0,
        noseBridgeWrinkles: 0,
        crowsFeetL: 0,
        crowsFeetR: 0,
        nasolabialFoldL: 0,
        nasolabialFoldR: 0,
        chinDimple: 0,
        grimaceIntensity: 0,
      },
      skinLuminance: 135,
      oralCavityLuminance: 40,
      baselineCalibrated: false,
      computeMs: 0,
      resolution: MAP_SIZE,
    };
  }

  private lastRawFeatures = {
    cheekReliefL: 0,
    cheekReliefR: 0,
    cheekWidthRatioL: 0.42,
    cheekWidthRatioR: 0.42,
    cheekLumRatioL: 0.96,
    cheekLumRatioR: 0.96,
    cheekGradL: 0.08,
    cheekGradR: 0.08,
    lipCenterZ: 0,
  };

  private lastFrame: OpticalMapsFrame | null = null;

  constructor() {
    if (typeof document !== 'undefined') {
      this.canvas = document.createElement('canvas');
      this.canvas.width = MAP_SIZE;
      this.canvas.height = MAP_SIZE;
      this.ctx = this.canvas.getContext('2d', { willReadFrequently: true });
    }
  }

  /**
   * Capture current resting face shading, cheek width, depth relief & resting skin crease maps
   * as neutral zero baseline. Call when relaxed (mouth closed, smooth forehead/brows, relaxed cheeks).
   */
  public calibrateNeutralBaseline(): boolean {
    if (!this.lastFrame) return false;
    this.baseline = {
      calibrated: true,
      ...this.lastRawFeatures,
      depthMap: new Float32Array(this.depthBuf),
      creaseHMap: new Float32Array(this.creaseHBuf),
      creaseVMap: new Float32Array(this.creaseVBuf),
      creaseIsoMap: new Float32Array(this.creaseIsoBuf),
    };
    this.smoothedMetrics = this.emptyMetrics();
    return true;
  }

  public resetBaseline(): void {
    this.baseline.calibrated = false;
    this.baseline.depthMap.fill(0);
    this.baseline.creaseHMap.fill(0);
    this.baseline.creaseVMap.fill(0);
    this.baseline.creaseIsoMap.fill(0);
    this.clearFrame();
  }

  public clearFrame(): null {
    if (this.lastFrame) this.smoothedMetrics = this.emptyMetrics();
    this.lastFrame = null;
    return null;
  }

  public processVideoFrame(
    video: HTMLVideoElement,
    landmarks: NormalizedLandmark[],
    timestamp: number,
    tongueVisible: boolean
  ): OpticalMapsFrame | null {
    if (!this.ctx || !this.canvas || video.videoWidth === 0 || video.videoHeight === 0) {
      return this.clearFrame();
    }
    if (landmarks.length < 468) return this.clearFrame();

    const roi = this.computeFaceRoi(landmarks);
    if (!roi) return this.clearFrame();
    const vw = video.videoWidth;
    const vh = video.videoHeight;

    try {
      this.ctx.drawImage(
        video,
        roi.x * vw,
        roi.y * vh,
        roi.w * vw,
        roi.h * vh,
        0,
        0,
        this.size,
        this.size
      );
      const imgData = this.ctx.getImageData(0, 0, this.size, this.size);
      return this.processRgbBuffer(imgData.data, landmarks, roi, timestamp, tongueVisible);
    } catch {
      return this.clearFrame();
    }
  }

  /**
   * Pure deterministic pixel + landmark analyzer (directly testable in Node without DOM/WebGL).
   */
  public processRgbBuffer(
    rgba: Uint8ClampedArray,
    landmarks: NormalizedLandmark[],
    roi: { x: number; y: number; w: number; h: number },
    timestamp: number,
    tongueVisible: boolean
  ): OpticalMapsFrame {
    const t0 = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const S = this.size;
    const totalPx = S * S;

    const toRoiX = (nx: number) => ((nx - roi.x) / Math.max(0.01, roi.w)) * (S - 1);
    const toRoiY = (ny: number) => ((ny - roi.y) / Math.max(0.01, roi.h)) * (S - 1);
    const fromRoiX = (rx: number) => roi.x + (rx / (S - 1)) * roi.w;
    const fromRoiY = (ry: number) => roi.y + (ry / (S - 1)) * roi.h;

    // 1. Project anatomical polygons into ROI pixel coordinates
    for (let i = 0; i < FACE_OVAL_RING.length; i++) {
      const lm = landmarks[FACE_OVAL_RING[i]];
      this.ovalX[i] = toRoiX(lm.x);
      this.ovalY[i] = toRoiY(lm.y);
    }
    for (let i = 0; i < INNER_LIP_RING.length; i++) {
      const lm = landmarks[INNER_LIP_RING[i]];
      this.inLipX[i] = toRoiX(lm.x);
      this.inLipY[i] = toRoiY(lm.y);
    }
    for (let i = 0; i < OUTER_LIP_RING.length; i++) {
      const lm = landmarks[OUTER_LIP_RING[i]];
      this.outLipX[i] = toRoiX(lm.x);
      this.outLipY[i] = toRoiY(lm.y);
    }

    let inLipMinX = S, inLipMaxX = 0, inLipMinY = S, inLipMaxY = 0;
    for (let i = 0; i < INNER_LIP_RING.length; i++) {
      if (this.inLipX[i] < inLipMinX) inLipMinX = this.inLipX[i];
      if (this.inLipX[i] > inLipMaxX) inLipMaxX = this.inLipX[i];
      if (this.inLipY[i] < inLipMinY) inLipMinY = this.inLipY[i];
      if (this.inLipY[i] > inLipMaxY) inLipMaxY = this.inLipY[i];
    }

    let outLipMinX = S, outLipMaxX = 0, outLipMinY = S, outLipMaxY = 0;
    for (let i = 0; i < OUTER_LIP_RING.length; i++) {
      if (this.outLipX[i] < outLipMinX) outLipMinX = this.outLipX[i];
      if (this.outLipX[i] > outLipMaxX) outLipMaxX = this.outLipX[i];
      if (this.outLipY[i] < outLipMinY) outLipMinY = this.outLipY[i];
      if (this.outLipY[i] > outLipMaxY) outLipMaxY = this.outLipY[i];
    }

    // 2. Luminance extraction & adaptive skin tone reference (forehead + nose bridge + philtrum + malar)
    for (let i = 0; i < totalPx; i++) {
      const p4 = i * 4;
      this.lumBuf[i] = 0.2126 * rgba[p4] + 0.7152 * rgba[p4 + 1] + 0.0722 * rgba[p4 + 2];
    }

    const refPoints = [151, 168, 6, 164, 101, 330];
    let skinLumSum = 0;
    let skinCrSum = 0;
    let skinSatSum = 0;
    let skinCount = 0;
    for (const idx of refPoints) {
      const lm = landmarks[idx];
      if (!lm) continue;
      const rx = Math.round(Math.max(1, Math.min(S - 2, toRoiX(lm.x))));
      const ry = Math.round(Math.max(1, Math.min(S - 2, toRoiY(lm.y))));
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          const pi = (ry + dy) * S + (rx + dx);
          const p4 = pi * 4;
          const r = rgba[p4], g = rgba[p4 + 1], b = rgba[p4 + 2];
          skinLumSum += this.lumBuf[pi];
          skinCrSum += 128 + 0.5 * r - 0.418688 * g - 0.081312 * b;
          const mx = Math.max(r, g, b);
          const mn = Math.min(r, g, b);
          skinSatSum += mx > 0 ? (mx - mn) / mx : 0.22;
          skinCount++;
        }
      }
    }
    const refSkinLum = Math.max(28, skinCount > 0 ? skinLumSum / skinCount : 135);
    const refSkinCr = skinCount > 0 ? skinCrSum / skinCount : 140;
    const refSkinSat = skinCount > 0 ? skinSatSum / skinCount : 0.24;

    // 2b. Sample Upper Lip chromatic reference (landmarks 0, 37, 267 -> strictly upper vermilion)
    // Used so bare lower lips matching upper lip vermilion never false-trigger tongue outside inner mouth!
    const upperLipSamplePts = [0, 37, 267];
    let lipLumSum = 0, lipCrSum = 0, lipSatSum = 0, lipCount = 0;
    for (const idx of upperLipSamplePts) {
      const lm = landmarks[idx];
      if (!lm) continue;
      const rx = Math.round(Math.max(1, Math.min(S - 2, toRoiX(lm.x))));
      const ry = Math.round(Math.max(1, Math.min(S - 2, toRoiY(lm.y) + 1)));
      const pi = ry * S + rx;
      const p4 = pi * 4;
      const r = rgba[p4], g = rgba[p4 + 1], b = rgba[p4 + 2];
      lipLumSum += this.lumBuf[pi];
      lipCrSum += 128 + 0.5 * r - 0.418688 * g - 0.081312 * b;
      const mx = Math.max(r, g, b);
      const mn = Math.min(r, g, b);
      lipSatSum += mx > 0 ? (mx - mn) / mx : 0.3;
      lipCount++;
    }
    const refLipLum = lipCount > 0 ? lipLumSum / lipCount : refSkinLum * 0.85;
    const refLipCr = lipCount > 0 ? lipCrSum / lipCount : refSkinCr + 12;
    const refLipSat = lipCount > 0 ? lipSatSum / lipCount : Math.max(0.28, refSkinSat + 0.08);

    // 3. Build Geometric 3D Anchor Z-Field (near = high value 0..1)
    let minZ = Infinity;
    let maxZ = -Infinity;
    for (let k = 0; k < DEPTH_ANCHOR_INDICES.length; k++) {
      const lm = landmarks[DEPTH_ANCHOR_INDICES[k]];
      this.anchorX[k] = toRoiX(lm.x);
      this.anchorY[k] = toRoiY(lm.y);
      const z = -(lm.z ?? 0);
      this.anchorZ[k] = z;
      if (z < minZ) minZ = z;
      if (z > maxZ) maxZ = z;
    }
    const zSpan = Math.max(0.02, maxZ - minZ);
    for (let k = 0; k < DEPTH_ANCHOR_INDICES.length; k++) {
      this.anchorZ[k] = clamp01((this.anchorZ[k] - minZ) / zSpan);
    }

    // Mouth geometry references
    const ul = landmarks[13];
    const ll = landmarks[14];
    const lo = landmarks[17];
    const cL = landmarks[78];
    const cR = landmarks[308];
    const nose = landmarks[1];
    const chin = landmarks[152];
    const glab = landmarks[168];

    const mouthWidth = Math.max(0.02, Math.hypot(cR.x - cL.x, cR.y - cL.y));
    const mouthOpenH = Math.max(0, ll.y - ul.y);
    const openRatio = mouthOpenH / mouthWidth;
    const faceH = Math.max(0.05, Math.hypot(chin.x - glab.x, chin.y - glab.y));

    const upperLipInnerRoiY = toRoiY(ul.y);
    const lowerLipInnerRoiY = toRoiY(ll.y);
    const lowerLipOuterRoiY = toRoiY(lo.y);
    const mouthCenterRoiX = (toRoiX(cL.x) + toRoiX(cR.x)) * 0.5;
    const mouthCenterRoiY = (upperLipInnerRoiY + lowerLipInnerRoiY) * 0.5;
    const mouthHalfWidthRoi = Math.max(4.5, Math.abs(toRoiX(cR.x) - toRoiX(cL.x)) * 0.5);
    const lipThickRoi = Math.max(2.0, lowerLipOuterRoiY - lowerLipInnerRoiY);
    const apronMaxY = Math.min(S - 1, lowerLipOuterRoiY + Math.max(9, lipThickRoi * 2.6));

    // Oral cavity statistics accumulators
    let innerMouthPixels = 0;
    let shadowPixels = 0;
    let teethPixels = 0;
    let oralLumSum = 0;

    this.oralClassBuf.fill(0);
    this.tongueCandBuf.fill(0);
    this.tongueBlobMask.fill(0);

    // 4. First Pass: Masks, Oral Pixel Classification (Shadow / Teeth / Tongue Seed / Extension Candidate) & Base Depth
    const nAnchors = DEPTH_ANCHOR_INDICES.length;
    const sig2 = 175.0;

    for (let y = 0; y < S; y++) {
      for (let x = 0; x < S; x++) {
        const idx = y * S + x;
        const p4 = idx * 4;
        const r = rgba[p4];
        const g = rgba[p4 + 1];
        const b = rgba[p4 + 2];
        const lum = this.lumBuf[idx];

        const inFace = pointInPolygon(x, y, this.ovalX, this.ovalY, FACE_OVAL_RING.length);
        this.faceMask[idx] = inFace ? 1 : 0;

        const inInnerLip =
          openRatio > 0.04 &&
          x >= inLipMinX &&
          x <= inLipMaxX &&
          y >= inLipMinY &&
          y <= inLipMaxY &&
          pointInPolygon(x, y, this.inLipX, this.inLipY, INNER_LIP_RING.length);
        this.innerLipMask[idx] = inInnerLip ? 1 : 0;

        const inOuterLip =
          x >= outLipMinX &&
          x <= outLipMaxX &&
          y >= outLipMinY &&
          y <= outLipMaxY &&
          pointInPolygon(x, y, this.outLipX, this.outLipY, OUTER_LIP_RING.length);
        this.outerLipMask[idx] = inOuterLip ? 1 : 0;

        // Color space features
        const maxC = Math.max(r, g, b);
        const minC = Math.min(r, g, b);
        const diff = maxC - minC;
        let hue = 0;
        if (diff > 0) {
          if (maxC === r) hue = ((g - b) / diff + (g < b ? 6 : 0)) * 60;
          else if (maxC === g) hue = ((b - r) / diff + 2) * 60;
          else hue = ((r - g) / diff + 4) * 60;
        }
        const sat = maxC > 0 ? diff / maxC : 0;
        const val = maxC / 255;
        const cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b;

        const isDarkOralShadow =
          lum < refSkinLum * 0.41 || val < 0.19 || (r < 54 && g < 46 && b < 46);
        const isTeeth =
          !isDarkOralShadow &&
          ((sat < 0.17 && lum > refSkinLum * 0.7) ||
            (r > 135 && g > 125 && b > 115 && Math.abs(r - g) < 22 && Math.abs(r - b) < 24));

        // Mucosal pink-coral criteria (adaptive to both actor's skin AND actor's upper lip)
        const isMucosalHue = hue >= 326 || hue <= 26;
        const hasRedExcess = r - g >= 18;
        const isTongueChrom =
          !isDarkOralShadow &&
          !isTeeth &&
          isMucosalHue &&
          hasRedExcess &&
          cr >= Math.max(142, refSkinCr + 5.5) &&
          sat >= Math.max(0.18, refSkinSat * 0.9);

        if (inInnerLip) {
          innerMouthPixels++;
          oralLumSum += lum;
          if (isDarkOralShadow) {
            shadowPixels++;
            this.oralClassBuf[idx] = 1;
          } else if (isTeeth) {
            teethPixels++;
            this.oralClassBuf[idx] = 2;
          } else if (isTongueChrom && openRatio > 0.07) {
            // Strong inner-mouth tongue seed!
            this.tongueCandBuf[idx] = 2;
          }
        } else if (openRatio > 0.075) {
          // Sub-lip / peri-oral protrusion apron (only grows via 4-connected BFS from inner-mouth seeds!)
          const inApron =
            y >= upperLipInnerRoiY - 2 &&
            y <= apronMaxY &&
            Math.abs(x - mouthCenterRoiX) <= mouthHalfWidthRoi * 1.12;
          if (inApron && isTongueChrom) {
            // Check whether pixel is either distinct from bare skin/lip OR bridges across lower inner lip
            const nearLowerStomion = Math.abs(y - lowerLipInnerRoiY) <= 2.2 && Math.abs(x - mouthCenterRoiX) <= mouthHalfWidthRoi * 0.75;
            const distinctFromBareLip =
              Math.abs(cr - refLipCr) > 5.5 ||
              Math.abs(lum - refLipLum) > 16 ||
              sat > refLipSat + 0.06 ||
              !inOuterLip; // Below outer lip onto chin: mucosal pink cannot be chin skin!

            if (distinctFromBareLip || nearLowerStomion) {
              this.tongueCandBuf[idx] = 1;
            }
          }
        }

        if (inOuterLip && this.oralClassBuf[idx] === 0) {
          this.oralClassBuf[idx] = 3;
        }

        // Compute Smooth Hybrid Depth Value
        let depthVal = 0.04;
        if (inFace) {
          let wSum = 0;
          let zSum = 0;
          for (let k = 0; k < nAnchors; k++) {
            const dx = x - this.anchorX[k];
            const dy = y - this.anchorY[k];
            const d2 = dx * dx + dy * dy;
            if (d2 < 780) {
              const w = 1.0 / (d2 + sig2 * 0.18);
              wSum += w;
              zSum += this.anchorZ[k] * w;
            }
          }
          const geomZ = wSum > 0 ? zSum / wSum : 0.4;
          const relLum = (lum - refSkinLum) / Math.max(45, refSkinLum);
          const sfsRelief = Math.max(-0.22, Math.min(0.22, relLum * 0.24));
          depthVal = clamp01(geomZ * 0.78 + 0.14 + sfsRelief);

          if (inInnerLip && isDarkOralShadow) {
            depthVal = Math.max(0.05, depthVal * 0.28);
          } else if (inInnerLip && isTeeth) {
            depthVal = Math.max(0.28, depthVal * 0.72);
          }
        }
        this.depthBuf[idx] = depthVal;
      }
    }

    // 4b. Morphological 4-Connected BFS Tongue Blob Extraction (seeded from inner mouth cavity!)
    // Skin colour and mouth connectivity alone also pick up gums and lips. Require protrusion evidence
    // from the independent tracker before painting the blob or using it to estimate tongue pose.
    this.bfsVisited.fill(0);
    let bestBlobCount = 0;
    let bestBlobSeedCount = 0;
    let bestSumX = 0;
    let bestSumY = 0;
    let bestMaxY = 0;
    let bestMinY = S;
    let bestTipX = mouthCenterRoiX;
    let bestTipY = mouthCenterRoiY;
    let bestMaxDistFromBase = -1;

    if (tongueVisible && openRatio > 0.07) {
      const minXScan = Math.max(1, Math.floor(mouthCenterRoiX - mouthHalfWidthRoi * 1.15));
      const maxXScan = Math.min(S - 2, Math.ceil(mouthCenterRoiX + mouthHalfWidthRoi * 1.15));
      const minYScan = Math.max(1, Math.floor(upperLipInnerRoiY - 2));
      const maxYScan = Math.min(S - 2, Math.ceil(apronMaxY));

      for (let sy = minYScan; sy <= maxYScan; sy++) {
        for (let sx = minXScan; sx <= maxXScan; sx++) {
          const sIdx = sy * S + sx;
          // Only start BFS from validated inner-mouth tongue seeds (value === 2)
          if (this.tongueCandBuf[sIdx] !== 2 || this.bfsVisited[sIdx]) continue;

          let qHead = 0;
          let qTail = 0;
          this.bfsQueue[qTail++] = sIdx;
          this.bfsVisited[sIdx] = 1;

          let compLen = 0;
          let seedHits = 0;
          let sumX = 0;
          let sumY = 0;
          let maxY = 0;
          let minY = S;
          let tipX = sx;
          let tipY = sy;
          let maxDistBase = -1;

          while (qHead < qTail) {
            const cur = this.bfsQueue[qHead++];
            this.compPixels[compLen++] = cur;
            if (this.tongueCandBuf[cur] === 2) seedHits++;

            const cx = cur % S;
            const cy = (cur - cx) / S;
            sumX += cx;
            sumY += cy;
            if (cy > maxY) maxY = cy;
            if (cy < minY) minY = cy;

            // Tip is the furthest tongue pixel radially from the open oral cavity center
            const dBase = Math.hypot((cx - mouthCenterRoiX) * 1.05, cy - mouthCenterRoiY);
            if (dBase > maxDistBase) {
              maxDistBase = dBase;
              tipX = cx;
              tipY = cy;
            }

            // Explore 4-neighbors
            const n0 = cur - 1;
            const n1 = cur + 1;
            const n2 = cur - S;
            const n3 = cur + S;

            if (cx > minXScan && !this.bfsVisited[n0] && this.tongueCandBuf[n0] > 0) {
              this.bfsVisited[n0] = 1;
              this.bfsQueue[qTail++] = n0;
            }
            if (cx < maxXScan && !this.bfsVisited[n1] && this.tongueCandBuf[n1] > 0) {
              this.bfsVisited[n1] = 1;
              this.bfsQueue[qTail++] = n1;
            }
            if (cy > minYScan && !this.bfsVisited[n2] && this.tongueCandBuf[n2] > 0) {
              this.bfsVisited[n2] = 1;
              this.bfsQueue[qTail++] = n2;
            }
            if (cy < maxYScan && !this.bfsVisited[n3] && this.tongueCandBuf[n3] > 0) {
              this.bfsVisited[n3] = 1;
              this.bfsQueue[qTail++] = n3;
            }
          }

          if (compLen > bestBlobCount && compLen >= 8 && seedHits >= 4) {
            // Clear previous best mask if superseded
            if (bestBlobCount > 0) this.tongueBlobMask.fill(0);
            for (let i = 0; i < compLen; i++) {
              const pi = this.compPixels[i];
              this.tongueBlobMask[pi] = 1;
              // Raise validated protruding tongue forward in the hybrid depth map!
              this.depthBuf[pi] = clamp01(this.depthBuf[pi] + 0.2);
            }
            bestBlobCount = compLen;
            bestBlobSeedCount = seedHits;
            bestSumX = sumX;
            bestSumY = sumY;
            bestMaxY = maxY;
            bestMinY = minY;
            bestTipX = tipX;
            bestTipY = tipY;
            bestMaxDistFromBase = maxDistBase;
          }
        }
      }
    }

    // 4c. Render Depth, Shadow/AO, and 4-Class Oral Segmentation RGBA Maps
    for (let y = 0; y < S; y++) {
      for (let x = 0; x < S; x++) {
        const idx = y * S + x;
        const p4 = idx * 4;
        const inFace = this.faceMask[idx] === 1;
        const lum = this.lumBuf[idx];
        const oralClass = this.oralClassBuf[idx];
        const isValidatedTongue = this.tongueBlobMask[idx] === 1;

        // Depth RGBA
        if (inFace || isValidatedTongue) {
          const [dr, dg, db] = depthColorRgb(this.depthBuf[idx]);
          this.depthRgba[p4] = dr;
          this.depthRgba[p4 + 1] = dg;
          this.depthRgba[p4 + 2] = db;
          this.depthRgba[p4 + 3] = 255;
        } else {
          this.depthRgba[p4] = 8;
          this.depthRgba[p4 + 1] = 12;
          this.depthRgba[p4 + 2] = 22;
          this.depthRgba[p4 + 3] = 255;
        }

        // Shadow / AO RGBA
        const lumRatio = lum / refSkinLum;
        const occlusion = clamp01(1.0 - lumRatio * 0.92);
        if (inFace) {
          if (oralClass === 1) {
            this.shadowRgba[p4] = 124;
            this.shadowRgba[p4 + 1] = 58;
            this.shadowRgba[p4 + 2] = 237;
            this.shadowRgba[p4 + 3] = 255;
          } else {
            const aoBright = Math.round((1.0 - occlusion) * 235);
            this.shadowRgba[p4] = Math.round(aoBright * 0.92);
            this.shadowRgba[p4 + 1] = Math.round(aoBright * 0.96);
            this.shadowRgba[p4 + 2] = Math.min(255, Math.round(aoBright * 1.05));
            this.shadowRgba[p4 + 3] = 255;
          }
        } else {
          this.shadowRgba[p4] = 10;
          this.shadowRgba[p4 + 1] = 14;
          this.shadowRgba[p4 + 2] = 24;
          this.shadowRgba[p4 + 3] = 255;
        }

        // 4-Class Oral Segmentation RGBA (using BFS-validated tongue!)
        if (isValidatedTongue) {
          // Highlight tracked tip with bright rose-white dot
          const isTip = bestBlobCount >= 8 && Math.hypot(x - bestTipX, y - bestTipY) <= 1.6;
          this.oralSegRgba[p4] = isTip ? 255 : 244;
          this.oralSegRgba[p4 + 1] = isTip ? 228 : 63;
          this.oralSegRgba[p4 + 2] = isTip ? 236 : 94;
          this.oralSegRgba[p4 + 3] = 255;
        } else if (oralClass === 1) {
          this.oralSegRgba[p4] = 99;
          this.oralSegRgba[p4 + 1] = 102;
          this.oralSegRgba[p4 + 2] = 241;
          this.oralSegRgba[p4 + 3] = 255;
        } else if (oralClass === 2) {
          this.oralSegRgba[p4] = 241;
          this.oralSegRgba[p4 + 1] = 248;
          this.oralSegRgba[p4 + 2] = 255;
          this.oralSegRgba[p4 + 3] = 255;
        } else if (oralClass === 3) {
          this.oralSegRgba[p4] = 217;
          this.oralSegRgba[p4 + 1] = 119;
          this.oralSegRgba[p4 + 2] = 6;
          this.oralSegRgba[p4 + 3] = 255;
        } else if (inFace) {
          const gray = Math.round(lum * 0.28);
          this.oralSegRgba[p4] = gray;
          this.oralSegRgba[p4 + 1] = Math.round(gray * 1.08);
          this.oralSegRgba[p4 + 2] = Math.round(gray * 1.18);
          this.oralSegRgba[p4 + 3] = 255;
        } else {
          this.oralSegRgba[p4] = 8;
          this.oralSegRgba[p4 + 1] = 12;
          this.oralSegRgba[p4 + 2] = 22;
          this.oralSegRgba[p4 + 3] = 255;
        }
      }
    }

    // 5. Photometric Normals, Cheek Relief Map & Directional Wrinkle / Micro-Crease Map
    const normalStrength = 4.6;
    const hasBase = this.baseline.calibrated;
    const invRefLum = 1.0 / Math.max(32, refSkinLum);

    for (let y = 0; y < S; y++) {
      const ym1 = y > 0 ? y - 1 : 0;
      const yp1 = y < S - 1 ? y + 1 : S - 1;
      const ym2 = y > 1 ? y - 2 : ym1;
      const yp2 = y < S - 2 ? y + 2 : yp1;
      for (let x = 0; x < S; x++) {
        const idx = y * S + x;
        const p4 = idx * 4;
        if (!this.faceMask[idx]) {
          this.creaseHBuf[idx] = 0;
          this.creaseVBuf[idx] = 0;
          this.creaseIsoBuf[idx] = 0;

          this.normalsRgba[p4] = 12;
          this.normalsRgba[p4 + 1] = 16;
          this.normalsRgba[p4 + 2] = 28;
          this.normalsRgba[p4 + 3] = 255;

          this.cheekReliefRgba[p4] = 8;
          this.cheekReliefRgba[p4 + 1] = 12;
          this.cheekReliefRgba[p4 + 2] = 22;
          this.cheekReliefRgba[p4 + 3] = 255;

          this.wrinklesRgba[p4] = 8;
          this.wrinklesRgba[p4 + 1] = 12;
          this.wrinklesRgba[p4 + 2] = 22;
          this.wrinklesRgba[p4 + 3] = 255;
          continue;
        }

        const xm1 = x > 0 ? x - 1 : 0;
        const xp1 = x < S - 1 ? x + 1 : S - 1;
        const xm2 = x > 1 ? x - 2 : xm1;
        const xp2 = x < S - 2 ? x + 2 : xp1;

        const dTL = this.depthBuf[ym1 * S + xm1];
        const dTC = this.depthBuf[ym1 * S + x];
        const dTR = this.depthBuf[ym1 * S + xp1];
        const dML = this.depthBuf[y * S + xm1];
        const dMR = this.depthBuf[y * S + xp1];
        const dBL = this.depthBuf[yp1 * S + xm1];
        const dBC = this.depthBuf[yp1 * S + x];
        const dBR = this.depthBuf[yp1 * S + xp1];

        const gx = (dTR + 2 * dMR + dBR - (dTL + 2 * dML + dBL)) * normalStrength;
        const gy = (dBL + 2 * dBC + dBR - (dTL + 2 * dTC + dTR)) * normalStrength;
        const gz = 1.0;
        const invLen = 1.0 / Math.hypot(gx, gy, gz);

        const nx = -gx * invLen;
        const ny = -gy * invLen;
        const nz = gz * invLen;

        this.normalsRgba[p4] = Math.round((nx * 0.5 + 0.5) * 255);
        this.normalsRgba[p4 + 1] = Math.round((ny * 0.5 + 0.5) * 255);
        this.normalsRgba[p4 + 2] = Math.round((nz * 0.5 + 0.5) * 255);
        this.normalsRgba[p4 + 3] = 255;

        // Signed Relief Map (Cheek inflation / suction)
        const laplacian = 4 * this.depthBuf[idx] - dTC - dBC - dML - dMR;
        const signedDelta = hasBase
          ? (this.depthBuf[idx] - this.baseline.depthMap[idx]) * 3.4
          : laplacian * 16.0;

        if (signedDelta >= 0) {
          const u = clamp01(signedDelta);
          this.cheekReliefRgba[p4] = Math.round(28 + u * 227);
          this.cheekReliefRgba[p4 + 1] = Math.round(34 + u * 96);
          this.cheekReliefRgba[p4 + 2] = Math.round(48 - u * 26);
          this.cheekReliefRgba[p4 + 3] = 255;
        } else {
          const u = clamp01(-signedDelta);
          this.cheekReliefRgba[p4] = Math.round(28 - u * 16);
          this.cheekReliefRgba[p4 + 1] = Math.round(34 + u * 170);
          this.cheekReliefRgba[p4 + 2] = Math.round(48 + u * 202);
          this.cheekReliefRgba[p4 + 3] = 255;
        }

        // High-Frequency Directional Crease / Wrinkle Valley Detection (multi-scale 1px & 2px)
        const lC = this.lumBuf[idx];
        const lUp = (this.lumBuf[ym1 * S + x] + this.lumBuf[ym2 * S + x]) * 0.5;
        const lDn = (this.lumBuf[yp1 * S + x] + this.lumBuf[yp2 * S + x]) * 0.5;
        const lLt = (this.lumBuf[y * S + xm1] + this.lumBuf[y * S + xm2]) * 0.5;
        const lRt = (this.lumBuf[y * S + xp1] + this.lumBuf[y * S + xp2]) * 0.5;
        const lD1 = (this.lumBuf[ym1 * S + xm1] + this.lumBuf[yp1 * S + xp1]) * 0.5;
        const lD2 = (this.lumBuf[ym1 * S + xp1] + this.lumBuf[yp1 * S + xm1]) * 0.5;

        // Positive valley when center pixel is darker than its opposing ridge neighbors!
        const cH = Math.max(0, ((lUp + lDn) * 0.5 - lC) * invRefLum);
        const cV = Math.max(0, ((lLt + lRt) * 0.5 - lC) * invRefLum);
        const cIso = Math.max(0, ((lUp + lDn + lLt + lRt + lD1 + lD2) / 6.0 - lC) * invRefLum);

        this.creaseHBuf[idx] = cH;
        this.creaseVBuf[idx] = cV;
        this.creaseIsoBuf[idx] = cIso;

        // Dynamic wrinkle highlight (subtracting calibrated static resting creases so only grimace creases glow!)
        const dynH = hasBase ? Math.max(0, cH - this.baseline.creaseHMap[idx] * 0.85) : cH;
        const dynV = hasBase ? Math.max(0, cV - this.baseline.creaseVMap[idx] * 0.85) : cV;
        const dynIso = hasBase ? Math.max(0, cIso - this.baseline.creaseIsoMap[idx] * 0.85) : cIso;
        const wrinkleStrength = clamp01(Math.max(dynH, dynV, dynIso) * 7.5);

        const baseGray = Math.round(lC * 0.24);
        if (wrinkleStrength > 0.08 && !this.innerLipMask[idx]) {
          // Glow amber -> gold -> hot white along dynamic skin folds/wrinkles
          const w = wrinkleStrength;
          this.wrinklesRgba[p4] = Math.min(255, Math.round(baseGray + w * 245));
          this.wrinklesRgba[p4 + 1] = Math.min(255, Math.round(baseGray * 1.05 + w * 185));
          this.wrinklesRgba[p4 + 2] = Math.min(255, Math.round(baseGray * 1.15 + Math.max(0, w - 0.5) * 210));
          this.wrinklesRgba[p4 + 3] = 255;
        } else {
          this.wrinklesRgba[p4] = baseGray;
          this.wrinklesRgba[p4 + 1] = Math.round(baseGray * 1.08);
          this.wrinklesRgba[p4 + 2] = Math.round(baseGray * 1.22);
          this.wrinklesRgba[p4 + 3] = 255;
        }
      }
    }

    // 6. Quantitative Cheek Inflation & Suction Analysis
    const sampleCheekPatch = (lmSet: typeof CHEEK_LM_L) => {
      const cLm = landmarks[lmSet.center];
      const oLm = landmarks[lmSet.outer];
      const lLm = landmarks[lmSet.lower];
      const bLm = landmarks[lmSet.boundary];

      const cx = Math.round(Math.max(5, Math.min(S - 6, toRoiX(cLm.x))));
      const cy = Math.round(Math.max(5, Math.min(S - 6, toRoiY(cLm.y))));

      let coreLum = 0, coreN = 0, coreDepth = 0;
      let ringLum = 0, ringN = 0, ringDepth = 0;
      for (let dy = -7; dy <= 7; dy++) {
        for (let dx = -7; dx <= 7; dx++) {
          const px = cx + dx;
          const py = cy + dy;
          if (px < 0 || px >= S || py < 0 || py >= S) continue;
          const i = py * S + px;
          if (!this.faceMask[i]) continue;
          const r2 = dx * dx + dy * dy;
          if (r2 <= 10) {
            coreLum += this.lumBuf[i];
            coreDepth += this.depthBuf[i];
            coreN++;
          } else if (r2 >= 25 && r2 <= 52) {
            ringLum += this.lumBuf[i];
            ringDepth += this.depthBuf[i];
            ringN++;
          }
        }
      }
      const avgCoreLum = coreN > 0 ? coreLum / coreN : refSkinLum;
      const avgRingLum = ringN > 0 ? ringLum / ringN : refSkinLum;
      const avgCoreDepth = coreN > 0 ? coreDepth / coreN : 0.5;
      const avgRingDepth = ringN > 0 ? ringDepth / ringN : 0.5;

      const domeGradient = (avgCoreLum - avgRingLum) / Math.max(40, refSkinLum);
      const depthDome = avgCoreDepth - avgRingDepth;
      const lumRatio = avgCoreLum / refSkinLum;

      const cheekSpan =
        (Math.hypot(oLm.x - nose.x, oLm.y - nose.y) +
          Math.hypot(lLm.x - nose.x, lLm.y - nose.y) +
          Math.hypot(bLm.x - nose.x, bLm.y - nose.y) * 0.5) /
        (faceH * 2.5);

      return {
        relief: avgCoreDepth,
        widthRatio: cheekSpan,
        lumRatio,
        domeGradient: domeGradient + depthDome * 0.85,
      };
    };

    const cheekL = sampleCheekPatch(CHEEK_LM_L);
    const cheekR = sampleCheekPatch(CHEEK_LM_R);
    const lipCenterZ = -(ul.z ?? 0) - (-(nose.z ?? 0) * 0.5 + -(chin.z ?? 0) * 0.5);

    this.lastRawFeatures = {
      cheekReliefL: cheekL.relief,
      cheekReliefR: cheekR.relief,
      cheekWidthRatioL: cheekL.widthRatio,
      cheekWidthRatioR: cheekR.widthRatio,
      cheekLumRatioL: cheekL.lumRatio,
      cheekLumRatioR: cheekR.lumRatio,
      cheekGradL: cheekL.domeGradient,
      cheekGradR: cheekR.domeGradient,
      lipCenterZ,
    };

    const computeCheekScores = (
      cur: ReturnType<typeof sampleCheekPatch>,
      baseRelief: number,
      baseWidth: number,
      baseLumRatio: number,
      baseGrad: number
    ) => {
      if (!this.baseline.calibrated) return { puff: 0, suck: 0 };
      const dGrad = cur.domeGradient - baseGrad;
      const dLum = cur.lumRatio - baseLumRatio;
      const dWidth = (cur.widthRatio - baseWidth) / Math.max(0.12, baseWidth);
      const dRelief = cur.relief - baseRelief;

      const yawnGate = openRatio > 0.35 ? Math.max(0.2, 1.0 - (openRatio - 0.35) * 1.4) : 1.0;

      const puffSignal =
        Math.max(0, dGrad - 0.025) * 3.1 +
        Math.max(0, dLum - 0.03) * 2.2 +
        Math.max(0, dWidth - 0.015) * 4.5 +
        Math.max(0, dRelief - 0.02) * 2.0;

      const suckSignal =
        Math.max(0, -dGrad - 0.03) * 3.2 +
        Math.max(0, -dLum - 0.04) * 2.5 +
        Math.max(0, -dWidth - 0.015) * 4.0;

      return {
        puff: clamp01(puffSignal * yawnGate),
        suck: clamp01(suckSignal * yawnGate),
      };
    };

    const scoreL = computeCheekScores(
      cheekL,
      this.baseline.cheekReliefL,
      this.baseline.cheekWidthRatioL,
      this.baseline.cheekLumRatioL,
      this.baseline.cheekGradL
    );
    const scoreR = computeCheekScores(
      cheekR,
      this.baseline.cheekReliefR,
      this.baseline.cheekWidthRatioR,
      this.baseline.cheekLumRatioR,
      this.baseline.cheekGradR
    );

    // 7. Anatomical Wrinkle & Grimace Relief Zone Sampling (relative to neutral crease baseline!)
    const sampleWrinkleZone = (
      lmIndices: number[],
      radius: number,
      axis: 'h' | 'v' | 'iso',
      gain: number
    ): number => {
      const buf = axis === 'h' ? this.creaseHBuf : axis === 'v' ? this.creaseVBuf : this.creaseIsoBuf;
      const baseBuf =
        axis === 'h'
          ? this.baseline.creaseHMap
          : axis === 'v'
          ? this.baseline.creaseVMap
          : this.baseline.creaseIsoMap;
      const useBase = this.baseline.calibrated;

      let energySum = 0;
      let peakEnergy = 0;
      let count = 0;
      for (const lmi of lmIndices) {
        const lm = landmarks[lmi];
        if (!lm) continue;
        const cx = Math.round(Math.max(2, Math.min(S - 3, toRoiX(lm.x))));
        const cy = Math.round(Math.max(2, Math.min(S - 3, toRoiY(lm.y))));
        for (let dy = -radius; dy <= radius; dy++) {
          for (let dx = -radius; dx <= radius; dx++) {
            const px = cx + dx;
            const py = cy + dy;
            if (px < 1 || px >= S - 1 || py < 1 || py >= S - 1) continue;
            const i = py * S + px;
            if (!this.faceMask[i] || this.innerLipMask[i]) continue;
            const val = useBase ? Math.max(0, buf[i] - baseBuf[i] * 0.85) : buf[i];
            if (val > 0.018) {
              energySum += val;
              if (val > peakEnergy) peakEnergy = val;
            }
            count++;
          }
        }
      }
      if (count === 0) return 0;
      const meanVal = energySum / count;
      return clamp01((meanVal * 1.4 + peakEnergy * 0.35) * gain);
    };

    const rawWrinkles: WrinkleReliefMetrics = {
      // Forehead horizontal lines (between brow top & hairline)
      foreheadWrinkles: sampleWrinkleZone([151, 108, 337, 109, 338], 4, 'h', 9.5),
      // Glabella vertical "11" frown lines between inner brows
      glabellaFurrow: sampleWrinkleZone([9, 8, 107, 336], 3, 'v', 10.5),
      // Nasal bridge / bunny lines
      noseBridgeWrinkles: sampleWrinkleZone([168, 6, 197, 195, 114, 343], 3, 'h', 9.5),
      // Crow's feet outer eye corners
      crowsFeetL: sampleWrinkleZone([33, 130, 143, 116], 3, 'iso', 10.5),
      crowsFeetR: sampleWrinkleZone([263, 359, 372, 345], 3, 'iso', 10.5),
      // Nasolabial creases
      nasolabialFoldL: sampleWrinkleZone([98, 203, 206, 216], 3, 'iso', 9.0),
      nasolabialFoldR: sampleWrinkleZone([327, 423, 426, 436], 3, 'iso', 9.0),
      // Mentalis chin dimpling
      chinDimple: sampleWrinkleZone([18, 200, 199, 175], 3, 'iso', 9.5),
      grimaceIntensity: 0,
    };
    rawWrinkles.grimaceIntensity = clamp01(
      Math.max(
        rawWrinkles.foreheadWrinkles,
        rawWrinkles.glabellaFurrow,
        rawWrinkles.noseBridgeWrinkles,
        (rawWrinkles.crowsFeetL + rawWrinkles.crowsFeetR) * 0.55,
        (rawWrinkles.nasolabialFoldL + rawWrinkles.nasolabialFoldR) * 0.5,
        rawWrinkles.chinDimple
      )
    );

    // 8. Quantitative Mouth Shadow, Teeth, Lip Protrusion & Connected-Component 5-DOF Tongue Metrics
    const mouthShadowDensity =
      innerMouthPixels >= 6 ? clamp01(shadowPixels / innerMouthPixels) : 0;
    const teethVisibility =
      innerMouthPixels >= 6 ? clamp01((teethPixels / innerMouthPixels) * 1.35) : 0;
    const oralCavityLuminance =
      innerMouthPixels >= 6 ? oralLumSum / innerMouthPixels : refSkinLum;

    const geomOpen = clamp01((openRatio - 0.05) / 0.58);
    const darkDrop = clamp01((refSkinLum - oralCavityLuminance) / Math.max(45, refSkinLum * 0.72));
    const mouthOpenDepth =
      openRatio < 0.045
        ? 0
        : clamp01(geomOpen * 0.62 + Math.max(mouthShadowDensity, darkDrop * 0.85) * geomOpen * 0.52);

    // Connected-component 5-DOF Tongue estimation
    const tongueNormArea = Math.max(16, innerMouthPixels * 1.05);
    const tongueCoverage =
      bestBlobCount >= 8 ? clamp01((bestBlobCount / tongueNormArea) * 1.35) : 0;
    const tongueProtrusionDepth =
      bestBlobCount >= 8 && bestMaxY > lowerLipInnerRoiY
        ? clamp01((bestMaxY - lowerLipInnerRoiY) / (lipThickRoi * 1.75))
        : 0;

    let rawTongueOut = 0;
    let rawTongueLeft = 0;
    let rawTongueRight = 0;
    let rawTongueUp = 0;
    let rawTongueDown = 0;
    let rawTongueConf = 0;
    let tipNorm: { x: number; y: number } | null = null;
    let centroidNorm: { x: number; y: number } | null = null;

    if (bestBlobCount >= 8 && bestBlobSeedCount >= 4) {
      const blobCx = bestSumX / bestBlobCount;
      const blobCy = bestSumY / bestBlobCount;

      // Blend centroid (55%) + extremal tip (45%) for crisp directional tracking without jitter
      const effX = blobCx * 0.55 + bestTipX * 0.45;
      const effY = blobCy * 0.5 + bestTipY * 0.5;

      const normDx = (effX - mouthCenterRoiX) / Math.max(4.0, mouthHalfWidthRoi * 0.78);
      const mouthHalfH = Math.max(3.0, (lowerLipInnerRoiY - upperLipInnerRoiY) * 0.5);
      const normDy = (effY - mouthCenterRoiY) / Math.max(3.2, mouthHalfH + lipThickRoi * 0.45);

      const radialExtension = clamp01((bestMaxDistFromBase - mouthHalfH * 0.35) / (mouthHalfH * 1.25 + lipThickRoi * 1.25));
      rawTongueOut = clamp01(
        tongueCoverage * 0.5 + tongueProtrusionDepth * 0.44 + radialExtension * 0.28
      );

      // Confidence grounded in connected blob area & inner-mouth seed strength
      rawTongueConf = clamp01(
        Math.min(1, bestBlobCount / 22) * 0.6 + Math.min(1, bestBlobSeedCount / 8) * 0.4
      );

      // Directional 5-DOF scaled by connected tongue visibility so upward & sideways poses reach full range
      const dirGain = Math.max(rawTongueConf, rawTongueOut);
      rawTongueLeft = clamp01((normDx - 0.14) * 1.45) * dirGain;
      rawTongueRight = clamp01((-normDx - 0.14) * 1.45) * dirGain;

      // Up: tongue mass reaches upper half of open mouth (near upper lip/teeth) without drooping past lower lip
      const upperReach = clamp01((mouthCenterRoiY - bestMinY) / Math.max(2.8, mouthHalfH));
      rawTongueUp =
        clamp01((-normDy - 0.08) * 1.4 + upperReach * 0.45 * (1 - tongueProtrusionDepth)) *
        dirGain;

      // Down: tongue tip protrudes below lower inner lip toward chin
      rawTongueDown = clamp01(tongueProtrusionDepth * 0.92 + Math.max(0, normDy - 0.22) * 0.45);

      tipNorm = { x: fromRoiX(bestTipX), y: fromRoiY(bestTipY) };
      centroidNorm = { x: fromRoiX(blobCx), y: fromRoiY(blobCy) };
    }

    // Lip forward protrusion
    const lipWidthRatio = mouthWidth / faceH;
    const dLipZ = this.baseline.calibrated ? Math.max(0, lipCenterZ - this.baseline.lipCenterZ) : 0;
    const lipProtrusion = clamp01(
      dLipZ * 16.0 + Math.max(0, 0.34 - lipWidthRatio) * 3.2
    );

    // Fast attack / smooth release temporal smoothing
    const blend = (prev: number, next: number) => {
      const a = next > prev ? 0.58 : 0.34;
      const v = prev * (1 - a) + next * a;
      return v < 0.015 ? 0 : clamp01(v);
    };

    const computeMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0;

    const cLSmoothed = blend(this.smoothedMetrics.cheekPuffL, scoreL.puff);
    const cRSmoothed = blend(this.smoothedMetrics.cheekPuffR, scoreR.puff);
    const prevT = this.smoothedMetrics.tongue5Dof;
    const prevW = this.smoothedMetrics.wrinkles;
    const blendTongue = (prev: number, next: number) => bestBlobCount ? blend(prev, next) : 0;

    this.smoothedMetrics = {
      cheekPuffL: cLSmoothed,
      cheekPuffR: cRSmoothed,
      cheekPuff: Math.max(cLSmoothed, cRSmoothed) * 0.55 + (cLSmoothed + cRSmoothed) * 0.225,
      cheekSuckL: blend(this.smoothedMetrics.cheekSuckL, scoreL.suck),
      cheekSuckR: blend(this.smoothedMetrics.cheekSuckR, scoreR.suck),
      mouthOpenDepth: blend(this.smoothedMetrics.mouthOpenDepth, mouthOpenDepth),
      mouthShadowDensity: blend(this.smoothedMetrics.mouthShadowDensity, mouthShadowDensity),
      teethVisibility: blend(this.smoothedMetrics.teethVisibility, teethVisibility),
      tongueCoverage: blendTongue(this.smoothedMetrics.tongueCoverage, tongueCoverage),
      tongueProtrusionDepth: blendTongue(this.smoothedMetrics.tongueProtrusionDepth, tongueProtrusionDepth),
      tongue5Dof: {
        out: blendTongue(prevT.out, rawTongueOut),
        left: blendTongue(prevT.left, rawTongueLeft),
        right: blendTongue(prevT.right, rawTongueRight),
        up: blendTongue(prevT.up, rawTongueUp),
        down: blendTongue(prevT.down, rawTongueDown),
        confidence: blendTongue(prevT.confidence, rawTongueConf),
        tipNorm,
        centroidNorm,
        blobPixels: bestBlobCount,
      },
      lipProtrusion: blend(this.smoothedMetrics.lipProtrusion, lipProtrusion),
      wrinkles: {
        foreheadWrinkles: blend(prevW.foreheadWrinkles, rawWrinkles.foreheadWrinkles),
        glabellaFurrow: blend(prevW.glabellaFurrow, rawWrinkles.glabellaFurrow),
        noseBridgeWrinkles: blend(prevW.noseBridgeWrinkles, rawWrinkles.noseBridgeWrinkles),
        crowsFeetL: blend(prevW.crowsFeetL, rawWrinkles.crowsFeetL),
        crowsFeetR: blend(prevW.crowsFeetR, rawWrinkles.crowsFeetR),
        nasolabialFoldL: blend(prevW.nasolabialFoldL, rawWrinkles.nasolabialFoldL),
        nasolabialFoldR: blend(prevW.nasolabialFoldR, rawWrinkles.nasolabialFoldR),
        chinDimple: blend(prevW.chinDimple, rawWrinkles.chinDimple),
        grimaceIntensity: blend(prevW.grimaceIntensity, rawWrinkles.grimaceIntensity),
      },
      skinLuminance: Math.round(refSkinLum),
      oralCavityLuminance: Math.round(oralCavityLuminance),
      baselineCalibrated: this.baseline.calibrated,
      computeMs,
      resolution: S,
    };

    this.lastFrame = {
      timestamp,
      width: S,
      height: S,
      metrics: {
        ...this.smoothedMetrics,
        tongue5Dof: { ...this.smoothedMetrics.tongue5Dof },
        wrinkles: { ...this.smoothedMetrics.wrinkles },
      },
      depthRgba: this.depthRgba,
      normalsRgba: this.normalsRgba,
      shadowRgba: this.shadowRgba,
      cheekReliefRgba: this.cheekReliefRgba,
      oralSegRgba: this.oralSegRgba,
      wrinklesRgba: this.wrinklesRgba,
      roi,
    };

    return this.lastFrame;
  }

  private computeFaceRoi(landmarks: NormalizedLandmark[]): OpticalMapsFrame['roi'] | null {
    let minX = 1, maxX = 0, minY = 1, maxY = 0;
    for (let i = 0; i < landmarks.length; i++) {
      const lm = landmarks[i];
      if (!lm || !Number.isFinite(lm.x) || !Number.isFinite(lm.y) || !Number.isFinite(lm.z)) return null;
      if (lm.x < minX) minX = lm.x;
      if (lm.x > maxX) maxX = lm.x;
      if (lm.y < minY) minY = lm.y;
      if (lm.y > maxY) maxY = lm.y;
    }
    const padX = (maxX - minX) * 0.14;
    const padY = (maxY - minY) * 0.14;
    const x = Math.max(0, Math.min(0.95, minX - padX));
    const y = Math.max(0, Math.min(0.95, minY - padY));
    const w = Math.max(0.05, Math.min(1, maxX + padX) - x);
    const h = Math.max(0.05, Math.min(1, maxY + padY) - y);
    return { x, y, w, h };
  }
}
