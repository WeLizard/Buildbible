// The laws a body on two legs moves by. First it is found out what the body does on every frame: stands, walks, runs, sits,
// lies, flies or tumbles. Then each stretch is judged by the law of its own state and by no other.
//   On its feet at an even pace a body falls nowhere, so over whole steps everything that sways comes to nothing: the
//   pelvis is level, the trunk leans to no side, the weight goes over the feet. A lean that stays has to be paid for by
//   speeding up, braking or turning (its angle is atan a/g); one that nothing pays for is a mistake of the movement.
//   The faster a body goes, the further it leans ahead; past the speed v² = g·leg it cannot walk at all, only run
//   (Alexander, the Froude number). A leg and the arm of its side swing against each other.
//   In the air there is nothing to push off from: the spin a body has taken off with is the one it lands with.
// How far a living body goes from the law was measured on a set of a hundred and twenty hand-made movements and compared
// with the studies of walking and running (docs/research/2026-12-23-body-mechanics.md).
// No scene here: three.js comes from the caller.
import { called, isHuman, shoulderOnChest } from './anatomy.mjs';
import { standOf } from './stand.mjs';

const DEG = 180 / Math.PI, G = 9.81;
const GOES = 0.25;     // heights a second: slower than that the body shifts from foot to foot and goes nowhere
const LOW = 0.75;      // the hips lower than this share of their height at rest: one who sits or squats
const SQUATS = 0.55;   // …and lower than this it does not walk either
const DOWN = 0.4;      // …and lower than this it is on the floor: higher up only one whose feet do not stand lies, on a couch say
const LIES = 55;       // degrees from upright: the trunk of one who lies, or is on the way there
const WHIRL = 120;     // degrees a second the trunk of a roll or a somersault goes on turning over with
const HOP = 0.35;      // seconds: the air between two steps of a run; longer than that it is a leap
const NEAR = 0.4;      // seconds before a leap and after it: the body gathers itself and takes the blow
const STAY = 2.5;      // seconds: who stands may lean aside for a while — to look, to reach; not for ever
/** How far from the law still looks alive, degrees; the …Run ones are for every unit of the Froude number of the pace. */
const FREE = { tilt: 3, hip: 6, relaxed: 14, list: 4, listRun: 1.5, stand: 6, head: 10, headRun: 2, headStand: 15, chin: 11, ahead: 10, aheadRun: 7.2, aheadStand: 12, back: 8, backwards: 14, backRun: 2.5, knee: 40 };
const SNEAKS = 0.8;    // the hips lower than this share: one who steals along means to bend his knees
const ASIDE = 0.04;    // the weight beside the feet over whole steps, shares of the height
const SUNK = 0.02;     // the body of one who lies may press so far into a floor, shares of the height: flesh and cloth give way
const OVER = 0.02;     // …and be so far over it
const COUCH = 0.12;    // higher than that he lies on something that is not in the clip
const WALKS = 1.1;     // the Froude number nobody walks past
const EASY = 3;        // degrees ahead a body bears itself with by nature, and…
const HURRIES = 5;     // …for every unit of the Froude number of its pace

const mean = list => (list.length ? list.reduce((s, v) => s + v, 0) / list.length : 0);
const share = (list, k) => { const v = [...list].sort((a, b) => a - b); return v[Math.floor((v.length - 1) * k)] ?? 0; };
const says = (v, d = 0) => v.toFixed(d).replace('.', ',');

