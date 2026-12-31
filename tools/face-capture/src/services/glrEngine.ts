/**
 * Google GNM v4 / GLR v4 Browser Inference Engine (@litertjs/core)
 *
 * Supports dual-mode operation:
 *  - Without models: stays idle with zero overhead; FaceTracker runs MediaPipe + CV fallback.
 *  - With models: auto-downloads official Apache-2.0 TFLite models from Hugging Face
 *    via server streaming proxy + browser Cache Storage (with manual file fallback),
 *    compiles them with LiteRT.js (WebGPU or WASM XNNPack), and executes real inference:
 *      1) google/glr-v4 (glr_head_small_v4_0.tflite):
 *         [1, 448, 448, 3] RGB face ROI -> 729 landmarks (663 face + 66 tongue) + 729 variances
 *      2) google/gnm-expression-mapper-v4 (model.tflite):
 *         [1, 383] GNM PCA expression coefficients -> [1, 68] OpenXR blendshapes
 */

import {
  loadLiteRt,
  loadAndCompile,
  Tensor,
  type CompiledModel,
  type Accelerator,
} from '@litertjs/core';
import type { NormalizedLandmark } from '@mediapipe/tasks-vision';
import type { Tongue5DofMetrics } from './openxrShapes';
import { bridgeAction } from './buildbible';

export type GnmModelKey = 'glr_small' | 'expression_mapper';

export type ModelLoadPhase =
  | 'not_downloaded'
  | 'downloading'
  | 'cached'
  | 'compiling'
  | 'ready'
  | 'error';

export interface GnmModelState {
  key: GnmModelKey;
  label: string;
  repo: string;
  phase: ModelLoadPhase;
  loadedBytes: number;
  totalBytes: number;
  sizeBytes: number;
  accelerator: Accelerator | 'none';
  source: 'none' | 'browser-cache' | 'server-cache' | 'huggingface-proxy' | 'local-file';
  error?: string;
  inputShape?: number[];
  inputDtype?: string;
  outputShapes?: number[][];
}

export interface GlrInferenceResult {
  timestamp: number;
  landmarks729: Float32Array; // length 729 * 2 (normalized video coordinates 0..1)
  variances729: Float32Array; // length 729 (isotropic pixel variance on 448x448 crop)
  confidences729: Float32Array; // length 729 (normalized 0..1 confidence per landmark)
  tongueConfidence: number;   // average confidence over the 66 tongue landmarks
  faceConfidence: number;     // average confidence over the 663 face landmarks
  tongue5Dof: Tongue5DofMetrics;
  inferenceMs: number;
  cropBox: { x: number; y: number; size: number }; // normalized ROI square
}

const GLR_INPUT_SIZE = 448;
const GLR_TOTAL_LANDMARKS = 729;
// The 66 tongue points are not a contiguous tail of the output: they are the landmarks whose GNM vertex
// (metadata.json landmark_indices) lies in the GNM v4 head's vertex group 'tongue' (gnm_head.npz).
export const GLR_TONGUE_INDICES: readonly number[] = [357, 358, 359, 360, 361, 362, 363, 364, 365, 366, 367, 368, 369, 370, 371, 372, 373, 374, 375, 376, 377, 378, 379, 380, 381, 382, 383, 384, 385, 386, 387, 388, 389, 390, 391, 392, 393, 394, 701, 702, 703, 704, 705, 706, 707, 708, 709, 710, 711, 712, 713, 714, 715, 716, 717, 718, 719, 720, 721, 722, 723, 724, 725, 726, 727, 728];
const GLR_IS_TONGUE = new Uint8Array(729);
for (const i of GLR_TONGUE_INDICES) GLR_IS_TONGUE[i] = 1;
const GLR_FACE_COUNT = 729 - GLR_TONGUE_INDICES.length;
const BASE = (import.meta as { env?: { BASE_URL?: string } }).env?.BASE_URL || '/';
const modelUrl = (key: GnmModelKey) => `${BASE}models/gnm/${key}.tflite`;

