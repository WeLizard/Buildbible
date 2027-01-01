// A stretch of a movement made anew: what the page does not need. The movement around the stretch goes out to the engine as
// plain numbers, and what the engine made of it comes back as a piece on the character's own skeleton (ui/bench/piece.mjs
// lays it). Run by take_cli.mjs under Node. Two kinds of engine are known:
//   human — moves a human body of its own: the movement is carried onto that body and back, like a capture;
//   own   — moves the character's own skeleton: where its hips are and the turns of the bones from their rest in the world.
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { easeArms, easeHinges } from './ui/bench/anatomy.mjs';
import { carryClip } from './ui/bench/carry.mjs';
import { newDoc, newId } from './ui/bench/doc.mjs';
import { putClip, skeletonGlb } from './ui/bench/glb.mjs';
import { Helpers } from './ui/bench/helpers.mjs';
import { Performer } from './ui/bench/performer.mjs';
import { putPiece } from './ui/bench/piece.mjs';
import { standOf } from './ui/bench/stand.mjs';
import { inspect, lengthOf, ownRules } from './ui/bench/take.mjs';

const FPS = 30;  // frames a second both kinds of engine count in
const SPREAD = 3;  // frames on both sides a mended turn is spread over

/** The frames an engine sees: the stretch from `first` to `last` and up to `margin` frames on both sides. The stretch is cut
 *  into whole frames, so a step may be a little off 1/30 of a second: the piece is then played as much slower or faster. */
export function windowOf(it, [at, to], { margin, most, least }) {
  const end = lengthOf(it), inside = Math.round((to - at) * FPS), round = v => String(Math.round(v * 100) / 100).replace('.', ',');
  if (!(at >= 0 && to > at && to <= end + 1e-3)) throw new Error(`отрезок ${round(at)}–${round(to)} с не лежит в движении длиной ${round(end)} с`);
  if (inside < least) throw new Error(`отрезок короче ${round(least / FPS)} с: выделите больше кадров`);
  const step = (to - at) / inside, room = Math.max(0, Math.min(margin, Math.floor((most - inside - 1) / 2)));
  if (inside + 1 + 2 * Math.min(room, 4) > most) throw new Error(`отрезок длиннее ${round((most - 9) / FPS)} с: этот движок столько не делает, выделите меньше`);
  const before = Math.min(room, Math.floor(at / step + 1e-6)), after = Math.min(room, Math.floor((end - to) / step + 1e-6)), loop = it.perf.cyclic;
  return { at, to, step, first: before, last: before + inside, count: before + inside + after + 1, start: at - before * step, before: before > 0 || loop, after: after > 0 || loop };
}
const timeOf = (w, f) => Math.min(w.start + f * w.step, w.start + (w.count - 1) * w.step);

/** The body of an engine as a skeleton at rest: { names, parents, offsets }; its lowest joint stands on the floor. */
function bodyOf(T, spec) {
  const root = new T.Group(), bones = spec.names.map(name => Object.assign(new T.Bone(), { name })), low = [];
  bones.forEach((b, i) => {
    b.position.fromArray(spec.offsets[i]);
    (spec.parents[i] < 0 ? root : bones[spec.parents[i]]).add(b);
    low.push(spec.parents[i] < 0 ? 0 : low[spec.parents[i]] + spec.offsets[i][1]);
  });
  bones[0].position.y -= Math.min(...low);
  return new Performer(T, root);
}

/** The frames of the window as a clip of this figure, 30 of them a second. */
function clipOf(T, it, w) {
  const { perf } = it, baked = perf.bake(it.doc, it.sources, w.start, timeOf(w, w.count - 1), 1 / w.step), times = Float32Array.from({ length: w.count }, (_, f) => f / FPS);
  const tracks = perf.bones.flatMap((b, i) => [new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, baked.tracks[i].rotation), new T.VectorKeyframeTrack(`${b.name}.position`, times, baked.tracks[i].translation)]);
  return new T.AnimationClip('stretch', (w.count - 1) / FPS, tracks);
}

export const write = (dir, name, values) => writeFileSync(join(dir, name), Buffer.from(Float32Array.from(values).buffer));
export const read = (dir, name) => { const b = readFileSync(join(dir, name)); return new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)); };