/** The measures of a figure. `now()` reads the pose it is in. Null for one that is not built as a person. */
export function gauge(T, perf) {
  const { armL, armR, legL, legR } = perf.rig.limbs;
  if (!isHuman(perf) || !armR || !legR || perf.rig.hips < 0) return null;
  const up = new T.Vector3(0, 1, 0), at = i => perf.bones[i].getWorldPosition(new T.Vector3()), rest = i => perf.restWorld[i], stands = i => standOf(perf).world[i], mid = (a, b) => a.clone().add(b).multiplyScalar(0.5);
  const crown = perf.rig.parts.find(p => p.id === 'head')?.bones || [], head = crown.find(i => /head/i.test(called(perf, i)) && !/top|end|nub/i.test(called(perf, i))) ?? crown[0] ?? -1, xz = v => { const l = Math.hypot(v.x, v.z); return l > 0.2 * v.length() ? [v.x / l, v.z / l] : null; };
  const slope = d => Math.asin(Math.max(-1, Math.min(1, d.y / (d.length() || 1)))) * DEG;
  const stood = mid(rest(armL.upper), rest(armR.upper)).sub(mid(rest(legL.upper), rest(legR.upper))), square = up.clone().cross(perf.front);
  const home = { tilt: slope(rest(legL.upper).clone().sub(rest(legR.upper))), ahead: Math.atan2(stood.dot(perf.front), stood.y) * DEG, aside: Math.atan2(stood.dot(square), stood.y) * DEG };
  const bend = l => at(l.lower).sub(at(l.upper)).angleTo(at(l.end).sub(at(l.lower))) * DEG;
  return {
    home: { ...home, knees: [legL, legR].map(l => rest(l.lower).clone().sub(rest(l.upper)).angleTo(rest(l.end).clone().sub(rest(l.lower))) * DEG) }, leg: rest(legL.upper).distanceTo(rest(legL.lower)) + rest(legL.lower).distanceTo(rest(legL.end)),
    now(weighed = perf.scales?.now()) {
      const hipL = at(legL.upper), hipR = at(legR.upper), armpitL = shoulderOnChest(T, perf, armL.upper), armpitR = shoulderOnChest(T, perf, armR.upper);
      const trunk = mid(armpitL, armpitR).sub(mid(hipL, hipR)).normalize(), front = perf.facing(), chest = xz(armpitL.clone().sub(armpitR).cross(up)) || [front.x, front.z];
      const swing = l => { const v = at(l.end).sub(at(l.upper)); return Math.atan2(v.dot(front), -v.y) * DEG; };
      const foot = l => { const i = l.toe >= 0 ? l.toe : l.end, p = at(i); return { p: [p.x, p.z], lift: p.y - stands(i).y }; };
      return {
        hips: at(perf.rig.hips).toArray(), low: at(perf.rig.hips).y / stands(perf.rig.hips).y, front: [front.x, front.z], chest, tilt: slope(hipL.sub(hipR)), trunk: trunk.toArray(),
        head: head >= 0 ? slope(square.clone().applyQuaternion(perf.turnOf(head))) : 0, chin: head >= 0 ? slope(perf.front.clone().applyQuaternion(perf.turnOf(head))) : 0, knees: [bend(legL), bend(legR)], legs: [swing(legL), swing(legR)], arms: [swing(armL), swing(armR)],
        feet: [foot(legL), foot(legR)], ankles: [legL, legR].map(l => { const p = at(l.end); return [p.x, p.z]; }), mass: weighed?.mass || null,
      };
    },
  };
}

/** What the body does on every frame and at what pace: { states, stretches, pace, cycle, speed }. `rows` is what the gauge
 *  has read; `air(f)` — whether the body flies; `pace` — how the floor goes back under a walk made to play in place. */