const clamp01 = (v: number): number => (v < 0 ? 0 : v > 1 ? 1 : v);

export class GlrGnmEngine {
  private liteRtInitialized: boolean = false;
  private liteRtInitPromise: Promise<void> | null = null;
  private glrModel: CompiledModel | null = null;
  private mapperModel: CompiledModel | null = null;

  private glrInputDtype: string = 'uint8';
  private glrAccelerator: Accelerator = 'wasm';
  private mapperAccelerator: Accelerator = 'wasm';

  // Offscreen 448x448 canvas for tightly cropped face ROI
  private cropCanvas: HTMLCanvasElement | null = null;
  private cropCtx: CanvasRenderingContext2D | null = null;
  private rgbUint8Buf: Uint8Array = new Uint8Array(GLR_INPUT_SIZE * GLR_INPUT_SIZE * 3);
  private rgbFloat32Buf: Float32Array = new Float32Array(GLR_INPUT_SIZE * GLR_INPUT_SIZE * 3);

  // Async non-blocking inference lock & latest result
  private isInferring: boolean = false;
  private lastResult: GlrInferenceResult | null = null;
  private lastInferTimestamp: number = 0;

  // Smoothed 5-DOF tongue state
  private smoothedTongue = { out: 0, left: 0, right: 0, up: 0, down: 0 };

  public states: Record<GnmModelKey, GnmModelState> = {
    glr_small: {
      key: 'glr_small',
      label: 'GLR v4 Small (729 точек + 66 языка)',
      repo: 'google/glr-v4',
      phase: 'not_downloaded',
      loadedBytes: 0,
      totalBytes: 34_980_000,
      sizeBytes: 0,
      accelerator: 'none',
      source: 'none',
    },
    expression_mapper: {
      key: 'expression_mapper',
      label: 'Expression Mapper v4 (383 → 68 OpenXR)',
      repo: 'google/gnm-expression-mapper-v4',
      phase: 'not_downloaded',
      loadedBytes: 0,
      totalBytes: 2_710_000,
      sizeBytes: 0,
      accelerator: 'none',
      source: 'none',
    },
  };

  private listeners = new Set<() => void>();

  constructor() {
    if (typeof document !== 'undefined') {
      this.cropCanvas = document.createElement('canvas');
      this.cropCanvas.width = GLR_INPUT_SIZE;
      this.cropCanvas.height = GLR_INPUT_SIZE;
      this.cropCtx = this.cropCanvas.getContext('2d', { willReadFrequently: true });
    }
  }

  public subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private notify() {
    this.listeners.forEach((fn) => fn());
  }

  public isGlrReady(): boolean {
    return this.glrModel !== null && this.states.glr_small.phase === 'ready';
  }

  public isMapperReady(): boolean {
    return this.mapperModel !== null && this.states.expression_mapper.phase === 'ready';
  }

  public getLastResult(): GlrInferenceResult | null {
    return this.lastResult;
  }

  /**
   * Check both browser CacheStorage and server cache status (does not trigger download)
   */
  public async refreshAvailability(): Promise<void> {
    try {
      const data = await bridgeAction<{ models: Record<GnmModelKey, { cached: boolean; sizeBytes: number }> }>('models', {});
      for (const key of ['glr_small', 'expression_mapper'] as GnmModelKey[]) {
        const info = data.models?.[key];
        if (info?.cached && (this.states[key].phase === 'not_downloaded' || this.states[key].phase === 'error')) {
          this.states[key] = { ...this.states[key], phase: 'cached', sizeBytes: info.sizeBytes,
            totalBytes: info.sizeBytes, loadedBytes: info.sizeBytes, source: 'server-cache', error: undefined };
        }
      }
    } catch {
      // BuildBible unavailable: the MediaPipe mode keeps working
    }
    this.notify();
  }

