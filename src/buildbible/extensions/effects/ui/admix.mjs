// What is mixed into an effect: lightning, corruption, fire… A matter does not stand beside the effect: it dyes what is there and lives
// in it, and its own bodies are counted from the size and the forms of this very effect. Data only, no page here.
import { FORMAT } from './format.mjs';
import { chain, compileFlow, dyed, judged, signal } from './flow.mjs';
import { clamp, instances, MOST_SEEN, particles, readLayer, round, topZ } from './effect.mjs';
import { brought, poseAt } from './keys.mjs';
import { pathOf, remove } from './node-kit.mjs';
import { particleAt, swayAt, tilted } from './particles.mjs';
import { SHELLS } from './shapes.mjs';
import { at, BARE, blink, FLAMES, glow, gone, grown, heat, lies, LIT, live, puffed, sheet, sized, SMOKE, stream } from './words.mjs';

const CLOUD = new Set(['burst3d', 'mesh3d']), mark = id => `mix-${id}-`;
const mixed = (name, id = '') => (id ? name.startsWith(mark(id)) : FORMAT.matters.some(one => name.startsWith(mark(one))));
/** The matter a layer was mixed in with, '' — it is the effect's own. */
export const matterOf = id => FORMAT.matters.find(one => id.startsWith(mark(one))) || '';
/** The layers of the effect itself, without what has been mixed in. */
export const ownLayers = effect => effect.layers.filter(l => !mixed(l.id));
/** How strong every matter is in an effect: {storm: 0.8}. */
export const mixtureOf = effect => effect.mixture?.matters || {};

// ---- how large the effect is ----------------------------------------------------------------------------------------------

/** Where a shell stands about the place of its particle, in its own size: [from the axis, from below, to above, how wide at its foot]. */
const REACH = { tube: [0.5, 0, 1], funnel: [0.45, 0, 1, 0.1], dome: [0.5, 0, 0.5], globe: [0.5, -0.5, 0.5, 0.3], ground: [0.5, 0, 0.05], hoop: [0.5, -0.03, 0.03], crescent: [0.5, -0.08, 0.08], helix: [0.5, 0, 1], surge: [0.62, 0, 0.85, 0.5] };
/** The value under which so much of the weight lies. */
function share(list, part) {
  const line = [...list].sort((a, b) => a[0] - b[0]), all = line.reduce((n, [, w]) => n + w, 0);
  let sum = 0;
  for (const [v, w] of line) { sum += w; if (sum >= all * part) return v; }
  return line.at(-1)?.[0] ?? 0;
}
/** A layer as it was before anything was mixed in: what a matter pulls and shakes does not count when its next body is measured. */
function bareOf(l) {
  if (!l.flow?.nodes.some(n => mixed(n.id))) return l;
  const flow = structuredClone(l.flow);
  for (const n of [...flow.nodes]) if (mixed(n.id)) remove(flow, n.id);
  return { ...l, flow };
}
/** The place the body of an effect takes, or of some of its ``layers``: {x, y, r — how wide, h — how high, foot, top, base — how wide at the foot, s — its size in one number, from, to — when it is there,
 *  stands — whether it has the ground under it}. Single sparks that fly far do not count: every thing weighs as much as it covers. */
