import { MEDIAPIPE_TO_FACECAP_MAP } from './arkitShapes';
import { clampGain, type AmplitudeSettings } from './amplitude';
import { OPENXR_IDX } from './openxrShapes';
import type { OpticalMapsMetrics } from './opticalMapsEngine';

type Cheeks = [number, number, number, number];

export function fuseOpticalWeights(weights: number[], m: OpticalMapsMetrics): Cheeks {
  const index = (name: string) => MEDIAPIPE_TO_FACECAP_MAP.get(name)!;
  const read = (name: string) => weights[index(name)];
  const floor = (name: string, value: number) => {
    const channel = index(name);
    weights[channel] = Math.min(1, Math.max(weights[channel], value));
  };
  const boost = (name: string, amount: number) => floor(name, read(name) + amount);
  const w = m.wrinkles;

  if (m.cheekPuff > 0.08) floor('cheekPuff', m.cheekPuff * 0.95);
  if (m.mouthOpenDepth > 0.08) floor('jawOpen', m.mouthOpenDepth * 0.92);
  if (m.lipProtrusion > 0.25) {
    if (read('mouthPucker') > read('mouthFunnel')) floor('mouthPucker', m.lipProtrusion * 0.72);
    else if (read('mouthFunnel') > 0.12) floor('mouthFunnel', m.lipProtrusion * 0.65);
  }
  if (w.foreheadWrinkles > 0.18 &&
      ['browInnerUp', 'browOuterUpLeft', 'browOuterUpRight'].some(name => read(name) > 0.08)) {
    boost('browInnerUp', w.foreheadWrinkles * 0.24);
    boost('browOuterUpLeft', w.foreheadWrinkles * 0.18);
    boost('browOuterUpRight', w.foreheadWrinkles * 0.18);
  }
  if (w.chinDimple > 0.24) floor('mouthShrugLower', w.chinDimple * 0.7);

  // The maps label sensor image sides. The rig uses the actor's anatomy.
  for (const [side, crow, fold] of [
    ['Left', w.crowsFeetR, w.nasolabialFoldR],
    ['Right', w.crowsFeetL, w.nasolabialFoldL],
  ] as const) {
    if (w.glabellaFurrow > 0.18) floor(`browDown${side}`, w.glabellaFurrow * 0.72);
    if (w.noseBridgeWrinkles > 0.2) floor(`noseSneer${side}`, w.noseBridgeWrinkles * 0.75);
    if (crow > 0.2 && read(`eyeBlink${side}`) < 0.7) {
      floor(`eyeSquint${side}`, crow * 0.68);
      floor(`cheekSquint${side}`, crow * 0.62);
    }
    if (fold > 0.22) {
      if (read(`mouthSmile${side}`) > 0.15) boost(`mouthSmile${side}`, fold * 0.22);
      if (read(`mouthUpperUp${side}`) > 0.15) boost(`mouthUpperUp${side}`, fold * 0.24);
    }
  }
  return [m.cheekPuffR * 0.95, m.cheekPuffL * 0.95, m.cheekSuckR * 0.9, m.cheekSuckL * 0.9];
}

export function applyOpticalCheeks(
  weights: number[],
  cheeks: Cheeks,
  amplitude: AmplitudeSettings,
  mirror: boolean,
) {
  const gain = clampGain(amplitude.overall) * clampGain(amplitude.regions.cheeks);
  const puffGain = gain * clampGain(amplitude.channels.cheekPuff);
  const [puffL, puffR, suckL, suckR] = mirror ? [cheeks[1], cheeks[0], cheeks[3], cheeks[2]] : cheeks;
  // Preserve the aggregate ARKit amount while adding the measured difference between cheeks.
  const delta = (puffL - puffR) * puffGain * 0.5;
  weights[OPENXR_IDX.CHEEK_PUFF_L] = Math.min(1, Math.max(0, weights[OPENXR_IDX.CHEEK_PUFF_L] + delta));
  weights[OPENXR_IDX.CHEEK_PUFF_R] = Math.min(1, Math.max(0, weights[OPENXR_IDX.CHEEK_PUFF_R] - delta));
  weights[OPENXR_IDX.CHEEK_SUCK_L] = Math.max(weights[OPENXR_IDX.CHEEK_SUCK_L], Math.min(1, suckL * gain));
  weights[OPENXR_IDX.CHEEK_SUCK_R] = Math.max(weights[OPENXR_IDX.CHEEK_SUCK_R], Math.min(1, suckR * gain));
}
