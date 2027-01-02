// A movement on a character, without a page: the clip is laid on the figure, put upright, looked over against its
// video, its feet are held and it is written into a file. The bench on the screen and the command of an agent (node,
// take_cli.mjs) go through this one code, so both get the same clip and the same findings.
//
// `it` is what stands on the table: { file, baseFile, perf, sources: { base, strips, face }, doc, … }; the bench gives
// its own state. A file is { key, place, path, name, stamp, root, clips, perf?, carried? }. three.js comes from the caller.
import { volumeBlocked, volumeOf } from './volume.mjs';
import { newDoc, newId, touchedBones } from './doc.mjs';
import { Performer, stripTime } from './performer.mjs';
import { faceInside, faceItem } from './faces.mjs';
import { CLIPS, Helpers } from './helpers.mjs';
import { carryClip, sameRig } from './carry.mjs';
import { ownRolls } from './ownroll.mjs';
import { rolledIn } from './rolls.mjs';
import { compare, differences, filmedInside, leaveOut, likeness, speedInside, timesInside, videoStart } from './match.mjs';
import { drivenBones, livelyParts, physicsOn, wornCloth } from './springs.mjs';
import { spread, STIFF } from './stiff.mjs';
import { putClip, skeletonGlb } from './glb.mjs';
import { ALL_UPRIGHT, readStance, straighten, UPRIGHT, wants } from './stance.mjs';
import { standBy } from './stand.mjs';
import { onVideo, outTime, videoTimes } from './tempo.mjs';
import { layDown, lean, rideArc, setDown } from './weight.mjs';

export const clipTitle = name => String(name || '').replace(/^.*\|/, '');
export const CLIP_WORDS = { idle: 'Покой', walk: 'Шаг', run: 'Бег', trot: 'Рысь', jump: 'Прыжок', sit: 'Сидит', wave: 'Машет', dance: 'Танец', turn: 'Поворот', attack: 'Удар', fall: 'Падение' };
/** What a clip is called on the screen: a name for a game is a short English word. */
export const clipWords = name => CLIP_WORDS[clipTitle(name).toLowerCase().replace(/[\s_-]*(loop|cycle|01|1)$/, '')] || clipTitle(name).replace(/_/g, ' ').trim() || 'Движение';
/** How long the movement lasts and how many frames a second it has. */
export const lengthOf = it => it.sources.base?.duration || it.doc.video?.length || 1;
export const rateOf = it => it.doc.fps || 30;

export function guessRate(clip) {
  const times = clip.tracks.reduce((a, t) => (t.times.length > a.length ? t.times : a), []);
  if (times.length < 3) return 30;
  const gaps = Array.from({ length: times.length - 1 }, (_, i) => times[i + 1] - times[i]).sort((a, b) => a - b);
  const r = 1 / gaps[gaps.length >> 1];
  return [24, 25, 30, 50, 60].reduce((a, b) => (Math.abs(b - r) < Math.abs(a - r) ? b : a), 30);
}

/** The figure as it stands at rest, for `seconds`: what a movement made by hand begins with. */
export function stillClip(T, perf, name, seconds) {
  return new T.AnimationClip(name, seconds, perf.bones.flatMap((b, i) => {
    const { p, q } = perf.rest[i], both = v => [...v.toArray(), ...v.toArray()];
    return [new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, [0, seconds], both(q)), ...(i === perf.rig.hips || i === 0 ? [new T.VectorKeyframeTrack(`${b.name}.position`, [0, seconds], both(p))] : [])];
  }));
}

