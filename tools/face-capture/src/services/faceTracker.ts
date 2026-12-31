/**
 * MediaPipe Face Landmarker Engine with 52 ARKit Blendshapes & Head Rotation
 * High performance, Android mobile optimized.
 */

import {
  FilesetResolver,
  FaceLandmarker,
  type FaceLandmarkerResult,
  type NormalizedLandmark,
} from '@mediapipe/tasks-vision';
import { MEDIAPIPE_TO_FACECAP_MAP, FACECAP_SHAPES } from './arkitShapes';
import { BlendshapeEnhancer } from './blendshapeEnhancer';
import { noTongueObservation, type TongueObservation } from './tongueEvidence';
import { applyAmplitude, defaultAmplitude, loadAmplitude, saveAmplitude, sanitizeAmplitude, type AmplitudeSettings } from './amplitude';
import { arkit52ToOpenXr68, type Tongue5DofMetrics } from './openxrShapes';
import { GlrGnmEngine } from './glrEngine';
import { OpticalMapsEngine, type OpticalMapsFrame } from './opticalMapsEngine';
import { applyOpticalCheeks, fuseOpticalWeights } from './opticalFusion';
import { BASE_URL } from './buildbible';

export type TrackingEngineMode = 'mediapipe' | 'glr-v4';
const NO_TONGUE: Tongue5DofMetrics = { out: 0, left: 0, right: 0, up: 0, down: 0, confidence: 0, source: 'none' };

export interface FaceTrackerFrame {
  timestamp: number;
  weights: number[]; // 52 blendshapes in Face Cap order (0..51)
  openxrWeights: number[]; // 68 OpenXR XR_ANDROID_face_tracking blendshapes (0..67), made from the final 52 + tongue
  rotation: [number, number, number]; // [yaw, pitch, roll] in degrees
  translation?: [number, number, number];
  rawLandmarks?: NormalizedLandmark[];
  glrLandmarks729?: Float32Array;   // 729 * 2 normalized coords when GLR v4 is active
  glrConfidences729?: Float32Array; // 729 confidence scores [0..1]
  glrInferenceMs?: number;
  opticalMaps?: OpticalMapsFrame;
  engine: TrackingEngineMode;       // which engine gave this frame's tongue (GLR v4 only while its result is fresh)
  tongueMetrics: Tongue5DofMetrics;
  hasFace: boolean;
  isLocked?: boolean;
  lockRemainingMs?: number;
  isTongueOut?: boolean;
  tongueScore?: number;
  tongueObservation?: TongueObservation; // current unmirrored camera observation, independent of output gain/lock
}

export interface TrackerConfig {
  smoothing: number; // 0.0 (no smoothing) to 0.9 (heavy smoothing)
  mirror: boolean;
  targetFps: 30 | 60;
  engineMode: TrackingEngineMode; // 'mediapipe' (works without models) or 'glr-v4' (GLR v4: 729 points with the tongue)
  tongueDetection: boolean; // Optical protrusion heuristic; no tongue direction estimate
  tongueSensitivity: number; // 0.7 to 1.5 sensitivity multiplier
  amplitude: AmplitudeSettings; // final gain, after neutral calibration and filtering
  adaptiveFiltering: boolean; // One-Euro adaptive filter (zero-latency, anti-jitter)
  opticalMapsEnabled: boolean;
  opticalMapsFusion: boolean;
  calibration: {
    yawOffset: number;
    pitchOffset: number;
    rollOffset: number;
    facePoseOffsets?: number[]; // 52 ARKit blendshapes offsets
  };
}

export class FaceTracker {
  private landmarker: FaceLandmarker | null = null;
  private isInitializing: boolean = false;
  private isLoaded: boolean = false;
  public lastError: string | null = null;
  private lastVideoTime: number = -1;
  private neutralSample: number[] = new Array(52).fill(0);
  private smoothedWeights: number[] = new Array(52).fill(0);
  private smoothedRotation: [number, number, number] = [0, 0, 0];
  private enhancer: BlendshapeEnhancer = new BlendshapeEnhancer();
  public readonly glrEngine: GlrGnmEngine = new GlrGnmEngine();
  public readonly opticalMaps = new OpticalMapsEngine();
  private opticalCheeks: ReturnType<typeof fuseOpticalWeights> = [0, 0, 0, 0];
  private lockedOpticalCheeks = this.opticalCheeks;