  /**
   * Initialize LiteRT.js WASM runtime once
   */
  private async ensureLiteRtLoaded(): Promise<void> {
    if (this.liteRtInitialized) return;
    if (this.liteRtInitPromise) return this.liteRtInitPromise;

    this.liteRtInitPromise = (async () => {
      const wasmDir = `${window.location.origin}${BASE}litert-wasm/`;
      try {
        await loadLiteRt(wasmDir, { jspi: true });
        this.liteRtInitialized = true;
      } catch {
        // Retry without JSPI flag for older browsers / standard WASM
        await loadLiteRt(wasmDir);
        this.liteRtInitialized = true;
      }
    })();

    try {
      await this.liteRtInitPromise;
    } catch (err) {
      this.liteRtInitPromise = null;
      throw err;
    }
  }

  /**
   * Fetch model bytes from Browser Cache Storage or Server Hugging Face Proxy with real progress
   */
  private async fetchModelBytes(modelKey: GnmModelKey): Promise<Uint8Array> {
    this.states[modelKey] = { ...this.states[modelKey], phase: 'downloading', loadedBytes: 0, error: undefined };
    this.notify();
    // BuildBible downloads the official file from Hugging Face into its own cache once (the page itself
    // makes no external requests); the page follows the progress and then reads the file from BuildBible.
    for (let first = true; ; first = false) {
      const st = await bridgeAction<{ models: Record<GnmModelKey, { cached: boolean; sizeBytes: number;
        loadedBytes?: number; totalBytes?: number; error?: string; downloading?: boolean }> }>(
        'models-download', first ? { model: modelKey, retry: true } : { model: modelKey });
      const info = st.models[modelKey];
      if (info.error) throw new Error(info.error);
      if (info.cached) break;
      this.states[modelKey] = { ...this.states[modelKey], loadedBytes: info.loadedBytes || 0,
        totalBytes: info.totalBytes || this.states[modelKey].totalBytes, source: 'huggingface-proxy' };
      this.notify();
      await new Promise((r) => setTimeout(r, 400));
    }
    const resp = await fetch(modelUrl(modelKey), { cache: 'no-store' });
    if (!resp.ok) throw new Error(`Файл модели не прочитан: HTTP ${resp.status}`);
    const bytes = new Uint8Array(await resp.arrayBuffer());
    this.states[modelKey] = { ...this.states[modelKey], loadedBytes: bytes.byteLength, sizeBytes: bytes.byteLength,
      totalBytes: bytes.byteLength, source: 'server-cache' };
    this.notify();
    return bytes;
  }

  /**
   * Compile a TFLite Uint8Array via LiteRT.js on the CPU (WASM).
   * Not WebGPU: LiteRT.js 2.6 compiles GLR v4 for WebGPU with "Shape mismatch" warnings and its output is
   * wrong — on one frame the points were 45 px off on average and the variances ~7000 px² instead of ~4
   * (checked 2026-12-19 against the WASM result). Use WebGPU again only after such a comparison passes.
   */
  private async compileTflite(
    bytes: Uint8Array
  ): Promise<{ model: CompiledModel; accelerator: Accelerator }> {
    await this.ensureLiteRtLoaded();

    const tryOrder: Accelerator[] = ['wasm'];

    let lastErr: unknown = null;
    for (const acc of tryOrder) {
      try {
        const model = await loadAndCompile(bytes, { accelerator: acc });
        return { model, accelerator: acc };
      } catch (err) {
        lastErr = err;
        console.warn(`[GlrGnmEngine] Compile failed on ${acc}, trying next backend:`, err);
      }
    }
    throw lastErr instanceof Error ? lastErr : new Error(String(lastErr));
  }

  /**
   * Download (or read from cache) and compile a GNM/GLR model
   */
  public async loadModel(modelKey: GnmModelKey): Promise<boolean> {
    if (modelKey === 'glr_small' && this.glrModel) return true;
    if (modelKey === 'expression_mapper' && this.mapperModel) return true;

    try {
      const bytes = await this.fetchModelBytes(modelKey);
      return await this.compileFromBytes(modelKey, bytes, this.states[modelKey].source);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      this.states[modelKey] = {
        ...this.states[modelKey],
        phase: 'error',
        error: msg,
      };
      this.notify();
      return false;
    }
  }