/** A clip as movement of the open character: its own skeleton is read as it is, another one is carried over. */
export function sourceOf(T, it, file, clip) {
  if (file === it.file) return it.perf.source(clip);
  file.perf = file.perf || new Performer(T, file.root);
  if (sameRig(T, file.perf, it.perf)) return it.perf.source(clip, file.root, Boolean(file.root.userData?.piece));
  const key = `${it.file.key}@${it.file.stamp}#${clip.name}`, told = ownRules(T, it), now = [it.perf.rig, it.perf.laws, it.perf.reference, file.perf.rig, told];  // joints told anew, a file of laws or of the rig, or clips of its own make another movement of it
  file.carried = file.carried || new Map();
  if (!file.carried.get(key)?.by.every((x, k) => x === now[k])) file.carried.set(key, { by: now, clip: carryClip(T, file.perf, clip, it.perf, guessRate(clip), told) });
  return { ...it.perf.source(file.carried.get(key).clip), carried: true, offAxes: 0 };
}

const some = (clips, n) => { const step = Math.max(1, clips.length / n); return Array.from({ length: Math.min(clips.length, n) }, (_, k) => clips[Math.floor(k * step)]); };

/** How the helper bones of the character go in its own clips: a movement from another skeleton tells nothing of them. The clips are in its own file
 *  or in the one the movement on the stage is from, when that is of the same skeleton. → { rules, slides, owns, rolled } (`rolls.mjs`) */
const NONE = {};
export function ownRules(T, { file, baseFile, perf }) {
  const from = file.clips?.length ? file : baseFile?.clips?.length && baseFile.perf && sameRig(T, baseFile.perf, perf) ? baseFile : null;
  if (!from) return NONE;
  file.ruled = file.ruled || new Map();
  const was = file.ruled.get(from), { rig, reference, laws } = perf;
  if (was?.rig !== rig || was.reference !== reference || was.laws !== laws) {
    const list = some(from.clips, CLIPS).map(c => (from === file ? perf.source(c) : perf.source(c, from.root, Boolean(from.root.userData?.piece))));
    const { rules, slides } = new Helpers(T, perf, () => list), owns = ownRolls(T, perf, list), rolled = rolledIn(T, perf, list);
    owns.forEach(o => rolled.delete(o.i));  // the roll its law gives a bone is not that of the limb
    file.ruled.set(from, { rig, reference, laws, rules, slides, owns, rolled });
  }
  return file.ruled.get(from);
}

/** How the helper bones of this clip go with the joints: told by itself and by some others from all over its file. */
function helpersOf(T, it, file, base) {
  const { perf } = it;
  if (file.helpers?.perf !== perf) file.helpers = { perf, of: new Map() };
  const { of } = file.helpers;
  if (!of.has(base.clip)) of.set(base.clip, new Helpers(T, perf, () => {
    return [base, ...(base.carried ? [] : some((file.clips || []).filter(c => c !== base.clip), CLIPS - 1).map(c => sourceOf(T, { file: it.file, perf }, file, c)))];
  }, base.clip.helpers));
  return of.get(base.clip);
}

/** Lay a clip on the figure and begin an assembly of it; without a clip — the figure alone. Throws when the movement
 *  does not fit. A capture that crouches from the first frame to the last is put upright at once: how much is the
 *  owner's word. A video that was read whole brings the face together with the body. */
export function lay(T, it, file, clip, physics = null) {
  const { perf } = it;
  standBy(perf, null);
  const base = clip ? sourceOf(T, { ...it, baseFile: null }, file, clip) : null, rate = clip ? guessRate(clip) : 30, times = clip ? timesInside(file.root) : null;
  Object.assign(perf, { springs: null, autos: null });
  const alone = { base, strips: new Map(), face: null, helpers: base ? helpersOf(T, it, file, base) : null };
  if (base && !base.carried) standBy(perf, base);
  perf.cyclic = clip ? perf.repeats(alone, base.duration) : false;
  Object.assign(it, { baseFile: file, clipName: clip?.name || '', sources: alone, raw: base, stanceDone: '',
    stance: clip ? readStance(T, perf, base, base.duration, rate, perf.gauge ? perf.check(newDoc(), alone, base.duration, rate, true).laws : null) : null, film: clip ? filmedInside(file.root) : null, videoStart: clip && !times ? videoStart(file.root) : null, videoTimes: times,
    doc: newDoc({ fps: rate, title: clip ? clipTitle(clip.name) : file.name.replace(/\.[^.]+$/, ''), character: { root: it.file.place, path: it.file.path },
      base: clip ? { root: file.place, path: file.path, clip: clip.name } : null, physics }) });
  it.doc.speed = it.ownSpeed = base && !base.carried && file.clips?.length === 1 ? speedInside(file.root) : 0;  // on other legs it is another speed
  if (base?.carried && it.stance && !file.root.userData.measured) it.doc.stance = { ...ALL_UPRIGHT };
  const face = clip && faceInside(file.root);
  if (face && perf.canPlay(face)) { it.sources.face = face; it.doc.face = faceItem({ root: file.place, path: file.path, inside: true }, face, lengthOf(it)); }
  bear(T, it);
  perf.cyclic = perf.repeats(it.sources, lengthOf(it));
}