export function boxOf(effect, layers = judged(ownLayers(effect))) {
  const find = id => effect.layers.find(l => l.id === id) || null, sides = { x: [[], []], y: [[], []], z: [[], []] }, low_ = [], beats = Array.from({ length: 25 }, () => 0);
  for (const l of layers.map(bareOf)) {
    if (!l.visible) continue;
    const many = instances(l), each = Math.max(1, Math.ceil(many / 40)), cloud = CLOUD.has(l.renderMode), shell = l.renderMode === 'mesh3d' && REACH[l.meshShape];
    for (let k = 0; k <= 24; k += 1) {
      const t = effect.duration * k / 24;
      if (t < l.start || t > l.end) continue;
      const way = clamp((t - l.start) / Math.max(0.001, l.end - l.start), 0, 1), pose = poseAt(l, t), sway = cloud && swayAt(l, t), scale = cloud ? (l.scaleStart + (l.scaleEnd - l.scaleStart) * way) * (sway?.deep ?? 1) : pose.scale;
      for (let i = 0; i < (cloud ? many : 1); i += each) {
        const born = cloud && particleAt(l, i, t, find), p = cloud ? (sway && born.alive ? { ...born, ...brought(sway, born) } : born) : { alive: true, x: pose.x, y: pose.y, z: pose.z, alpha: 1, size: l.renderMode === 'orbit3d' ? l.orbitRadius * 2 : l.renderMode === 'surface3d' ? l.surfaceRadius * 2 : 1 };
        if (!p.alive || p.alpha < 0.05) continue;
        const size = p.size * scale, long = size * (1 + (p.always || 0)), [wide, low, high, under = wide] = shell || [0.42, -0.42, 0.42], turned = shell && !compileFlowOf(l)?.face;
        const corners = []; for (const x of [-wide, wide]) for (const y of [low, high]) for (const z of [-wide, wide]) corners.push(turned ? tilted({ x: x * size, y: y * long, z: z * size }, l.tiltX, l.tiltY, l.rotationStart) : { x: x * size, y: y * (shell ? long : size), z: z * size });
        const weight = size * size * Math.min(1, p.alpha * 1.5) * each;
        for (const axis of ['x', 'y', 'z']) { const at = corners.map(c => c[axis] + p[axis]); sides[axis][0].push([Math.min(...at), weight]); sides[axis][1].push([Math.max(...at), weight]); }
        low_.push([Math.min(...corners.map(c => c.y)) + p.y, Math.hypot(p.x, p.z) + under * size, p.x, weight]); beats[k] += weight;
      }
    }
  }
  if (!sides.x[0].length) return { x: 0, y: 0, r: 0.5, h: 1, foot: -0.5, top: 0.5, base: 0.5, s: 0.5, from: 0, to: effect.duration, stands: false, empty: true };
  const [x0, x1, y0, y1, z0, z1] = ['x', 'y', 'z'].flatMap(a => [share(sides[a][0], 0.08), share(sides[a][1], 0.92)]), most = Math.max(...beats), on = beats.map((b, k) => (b > most * 0.2 ? k : -1)).filter(k => k >= 0);
  const r = clamp(Math.max((x1 - x0) / 2, (z1 - z0) / 2), 0.08, 5), h = clamp(y1 - y0, 0.1, 9), from = round(effect.duration * on[0] / 24), to = round(Math.min(effect.duration, effect.duration * (on.at(-1) + 1) / 24));
  return { x: round((x0 + x1) / 2), y: round((y0 + y1) / 2), r: round(r), h: round(h), foot: round(y0), top: round(y1), base: round(clamp(share(low_.filter(([y]) => y < y0 + h * 0.3).map(([, far, , w]) => [far, w]), 0.75) || r, 0.08, 5)), s: round(clamp((r * 2 + h) / 4, 0.08, 4)), from, to, stands: y0 < 0.35 && y0 > -0.6, left: round(x0), right: round(x1), low: round(y0), high: round(y1) };
}
const compileFlowOf = l => (l.flow ? compileFlow(l.flow) : null);

// ---- the words all the matters are made of ---------------------------------------------------------------------------------

/** Somewhere in the body of the effect, whatever its proportions; ``wide`` — nearer to the middle or beyond its edge. */
const within = (b, wide = 1, out = 0, around = 0) => (b.h > b.r * 2.2
  ? [['shape', { form: 'helix', size: round(b.h * 0.46), out: 0, around, even: 0 }], ['shape', { form: 'sphere', size: round(clamp((b.r - b.h * 0.16) * wide, 0.02, 6)), out, around: 0, even: 0 }]]
  : [['shape', { form: wide > 1 ? 'sphere' : 'ball', size: round(clamp(Math.max(b.r, b.h / 2) * wide, 0.02, 6)), out, around, even: 0 }]]);
/** On the ground round the foot of it. */
const foot = (b, wide = 1, out = 0, form = 'ring') => ['shape', { form, size: round(clamp(b.base * wide, 0.05, 6)), out, around: 0, even: 0 }];
/** So many a second, as long as the effect is there. */
const rain = (b, each, life) => { const long = Math.max(0.1, b.to - b.from); return { particleCount: clamp(Math.round(each * long * b.power), 2, 500), particleLife: round(clamp(life, 0.05, 5)), emissionDuration: round(clamp(long - life * 0.7, 0, 5)) }; };
/** One or several that stay from the beginning to the end. */
const stays = (b, count = 1) => ({ particleCount: count, particleLife: round(clamp((b.to - b.from) / 0.8, 0.05, 5)), emissionDuration: 0 });

