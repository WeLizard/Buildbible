// A sheet of drawings as a layer: frames of one movement are played by one particle, different drawings fly each on its own.
import { clamp, readLayer, topZ, uid } from './effect.mjs';
import { chain } from './flow.mjs';
import { framesOf, isRun } from './motion.mjs';

/** What the drawings of the picture are to each other; they are looked at small. */
export const runIn = (image, sheet) => isRun(framesOf(image, sheet, 24));

export function newSheet(effect, asset, sheet, { run = false, x = 0, y = 0, words = '' } = {}) {
  const life = clamp(effect.duration, 0.2, run ? 1.2 : 1.6), fade = ['opacity', { start: 1, end: 0 }, 'life'];
  return readLayer({
    id: uid(), name: words || asset.split('/').pop().replace(/\.[^.]+$/, ''), asset, renderMode: 'burst3d', blend: 'normal', tint: '#ffffff', start: 0, end: effect.duration, fadeOut: 0, xStart: x, xEnd: x, yStart: y, yEnd: y, z: topZ(effect), emitterRadius: 0, gravity: 0, drag: 0, particleLife: life,
    ...(run ? { particleCount: 1, emissionDuration: 0, particleSpeed: 0, particleSize: 2, sizeEnd: 2, spin: 0, flow: chain([['sheet', { take: 'life', ...sheet }, 'life'], ['opacity', { start: 1, end: 1 }, 'life']]) }
      : { particleCount: 24, emissionDuration: Math.max(0.05, effect.duration - life), particleSpeed: 0, particleSize: 0.34, sizeEnd: 0.28, spin: 90,
        flow: chain([['shape', { form: 'ball', size: 0.5, out: 1.1, around: 0, even: 0 }], ['brake', { power: 1.2 }], ['gravity', { g: 0.6 }], ['curl', { power: 1, scale: 0.7 }], ['sheet', { take: 'own', ...sheet }], fade]) }),
  }, effect.duration, 0);
}