/** What the engine is given: the streams and window.json in `dir`. */
export function giveOut(T, it, w, kind, spec, dir, parts) {
  const { perf } = it, note = { ...w };
  if (kind === 'human') {
    const body = bodyOf(T, spec), clip = carryClip(T, perf, clipOf(T, it, w), body, FPS), src = { base: body.source(clip), strips: new Map() }, doc = newDoc(), places = [], turns = [];
    for (let f = 0; f < w.count; f += 1) {
      body.pose(f / FPS, doc, src, false);
      places.push(...body.bones[0].position.toArray());
      body.bones.forEach(b => turns.push(...b.quaternion.toArray()));
    }
    write(dir, 'root_positions.f32', places); write(dir, 'local_rotations_xyzw.f32', turns);
    Object.assign(note, asked(body, parts));
  } else {
    const places = [], turns = [], { hips } = perf.rig;
    for (let f = 0; f < w.count; f += 1) {
      perf.pose(timeOf(w, f), it.doc, it.sources, false);
      perf.bones.forEach((_, i) => turns.push(...perf.turnOf(i).normalize().toArray()));
      places.push(...perf.bones[hips].getWorldPosition(new T.Vector3()).toArray());
    }
    write(dir, 'root_positions.f32', places); write(dir, 'world_turns_xyzw.f32', turns);
    Object.assign(note, { names: perf.names, parents: perf.parentOf, rest: perf.restWorld.map(p => p.toArray()), hips: perf.names[hips], ...asked(perf, parts) });
  }
  writeFileSync(join(dir, 'window.json'), JSON.stringify(note));
}

/** When only some `parts` are made anew, the engine still makes the whole body: held in place all but an arm, it does not
 *  heed what the arm is asked to do. The arm alone is taken from it then. A leg belongs to where the body goes: for it the
 *  hips stay. → { moves: the joints that are asked about (none — all), hold: those that are to stay }. */
function asked(perf, parts) {
  const of = list => list.flatMap(p => perf.partBones[p] || []);
  return { moves: of(parts), hold: parts.some(p => /^(leg|toes)/.test(p)) && !parts.includes('root') ? of(['root']) : [] };
}

/** How the helper bones go in what the engine made: the clip carried onto this skeleton says so itself, else as in the movement on the stage. */
const helpersIn = (T, it, clip) => (clip.helpers ? new Helpers(T, it.perf, () => [it.perf.source(clip)], clip.helpers) : it.sources.helpers);

/** The frame `f` the figure stands in with its joints put right by `mend`, written back into `tracks`; the helper bones go with the joints, as under a person's hand. */
function putRight(perf, helpers, tracks, f, mend) {
  const was = perf.bones.map(b => b.quaternion.clone());
  mend();
  helpers?.follow(i => was[i].clone());
  for (const t of tracks) {
    const dot = t.name.lastIndexOf('.');
    perf.bones[perf.byNode.get(t.name.slice(0, dot))][t.name.slice(dot + 1)].toArray(t.values, f * t.getValueSize());
  }
}

/** Hands that went through the floor lie on it: a body of other proportions reaches lower. */
export function handsOnFloor(T, perf, clip, frames, helpers = null) {
  const src = { base: perf.source(clip), strips: new Map() }, doc = newDoc(), rim = 0.015 * perf.height, turns = new Set(clip.tracks.filter(t => t.name.endsWith('.quaternion')).map(t => perf.byNode.get(t.name.slice(0, -11))));
  const y = i => perf.bones[i].getWorldPosition(new T.Vector3()).y;
  for (const [id, l] of Object.entries(perf.rig.limbs)) {
    const own = [l.upper, l.lower, l.end], tips = [l.end, ...(perf.partBones[id.replace('arm', 'fingers')] || []).map(n => perf.byName.get(n))];
    if (l.kind !== 'arm' || !own.every(i => turns.has(i))) continue;
    for (let f = 0; f < frames; f += 1) {
      perf.pose(f / FPS, doc, src, false);
      const low = Math.min(...tips.map(y));
      if (low >= rim) continue;
      putRight(perf, helpers, clip.tracks, f, () => perf.solveLimb(l, perf.bones[l.end].getWorldPosition(new T.Vector3()).add(new T.Vector3(0, rim - low, 0))));
    }
  }
}

/** Arms a model has turned past what they can do: shoulders at the ears, wrists bent or wound too far. A hand it throws over
 *  in a frame or two takes its time: around the frames that were mended the turns are spread over their neighbours. */