export function readStates(perf, g, rows, fps, { cyclic = false, air = null, pace = [0, 0] } = {}) {
  const n = rows.length, h = perf.height, tall = Math.min(h, 2 * g.leg), near = 0.02 * tall, last = n - 1, at = (f, k) => rows[f].feet[k].p, clip = (a, x, b) => Math.max(a, Math.min(b, x));
  const angle = f => Math.acos(clip(-1, rows[f].trunk[1], 1)) * DEG;
  // A captured foot stands a little over the floor or a little in it; that is told of elsewhere. Here its own lowest place
  // around is its floor, or a walk of such a foot would have no steps. A cartoon on short legs lifts its feet by its legs, not by its height.
  const around = Math.round(0.75 * fps), lifts = [0, 1].map(k => rows.map((r, f) => { let low = Infinity; for (let i = Math.max(0, f - around); i <= Math.min(last, f + around); i += 1) low = Math.min(low, rows[i].feet[k].lift); return r.feet[k].lift - clip(-0.1 * tall, low, 0.06 * tall); }));
  const goes = f => { const a = Math.max(0, f - Math.round(0.25 * fps)), b = Math.min(last, f + Math.round(0.25 * fps)); return [0, 2].map((c, k) => (b > a ? (rows[b].hips[c] - rows[a].hips[c]) * fps / (b - a) : 0) - pace[k]); };
  const way = rows.map((_, f) => goes(f)), quick = way.map(v => Math.hypot(...v));
  const planted = [0, 1].map(k => rows.map((r, f) => {
    if (lifts[k][f] > 1.5 * near) return false;
    const a = Math.max(0, f - 1), b = Math.min(last, f + 1), v = [0, 1].map(c => (at(b, k)[c] - at(a, k)[c]) * fps / (b - a) - pace[c]);
    return Math.hypot(...v) < Math.max(0.35 * quick[f], 0.25 * h);
  }));
  const stands = planted.map(list => { const out = []; list.forEach((yes, f) => { if (!yes) return; if (f && list[f - 1]) out.at(-1)[1] = f; else out.push([f, f]); }); if (cyclic && out.length > 1 && out[0][0] === 0 && out.at(-1)[1] === last) out.at(-1)[1] += out.shift()[1]; return out.filter(([a, b]) => b - a >= 0.08 * fps); });
  // a step: a foot that was in the air comes down; one foot after the other is a walk, even one that stays in its place
  const steps = stands.flatMap((list, k) => list.slice(1).filter(([a], i) => lifts[k].slice(list[i][1], a).some(v => v > 1.5 * near)).map(([a]) => ({ a, k }))).sort((p, q) => p.a - q.a), walks = new Uint8Array(n);
  steps.forEach((p, i) => { const q = steps[i + 1]; if (q && q.k !== p.k && (q.a - p.a) / fps < 1.2) walks.fill(1, p.a, q.a + 1); });
  const gaps = [0, 1].flatMap(k => steps.filter(p => p.k === k).map((p, i, own) => (i ? (p.a - own[i - 1].a) / fps : 0))).filter(t => t > 0.25 && t < 2.2);
  const cycle = cyclic ? last / fps : gaps.length ? share(gaps, 0.5) : 1;
  const turns = f => { const a = Math.max(0, f - Math.round(0.1 * fps)), b = Math.min(last, f + Math.round(0.1 * fps)); return b > a ? Math.acos(Math.max(-1, Math.min(1, [0, 1, 2].reduce((sum, c) => sum + rows[a].trunk[c] * rows[b].trunk[c], 0)))) * DEG * fps / (b - a) : 0; };
  const rests = f => (rows[f].low < DOWN || rows[f].low < LOW && Math.min(lifts[0][f], lifts[1][f]) > near ? 'lies' : 'bends');
  const states = rows.map((r, f) => (angle(f) > LIES && (air?.(f) || r.low < SQUATS || quick[f] < GOES * h) ? (air?.(f) || turns(f) > WHIRL ? 'tumbles' : rests(f)) : air?.(f) ? 'air' : quick[f] > GOES * h && r.low > SQUATS || walks[f] ? 'goes' : r.low < LOW ? 'sits' : 'stands'));
  // Turned over so fast: head down it is a somersault; one who comes to lie after it has fallen; the others bow quickly
  for (let f = 0; f < n; f += 1) {
    if (states[f] !== 'tumbles') continue;
    let b = f;
    while (states[b + 1] === 'tumbles') b += 1;
    const over = rows.slice(f, b + 1).some(r => r.trunk[1] < -0.3), falls = !over && ['lies', 'sits'].includes(states[b + 1]) && states[f - 1] !== 'lies';
    if (!over) for (let k = f; k <= b; k += 1) states[k] = air?.(k) ? 'air' : falls ? 'falls' : rests(k);
    f = b;
  }
  // the air between two steps of a run is a part of the run
  for (let f = 0; f < n; f += 1) {
    if (states[f] !== 'air') continue;
    let b = f;
    while (states[b + 1] === 'air') b += 1;
    if (b - f + 1 === n) break;  // it never comes down: that is a flight, however it goes over the floor
    const open = cyclic && (f === 0 || b === last) ? [...states].findIndex(x => x !== 'air') + [...states].reverse().findIndex(x => x !== 'air') : b - f + 1;
    if (open / fps < HOP && quick[f] * quick[f] / G / g.leg > 0.2) for (let k = f; k <= b; k += 1) states[k] = 'goes';
    f = b;
  }
  // a leap gathers before and spends after: there the body leans for a reason
  const leaps = states.map(s => ['air', 'tumbles', 'falls'].includes(s)), room = Math.round(NEAR * fps);
  states.forEach((s, f) => { if (['goes', 'stands', 'sits', 'bends'].includes(s) && leaps.slice(Math.max(0, f - room), f + room + 1).some(Boolean)) states[f] = 'leaps'; });
  // a stop shorter than a step belongs to the walk, a step or two aside to the standing
  const pieces = () => { const out = []; states.forEach((s, f) => { if (out.length && out.at(-1).state === s) out.at(-1).b = f; else out.push({ state: s, a: f, b: f }); }); return out; };
  // …and who shifts from foot to foot once has made no whole step the sway of a walk could be counted over
  if (!cyclic) for (const p of pieces()) if (p.state === 'goes' && mean(quick.slice(p.a, p.b + 1)) < GOES * h && steps.filter(x => x.a >= p.a - 1 && x.a <= p.b + 1).length < 3) states.fill('stands', p.a, p.b + 1);
  for (const p of pieces()) if (['goes', 'stands'].includes(p.state) && (p.b - p.a + 1) / fps < 0.5 * cycle) for (let f = p.a; f <= p.b; f += 1) { const s = states[p.a - 1] ?? states[p.b + 1]; if (s === 'goes' || s === 'stands') states[f] = s; }
  const stretches = pieces().map(p => {
    if (p.state !== 'goes') return p;
    const v = mean(quick.slice(p.a, p.b + 1)), froude = v * v / G / g.leg, up = lifts[0].slice(p.a, p.b + 1).filter((l, i) => Math.min(l, lifts[1][p.a + i]) > near).length / (p.b - p.a + 1);
    const flown = states.slice(p.a, p.b + 1).filter((_, i) => air?.(p.a + i)).length / (p.b - p.a + 1);  // on the spot only flight tells a run from a shuffle
    return { ...p, speed: v, froude, runs: froude > 0.1 ? up > (froude > 0.25 ? 0.08 : 0.25) : flown > 0.15 };
  });
  return { states, stretches, pace, cycle, beat: gaps.length ? share(gaps, 0.5) : cycle, way, planted, stands };
}