/** Bodies of the matter: the largest shells of the effect once more, a hair larger, with what flows over them. Where there are none, nothing. */
function over(effect, most, steps) {
  const shells = ownLayers(effect).filter(l => l.visible && l.renderMode === 'mesh3d' && SHELLS.has(l.meshShape) && !['ground', 'hoop'].includes(l.meshShape) && l.particleCount <= 16 && !compileFlowOf(l)?.paint.some(n => n.params.relief));
  const big = l => Math.max(l.particleSize * l.scaleStart, l.sizeEnd * l.scaleEnd) * l.particleCount ** 0.3;
  return shells.sort((a, b) => big(b) - big(a)).slice(0, most).map(({ kit, ...own }) => {
    const l = bareOf(own);
    const flow = structuredClone(l.flow || chain([])), drive = pathOf(flow).find(n => n.type === 'stream')?.drive || 'one', keep = new Set(['opacity', 'shape', 'waves', 'born', 'wind', 'gravity', 'curl', 'turbulence', 'vortex', 'orbit', 'attract', 'brake', 'floor', 'block', 'size', 'pop', 'stretch', 'flat', 'face']);
    for (const n of pathOf(flow)) if (!keep.has(n.type)) remove(flow, n.id);
    const led = new Set([drive, ...flow.nodes.map(n => n.drive)]); for (const n of [...flow.nodes].reverse()) if (signal(n.type) && !led.has(n.id)) flow.nodes = flow.nodes.filter(one => one !== n);
    let name = 'over'; while (flow.nodes.some(n => n.id.startsWith(name))) name += '-';
    const more = chain(steps, name); more.nodes.forEach(n => { if (n.from === 'source') n.from = flow.output; if (n.type === 'stream') n.drive = drive; });   // it comes and goes as the body does
    return { ...structuredClone(l), blend: 'additive', tint: '#ffffff', scaleStart: round(l.scaleStart * 1.02), scaleEnd: round(l.scaleEnd * 1.02), flow: { version: 1, nodes: [...flow.nodes, ...more.nodes], output: more.output } };
  });
}
const dye = (a, b, c, d, power, shine = 0.3, lift = 0) => ({ a, b, c, d, power, shine, lift });

// ---- the matters -------------------------------------------------------------------------------------------------------------

/** Each: its name, its sign, what it does, how it dyes what is there (``shy`` — with so much of it beside another matter), how it shines from inside, nodes for the particles of the effect and its own bodies.
 *  ``b`` — the box of the effect with ``power`` (0…1) in it. The order is that of FORMAT.matters: the last one colours over the others. */