export function mendArms(T, perf, clip, frames) {
  const src = { base: perf.source(clip), strips: new Map() }, doc = newDoc(), turns = clip.tracks.filter(t => t.name.endsWith('.quaternion')).map(t => ({ i: perf.byNode.get(t.name.slice(0, -11)), t, mended: new Set() }));
  for (let f = 0; f < frames; f += 1) {
    perf.pose(f / FPS, doc, src, false);
    const was = turns.map(({ i }) => perf.bones[i].quaternion.clone());
    easeArms(T, perf);
    turns.forEach(({ i, t, mended }, k) => { const q = perf.bones[i].quaternion; if (q.angleTo(was[k]) > 1e-3) { mended.add(f); q.toArray(t.values, f * 4); } });
  }
  const at = (values, f) => new T.Quaternion().fromArray(values, Math.min(frames - 1, Math.max(0, f)) * 4);
  for (const { t, mended } of turns) {
    if (!mended.size) continue;
    const values = t.values.slice();
    for (let f = 0; f < frames; f += 1) {
      const far = Math.min(...[...mended].map(g => Math.abs(g - f)));
      if (far > SPREAD) continue;
      const own = at(values, f), sum = [0, 0, 0, 0];
      for (let k = -SPREAD; k <= SPREAD; k += 1) { const q = at(values, f + k), w = (SPREAD + 1 - Math.abs(k)) * (q.dot(own) < 0 ? -1 : 1); q.toArray().forEach((v, n) => { sum[n] += w * v; }); }
      own.slerp(new T.Quaternion(...sum).normalize(), 1 - far / (SPREAD + 1)).toArray(t.values, f * 4);
    }
  }
}

/** What the engine made, as a clip of the character's skeleton over the whole window. `parts`: only these parts move. */
export function takeIn(T, it, w, kind, spec, dir, parts) {
  const { perf } = it, only = new Set(parts.length ? parts.flatMap(p => perf.partBones[p]) : perf.names), times = Float32Array.from({ length: w.count }, (_, f) => f / FPS);
  const places = read(dir, 'root_positions.f32'), clipFrom = tracks => new T.AnimationClip('piece', (w.count - 1) / FPS, tracks);
  let clip;
  if (kind === 'human') {
    const body = bodyOf(T, spec), turns = read(dir, 'local_rotations_xyzw.f32'), n = body.bones.length;
    if (places.length !== w.count * 3 || turns.length !== w.count * n * 4) throw new Error('движок вернул не столько кадров, сколько у него просили');
    const tracks = body.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, Float32Array.from({ length: w.count * 4 }, (_, k) => turns[(k >> 2) * n * 4 + i * 4 + (k & 3)])));
    const own = clipFrom([...tracks, new T.VectorKeyframeTrack(`${body.bones[0].name}.position`, times, places)]);
    body.limits = perf.limits;  // what is made on it goes to this figure
    mendArms(T, body, own, w.count);
    clip = carryClip(T, body, own, perf, FPS, ownRules(T, it));
  } else {
    const { names } = JSON.parse(readFileSync(join(dir, 'made.json'), 'utf8')), turns = read(dir, 'world_turns_xyzw.f32'), n = names.length, { hips } = perf.rig;
    if (places.length !== w.count * 3 || turns.length !== w.count * n * 4) throw new Error('движок вернул не столько кадров, сколько у него просили');
    const known = names.map(name => perf.byName.get(name)).filter(i => i !== undefined).sort((a, b) => a - b), column = new Map(names.map((name, k) => [perf.byName.get(name), k]));
    const out = new Map(known.map(i => [i, new Float32Array(w.count * 4)])), at = new Float32Array(w.count * 3), above = new T.Quaternion(), own = new T.Quaternion();
    for (let f = 0; f < w.count; f += 1) {
      perf.pose(timeOf(w, f), it.doc, it.sources, false);
      for (const i of known) {  // parents come first
        const bone = perf.bones[i];
        own.fromArray(turns, (f * n + column.get(i)) * 4).normalize();
        bone.quaternion.copy(bone.parent.getWorldQuaternion(above).invert().multiply(own).multiply(perf.restTurn[i])).normalize();
        bone.updateMatrixWorld(true);
      }
      for (const i of known) perf.bones[i].quaternion.toArray(out.get(i), f * 4);
      perf.bones[hips].parent.worldToLocal(new T.Vector3().fromArray(places, f * 3)).toArray(at, f * 3);
    }
    clip = clipFrom([...known.map(i => new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, out.get(i))), new T.VectorKeyframeTrack(`${perf.bones[hips].name}.position`, times, at)]);
    mendArms(T, perf, clip, w.count);
  }
  handsOnFloor(T, perf, clip, w.count, helpersIn(T, it, clip));
  clip.tracks = clip.tracks.filter(t => only.has(perf.names[perf.byNode.get(t.name.slice(0, t.name.lastIndexOf('.')))]));
  if (!clip.tracks.length) throw new Error('движок не сдвинул ни одной кости выбранных частей тела');
  return clip;
}

