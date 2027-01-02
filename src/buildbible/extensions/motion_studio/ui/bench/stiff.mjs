// Where a movement is lifeless though nothing in it is wrong: the whole body sets off and stops in one frame, an arm swings
// as a stick, one hand repeats the other. These are hints and not findings: a machine cannot tell a dull pose or poor acting.
// The limits were taken from clips captured on people, where these three things do not happen, and from the same clips joined
// pose to pose, where they do (docs/research/2027-01-02-stiff-motion.md). No scene: three.js comes with the figure.
import { isHuman } from './anatomy.mjs';
import { gripping, pinned } from './doc.mjs';
import { overlay, soft } from './overlay.mjs';

const DEG = 180 / Math.PI;
const LEAST_FPS = 20;                     // between rarer frames a delay of two hundredths of a second is not seen
const WINDOW = 0.8, LATE = 0.2;           // seconds: how long a stretch is judged at once, how far one joint may be late for the others
const STEADY = 0.2;                       // a joint that goes at an even pace neither sets off nor stops
const BODY = { joints: 5, path: 8, alike: 0.65, apart: 0.020 };   // degrees of a joint's way in a window, how alike the paces are, seconds between them
const ARM = { joints: 3, path: 15, alike: 0.97, apart: 0.010 };
const SWING = 35, STICK = 8;              // degrees: the arm swings at least so far while its elbow and wrist bend less than so
const BOTH = 1.2, WENT = 0.4, COPY = 0.025, SHIFT = 0.1;   // seconds; lengths of an arm: the way of each hand, how near one is to the other; seconds one may be late
const LEAP = 0.25;                        // seconds in the air: a jump throws the whole body up at once, and so it should
const SIDE = { L: 'левая', R: 'правая' };

/** Kinds of hints this module gives, and what an animator does about each. */
const HELPS = { block: 'Пусть таз начнёт, а грудь, руки и кисти догонят', arm: 'Пусть начнёт плечо, а локоть и кисть догонят', plank: 'Согните локоть на замахе, кисть пусть отстаёт', mirror: 'Сдвиньте одну руку на пару кадров или дайте ей свой путь' };
export const STIFF = new Set(['block', 'plank', 'mirror']);

/** The fifteen joints that make a movement, each with the bones whose turns add up to it. */
function jointsOf({ rig, bones }) {
  const { armL, armR, legL, legR } = rig.limbs, index = new Map(bones.map((b, i) => [b, i])), up = i => index.get(bones[i].parent) ?? -1;
  const chain = (from, to) => { const out = []; for (let i = to; i >= 0 && i !== from; i = up(i)) out.unshift(i); return out; };
  const above = new Set(chain(-1, armL.upper));
  let chest = armR.upper;
  while (chest >= 0 && !above.has(chest)) chest = up(chest);
  const crown = rig.parts.find(p => p.id === 'head')?.bones || [], head = crown.find(i => /head$/i.test(bones[i].name)) ?? crown.at(-1);
  const all = [{ id: 'hips', says: 'таз', bones: chain(-1, rig.hips) }, { id: 'chest', says: 'грудь', bones: chain(rig.hips, chest) },
    ...(head === undefined ? [] : [{ id: 'head', says: 'голова', bones: chain(chest, head) }])];
  for (const [side, l] of [['L', armL], ['R', armR]]) {
    all.push({ id: 'upper', limb: `arm${side}`, says: 'плечи', bones: chain(chest, l.upper) }, { id: 'lower', limb: `arm${side}`, says: 'локти', bones: chain(l.upper, l.lower) },
      { id: 'end', limb: `arm${side}`, says: 'кисти', bones: chain(l.lower, l.end) });
  }
  for (const [side, l] of [['L', legL], ['R', legR]]) {
    all.push({ id: 'leg', limb: `leg${side}`, says: 'ноги', bones: chain(rig.hips, l.upper) }, { id: 'leg', limb: `leg${side}`, says: 'ноги', bones: chain(l.upper, l.lower) },
      { id: 'leg', limb: `leg${side}`, says: 'ноги', bones: chain(l.lower, l.end) });
  }
  return { chest, joints: all.filter(j => j.bones.length) };
}