/** t → the second of the video at second `t` of the movement: its own beginning in it, a finished clip's own times, and the
 *  shift a person has set by hand. null for a movement that comes from no video. */
export function inVideo({ doc, film, videoStart: starts, videoTimes: times }) {
  if (!doc.video && !film && !times && starts == null) return null;
  const shift = doc.video ? doc.video.offset || 0 : times ? 0 : starts || 0;
  return t => onVideo(times, t) + shift;
}

/** The pace and the moment another cycle is played from beside this one: a whole number of its cycles goes into the clip,
 *  or its end would not meet its beginning, and it starts where its legs are where the legs of this one are. */
export function inStep(it, src) {
  const { perf } = it, base = it.sources.base, length = lengthOf(it), gap = perf.gap, both = perf.cyclic && perf.repeats({ base: src }, src.duration);
  perf.gap = gap;
  if (!both) return null;
  const rate = Math.max(1, Math.round(length / src.duration)) * src.duration / length;
  if (rate < 0.7 || rate > 1.4) return null;  // so far from its own pace a walk looks wrong: better a seam to be told of
  const T = perf.T, legs = Object.values(perf.rig.limbs).filter(l => l.stands).flatMap(l => [l.upper, l.lower]), p = new T.Vector3(), a = new T.Quaternion(), b = new T.Quaternion();
  let best = 0, least = Infinity;
  for (let k = 0; k < 48 && legs.length; k += 1) {
    const from = src.duration * k / 48;
    let apart = 0;
    for (let n = 0; n < 24; n += 1) for (const i of legs) if (perf._read(base, i, length * n / 24, a, p) && perf._read(src, i, stripTime({ at: 0, from, rate, loop: true }, src, length * n / 24), b, p)) apart += a.angleTo(b);
    if (apart < least) { least = apart; best = from; }
  }
  return { rate, from: best };
}

/** A part of the body takes its movement from another clip over a stretch, by default the whole clip. Returns the strip. */
export function takePart(T, it, part, file, clip, [at, to] = [0, lengthOf(it)]) {
  const { perf } = it, end = lengthOf(it), src = sourceOf(T, it, file, clip), whole = at <= 1e-3 && to >= end - 1e-3;
  if (!(perf.partBones[part] || []).some(n => src.tracks.has(perf.byName.get(n)))) throw new Error(`В клипе «${clip.name}» нет костей части «${perf.rig.parts.find(p => p.id === part)?.title || part}».`);
  const fade = Math.min(0.15, (to - at) / 3), step = whole && inStep(it, src);
  const item = { id: newId('strip'), part, at, len: to - at, from: 0, rate: 1, loop: Boolean(step) || src.duration < to - at - 1e-3, ...(step || {}), fadeIn: at > 0 ? fade : 0, fadeOut: to < end - 1e-3 ? fade : 0,
    src: { root: file.place, path: file.path, clip: clip.name } };
  it.sources.strips.set(item.id, src);
  it.doc.strips = [...it.doc.strips.filter(s => !(s.part === part && s.at >= at - 1e-3 && s.at + s.len <= to + 1e-3)), item];
  return item;
}

