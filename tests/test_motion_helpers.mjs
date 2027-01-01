// Helper bones a clip holds (pieces of a twist, volumes at a joint) go with a joint the bench has turned, by the rule read off the clip itself.
import test from 'node:test';
import assert from 'node:assert/strict';
import { figure, laid, T, walker } from './motion_man.mjs';
const B = '../src/buildbible/extensions/motion_studio/ui/bench/';
const { Performer } = await import(`${B}performer.mjs`), { bake, bear, lay } = await import(`${B}take.mjs`), { newLayer } = await import(`${B}doc.mjs`), { blendMotion } = await import(`${B}motion-blend.mjs`), { correctAnatomy } = await import(`${B}joint-limits.mjs`), { slideAt } = await import(`${B}helpers.mjs`);

const RAD = Math.PI / 180, FPS = 30, LONG = 2;
const about = (v, degrees) => new T.Quaternion().setFromAxisAngle(v, degrees * RAD);
const apart = (a, b) => a.angleTo(b) / RAD;

/** The man with helper bones on his left forearm and the clip of a rig that counts them: the hand is turned by `twist(t)` round the forearm
 *  after it is bent by `bend(t)`, and the rig gives the pieces their shares of the twist. Every number here is of the rig, none of the bench.
 *  `left(t)` — a piece was forgotten there and stands at rest. `aside(t, turn)` — how far the volume at the wrist goes from its place, `turn` is that of the hand;
 *  `swings(t)` — and the strap. */
async function armed({ twist = t => 60 * Math.sin(Math.PI * t), bend = t => 35 * Math.sin(2 * Math.PI * t), fold = 0.5, left = () => false, aside = null, swings = null } = {}) {
  const { root, rig, bones } = await figure(), { lower, end } = rig.limbs.armL, forearm = bones[lower], line = bones[end].position.clone().normalize();
  const add = (name, at, turn) => { const b = new T.Bone(); b.name = name; b.position.copy(bones[end].position).multiplyScalar(at); b.quaternion.copy(turn); forearm.add(b); return b; };
  const lying = new T.Quaternion().setFromUnitVectors(new T.Vector3(0, 1, 0), line);
  // two pieces of the twist, a volume at the wrist that goes half the way of the hand, and a strap, which swings as it likes
  const own = [add('piece_a', 0.3, lying), add('piece_b', 0.8, lying), add('wrist_out', 1, about(new T.Vector3(1, 0, 0), 70)), add('strap', 0.5, about(new T.Vector3(0, 0, 1), 20))];
  forearm.updateMatrixWorld(true);
  const mesh = []; root.traverse(o => { if (o.isSkinnedMesh) mesh.push(o); });
  for (const m of mesh) { const all = [...m.skeleton.bones, ...own]; m.bind(new T.Skeleton(all, [...m.skeleton.boneInverses, ...own.map(b => b.matrixWorld.clone().invert())]), m.bindMatrix); }
  const perf = new Performer(T, root), hand = perf.rig.limbs.armL.end, rest = n => perf.rest[perf.byName.get(n)].q, n = LONG * FPS, times = Array.from({ length: n + 1 }, (_, f) => f / FPS);
  const side = new T.Vector3(1, 0, 0).applyQuaternion(perf.rest[hand].q).projectOnPlane(line).normalize(), flat = side.clone().cross(line);  // what this rig tells the twist by, and what the hand bends round
  const handed = (turn, lean) => about(line, turn).multiply(about(side, lean)).multiply(about(flat, lean * fold));
  const want = {
    hand: t => handed(twist(t), bend(t)), wrist_out: t => about(line, twist(t)).slerp(handed(twist(t), bend(t)), 0.5),
    piece_a: t => about(line, twist(t) / 3), piece_b: t => about(line, left(t) ? 0 : twist(t) * 2 / 3),
    strap: t => about(side, 25 * Math.sin(9 * t) + 10 * Math.cos(23 * t)) };
  const track = (bone, name, turn) => new T.QuaternionKeyframeTrack(`${bone}.quaternion`, times, times.flatMap(t => turn(t).multiply(rest(name)).toArray()));
  const tracks = Object.entries(want).map(([k, turn]) => (k === 'hand' ? track(perf.bones[hand].name, perf.names[hand], turn) : track(k, k, turn)));
  for (const [name, by] of Object.entries({ wrist_out: aside, strap: swings })) {
    if (by) tracks.push(new T.VectorKeyframeTrack(`${name}.position`, times, times.flatMap(t => perf.rest[perf.byName.get(name)].p.clone().add(by(t, want.hand(t))).toArray())));
  }
  const it = laid(perf, LONG, tracks);
  const turned = name => { const i = perf.byName.get(name); return perf.bones[i].quaternion.clone().multiply(perf.rest[i].q.clone().invert()); };
  return { it, perf, hand, line, twist, bend, want, handed, turned };
}
/** A layer that turns one bone by the same turn through the whole clip, over what the clip has. */
function put(it, name, turn) {
  const e = new T.Euler().setFromQuaternion(turn), layer = newLayer('Правки'), v = [e.x, e.y, e.z].map(x => x / RAD);
  layer.bones[name] = { r: [{ t: 0, v }, { t: LONG, v }] };
  it.doc.layers.push(layer);
  return layer;
}