/** What is read at every frame while the check goes over the clip. Null for a beast and for a figure without both arms and legs. */
export function watchLife(perf) {
  const { armL, armR, legL, legR } = perf.rig.limbs, T = perf.T;
  if (!isHuman(perf) || perf.onFour || perf.rig.hips < 0 || ![armL, armR, legL, legR].every(Boolean)) return null;
  const { joints, chest } = jointsOf(perf), arms = { L: [], R: [] }, at = i => perf.bones[i].getWorldPosition(new T.Vector3());
  return {
    joints, chest, arms,
    /** Each hand as the body sees it, in lengths of its arm: outward, up and ahead of the shoulder. */
    now() {
      const a = at(armL.upper), b = at(armR.upper), x = a.clone().sub(b).normalize(), up = a.clone().add(b).multiplyScalar(0.5).sub(at(perf.rig.hips));
      const z = x.clone().cross(up).normalize(), y = z.clone().cross(x).normalize();
      for (const [side, l, out] of [['L', armL, 1], ['R', armR, -1]]) {
        const from = at(l.upper), elbow = at(l.lower), hand = at(l.end), fore = hand.clone().sub(elbow), upper = elbow.clone().sub(from), d = hand.clone().sub(from).divideScalar(upper.length() + fore.length() || 1);
        arms[side].push({ hand: new T.Vector3(d.dot(x) * out, d.dot(y), d.dot(z)), aims: new T.Vector3(upper.dot(x), upper.dot(y), upper.dot(z)).normalize(), bend: upper.angleTo(fore) * DEG });
      }
    },
  };
}

/** Starts of the windows of `len` frames. In a clip that repeats they go over its seam: its last frame is the first one again. */
function windows(n, len, cyclic) {
  const round = cyclic ? n - 1 : n, out = [], step = Math.max(1, len >> 2);
  for (let a = 0; cyclic ? a < round : a + len <= n; a += step) out.push(a);
  return { cyclic, starts: out, at: f => (cyclic ? ((f % round) + round) % round : f), has: f => cyclic || (f >= 0 && f < n) };
}

/** The frames these windows cover, as stretches. A movement that goes over the seam of a clip that repeats is at both its ends. */
function stretches(found, len, n, w) {
  const by = Array.from({ length: n }, () => new Set()), out = [];
  for (const x of found) for (let f = 0; f < len; f += 1) { const g = w.at(x.a + f); by[g].add(x); if (w.cyclic && !g) by[n - 1].add(x); }
  by.forEach((set, f) => {
    if (!set.size) return;
    if (!f || !by[f - 1].size) out.push({ from: f, all: new Set() });
    const last = out.at(-1);
    last.to = f; set.forEach(x => last.all.add(x));
  });
  return out.map(s => ({ ...s, all: [...s.all] }));
}

/** How all these joints set off and stop together in one window: how alike their paces are and how far apart in time. Null when too few of them move. */
function asOne(rows, a, len, w, fps, { joints, path }) {
  const moving = [];
  for (const row of rows) {
    const x = Array.from({ length: len }, (_, f) => row.pace[w.at(a + f)]), mean = x.reduce((s, v) => s + v, 0) / len;
    if (mean * len / fps < path) continue;
    const d = x.map(v => v - mean), size = Math.hypot(...d);
    if (size / Math.sqrt(len) / mean >= STEADY) moving.push({ row, d: d.map(v => v / size) });
  }
  if (moving.length < joints) return null;
  let alike = 0, pairs = 0;
  for (let i = 0; i < moving.length; i += 1) for (let j = 0; j < i; j += 1) { alike += moving[i].d.reduce((s, v, f) => s + v * moving[j].d[f], 0); pairs += 1; }
  const reach = Math.round(LATE * fps), all = Array.from({ length: len }, (_, f) => moving.reduce((s, m) => s + m.d[f], 0));
  const late = moving.map(({ row, d }) => {
    const fits = Array.from({ length: 2 * reach + 1 }, (_, k) => { let s = 0; for (let f = 0; f < len; f += 1) { const g = a + f + k - reach; if (w.has(g)) s += row.pace[w.at(g)] * (all[f] - d[f]); } return s; });
    const b = fits.indexOf(Math.max(...fits)), [p, q, r] = [fits[b - 1], fits[b], fits[b + 1]], curve = p + r - 2 * q;
    return (b - reach + (curve ? (p - r) / (2 * curve) : 0)) / fps;  // finer than a frame: a parabola through the best three
  });
  const mid = late.slice().sort((x, y) => x - y)[late.length >> 1];
  const top = all.indexOf(Math.max(...all));
  return { a, alike: alike / pairs, apart: late.reduce((s, v) => s + Math.abs(v - mid), 0) / late.length, moving: moving.map(m => m.row), when: w.at(a + top) };
}

