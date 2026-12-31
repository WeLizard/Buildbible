/**
 * Blendshape Enhancer Engine for Faceit Mocap (ARKit 52)
 *
 * Provides:
 * 1. Conservative optical protrusion heuristic (tongueOut, shape 51)
 * 2. 478 Landmark-Assisted Anatomical Geometry Refinements (Iris Gaze, EAR Blinks, Jaw Opening, Lip Elevation)
 * 3. Biomechanical Cross-Talk Decoupling (prevents jawOpen bleeding into smiles, pucker dampening)
 * 4. Non-Linear Dynamic Range Expansion (calibrated 0.0 to 1.0 response curve for Blender Faceit)
 * 5. Adaptive 1€ (One-Euro) Dynamic Filter (Zero lag on fast speech/blinks, zero jitter on steady poses)
 */

import type { NormalizedLandmark } from '@mediapipe/tasks-vision';
import { mouthFrame, observeTonguePatch, tongueObservationToCamera, noTongueObservation, updateTongueScore, type TongueObservation } from './tongueEvidence';

// Canonical MediaPipe 468/478 Landmark Indices
export const FACE_LM = {
  // Center sagittal axis
  forehead: 10,
  glabella: 168,
  noseTip: 1,
  chin: 152,

  // Temples & Cheeks
  leftTemple: 234,
  rightTemple: 454,
  leftCheek: 205,
  rightCheek: 425,

  // Eyebrows
  leftBrowOuter: 70,
  leftBrowMid: 105,
  leftBrowInner: 107,
  rightBrowInner: 336,
  rightBrowMid: 334,
  rightBrowOuter: 300,

  // Left Eye (Subject's Left)
  leftEyeOuter: 33,
  leftEyeInner: 133,
  leftEyeTop: 159,
  leftEyeBottom: 145,
  leftIrisCenter: 468,

  // Right Eye (Subject's Right)
  rightEyeOuter: 263,
  rightEyeInner: 362,
  rightEyeTop: 386,
  rightEyeBottom: 374,
  rightIrisCenter: 473,

  // Mouth & Lips
  upperLipTop: 0,
  upperLipBottom: 13,
  lowerLipTop: 14,
  lowerLipBottom: 17,
  mouthCornerLeft: 61,
  mouthCornerRight: 291,
  innerCornerLeft: 78,
  innerCornerRight: 308,
  upperLipLeftElev: 82,
  upperLipRightElev: 312,
  lowerLipLeftDepr: 87,
  lowerLipRightDepr: 317,
  nostrilLeft: 198,
  nostrilRight: 420,
};

export interface BlendshapeEnhanceOptions {
  enableCvTongue?: boolean;
  enableGeometryEnhancement?: boolean;
  enableAnatomicalCurves?: boolean;
  enableDynamicFiltering?: boolean;
  tongueSensitivity?: number;
}

/** Conservative optical tongue protrusion heuristic. Requires a connected pink
 * patch crossing the outer lower lip; it does not estimate tongue direction. */
export class CvTongueDetector {
  public observation: TongueObservation = noTongueObservation();
  private canvas: HTMLCanvasElement | null = null;
  private ctx: CanvasRenderingContext2D | null = null;
  private smoothedScore: number = 0;
  private refSkinCr: number = 140;
  private refSkinSat: number = 0.25;

  constructor() {
    if (typeof document !== 'undefined') {
      this.canvas = document.createElement('canvas');
      this.canvas.width = 40;
      this.canvas.height = 32;
      this.ctx = this.canvas.getContext('2d', { willReadFrequently: true });
    }
  }