/** What the check says of the frames of the piece itself. */
const inside = (it, w) => inspect(it).filter(m => m.from < w.to - 0.5 * w.step && m.to > w.at + 0.5 * w.step);

/** Feet that slide inside the piece are held where they stand, and if any goes into the floor, none does. One that stands
 *  through an edge of the piece stands where the frame at the edge has it: the frames around stay what they are. */
function holdFeet(T, it, w) {
  const near = 0.5 * w.step, end = lengthOf(it), found = inside(it, w);
  const stands = it.grounds.filter(g => g.from < w.to - near && g.to > w.at + near && found.some(m => m.kind === 'slide' && m.limb === g.limb && m.from <= g.to && m.to >= g.from));
  const spot = (limb, t) => { it.perf.pose(t, it.doc, it.sources, false); const l = it.perf.rig.limbs[limb]; return it.perf.bones[l.toe >= 0 ? l.toe : l.end].getWorldPosition(new T.Vector3()).setY(0); };
  const pins = stands.map(g => {
    const enters = g.from <= w.at + near && w.at > near, leaves = g.to >= w.to - near && w.to < end - near, floor = new T.Vector3(...g.goes);
    const from = Math.max(g.from, w.at), to = Math.min(g.to, w.to), fadeIn = enters ? 0 : Math.min(g.fadeIn, from - w.at), fadeOut = leaves ? 0 : Math.min(g.fadeOut, w.to - to);
    const at = enters ? spot(g.limb, w.at) : leaves ? spot(g.limb, w.to) : new T.Vector3(...g.at), since = enters ? w.at : leaves ? w.to : g.from;
    const drift = enters && leaves ? spot(g.limb, w.to).sub(at).divideScalar(w.to - w.at) : floor;
    return { id: newId('pin'), limb: g.limb, ground: true, at: from - fadeIn, len: to - from + fadeIn + fadeOut, fadeIn, fadeOut, pos: at.toArray(), drift: drift.toArray(), since };
  });
  it.doc.pins.push(...pins);
  if (found.some(m => m.kind === 'sink')) it.doc.floor = true;
  return pins;
}

/** Knees and elbows bend the way they can. The piece lies over the movement by now and has met it at both ends: what is
 *  given out there is a turn too and may bend a joint back as well as the engine may. Returns the clip as it stands. */
function mendJoints(T, it, w, clip) {
  const { perf } = it, moved = new Set(clip.tracks.map(t => t.name)), whole = clipOf(T, it, w), doc = newDoc(), src = { base: perf.source(whole), strips: new Map() }, helpers = helpersIn(T, it, clip);
  whole.tracks = whole.tracks.filter(t => moved.has(t.name));
  for (let f = w.first + 1; f < w.last; f += 1) {
    perf.pose(f / FPS, doc, src, false);
    putRight(perf, helpers, whole.tracks, f, () => easeHinges(T, perf));
  }
  return whole;
}

/** A leg that goes into the floor pushes the body up, as a leg does: bent instead, a straight one would jerk in the knee for
 *  the sake of a centimetre. The way up and down takes a few frames, the first and the last one stay. */
export function standUp(T, perf, clip, first, last) {
  const { hips } = perf.rig, track = clip.tracks.find(t => t.name === `${perf.names[hips]}.position`), legs = Object.values(perf.rig.limbs).filter(l => l.stands);
  if (!track || !legs.length) return false;
  const src = { base: perf.source(clip), strips: new Map() }, doc = newDoc(), y = i => perf.bones[i].getWorldPosition(new T.Vector3()).y, deep = [], ups = [];
  for (let f = first; f <= last; f += 1) {
    perf.pose(f / FPS, doc, src, false);
    deep.push(Math.max(0, ...legs.flatMap(l => [l.end, l.toe].filter(i => i >= 0)).map(i => standOf(perf).world[i].y - y(i))));
    ups.push(new T.Vector3(0, 1, 0).applyMatrix3(new T.Matrix3().setFromMatrix4(perf.bones[hips].parent.matrixWorld.clone().invert())));
  }
  const near = [...Array(2 * SPREAD + 1).keys()].map(k => k - SPREAD), long = last - first;
  const most = deep.map((_, k) => Math.max(...near.map(n => deep[k + n] || 0)));  // so that the mean of the neighbours is never less than what a frame needs
  most.forEach((_, k) => {
    const up = near.reduce((sum, n) => sum + (most[Math.min(long, Math.max(0, k + n))] || 0), 0) / near.length * Math.min(1, k / SPREAD, (long - k) / SPREAD);
    ups[k].multiplyScalar(up).toArray().forEach((v, n) => { track.values[(first + k) * 3 + n] += v; });
  });
  return true;
}