const listed = words => (words.length > 1 ? `${words.slice(0, -1).join(', ')} и ${words.at(-1)}` : words[0]);
const span = list => Math.max(...list) - Math.min(...list);

/** The hints for a movement that was watched at every frame. `turns` — the turn of every bone by frames, as the check has
 *  read them, `flights` — the stretches of frames where it is in the air (weight.mjs). */
export function readLife(perf, life, turns, fps, cyclic, flights = []) {
  const n = turns[0]?.length || 0, { joints, chest, arms } = life, part = i => perf.rig.partOf[i], hints = [];
  if (fps < LEAST_FPS || n < 3) return hints;
  const T = perf.T, mark = (kind, s, when, value, text, more) => hints.push({ kind, hint: true, from: s.from / fps, to: s.to / fps, when: (when >= s.from && when <= s.to ? when : (s.from + s.to) >> 1) / fps, value, text, helps: HELPS[kind], ...more });
  const rows = joints.map(j => {
    const q = Array.from({ length: n }, (_, f) => j.bones.reduce((a, i) => a.multiply(turns[i][f]), new T.Quaternion()));
    const went = q.map((x, f) => (f ? x.angleTo(q[f - 1]) * DEG * fps : 0));
    went[0] = cyclic ? went[n - 1] : went[1];
    const near = f => (cyclic ? went[((f % (n - 1)) + n - 1) % (n - 1)] : went[Math.min(n - 1, Math.max(0, f))]);
    return { ...j, pace: went.map((_, f) => (near(f - 1) + 2 * near(f) + near(f + 1)) / 4) };
  });

  const len = Math.round(WINDOW * fps), w = windows(n, len, cyclic), together = (list, limits) => w.starts.map(a => asOne(list, a, len, w, fps, limits)).filter(x => x && x.alike >= limits.alike && x.apart <= limits.apart);
  const leaps = flights.filter(j => (j.b - j.a + 1) / fps >= LEAP), leapt = a => leaps.some(j => j.a < a + len && j.b >= a);
  const body = stretches(together(rows, BODY).filter(x => !leapt(x.a)), len, n, w);
  for (const s of body) {
    const worst = s.all.reduce((a, b) => (b.alike > a.alike ? b : a)), says = [...new Set(s.all.flatMap(x => x.moving).sort((a, b) => joints.findIndex(j => j.id === a.id) - joints.findIndex(j => j.id === b.id)).map(r => r.says))];
    mark('block', s, worst.when, worst.alike, `Всё разом: ${listed(says)} трогаются и тормозят в один кадр`, { part: part(chest), bone: perf.names[chest], limit: BODY.alike });
  }
  for (const side of ['L', 'R']) {
    const limb = `arm${side}`, { upper } = perf.rig.limbs[limb], own = { part: part(upper), limb, bone: perf.names[upper] };
    for (const s of stretches(together(rows.filter(r => r.limb === limb), ARM), len, n, w)) {
      if (body.some(b => b.from <= s.to && s.from <= b.to)) continue;  // it is told of with the rest of the body
      const worst = s.all.reduce((a, b) => (b.alike > a.alike ? b : a));
      mark('block', s, worst.when, worst.alike, `Рука целиком: ${SIDE[side]} идёт плечом, локтем и кистью в один кадр`, { ...own, limit: ARM.alike, helps: HELPS.arm });
    }
    const hand = rows.find(r => r.limb === limb && r.id === 'end'), stiff = [];
    for (const a of w.starts) {
      const see = Array.from({ length: len }, (_, f) => w.at(a + f)), rows = see.map(f => arms[side][f]), swing = Math.max(...rows.map(r => r.aims.angleTo(rows[0].aims))) * DEG;
      if (swing < SWING) continue;
      const turn = f => hand.bones.reduce((q, i) => q.multiply(turns[i][f]), new T.Quaternion()), first = turn(see[0]), bends = span(rows.map(r => r.bend)) + Math.max(...see.map(f => turn(f).angleTo(first))) * DEG;
      if (bends < STICK) stiff.push({ a, bends, swing });
    }
    for (const s of stretches(stiff, len, n, w)) {
      const worst = s.all.reduce((a, b) => (b.swing > a.swing ? b : a));
      mark('plank', s, w.at(worst.a + (len >> 1)), worst.bends, `Рука как палка: ${SIDE[side]} машет на ${Math.round(worst.swing)}°, а локоть и кисть почти не гнутся`, { ...own, limit: STICK, unit: '°' });
    }
  }

  const wide = Math.round(BOTH * fps), v = windows(n, wide, cyclic), reach = Math.round(SHIFT * fps), same = [];
  for (const a of v.starts) {
    const go = side => Array.from({ length: wide }, (_, f) => (f ? arms[side][v.at(a + f)].hand.distanceTo(arms[side][v.at(a + f - 1)].hand) : 0)), l = go('L'), r = go('R'), sum = list => list.reduce((x, y) => x + y, 0);
    if (Math.min(sum(l), sum(r)) < WENT) continue;
    let best = Infinity;
    for (let k = -reach; k <= reach; k += 1) {
      if (!v.has(a + k) || !v.has(a + wide - 1 + k)) continue;
      // where the hands rest at the sides of anyone they are alike: what counts is how near they are while they go
      let far = 0;
      for (let f = 0; f < wide; f += 1) far += (l[f] + r[f]) * arms.L[v.at(a + f)].hand.distanceTo(arms.R[v.at(a + f + k)].hand);
      best = Math.min(best, far / (sum(l) + sum(r)));
    }
    if (best < COPY) same.push({ a, best });
  }
  for (const s of stretches(same, wide, n, v)) {
    const worst = s.all.reduce((a, b) => (b.best < a.best ? b : a)), { upper } = perf.rig.limbs.armR;
    mark('mirror', s, v.at(worst.a + (wide >> 1)), worst.best * 100, 'Руки как в зеркале: одна в точности повторяет другую', { part: part(upper), bone: perf.names[upper], limit: COPY * 100, unit: '%' });
  }
  return hints.sort((a, b) => a.from - b.from);
}