/** What stays when the sway of whole steps is taken away: the mean over a cycle around every frame. Over a clip that repeats
 *  the whole of it is one cycle. */
function level(list, use, width, cyclic) {
  const n = list.length;
  if (cyclic) { const own = list.filter((_, f) => use[f]), m = mean(own); return list.map((_, f) => (use[f] ? m : 0)); }
  const w = Math.min(n, Math.max(3, Math.round(width)));
  return list.map((_, f) => {
    if (!use[f]) return 0;
    let a = f, b = f;
    while (a > 0 && use[a - 1] && f - a < w) a -= 1;
    while (b < n - 1 && use[b + 1] && b - f < w) b += 1;
    const from = Math.max(a, Math.min(f - (w >> 1), b - w + 1)), own = list.slice(from, Math.min(b, from + w - 1) + 1);
    return mean(own);
  });
}

/** The lean that stays on every frame of a body on its feet, degrees, + to its left and ahead: { tilt, list, ahead, head, chin }, the last
 *  one + when the face looks up. What
 *  the body pays for by speeding up, braking or turning is not counted, nor what a crooked skeleton has at rest already. */
export function readLean(g, rows, seen, fps, cyclic) {
  const n = rows.length, use = rows.map((_, f) => ['goes', 'stands'].includes(seen.states[f])), width = seen.cycle * fps, flat = list => level(list, use, width, cyclic);
  // the pull of the change of speed over a cycle, in shares of g
  const half = Math.max(2, Math.round(seen.beat * fps / 2)), pull = rows.map((_, f) => {
    const [a, b] = cyclic ? [f - half, f + half] : [Math.max(0, f - half), Math.min(n - 1, f + half)], at = k => seen.way[cyclic ? ((k % (n - 1)) + n - 1) % (n - 1) : k];  // a clip that repeats goes on past its ends: a run round a circle too
    return b - a < half ? [0, 0] : [0, 1].map(c => (at(b)[c] - at(a)[c]) * fps / (b - a) / G);
  });
  const less = (a, b) => (Math.abs(a) < Math.abs(b) ? a : b), least = (...lists) => lists[0].map((_, f) => lists.map(l => l[f]).reduce(less));
  const aside = (v, by) => rows.map((r, f) => { const s = by(r); return Math.atan2(v(r, f)[0] * s[1] - v(r, f)[2] * s[0], v(r, f)[1]) * DEG; }), ahead = (v, by) => rows.map((r, f) => { const s = by(r); return Math.atan2(v(r, f)[0] * s[0] + v(r, f)[2] * s[1], v(r, f)[1]) * DEG; });
  const hips = r => r.front, chest = r => r.chest, plain = r => r.trunk, paid = (r, f) => [r.trunk[0] - pull[f][0] * r.trunk[1], r.trunk[1], r.trunk[2] - pull[f][1] * r.trunk[1]], from = (list, v) => list.map(x => x - v);
  // a trunk turned to the side against the hips leans ahead by its own chest and aside by the hips: that is one lean, not two
  const sides = [plain, paid].flatMap(v => [aside(v, hips), aside(v, chest)]).map(flat), raw = flat(rows.map(r => r.tilt));
  const fore = [plain, paid].flatMap(v => [ahead(v, hips), ahead(v, chest)]).map(l => from(flat(l), g.home.ahead));
  return { use, tilt: least(raw, from(raw, g.home.tilt)), list: least(...sides, ...sides.map(l => from(l, g.home.aside))), ahead: least(...fore).map((v, f) => (use[f] ? v : 0)), head: flat(rows.map(r => r.head)), chin: flat(rows.map(r => r.chin)) };
}