  /**
   * Detect tongue protrusion by inspecting mouth opening geometry, adaptive chromatic signals, and vertical protrusion
   */
  public detect(
    video: HTMLVideoElement | null,
    landmarks: NormalizedLandmark[],
    nativeScore: number = 0,
    sensitivity: number = 1.0
  ): number {
    this.observation = noTongueObservation();
    const ul = landmarks[FACE_LM.upperLipBottom]; // 13: center upper inner lip
    const ll = landmarks[FACE_LM.lowerLipTop]; // 14: center lower inner lip
    const lo = landmarks[FACE_LM.lowerLipBottom]; // 17: center lower outer lip
    const cL = landmarks[FACE_LM.innerCornerLeft]; // 78
    const cR = landmarks[FACE_LM.innerCornerRight]; // 308

    const finish = (evidence = 0) => {
      this.smoothedScore = updateTongueScore(this.smoothedScore, evidence, nativeScore, sensitivity);
      return this.smoothedScore;
    };
    if (!ul || !ll || !lo || !cL || !cR || !video || !this.ctx || !this.canvas) return finish();
    const vw = video.videoWidth, vh = video.videoHeight;
    if (!Number.isFinite(vw) || !Number.isFinite(vh) || vw <= 0 || vh <= 0) return finish();
    const pixel = (p: NormalizedLandmark) => ({ x: p.x * vw, y: p.y * vh });
    const frame = mouthFrame(pixel(cL), pixel(cR), pixel(ul), pixel(ll), pixel(lo));
    if (!frame) return finish();

    // 1. Adaptive Skin Tone Sampling from Philtrum (Landmark 164: skin between nose and upper lip)
    const philtrum = landmarks[164] || landmarks[FACE_LM.glabella];
    if (philtrum) {
      const px = Math.floor(Math.max(0, Math.min(vw - 4, philtrum.x * vw)));
      const py = Math.floor(Math.max(0, Math.min(vh - 4, philtrum.y * vh)));
      try {
        this.ctx.drawImage(video, px, py, 4, 4, 0, 0, 4, 4);
        const skinData = this.ctx.getImageData(0, 0, 4, 4).data;
        let sR = 0, sG = 0, sB = 0;
        for (let i = 0; i < 16; i++) {
          sR += skinData[i * 4];
          sG += skinData[i * 4 + 1];
          sB += skinData[i * 4 + 2];
        }
        sR /= 16; sG /= 16; sB /= 16;
        const maxSkin = Math.max(sR, sG, sB);
        const minSkin = Math.min(sR, sG, sB);
        this.refSkinSat = maxSkin > 0 ? (maxSkin - minSkin) / maxSkin : 0.25;
        this.refSkinCr = 128 + 0.500 * sR - 0.418688 * sG - 0.081312 * sB;
      } catch {
        // Fallback to average human skin baseline
        this.refSkinCr = 142;
        this.refSkinSat = 0.28;
      }
    }

    // Roll-normalize in actual pixels (normalized x/y have different aspect).
    // The mouth corner axis is horizontal, and the lower lip defines down.
    try {
      const sx = 40 / (frame.width * 1.24), sy = 32 / frame.height;
      const { tangent: t, normal: n, center: c } = frame;
      this.ctx.save();
      try {
        this.ctx.setTransform(1, 0, 0, 1, 0, 0);
        this.ctx.clearRect(0, 0, 40, 32);
        this.ctx.setTransform(sx * t.x, sy * n.x, sx * t.y, sy * n.y,
          20 - sx * (t.x * c.x + t.y * c.y), -sy * (n.x * c.x + n.y * c.y + frame.top));
        this.ctx.drawImage(video, 0, 0);
      } finally { this.ctx.restore(); }
      const pixels = this.ctx.getImageData(0, 0, 40, 32).data;
      const observation = observeTonguePatch(pixels, frame.innerY, frame.outerY, this.refSkinCr, this.refSkinSat);
      this.observation = tongueObservationToCamera(observation, frame, vw, vh);
      return finish(observation.evidenceQuality);
    } catch { return finish(); }
  }

  public reset() {
    this.smoothedScore = 0;
    this.observation = noTongueObservation();
  }
}