test('the shares of the rig are read off its clip, and a bone with a will of its own is no helper', async () => {
  const { it, perf } = await armed(), told = Object.fromEntries(it.sources.helpers.rules.map(r => [perf.names[r.i], r]));
  assert.deepEqual(Object.keys(told).sort(), ['piece_a', 'piece_b', 'wrist_out']);
  for (const [name, twist, lean] of [['piece_a', 1 / 3, 0], ['piece_b', 2 / 3, 0], ['wrist_out', 1, 0.5]]) {
    assert.ok(Math.abs(told[name].twist - twist) < 0.02, `${name}: ${told[name].twist}`);
    assert.ok(Math.abs(told[name].lean - lean) < 0.02, `${name}: ${told[name].lean}`);
  }
});

test('a clip nobody has corrected plays as it came', async () => {
  const { it, perf, want, turned } = await armed();
  for (let t = 0; t <= LONG; t += 0.13) {
    const f = Math.round(t * FPS) / FPS;
    perf.pose(f, it.doc, it.sources);
    for (const name of ['piece_a', 'piece_b', 'wrist_out', 'strap']) assert.ok(apart(turned(name), want[name](f)) < 0.01, `${name} at ${f}`);
  }
});

test('a hand turned on the bench takes the pieces along by their shares, over the whole clip', async () => {
  const { it, perf, hand, line, twist, bend, want, handed, turned } = await armed(), own = perf.rest[hand].q;
  // −50° round the forearm: for the rig the twist is then less by 50
  const more = -50;
  for (let f = 0; f <= LONG * FPS; f += 4) {
    const t = f / FPS, now = want.hand(t).multiply(own), goal = about(line, more).multiply(now);
    it.doc.layers = [];
    put(it, perf.names[hand], now.clone().invert().multiply(goal));
    perf.pose(t, it.doc, it.sources);
    assert.ok(apart(perf.bones[hand].quaternion, goal) < 0.01);
    assert.ok(apart(turned('piece_a'), about(line, (twist(t) + more) / 3)) < 1, `a third at ${t}: ${apart(turned('piece_a'), about(line, (twist(t) + more) / 3))}`);
    assert.ok(apart(turned('piece_b'), about(line, (twist(t) + more) * 2 / 3)) < 1, `two thirds at ${t}`);
    assert.ok(apart(turned('wrist_out'), about(line, twist(t) + more).slerp(handed(twist(t) + more, bend(t)), 0.5)) < 1, `half the way of the hand at ${t}`);
    assert.ok(apart(turned('strap'), want.strap(t)) < 0.01, 'the strap is not touched');
  }
});

test('a small correction moves them a little: nothing leaps when a layer comes in', async () => {
  const { it, perf, hand, line, want } = await armed(), t = 0.5, own = perf.rest[hand].q, now = want.hand(t).multiply(own);
  let last = null, first = null;
  for (let by = 0; by <= 24; by += 0.5) {
    it.doc.layers = [];
    put(it, perf.names[hand], now.clone().invert().multiply(about(line, by)).multiply(now));
    perf.pose(t, it.doc, it.sources);
    const q = perf.bones[perf.byName.get('piece_b')].quaternion.clone();
    if (last) assert.ok(apart(last, q) < 0.8, `at ${by}°: ${apart(last, q)}`);
    first = first || q;
    last = q;
  }
  assert.ok(Math.abs(apart(first, last) - 16) < 1, `two thirds of 24°, not ${apart(first, last)}`);
});

test('what a person has put on a helper itself stays on it', async () => {
  const { it, perf, hand, line, twist, want, turned } = await armed(), t = 0.5, now = want.hand(t).multiply(perf.rest[hand].q), by = about(new T.Vector3(1, 0, 0), 12);
  put(it, perf.names[hand], now.clone().invert().multiply(about(line, 45)).multiply(now));
  put(it, 'piece_a', by);
  perf.pose(t, it.doc, it.sources);
  const goal = about(line, (twist(t) + 45) / 3).multiply(perf.rest[perf.byName.get('piece_a')].q).multiply(by);
  assert.ok(apart(perf.bones[perf.byName.get('piece_a')].quaternion, goal) < 1);
  assert.ok(turned('piece_a').w < 1);
});

