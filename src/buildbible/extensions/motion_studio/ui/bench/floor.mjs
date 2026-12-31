// The floor under a movement: how it goes there, how far the figure has gone over it, and how far a foot that stands leaves
// the mark it has made on it. A person sees the two part and turns the speed of the floor until they go together: that is
// the speed of the clip. The figure itself is never moved to show it, only the floor is. No scene and no page here.
import { newLayer } from './doc.mjs';
import { inspect, lengthOf, pinFeet, rateOf } from './take.mjs';
import { FASTEST, outTime, paceAt, setWhole, SLOWEST } from './tempo.mjs';
import { sparse } from './weight.mjs';

export const HOLDS = 0.02;  // a foot that stands may leave its mark so far, shares of the height: the check asks the same (performer.mjs)
const SLIPS = 0.03;         // shares of the height a second: what a standing foot does faster is a slip (performer.mjs)
const TRAVELS = 0.15;       // shares of the height a second: what goes slower stays in place (ground.mjs)
const STANDS = 0.05;        // the same of a piece cut out of such a clip: slower than this he stands there
const SWAY = 0.5;           // seconds to each side the hips are looked at to tell the way of the figure from its sway
export const MOST = 12;     // metres a second: nobody runs faster

/** The way of the hips without their sway, by frame. A cycle goes on where it ends; a single movement keeps its ends. */
function wayOf(route, half, cyclic) {
  const n = route.length, turn = n - 1, over = [0, 1].map(c => route[turn][c] - route[0][c]), at = (f, c) => (f < 0 ? route[f + turn][c] - over[c] : f > turn ? route[f - turn][c] + over[c] : route[f][c]);
  const calm = route.map((_, f) => {
    const k = cyclic ? Math.min(half, turn) : Math.min(half, f, turn - f), sum = [0, 0];
    for (let i = f - k; i <= f + k; i += 1) for (const c of [0, 1]) sum[c] += at(i, c);
    return sum.map(v => v / (2 * k + 1));
  });
  return { list: calm.map(p => [p[0] - calm[0][0], p[1] - calm[0][1]]), start: calm[0] };
}

/** How the floor goes at every frame by the stands of the feet: as under the foot that stands, between two stands from the one to the other. */
function byStands(it, n) {
  const sum = Array.from({ length: n }, () => [0, 0, 0]), turn = n - 1;
  for (const g of it.grounds) for (let f = g.a; f <= g.b; f += 1) { const s = sum[f > turn ? f - turn : f]; s[0] += g.goes[0]; s[1] += g.goes[2]; s[2] += 1; }
  const known = sum.map(([x, z, k]) => (k ? [x / k, z / k] : null)), loop = it.perf.cyclic;
  if (!known.some(Boolean)) return known.map(() => [it.floor[0], it.floor[2]]);
  const next = (f, step) => { for (let k = 0; k < n; k += 1) { const i = f + k * step, at = loop ? ((i % turn) + turn) % turn : i; if (at < 0 || at >= n) return null; if (known[at]) return { v: known[at], far: k }; } return null; };
  return known.map((v, f) => {
    if (v) return v;
    const a = next(f, -1), b = next(f, 1);
    if (!a || !b) return (a || b).v;
    const k = a.far / (a.far + b.far);
    return a.v.map((x, c) => x + (b.v[c] - x) * k);
  });
}

/**
 * The floor under the assembly while [from, to] of it is played. `it` — an assembly that is looked over (`inspect`), `speed` —
 * how fast the clip that goes out is meant to go, metres a second; 0 — as it goes now.
 * @returns {
 *   stays — the clip plays in place, `floor(t)` — how far the floor went under it since `from`, [x, z];
 *   lead(t) — the way of the figure in the scene without its sway, way(t) — its way over the floor: both since `from`;
 *   place(t) — where the figure is in the scene, without its sway, [x, z];
 *   gone(t) — metres it has gone over the floor, lap — metres in one round, round — the same as [x, z], ahead — where it goes, [x, z];
 *   speed — metres a second of the clip that goes out, whatever part of it is played, tells — what the feet themselves say, 0 when they say nothing;
 *   slips — [{ limb, from, to, by: metres a foot leaves its mark, sole: [x, z of the ankle, x, z of the toe] as it steps on the
 *   floor }], worst — the biggest of them, limit — how much is let pass }
 */