  // 5-second Quick Posture Lock State
  private isLocked: boolean = false;
  private lockUntilTimestamp: number = 0;
  private lockedWeights: number[] = new Array(52).fill(0);
  private lockedRotation: [number, number, number] = [0, 0, 0];
  private lockedCalibration = {
    yawOffset: 0,
    pitchOffset: 0,
    rollOffset: 0,
    facePoseOffsets: new Array(52).fill(0),
  };
  private unlockBlendStartTime: number = 0;
  private unlockBlendDurationMs: number = 250; // Smooth lerp on unlock

  public config: TrackerConfig = {
    smoothing: 0.15,
    mirror: false,
    targetFps: 60,
    engineMode: 'mediapipe',
    tongueDetection: true,
    tongueSensitivity: 1.0,
    amplitude: defaultAmplitude(),
    adaptiveFiltering: true,
    opticalMapsEnabled: false,
    opticalMapsFusion: false,
    calibration: {
      yawOffset: 0,
      pitchOffset: 0,
      rollOffset: 0,
      facePoseOffsets: new Array(52).fill(0),
    },
  };

  constructor() {
    try {
      const savedTongue = localStorage.getItem('faceit_tracker_tongue');
      if (savedTongue !== null) this.config.tongueDetection = savedTongue !== 'false';

      const savedSens = localStorage.getItem('faceit_tracker_tongue_sens');
      if (savedSens !== null) this.config.tongueSensitivity = parseFloat(savedSens) || 1.0;

      this.config.amplitude = loadAmplitude(localStorage);

      const savedAdaptive = localStorage.getItem('faceit_tracker_adaptive');
      if (savedAdaptive !== null) this.config.adaptiveFiltering = savedAdaptive !== 'false';

      this.config.opticalMapsEnabled = localStorage.getItem('faceit_tracker_optical_maps') === 'true';
      this.config.opticalMapsFusion = localStorage.getItem('faceit_tracker_optical_fusion') === 'true';
      const savedEngine = localStorage.getItem('faceit_tracker_engine');
      if (savedEngine === 'glr-v4' || savedEngine === 'mediapipe') this.config.engineMode = savedEngine;
    } catch {
      // ignore
    }
  }

  public setAmplitude(value: AmplitudeSettings): boolean {
    this.config.amplitude = sanitizeAmplitude(value);
    try { return saveAmplitude(localStorage, this.config.amplitude); } catch { return false; }
  }

  public setEngineMode(mode: TrackingEngineMode) {
    this.config.engineMode = mode;
    try { localStorage.setItem('faceit_tracker_engine', mode); } catch { /* ignore */ }
  }

  public setOpticalMapsEnabled(enabled: boolean) {
    this.config.opticalMapsEnabled = enabled;
    if (!enabled) this.opticalMaps.clearFrame();
    try { localStorage.setItem('faceit_tracker_optical_maps', String(enabled)); } catch { /* ignore */ }
  }

  public setOpticalMapsFusion(enabled: boolean) {
    this.config.opticalMapsFusion = enabled;
    try { localStorage.setItem('faceit_tracker_optical_fusion', String(enabled)); } catch { /* ignore */ }
  }