  /**
   * Load a user-selected local .tflite file directly from disk (offline fallback)
   */
  public async loadFromLocalFile(modelKey: GnmModelKey, file: File): Promise<boolean> {
    try {
      this.states[modelKey] = {
        ...this.states[modelKey],
        phase: 'downloading',
        loadedBytes: 0,
        totalBytes: file.size,
        error: undefined,
      };
      this.notify();

      const bytes = new Uint8Array(await file.arrayBuffer());
      this.states[modelKey].loadedBytes = bytes.byteLength;
      this.states[modelKey].sizeBytes = bytes.byteLength;

      return await this.compileFromBytes(modelKey, bytes, 'local-file');
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      this.states[modelKey] = {
        ...this.states[modelKey],
        phase: 'error',
        error: msg,
      };
      this.notify();
      return false;
    }
  }

  private async compileFromBytes(
    modelKey: GnmModelKey,
    bytes: Uint8Array,
    source: GnmModelState['source']
  ): Promise<boolean> {
    this.states[modelKey] = {
      ...this.states[modelKey],
      phase: 'compiling',
      source,
      error: undefined,
    };
    this.notify();

    const { model, accelerator } = await this.compileTflite(bytes);

    const inputDetails = model.getInputDetails();
    const outputDetails = model.getOutputDetails();
    const firstInput = inputDetails[0];

    if (modelKey === 'glr_small') {
      if (this.glrModel) this.glrModel.delete();
      this.glrModel = model;
      this.glrAccelerator = accelerator;
      this.glrInputDtype = firstInput?.dtype || 'uint8';
    } else {
      if (this.mapperModel) this.mapperModel.delete();
      this.mapperModel = model;
      this.mapperAccelerator = accelerator;
    }

    this.states[modelKey] = {
      ...this.states[modelKey],
      phase: 'ready',
      accelerator,
      source,
      sizeBytes: bytes.byteLength,
      loadedBytes: bytes.byteLength,
      totalBytes: bytes.byteLength,
      inputShape: firstInput ? Array.from(firstInput.shape) : undefined,
      inputDtype: firstInput?.dtype,
      outputShapes: outputDetails.map((d) => Array.from(d.shape)),
      error: undefined,
    };
    this.notify();
    return true;
  }

  /**
   * Unload compiled models from memory (to switch cleanly back to MediaPipe-only mode)
   */
  public unloadModels(): void {
    if (this.glrModel) {
      try {
        this.glrModel.delete();
      } catch {
        // ignore
      }
      this.glrModel = null;
    }
    if (this.mapperModel) {
      try {
        this.mapperModel.delete();
      } catch {
        // ignore
      }
      this.mapperModel = null;
    }
    this.lastResult = null;
    for (const key of ['glr_small', 'expression_mapper'] as GnmModelKey[]) {
      if (this.states[key].phase === 'ready') {
        this.states[key] = {
          ...this.states[key],
          phase: 'cached',
          accelerator: 'none',
        };
      }
    }
    this.notify();
  }

  /**
   * Clear browser Cache Storage + optionally server cache
   */
  public async clearCache(): Promise<void> {
    this.unloadModels();
    try {
      await bridgeAction('models-clear', {});
    } catch {
      // ignore
    }
    for (const key of ['glr_small', 'expression_mapper'] as GnmModelKey[]) {
      this.states[key] = { ...this.states[key], phase: 'not_downloaded', loadedBytes: 0, sizeBytes: 0,
        accelerator: 'none', source: 'none', error: undefined };
    }
    this.notify();
  }