/** The base clip with the bearing the assembly asks for. */
export function bear(T, it) {
  const want = it.doc.stance, key = JSON.stringify([want || 0, it.doc.long || 0]);
  if (!it.raw || key === it.stanceDone) return;
  it.stanceDone = key;
  if (!wants(it.stance, want)) { it.sources.base = drawnOut(it, it.raw); return; }
  const clip = straighten(T, it.perf, it.raw, it.raw.clip, it.stance, want, rateOf(it)), own = new Set(clip.userData.own);
  it.sources.base = drawnOut(it, { ...it.perf.source(clip), before: it.raw, carried: it.raw.carried, over: new Map([...it.raw.over].filter(([i]) => !own.has(i))) });
}

/** A clip under a speech that is longer than it (`doc.long`, seconds): one that repeats goes round, another one stays in
 *  its last pose. */
function drawnOut(it, base) {
  const { gap } = it.perf, long = it.doc.long || 0;
  if (long <= base.duration + 1e-3) return base;
  const round = it.perf.repeats({ base }, base.duration);
  it.perf.gap = gap;
  const on = { seams: undefined, lap: base.duration, round, duration: round ? Math.ceil(long / base.duration - 1e-3) * base.duration : long };
  return { ...base, ...on, ...(base.before ? { before: { ...base.before, ...on } } : {}) };
}

/** The movement goes on under a speech longer than it. By itself — only one that repeats or stands still: another one
 *  would freeze in the middle of a gesture, so there a person asks for it (`always`). Returns whether it was drawn out. */
export function stretch(T, it, seconds, always = false) {
  const { perf } = it, { base, face } = it.sources, a = new T.Quaternion(), b = new T.Quaternion(), p = new T.Vector3();
  const still = () => perf.bones.every((_, i) => !perf._read(base, i, 0, a, p) || [0.25, 0.5, 0.75, 1].every(k => !perf._read(base, i, base.duration * k, b, p) || a.angleTo(b) < 0.02));
  if (!base || !(always || perf.repeats(it.sources, lengthOf(it)) || still())) return false;
  it.doc.long = seconds;
  bear(T, it);
  if (it.doc.face && face) it.doc.face.len = Math.min(lengthOf(it) - it.doc.face.at, face.n / face.fps - (it.doc.face.from || 0));
  perf.cyclic = perf.repeats(it.sources, lengthOf(it));
  return true;
}

/** A face track goes on the figure from the moment `at`. A body that only stands turns no head by itself: there the head
 *  of the track is played too. */
export function wearFace(it, src, track, at = 0) {
  it.sources.face = track;
  it.doc.face = faceItem(src, track, lengthOf(it), at);
  if (it.doc.base?.still && track.head) it.doc.face.head = 1;
}

/** What hangs on how fast a body goes: a jerk, a leap that falls too slowly, and a foot that slides — a quick shift of it is a
 *  step, the same shift drawn out is not. Where the pace of a stretch is changed these are judged in the clip as it goes out
 *  and told at the seconds of the movement itself, like everything else of it. */
const BY_PACE = ['jump', 'hang', 'slide'];
function atItsPace(it) {
  const [from, to] = it.doc.range || [0, lengthOf(it)], out = outTime(it.doc, from, to), meets = (a, b) => a.from < b.to && b.from < a.to;
  const seen = it.perf.check(it.doc, it.sources, out.long, rateOf(it), false, out.at).marks.filter(m => BY_PACE.includes(m.kind))
    .map(m => ({ ...m, from: out.at(m.from), to: out.at(m.to), ...(Number.isFinite(m.when) ? { when: out.at(m.when) } : {}) }));
  return marks => {
    const same = m => marks.find(x => x.kind === m.kind && x.flight && meets(x, m))?.flight;  // what a leap is put right by is counted in the movement itself
    // a leap that hangs only because its stretch was slowed down has nothing to put right in it: the pace is to blame
    const told = m => { const flight = same(m); return { ...m, flight, ...(m.kind === 'hang' && !flight ? { text: `${m.text} — из-за темпа отрезка` } : {}) }; };
    return [...marks.filter(m => !BY_PACE.includes(m.kind) || !meets(m, { from, to })), ...seen.map(told)].sort((a, b) => a.from - b.from);
  };
}