  public async initialize(onProgress?: (msg: string) => void): Promise<boolean> {
    if (this.isLoaded && this.landmarker) return true;
    if (this.isInitializing) return false;

    this.isInitializing = true;
    this.lastError = null;

    const origin = typeof window !== 'undefined' ? window.location.origin : '';

    // Candidate configurations to try in order
    const configurations = [
      // 1. Local offline-first with GPU delegate (fastest, zero external network dependency)
      {
        name: 'Локальные модули WebAssembly (GPU)',
        wasmPath: `${origin}${BASE_URL}wasm`,
        modelPath: `${origin}${BASE_URL}models/face_landmarker.task`,
        delegate: 'GPU' as const,
      },
      // 2. Local offline-first with CPU delegate (maximum compatibility)
      {
        name: 'Локальные модули WebAssembly (CPU)',
        wasmPath: `${origin}${BASE_URL}wasm`,
        modelPath: `${origin}${BASE_URL}models/face_landmarker.task`,
        delegate: 'CPU' as const,
      },
    ];

    let lastCaughtError: Error | null = null;

    for (let i = 0; i < configurations.length; i++) {
      const config = configurations[i];
      try {
        onProgress?.(`Загрузка: ${config.name}...`);
        console.log(`[FaceTracker] Trying initialization tier ${i + 1}/${configurations.length}: ${config.name}`);

        const vision = await FilesetResolver.forVisionTasks(config.wasmPath);

        this.landmarker = await FaceLandmarker.createFromOptions(vision, {
          baseOptions: {
            modelAssetPath: config.modelPath,
            delegate: config.delegate,
          },
          outputFaceBlendshapes: true,
          outputFacialTransformationMatrixes: true,
          runningMode: 'VIDEO',
          numFaces: 1,
        });

        this.isLoaded = true;
        this.isInitializing = false;
        this.lastError = null;
        onProgress?.('Нейросеть готова к работе!');
        console.log(`[FaceTracker] Successfully initialized via ${config.name}`);
        // GLR v4 chosen before a pause: its model was unloaded with the pause; load it again from the cache
        void this.glrEngine.refreshAvailability().then(() => {
          if (this.config.engineMode === 'glr-v4' && !this.glrEngine.isGlrReady() &&
              this.glrEngine.states.glr_small.phase === 'cached') void this.glrEngine.loadModel('glr_small');
        });
        return true;
      } catch (err: unknown) {
        lastCaughtError = err instanceof Error ? err : new Error(String(err));
        console.warn(`[FaceTracker] Tier ${i + 1} (${config.name}) failed:`, lastCaughtError.message);
      }
    }

    this.isInitializing = false;
    this.isLoaded = false;
    this.lastError = lastCaughtError?.message || 'Не удалось загрузить WebAssembly или веса модели нейросети';
    console.error('[FaceTracker] All initialization tiers failed:', this.lastError);
    return false;
  }

  public isReady(): boolean {
    return this.isLoaded && this.landmarker !== null;
  }