/** What the engine made, as the file of a piece: it meets the movement at both ends and its feet stand. */
export function makePiece(T, it, w, clip, note) {
  const { doc, sources } = it, place = { ...note, at: w.at, len: w.to - w.at, from: w.first / FPS, rate: 1 / FPS / w.step };
  const lay = made => { it.doc = structuredClone(doc); it.sources = { ...sources, strips: new Map(sources.strips) }; putPiece(it, it.perf.source(made), place, {}); };
  lay(clip);
  const mended = mendJoints(T, it, w, clip);
  lay(mended);
  if (inside(it, w).some(m => m.kind === 'sink') && standUp(T, it.perf, mended, w.first, w.last)) lay(mended);
  const held = holdFeet(T, it, w), bytes = pieceFile(it, w, clip, note);
  Object.assign(it, { doc, sources });
  return { bytes, held };
}

/** The piece as a file: the character's bare skeleton with the frames of the window for the bones that move. */
export function pieceFile(it, w, clip, note) {
  const { perf } = it, moved = new Set(clip.tracks.map(t => perf.names[perf.byNode.get(t.name.slice(0, t.name.lastIndexOf('.')))]));
  const baked = perf.bake(it.doc, it.sources, w.start, timeOf(w, w.count - 1), 1 / w.step), name = note.says || 'Кусок';
  baked.times = Float32Array.from({ length: w.count }, (_, f) => f / FPS);
  baked.tracks = baked.tracks.filter(t => moved.has(t.name));
  const piece = { ...note, at: w.at, len: w.to - w.at, from: w.first / FPS, rate: 1 / FPS / w.step };
  return putClip(skeletonGlb(perf.skeleton(), { piece }), { ...baked, shapes: [] }, { name, touched: moved });
}

/** What the piece changed around itself and how it meets its neighbours, in numbers. */
export function around(T, it, w, was) {
  const { perf } = it, fps = it.doc.fps || FPS, end = lengthOf(it), n = Math.round(end * fps), at = (t, doc, sources) => { perf.pose(t, doc, sources, false); return { places: perf.bones.map(b => b.getWorldPosition(new T.Vector3())), turns: perf.bones.map(b => b.quaternion.clone()) }; };
  let off = 0, frames = 0;
  for (let f = 0; f <= n; f += 1) {
    const t = Math.min(end, f / fps);
    if (t > w.at + 1e-4 && t < w.to - 1e-4) continue;
    const a = at(t, was.doc, was.sources), b = at(t, it.doc, it.sources);
    frames += 1;
    a.places.forEach((p, i) => { off = Math.max(off, p.distanceTo(b.places[i])); });
  }
  // the fastest turn of a joint and the longest way of one between two frames: just before the edge, over it, just after it
  const seam = edge => {
    const steps = [-2, -1, 0, 1].map(k => [edge + k / fps, edge + (k + 1) / fps]).map(([a, b]) => (a < -1e-6 || b > end + 1e-6 ? null : [at(a, it.doc, it.sources), at(b, it.doc, it.sources)]));
    return { degrees: steps.map(s => (s ? Math.round(Math.max(...s[0].turns.map((q, i) => q.angleTo(s[1].turns[i]))) * 1800 / Math.PI) / 10 : null)), cm: steps.map(s => (s ? Math.round(Math.max(...s[0].places.map((p, i) => p.distanceTo(s[1].places[i]))) * 1000) / 10 : null)) };
  };
  return { other_frames: frames, other_frames_moved_cm: Math.round(off * 1e5) / 1e3, seams: { ...(w.at > 1e-3 ? { begins: seam(w.at) } : {}), ...(w.to < end - 1e-3 ? { ends: seam(w.to) } : {}) } };
}