/** Frames in a row where `off(f)` says how far a thing is past its limit, + or −, 0 when it is not: [{ a, b, value }]. */
function runs(n, off) {
  const out = [];
  for (let f = 0; f < n; f += 1) { const v = off(f); if (!v) continue; const p = out.at(-1); if (p && p.b === f - 1 && p.sign === Math.sign(v)) { p.b = f; p.all.push(v); } else out.push({ a: f, b: f, sign: Math.sign(v), all: [v] }); }
  return out.map(({ a, b, all }) => ({ a, b, value: mean(all) }));
}

/** How two limbs swing together: 1 as one, −1 against each other; 0 when one of them hardly swings. */
function together(x, y) {
  const mx = mean(x), my = mean(y), wide = l => share(l, 0.95) - share(l, 0.05);
  if (Math.min(wide(x), wide(y)) < 15 || Math.max(wide(x), wide(y)) > 170) return 0;
  const sum = f => x.reduce((s, _, i) => s + f(x[i] - mx, y[i] - my), 0);
  return sum((a, b) => a * b) / Math.sqrt(sum(a => a * a) * sum((_, b) => b * b) || 1);
}

/** Whether the movement keeps the laws: { marks, stretches, lean, extra, calm }; `extra[kind][frame]` — by how many degrees the
 *  body is past what is alive where a mark says so, `calm[frame]` — the lean ahead that is its own at this pace. `weight` is what readWeight gave, `rows` what the gauge
 *  read of the same frames. */
