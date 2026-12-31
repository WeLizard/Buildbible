// A foot that stands lies on the floor with its whole sole, whoever it was filmed on; hands that meet or are at the head stay so.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, man, onAndOn, walker } from './motion_man.mjs';
const { carryClip } = await import('../src/buildbible/extensions/motion_studio/ui/bench/carry.mjs');
const { askewStands, laidFlat, level, standsOf, toeDown } = await import('../src/buildbible/extensions/motion_studio/ui/bench/ground.mjs');
const { newDoc } = await import('../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs');
const { inspect } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');
const { makePiece, windowOf } = await import('../src/buildbible/extensions/motion_studio/piece_make.mjs');

const RAD = Math.PI / 180, V = (...a) => new T.Vector3(...a), FRONT = V(0, 0, 1);
/** A foot turned from its rest: its toe `up`, its left side `aside`, looking `to` the left, degrees. */
const foot = ({ up = 0, aside = 0, to = 0 }) => new T.Quaternion().setFromEuler(new T.Euler(-up * RAD, to * RAD, aside * RAD, 'YXZ'));
const askewOf = q => V(0, 1, 0).applyQuaternion(q).angleTo(V(0, 1, 0)) / RAD, pitchOf = q => Math.asin(FRONT.clone().applyQuaternion(q).y) / RAD, sideOf = q => Math.asin(V(1, 0, 0).applyQuaternion(q).y) / RAD;
const crooked = marks => marks.filter(m => ['heel', 'toe', 'edge'].includes(m.kind));

test('a standing sole a little askew lies flat and looks where it looked', () => {
  for (const how of [{ up: 5 }, { up: -5 }, { aside: 12 }, { up: 4, aside: -10, to: 30 }]) {
    const flat = laidFlat(T, foot(how), FRONT), way = FRONT.clone().applyQuaternion(flat);
    assert.ok(askewOf(flat) < 0.5, `${JSON.stringify(how)}: ${askewOf(flat)}`);
    assert.ok(Math.abs(Math.atan2(way.x, way.z) / RAD - (how.to || 0)) < 2);
  }
});

test('a foot that rolls over its toe or its heel goes on so, only its side comes down', () => {
  for (const up of [-35, 20]) {
    const got = laidFlat(T, foot({ up, aside: 12 }), FRONT);
    assert.ok(Math.abs(pitchOf(got) - up) < 3, `${up} became ${pitchOf(got)}`);
    assert.ok(Math.abs(sideOf(got)) < 1.5, `the side is still up by ${sideOf(got)}`);
  }
  assert.ok(Math.abs(sideOf(laidFlat(T, foot({ aside: 60 }), FRONT)) - 60) < 1, 'the foot of one who lies on his side stays on its edge');
});

test('the toe of a foot on its ball stays on the floor and does not break', () => {
  const heelUp = foot({ up: -40 }), far = foot({ up: -80 });
  assert.ok(askewOf(toeDown(T, heelUp, heelUp, FRONT)) < 0.5);
  assert.ok(toeDown(T, far, far, FRONT).angleTo(far) / RAD < 60.5);
  assert.ok(toeDown(T, foot({ up: 20 }), foot({ up: 20 }), FRONT).angleTo(foot({ up: 20 })) < 1e-6, 'on the heel the toe goes with the foot');
  assert.ok(askewOf(level(T, foot({ up: 30, aside: 20 }))) < 1e-3);
});

test('a foot that stands crooked is told of, one that lands, leaves, stands on its toes or lies is not', () => {
  const rows = (turn, more = {}) => Array.from({ length: 60 }, (_, f) => ({ turn: turn(f), low: 0, shin: 1, slip: 0, ...more })), of = list => askewStands(T, list, FRONT, { height: 1.8, fps: FPS }).map(m => m.kind);
  assert.deepEqual(of(rows(() => foot({ up: 7 }))), ['heel']);
  assert.deepEqual(of(rows(() => foot({ up: -7 }))), ['toe']);
  assert.deepEqual(of(rows(() => foot({ aside: 12 }))), ['edge']);
  assert.deepEqual(of(rows(() => foot({}))), []);
  assert.deepEqual(of(rows(f => foot({ up: Math.max(0, 25 - f * 5) }))), [], 'a heel that lands');
  assert.deepEqual(of(rows(() => foot({ up: -30 }))), [], 'on the toes on purpose');
  assert.deepEqual(of(rows(() => foot({ up: 60 }), { shin: 0.1 })), [], 'he lies');
  assert.deepEqual(of(rows(() => foot({ up: 7 }), { low: 0.3 })), [], 'in the air');
  assert.deepEqual(of(rows(() => foot({ up: 7 }), { slip: 1 })), [], 'carried');
});