/** Look the movement over: what is wrong with the body and where it goes apart from its video. The surface is another
 *  matter and takes longer (`Deform.scan`). Returns the findings, the video's first; the rest stays in `it`. */
export function inspect(it) {
  const quick = it.doc.tempo?.length ? atItsPace(it) : null, r = it.perf.check(it.doc, it.sources, lengthOf(it), rateOf(it));
  if (quick) r.marks = quick(r.marks);
  const meant = new Set(it.doc.fine || []);
  Object.assign(it, { bodyMarks: r.marks.filter(m => !meant.has(m.kind)), hints: r.hints.filter(m => !meant.has(m.kind)), meant: [...r.marks, ...r.hints].filter(m => meant.has(m.kind)), pace: r.pace, made: r.made, floor: r.floor, route: r.route, grounds: r.grounds, over: r.over, weight: r.weight, laws: r.laws });
  it.like = it.film ? compare(it.perf, t => it.perf.pose(t, it.doc, it.sources, false), it.film, it.raw?.clip?.userData?.moved) : null;
  if (it.like) leaveOut(it.like, it.doc.strips);
  it.filmMarks = it.like ? differences(it.like) : [];
  return [...it.filmMarks, ...it.bodyMarks];
}

/** The feet the tool itself puts in place: one that shuffles in truth is told of and left as it is. */
export const looseFeet = found => found.filter(m => (m.kind === 'slide' && !m.drag) || m.kind === 'sink');

/** Put the feet where they belong on every stretch the check has named: the whole time a foot stands there, not only
 *  the frames where it was seen to slide. Returns the stretches a foot is held on. */
export function pinFeet(it, found) {
  if (found.some(m => m.kind === 'sink')) it.doc.floor = true;
  const loop = it.perf.cyclic ? lengthOf(it) : 0, meets = (from, to, g) => [0, loop, -loop].some(s => from + s <= g.to + 1e-4 && to + s >= g.from - 1e-4);
  const stands = it.grounds.filter(g => found.some(m => m.kind === 'slide' && m.limb === g.limb && meets(m.from, m.to, g)));
  it.doc.pins = it.doc.pins.filter(p => !(p.ground && stands.some(g => g.limb === p.limb && meets(p.at + p.fadeIn, p.at + p.len - p.fadeOut, g))));
  const pins = stands.map(g => ({ id: newId('pin'), limb: g.limb, ground: true, at: g.from - g.fadeIn, len: g.to - g.from + g.fadeIn + g.fadeOut, fadeIn: g.fadeIn, fadeOut: g.fadeOut, pos: [...g.at],
    ...(it.pace > 0 ? { drift: [...g.goes], since: g.from } : {}), ...(loop ? { cycle: loop, ...(it.over ? { over: [...it.over] } : {}) } : {}) }));
  it.doc.pins.push(...pins);
  return pins;
}

/** Hold every foot that slides, and let go of those that lead the movement away from its video: there the foot shuffled
 *  in truth. Returns the findings that are left and the stretches held. `spare`: how much likeness a foot may cost. */
export function holdFeet(it, spare = 0.005) {
  const found = inspect(it), feet = looseFeet(found), near = () => (it.like ? likeness(it.like) : 1);
  if (!feet.length) return { found, held: [] };
  const was = near(), held = pinFeet(it, feet);
  let left = inspect(it);
  for (const pin of [...held]) {
    const now = near();
    if (was - now <= spare) break;
    const all = it.doc.pins;
    it.doc.pins = all.filter(p => p !== pin);
    const without = inspect(it);
    if (near() - now > spare / 2) { left = without; held.splice(held.indexOf(pin), 1); } else { it.doc.pins = all; left = inspect(it); }
  }
  return { found: left, held };
}