  /**
   * Process a single video frame and return 52 blendshapes and head rotation
   */
  public processVideoFrame(video: HTMLVideoElement, timestamp: number): FaceTrackerFrame | null {
    if (!this.landmarker || !this.isLoaded) return null;
    if (video.currentTime === this.lastVideoTime || video.videoWidth === 0 || video.videoHeight === 0) {
      return null;
    }
    this.lastVideoTime = video.currentTime;

    const result: FaceLandmarkerResult = this.landmarker.detectForVideo(video, timestamp);

    if (!result || !result.faceBlendshapes || result.faceBlendshapes.length === 0) {
      this.enhancer.clearTongueObservation();
      this.opticalMaps.clearFrame();
      this.opticalCheeks = [0, 0, 0, 0];
      return {
        timestamp,
        weights: applyAmplitude(this.smoothedWeights, this.config.amplitude),
        openxrWeights: arkit52ToOpenXr68(applyAmplitude(this.smoothedWeights, this.config.amplitude), NO_TONGUE),
        rotation: this.smoothedRotation,
        engine: 'mediapipe',
        tongueMetrics: { ...NO_TONGUE },
        hasFace: false,
        tongueObservation: noTongueObservation(),
      };
    }

    // 0. Check if pose lock has expired
    if (this.isLocked && performance.now() >= this.lockUntilTimestamp) {
      this.unlockPose();
    }

    const locked = this.isLocked;
    const lockRemainingMs = locked ? this.getLockRemainingMs() : 0;

    // 1. Extract 52 ARKit blendshapes into Face Cap indexed order
    const rawWeights = new Array(52).fill(0);
    const blendshapeCategories = result.faceBlendshapes[0].categories;

    for (const cat of blendshapeCategories) {
      const faceCapIdx = MEDIAPIPE_TO_FACECAP_MAP.get(cat.categoryName);
      if (faceCapIdx !== undefined && faceCapIdx >= 0 && faceCapIdx < 52) {
        rawWeights[faceCapIdx] = cat.score;
      }
    }

    const rawLandmarks = result.faceLandmarks?.[0];

    // 1b. GLR v4 (when chosen and loaded): non-blocking 729-point inference on the face crop of this frame
    const glrActive = this.config.engineMode === 'glr-v4' && this.glrEngine.isGlrReady();
    if (glrActive && rawLandmarks) {
      this.glrEngine.scheduleGlrInference(video, rawLandmarks, timestamp, this.config.tongueSensitivity);
    }

    // 2. High-Precision Enhancement: Landmark Geometry, Optical Tongue Out, Biomechanical Curves & One-Euro Adaptive Filter
    const enhancedWeights = this.enhancer.enhance(
      rawWeights,
      rawLandmarks,
      video,
      timestamp,
      this.config.smoothing,
      {
        enableCvTongue: this.config.tongueDetection,
        enableGeometryEnhancement: this.config.amplitude.geometry,
        enableAnatomicalCurves: false,
        enableDynamicFiltering: this.config.adaptiveFiltering,
        tongueSensitivity: this.config.tongueSensitivity,
      }
    );

    const tongueVisible = this.enhancer.tongueObservation?.visible ?? false;
    const opticalMaps = (this.config.opticalMapsEnabled && rawLandmarks
      ? this.opticalMaps.processVideoFrame(video, rawLandmarks, timestamp, tongueVisible)
      : this.opticalMaps.clearFrame()) ?? undefined;
    const opticalMetrics = this.config.opticalMapsFusion && opticalMaps?.metrics.baselineCalibrated
      ? opticalMaps.metrics : undefined;
    this.opticalCheeks = opticalMetrics ? fuseOpticalWeights(enhancedWeights, opticalMetrics) : [0, 0, 0, 0];

    // If camera is mirrored, swap Left / Right symmetric shapes so actor's left moves character's left
    if (this.config.mirror) {
      this.swapLeftRightSymmetricShapes(enhancedWeights);
    }

    this.neutralSample = [...enhancedWeights];
    // Apply face pose offsets (resting face zeroing)
    if (this.config.calibration.facePoseOffsets) {
      for (let i = 0; i < 52; i++) {
        const offset = this.config.calibration.facePoseOffsets[i] || 0;
        enhancedWeights[i] = offset < 0.95 ? Math.min(1, Math.max(0, (enhancedWeights[i] - offset) / (1 - offset))) : 0;
      }
    }
    // Optional response curves are applied only to the neutral-corrected signal.
    if (this.config.amplitude.curves) this.enhancer.applyBiomechanicalCurves(enhancedWeights);

    // 2b. Tongue: GLR v4's 66 tongue points while their result is fresh; otherwise the optical check above
    const glrLatest = glrActive ? this.glrEngine.getLastResult() : null;
    // fresh: newer than four inference times (GLR runs on the CPU, a few times a second), at least 450 ms
    const isGlrFresh = glrLatest !== null && timestamp - glrLatest.timestamp < Math.max(450, glrLatest.inferenceMs * 4);
    let tongueMetrics: Tongue5DofMetrics = { ...NO_TONGUE, out: enhancedWeights[51] || 0,
      confidence: this.config.tongueDetection ? 0.25 : 0, source: this.config.tongueDetection ? 'optical-cv' : 'none' };
    if (isGlrFresh && glrLatest && this.config.tongueDetection) {
      const t = glrLatest.tongue5Dof;
      const glrOut = Math.max(t.out, (t.left + t.right + t.up + t.down) * 0.55);
      const wGlr = Math.min(0.92, Math.max(0.35, glrLatest.tongueConfidence));
      enhancedWeights[51] = Math.min(1, glrOut * wGlr + (enhancedWeights[51] || 0) * (1 - wGlr));
      // GLR looks at the camera image: with a mirrored preview the actor's left is the image's right
      tongueMetrics = this.config.mirror ? { ...t, left: t.right, right: t.left } : { ...t };
      tongueMetrics.out = enhancedWeights[51];
    } else if (opticalMetrics && tongueVisible) {
      // The map's pose is useful only after independent evidence of protrusion.
      // The ARKit tongueOut signal still comes from the established detector.
      const { left, right, up, down, confidence } = opticalMetrics.tongue5Dof;
      tongueMetrics = { ...tongueMetrics, left: this.config.mirror ? right : left,
        right: this.config.mirror ? left : right, up, down, confidence };
    }
    const activeEngine: TrackingEngineMode = isGlrFresh ? 'glr-v4' : 'mediapipe';
    const glrExtra = isGlrFresh && glrLatest ? { glrLandmarks729: glrLatest.landmarks729,
      glrConfidences729: glrLatest.confidences729, glrInferenceMs: glrLatest.inferenceMs } : {};

    // 3. Extract Head Rotation (Pitch, Yaw, Roll)
    let rawRotation: [number, number, number] = [0, 0, 0];
    if (result.facialTransformationMatrixes && result.facialTransformationMatrixes.length > 0) {
      rawRotation = this.extractEulerFromMatrix(result.facialTransformationMatrixes[0].data);
    } else if (rawLandmarks) {
      rawRotation = this.calculateEulerFromLandmarks(rawLandmarks);
    }

    // Apply mirroring to yaw and roll
    if (this.config.mirror) {
      rawRotation[0] = -rawRotation[0]; // Mirror yaw
      rawRotation[2] = -rawRotation[2]; // Mirror roll
    }

    // Apply user calibration offsets (Zero Head Pose)
    rawRotation[0] -= this.config.calibration.yawOffset;
    rawRotation[1] -= this.config.calibration.pitchOffset;
    rawRotation[2] -= this.config.calibration.rollOffset;

    // 4. Smoothing filter: if adaptive filtering is active, enhancer handles dynamic filtering
    const alpha = 1.0 - Math.max(0.0, Math.min(0.95, this.config.smoothing));
    if (!this.config.adaptiveFiltering) {
      for (let i = 0; i < 52; i++) {
        this.smoothedWeights[i] = this.smoothedWeights[i] * (1.0 - alpha) + enhancedWeights[i] * alpha;
      }
    } else {
      for (let i = 0; i < 52; i++) {
        this.smoothedWeights[i] = enhancedWeights[i];
      }
    }

    this.smoothedRotation[0] = this.smoothedRotation[0] * (1.0 - alpha) + rawRotation[0] * alpha;
    this.smoothedRotation[1] = this.smoothedRotation[1] * (1.0 - alpha) + rawRotation[1] * alpha;
    this.smoothedRotation[2] = this.smoothedRotation[2] * (1.0 - alpha) + rawRotation[2] * alpha;

    // 5. If locked, output the frozen locked rotation and weights
    if (locked) {
      const lockedOutput = applyAmplitude(this.lockedWeights, this.config.amplitude);
      const openxrWeights = arkit52ToOpenXr68(lockedOutput, { ...tongueMetrics, out: lockedOutput[51] });
      applyOpticalCheeks(openxrWeights, this.lockedOpticalCheeks, this.config.amplitude, this.config.mirror);
      return {
        timestamp,
        weights: lockedOutput,
        openxrWeights,
        rotation: [...this.lockedRotation],
        rawLandmarks,
        opticalMaps,
        ...glrExtra,
        engine: activeEngine,
        tongueMetrics,
        hasFace: true,
        isLocked: true,
        lockRemainingMs,
        isTongueOut: lockedOutput[51] > 0.12,
        tongueScore: lockedOutput[51],
        tongueObservation: this.enhancer.tongueObservation,
      };
    }

    // 6. If recently unlocked, smoothly interpolate from locked pose back to live tracking
    let outRotation: [number, number, number] = [...this.smoothedRotation];
    let outWeights: number[] = [...this.smoothedWeights];
    let cheeks = this.opticalCheeks;

    const timeSinceUnlock = performance.now() - this.unlockBlendStartTime;
    if (this.unlockBlendStartTime > 0 && timeSinceUnlock < this.unlockBlendDurationMs) {
      const t = timeSinceUnlock / this.unlockBlendDurationMs;
      for (let i = 0; i < 3; i++) {
        outRotation[i] = this.lockedRotation[i] * (1 - t) + this.smoothedRotation[i] * t;
      }
      for (let i = 0; i < 52; i++) {
        outWeights[i] = this.lockedWeights[i] * (1 - t) + this.smoothedWeights[i] * t;
      }
      cheeks = this.opticalCheeks.map((value, i) => this.lockedOpticalCheeks[i] * (1 - t) + value * t) as typeof cheeks;
    }

    outWeights = applyAmplitude(outWeights, this.config.amplitude);
    const openxrWeights = arkit52ToOpenXr68(outWeights, { ...tongueMetrics, out: outWeights[51] });
    applyOpticalCheeks(openxrWeights, cheeks, this.config.amplitude, this.config.mirror);
    return {
      timestamp,
      weights: outWeights,
      openxrWeights,
      rotation: outRotation,
      rawLandmarks,
      opticalMaps,
      ...glrExtra,
      engine: activeEngine,
      tongueMetrics,
      hasFace: true,
      isLocked: false,
      lockRemainingMs: 0,
      isTongueOut: outWeights[51] > 0.12,
      tongueScore: outWeights[51],
      tongueObservation: this.enhancer.tongueObservation,
    };
  }