/**
 * Adaptive 1€ (One-Euro) Filter for Real-time Facial Mocap
 * Dynamically adjusts cutoff frequency based on instantaneous landmark & blendshape velocity:
 * - High velocity (fast blinks, rapid speech phonemes): Cutoff frequency rises -> zero latency, instant response.
 * - Low velocity (holding expressions, resting neutral face): Cutoff drops -> rock-solid, zero jitter.
 */
export class AdaptiveEuroFilter {
  private prevRaw: number[] = new Array(52).fill(0);
  private prevFiltered: number[] = new Array(52).fill(0);
  private prevVelocity: number[] = new Array(52).fill(0);
  private lastTimestamp: number = 0;

  public filter(raw: number[], timestamp: number, baseSmoothing: number = 0.15): number[] {
    const dt = this.lastTimestamp > 0 ? Math.max(0.001, (timestamp - this.lastTimestamp) / 1000.0) : 0.016;
    this.lastTimestamp = timestamp;

    const result = new Array(52);

    for (let i = 0; i < 52; i++) {
      const val = raw[i];
      // Instantaneous derivative (velocity)
      const dVal = (val - this.prevRaw[i]) / dt;
      this.prevRaw[i] = val;

      // Filter derivative with EWMA
      const dAlpha = Math.min(1.0, dt * 16.0);
      const filteredD = this.prevVelocity[i] * (1.0 - dAlpha) + Math.abs(dVal) * dAlpha;
      this.prevVelocity[i] = filteredD;

      // Adaptive cutoff:
      // Minimum frequency: 1.0 Hz (high smoothing when still)
      // Velocity sensitivity factor beta: dynamically scales based on user smoothing slider
      const minCutoff = 1.0;
      const beta = 9.0 * (1.0 - Math.min(0.92, baseSmoothing));
      const cutoff = minCutoff + beta * filteredD;

      const tau = 1.0 / (2.0 * Math.PI * cutoff);
      const alpha = Math.max(0.06, Math.min(0.98, dt / (tau + dt)));

      const filtered = this.prevFiltered[i] * (1.0 - alpha) + val * alpha;
      this.prevFiltered[i] = filtered;
      result[i] = Math.max(0.0, Math.min(1.0, filtered));
    }

    return result;
  }

  public reset() {
    this.prevRaw.fill(0);
    this.prevFiltered.fill(0);
    this.prevVelocity.fill(0);
    this.lastTimestamp = 0;
  }
}

/**
 * Complete Blendshape Enhancer Engine
 * Refines all 52 ARKit blendshapes with landmark geometry, optical tongue detection,
 * non-linear remapping curves, and cross-talk decoupling.
 */
export class BlendshapeEnhancer {
  private tongueDetector: CvTongueDetector = new CvTongueDetector();
  private euroFilter: AdaptiveEuroFilter = new AdaptiveEuroFilter();
  public get tongueObservation(): TongueObservation { return this.tongueDetector.observation; }
  public clearTongueObservation() { this.tongueDetector.observation = noTongueObservation(); }