export function readMechanics(perf, g, rows, fps, { cyclic = false, weight = null, pace } = {}) {
  const n = rows.length, h = perf.height, marks = [], put = weight?.rows || null;
  if (n < 4) return { marks, stretches: [], lean: null, extra: null };
  const seen = readStates(perf, g, rows, fps, { cyclic, pace, air: put ? f => put[f].flies : null }), lean = readLean(g, rows, seen, fps, cyclic), whole = (n - 1) / fps;
  const { rig, names } = perf, part = id => { const p = rig.parts.find(x => x.id === id); return { part: id, bone: names[p?.bones?.[0] ?? rig.hips] }; };
  const hips = { part: rig.partOf[rig.hips], bone: names[rig.hips] }, torso = part('torso'), head = part('head');
  const add = (kind, where, { a, b, value }, limit, unit, text) => marks.push({ kind, ...where, from: a / fps, to: b / fps, when: (a + b) / 2 / fps, value: Math.abs(value), sign: Math.sign(value), limit, unit, text });
  const side = v => (v > 0 ? 'влево' : 'вправо'), deg = v => `${says(Math.abs(v))}°`;
  // the lean of a step is a mean over a whole cycle already, so it need not last for many; who stands may lean aside for a while
  const long = (run, s) => (run.b - run.a + 1) / fps >= (s.state === 'goes' ? Math.min(cyclic ? whole * 0.95 : Infinity, Math.max(1.2, 0.75 * seen.cycle)) : Math.min(whole * 0.95, STAY));
  // what is past the law on every frame, down to what a living body keeps: this much is to be taken away
  const extra = {};
  const judge = (kind, where, list, limit, keeps, text) => {
    const own = extra[kind] = new Float32Array(n);
    for (const s of seen.stretches) {
      if (s.state !== 'goes' && s.state !== 'stands') continue;
      const most = f => limit(s, f, list[f]);
      runs(n, f => (f >= s.a && f <= s.b && Math.abs(list[f]) > most(f) ? list[f] : 0)).filter(r => long(r, s)).forEach(r => {
        add(kind, where, r, most(r.a), '°', text(r.value, s, most(r.a)));
        for (let f = r.a; f <= r.b; f += 1) own[f] = Math.sign(list[f]) * Math.max(0, Math.abs(list[f]) - keeps(s, list[f]));
      });
    }
  };
  const calm = s => EASY + (s.state === 'goes' ? HURRIES * s.froude : 0);
  // the leg the weight is on, from −1 (all on the right one) to 1
  const loaded = f => { const [l, r] = rows[f].ankles, m = rows[f].mass, d = [l[0] - r[0], l[1] - r[1]], long2 = d[0] * d[0] + d[1] * d[1]; return m && long2 > (0.03 * h) ** 2 ? Math.max(-1, Math.min(1, 2 * ((m[0] - r[0]) * d[0] + (m[2] - r[1]) * d[1]) / long2 - 1)) : 0; };
  const rests = (f, v) => loaded(f) * Math.sign(v) > 0.1;  // one stands at ease on a leg: the hip above it is the higher one
  judge('tilt', hips, lean.tilt, (s, f, v) => (s.state === 'goes' ? FREE.tilt : rests(f, v) ? FREE.relaxed : FREE.hip), s => (s.state === 'goes' ? 0 : FREE.hip / 3),
    (v, s) => `Таз перекошен: ${v > 0 ? 'левый' : 'правый'} бок выше на ${deg(v)}${s.state === 'goes' ? ', а за целый шаг должен выйти ровным' : rests(Math.round((s.a + s.b) / 2), v) ? '' : ', хотя вес не на этой ноге'}`);
  judge('list', torso, lean.list, (s, f, v) => (s.state === 'goes' ? FREE.list + FREE.listRun * (s.runs ? s.froude : 0) : Math.abs(lean.tilt[f]) > FREE.tilt && rests(f, lean.tilt[f]) ? FREE.relaxed : FREE.stand), s => (s.state === 'goes' ? 0 : FREE.stand / 3),
    (v, s) => `Корпус кренится ${side(v)} на ${deg(v)}: ни поворота, ни разгона в эту сторону нет`);
  const goesBack = f => { const w = seen.way[f], r = rows[f].front; return w[0] * r[0] + w[1] * r[1] < 0; };
  // One who stands may bend as he likes while his weight is over his feet: only the one who never straightens is told of.
  const upright = lean.use.map((yes, f) => (yes && seen.states[f] === 'stands' ? f : -1)).filter(f => f >= 0), bent = Math.sign(lean.ahead[upright[0]] || 0), always = upright.length / fps > STAY && upright.length > 0.6 * n && upright.every(f => lean.ahead[f] * bent > (bent > 0 ? FREE.ahead : FREE.back)), sneaks = s => s.state === 'goes' && share(rows.slice(s.a, s.b + 1).map(r => r.low), 0.5) < SNEAKS;
  judge('stoop', torso, lean.ahead, (s, f, v) => {
    if (s.state === 'stands' && !always || v > 0 && sneaks(s)) return Infinity; const back = s.state === 'goes' && goesBack(f);
    return v > 0 ? (s.state !== 'goes' ? FREE.aheadStand : back ? FREE.ahead : FREE.ahead + FREE.aheadRun * s.froude) : back ? FREE.backwards + FREE.backRun * s.froude : FREE.back; }, (s, v) => (v > 0 ? calm(s) : EASY),
    (v, s, most) => `Корпус завален ${v > 0 ? 'вперёд' : 'назад'} на ${deg(v)}, ${s.state !== 'goes' ? 'стоя' : s.runs ? 'на таком бегу' : 'таким шагом'} обычно до ${deg(most)}`);
  judge('nod', head, lean.head, s => (s.state === 'goes' ? FREE.head + FREE.headRun * (s.runs ? s.froude : 0) : FREE.headStand), () => FREE.head / 3, v => `Голова набок: ${side(-v)} на ${deg(v)}, и не выпрямляется`);
  // On his way one looks ahead or at the floor before him; one who stands may look up at a thing. So only a walk or a run is judged, and only up.
  judge('chin', head, lean.chin, (s, _f, v) => (s.state === 'goes' && v > 0 ? FREE.chin : Infinity), () => 0, v => `Голова запрокинута: всю дорогу смотрит вверх на ${deg(v)}`);
  // who lies rests on the floor with his body
  if (put) for (const s of seen.stretches) {
    if (s.state !== 'lies') continue;
    runs(n, f => { const v = f >= s.a && f <= s.b ? put[f].under : null; return v !== null && (v < -SUNK * h || v > OVER * h && v < COUCH * h) ? v : 0; }).filter(r => (r.b - r.a + 1) / fps >= 0.5)
      .forEach(r => add('lies', hips, { ...r, value: r.value * 100 }, SUNK * h * 100, 'см', r.value < 0 ? `Лежит в полу: тело ушло в него на ${says(-r.value * 100)} см` : `Лежит, но не на полу: до него ${says(r.value * 100)} см`));
  }
  for (const s of seen.stretches) {
    if (s.state !== 'goes' || !long(s, s)) continue;
    const own = rows.slice(s.a, s.b + 1), all = { a: s.a, b: s.b }, speed = `${says(s.speed, 1)} м/с`, knee = share(own.map(r => Math.min(...r.knees.map((v, k) => v - (g.home.knees?.[k] || 0)))), 0.05);
    if (put) {
      // beside the feet over whole steps: the same way on the left foot and on the right
      const off = [];
      for (let f = s.a; f <= s.b; f += 1) { const { press, feet } = put[f], [x, z] = rows[f].front; if (press && feet.length) off.push((press[0] - mean(feet.map(p => p[0]))) * z - (press[1] - mean(feet.map(p => p[1]))) * x); }
      const v = mean(off);
      if (off.length > 0.4 * own.length && Math.abs(v) > ASIDE * h && weight.marks.reduce((t, m) => t + (m.kind === 'balance' ? Math.max(0, Math.min(m.to, s.b / fps) - Math.max(m.from, s.a / fps)) : 0), 0) < 0.3 * (s.b - s.a) / fps)
        add('aside', hips, { ...all, value: v * 100 }, ASIDE * h * 100, 'см', `Вес идёт мимо стоп: всю дорогу на ${says(Math.abs(v) * 100)} см ${v > 0 ? 'левее' : 'правее'} того, на чём стоит`);
    }
    if (!s.runs && s.froude < WALKS && knee > FREE.knee && !sneaks(s)) add('squat', hips, { ...all, value: knee }, FREE.knee, '°', `Идёт на полусогнутых: колени ни разу не разогнулись больше чем до ${deg(knee)}`);
    if (!s.runs && s.froude > WALKS) add('hurry', hips, { ...all, value: s.speed * 100 }, Math.sqrt(WALKS * G * g.leg) * 100, 'см/с', `Шагает со скоростью ${speed}: с такими ногами быстрее ${says(Math.sqrt(WALKS * G * g.leg), 1)} м/с уже бегут`);
    const [al, ar, ll, lr] = [['arms', 0], ['arms', 1], ['legs', 0], ['legs', 1]].map(([of, k]) => own.map(r => r[of][k])), pair = [together(al, ll), together(ar, lr)];
    if (pair[0] > 0.6 && pair[1] > 0.6 && together(al, ar) < -0.3 && together(ll, lr) < -0.3) add('amble', part('armL'), { ...all, value: mean(pair) * 100 }, 60, '%', 'Рука идёт вместе с ногой своей стороны, а должна навстречу');
    const stood = seen.stands.map(list => list.filter(([a, b]) => a >= s.a - 1 && (cyclic || a > s.a + 1 && b < s.b - 1)).map(([a, b]) => (b - a + 1) / fps));
    if (stood.every(l => l.length >= (cyclic ? 1 : 2))) {
      const [l, r] = stood.map(mean), slow = l > r ? 'левой' : 'правой', odd = Math.max(l, r) / Math.min(l, r), [more, less] = l > r ? stood : [stood[1], stood[0]];
      if (odd > 1.3 && Math.min(...more) - Math.max(...less) > 1.5 / fps) add('limp', part(l > r ? 'legL' : 'legR'), { ...all, value: (odd - 1) * 100 }, 30, '%', `Хромает: на ${slow} ноге стоит ${says(Math.max(l, r), 2)} с, на другой ${says(Math.min(l, r), 2)} с`);
    }
  }
  return { marks, stretches: seen.stretches, lean, seen, extra, calm: rows.map((_, f) => { const s = seen.stretches.find(x => f >= x.a && f <= x.b); return s ? calm(s) : EASY; }) };
}