export function floorUnder(it, { from = 0, to = lengthOf(it), speed = 0 } = {}) {
  const { perf, doc, route } = it, n = route?.length || 0, long = lengthOf(it), fps = rateOf(it), clip = doc.range || [0, long], h = perf.height, front = perf.front;
  if (n < 2) return null;
  const turn = n - 1, end = [route[turn][0] - route[0][0], route[turn][1] - route[0][1]], stays = !wayLayer(doc) && Math.hypot(...end) / long < TRAVELS * h;  // one that was told to travel slowly travels
  const { list: lead, start } = wayOf(route, Math.round(SWAY * fps), perf.cyclic), rate = f => paceAt(doc, Math.min(long, f / fps), clip);
  const goes = Math.hypot(it.floor?.[0] || 0, it.floor?.[2] || 0), length = p => Math.hypot(...p), seconds = Math.max(1e-3, outTime({ tempo: doc.tempo }, ...clip).long);
  const read = (list, t) => {  // past the end a cycle goes on
    const x = t * fps, laps = perf.cyclic ? Math.floor(x / turn + 1e-9) : 0, y = Math.min(turn, Math.max(0, x - laps * turn)), a = Math.min(turn - 1, Math.floor(y)), k = y - a;
    const mix = c => { const v = list[a], w = list[a + 1]; return c === null ? v + (w - v) * k + laps * list[turn] : v[c] + (w[c] - v[c]) * k + laps * list[turn][c]; };
    return Array.isArray(list[0]) ? [mix(0), mix(1)] : mix(null);
  };
  const paced = steps => { let all = 0; const passed = steps.map(s => (all += s)); return { passed, speed: (read(passed, clip[1]) - read(passed, clip[0])) / seconds }; };  // metres gone by frame, metres a second of what goes out
  let by, tells;  // how the floor goes at every frame, metres a second of the movement
  if (stays) {
    const dir = goes > 0 ? [it.floor[0] / goes, it.floor[2] / goes] : [-front.x, -front.z], own = speed || doc.speed || 0;
    tells = (it.made || 0) * (clip[1] - clip[0]) / seconds;
    by = own ? route.map((_, f) => dir.map(c => c * own / rate(f))) : it.pace > 0 ? byStands(it, n) : route.map(() => [0, 0]);
  } else {
    const steps = lead.map((p, f) => (f ? [p[0] - lead[f - 1][0], p[1] - lead[f - 1][1]] : [0, 0])), now = paced(steps.map(length)).speed;
    tells = pathOfFeet(it, lead, now, clip) ?? 0;
    const less = speed && now > 0 ? 1 - speed / now : 0;  // the figure goes on in the scene as it did, the floor goes along with it or against it
    by = steps.map((s, f) => (steps[Math.min(turn, f + 1)] || s).map(c => c * fps * less));
  }
  const floor = [[0, 0]];
  for (let f = 1; f < n; f += 1) floor.push(floor[f - 1].map((v, c) => v + (by[f - 1][c] + by[f][c]) / 2 / fps));
  const way = lead.map((p, f) => [p[0] - floor[f][0], p[1] - floor[f][1]]), { passed: gone, speed: goesNow } = paced(way.map((p, f) => (f ? Math.hypot(p[0] - way[f - 1][0], p[1] - way[f - 1][1]) : 0)));
  const since = list => { const zero = read(list, from); return t => { const v = read(list, t); return Array.isArray(v) ? [v[0] - zero[0], v[1] - zero[1]] : v - zero; }; };
  const slips = it.grounds.filter(g => g.b - g.a > 1).map(g => {
    const edge = g.b - g.a >= 4 ? 1 : 0, zero = read(floor, (g.a + edge) / fps), first = g.went[edge];
    let most = 0, begun = null;
    const off = k => { const at = read(floor, (g.a + k) / fps); return [g.went[k][0] - at[0], g.went[k][1] - at[1]]; }, apart = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);
    for (let k = edge; k < g.went.length - edge; k += 1) most = Math.max(most, apart(off(k), [first[0] - zero[0], first[1] - zero[1]]));
    // a foot that goes off quickly is counted from the frame it lands in to the last one before it leaves, as the check does (performer.mjs): one number for one slip
    for (let k = 1; k < g.went.length - edge; k += 1) { if (apart(off(k), off(k - 1)) * fps > SLIPS * h) { begun ??= off(k - 1); most = Math.max(most, apart(off(k), begun)); } else begun = null; }
    return { limb: g.limb, from: (g.a + edge) / fps, to: g.to, by: most, sole: g.sole };
  });
  const goesTo = t => { const v = read(lead, t); return [start[0] + v[0], start[1] + v[1]]; };
  const played = slips.filter(s => s.from < to && s.to > from), walk = since(gone), round = since(way)(to), lap = walk(to);
  return {
    stays, place: goesTo, lead: since(lead), floor: since(floor), way: since(way), gone: walk, lap, round, ahead: Math.hypot(...round) > 0.3 * lap && lap > 0.05 ? round.map(v => v / Math.hypot(...round)) : [front.x, front.z],
    speed: goesNow, tells, slips: played, worst: played.reduce((m, s) => Math.max(m, s.by), 0), limit: HOLDS * h,
  };
}