  /**
   * Refine and enhance raw MediaPipe blendshapes using 478 3D landmarks & video frames
   */
  public enhance(
    rawWeights: number[],
    landmarks: NormalizedLandmark[] | undefined,
    video: HTMLVideoElement | null,
    timestamp: number,
    smoothing: number = 0.15,
    options: BlendshapeEnhanceOptions = {}
  ): number[] {
    const {
      enableCvTongue = true,
      enableGeometryEnhancement = true,
      enableAnatomicalCurves = true,
      enableDynamicFiltering = true,
      tongueSensitivity = 1.0,
    } = options;

    const weights = [...rawWeights];

    // 1. Optical tongue heuristic. Missing optical evidence releases the signal.
    if (enableCvTongue) {
      const nativeTongue = weights[51] || 0;
      weights[51] = this.tongueDetector.detect(video, landmarks || [], nativeTongue, tongueSensitivity);
    } else {
      this.clearTongueObservation();
      weights[51] = Math.min(1.0, (weights[51] || 0) * tongueSensitivity);
    }

    // 2. Landmark-Assisted Anatomical Geometry Refinements
    if (enableGeometryEnhancement && landmarks && landmarks.length >= 468) {
      this.refineWithLandmarkGeometry(weights, landmarks);
    }

    // 3. Biomechanical Cross-Talk Decoupling & Anatomical Curves
    if (enableAnatomicalCurves) {
      this.applyBiomechanicalCurves(weights);
    }

    // 4. Adaptive One-Euro Dynamic Filter
    if (enableDynamicFiltering) {
      return this.euroFilter.filter(weights, timestamp, smoothing);
    }

    return weights;
  }