test('a wrung hand is brought within its limits with its forearm: no piece is left wrung or leaps', async () => {
  // the hand goes to 170° and holds there; the limit of people is 105° inwards and 120° outwards
  const far = t => 170 * Math.min(1, Math.max(0, Math.min(t, LONG - t) * 2)), { it, perf, line } = await armed({ twist: far, bend: () => 0 });
  const told = correctAnatomy(it);
  assert.ok(told.before > 20 && told.after === 0, JSON.stringify({ before: told.before, after: told.after }));
  const at = name => perf.bones[perf.byName.get(name)].quaternion.clone().multiply(perf.rest[perf.byName.get(name)].q.clone().invert()), round = q => Math.abs(2 * Math.atan2(line.dot(new T.Vector3(q.x, q.y, q.z)), q.w) / RAD);
  perf.pose(LONG / 2, it.doc, it.sources);
  const hand = round(at(perf.names[perf.rig.limbs.armL.end])), two = round(at('piece_b'));
  assert.ok(hand < 125, `the hand is at ${hand}`);
  assert.ok(Math.abs(two - hand * 2 / 3) < 1.5, `two thirds of ${hand} is not ${two}`);
  const jerks = perf.check(it.doc, it.sources, LONG, FPS).marks.filter(m => /^Рывок/.test(m.text));
  assert.deepEqual(jerks.map(m => m.text), []);
});

test('the file that goes out has the pieces where the screen shows them', async () => {
  const { it, perf, hand, line, twist, want } = await armed(), now = want.hand(0.5).multiply(perf.rest[hand].q);
  put(it, perf.names[hand], now.clone().invert().multiply(about(line, 60)).multiply(now));
  const { baked, touched } = bake(it, 'move');
  assert.ok(touched.has('piece_a') && touched.has('piece_b') && !touched.has('strap'), [...touched].join());
  const f = 15, q = new T.Quaternion().fromArray(baked.tracks.find(t => t.name === 'piece_b').rotation, 4 * f);
  const there = about(line, (twist(f / FPS) + 60) * 2 / 3).multiply(perf.rest[perf.byName.get('piece_b')].q);
  assert.ok(apart(q, there) < 1.5, `${apart(q, there)}`);
});

test('a bone the laws of the rig count is theirs', async () => {
  const { it, perf, hand, line, want, turned } = await armed(), t = 0.5, now = want.hand(t).multiply(perf.rest[hand].q);
  perf.laws = { names: new Set(['piece_a']), apply() {} };
  put(it, perf.names[hand], now.clone().invert().multiply(about(line, 45)).multiply(now));
  perf.pose(t, it.doc, it.sources);
  assert.ok(apart(turned('piece_a'), want.piece_a(t)) < 0.01);
  assert.ok(apart(turned('piece_b'), want.piece_b(t)) > 20);
});

/** A volume that stands off the wrist and goes half the way of the hand, in a rig with a taste of its own: a little more when it bends one way. */
const OFF = new T.Vector3(0.012, 0.004, 0.02), halfway = (t, turn) => OFF.clone().applyQuaternion(new T.Quaternion().slerp(turn, 0.5)).sub(OFF).multiplyScalar(1 + 0.3 * turn.x);