/** What the weight says and the tool can put right. */
export const looseWeight = found => found.filter(m => ['balance', 'arc', 'hang', 'float', 'lies', 'aside'].includes(m.kind) && (m.kind !== 'hang' || m.flight));

/** Let the parts of the body go one after another where these hints say they go as one. Returns { done, kept }: what was laid,
 *  and the hints that were left as they are with the reason. */
export function setApart(it, hints) {
  const look = () => { inspect(it); return { marks: it.bodyMarks, hints: it.hints }; }, done = [], kept = [];
  const same = (a, b) => a.kind === b.kind && a.limb === b.limb && a.from < b.to && a.to > b.from;
  for (const hint of hints.filter(h => h.kind === 'block')) try {
    if (done.some(d => d.parts.some(p => same(p, hint)))) continue;  // the other end of a movement that goes over the seam
    done.push({ hint, ...spread(it, hint, rateOf(it), lengthOf(it), look) });
  } catch (e) { kept.push({ hint, why: e.message }); }
  return { done, kept };
}

/** What may be the style of a figure and not a mistake: a person may say so (`doc.fine`), and it is told of no more. */
export const MAYBE_MEANT = new Set(['tilt', 'list', 'stoop', 'nod', 'chin', 'aside', 'squat', 'hurry', 'amble', 'limp', 'float', 'hang', 'lies', 'heel', 'toe', 'edge', ...STIFF]);

/** An assembly made before the axes and the units of a file were read → its places where the figure stands now. */
export function inMetres(T, doc, root) {
  const { way } = root?.userData || {};
  if (doc.space || !way) return doc;
  const out = structuredClone(doc), turn = new T.Quaternion(...way.turn), put = v => new T.Vector3(...v).applyQuaternion(turn).multiplyScalar(way.scale).toArray();
  for (const layer of out.layers || []) for (const c of Object.values(layer.bones)) for (const k of c.p || []) k.v = put(k.v);
  for (const pin of out.pins || []) {
    for (const key of ['pos', 'drift', 'over']) if (pin[key]) pin[key] = put(pin[key]);
    if (pin.quat) pin.quat = turn.clone().multiply(new T.Quaternion(...pin.quat)).toArray();
  }
  for (const c of out.physics?.colliders || []) {
    for (const key of ['from', 'to']) if (c[key]) c[key] = put(c[key]);
    for (const key of ['radius', 'base']) if (c[key]) c[key] *= way.scale;
  }
  for (const c of Object.values(out.physics?.chains || {})) if (c.radius) c.radius *= way.scale;
  return { ...out, space: 'metres' };
}

/** What stands or goes askew and the tool can put upright: only what the clip itself has brought. */
export const crooked = (it, found) => found.filter(m => UPRIGHT[m.kind] && wants(it.stance, Object.fromEntries(UPRIGHT[m.kind].map(k => [k, 1]))));

/** Put upright what is named, over what is put right already. Returns the findings left. */
export function putUpright(it, found) {
  it.doc.stance = { legs: 0, back: 0, collars: 0, ...it.doc.stance, ...Object.fromEntries(crooked(it, found).flatMap(m => UPRIGHT[m.kind]).map(k => [k, 1])) };
  bear(it.perf.T, it);
  return inspect(it);
}

/** The weight of one who goes comes over his feet: the hips move aside, the feet stay on their way. */
function weightOver(it) {
  const of = list => list.filter(m => m.kind === 'aside'), meets = (a, b) => a.from < b.to && b.from < a.to, given = [];
  const put = over => { it.doc.stance = { legs: 0, back: 0, collars: 0, ...it.doc.stance, over }; bear(it.perf.T, it); return inspect(it); };
  let left = inspect(it);
  for (let k = 0; k < 3; k += 1) {
    const all = of(left).filter(m => !given.some(g => meets(g, m)));
    if (!all.length) break;
    const was = it.doc.stance?.over || [], next = was.map(o => ({ ...o }));
    for (const m of all) { const own = next.find(o => meets(o, m)), by = -m.sign * m.value / 100; if (own) own.by += by; else next.push({ from: m.from, to: m.to, by }); }
    left = put(next);
    const vain = all.filter(m => of(left).some(x => meets(x, m) && x.value > 0.9 * m.value));  // there the way of the hips is not what is wrong
    if (vain.length) { given.push(...vain); left = put(next.flatMap(o => (vain.some(m => meets(o, m)) ? was.filter(w => meets(w, o)) : [o]))); }
  }
  return left;
}