  /**
   * Directly anchor key blendshapes using sub-millimeter 3D facial landmarks
   */
  private refineWithLandmarkGeometry(weights: number[], lm: NormalizedLandmark[]): void {
    // --- A. Eye Aspect Ratio (EAR) for Accurate Blinks & Eye Wides ---
    // Left eye (indices: 33, 133, 159, 145)
    const lTop = lm[FACE_LM.leftEyeTop];
    const lBot = lm[FACE_LM.leftEyeBottom];
    const lOut = lm[FACE_LM.leftEyeOuter];
    const lInn = lm[FACE_LM.leftEyeInner];

    // Right eye (indices: 263, 362, 386, 374)
    const rTop = lm[FACE_LM.rightEyeTop];
    const rBot = lm[FACE_LM.rightEyeBottom];
    const rOut = lm[FACE_LM.rightEyeOuter];
    const rInn = lm[FACE_LM.rightEyeInner];

    if (lTop && lBot && lOut && lInn) {
      const lEAR = Math.hypot(lTop.x - lBot.x, lTop.y - lBot.y) / (Math.hypot(lOut.x - lInn.x, lOut.y - lInn.y) || 0.05);

      // Left eye blink (index 13)
      if (lEAR < 0.12) {
        // Complete eyelid closure
        weights[13] = Math.max(weights[13], 1.0);
      } else if (lEAR < 0.22) {
        const t = (0.22 - lEAR) / 0.10;
        weights[13] = Math.max(weights[13], t);
      } else if (lEAR > 0.28) {
        // Open eye - clear micro-droop
        weights[13] *= Math.max(0, 1.0 - (lEAR - 0.28) * 6.0);
      }

      // Left eye wide (index 17)
      if (lEAR > 0.32) {
        const wideAmt = Math.min(1.0, (lEAR - 0.32) / 0.12);
        weights[17] = Math.max(weights[17], wideAmt);
      }
    }

    if (rTop && rBot && rOut && rInn) {
      const rEAR = Math.hypot(rTop.x - rBot.x, rTop.y - rBot.y) / (Math.hypot(rOut.x - rInn.x, rOut.y - rInn.y) || 0.05);

      // Right eye blink (index 14)
      if (rEAR < 0.12) {
        weights[14] = Math.max(weights[14], 1.0);
      } else if (rEAR < 0.22) {
        const t = (0.22 - rEAR) / 0.10;
        weights[14] = Math.max(weights[14], t);
      } else if (rEAR > 0.28) {
        weights[14] *= Math.max(0, 1.0 - (rEAR - 0.28) * 6.0);
      }

      // Right eye wide (index 18)
      if (rEAR > 0.32) {
        const wideAmt = Math.min(1.0, (rEAR - 0.32) / 0.12);
        weights[18] = Math.max(weights[18], wideAmt);
      }
    }

    // --- B. Iris Gaze Direction (Left iris 468, Right iris 473) ---
    if (lm.length >= 478) {
      const lIris = lm[FACE_LM.leftIrisCenter];
      const rIris = lm[FACE_LM.rightIrisCenter];

      if (lIris && lOut && lInn && lTop && lBot) {
        const dx = lInn.x - lOut.x;
        const dy = lBot.y - lTop.y;
        if (Math.abs(dx) > 0.01 && Math.abs(dy) > 0.005) {
          const uX = (lIris.x - lOut.x) / dx;
          const uY = (lIris.y - lTop.y) / dy;

          // Horizontal gaze: 9 (eyeLookIn_L), 11 (eyeLookOut_L)
          if (uX > 0.54) {
            const inAmt = Math.min(1.0, (uX - 0.54) / 0.18);
            weights[9] = Math.max(weights[9], inAmt);
          } else if (uX < 0.46) {
            const outAmt = Math.min(1.0, (0.46 - uX) / 0.18);
            weights[11] = Math.max(weights[11], outAmt);
          }

          // Vertical gaze: 5 (eyeLookUp_L), 7 (eyeLookDown_L)
          if (uY < 0.44) {
            const upAmt = Math.min(1.0, (0.44 - uY) / 0.22);
            weights[5] = Math.max(weights[5], upAmt);
          } else if (uY > 0.56) {
            const downAmt = Math.min(1.0, (uY - 0.56) / 0.22);
            weights[7] = Math.max(weights[7], downAmt);
          }
        }
      }

      if (rIris && rOut && rInn && rTop && rBot) {
        const dx = rOut.x - rInn.x;
        const dy = rBot.y - rTop.y;
        if (Math.abs(dx) > 0.01 && Math.abs(dy) > 0.005) {
          const uX = (rIris.x - rInn.x) / dx;
          const uY = (rIris.y - rTop.y) / dy;

          // Horizontal gaze: 10 (eyeLookIn_R), 12 (eyeLookOut_R)
          if (uX < 0.46) {
            const inAmt = Math.min(1.0, (0.46 - uX) / 0.18);
            weights[10] = Math.max(weights[10], inAmt);
          } else if (uX > 0.54) {
            const outAmt = Math.min(1.0, (uX - 0.54) / 0.18);
            weights[12] = Math.max(weights[12], outAmt);
          }

          // Vertical gaze: 6 (eyeLookUp_R), 8 (eyeLookDown_R)
          if (uY < 0.44) {
            const upAmt = Math.min(1.0, (0.44 - uY) / 0.22);
            weights[6] = Math.max(weights[6], upAmt);
          } else if (uY > 0.56) {
            const downAmt = Math.min(1.0, (uY - 0.56) / 0.22);
            weights[8] = Math.max(weights[8], downAmt);
          }
        }
      }
    }

    // --- C. Jaw Open (index 24) Geometric Grounding ---
    const ul = lm[FACE_LM.upperLipBottom];
    const ll = lm[FACE_LM.lowerLipTop];
    const chin = lm[FACE_LM.chin];
    const glab = lm[FACE_LM.glabella];

    if (ul && ll && chin && glab) {
      const lipDist = Math.hypot(ul.x - ll.x, ul.y - ll.y);
      const faceHeight = Math.hypot(chin.x - glab.x, chin.y - glab.y) || 0.3;
      const mar = lipDist / (faceHeight * 0.32);

      if (mar > 0.06) {
        const geomJaw = Math.min(1.0, (mar - 0.06) / 0.55);
        weights[24] = Math.max(weights[24], geomJaw);
      }
    }

    // --- D. Inner Brows Elevation (Shape 0: browInnerUp) ---
    const bInL = lm[FACE_LM.leftBrowInner];
    const bInR = lm[FACE_LM.rightBrowInner];
    if (bInL && bInR && glab) {
      const browMidY = (bInL.y + bInR.y) * 0.5;
      const browElev = glab.y - browMidY;
      if (browElev > 0.035) {
        const browLift = Math.min(1.0, (browElev - 0.035) / 0.065);
        weights[0] = Math.max(weights[0], browLift * 1.1);
      }
    }
  }