test('a volume that goes aside when the joint bends goes aside on the bench too, and in the file', async () => {
  const { it, perf, hand, line, twist, bend, want, handed } = await armed({ aside: halfway, swings: t => new T.Vector3(0.02 * Math.sin(9 * t), 0.01 * Math.cos(23 * t), 0) }), own = perf.rest[hand].q;
  const pad = perf.byName.get('wrist_out'), strap = perf.byName.get('strap'), goes = (i, by) => perf.bones[i].position.distanceTo(perf.rest[i].p.clone().add(by));
  assert.deepEqual(it.sources.helpers.slides.map(s => perf.names[s.i]), ['wrist_out'], 'the strap goes as it likes');
  let most = 0;
  for (let f = 0; f <= LONG * FPS; f += 4) {
    const t = f / FPS, now = want.hand(t).multiply(own), turn = handed(twist(t) * 0.5, bend(t) * -0.6);
    it.doc.layers = [];
    perf.pose(t, it.doc, it.sources);
    assert.ok(goes(pad, halfway(t, want.hand(t))) < 1e-6, 'a clip nobody has corrected plays as it came');
    put(it, perf.names[hand], now.clone().invert().multiply(turn).multiply(own));
    perf.pose(t, it.doc, it.sources);
    most = Math.max(most, halfway(t, turn).distanceTo(halfway(t, want.hand(t))));
    assert.ok(goes(pad, halfway(t, turn)) < 0.0012, `at ${t} the volume is ${1000 * goes(pad, halfway(t, turn))} mm from where the rig puts it`);
  }
  assert.ok(most > 0.008, `it had ${1000 * most} mm to go`);
  const t = 0.5, now = want.hand(t).multiply(own), turn = handed(twist(t) * 0.5, 0);
  it.doc.layers = [];
  put(it, perf.names[hand], now.clone().invert().multiply(turn).multiply(own));
  const { baked, touched } = bake(it, 'move'), out = new T.Vector3().fromArray(baked.tracks.find(x => x.name === 'wrist_out').translation, 3 * t * FPS);
  assert.ok(touched.has('wrist_out') && !touched.has('strap'));
  assert.ok(out.distanceTo(perf.rest[pad].p.clone().add(halfway(t, turn))) < 0.0012);
  perf.pose(t, it.doc, it.sources);
  assert.ok(goes(strap, new T.Vector3(0.02 * Math.sin(9 * t), 0.01 * Math.cos(23 * t), 0)) < 1e-3, 'nobody has moved the strap');
});

/** The man with a volume at each hip: both hang on the pelvis and go aside as their own leg lifts. `lifts(t, left)` — how far each leg is up; `scale` — of the whole figure. */
async function hipped(lifts, scale = [1, 1, 1]) {
  const { root, rig, bones } = await figure(), over = bones[rig.hips], sides = ['legL', 'legR'], off = new T.Vector3(0.03, 0.05, -0.04);
  const pads = sides.map((id, k) => { const b = new T.Bone(); b.name = `hip_out_${'LR'[k]}`; b.position.copy(bones[rig.limbs[id].upper].position).add(new T.Vector3(k ? -0.06 : 0.06, 0, 0)); over.add(b); return b; });
  root.scale.set(...scale); root.updateMatrixWorld(true);
  const mesh = []; root.traverse(o => { if (o.isSkinnedMesh) mesh.push(o); });
  for (const m of mesh) m.bind(new T.Skeleton([...m.skeleton.bones, ...pads], [...m.skeleton.boneInverses, ...pads.map(b => b.matrixWorld.clone().invert())]), m.bindMatrix);
  const perf = new Performer(T, root), times = Array.from({ length: LONG * FPS + 1 }, (_, f) => f / FPS), legs = sides.map(id => perf.rig.limbs[id].upper), up = by => about(new T.Vector3(1, 0, 0), -by);
  const goes = by => off.clone().applyQuaternion(up(by)).sub(off).multiplyScalar(0.5), tracks = legs.flatMap((i, k) => [
    new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, times.flatMap(t => up(lifts(t, !k)).multiply(perf.rest[i].q).toArray())),
    new T.VectorKeyframeTrack(`${pads[k].name}.position`, times, times.flatMap(t => pads[k].position.clone().add(goes(lifts(t, !k))).toArray()))]);
  return { it: laid(perf, LONG, tracks), perf, legs, pads: pads.map(b => perf.byName.get(b.name)), up };
}

test('a volume at a hip goes with its own leg, also where both legs went alike in the clip', async () => {
  for (const lifts of [t => 50 * Math.sin(Math.PI * t / LONG) ** 2, (t, left) => 35 * Math.sin(Math.PI * t * 2) * (left ? 1 : -1)]) {
    const { it, perf, legs, pads, up } = await hipped(lifts), { slides } = it.sources.helpers;
    assert.deepEqual(slides.map(s => [s.i, s.by]).sort(), pads.map((p, k) => [p, legs[k]]).sort());
    for (const k of [0, 1]) {
      it.doc.layers = [];
      perf.pose(0.6, it.doc, it.sources);
      const was = pads.map(p => perf.bones[p].position.clone()), q = perf.rest[legs[k]].q;
      put(it, perf.names[legs[k]], q.clone().invert().multiply(up(20)).multiply(q));
      perf.pose(0.6, it.doc, it.sources);
      const gone = pads.map((p, n) => 1000 * perf.bones[p].position.distanceTo(was[n]));
      assert.ok(gone[k] > 2 && gone[1 - k] < 0.01, `one leg is turned, the volumes go ${gone} mm`);
    }
  }
});