export const MATTERS = {
  void: { title: 'Чёрная дыра', sign: 'globe', about: 'Темнит и тянет всё внутрь', dye: dye('#020104', '#170b2b', '#4c2c86', '#ffcf9a', 0.85, 0.2),
    pull: b => ['attract', { x: b.x, y: b.y, z: 0, power: round(2.6 * b.power), near: round(clamp(b.s * 0.3, 0, 4)) }],
    layers: (b0, effect) => { const heavy = ownLayers(effect).some(l => compileFlowOf(l)?.paint.some(n => n.params.relief)), b = heavy ? { ...b0, y: round(b0.top + b0.s * 0.35) } : b0; return [   // among solid clubs of smoke it would not be seen: it hangs over them
      ['Чёрное сердце', { ...at(b.x, b.y), ...stays(b), renderMode: 'mesh3d', meshShape: 'globe', ...sized(b.s * 0.62), blend: 'normal', tint: '#000000', lie: 30 }, ['stream', { kind: 'billows', scale: 1, flow: 0, swirl: 0, cut: 0, soft: 0.02, fade: 0, rim: 0, relief: 0 }], ['tinge', { a: '#000000', b: '#000000', c: '#000000', d: '#000000', power: 1 }], ...grown, live(1, 0.06)],
      ['Горячий край', { ...at(b.x, b.y), ...stays(b), renderMode: 'mesh3d', meshShape: 'globe', ...sized(b.s * 0.72) }, stream('streaks', 2, 0, 1, { soft: 0.05, fade: 0, rim: 1.8 }), heat('void', 0.2), glow(1), ...grown, live(1, 0.06)],
      ...[['Диск', 2.5, 4, 0.4, 420], ['Горячий диск', 1.5, 6, 0.48, 760]].map(([name, wide, scale, cut, spin]) => [name, { ...at(b.x, b.y), ...stays(b), renderMode: 'mesh3d', meshShape: 'ground', ...sized(b.s * wide), tiltX: 12, spin }, stream('streaks', scale, -1.2, cut, { swirl: 2, soft: 0.3, fade: 0.3 }), heat('void', 0.05), glow(0.7), ...grown, live(1, 0.1)]),
      ['Всё тянет внутрь', { ...at(b.x, b.y), ...rain(b, 90, 1.1), ...sized(b.s * 0.035, b.s * 0.012), tint: '#ffb878', ...lies }, ['shape', { form: 'disc', size: round(clamp(b.s * 1.9, 0.1, 6)), out: 0, around: 1, even: 0 }], ['orbit', { axis: 'y', speed: 3, pull: 6, lift: 0 }], ['attract', { x: b.x, y: b.y, z: 0, power: round(3 * b.s), near: round(b.s * 0.3) }], ['stretch', { amount: 0.3, most: 9, always: 0.3 }], glow(1.2), live()],
    ]; } },
  scourge: { title: 'Скверна', sign: 'skull', about: 'Фиолетовое тело, клочья тьмы', dye: dye('#12031f', '#56149a', '#ae36f2', '#f3b8ff', 0.94, 0.7, 0.04),
    layers: (b, effect) => [
      ...over(effect, 2, [stream('veins', 2.4, 1, 0.36, { soft: 0.32, swirl: 0.8 }), heat('scourge', 0), glow(0.5), live(0.9)]).map(l => ['Жилы скверны', l]),
      ['Клочья тьмы', { ...at(b.x, b.y), ...rain(b, 16, 1.3), ...SMOKE, ...sized(b.s * 0.2, b.s * 0.62), tint: '#5b2590', spin: 90 }, ...within(b, 1.05), ['orbit', { axis: 'y', speed: round(2.4 * b.s), pull: round(6 * b.s), lift: round(b.h * 0.25) }], sheet(), puffed(0.85, 0)],
      ['Тёмные огоньки', { ...at(b.x, b.y), ...rain(b, 60, 1.2), ...sized(b.s * 0.045, b.s * 0.015), tint: '#d873ff' }, ...within(b, 1.1, 0.2), ['wind', { x: 0, y: round(b.s * 0.7), z: 0 }], ['curl', { power: round(2.4 * b.s), scale: 1.2, flow: 0.6 }], glow(1.4), blink(1, 12, 0.7)],
      ...(b.stands ? [
        ['Трещины в земле', { ...at(b.x, b.foot + 0.02), ...stays(b), burstShape: 'crack', ...sized(b.base * 2.2, b.base * 3.4), tint: '#8a26e0' }, ['flat', { x: -90, y: 0 }], glow(0.4), live(0.7, 0.2)],
        ['Дым скверны', { ...at(b.x, b.foot + b.s * 0.12), ...rain(b, 12, 1.4), ...SMOKE, ...sized(b.s * 0.35, b.s * 0.95), tint: '#8a3cc4', spin: 20, ...lies }, foot(b, 0.9, 0.35), ['wind', { x: 0, y: 0.12, z: 0 }], sheet(), puffed(0.85, 0)],
      ] : []),
    ] },
  fire: { title: 'Огонь', sign: 'flame', about: 'Языки по телу, угли, дым', dye: dye('#180402', '#8f1f05', '#ff8a1c', '#ffeab0', 0.85, 0.5), flare: { color: '#ff8a2e', power: 1.4, rate: 4, size: 1.2 },
    layers: (b, effect) => [
      ...over(effect, 2, [stream('tongues', 3, 2.2, 0.42, { soft: 0.16, fade: 0.3 }), heat('fire', 0.05), glow(0.8), live()]).map(l => ['Языки по телу', l]),
      ['Языки пламени', { ...at(b.x, b.foot + b.s * 0.22), ...rain(b, 11, 0.75), ...FLAMES, ...sized(b.s * 0.8, b.s * 0.95), ...lies }, foot(b, 0.75, 0, 'disc'), ['wind', { x: 0, y: round(b.s * 0.5), z: 0 }], sheet('loop', 1.1), glow(1), puffed(0.95, 0)],
      ['Угольки', { ...at(b.x, b.y), ...rain(b, 75, 1.2), ...sized(b.s * 0.04, b.s * 0.014), tint: '#ff9a3c' }, ...within(b, 1, 0.3), ['wind', { x: 0, y: round(b.s * 1.1), z: 0 }], ['curl', { power: round(2.6 * b.s), scale: 1.3, flow: 0.8 }], ['stretch', { amount: 0.25, most: 5, always: 0 }], glow(1.5), blink(1, 12, 0.7)],
      ['Дым над огнём', { ...at(b.x, b.top - b.s * 0.15), ...rain(b, 7, 1.5), ...SMOKE, ...sized(b.s * 0.5, b.s * 1.25), tint: '#5c504a', spin: 20, ...lies }, foot(b, 0.45, 0.1, 'disc'), ['wind', { x: 0, y: round(b.s * 0.7), z: 0 }], sheet(), puffed(0.65, 0)],
    ] },
  ice: { title: 'Лёд', sign: 'snow', about: 'Иней, кристаллы, снег', dye: dye('#08203f', '#2b6cb5', '#9bdbff', '#ffffff', 0.85, 0.35),
    layers: (b, effect) => [
      ...over(effect, 2, [stream('veins', 5, 0.15, 0.36, { soft: 0.25, swirl: 0 }), heat('ice', 0.15), glow(0.5), live(0.8)]).map(l => ['Иней', l]),
      ...(b.stands ? [['Кристаллы', { ...at(b.x, b.foot + b.s * 0.2), ...stays(b, Math.round(6 + 12 * b.power)), emissionDuration: round(Math.min(0.25, (b.to - b.from) * 0.2)), burstShape: 'crystal', ...sized(b.s * 0.46), blend: 'normal', tint: '#9fdcff', ...lies }, ['shape', { form: 'ring', size: round(clamp(b.base * 1.1, 0.05, 6)), out: 0, around: 0, even: 0.7 }], ['face', { by: 'out', how: 'tip', rise: 0.62, roll: 0 }], ['pop', { power: 0.7, speed: 4 }], glow(0.25), live(1, 0.06)]] : []),
      ['Снег', { ...at(b.x, b.y), ...rain(b, 30, 1.5), burstShape: 'snow', ...sized(b.s * 0.055, b.s * 0.045), tint: '#dff4ff', spin: 60 }, ...within(b, 1.25), ['gravity', { g: round(0.5 * b.s) }], ['curl', { power: round(1.3 * b.s), scale: 0.9, flow: 0.4 }], glow(0.4), live(0.9)],
      ['Блёстки', { ...at(b.x, b.y), ...rain(b, 16, 0.5), burstShape: 'glint', ...sized(b.s * 0.16), tint: '#ffffff' }, ...within(b, 1.05), glow(1.2), blink(1, 9, 0.8)],
      ['Морозный пар', { ...at(b.x, b.foot + b.s * 0.1), ...rain(b, 10, 1.4), ...SMOKE, ...sized(b.s * 0.4, b.s), tint: '#d5ecfa', spin: 16, ...lies }, foot(b, 0.8, 0.45), sheet(), puffed(0.55, 0)],
    ] },
  poison: { title: 'Яд', sign: 'flask', about: 'Зеленеет, пузырится, капает', dye: dye('#061208', '#1d6a26', '#7be83e', '#f0ffc4', 0.88, 0.35),
    layers: (b, effect) => [
      ...over(effect, 2, [stream('streaks', 2.6, -1, 0.46, { soft: 0.14, swirl: 0.1 }), heat('poison', 0.06), glow(0.6), live(0.9)]).map(l => ['Потёки', l]),
      ['Пузыри', { ...at(b.x, b.y), ...rain(b, 18, 1.1), burstShape: 'bubble', ...sized(b.s * 0.1, b.s * 0.2), blend: 'normal', tint: '#b9ff6e' }, ...within(b, 1), ['wind', { x: 0, y: round(b.s * 0.55), z: 0 }], ['curl', { power: round(b.s), scale: 1, flow: 0.4 }], ['pop', { power: 0.5, speed: 3 }], glow(0.3), live(1, 0.05)],
      ['Капли', { ...at(b.x, b.y), ...rain(b, 26, 0.9), renderMode: 'mesh3d', meshShape: 'droplet', ...sized(b.s * 0.06, b.s * 0.05), blend: 'normal', tint: '#7fe03c' }, ...within(b, 1), ['gravity', { g: round(4 * Math.sqrt(b.s)) }], ['stretch', { amount: 0.35, most: 3.5, always: 0.3 }], ['floor', { level: round(b.foot), bounce: 0.1, friction: 0.8 }], glow(0.5), live(1, 0.05)],
      ['Ядовитая муть', { ...at(b.x, b.foot + b.s * 0.1), ...rain(b, 11, 1.5), ...SMOKE, ...sized(b.s * 0.45, b.s * 1.1), tint: '#6fae3c', spin: 16, ...lies }, foot(b, 0.8, 0.4), sheet(), puffed(0.6, 0)],
    ] },
  water: { title: 'Вода', sign: 'drop', about: 'Струи, брызги, круги', dye: dye('#032833', '#0e7288', '#5fd3dc', '#f4ffff', 0.85, 0.3),
    layers: (b, effect) => [
      ...over(effect, 2, [stream('streaks', 3.2, 2, 0.5, { soft: 0.12, swirl: 0.6 }), heat('water', 0.1), glow(0.25), live(0.9)]).map(l => ['Струи', l]),
      ['Брызги', { ...at(b.x, b.y), ...rain(b, 110, 0.8), renderMode: 'mesh3d', meshShape: 'droplet', ...sized(b.s * 0.034, b.s * 0.02), blend: 'normal', tint: '#a8ecf2' }, ...within(b, 1, round(1.6 * b.s)), ['gravity', { g: round(5 * Math.sqrt(b.s)) }], ['stretch', { amount: 0.3, most: 4, always: 0 }], glow(0.5), live(1, 0.05)],
      ['Водяная пыль', { ...at(b.x, b.foot + b.s * 0.15), ...rain(b, 12, 1.1), ...SMOKE, ...sized(b.s * 0.4, b.s), tint: '#dff6fa', spin: 16, ...lies }, foot(b, 0.85, 0.6), ['wind', { x: 0, y: 0.2, z: 0 }], sheet(), puffed(0.55, 0)],
      ...(b.stands ? [['Круги по земле', { ...at(b.x, b.foot + 0.02), ...rain(b, 2.6, 0.9), renderMode: 'mesh3d', meshShape: 'hoop', ...sized(b.base * 1.1, b.base * 3.6), tint: '#9fe6ee' }, stream('streaks', 4, 0.3, 0.3, { soft: 0.5, fade: 0 }), glow(0.2), gone(0.75)]] : []),
    ] },
  light: { title: 'Свет', sign: 'sun', about: 'Золото, лучи, обручи', dye: dye('#4a2605', '#c5801a', '#ffd873', '#fffdf0', 0.8, 0.6),
    layers: (b, effect) => [
      ...over(effect, 2, [stream('streaks', 4, 1.2, 0.56, { soft: 0.2 }), heat('light', 0.1), glow(0.8), live(0.8)]).map(l => ['Золотые нити', l]),
      ['Лучи', { ...at(b.x, b.foot + b.h * 0.62), ...rain(b, 14, 1), burstShape: 'spark', ...sized(b.s * 0.09, b.s * 0.05), tint: '#ffdf8f', ...lies }, foot(b, 1, 0, 'disc'), ['face', { by: 'top', how: 'tip', rise: 1, roll: 0 }], ['stretch', { amount: 0, most: 40, always: round(clamp(b.h * 1.3 / (b.s * 0.09), 2, 38)) }], glow(0.8), live(0.7, 0.3)],
      ...[0, 1].map(i => [i ? 'Нижний обруч' : 'Верхний обруч', { ...at(b.x, i ? b.foot + b.h * 0.12 : b.top - b.h * 0.06), ...stays(b), renderMode: 'mesh3d', meshShape: 'hoop', ...sized(i ? b.base * 2.6 : b.r * 1.9), spin: i ? -90 : 120, tiltX: i ? 6 : -8 }, stream('streaks', 3.4, 1.4, 0.5, { soft: 0.3, fade: 0 }), heat('light', -0.05), glow(0.4), ...grown, live(0.9)]),
      ['Искры вверх', { ...at(b.x, b.y), ...rain(b, 60, 1.3), ...sized(b.s * 0.04, b.s * 0.015), tint: '#ffe39a' }, ...within(b, 1.1), ['wind', { x: 0, y: round(b.s * 0.9), z: 0 }], ['curl', { power: round(1.2 * b.s), scale: 1, flow: 0.5 }], glow(1.5), blink(1, 10, 0.6)],
      ['Блики', { ...at(b.x, b.y), ...rain(b, 12, 0.5), burstShape: 'glint', ...sized(b.s * 0.22), tint: '#fff2c9' }, ...within(b, 1), glow(1.2), blink(1, 9, 0.7)],
    ] },
  storm: { title: 'Молния', sign: 'bolt', shy: 0.2, about: 'Удары наружу, проблески внутри', dye: dye('#090d1c', '#2a3c63', '#8aa6dc', '#ffffff', 0.5, 0.25), flare: { color: '#b9d2ff', power: 6, rate: 7, size: 1.3 },
    layers: (b, effect) => [
      ...over(effect, 1, [stream('veins', 3.4, 2, 0.46, { soft: 0.3, swirl: 0.8, fade: 0.15 }), heat('storm', 0.05), glow(0.6), blink(1, 9, 0.85)]).map(l => ['Разряды по стенкам', l]),
      ['Удары наружу', { ...at(b.x, b.y), ...rain(b, 10, 0.2), ...sized(0.03), tint: '#6f9cff' }, ...within(b, 1.9), ['bolt', { to: 'axis', x: 0, y: round(b.h * 0.18), z: 0, jag: 0.5, forks: 3, width: round(clamp(0.021 * Math.sqrt(b.s), 0.006, 0.4)), rate: 16 }], glow(1), blink(1, 26, 0.7)],
      ...(b.stands && b.h > b.s * 0.5 ? [
        ['Удары в землю', { ...at(b.x, b.foot + 0.02), ...rain(b, 5, 0.26), ...sized(0.03), tint: '#7fa8ff', seed: 11, ...lies }, foot(b, 1.9), ['bolt', { to: 'axis', x: 0, y: round(b.h * 0.55), z: 0, jag: 0.42, forks: 4, width: round(clamp(0.03 * Math.sqrt(b.s), 0.008, 0.5)), rate: 14 }], glow(1.2), blink(1, 24, 0.6)],
        ['Вспышки у земли', { ...at(b.x, b.foot + 0.02), ...rain(b, 5, 0.26), burstShape: 'star', ...sized(b.s * 0.5, b.s * 0.3), tint: '#c9dcff', seed: 11, ...lies }, foot(b, 1.9), glow(0.7), blink(1, 24, 0.6)],
      ] : []),
      ['Разряды внутри', { ...at(b.x, b.y), ...rain(b, 26, 0.22), ...sized(0.03), tint: '#b9d0ff' }, ...within(b, 0.9), ['bolt', { to: 'near', x: 0, y: 0, z: 0, jag: 0.5, forks: 2, width: round(clamp(0.013 * Math.sqrt(b.s), 0.005, 0.3)), rate: 22 }], glow(0.8), blink(1, 28, 0.9)],
      ['Искры', { ...at(b.x, b.y), ...rain(b, 70, 0.7), burstShape: 'spark', ...sized(b.s * 0.035, b.s * 0.014), tint: '#a9c8ff' }, ...within(b, 1, round(2.4 * b.s)), ['gravity', { g: round(3.5 * Math.sqrt(b.s)) }], ['brake', { power: 1 }], ['stretch', { amount: 0.4, most: 9, always: 0.2 }], glow(1.3), gone()],
    ] },
  glitch: { title: 'Помехи', sign: 'grid', about: 'Рывки, цветные клетки', dye: dye('#07061c', '#1f3cff', '#26e6ff', '#ff8af4', 0.7, 0.4),
    pull: () => ['frames', { rate: 11 }],
    layers: (b, effect) => [
      ...over(effect, 2, [stream('hexes', 2.4, 1, 0.3, { soft: 0.2, swirl: 0 }), heat('glitch', 0), glow(0.7), blink(1, 30, 1)]).map(l => ['Сетка', l]),
      ['Клетки', { ...at(b.x, b.y), ...rain(b, 20, 0.35), burstShape: 'pixel', ...sized(b.s * 0.4, b.s * 0.3), tint: '#2fe4ff' }, ...within(b, 1.05), ['frames', { rate: 12 }], glow(0.8), blink(1, 30, 0.8)],
      ['Полосы', { ...at(b.x, b.y), ...rain(b, 14, 0.16), burstShape: 'spark', ...sized(b.s * 0.05), tint: '#ff5cf0' }, ...within(b, 1), ['flat', { x: 0, y: 0 }], ['face', { by: 'out', how: 'tip', rise: 0, roll: 0 }], ['stretch', { amount: 0, most: 40, always: 12 }], ['frames', { rate: 14 }], glow(0.9), blink(1, 30, 0.9)],
    ] },
};

