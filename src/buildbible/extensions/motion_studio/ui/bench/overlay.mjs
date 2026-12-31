// A layer of corrections made by the tool for some bones over a stretch: at every moment the figure is put as the movement
// has it, moved by `act`, and what came of it is written down as keys. The hands (hands.mjs) and the steps (steps.mjs) are
// made so. The layer may be weakened, switched off or taken away as any other. No scene: three.js comes with the figure.
import { newLayer, putKey } from './doc.mjs';
import { sparse } from './weight.mjs';

const CLOSE = 0.4;       // degrees: a key that lies so near to the line between its neighbours is not needed

/** Three numbers of an Euler turn said the way that is nearest to the last one: a turn has two such ways, and between keys
 *  that take different ones the bone would go round. */
export function nearest(v, last) {
  if (!last) return v;
  const wrap = w => w.map((x, k) => x - 360 * Math.round((x - last[k]) / 360)), far = w => w.reduce((s, x, k) => s + Math.abs(x - last[k]), 0);
  const [a, b] = [wrap(v), wrap([v[0] + 180, 180 - v[1], v[2] + 180])];
  return far(b) < far(a) - 1e-6 ? b : a;
}

/** Lay it. `list` — the bones that are moved, `times` — seconds of the movement, `act(k, t)` puts them, `strength(t)` — how
 *  much of it counts, 0 to 1. Returns the layer, the last one of the assembly; when `act` fails nothing is left of it. */
export function overlay({ perf, doc, sources }, name, list, times, act, strength = () => 1) {
  const layer = newLayer(name);
  doc.layers.push(layer);
  try {
    times.forEach((t, k) => {
      layer.on = false; perf.pose(t, doc, sources, false); layer.on = true;  // under it: past its last key it already holds
      const was = list.map(i => perf.bones[i].quaternion.clone()), w = strength(t);
      act(k, t);
      list.forEach((i, m) => perf.bones[i].quaternion.copy(was[m].slerp(perf.bones[i].quaternion, w)));
      const values = list.map(i => perf.offsetNow(i, t, doc, sources, layer));
      list.forEach((i, m) => { const keys = (layer.bones[perf.names[i]] ||= { r: [] }).r; putKey(keys, t, nearest(values[m], keys.at(-1)?.v).map(x => Math.round(x * 100) / 100)); });
    });
  } catch (e) { doc.layers.splice(doc.layers.indexOf(layer), 1); throw e; }
  for (const [name, bone] of Object.entries(layer.bones)) {
    if (bone.r.every(k => k.v.every(x => Math.abs(x) < 0.05))) delete layer.bones[name];
    else bone.r = sparse(bone.r, CLOSE).map(k => ({ ...k, e: 'line' }));
  }
  return layer;
}

/** From 0 to 1, softly at both ends. */
export const soft = x => { const k = Math.min(1, Math.max(0, x)); return k * k * (3 - 2 * k); };