test('a figure that is mirrored whole has its volumes too', async () => {
  for (const scale of [[-1, 1, 1], [1, 1, -1]]) assert.equal((await hipped(t => 50 * Math.sin(Math.PI * t / LONG) ** 2, scale)).it.sources.helpers.slides.length, 2, String(scale));
});

test('a limb that goes right over to the other side takes its volume along without a leap', () => {
  const leans = new T.Vector3(0, -1, 0), k = [0, 1, 2].map(row => Array.from({ length: 9 }, (_, n) => 0.03 * Math.cos(row * 5 + n * 3))), slide = { leans, k, low: Array(12).fill(-9), high: Array(12).fill(9) };
  for (const way of [[1, 0, 0], [0.2, 0, 1]]) {
    let was = null;
    for (let by = 150; by <= 210; by += 1) {
      const now = slideAt(T, slide, about(new T.Vector3(...way).normalize(), by));
      assert.ok(!was || now.distanceTo(was) < 0.006, `at ${by}° it leaps by ${1000 * now.distanceTo(was || now)} mm`);
      was = now;
    }
  }
});

test('past the turns the clips have shown a volume goes no farther', async () => {
  const { it, perf, hand, line, want } = await armed({ aside: halfway }), pad = perf.byName.get('wrist_out'), far = Math.max(...Array.from({ length: 61 }, (_, f) => halfway(0, want.hand(f / FPS)).length()));
  for (const by of [90, 180, 270]) {
    const now = want.hand(0.5).multiply(perf.rest[hand].q);
    it.doc.layers = [];
    put(it, perf.names[hand], now.clone().invert().multiply(about(new T.Vector3(1, 1, 0).normalize(), by)).multiply(now));
    perf.pose(0.5, it.doc, it.sources);
    assert.ok(perf.bones[pad].position.distanceTo(perf.rest[pad].p) < 2 * far, `turned by ${by}° it is ${1000 * perf.bones[pad].position.distanceTo(perf.rest[pad].p)} mm away, in the clip at most ${1000 * far}`);
  }
});

test('a clip of a figure without helpers costs nothing and changes nothing', async () => {
  const perf = await figure(), it = laid(perf, 1, [new T.QuaternionKeyframeTrack(`${perf.bones[perf.rig.limbs.armL.end].name}.quaternion`, [0, 1], [...perf.rest[perf.rig.limbs.armL.end].q.toArray(), ...perf.rest[perf.rig.limbs.armL.end].q.toArray()])]);
  assert.deepEqual(it.sources.helpers.list, []);
  assert.deepEqual(it.sources.helpers.rules, []);
  assert.deepEqual(it.sources.helpers.slides, []);
});

/** What a bone is turned by from rest, in a pose of this assembly. */
const posed = (perf, it, t, name) => { perf.pose(t, it.doc, it.sources); const i = perf.byName.get(name); return perf.bones[i].quaternion.clone().multiply(perf.rest[i].q.clone().invert()); };
/** The layer that turns the hand by `by` degrees round the forearm at every moment (in the axes of the forearm, over what the clip has). */
const roundBy = (it, perf, hand, line, was, by) => { it.doc.layers = []; put(it, perf.names[hand], was.clone().invert().multiply(about(line, by)).multiply(was)); };

test('a key put on a led helper that nobody has turned changes nothing, and a turn by hand is kept as it is', async () => {
  const { it, perf, hand, line, want } = await armed(), t = 0.5, was = want.hand(t).multiply(perf.rest[hand].q), i = perf.byName.get('piece_a'), mine = newLayer('Правки');
  roundBy(it, perf, hand, line, was, 45);
  it.doc.layers.push(mine);
  const before = posed(perf, it, t, 'piece_a');
  for (let k = 0; k < 2; k += 1) {
    perf.pose(t, it.doc, it.sources);
    perf.keep([i], t, it.doc, it.sources, mine, 0.2, LONG);
    assert.ok(apart(before, posed(perf, it, t, 'piece_a')) < 0.05, `after key ${k + 1}: ${apart(before, posed(perf, it, t, 'piece_a'))}`);
  }
  const goal = perf.bones[i].quaternion.clone().multiply(about(new T.Vector3(1, 0, 0), 20));
  perf.bones[i].quaternion.copy(goal);
  perf.keep([i], t, it.doc, it.sources, mine, 0.2, LONG);
  perf.pose(t, it.doc, it.sources);
  assert.ok(apart(perf.bones[i].quaternion, goal) < 0.05, `the bone went ${apart(perf.bones[i].quaternion, goal)} away from the handle`);
});