  /**
   * Lock head rotation and face pose offsets for quick posture adjustments
   */
  public lockPose(durationMs: number = 5000) {
    this.isLocked = true;
    this.lockUntilTimestamp = performance.now() + durationMs;
    this.lockedWeights = [...this.smoothedWeights];
    this.lockedOpticalCheeks = this.opticalCheeks;
    this.lockedRotation = [...this.smoothedRotation];
    this.lockedCalibration = {
      yawOffset: this.config.calibration.yawOffset,
      pitchOffset: this.config.calibration.pitchOffset,
      rollOffset: this.config.calibration.rollOffset,
      facePoseOffsets: this.config.calibration.facePoseOffsets
        ? [...this.config.calibration.facePoseOffsets]
        : new Array(52).fill(0),
    };
  }

  public unlockPose() {
    if (!this.isLocked && this.unlockBlendStartTime === 0) return;
    this.isLocked = false;
    this.lockUntilTimestamp = 0;
    this.unlockBlendStartTime = performance.now();
  }

  public isPoseLocked(): boolean {
    if (!this.isLocked) return false;
    if (performance.now() >= this.lockUntilTimestamp) {
      this.unlockPose();
      return false;
    }
    return true;
  }

  public getLockRemainingMs(): number {
    if (!this.isLocked) return 0;
    const remaining = this.lockUntilTimestamp - performance.now();
    if (remaining <= 0) {
      this.unlockPose();
      return 0;
    }
    return Math.round(remaining);
  }

