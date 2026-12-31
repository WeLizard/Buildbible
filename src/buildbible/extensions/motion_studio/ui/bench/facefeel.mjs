// A feeling laid over a stretch of the movement: a layer of corrections of its own (`layer.feel`), so its strength is the
// weight of the layer, it is moved and taken away as one thing, and the clip and the voice under it stay as they are.
// Plain data: no page and no scene here.
import { newLayer } from './doc.mjs';
import { ARKIT, codeOf } from './facelang.mjs';

export const PRESET = 'face-expression', PRESET_FILE = /\.expression\.json$/i;
// what the lips need for the words: a feeling leaves it to the voice and keeps the corners of the mouth
const OF_WORDS = /^(jawOpen|mouth(Close|Funnel|Pucker|LowerDown|UpperUp|Roll|Press|Shrug))/, HALF = /^mouth(Stretch|Smile|Frown)/;

/** The feeling as it lies over speech. */
export const overWords = shapes => Object.fromEntries(Object.entries(shapes).filter(([n]) => !OF_WORDS.test(n)).map(([n, v]) => [n, HALF.test(n) ? v * 0.7 : v]));
/** Does the mouth of a face track speak over the stretch? Then a feeling must not hold it. */
export function speaksIn(face, track, from, to) {
  if (!face || face.on === false || !track || to <= face.at || from >= face.at + face.len) return false;
  const jaw = track.channels.indexOf('jawOpen'), width = track.channels.length, at = t => Math.min(track.n - 1, Math.max(0, Math.round((t - face.at + (face.from || 0)) * track.fps)));
  if (jaw < 0) return false;
  let low = 1, high = 0;
  for (let f = at(from); f <= at(to); f += 1) { const v = track.data[f * width + jaw]; low = Math.min(low, v); high = Math.max(high, v); }
  return high - low > 0.08;
}

/** Keys of the layer: in over `enter`, held, out over `leave`; at an edge of the clip it is there from the first frame.
 *  `named(shape)` → the names of that shape in the model. */
export function layFeel(layer, duration, named) {
  const { at, len, enter = 0.25, leave = 0.35, shapes, words } = layer.feel, end = Math.min(duration, at + len), a = Math.min(enter, (end - at) / 2), b = Math.min(leave, (end - at) / 2);
  layer.shapes = {};
  for (const [name, v] of Object.entries(words ? overWords(shapes) : shapes)) for (const own of named(name)) {
    const keys = [];
    if (at > 1e-3) keys.push({ t: at, v: [0] }, { t: at + a, v: [v] }); else keys.push({ t: 0, v: [v] });
    if (end < duration - 1e-3) keys.push({ t: end - b, v: [v] }, { t: end, v: [0] }); else keys.push({ t: duration, v: [v] });
    layer.shapes[own] = keys;
  }
  return layer;
}
export function newFeel({ id, title, shapes }, at, len, words) { return { ...newLayer(title), feel: { id, at, len, shapes, words } }; }
export const feelsOf = doc => doc.layers.filter(l => l.feel);

/** A face of one's own to use again: what the common shapes are at now. */
export const presetOf = (title, at) => { const shapes = Object.fromEntries(ARKIT.map(n => [n, Math.round((at(n) || 0) * 1000) / 1000]).filter(([, v]) => Math.abs(v) > 0.02)); return { kind: PRESET, title, code: codeOf(n => at(n) || 0), shapes }; };
export const goodPreset = p => (p?.kind === PRESET && p.title && p.shapes && typeof p.shapes === 'object' && Object.values(p.shapes).every(Number.isFinite) ? p : null);
