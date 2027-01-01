// The figure of a movement made without a window as pictures: the moments of the sheet and the film. Numbers of points only:
// take_sheet.py gives them colours and puts them beside the video.
import { closeSync, openSync, writeFileSync, writeSync } from 'node:fs';
import { join } from 'node:path';
import { drawn, packed, picture, shape } from './raster.mjs';
import { inVideo, rateOf } from './ui/bench/take.mjs';
import { facePlace } from './ui/bench/faces.mjs';
import { moments } from './ui/bench/sheet.mjs';
import { outTime } from './ui/bench/tempo.mjs';
import { volumeOf, volumeReport } from './ui/bench/volume.mjs';

const WIDEST = 1.8;      // the view opens no wider than this many heights of the figure up and down: farther away it would be a dot
const round = (v, n = 3) => Number(v.toFixed(n));

/** The two sides a figure is looked at from: those of the model itself, or of the movement when `front` tells where it looks there. */
function sides(T, perf, ahead = perf.front) {
  const up = new T.Vector3(0, 1, 0), front = ahead.clone().setY(0).normalize(), left = up.clone().cross(front);
  return { up, views: [{ name: 'front', way: front.clone().negate(), right: left.clone() }, { name: 'side', way: left.clone(), right: front.clone() }] };
}

/** The middle of the figure from its hips along the way it looks, and how far it reaches from there: one who walks on two legs is
 *  as good as a column over his hips, a beast on four is longer than it is high. */
function longOf(perf) {
  if (!perf.onFour) return { ahead: 0, reach: 0 };
  const hips = perf.restWorld[perf.rig.hips], along = perf.restWorld.map(p => p.clone().sub(hips).dot(perf.front)), low = Math.min(...along), high = Math.max(...along) + 0.25 * perf.height;  // the muzzle goes on before the last joint
  return { ahead: (low + high) / 2, reach: (high - low) / 2 };
}
const middleOf = (T, perf, { ahead }) => perf.bones[perf.rig.hips].getWorldPosition(new T.Vector3()).addScaledVector(ahead ? perf.facing() : perf.front, ahead);

/** How far up and down from the middle the camera must see for the things to be in the picture with the figure; `wide`: the
 *  picture is so many times wider than high. `middles(view)` — what it looks at, else the hips. */
function reachOut(T, perf, things, views, poses, high, wide, middles = null) {
  if (!things.length) return 0;
  const boxes = things.map(root => {  // the corners of a thing, in its own space
    root.updateWorldMatrix(true, true);
    const back = root.matrixWorld.clone().invert(), box = new T.Box3(), v = new T.Vector3();
    root.traverse(o => { if (o.isMesh) for (let i = 0; i < o.geometry.attributes.position.count; i += 1) box.expandByPoint(o.getVertexPosition(i, v).applyMatrix4(o.matrixWorld).applyMatrix4(back)); });
    return { root, corners: Array.from({ length: 8 }, (_, k) => new T.Vector3(...['x', 'y', 'z'].map((a, n) => box[k >> n & 1 ? 'max' : 'min'][a]))) };
  });
  let most = 0;
  poses.forEach((pose, k) => {
    pose();
    perf.root.updateMatrixWorld(true);
    const hips = perf.bones[perf.rig.hips].getWorldPosition(new T.Vector3());
    for (const { root, corners } of boxes) for (const c of corners) {
      const p = c.clone().applyMatrix4(root.matrixWorld);
      most = Math.max(most, Math.abs(p.y - high));
      for (const v of views) most = Math.max(most, Math.abs(middles ? p.dot(v.right) - middles(v, k) : p.clone().sub(hips).dot(v.right)) / wide);
    }
  });
  return Math.min(most * 1.04, WIDEST * perf.height);
}

/** Both hands or both feet: the bones they are drawn around and how far around. The camera stands on the outer side. */
function ends(T, perf, what) {
  const [limb, part] = what === 'hands' ? ['arm', 'fingers'] : ['leg', 'toes'];
  return ['L', 'R'].flatMap(S => {
    const { end, toe = -1 } = perf.rig.limbs[`${limb}${S}`] || {};
    if (end === undefined) return [];
    const bones = [...new Set([end, ...(toe >= 0 ? [toe] : []), ...(perf.partBones[`${part}${S}`] || []).map(n => perf.names.indexOf(n))])];
    return [{ S, bones, half: Math.max(0.07 * perf.height, 1.35 * Math.max(...bones.map(i => perf.restWorld[i].distanceTo(perf.restWorld[end])))) }];
  });
}