  /**
   * Run real GNM Expression Mapper v4 inference: 383 GNM expression coefficients -> 68 OpenXR blendshapes
   */
  public async runExpressionMapper(expr383: Float32Array): Promise<Float32Array | null> {
    if (!this.mapperModel || expr383.length !== 383) return null;

    let inputTensor: Tensor | null = null;
    let runInput: Tensor | null = null;
    let outputs: Tensor[] | null = null;
    let cpuOut: Tensor | null = null;

    try {
      const inputDetails = this.mapperModel.getInputDetails();
      const shape = inputDetails[0]?.shape ? Array.from(inputDetails[0].shape) : [1, 383];
      inputTensor = new Tensor(expr383, shape);
      runInput =
        this.mapperAccelerator === 'webgpu'
          ? await inputTensor.moveTo('webgpu')
          : inputTensor;

      outputs = await this.mapperModel.run(runInput);
      const firstOut = outputs[0];
      if (!firstOut) return null;

      cpuOut =
        firstOut.accelerator !== 'wasm' ? await firstOut.moveTo('wasm') : firstOut;
      const typed = cpuOut.toTypedArray();
      const result = new Float32Array(68);
      for (let i = 0; i < Math.min(68, typed.length); i++) {
        result[i] = clamp01(Number(typed[i]));
      }
      return result;
    } catch (err) {
      console.warn('[GlrGnmEngine] Expression Mapper run failed:', err);
      return null;
    } finally {
      if (cpuOut && (!outputs || !outputs.includes(cpuOut))) {
        try { cpuOut.delete(); } catch { /* ignore */ }
      }
      if (outputs) {
        for (const t of outputs) {
          try { if (!t.deleted) t.delete(); } catch { /* ignore */ }
        }
      }
      if (runInput && runInput !== inputTensor) {
        try { if (!runInput.deleted) runInput.delete(); } catch { /* ignore */ }
      }
      if (inputTensor) {
        try { if (!inputTensor.deleted) inputTensor.delete(); } catch { /* ignore */ }
      }
    }
  }