  /**
   * Biomechanical Non-Linear Remapping Curves & Cross-Talk Decoupling
   */
  public applyBiomechanicalCurves(weights: number[]): void {
    for (let i = 0; i < 52; i++) {
      let w = weights[i];

      // Subtle deadzone filter: eliminate resting micro-tremors below 1.5%
      if (w < 0.015) {
        w = 0;
      } else {
        w = (w - 0.015) / (1.0 - 0.015);
      }

      // Targeted power curves tailored to anatomical movement ranges
      if (i === 24) {
        // jawOpen: linear lower range for natural speech phonemes + top range boost
        w = Math.pow(w, 0.92) * 1.25;
      } else if (i === 37 || i === 38) {
        // mouthSmile_L, mouthSmile_R: natural expressive smile curve
        w = Math.pow(w, 0.88) * 1.32;
      } else if (i === 39 || i === 40) {
        // mouthFrown_L, mouthFrown_R: boost subtle downward corner pulls
        w = Math.pow(w, 0.84) * 1.45;
      } else if (i === 0) {
        // browInnerUp: expressiveness boost
        w = Math.pow(w, 0.88) * 1.35;
      } else if (i === 1 || i === 2) {
        // browDown_L, browDown_R: furrowing brows
        w = Math.pow(w, 0.86) * 1.35;
      } else if (i === 3 || i === 4) {
        // browOuterUp_L, browOuterUp_R
        w = Math.pow(w, 0.88) * 1.3;
      } else if (i === 17 || i === 18) {
        // eyeWide_L, eyeWide_R
        w = Math.pow(w, 0.84) * 1.35;
      } else if (i === 19) {
        // cheekPuff: MediaPipe notoriously under-reports cheek puffs
        w = Math.pow(w, 0.8) * 1.65;
      } else if (i === 28 || i === 29) {
        // mouthFunnel, mouthPucker
        w = Math.pow(w, 0.88) * 1.35;
      } else if (i === 43 || i === 44) {
        // mouthUpperUp_L, mouthUpperUp_R: upper lip sneers
        w = Math.pow(w, 0.86) * 1.35;
      } else if (i === 45 || i === 46) {
        // mouthLowerDown_L, mouthLowerDown_R: lower lip drops
        w = Math.pow(w, 0.86) * 1.35;
      } else if (i === 51) {
        // tongueOut: high dynamic response
        w = Math.pow(w, 0.85) * 1.3;
      } else {
        // General gentle expressive boost
        w = Math.pow(w, 0.94) * 1.15;
      }

      weights[i] = Math.max(0.0, Math.min(1.0, w));
    }

    // --- Cross-Talk Decoupling Filters ---
    // 1. Wide jaw open attenuation of false smile & stretch bleed
    const jawOpen = weights[24];
    if (jawOpen > 0.42) {
      const damp = 1.0 - (jawOpen - 0.42) * 0.65;
      weights[37] *= damp; // mouthSmile_L
      weights[38] *= damp; // mouthSmile_R
      weights[49] *= damp; // mouthStretch_L
      weights[50] *= damp; // mouthStretch_R
    }

    // 2. Pursing lips (pucker) dampens wide smile
    const pucker = weights[29];
    if (pucker > 0.28) {
      const puckerDamp = Math.max(0, 1.0 - (pucker - 0.28) * 0.85);
      weights[37] *= puckerDamp;
      weights[38] *= puckerDamp;
    }

    // 3. Eye blinks decouple squint collision
    if (weights[13] > 0.65) {
      weights[15] *= 0.35; // eyeSquint_L
    }
    if (weights[14] > 0.65) {
      weights[16] *= 0.35; // eyeSquint_R
    }
  }

  public reset() {
    this.tongueDetector.reset();
    this.euroFilter.reset();
  }
}