// ---- the correction --------------------------------------------------------------------------------------------
const STEP = 1 / 30;                       // seconds: one frame of thirty
const LATER = { chest: 1, head: 2, upper: 1, lower: 2, end: 3 };  // the pelvis leads and the legs stay with it: the feet are on the floor
const EASE = 0.3;                          // seconds: the delay comes and goes softly, or the movement would hurry at its edges
const STRONGER = [1, 1.5], MOST_LEFT = 0.5;   // the delay is tried once more, longer, when it does not help; half of the stretch may stay as it was
const RESTS = { hand: 0.04, body: 0.08, long: 0.2 };  // heights of the figure a second: a hand so slow while the shoulder goes faster, for so many seconds, leans on something

/** Whether the hand stays where it is while the body goes past it: on a table, on a rail, on the other person. */
function leansOn({ perf, doc, sources }, limb, times, fps) {
  const T = perf.T, rows = times.map(t => { perf.pose(t, doc, sources); return [limb.end, limb.upper].map(i => perf.bones[i].getWorldPosition(new T.Vector3())); });
  const fast = (f, k) => rows[f][k].distanceTo(rows[f - 1][k]) * fps / perf.height;
  return rows.filter((_, f) => f && fast(f, 0) < RESTS.hand && fast(f, 1) > RESTS.body).length / fps >= RESTS.long;
}

