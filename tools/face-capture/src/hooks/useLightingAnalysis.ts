import { useState, useEffect, useRef } from 'react';
import type { NormalizedLandmark } from '@mediapipe/tasks-vision';

export type LightLevel = 'low' | 'dim' | 'good' | 'optimal';

export interface LightingAnalysisResult {
  isLowLight: boolean;
  score: number; // 0 to 100%
  rawLuminance: number; // 0 to 255
  faceLuminance: number | null; // 0 to 100%
  frameLuminance: number; // 0 to 100%
  lightLevel: LightLevel;
  statusText: string;
  recommendation: string;
}

interface UseLightingAnalysisOptions {
  intervalMs?: number;
  lowLightThreshold?: number; // 0-255, default ~45 (approx 18%)
  hysteresisMargin?: number; // 0-255, default ~8
  enabled?: boolean;
}

/**
 * Real-time camera feed lighting analyzer.
 * Calculates ITU-R BT.709 perceived luminance of the video frame and user's face region.
 * Detects low-light conditions that degrade facial mocap tracking accuracy.
 */
export function useLightingAnalysis(
  videoRef: React.RefObject<HTMLVideoElement | null>,
  landmarks?: NormalizedLandmark[],
  hasFace?: boolean,
  options: UseLightingAnalysisOptions = {}
): LightingAnalysisResult {
  const {
    intervalMs = 600,
    lowLightThreshold = 44, // ~17% luminance threshold for MediaPipe stability
    hysteresisMargin = 8,
    enabled = true,
  } = options;

  const [result, setResult] = useState<LightingAnalysisResult>({
    isLowLight: false,
    score: 50,
    rawLuminance: 128,
    faceLuminance: null,
    frameLuminance: 50,
    lightLevel: 'good',
    statusText: 'Освещение в норме',
    recommendation: '',
  });

  const smoothedLuminanceRef = useRef<number>(128);
  const isLowLightRef = useRef<boolean>(false);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!enabled) return;

    // Create offscreen canvas once
    if (!canvasRef.current) {
      const c = document.createElement('canvas');
      c.width = 48;
      c.height = 36;
      canvasRef.current = c;
    }

    const canvas = canvasRef.current;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) return;

    const intervalId = setInterval(() => {
      const video = videoRef.current;
      if (
        !video ||
        video.readyState < 2 ||
        video.paused ||
        video.videoWidth === 0 ||
        video.videoHeight === 0
      ) {
        return;
      }

      try {
        const w = 48;
        const h = 36;

        ctx.drawImage(video, 0, 0, w, h);
        const imgData = ctx.getImageData(0, 0, w, h);
        const data = imgData.data;

        // Calculate full-frame perceived luminance (ITU-R BT.709)
        let totalFrameLum = 0;
        const totalPixels = w * h;

        for (let i = 0; i < data.length; i += 4) {
          const r = data[i];
          const g = data[i + 1];
          const b = data[i + 2];
          // Perceived luminance formula
          const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
          totalFrameLum += lum;
        }

        const avgFrameLum = totalFrameLum / totalPixels;

        // Calculate face-specific luminance if face is detected
        let avgFaceLum: number | null = null;
        if (hasFace && landmarks && landmarks.length > 0) {
          let minX = 1;
          let maxX = 0;
          let minY = 1;
          let maxY = 0;

          for (let i = 0; i < landmarks.length; i++) {
            const lm = landmarks[i];
            if (lm.x < minX) minX = lm.x;
            if (lm.x > maxX) maxX = lm.x;
            if (lm.y < minY) minY = lm.y;
            if (lm.y > maxY) maxY = lm.y;
          }

          // Convert normalized coords to 48x36 grid
          const startX = Math.max(0, Math.floor(minX * w));
          const endX = Math.min(w, Math.ceil(maxX * w));
          const startY = Math.max(0, Math.floor(minY * h));
          const endY = Math.min(h, Math.ceil(maxY * h));

          let faceLumSum = 0;
          let facePixelCount = 0;

          for (let py = startY; py < endY; py++) {
            for (let px = startX; px < endX; px++) {
              const idx = (py * w + px) * 4;
              const r = data[idx];
              const g = data[idx + 1];
              const b = data[idx + 2];
              faceLumSum += 0.2126 * r + 0.7152 * g + 0.0722 * b;
              facePixelCount++;
            }
          }

          if (facePixelCount > 6) {
            avgFaceLum = faceLumSum / facePixelCount;
          }
        }

        // Target luminance: prioritize face luminance if available,
        // because backlight can make frame look bright while face is dark
        const currentTargetLum =
          avgFaceLum !== null
            ? avgFaceLum * 0.8 + avgFrameLum * 0.2
            : avgFrameLum;

        // Exponential smoothing (EMA) to avoid flickering
        const prevSmooth = smoothedLuminanceRef.current;
        const smoothed = prevSmooth * 0.65 + currentTargetLum * 0.35;
        smoothedLuminanceRef.current = smoothed;

        // Hysteresis calculation for stable warning toggle
        const currentLowLight = isLowLightRef.current;
        let newLowLight = currentLowLight;

        if (!currentLowLight) {
          if (smoothed < lowLightThreshold) {
            newLowLight = true;
          }
        } else {
          if (smoothed > lowLightThreshold + hysteresisMargin) {
            newLowLight = false;
          }
        }
        isLowLightRef.current = newLowLight;

        const score = Math.min(100, Math.max(0, Math.round((smoothed / 255) * 100)));
        const frameScore = Math.min(100, Math.max(0, Math.round((avgFrameLum / 255) * 100)));
        const faceScore =
          avgFaceLum !== null
            ? Math.min(100, Math.max(0, Math.round((avgFaceLum / 255) * 100)))
            : null;

        let lightLevel: LightLevel = 'optimal';
        let statusText = 'Отличное освещение';
        let recommendation = '';

        if (newLowLight || score < 20) {
          lightLevel = 'low';
          statusText = 'Недостаточно света';
          recommendation =
            avgFaceLum !== null && avgFaceLum < avgFrameLum * 0.6
              ? 'Лицо в тени (контровой свет). Направьте источник света перед собой.'
              : 'Слишком темно для точного трекинга. Включите освещение.';
        } else if (score < 35) {
          lightLevel = 'dim';
          statusText = 'Приглушенный свет';
          recommendation = 'Света достаточно, но увеличение яркости повысит стабильность мимики.';
        } else if (score < 70) {
          lightLevel = 'good';
          statusText = 'Хорошее освещение';
          recommendation = 'Оптимально для нейросети MediaPipe.';
        } else {
          lightLevel = 'optimal';
          statusText = 'Яркое студийное освещение';
          recommendation = 'Превосходные условия для захвата всех 52 блендшейпов.';
        }

        setResult({
          isLowLight: newLowLight,
          score,
          rawLuminance: Math.round(smoothed),
          faceLuminance: faceScore,
          frameLuminance: frameScore,
          lightLevel,
          statusText,
          recommendation,
        });
      } catch {
        // Ignore canvas draw errors during camera transitions
      }
    }, intervalMs);

    return () => {
      clearInterval(intervalId);
    };
  }, [enabled, intervalMs, lowLightThreshold, hysteresisMargin, hasFace, landmarks, videoRef]);

  return result;
}