test('one who gathers speed on the spot has a pace of his own at every step', () => {
  const paces = [0.6, 1, 1.5, 2.1], rows = [[], []], n = 20;
  let z = [0, 0];
  paces.forEach((v, k) => { for (let f = 0; f < n; f += 1) [0, 1].forEach(i => { const down = k % 2 === i; z[i] += (down ? -v : v) / FPS; rows[i].push({ point: V(0, 0, z[i]), lift: down ? 0 : 0.15 }); }); });
  const found = standsOf(T, rows.map((r, i) => ({ id: 'legL legR'.split(' ')[i], rows: r })), Array.from({ length: n * 4 }, () => V()), { height: 1.8, fps: FPS, duration: 4 * n / FPS });
  const goes = found.grounds.sort((a, b) => a.a - b.a).map(g => -g.goes[2]);
  assert.equal(goes.length, 4);
  goes.forEach((v, k) => assert.ok(Math.abs(v - paces[k]) < 0.25, `${v} for ${paces[k]}`));
});

/** The clip of one figure on another one: what the look-over says of it and how askew each foot is by frame. */
async function carriedOn(it, change = () => {}) {
  const to = await figure();
  change(to);
  const clip = carryClip(T, it.perf, it.sources.base.clip, to, FPS), sources = { base: to.source(clip), strips: new Map() }, doc = newDoc(), long = clip.duration;
  const ends = [to.rig.limbs.legL.end, to.rig.limbs.legR.end], turn = i => to.bones[i].getWorldQuaternion(new T.Quaternion()).multiply(to.restTurn[i].clone().invert());
  const soles = Array.from({ length: Math.round(long * FPS) }, (_, f) => { to.pose(f / FPS, doc, sources, false); return ends.map(i => ({ askew: askewOf(turn(i)), pitch: pitchOf(turn(i)), y: to.bones[i].getWorldPosition(V()).y - to.restWorld[i].y })); });
  return { to, clip, sources, doc, soles, marks: to.check(doc, sources, long, FPS).marks };
}

test('a movement whose feet were measured on their heels stands on whole soles', async () => {
  for (const tilt of [-8, 8]) {  // the toe up, the heel up: + bends ahead
    const it = await man(2, () => [0, 0, 0], { LeftFoot: () => tilt * RAD, RightFoot: () => tilt * RAD });
    assert.deepEqual([...new Set(crooked(inspect(it)).map(m => m.kind))], [tilt < 0 ? 'heel' : 'toe']);
    const { soles, marks } = await carriedOn(it);
    assert.deepEqual(crooked(marks), []);
    assert.ok(soles.every(s => s.every(x => x.askew < 1.5 && Math.abs(x.y) < 0.01)), 'flat, and as high as at rest');
  }
});

test('a walk keeps its steps: the feet stand where they stood and none of them slides', async () => {
  const { marks, soles } = await carriedOn(await walker());
  assert.deepEqual(marks.filter(m => ['slide', 'sink', 'heel', 'toe', 'edge', 'jump'].includes(m.kind)).map(m => m.text), []);
  assert.ok(Math.max(...soles.map(s => s[0].y)) > 0.05, 'and they still leave the floor');
});

test('a low moving foot turns smoothly when its sole needs more room', async () => {
  const fps = 60, tilt = () => 45 * RAD;
  const it = await man(1, t => [0, 0.09 * Math.sin(2 * Math.PI * t), 0], { LeftFoot: tilt, RightFoot: tilt });
  const to = await figure(), clip = carryClip(T, it.perf, it.sources.base.clip, to, fps);
  for (const limb of [to.rig.limbs.legL, to.rig.limbs.legR]) {
    const name = to.bones[limb.end].name;
    const track = clip.tracks.find(t => t.name === `${name}.quaternion`);
    const turn = frame => new T.Quaternion().fromArray(track.values, 4 * frame);
    const jump = Math.max(...track.times.slice(1).map((_, f) => turn(f).angleTo(turn(f + 1)) / RAD));
    assert.ok(jump < 6, `${name} turned ${jump.toFixed(2)}° in one frame`);
  }
  const sources = { base: to.source(clip), strips: new Map() };
  const sunk = to.check(newDoc(), sources, clip.duration, fps).marks.filter(m => m.kind === 'sink');
  assert.deepEqual(sunk, []);
});

