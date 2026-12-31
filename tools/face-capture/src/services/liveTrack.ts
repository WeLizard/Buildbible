/**
 * A live take as a track of «Лицо из видео» (the same format as a track made from a video, see
 * extensions/media_workbench/face_track.py): frames at an even rate, 52 ARKit channels, head rotation
 * (yaw, pitch, roll in degrees) and, in addition, the 68 OpenXR channels.
 * The camera gives frames at an uneven rate; they are resampled by linear interpolation.
 */
import { FACECAP_SHAPES } from './arkitShapes';
import { OPENXR_SHAPES, arkit52ToOpenXr68 } from './openxrShapes';
import type { RecordedFrame } from './networkBridge';

export interface LiveTrack {
  source: string;
  fps: number;
  channels: string[];
  n: number;
  data: number[];
  head: number[];
  face_found: number;
  openxr_channels: string[];
  openxr: number[];
  engine: string[];
}

const round = (v: number, digits: number) => {
  const k = 10 ** digits;
  return Math.round(v * k) / k;
};

export function liveTrack(frames: RecordedFrame[], source: string, fps = 30): LiveTrack {
  const sorted = frames.filter((f) => Number.isFinite(f.timestamp)).sort((a, b) => a.timestamp - b.timestamp);
  if (sorted.length === 0) throw new Error('В дубле нет кадров');
  const t0 = sorted[0].timestamp;
  const duration = (sorted[sorted.length - 1].timestamp - t0) / 1000;
  const n = Math.max(1, Math.floor(duration * fps) + 1);
  const xrOf = (f: RecordedFrame) => (f.openxrWeights && f.openxrWeights.length === 68 ? f.openxrWeights : arkit52ToOpenXr68(f.weights));
  const data: number[] = [];
  const head: number[] = [];
  const openxr: number[] = [];
  const engine: string[] = [];
  let k = 0;
  for (let i = 0; i < n; i++) {
    const t = t0 + (i * 1000) / fps;
    while (k < sorted.length - 2 && sorted[k + 1].timestamp <= t) k++;
    const a = sorted[k];
    const b = sorted[Math.min(k + 1, sorted.length - 1)];
    const span = b.timestamp - a.timestamp;
    const u = span > 0 ? Math.min(1, Math.max(0, (t - a.timestamp) / span)) : 0;
    const mix = (x: number, y: number) => x + (y - x) * u;
    for (let j = 0; j < 52; j++) data.push(round(Math.min(1, Math.max(0, mix(a.weights[j] ?? 0, b.weights[j] ?? 0))), 4));
    for (let j = 0; j < 3; j++) head.push(round(mix(a.rotation[j] ?? 0, b.rotation[j] ?? 0), 2));
    const xa = xrOf(a), xb = xrOf(b);
    for (let j = 0; j < 68; j++) openxr.push(round(Math.min(1, Math.max(0, mix(xa[j] ?? 0, xb[j] ?? 0))), 4));
    engine.push((u < 0.5 ? a.engine : b.engine) || 'mediapipe');
  }
  return {
    source,
    fps,
    channels: FACECAP_SHAPES.map((s) => s.name),
    n,
    data,
    head,
    face_found: 1,
    openxr_channels: OPENXR_SHAPES.map((s) => s.enumName),
    openxr,
    engine,
  };
}