  /**
   * Non-blocking async trigger for GLR v4 (729 landmarks + 729 variances) on the current video frame.
   * Uses MediaPipe landmarks to compute the tight square face ROI (expansion factor 0.2, constant black padding).
   */
  public scheduleGlrInference(
    video: HTMLVideoElement,
    mpLandmarks: NormalizedLandmark[],
    timestamp: number,
    tongueSensitivity: number = 1.0
  ): void {
    if (!this.glrModel || this.isInferring || !this.cropCtx || !this.cropCanvas) return;
    if (video.videoWidth === 0 || video.videoHeight === 0 || mpLandmarks.length < 468) return;
    // On the CPU one inference takes a few hundred ms of the page's thread: wait at least as long between
    // runs, so the camera and the panels keep at least half of the time
    const lastMs = this.lastResult ? this.lastResult.inferenceMs : 0;
    const minIntervalMs = this.glrAccelerator === 'webgpu' ? 16 : Math.max(65, lastMs * 2);
    if (timestamp - this.lastInferTimestamp < minIntervalMs) return;

    this.isInferring = true;
    this.lastInferTimestamp = timestamp;

    // 1. Compute tight square face bounding box with 0.2 expansion factor (official GLR v4 preprocessing)
    let minX = 1, maxX = 0, minY = 1, maxY = 0;
    for (let i = 0; i < mpLandmarks.length; i++) {
      const lm = mpLandmarks[i];
      if (lm.x < minX) minX = lm.x;
      if (lm.x > maxX) maxX = lm.x;
      if (lm.y < minY) minY = lm.y;
      if (lm.y > maxY) maxY = lm.y;
    }

    const vw = video.videoWidth;
    const vh = video.videoHeight;
    const bx1 = minX * vw;
    const bx2 = maxX * vw;
    const by1 = minY * vh;
    const by2 = maxY * vh;

    const bw = bx2 - bx1;
    const bh = by2 - by1;
    const side = Math.max(bw, bh) * 1.4; // 0.2 expansion on each side
    const cx = (bx1 + bx2) * 0.5;
    const cy = (by1 + by2) * 0.5;
    const cropX = cx - side * 0.5;
    const cropY = cy - side * 0.5;

    // 2. Draw cropped square into 448x448 canvas with constant black padding
    this.cropCtx.fillStyle = '#000000';
    this.cropCtx.fillRect(0, 0, GLR_INPUT_SIZE, GLR_INPUT_SIZE);
    this.cropCtx.drawImage(
      video,
      cropX,
      cropY,
      side,
      side,
      0,
      0,
      GLR_INPUT_SIZE,
      GLR_INPUT_SIZE
    );

    const imgData = this.cropCtx.getImageData(0, 0, GLR_INPUT_SIZE, GLR_INPUT_SIZE).data;

    // Extract RGB (strip alpha)
    const isFloatInput = this.glrInputDtype === 'float32';
    const pxCount = GLR_INPUT_SIZE * GLR_INPUT_SIZE;
    if (isFloatInput) {
      for (let i = 0, j = 0; i < pxCount; i++, j += 4) {
        this.rgbFloat32Buf[i * 3] = imgData[j];
        this.rgbFloat32Buf[i * 3 + 1] = imgData[j + 1];
        this.rgbFloat32Buf[i * 3 + 2] = imgData[j + 2];
      }
    } else {
      for (let i = 0, j = 0; i < pxCount; i++, j += 4) {
        this.rgbUint8Buf[i * 3] = imgData[j];
        this.rgbUint8Buf[i * 3 + 1] = imgData[j + 1];
        this.rgbUint8Buf[i * 3 + 2] = imgData[j + 2];
      }
    }

    // Snapshot key mouth landmarks in normalized frame coords for tongue 5-DOF relative calculation
    const mouthAnchors = {
      ul: { x: mpLandmarks[13].x, y: mpLandmarks[13].y },
      ll: { x: mpLandmarks[14].x, y: mpLandmarks[14].y },
      lo: { x: mpLandmarks[17].x, y: mpLandmarks[17].y },
      cL: { x: mpLandmarks[78].x, y: mpLandmarks[78].y },
      cR: { x: mpLandmarks[308].x, y: mpLandmarks[308].y },
    };

    const t0 = performance.now();

    void (async () => {
      let inputTensor: Tensor | null = null;
      let runInput: Tensor | null = null;
      let outputs: Tensor[] | null = null;
      const tempCpuTensors: Tensor[] = [];

      try {
        if (!this.glrModel) return;

        inputTensor = new Tensor(
          isFloatInput ? this.rgbFloat32Buf : this.rgbUint8Buf,
          [1, GLR_INPUT_SIZE, GLR_INPUT_SIZE, 3]
        );
        runInput =
          this.glrAccelerator === 'webgpu'
            ? await inputTensor.moveTo('webgpu')
            : inputTensor;

        outputs = await this.glrModel.run(runInput);

        // Identify landmarks_pixel ([1, 729, 2] -> 1458 floats) & landmarks_variances ([1, 729, 1] -> 729 floats)
        let lmRaw: Float32Array | null = null;
        let varRaw: Float32Array | null = null;

        for (const outT of outputs) {
          const cpuT = outT.accelerator !== 'wasm' ? await outT.moveTo('wasm') : outT;
          if (cpuT !== outT) tempCpuTensors.push(cpuT);
          const arr = cpuT.toTypedArray();
          if (arr.length === GLR_TOTAL_LANDMARKS * 2) {
            lmRaw = new Float32Array(arr.length);
            for (let k = 0; k < arr.length; k++) lmRaw[k] = Number(arr[k]);
          } else if (arr.length === GLR_TOTAL_LANDMARKS) {
            varRaw = new Float32Array(arr.length);
            for (let k = 0; k < arr.length; k++) varRaw[k] = Number(arr[k]);
          }
        }

        if (!lmRaw) return;
        if (!varRaw) {
          varRaw = new Float32Array(GLR_TOTAL_LANDMARKS).fill(4.0);
        }

        // Project 448x448 crop pixel coords -> normalized [0..1] full video frame coords
        const landmarks729 = new Float32Array(GLR_TOTAL_LANDMARKS * 2);
        const confidences729 = new Float32Array(GLR_TOTAL_LANDMARKS);
        let faceConfSum = 0;
        let tongueConfSum = 0;

        // Check if model outputs pixel coords [0..448] or normalized [0..1]
        let maxVal = 0;
        for (let i = 0; i < 40; i++) {
          if (Math.abs(lmRaw[i]) > maxVal) maxVal = Math.abs(lmRaw[i]);
        }
        const scale = maxVal > 2.0 ? 1.0 / GLR_INPUT_SIZE : 1.0;

        for (let i = 0; i < GLR_TOTAL_LANDMARKS; i++) {
          const px = lmRaw[i * 2] * scale;     // 0..1 inside square crop
          const py = lmRaw[i * 2 + 1] * scale; // 0..1 inside square crop
          landmarks729[i * 2] = (cropX + px * side) / vw;
          landmarks729[i * 2 + 1] = (cropY + py * side) / vh;

          const variance = Math.max(0, varRaw[i]);
          // Variance of ~1-8 px^2 = high confidence (~0.95); variance > 80 px^2 = low confidence
          const conf = 1.0 / (1.0 + variance / 35.0);
          confidences729[i] = conf;

          if (GLR_IS_TONGUE[i]) tongueConfSum += conf;
          else faceConfSum += conf;
        }

        const faceConfidence = faceConfSum / GLR_FACE_COUNT;
        const tongueConfidence = tongueConfSum / GLR_TONGUE_INDICES.length;

        // Compute 5-DOF Tongue OpenXR blendshapes directly from the 66 GLR v4 tongue landmarks
        const tongue5Dof = this.solveTongue5DofFromGlr66(
          landmarks729,
          confidences729,
          tongueConfidence,
          mouthAnchors,
          tongueSensitivity
        );

        const inferenceMs = Math.round((performance.now() - t0) * 10) / 10;

        this.lastResult = {
          timestamp,
          landmarks729,
          variances729: varRaw,
          confidences729,
          tongueConfidence,
          faceConfidence,
          tongue5Dof,
          inferenceMs,
          cropBox: {
            x: cropX / vw,
            y: cropY / vh,
            size: side / Math.max(vw, vh),
          },
        };
      } catch (err) {
        console.warn('[GlrGnmEngine] GLR inference error:', err);
      } finally {
        for (const t of tempCpuTensors) {
          try { if (!t.deleted) t.delete(); } catch { /* ignore */ }
        }
        if (outputs) {
          for (const t of outputs) {
            try { if (!t.deleted) t.delete(); } catch { /* ignore */ }
          }
        }
        if (runInput && runInput !== inputTensor) {
          try { if (!runInput.deleted) runInput.delete(); } catch { /* ignore */ }
        }
        if (inputTensor) {
          try { if (!inputTensor.deleted) inputTensor.delete(); } catch { /* ignore */ }
        }
        this.isInferring = false;
      }
    })();
  }