  /**
   * Calibrate current head pose and face pose as zero (neutral)
   */
  public calibrateNeutralPose(calibrateFace: boolean = true) {
    this.config.calibration.yawOffset += this.smoothedRotation[0];
    this.config.calibration.pitchOffset += this.smoothedRotation[1];
    this.config.calibration.rollOffset += this.smoothedRotation[2];

    if (calibrateFace) {
      this.opticalMaps.calibrateNeutralBaseline();
      if (!this.config.calibration.facePoseOffsets) {
        this.config.calibration.facePoseOffsets = new Array(52).fill(0);
      }
      for (let i = 0; i < 52; i++) {
        this.config.calibration.facePoseOffsets[i] = Math.max(0, this.neutralSample[i]);
      }
      this.smoothedWeights.fill(0);
      this.lockedWeights.fill(0);
    }
  }

  public resetCalibration() {
    this.config.calibration.yawOffset = 0;
    this.config.calibration.pitchOffset = 0;
    this.config.calibration.rollOffset = 0;
    this.config.calibration.facePoseOffsets = new Array(52).fill(0);
    this.opticalMaps.resetBaseline();
    this.enhancer.reset();
  }

  /**
   * Extract Yaw, Pitch, Roll in degrees from 4x4 Transformation Matrix
   */
  private extractEulerFromMatrix(matrix: number[] | Float32Array): [number, number, number] {
    // 4x4 Column-Major Matrix
    const r00 = matrix[0];
    const r10 = matrix[1];
    const r20 = matrix[2];

    const r01 = matrix[4];
    const r11 = matrix[5];
    const r21 = matrix[6];

    const r02 = matrix[8];
    const r12 = matrix[9];
    const r22 = matrix[10];

    // Euler angles in degrees
    const pitch = Math.atan2(r21, r22) * (180.0 / Math.PI);
    const yaw = Math.atan2(-r20, Math.sqrt(r21 * r21 + r22 * r22)) * (180.0 / Math.PI);
    const roll = Math.atan2(r10, r00) * (180.0 / Math.PI);

    return [yaw, pitch, roll];
  }