test('a part blended in from another clip brings its helpers once', async () => {
  const { it, perf, hand, line, want } = await armed({ twist: t => 30 * Math.sin(Math.PI * t), bend: t => 10 * Math.sin(Math.PI * t) }), times = [0, LONG], clip = new T.AnimationClip('other', LONG, [[perf.names[hand], 90], ['piece_a', 30], ['piece_b', 60], ['wrist_out', 90]].map(([name, by]) => new T.QuaternionKeyframeTrack(`${perf.bones[perf.byName.get(name)].name}.quaternion`, times,
    times.flatMap(() => about(line, by).multiply(perf.rest[perf.byName.get(name)].q).toArray()))));
  const part = perf.rig.parts.find(p => p.bones.includes(hand)).id;
  it.doc.layers = [];
  const { layer } = blendMotion({ perf, doc: it.doc, sources: it.sources }, { source: perf.source(clip), base: [0.2, 1, 1.8], donor: [0, 1, LONG], parts: [part], weight: 1, fps: FPS, duration: LONG });
  assert.ok(layer.bones[perf.names[hand]] && !layer.bones.piece_a && !layer.bones.piece_b, Object.keys(layer.bones).join());
  assert.ok(apart(posed(perf, it, 1, perf.names[hand]), about(line, 90)) < 0.1);
  assert.ok(apart(posed(perf, it, 1, 'piece_b'), about(line, 60)) < 1, `${apart(posed(perf, it, 1, 'piece_b'), about(line, 60))}`);
  assert.ok(apart(posed(perf, it, 0.1, 'piece_b'), want.piece_b(0.1)) < 0.05);
});

test('a part blended in from another clip brings the turn of a volume that only goes aside with the hand', async () => {
  const swings = t => new T.Vector3(0.02 * Math.sin(9 * t), 0.01 * Math.cos(23 * t), 0), { it, perf, hand, line } = await armed({ aside: halfway, swings }), pad = perf.byName.get('wrist_out'), own = about(new T.Vector3(1, 0, 0), 85);
  // in this clip the volume goes aside with the hand and turns as it likes
  const src = it.sources.base, track = src.clip.tracks.find(t => t.name === 'wrist_out.quaternion'), at = new T.Quaternion();
  track.times.forEach((t, f) => about(new T.Vector3(0, 1, 0), 30 * Math.sin(7 * t) + 9 * Math.cos(19 * t)).multiply(perf.rest[pad].q).toArray(track.values, 4 * f));
  const fresh = laid(perf, LONG, src.clip.tracks);
  assert.deepEqual([fresh.sources.helpers.of([hand], true).includes(pad), fresh.sources.helpers.of([hand]).includes(pad)], [false, true]);
  const clip = new T.AnimationClip('other', LONG, [[hand, about(line, 20)], [pad, own]].map(([i, q]) => new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, [0, LONG], [0, 1].flatMap(() => at.copy(q).multiply(perf.rest[i].q).toArray()))));
  const { layer } = blendMotion({ perf, doc: fresh.doc, sources: fresh.sources }, { source: perf.source(clip), base: [0.2, 1, 1.8], donor: [0, 1, LONG], parts: [perf.rig.parts.find(p => p.bones.includes(hand)).id], weight: 1, fps: FPS, duration: LONG });
  assert.ok(layer.bones.wrist_out, Object.keys(layer.bones).join());
  assert.ok(apart(posed(perf, fresh, 1, 'wrist_out'), own) < 0.1, `${apart(posed(perf, fresh, 1, 'wrist_out'), own)}° from the other clip`);
});

test('the rules are of the clip: another clip laid on the same figure takes nothing from it', async () => {
  const { it, perf, hand, line, want } = await armed(), t = 0.5, was = want.hand(t).multiply(perf.rest[hand].q);
  roundBy(it, perf, hand, line, was, 45);
  const before = posed(perf, it, t, 'piece_b'), out = [...bake(it, 'a').touched].sort();
  const other = { file: it.file, perf };
  lay(T, other, { key: 'x', place: 'file', path: 'x.glb', name: 'x.glb', root: perf.root, clips: [] }, new T.AnimationClip('bare', 1, [new T.QuaternionKeyframeTrack(`${perf.bones[hand].name}.quaternion`, [0, 1], [...perf.rest[hand].q.toArray(), ...perf.rest[hand].q.toArray()])]));
  perf.pose(0, other.doc, other.sources);
  assert.ok(apart(before, posed(perf, it, t, 'piece_b')) < 1e-3);
  assert.deepEqual([...bake(it, 'a').touched].sort(), out);
});

test('joints that are told after the clip was opened have their helpers too', async () => {
  const { it, perf } = await armed(), { rig } = perf;
  perf.rig = { ...rig, limbs: {} };
  assert.deepEqual(it.sources.helpers.rules, []);
  perf.rig = rig;
  assert.equal(it.sources.helpers.rules.length, 3);
});