/** Where the delay lies. In a clip that repeats the movement may go over its seam: then the hint at its other end is the same one.
 *  Returns { parts, whole, spans, edge }: those hints, whether it is all the clip, the seconds it takes, and how much of the delay there is at a second. */
function placeOf(hint, hints, duration, fps, loop) {
  const near = 1.5 / fps, ends = h => h.to >= duration - near, starts = h => h.from <= near, over = loop && starts(hint) !== ends(hint);
  const other = over ? hints.find(h => h.kind === hint.kind && h.limb === hint.limb && (starts(hint) ? ends(h) && !starts(h) : starts(h) && !ends(h))) : null, parts = other ? [hint, other] : [hint];
  const a = other ? parts.find(ends).from - duration : hint.from, b = other ? parts.find(starts).to : hint.to;
  const from = loop ? a - EASE : Math.max(0, a - EASE), to = loop ? b + EASE : Math.min(duration, b + EASE), whole = loop && to - from >= duration, turns = loop ? [-duration, 0, duration] : [0];
  const at = t => soft((t - from) / EASE) * soft((to - t) / EASE);
  return { parts, whole, spans: whole ? [[0, duration]] : turns.map(s => [Math.max(0, from + s), Math.min(duration, to + s)]).filter(([x, y]) => y > x), edge: t => (whole ? 1 : Math.max(...turns.map(s => at(t + s)))) };
}

/** Which bones come later than the pelvis and by how many steps. Hands that hold a thing, are held in place or lean on something
 *  go as they went: `rest` are those of them the trunk would carry away. */
function delays(it, hint, spans, fps) {
  const { perf, doc } = it, { rig, bones } = perf, { joints } = jointsOf(perf), later = new Map(), index = new Map(bones.map((b, i) => [b, i])), held = new Set(), rest = [];
  const within = spans.map(([a, b]) => Array.from({ length: Math.max(2, Math.round((b - a) * fps) + 1) }, (_, k) => Math.min(b, a + k / fps)));
  for (const limb of ['armL', 'armR']) {
    const nailed = spans.some(([a, b]) => pinned(doc, limb, a, b));
    if (!nailed && !spans.some(([a, b]) => gripping(doc, limb, a, b)) && !within.some(times => leansOn(it, rig.limbs[limb], times, fps))) continue;
    held.add(limb);
    if (!nailed && !hint.limb) rest.push(rig.limbs[limb]);
  }
  for (const j of joints) if (LATER[j.id] && !held.has(j.limb) && (!hint.limb || j.limb === hint.limb)) j.bones.forEach(i => later.set(i, LATER[j.id]));
  for (const side of ['L', 'R']) {
    const limb = rig.limbs[`arm${side}`], hand = later.get(limb.end);
    if (hand === undefined) continue;
    Object.values(rig.fingers[side] || {}).flat().forEach(i => later.set(i, hand));  // the fingers stay as the hand has them
    // the twist bones of the forearm roll with the hand, those of the upper arm with the arm
    bones.forEach((b, i) => { if (!later.has(i) && rig.partOf[i] === rig.partOf[limb.lower]) { const on = index.get(b.parent); if (on === limb.lower) later.set(i, hand); else if (on === limb.upper) later.set(i, later.get(limb.upper)); } });
  }
  return { later, rest, held: [...held].filter(l => !hint.limb || l === hint.limb) };
}

/** Let the parts of the body go one after another where the hint says they go as one. `look()` checks the clip anew and returns
 *  { marks, hints }. The layer stays only when the hint is gone, or most of it, and nothing new is wrong; else it says why it is not laid. */