// ---- mixing in and taking out ------------------------------------------------------------------------------------------------

const hexOf = c => `#${c.map(v => Math.round(clamp(v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055, 0, 1) * 255).toString(16).padStart(2, '0')).join('')}`;
const lightOf = hex => [1, 3, 5].map(i => { const v = parseInt(hex.slice(i, i + 2), 16) / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
/** The tint of a layer that has no nodes (a picture, a trail, a stain, a sign): its colour is multiplied with the picture, so white is taken a step darker. */
const tintOf = (hex, matters) => hexOf(matters.reduce((c, [id, power]) => { const { dye: d, shy = 1 } = MATTERS[id]; return dyed(c, { power: d.power * power * (matters.length > 1 ? shy : 1), lift: -0.16, shine: 0 }, ['a', 'b', 'c', 'd'].map(k => lightOf(d[k]))); }, lightOf(hex)));

/** What is mixed into the effect is told anew: ``power`` from 0 (taken out) to 1. Other matters and the layers of the person stay as they are. */
export function admix(effect, id, power) {
  if (!Object.hasOwn(MATTERS, id)) throw new Error(`Незнакомая примесь: ${id}`);
  const was = effect.mixture || { matters: {}, tints: {} }, said = { ...was.matters }, tints = {};
  delete said[id]; if (power > 0) said[id] = round(clamp(power, 0.05, 1), 2);
  const matters = FORMAT.matters.filter(one => said[one]).map(one => [one, said[one]]);
  effect.layers = effect.layers.filter(l => !mixed(l.id, id));
  const box = boxOf(effect);   // before anything of it is dyed or pulled
  for (const l of effect.layers) {
    if (mixed(l.id)) continue;
    if (CLOUD.has(l.renderMode)) { dress(l, matters, { ...box }); continue; }
    soak(l, matters, was.tints, tints);
  }
  if (said[id]) effect.layers.push(...bodies(effect, id, said[id], box));
  const { lit = false } = was, glowing = effect.stage?.light;   // what is mixed in shines: without the light of the camera it would be flat
  if (matters.length) {
    if (!glowing) effect.stage = { ...effect.stage, light: { ...LIT } };
    effect.mixture = { matters: said, tints, ...(lit || !glowing ? { lit: true } : {}) };
  } else { if (lit && glowing && glowing.power === LIT.power && glowing.reach === LIT.reach) delete effect.stage.light; delete effect.mixture; }
  return effect;
}
/** The tint of a layer without particles, dyed; ``tints`` hears what it was before, to give it back one day. */
function soak(l, matters, known, tints) {
  const [own, ours] = known?.[l.id] || [l.tint, l.tint], plain = l.tint === ours ? own : l.tint;   // the person may have given it another colour since
  if (matters.length) { l.tint = tintOf(plain, matters); tints[l.id] = [plain, l.tint]; } else l.tint = plain;
}
/** The bodies of one matter for an effect of this size. */
function bodies(effect, id, power, box) {
  const left = FORMAT.limits.instances - particles(effect), made = MATTERS[id].layers({ ...box, power }, effect).map(([name, values, ...steps], i) => bodyOf(effect, id, name, values, steps, i, box)), sum = made.reduce((n, l) => n + instances(l), 0);
  if (left < made.length) throw new Error(`В эффекте уже почти ${MOST_SEEN} частиц — примеси не поместятся`);
  if (sum > left) for (const l of made) l.particleCount = Math.max(1, Math.floor(l.particleCount * left / sum));
  return made;
}

// ---- what is mixed in goes after the effect ----------------------------------------------------------------------------------------

/** The bodies of all the matters, each under a name that stays when another is no more: «Скверна: дым» and how many of them stood before it. */
function grownOn(effect) {
  const own = { ...effect, layers: ownLayers(effect) }, box = boxOf(own), many = new Map();
  for (const [id, power] of Object.entries(mixtureOf(effect))) own.layers = [...own.layers, ...bodies(own, id, power, box)];
  return { box, made: own.layers.filter(l => mixed(l.id)).map(l => { const n = many.get(l.name) || 0; many.set(l.name, n + 1); return [`${l.name}#${n}`, l]; }) };
}
const alike = (a, b) => a === b || (Boolean(a) && Boolean(b) && typeof a === 'object' && typeof b === 'object' && Object.keys(a).length === Object.keys(b).length && Object.keys(a).every(k => alike(a[k], b[k])));
const shapeOf = ({ z, visible, name, ...rest }) => rest;
/** What the person has done by hand with what was mixed in: taken away, hidden, moved in the list, made otherwise. */
function byHand(was) {
  const { box, made } = grownOn(was), there = new Map(was.layers.map(l => [l.id, l]));
  return { box, hands: new Map(made.map(([key, l]) => { const own = there.get(l.id); return [key, !own ? null : { own: alike(shapeOf(own), shapeOf(l)) ? null : own, z: own.z, visible: own.visible, name: own.name }]; })) };
}
const hands = new WeakMap();
/** The effect has changed since it was ``was``: what is mixed into it is counted from its new size and place, and what has come is dyed. What the person
 *  has changed by hand stays as they left it and only goes along. */
export function remix(effect, was) {
  const matters = FORMAT.matters.filter(one => mixtureOf(effect)[one]).map(one => [one, mixtureOf(effect)[one]]), own = ownLayers(effect);
  if (!matters.length || alike(own, ownLayers(was))) return;
  if (!hands.has(was)) hands.set(was, byHand(was));
  const { box: before, hands: said } = hands.get(was), known = new Set(was.layers.map(l => l.id)), { tints } = effect.mixture;
  const clean = boxOf(effect);
  for (const l of own) if (!known.has(l.id)) { if (CLOUD.has(l.renderMode)) dress(l, matters, { ...clean }); else soak(l, matters, tints, tints); }
  let grown; try { grown = grownOn(effect); } catch { return; }   // no room for it: it stays as it was
  const { box, made } = grown, dx = round(box.x - before.x), dy = round(box.foot - before.foot);
  effect.layers = [...own, ...made.flatMap(([key, l]) => {
    const hand = said.get(key);
    if (hand === undefined) return [l];
    if (!hand) return [];
    const { own: kept, ...rest } = hand;
    if (!kept) return [{ ...l, ...rest }];
    const one = structuredClone(kept); one.xStart = round(one.xStart + dx); one.xEnd = round(one.xEnd + dx); one.yStart = round(one.yStart + dy); one.yEnd = round(one.yEnd + dy);
    return [{ ...one, id: l.id, start: Math.min(one.start, effect.duration - 0.05), end: Math.min(one.end, effect.duration) }];
  })];
}
function bodyOf(effect, id, name, { lie = 0, ...values }, steps, i, box) {
  const { title } = MATTERS[id], end = Math.min(effect.duration, Math.max(box.from + 0.05, box.to));
  return readLayer({ ...BARE, start: box.from, end, seed: 17 + i * 29, ...values,
    id: `${mark(id)}${i + 1}`, name: `${title}: ${name.toLowerCase()}`, z: values.flow ? values.z : topZ(effect) + i + lie, asset: values.renderMode === 'mesh3d' ? '' : values.asset || '', flow: values.flow || chain(steps) }, effect.duration, 0);
}
/** The nodes of the matters stand last in the graph of a layer, in the order of the matters. */
function dress(l, matters, box) {
  const had = Boolean(l.flow), flow = l.flow ? structuredClone(l.flow) : chain([]);
  for (const n of [...flow.nodes]) if (mixed(n.id)) remove(flow, n.id);
  for (const [id, power] of matters) {
    const { dye: colours, flare, pull, shy = 1 } = MATTERS[id], steps = [...(pull && !(l.renderMode === 'mesh3d' && SHELLS.has(l.meshShape) && id === 'void') ? [pull({ ...box, power })] : []), ['tinge', { ...colours, power: round(colours.power * power * (matters.length > 1 ? shy : 1)) }], ...(flare ? [['flare', { ...flare, power: round(flare.power * power) }]] : [])];
    if (flow.nodes.length + steps.length > FORMAT.flow.limit) continue;
    const more = chain(steps, mark(id));
    for (const n of more.nodes) if (n.from === 'source') n.from = flow.output;
    flow.nodes.push(...more.nodes); flow.output = more.output;
  }
  if (flow.nodes.length || had && l.flow.nodes.some(n => !mixed(n.id))) l.flow = flow; else delete l.flow;
}