test('a twist that goes over half a round does not throw the pieces back', async () => {
  // as the clip holds it: the hand goes round to 240° and back, a third and two thirds of it on the pieces
  const far = t => 240 * Math.sin(Math.PI * t / LONG), { it, perf, hand, line, want } = await armed({ twist: far, bend: () => 0 });
  assert.ok(it.sources.helpers.rules.length === 3);
  let last = null;
  for (let f = 0; f <= LONG * FPS; f += 1) {
    const t = f / FPS;
    roundBy(it, perf, hand, line, want.hand(t).multiply(perf.rest[hand].q), 5);
    const now = posed(perf, it, t, 'piece_a');
    assert.ok(apart(now, about(line, (far(t) + 5) / 3)) < 1, `at ${t}: ${apart(now, about(line, (far(t) + 5) / 3))}`);
    if (last) assert.ok(apart(last, now) < 6, `a leap of ${apart(last, now)} at ${t}`);
    last = now;
  }
});

test('a helper left behind for some frames comes to its rule no faster than its joint is turned', async () => {
  const { it, perf, hand, line, twist, want } = await armed({ left: t => Math.abs(t - 0.5) < 0.05 }), t = 0.5, was = want.hand(t).multiply(perf.rest[hand].q);
  const rule = it.sources.helpers.rules.find(r => perf.names[r.i] === 'piece_b');
  assert.ok(Math.abs(rule.twist - 2 / 3) < 0.01, `the forgotten frames spoil the share: ${rule.twist}`);
  let last = posed(perf, it, t, 'piece_b');
  assert.ok(apart(last, new T.Quaternion()) < 0.05);
  for (let by = 1; by <= 60; by += 1) {
    roundBy(it, perf, hand, line, was, by);
    const now = posed(perf, it, t, 'piece_b');
    assert.ok(apart(last, now) < 2, `${by}°: the piece went ${apart(last, now)}`);
    last = now;
  }
  assert.ok(apart(last, about(line, (twist(t) + 60) * 2 / 3)) < 1, 'in the end it is where the rule has it');
});

test('a joint that only bends past a right angle takes its volume half the way, without a leap', async () => {
  const { it, perf, hand, want } = await armed({ twist: () => 0, bend: t => 50 * Math.sin(Math.PI * t), fold: 0 }), t = 0.5, was = want.hand(t), own = perf.rest[hand].q, flat = was.clone(), axis = new T.Vector3(was.x, was.y, was.z).normalize();
  assert.ok(it.sources.helpers.rules.some(r => perf.names[r.i] === 'wrist_out'));
  for (let to = Math.round(2 * Math.acos(flat.w) / RAD); to <= 130; to += 4) {
    it.doc.layers = [];
    put(it, perf.names[hand], was.clone().multiply(own).invert().multiply(about(axis, to)).multiply(own));
    const now = posed(perf, it, t, 'wrist_out');
    assert.ok(apart(now, about(axis, to / 2)) < 1, `${apart(now, about(axis, to / 2))} at ${to}°`);
  }
});

test('a pose that stands still makes no helpers of what hangs nearby', async () => {
  const { it } = await armed({ twist: () => 40, bend: () => 0 });
  assert.deepEqual(it.sources.helpers.rules.map(r => r.i), []);
});

test('a piece from elsewhere that holds nothing for the helpers takes them with the hand', async () => {
  const { it, perf, hand, line, twist, want } = await armed(), part = perf.rig.partOf[hand], name = perf.bones[hand].name, t = 1;
  const clip = new T.AnimationClip('piece', LONG, [new T.QuaternionKeyframeTrack(`${name}.quaternion`, [0, LONG], [0, LONG].flatMap(() => about(line, -60).multiply(perf.rest[hand].q).toArray()))]);
  it.doc.strips = [{ id: 's', part, at: 0.3, len: 1.4, from: 0, rate: 1, loop: false, fadeIn: 0.2, fadeOut: 0.2, on: true }];
  it.sources.strips.set('s', perf.source(clip));
  assert.ok(apart(posed(perf, it, t, perf.names[hand]), about(line, -60)) < 0.1);
  assert.ok(apart(posed(perf, it, t, 'piece_b'), about(line, -40)) < 1, `${apart(posed(perf, it, t, 'piece_b'), about(line, -40))}`);
  assert.ok(apart(posed(perf, it, 0.1, 'piece_b'), want.piece_b(0.1)) < 0.05 && twist(1));
  assert.ok(bake(it, 'x').touched.has('piece_b'));
});