test('a walk that repeats still repeats on another figure: its end is its beginning', async () => {
  // in place and on its way, of a whole number of frames and not
  for (const how of [{ inPlace: true }, {}, { inPlace: true, cycle: 1.013, steps: 2 }, { inPlace: true, speed: 3.4, cycle: 20 / FPS, on: 0.35, steps: 3 }]) {
    const { to, clip, sources, doc, marks } = await carriedOn(await walker(how)), of = JSON.stringify(how);
    assert.ok(to.repeats(sources, clip.duration), of);
    assert.equal(to.gap, null, of);
    const at = t => { to.pose(t, doc, sources, false); const hips = to.bones[to.rig.hips].getWorldPosition(V()); return [V(0, hips.y, 0), ...['legL', 'legR'].map(l => to.bones[to.rig.limbs[l].end].getWorldPosition(V()).sub(hips))]; };
    const first = at(0), last = at(clip.duration);
    first.forEach((p, i) => assert.ok(p.distanceTo(last[i]) < 0.002, `${of}: ${['the hips', 'the left foot', 'the right foot'][i]} by ${p.distanceTo(last[i])} m`));
    assert.deepEqual(marks.filter(m => ['slide', 'jump', 'seam', 'heel', 'toe', 'edge'].includes(m.kind)).map(m => m.text), [], of);
  }
});

test('a foot of a piece made anew is held at the pace of its own step', async () => {
  const paces = [0.8, 1.4, 2.2], cycle = 32 / FPS, it = await onAndOn(...paces.map(speed => ({ inPlace: true, speed, steps: 2 }))), base = it.sources.base.clip;
  const w = windowOf(it, [2 * cycle * 2 + 0.1, 2 * cycle * 2 + 1.9], { margin: 0, most: 200, least: 5 }), from = Math.round(w.at * FPS), some = (v, k) => v.slice(from * k, (from + w.count) * k);
  // the last and fastest walk made anew, its body swaying: the feet slide
  const tracks = base.tracks.map(t => { const k = t.getValueSize(), v = some(t.values, k); if (k === 3) for (let f = 0; f < w.count; f += 1) v[f * 3] += 0.06 * Math.sin(f / 5); return new t.constructor(t.name, Float32Array.from({ length: w.count }, (_, f) => f / FPS), v); });
  const { held } = makePiece(T, it, { ...w, before: false, after: false }, new T.AnimationClip('anew', (w.count - 1) / FPS, tracks), {});
  assert.ok(held.length > 0);
  for (const pin of held) assert.ok(Math.abs(Math.hypot(pin.drift[0], pin.drift[2]) - 2.2) < 0.35, `goes ${Math.hypot(pin.drift[0], pin.drift[2])} m/s`);
});

test('a limb that is almost straight does not turn over when its bend trembles', async () => {
  const perf = await figure(), arm = perf.rig.limbs.armL, up = perf.bones[arm.upper], low = perf.bones[arm.lower], end = perf.bones[arm.end], at = b => b.getWorldPosition(V());
  // the elbow is bent the wrong way by about ten degrees, a hair more and a hair less, and the hand is asked to stay where it is
  const turnAt = bend => {
    perf.bones.forEach((b, i) => { b.quaternion.copy(perf.rest[i].q); }); perf.root.updateMatrixWorld(true);
    const along = at(low).sub(at(up)).normalize(), wrong = V(0, 1, 0).cross(along).cross(along).normalize();
    for (const s of [1, -1]) {  // whichever way is against the joint
      perf.bones.forEach((b, i) => { b.quaternion.copy(perf.rest[i].q); }); perf.root.updateMatrixWorld(true);
      const straight = new T.Quaternion().setFromUnitVectors(at(end).sub(at(low)).normalize(), along);
      perf._spin(low, new T.Quaternion().setFromAxisAngle(wrong.clone().multiplyScalar(s), bend * RAD).multiply(straight));
      const before = low.getWorldQuaternion(new T.Quaternion());
      perf.solveLimb(arm, at(end));
      const got = up.getWorldQuaternion(new T.Quaternion());
      if (low.getWorldQuaternion(new T.Quaternion()).angleTo(before) > 0.05) return got;
    }
    return up.getWorldQuaternion(new T.Quaternion());
  };
  for (let bend = 4; bend < 16; bend += 0.25) assert.ok(turnAt(bend).angleTo(turnAt(bend + 0.25)) / RAD < 6, `a jump at ${bend}°: ${turnAt(bend).angleTo(turnAt(bend + 0.25)) / RAD}`);
});