  /**
   * Solve 5 OpenXR Tongue blendshapes (OUT, LEFT, RIGHT, UP, DOWN) directly from
   * GLR v4's 66 dedicated tongue landmarks  weighted by inverse variance.
   */
  private solveTongue5DofFromGlr66(
    lm729: Float32Array,
    conf729: Float32Array,
    tongueConfidence: number,
    mouth: {
      ul: { x: number; y: number };
      ll: { x: number; y: number };
      lo: { x: number; y: number };
      cL: { x: number; y: number };
      cR: { x: number; y: number };
    },
    sensitivity: number
  ): Tongue5DofMetrics {
    const mouthCenterX = (mouth.cL.x + mouth.cR.x) * 0.5;
    const mouthCenterY = (mouth.ul.y + mouth.ll.y) * 0.5;
    const mouthWidth = Math.max(0.02, Math.hypot(mouth.cR.x - mouth.cL.x, mouth.cR.y - mouth.cL.y));
    const mouthOpenH = Math.max(0.001, mouth.ll.y - mouth.ul.y);
    const lipThickness = Math.max(0.005, mouth.lo.y - mouth.ll.y);

    // Weighted centroid & extrema of the 66 tongue points
    let sumW = 0;
    let sumX = 0;
    let sumY = 0;
    let minX = 1, maxX = 0, minY = 1, maxY = 0;

    for (const i of GLR_TONGUE_INDICES) {
      const x = lm729[i * 2];
      const y = lm729[i * 2 + 1];
      const w = Math.max(0.05, conf729[i]);
      sumW += w;
      sumX += x * w;
      sumY += y * w;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }

    const cx = sumX / (sumW || 1);
    const cy = sumY / (sumW || 1);
    const tongueSpreadH = maxY - minY;
    const tongueSpreadW = maxX - minX;

    // Gate: if mouth is tightly shut or tongue confidence is very low, smoothly decay to zero
    const openRatio = mouthOpenH / mouthWidth;
    if (openRatio < 0.055 || tongueConfidence < 0.22) {
      this.smoothedTongue.out *= 0.6;
      this.smoothedTongue.left *= 0.6;
      this.smoothedTongue.right *= 0.6;
      this.smoothedTongue.up *= 0.6;
      this.smoothedTongue.down *= 0.6;
      return {
        ...this.smoothedTongue,
        confidence: tongueConfidence,
        source: 'glr-66',
      };
    }

    // 1. Protrusion (TONGUE_OUT): area spread + tip extension beyond lower inner lip
    const extensionPastLowerLip = Math.max(0, (maxY - mouth.ll.y) / (lipThickness * 1.6));
    const visibleAreaRatio = (tongueSpreadW * tongueSpreadH) / (mouthWidth * Math.max(mouthOpenH, mouthWidth * 0.25));
    const confGate = clamp01((tongueConfidence - 0.25) / 0.55);
    const rawOut = clamp01(
      (extensionPastLowerLip * 0.6 + clamp01(visibleAreaRatio * 1.8) * 0.4) * confGate * sensitivity
    );

    // 2. Lateral Deflection (TONGUE_LEFT / TONGUE_RIGHT)
    // In raw unmirrored camera space: +X is image-right (subject's left), -X is image-left (subject's right)
    const relX = (cx - mouthCenterX) / (mouthWidth * 0.32);
    const activeFactor = Math.max(rawOut, confGate * 0.65);
    const rawLeft = clamp01(Math.max(0, relX - 0.12) * 1.35 * activeFactor * sensitivity);
    const rawRight = clamp01(Math.max(0, -relX - 0.12) * 1.35 * activeFactor * sensitivity);

    // 3. Vertical Deflection (TONGUE_UP / TONGUE_DOWN)
    const relY = (cy - mouthCenterY) / Math.max(mouthOpenH * 0.55, lipThickness * 1.1);
    const rawUp = clamp01(Math.max(0, -relY - 0.15) * 1.45 * activeFactor * sensitivity);
    const rawDown = clamp01(Math.max(0, relY - 0.22) * 1.25 * activeFactor * sensitivity);

    // Fast attack / smooth release smoothing
    const lerpChannel = (prev: number, next: number) => {
      const a = next > prev ? 0.65 : 0.35;
      const v = prev * (1 - a) + next * a;
      return v < 0.02 ? 0 : clamp01(v);
    };

    this.smoothedTongue.out = lerpChannel(this.smoothedTongue.out, rawOut);
    this.smoothedTongue.left = lerpChannel(this.smoothedTongue.left, rawLeft);
    this.smoothedTongue.right = lerpChannel(this.smoothedTongue.right, rawRight);
    this.smoothedTongue.up = lerpChannel(this.smoothedTongue.up, rawUp);
    this.smoothedTongue.down = lerpChannel(this.smoothedTongue.down, rawDown);

    return {
      ...this.smoothedTongue,
      confidence: tongueConfidence,
      source: 'glr-66',
    };
  }

}