/** The figure at every moment of the sheet from the front, from the side and its face, as arrays for take_sheet.py; for a
 *  closer look its hands or feet instead: the left one, then the right one, from the front and from the outer side; or
 *  its face alone, straight and half turned. `ask.floor`: no face, and the floor is drawn under the feet. */
export function pictures(T, it, ask, from, to, things = [], shown = []) {
  const { perf } = it, film = inVideo(it) || (t => t), look = drawn([perf.root, ...things]), bare = !look.materials.some(m => !m.of), times = moments(to - from, ask.moments).map(t => t + from), sharp = 2;
  // a feeling is looked at where it is held and a blow where it lands, or they would fall between the even moments
  const free = new Set(times.keys());
  for (const second of [...shown, ...it.doc.layers.filter(l => l.on && l.feel).map(({ feel: f }) => f.at + f.len / 2)]) {
    if (!free.size) break;
    const at = Math.min(to, Math.max(from, second)), near = [...free].reduce((n, i) => (Math.abs(times[i] - at) < Math.abs(times[n] - at) ? i : n));
    times[near] = at; free.delete(near);
  }
  times.sort((a, b) => a - b);
  const only = ask.closeup === 'face', close = ask.closeup && !only ? ends(T, perf, ask.closeup) : [];
  if (only && (bare || !perf.faceSpot())) throw new Error('closeup: у персонажа нет ни форм лица, ни головы с поверхностью');
  if (ask.closeup && !only && close.length < 2) throw new Error(`closeup: у персонажа не найдены ${ask.closeup === 'hands' ? 'кисти' : 'стопы'}`);
  const row = ask.row * sharp, small = Math.round(ask.row / 2) * sharp, one = close.length ? small : only ? row : Math.round(ask.row * 0.95) * sharp, spot = bare || ask.floor ? null : perf.faceSpot();
  const pose = t => perf.pose(t, it.doc, it.sources), { up, views } = sides(T, perf, perf.frontIn(pose, times)), own = sides(T, perf).views, h = perf.height, lies = longOf(perf), out = [], shots = [], half = Math.max(h * 0.71, lies.reach * 1.06 * row / one, reachOut(T, perf, things, views, times.map(t => () => pose(t)), h * 0.56, one / row));
  const track = it.sources.face, measureVolume = volumeOf(it.doc).some(s => s.psd === true);
  for (const t of times) {
    pose(t);
    perf.root.updateMatrixWorld(true);
    const at = i => perf.bones[i].getWorldPosition(new T.Vector3()), shot = { frame: Math.round(t * rateOf(it)), time: round(t, 4), film_s: round(film(t), 4), lines: [] };
    const turn = spot && perf.lookTurn(spot.bone), to = v => v.clone().applyQuaternion(turn), ofFace = k => ({ middle: perf.bones[spot.bone].localToWorld(spot.at.clone()), up: to(up), half: spot.size * k });
    const cameras = only ? [0, 0.7].map(a => ({ ...ofFace(0.72), ...Object.fromEntries(['way', 'right'].map(k => [k, to(own[0][k].clone().applyAxisAngle(up, a))])) })) : close.length ? close.flatMap(({ S, bones, half }) => {
      const middle = bones.reduce((sum, i) => sum.add(at(i)), new T.Vector3()).divideScalar(bones.length), out = S === 'L' ? -1 : 1;
      return [views[0], { way: views[1].way.clone().multiplyScalar(out), right: views[1].right.clone().multiplyScalar(out) }].map(v => ({ ...v, middle, half, near: half }));
    }) : views.map(v => ({ ...v, middle: middleOf(T, perf, lies).setY(h * 0.56), half }));
    const tall = close.length ? small : row;
    if (bare) {
      const w = one / sharp, high = tall / sharp;
      shot.lines = cameras.map(v => perf.parentOf.flatMap((p, i) => (p < 0 ? [] : [[p, i].flatMap(k => { const d = at(k).sub(v.middle), s = high / 2 / v.half; return [round(w / 2 + d.dot(v.right) * s, 1), round(high / 2 - d.y * s, 1)]; })])));
    } else {
      shape(T, look);
      for (const v of cameras) out.push(picture(look, { up, ...v }, one, tall));
      if (spot && !only) out.push(picture(look, { ...ofFace(0.62), way: to(own[0].way), right: to(own[0].right) }, small, small));
    }
    if (track?.at) shot.face = facePlace(track, Math.round(t * track.fps));
    if (measureVolume) shot.volume = volumeReport(perf).map(joint => ({ ...joint }));
    shots.push(shot);
  }
  if (!bare) writeFileSync(join(ask.out, 'pictures.bin'), Buffer.concat(out.map(a => Buffer.from(a.buffer))));
  return { row: ask.row, sharp, wide: one / sharp, ...(ask.floor ? { floor: round(ask.row / 2 + h * 0.56 * ask.row / 2 / half, 1) } : {}), face: spot && !only ? small / sharp : 0, ...(only ? { views: ['лицо прямо', 'лицо вполоборота'] } : {}), close: close.length ? { hands: 'кисть', feet: 'стопа' }[ask.closeup] : '', bare, shots, materials: look.materials };
}