test('a clip put upright takes the volume at the knee along, on the screen and in the file', async () => {
  // he walks all the time on bent knees; the volume at the knee goes half the way of the shin, as his rig counts it
  const walk = await walker({ low: 0.16 }), { root } = walk.perf, { upper, lower } = walk.perf.rig.limbs.legL, shin = walk.perf.bones[lower].name, rest = walk.perf.rest[lower].q, back = rest.clone().invert();
  walk.perf.bones.forEach((b, i) => { b.position.copy(walk.perf.rest[i].p); b.quaternion.copy(walk.perf.rest[i].q); });
  const knee = new T.Bone(), one = new T.Quaternion(), half = q => one.clone().slerp(q.clone().multiply(back), 0.5);
  knee.name = 'knee_out'; knee.position.copy(walk.perf.rest[lower].p);
  walk.perf.bones[upper].add(knee);
  root.updateMatrixWorld(true);
  root.traverse(m => { if (m.isSkinnedMesh) m.bind(new T.Skeleton([...m.skeleton.bones, knee], [...m.skeleton.boneInverses, knee.matrixWorld.clone().invert()]), m.bindMatrix); });
  const perf = new Performer(T, root), { clip } = walk.raw, bend = clip.tracks.find(t => t.name === `${shin}.quaternion`);
  const it = laid(perf, clip.duration, [...clip.tracks, new T.QuaternionKeyframeTrack('knee_out.quaternion', bend.times, Array.from(bend.times, (_, k) => half(new T.Quaternion().fromArray(bend.values, 4 * k)).toArray()).flat())]);
  const at = (t, name) => { perf.pose(t, it.doc, it.sources); return perf.bones[perf.byName.get(name)].quaternion.clone(); }, name = perf.names[perf.rig.limbs.legL.lower];
  assert.ok(it.stance?.knee > 5, `his knees are bent: ${JSON.stringify(it.stance?.knee)}`);
  const before = at(1, name);
  it.doc.stance = { legs: 1 };
  bear(T, it);
  assert.ok(apart(before, at(1, name)) > 5, 'the knee is straighter now');
  for (let t = 0; t < 2; t += 0.17) assert.ok(apart(at(t, 'knee_out'), half(at(t, name))) < 0.5, `at ${t}: ${apart(at(t, 'knee_out'), half(at(t, name)))}`);
  const { touched } = bake(it, 'x');
  for (const n of [name, 'knee_out', perf.names[perf.rig.limbs.legR.upper]]) assert.ok(touched.has(n), `${n} goes out as the file had it`);
});

test('a limb from another clip takes a helper of another part of the body, and overlaid pieces are measured once', async () => {
  const { it, perf, hand, line } = await armed(), part = perf.rig.partOf[hand], i = perf.byName.get('piece_b'), t = 1, turned = (name, by) => new T.QuaternionKeyframeTrack(`${perf.bones[perf.byName.get(name)].name}.quaternion`, [0, LONG], [0, LONG].flatMap(() => about(line, by).multiply(perf.rest[perf.byName.get(name)].q).toArray()));
  const strip = (id, more) => ({ id, part, at: 0.3, len: 1.4, from: 0, rate: 1, loop: false, fadeIn: 0.2, fadeOut: 0.2, on: true, ...more }), bare = perf.source(new T.AnimationClip('bare', LONG, [turned(perf.names[hand], -60)])), full = perf.source(new T.AnimationClip('full', LONG, [turned(perf.names[hand], -60), turned('piece_b', -40)]));
  // the strip holds the piece, but lays only its own part of the body
  const own = perf.rig.partOf[i];
  perf.rig.partOf[i] = 'other';
  it.doc.strips = [strip('a')];
  it.sources.strips.set('a', full);
  assert.ok(apart(posed(perf, it, t, 'piece_b'), about(line, -40)) < 1, `${apart(posed(perf, it, t, 'piece_b'), about(line, -40))}`);
  perf.rig.partOf[i] = own;
  // a piece made anew that holds the helper, over one that does not
  it.doc.strips = [strip('a'), strip('b', { at: 0.5, len: 1, meet: true })];
  it.sources.strips.set('a', bare).set('b', full);
  perf.pose(t, it.doc, it.sources);
  let asked = 0;
  const { _read } = perf;
  perf._read = function (src, ...rest) { asked += Number(src === full); return _read.call(this, src, ...rest); };
  perf.pose(t, it.doc, it.sources);
  const once = asked;
  perf.pose(t, it.doc, it.sources);
  delete perf._read;
  assert.ok(once <= 12 && asked === 2 * once, `the piece is read ${once} times a pose`);
});