  /**
   * Trigonometric estimation of head pose if transformation matrix is unavailable
   */
  private calculateEulerFromLandmarks(landmarks: NormalizedLandmark[]): [number, number, number] {
    const nose = landmarks[1] || landmarks[4];
    const leftTemple = landmarks[234];
    const rightTemple = landmarks[454];
    const forehead = landmarks[10];
    const chin = landmarks[152];

    if (!nose || !leftTemple || !rightTemple || !forehead || !chin) {
      return [0, 0, 0];
    }

    // Yaw: horizontal distance ratio of nose between temples
    const templeWidth = rightTemple.x - leftTemple.x;
    const noseRel = nose.x - (leftTemple.x + rightTemple.x) / 2;
    const yaw = (noseRel / (Math.abs(templeWidth) || 0.1)) * -90.0;

    // Pitch: vertical distance ratio of nose between forehead and chin
    const faceHeight = chin.y - forehead.y;
    const noseVertRel = nose.y - (forehead.y + chin.y) / 2;
    const pitch = (noseVertRel / (Math.abs(faceHeight) || 0.1)) * 90.0;

    // Roll: tilt angle between the two temples
    const dx = rightTemple.x - leftTemple.x;
    const dy = rightTemple.y - leftTemple.y;
    const roll = Math.atan2(dy, dx) * (180.0 / Math.PI);

    return [yaw, pitch, roll];
  }

  /**
   * Swap Left and Right symmetric shapes for mirror mode
   */
  private swapLeftRightSymmetricShapes(weights: number[]) {
    const pairs: [number, number][] = [
      [1, 2],   // browDown_L / R
      [3, 4],   // browOuterUp_L / R
      [5, 6],   // eyeLookUp_L / R
      [7, 8],   // eyeLookDown_L / R
      [9, 10],  // eyeLookIn_L / R
      [11, 12], // eyeLookOut_L / R
      [13, 14], // eyeBlink_L / R
      [15, 16], // eyeSquint_L / R
      [17, 18], // eyeWide_L / R
      [20, 21], // cheekSquint_L / R
      [22, 23], // noseSneer_L / R
      [26, 27], // jawLeft / Right
      [30, 31], // mouthLeft / Right
      [37, 38], // mouthSmile_L / R
      [39, 40], // mouthFrown_L / R
      [41, 42], // mouthDimple_L / R
      [43, 44], // mouthUpperUp_L / R
      [45, 46], // mouthLowerDown_L / R
      [47, 48], // mouthPress_L / R
      [49, 50], // mouthStretch_L / R
    ];

    for (const [l, r] of pairs) {
      const temp = weights[l];
      weights[l] = weights[r];
      weights[r] = temp;
    }
  }

  /** Release the models (a pause: hidden tab, another tab of the tool). The page keeps its subscriptions to
   *  the GLR engine, so its model panel shows the unload and the next start loads GLR again. */
  public dispose() {
    if (this.landmarker) {
      this.landmarker.close();
      this.landmarker = null;
    }
    this.glrEngine.unloadModels();
    this.opticalMaps.resetBaseline();
    this.enhancer.reset();
    this.isLoaded = false;
  }
}