const CALM = 0.6;         // seconds to each side the camera of the film smooths its way over
const STILL = 0.6;        // a figure that goes no farther than this many of its heights is watched by a camera that stands

/** The way of the camera along `right`: it stands while the figure keeps to its place, else goes after it without its shaking. */
function wayOf(row, fps, h) {
  const low = Math.min(...row), high = Math.max(...row), side = Math.round(CALM * fps);
  if (high - low <= STILL * h) return row.map(() => (low + high) / 2);
  // as far to one side as to the other: at the ends a camera that looked past them would fall behind who runs
  return row.map((_, i) => { const far = Math.min(side, i, row.length - 1 - i); let s = 0; for (let k = i - far; k <= i + far; k += 1) s += row[k]; return s / (2 * far + 1); });
}

/** Every frame of the clip from the front and from the side, for the film: `reel.bin` and what take_sheet.py has to know of it.
 *  `ask.cuts` — the seconds other movements begin at: the camera goes over to them at once. */
export function reel(T, it, ask, from, to, things = [], tell = () => {}) {
  const { perf } = it, film = inVideo(it) || (t => t), look = drawn([perf.root, ...things]), h = perf.height, fps = rateOf(it), { long, at } = outTime(it.doc, from, to);
  if (!look.materials.some(m => !m.of)) return null;
  const sharp = 2, tall = ask.reel, wide = Math.round(tall * 0.95 / 2) * 2, count = Math.round(long * fps) + 1, times = Array.from({ length: count }, (_, k) => at(Math.min(long, k / fps))), pose = t => { perf.pose(t, it.doc, it.sources); perf.root.updateMatrixWorld(true); };
  const { up, views } = sides(T, perf, perf.frontIn(pose, times)), lies = longOf(perf), hips = times.map(t => { pose(t); return middleOf(T, perf, lies); }), cuts = [...new Set([0, ...(ask.cuts || []).map(t => Math.round((t - from) * fps)), count])],
    ways = new Map(views.map(v => [v.name, cuts.slice(1).flatMap((end, n) => wayOf(hips.slice(cuts[n], end).map(p => p.dot(v.right)), fps, h))])), high = h * 0.56;
  const strays = Math.max(...views.flatMap(v => hips.map((p, k) => Math.abs(p.dot(v.right) - ways.get(v.name)[k])))), half = Math.max(h * 0.71 + strays, (lies.reach * 1.06 + strays) * tall / wide, reachOut(T, perf, things, views, times.map(t => () => pose(t)), high, wide / tall, (v, k) => ways.get(v.name)[k]));
  const file = openSync(join(ask.out, 'reel.bin'), 'w'), shots = [];
  try {
    times.forEach((t, k) => {
      pose(t);
      shape(T, look);
      const shot = { frame: Math.round(t * fps), film_s: round(film(t), 4), across: [] };
      for (const v of views) {
        const middle = v.right.clone().multiplyScalar(ways.get(v.name)[k]).addScaledVector(v.way, hips[k].dot(v.way)).setY(high);
        writeSync(file, packed(picture(look, { up, ...v, middle, half }, wide * sharp, tall * sharp)));
        shot.across.push(round(ways.get(v.name)[k]));
      }
      shots.push(shot);
      if (k % 10 === 0) tell(k / count);
    });
  } finally { closeSync(file); }
  return { fps, sharp, wide, tall, half: round(half, 4), floor: round(tall / 2 + high * tall / 2 / half, 1), shots, materials: look.materials };
}