/** Put the weight right on these stretches: one that hangs over the floor comes down on it, a flight goes along its arc, the
 *  hips come back over feet that stay where they stand. Returns the findings left. */
export function settleWeight(it, found) {
  found.filter(m => m.flight).forEach(m => (m.kind === 'float' ? setDown(it, m.flight) : rideArc(it, m.flight, m.kind === 'hang')));
  found.filter(m => m.kind === 'lies').forEach(m => layDown(it, m));
  let left = inspect(it);
  // the feet of one who is laid down go with him: they stop at the floor
  if (!it.doc.floor && left.some(m => m.kind === 'sink' && found.some(x => x.kind === 'lies' && x.from < m.to && m.from < x.to))) { it.doc.floor = true; left = inspect(it); }
  // what flew over the hanging figure hangs itself when that one is down
  for (let k = 0; k < 2 && found.some(m => m.kind === 'float') && left.some(m => m.kind === 'float'); k += 1) { left.filter(m => m.kind === 'float').forEach(m => setDown(it, m.flight)); left = inspect(it); }
  const torn = list => list.reduce((s, x) => s + (x.kind === 'jump' ? 100 : x.kind === 'slide' ? x.value : 0), 0);  // what the feet and the joints pay for it
  for (const m of found.filter(x => x.kind === 'balance')) {
    const near = list => list.filter(x => x.kind === 'balance' && x.from < m.to + 0.4 && m.from < x.to + 0.4), much = list => near(list).reduce((s, x) => s + x.value * (x.to - x.from), 0);
    for (let k = 0; k < 6 && near(left).length; k += 1) {
      const before = structuredClone(it.doc), was = much(left);
      pinFeet(it, it.grounds.filter(g => g.from < m.to + 0.2 && m.from < g.to + 0.2).map(g => ({ kind: 'slide', limb: g.limb, from: g.from, to: g.to })));
      near(left).forEach(x => lean(it, x));
      const now = inspect(it);
      if (much(now) > 0.9 * was || torn(now) > torn(left) + 10) { it.doc = before; left = inspect(it); break; }  // a figure that falls in truth does not stand up from this
      left = now;
    }
  }
  return left.some(m => m.kind === 'aside') && found.some(m => m.kind === 'aside' || m.kind === 'balance') ? weightOver(it) : left;
}

/** Bones that move by themselves into the outgoing clip: chains with springs and small movements. */
export function aliveBones(it) {
  const set = it.doc.physics;
  return [...(it.doc.face?.head && it.sources?.face?.head ? it.perf.headChain.map(i => it.perf.names[i]) : []), ...(physicsOn(set) && set.out !== 'engine' ? drivenBones(it.perf, set) : []), ...(it.perf.autos ? [...it.perf.autos.byBone.keys()].map(i => it.perf.names[i]) : [])];
}
/** Parts that could move by themselves and stand frozen while the body moves: neither the clip, nor the corrections, nor a
 *  setting stirs them. */
