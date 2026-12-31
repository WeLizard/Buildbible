import { FACECAP_SHAPES } from './arkitShapes';

export const AMPLITUDE_KEY = 'faceit_tracker_amplitude_v1';
export const REGION_LABELS = { brows: 'Брови', eyes: 'Глаза и взгляд', cheeks: 'Щёки и нос', jaw: 'Челюсть', mouth: 'Губы', tongue: 'Язык' };
export type Region = keyof typeof REGION_LABELS;
export interface AmplitudeSettings {
  overall: number;
  regions: Partial<Record<Region, number>>;
  channels: Record<string, number>;
  curves: boolean;
  geometry: boolean;
}
export const defaultAmplitude = (): AmplitudeSettings => ({ overall: 1, regions: {}, channels: {}, curves: false, geometry: false });
export function clampGain(value: unknown, fallback = 1): number {
  return typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.min(3, value)) : fallback;
}
export function sanitizeAmplitude(value: unknown): AmplitudeSettings {
  const out = defaultAmplitude();
  if (!value || typeof value !== 'object') return out;
  const source = value as Partial<AmplitudeSettings>;
  out.overall = clampGain(source.overall);
  out.curves = source.curves === true;
  out.geometry = source.geometry === true;
  for (const region of Object.keys(REGION_LABELS) as Region[]) {
    if (source.regions && Object.hasOwn(source.regions, region)) out.regions[region] = clampGain(source.regions[region]);
  }
  for (const shape of FACECAP_SHAPES) {
    if (source.channels && Object.hasOwn(source.channels, shape.name)) out.channels[shape.name] = clampGain(source.channels[shape.name]);
  }
  return out;
}
export function loadAmplitude(storage: Pick<Storage, 'getItem'>): AmplitudeSettings {
  try {
    const saved = storage.getItem(AMPLITUDE_KEY);
    if (saved !== null) return sanitizeAmplitude(JSON.parse(saved));
    const legacy = storage.getItem('faceit_tracker_boost');
    return { ...defaultAmplitude(), overall: legacy !== null && legacy.trim() !== '' ? clampGain(Number(legacy)) : 1 };
  } catch { return defaultAmplitude(); }
}
export function saveAmplitude(storage: Pick<Storage, 'setItem'>, value: AmplitudeSettings): boolean {
  try { storage.setItem(AMPLITUDE_KEY, JSON.stringify(sanitizeAmplitude(value))); return true; }
  catch { return false; }
}
export const shapeRegion = (index: number): Region => index === 51 ? 'tongue' : FACECAP_SHAPES[index].category;
export function applyAmplitude(weights: number[], settings: AmplitudeSettings): number[] {
  return FACECAP_SHAPES.map(shape => {
    const weight = Number.isFinite(weights[shape.index]) ? Math.max(0, weights[shape.index]) : 0;
    const gain = clampGain(settings.overall) * clampGain(settings.regions[shapeRegion(shape.index)]) * clampGain(settings.channels[shape.name]);
    return Math.min(1, weight * gain);
  });
}
export function amplitudePreset(name: 'restrained' | 'natural' | 'cartoon'): AmplitudeSettings {
  return { ...defaultAmplitude(), overall: name === 'restrained' ? .65 : name === 'cartoon' ? 1.5 : 1 };
}