/** How fast the feet of a figure that travels carry it in the piece that goes out: what a standing foot slides on by is not carried. As
 *  under a clip in place (ground.mjs) a line goes through all the frames of the stands, by the way of the body. null when no foot stands. */
function pathOfFeet(it, lead, now, [from, to]) {
  const turn = lead.length - 1, at = f => { const k = f > turn ? 1 : 0; return [0, 1].map(c => lead[f - k * turn][c] + k * lead[turn][c]); };
  let slid = 0, all = 0;
  for (const g of it.grounds.filter(x => x.from < to && x.to > from)) {
    const edge = g.went.length > 4 ? 1 : 0, list = g.went.slice(edge, g.went.length - edge), way = list.map((_, k) => at(g.a + edge + k)), mid = [0, 1].map(c => way.reduce((s, p) => s + p[c], 0) / way.length);
    list.forEach((p, k) => { for (const c of [0, 1]) { slid += (way[k][c] - mid[c]) * p[c]; all += (way[k][c] - mid[c]) ** 2; } });
  }
  return all > 1e-8 ? now * Math.max(0, 1 - slid / all) : null;
}

// ---- the speed a person has found by eye -----------------------------------------------------------------------------

const isWay = l => l.way === true;
export const wayLayer = doc => doc.layers.find(isWay) || null;
/** The speed a person has set, metres a second of the clip that goes out; 0 — nobody has. `under` — `floorUnder` of it. */
export const saidSpeed = (doc, under) => (under?.stays ? doc.speed || 0 : wayLayer(doc) && wayLayer(doc).on !== false ? under?.speed || 0 : 0);
/** What a speed is kept under: the file, and in a file of many clips the clip as well — a walk and a run go otherwise. */
export const clipKey = (file, clip) => (file.clips?.length > 1 ? `${file.key}#${clip}` : file.key);

/** Say the speed, whatever was said before. The way of the body goes into a layer of its own, counted from the clip itself. */
function say(it, speed) {
  const { doc, perf } = it, was = wayLayer(doc), name = perf.names[perf.rig.hips];
  doc.speed = 0;
  if (was) {
    doc.layers = doc.layers.filter(l => l !== was);
    if (!doc.layers.length) doc.layers.push(newLayer('Правки'));
    inspect(it);
  }
  const now = speed > 0 ? floorUnder(it) : null;
  if (!now) return;
  if (now.stays) { doc.speed = speed; return; }
  if (now.speed < STANDS * perf.height) return;  // the piece that goes out has no way to make longer
  const more = speed / now.speed - 1, keys = Array.from({ length: it.route.length }, (_, f) => { const t = f / rateOf(it), [x, z] = now.lead(t); return { t, v: [x * more, 0, z * more], e: 'line' }; });
  doc.layers.unshift({ ...newLayer('Путь'), way: true, bones: { [name]: { p: sparse(keys, 0.001 * perf.height) } } });  // under the corrections made by hand
}