export function frozenParts(it) {
  const { perf, doc } = it, base = it.sources?.base, worn = wornCloth(doc);
  if (!base || !base.duration) return [];
  const autos = Object.entries(doc.autos || {}).filter(([, s]) => s.on !== false).map(([id]) => id.split(':')[1]);
  const keyed = new Set(doc.layers.flatMap(l => Object.keys(l.bones))), turn = new perf.T.Quaternion(), first = new perf.T.Quaternion();
  const laid = new Set(it.sources.helpers?.laid);  // a sleeve that goes as the arm under it does not move by itself
  const stirs = i => {
    const track = base.tracks.get(i)?.quaternion;
    if (!track || laid.has(i)) return false;
    first.fromArray(track.evaluate(0));
    return Array.from({ length: 12 }, (_, k) => (k + 1) / 12).some(k => first.angleTo(turn.fromArray(track.evaluate(k * base.duration))) > 0.01);
  };
  if (!keyed.size && ![...base.tracks.keys()].some(stirs)) return [];  // a figure still standing in its rest pose
  return livelyParts(perf.rig).filter(p => !doc.physics?.chains?.[p.id] && !worn.has(p.id) && !autos.includes(p.id) && !p.bones.some(i => keyed.has(perf.names[i]) || stirs(i)));
}
export const livelyDoc = doc => physicsOn(doc.physics) || Object.values(doc.autos || {}).some(s => s.on !== false);

/** The assembly as a clip: { baked, touched, name, own, keepFrom, shapesTouched }. All of it is taken at once, so that
 *  another clip may be opened while the file is still being written (`fileOf`). */
export function bake(it, title = '') {
  if (!it.sources.base) throw new Error('в сцене нет движения');
  const { file: who, baseFile, clipName, perf, doc, sources } = it, [from, to] = doc.range || [0, lengthOf(it)], whole = !doc.range && !sources.base.lap && !doc.tempo?.length;
  const blocked = volumeOf(doc).length && volumeBlocked(it);
  if (blocked) throw new Error(blocked);
  const feet = doc.floor ? Object.entries(perf.rig.limbs).filter(([, l]) => l.stands).flatMap(([k]) => perf.limbBones[k] || []) : [];
  const upright = sources.base.before ? sources.base.clip.userData.own.map(i => perf.names[i]) : [];
  const touched = touchedBones(doc, perf.partBones, perf.limbBones, [...aliveBones(it), ...(doc.seam ? perf.sewn(sources.base, doc.range) : []), ...feet, ...upright]), swing = perf.springs;
  sources.helpers?.of([...touched].map(n => perf.byName.get(n))).forEach(i => touched.add(perf.names[i]));
  if (doc.physics?.out === 'engine') perf.springs = null;  // the game works the swing out itself: the clip goes without it
  let baked;
  try { baked = perf.bake(doc, sources, from, to, rateOf(it)); }
  finally { perf.springs = swing; }
  const counted = perf.laws?.names;
  if (counted) baked.tracks = baked.tracks.filter(t => !counted.has(t.name));  // the game counts these bones itself: a clip never holds them
  const own = /\.glb$/i.test(who.path), of = inVideo(it);
  // what the file tells of a video is of the clip it had: the times of this one go in its place, the points stay only frame for frame
  const notes = { speed_m_s: doc.speed > 0 ? Math.round(doc.speed * 1000) / 1000 : undefined, video_start_s: undefined, video_times: of ? videoTimes(doc, from, to, of) : undefined, ...(whole && baseFile === who ? {} : { filmed: undefined }) };
  return { baked, touched, name: (title || doc.title || clipName || 'clip').trim(), own, keepFrom: own && whole && baseFile === who ? clipName : null,
    shapesTouched: Boolean(doc.face) || Boolean(perf.autos?.shapes.length) || doc.layers.some(l => Object.keys(l.shapes).length),
    // no meshes go out with a character of another format, so the face goes beside the bones, as it comes with a capture
    notes, bones: own ? null : skeletonGlb(perf.skeleton(), (face => face && { face })(perf.faceOf(baked))) };
}

/** The bytes of the file: a GLB character (`body`, its own bytes) with the clip in it, for other formats — its skeleton. */
export const fileOf = (made, body = null) => putClip(made.own ? body : made.bones, made.baked, { name: made.name, touched: made.touched, keepFrom: made.keepFrom, shapesTouched: made.shapesTouched, notes: made.notes });
