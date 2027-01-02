// «По кругу»: an effect whose end goes into its beginning, so that a fire, a smoke or an aura plays over and over without a jerk. The formulas stay as they
// are: a round is drawn together with what is left of the round before it. Here the layers of such an effect are made of those a person has put.
import { clamp, mostOf } from './effect.mjs';
import { compileFlow } from './flow.mjs';
import { isCloud } from './keys.mjs';
import { particleAt } from './particles.mjs';

const GHOST = '~', LATEST = 1.2;   // a particle lives up to so many times longer than its layer says (particles.mjs)
const planOf = l => (l.flow ? compileFlow(l.flow) : null);
/** A body that is there from the first second to the last and goes nowhere by itself. */
const stands = (l, plan, long) => l.start <= 0.01 && l.end >= long - 0.01 && l.renderMode !== 'trail3d' && (!isCloud(l) || (l.particleLife >= long * 0.99 && !l.particleSpeed && !l.gravity
  && !plan?.throws.length && (plan?.shapes || []).every(n => !n.params.out && !n.params.around) && (plan?.motion || []).every(n => n.type === 'orbit')));
/** Particles come for most of the time: between two rounds they come on. */
const goesOn = (l, plan, long) => isCloud(l) && l.end - l.start >= long * 0.8 && l.emissionDuration >= long * 0.35 && !plan?.waves;

/** The layers an effect is drawn of. Of one that goes round each layer comes as it is in this round and, with ``of``, as it is left from the round before. */
export function looped(effect) {
  if (!effect.loop) return effect.layers;
  const long = effect.duration, made = new Map(), find = id => made.get(id)?.now || null;
  function of(l) {
    if (made.has(l.id)) return made.get(l.id);
    const plan = planOf(l), last = l.end >= long - 0.001, parent = plan?.born && effect.layers.find(x => x.id === plan.born.params.layer), now = { ...l, from: l.start, runs: l.end }, one = { now, more: 1, swap: 0 };
    made.set(l.id, one);   // a ring of parents ends here
    if (parent) {
      const source = of(parent); one.more = source.more;
      now.particleCount = Math.round(clamp(l.particleCount * source.more, 1, mostOf(l))); if (last) now.end = source.now.end + l.emissionDuration + l.particleLife * LATEST;
    } else if (goesOn(l, plan, long)) {
      const count = Math.round(clamp((l.particleCount - 1) * long / l.emissionDuration, 1, mostOf(l))); one.more = count / l.particleCount;
      Object.assign(now, { start: 0, particleCount: count, emissionDuration: long * (count - 1) / count, end: long + l.particleLife * LATEST });
    } else if (stands(l, plan, long)) {
      one.swap = plan?.frames ? 0 : Math.min(long * 0.3, 0.5); now.end = long + one.swap;   // what is drawn by frames goes to another drawing at once, as by hand
      if (isCloud(l)) now.particleLife = Math.max(l.particleLife, long * 1.8);   // it must not melt before the next one has come
    } else if (isCloud(l) && last) now.end = Math.max(l.end, l.start + (plan?.waves ? (plan.waves.params.count - 1) * plan.waves.params.pause : 0) + l.emissionDuration + l.particleLife * LATEST);
    if (now.end > long + 0.001 || stands(l, plan, long)) Object.assign(now, { fadeIn: 0, fadeOut: 0 });
    return one;
  }
  for (const l of effect.layers) of(l);
  const out = [];
  for (const { now, swap } of made.values()) {
    out.push(now);
    if (now.end <= long + 0.001) continue;
    const was = { ...now, id: now.id + GHOST, of: now.id, start: now.start - long, end: now.end - long, from: now.from - long, runs: now.runs - long, late: long };   // ``late``: the winds of the last round go on as they went
    const parent = planOf(now)?.born?.params.layer;
    if (parent && made.get(parent)?.now.end > long + 0.001) was.flow = { ...now.flow, nodes: now.flow.nodes.map(n => (n.type === 'born' ? { ...n, params: { ...n.params, layer: parent + GHOST } } : n)) };
    if (swap) {   // the new one comes under the old one, which then goes
      const thick = now.blend === 'additive' ? 0 : Math.min(0.97, isCloud(now) ? (particleAt(now, 0, long / 2, find).alpha || 0) * now.opacityEnd : now.opacityEnd);
      now.swap = { long: swap, thick, old: false }; was.swap = { long: swap, thick, old: true }; was.z = now.z + 0.5;
    }
    out.push(was);
  }
  return out;
}

/** How much of a standing body is seen while it takes the place of the one of the round before: together they are as thick as one. */
export function swapped({ long, thick, old }, t) {
  const s = clamp(t / long, 0, 1), gone = s * s * (3 - 2 * s), left = 1 - gone;
  return old ? left : left >= 1 ? 0 : (1 - left) / (1 - left * thick);
}