/** Whether a clip is a run for the most part: bent knees and a back that leans ahead belong to it. */
export function mostlyRuns(laws) {
  const long = list => list.reduce((s, x) => s + x.b - x.a + 1, 0), all = laws?.stretches || [];
  return all.length > 0 && long(all.filter(s => s.runs)) > 0.5 * long(all);
}

const DOES = { stands: 'стоит', sits: 'присел или сидит', lies: 'лежит', bends: 'наклонился', air: 'прыжок', tumbles: 'кувырок', falls: 'падает' };
/** What the body does through the clip, for people: [{ from, to, says, law }], `law` — what it is judged by there. */
export function saysBody(laws, fps) {
  const out = [];
  for (const s of laws?.stretches || []) {
    const jumps = ['leaps', 'air', 'tumbles', 'falls'].includes(s.state), was = out.at(-1);
    if (jumps && was?.jumps) { was.b = s.b; if (['tumbles', 'falls'].includes(s.state) && was.how !== 'tumbles') was.how = s.state; continue; }
    if (!jumps && was && was.state === s.state && Math.abs((was.speed || 0) - (s.speed || 0)) < 0.3) { was.b = s.b; continue; }
    out.push({ ...s, jumps, how: ['tumbles', 'falls'].includes(s.state) ? s.state : 'air' });
  }
  return out.filter((s, _, all) => all.length === 1 || (s.b - s.a + 1) / fps >= 0.2).map((s, _, all) => ({ from: s.a / fps, to: s.b / fps, state: s.jumps ? 'air' : s.state, ...(s.speed > 0.3 ? { speed: s.speed } : {}),
    says: s.jumps ? (all.length === 1 && s.how === 'air' ? 'в воздухе' : DOES[s.how]) : s.state === 'goes' ? (s.speed > 0.3 ? `${s.runs ? 'бежит' : 'идёт'} ${says(s.speed, 1)} м/с` : s.runs ? 'бежит на месте' : 'переступает на месте') : DOES[s.state],
    law: s.jumps ? 'Здесь наклон не судится: проверяется, летит ли тело по дуге' : s.state === 'goes' ? 'За целый шаг таз и корпус должны выходить ровными, а вес — над стопами. Чем быстрее, тем больше законный наклон вперёд'
      : s.state === 'stands' ? 'Вес должен быть над стопами; наклониться ненадолго можно, остаться кривым — нет' : s.state === 'lies' ? 'Здесь наклон не судится: проверяется, лежит ли тело на полу, а не в нём и не над ним' : 'Здесь наклон не судится: тело держит не только опора стоп' }));
}