export function spread(it, hint, fps, duration, look) {
  const { perf, doc, sources } = it, { T } = perf, { layers } = doc, loop = perf.cyclic;
  if (layers.some(l => l.solo && l.on)) throw new Error('Выключи соло слоя: пока оно включено, правка не видна');
  const before = look(), { parts, spans, edge } = placeOf(hint, before.hints, duration, fps, loop), { later, rest, held } = delays(it, hint, spans, fps);
  if (!later.size) throw new Error(held.length ? 'Рука здесь держит предмет, прибита к месту или опирается: сдвигать её нельзя' : 'Сдвигать здесь нечего');
  // in a clip that repeats the keys go round it all, so both its ends stay one pose
  const [from, to] = loop ? [0, duration] : spans[0], n = Math.round((to - from) * fps), times = Array.from({ length: n + 1 }, (_, k) => (k === n ? to : from + k / fps));
  const moved = [...later.keys()], list = [...moved, ...rest.flatMap(l => [l.upper, l.lower, l.end])], kinds = [...new Set(later.values())], base = { ...doc, layers: [...layers] };
  const stays = times.map(t => { perf.pose(t, base, sources); return rest.map(l => [perf.bones[l.end].getWorldPosition(new T.Vector3()), perf.bones[l.end].getWorldQuaternion(new T.Quaternion())]); });
  const count = marks => { const c = new Map(); marks.forEach(m => { const k = `${m.kind}|${m.part}`; c.set(k, (c.get(k) || 0) + 1); }); return c; }, had = count(before.marks), long = parts.reduce((s, p) => s + p.to - p.from, 0);
  const at = parts.map(p => [p.from, p.to]).sort((a, b) => a[0] - b[0]), frames = at.map(p => p.map(t => Math.round(t * fps)).join('–')).join(' и ');
  let best = null, worse = false;
  for (const more of STRONGER) {
    const late = new Map(kinds.map(k => [k, times.map(t => {
      const back = t - k * more * STEP * edge(t);
      perf.pose(loop ? ((back % duration) + duration) % duration : Math.max(0, back), base, sources);
      return new Map(moved.filter(i => later.get(i) === k).map(i => [i, perf.bones[i].quaternion.clone()]));
    })]));
    const layer = overlay({ perf, doc, sources }, `${hint.limb ? 'Рука' : 'Тело'} вразнобой, кадры ${frames}`, list, times, (k, t) => {
      moved.forEach(i => perf.bones[i].quaternion.copy(late.get(later.get(i))[k].get(i)));
      if (edge(t) > 0) rest.forEach((l, m) => perf.solveLimb(l, ...stays[k][m]));  // the trunk is late, the hand on the table is not
    });
    try {
      layer.spread = { version: 1, at, delay: Math.round(Math.max(...kinds) * more * STEP * fps) };
      if (!loop) for (const { r } of Object.values(layer.bones)) { r[0].v.fill(0); r.at(-1).v.fill(0); }  // past its keys a layer holds the last of them
      const after = look(), extra = [...count(after.marks)].some(([k, c]) => c > (had.get(k) || 0));
      const left = after.hints.filter(h => h.kind === 'block' && h.limb === hint.limb).reduce((s, h) => s + parts.reduce((x, p) => x + Math.max(0, Math.min(h.to, p.to) - Math.max(h.from, p.from)), 0), 0) / long;
      if (extra) worse = true; else if (left <= MOST_LEFT && left < (best?.left ?? 1)) best = { layer, left };
    } finally { layers.splice(layers.indexOf(layer), 1); }
    if (best && !best.left) break;
  }
  if (best) layers.push(best.layer);
  look();
  if (best) return { ...best, parts, held };
  throw new Error(worse ? 'Если развести части здесь, появляются новые замечания. Клип оставлен как был' : 'Одного сдвига здесь мало: нужны новые позы между ключами. Клип оставлен как был');
}