/** `change` makes the floor go otherwise: the feet that are held to it are held to it as it goes now, each where it was put on it. */
function refloor(it, change) {
  const { doc } = it, all = doc.pins, loop = it.perf.cyclic ? lengthOf(it) : 0;
  const stood = () => ({ list: it.grounds, over: it.over || [0, 0, 0] });
  doc.pins = all.filter(p => !p.ground);
  if (!it.route || doc.pins.length < all.length) inspect(it);  // where the feet go by themselves
  const before = stood();
  change();
  inspect(it);
  if (doc.pins.length === all.length) return it;
  const after = stood();
  doc.pins = all.map(p => {
    const from = p.at + p.fadeIn, to = p.at + p.len - p.fadeOut;
    /** The stand this foot is held in, and where the floor carries it by the second `t`. */
    const under = ({ list, over }) => {
      let best = null;
      for (const g of list) for (const lap of g.limb === p.limb ? [0, 1, -1] : []) { const shared = Math.min(to, g.to + lap * loop) - Math.max(from, g.from + lap * loop); if (shared > (best?.shared ?? 0) && (loop || !lap)) best = { g, lap, shared }; }
      return best && { from: best.g.from + best.lap * loop, goes: best.g.goes, at: t => best.g.at.map((v, c) => v + best.g.goes[c] * (t - best.lap * loop - best.g.from) + best.lap * over[c]) };
    };
    const was = p.ground && under(before), now = p.ground && under(after);
    if (!was || !now) return p;
    const { drift, since: then, ...rest } = p, since = drift ? then : was.from, a = was.at(since), b = now.at(since);
    return { ...rest, pos: p.pos.map((v, c) => v + b[c] - a[c]), ...(it.pace > 0 ? { drift: [...now.goes], since } : {}), ...(loop && it.over ? { over: [...it.over] } : {}) };
  });
  inspect(it);
  return it;
}

/**
 * The clip that goes out goes `speed` metres a second from now on; 0 — as it was made. One that plays in place only says so:
 * the bones stay, the game moves the figure so fast. One that travels by itself goes farther or less far in the same time.
 * Feet that were held to the old floor are held to the new one.
 */
export const setSpeed = (it, speed) => refloor(it, () => say(it, speed));

/** Every foot that stands is held to the floor for the whole time it stands: the legs bend and reach as they need. One that is
 *  held already stays where it was put. */
export function holdAll(it) {
  const frame = 1.5 / rateOf(it), loop = it.perf.cyclic ? lengthOf(it) : 0, held = g => it.doc.pins.some(p => p.ground && p.on !== false && p.limb === g.limb && [0, loop, -loop].some(s => p.at + p.fadeIn <= g.from + s + frame && p.at + p.len - p.fadeOut >= g.to + s - frame));
  pinFeet(it, it.grounds.filter(g => g.b - g.a > 1 && !held(g)).map(g => ({ kind: 'slide', limb: g.limb, from: g.from, to: g.to })));
  inspect(it);
  return it;
}

/** The feet go with a floor of this speed: it becomes the speed of the clip, the steps get longer or shorter. */
export function feetTo(it, speed) { setSpeed(it, speed); return holdAll(it); }

/** How many times as fast the whole clip has to go for its own steps to be right at this speed; null when its feet tell nothing. */
export function rateFor(it, speed) {
  const { tells } = floorUnder(it) || {};
  if (!(tells > 0)) return null;
  const was = (it.doc.tempo || []).find(s => s.whole)?.rate || 1;
  return Math.min(FASTEST, Math.max(SLOWEST, was * speed / tells));
}

/** The clip itself goes faster or slower until its own steps carry it so fast. The steps stay as long as they were. */
export function tempoTo(it, speed) {
  if (!rateFor(it, speed)) return it;
  return refloor(it, () => {
    say(it, 0);  // what the steps are by themselves, without a word about them
    setWhole(it.doc, lengthOf(it), Math.round(rateFor(it, speed) * 1000) / 1000);
    say(it, speed);
  });
}
