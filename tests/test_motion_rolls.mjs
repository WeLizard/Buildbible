// A movement from another skeleton on a figure with helper bones: the roll of the arms and legs is shared out by its own pieces.
import test from 'node:test';
import assert from 'node:assert/strict';
import { figure, T } from './motion_man.mjs';
const B = '../src/buildbible/extensions/motion_studio/ui/bench/';
const { Performer } = await import(`${B}performer.mjs`), { bake, frozenParts, lay, sourceOf } = await import(`${B}take.mjs`), { carryClip } = await import(`${B}carry.mjs`), { newDoc, newLayer } = await import(`${B}doc.mjs`), { rolledIn, rollsOf } = await import(`${B}rolls.mjs`), { bendOf, hingeOf } = await import(`${B}anatomy.mjs`);
const RAD = Math.PI / 180, FPS = 30, LONG = 2, about = (v, by) => new T.Quaternion().setFromAxisAngle(v, by * RAD);

/** The man with pieces on his left arm: `where` — [name, 'upper' | 'lower', place along it, what it hangs on, how far off the line it lies]. The skin of the
 *  bone is dealt among them by place. `limb` — another limb; `far` — the bone itself holds the skin at its far end; `on` — { upper | lower: the piece the next joint hangs on }. */
async function pieced(where, { limb = 'armL', far = false, on: hung = {} } = {}) {
  const { root, rig, bones } = await figure(), l = rig.limbs[limb], own = [], at = i => bones[i].getWorldPosition(new T.Vector3());
  root.updateMatrixWorld(true);
  for (const [name, what, s, on, off = 0] of where) {
    const [a, b] = what === 'upper' ? [l.upper, l.lower] : [l.lower, l.end], over = on === 'beside' ? bones[a].parent : on === 'above' ? bones[l.upper] : on ? own.find(x => x.name === on) : bones[a], bone = new T.Bone(), side = at(b).sub(at(a)).cross(new T.Vector3(1, 1, 1)).normalize();
    bone.name = name; over.add(bone); bone.position.copy(over.worldToLocal(at(a).lerp(at(b), s).addScaledVector(side, off))); bone.updateMatrixWorld(true); own.push(Object.assign(bone, { place: [a, b, s] }));
  }
  for (const [what, name] of Object.entries(hung)) own.find(x => x.name === name).attach(bones[what === 'upper' ? l.lower : l.end]);
  const mesh = []; root.traverse(o => { if (o.isSkinnedMesh) mesh.push(o); });
  for (const m of mesh) {
    const all = [...m.skeleton.bones, ...own], { skinIndex: J, skinWeight: W } = m.geometry.attributes, joints = new Uint16Array(4 * J.count), weights = new Float32Array(4 * J.count);
    for (let k = 0; k < J.count; k += 1) for (let c = 0; c < 4; c += 1) { joints[4 * k + c] = J.getComponent(k, c); weights[4 * k + c] = W.getComponent(k, c); }
    for (const from of [l.upper, l.lower]) {
      const mine = m.skeleton.bones.indexOf(bones[from]), list = [[mine, far ? 1 : 0], ...own.filter(b => b.place[0] === from).map(b => [all.indexOf(b), b.place[2]])].sort((x, y) => x[1] - y[1]), a = at(from), line = at(from === l.upper ? l.lower : l.end).sub(a);
      if (mine < 0 || list.length < 2) continue;
      for (let k = 0; k < J.count; k += 1) {
        const slots = [0, 1, 2, 3].map(c => 4 * k + c), held = slots.find(c => joints[c] === mine && weights[c] > 0), free = slots.find(c => !(weights[c] > 0));
        if (held === undefined) continue;
        const s = Math.min(list.at(-1)[1], Math.max(list[0][1], m.getVertexPosition(k, new T.Vector3()).applyMatrix4(m.matrixWorld).sub(a).dot(line) / line.lengthSq())), n = Math.max(1, list.findIndex(x => x[1] >= s)), part = (s - list[n - 1][1]) / (list[n][1] - list[n - 1][1]), w = weights[held];
        if (free === undefined) { joints[held] = list[part > 0.5 ? n : n - 1][0]; continue; }
        joints[held] = list[n - 1][0]; weights[held] = w * (1 - part); joints[free] = list[n][0]; weights[free] = w * part;
      }
    }
    Object.assign(m.geometry.attributes, { skinIndex: new T.BufferAttribute(joints, 4), skinWeight: new T.BufferAttribute(weights, 4) });
    m.bind(new T.Skeleton(all, [...m.skeleton.boneInverses, ...own.map(b => b.matrixWorld.clone().invert().multiply(bones[b.place[0]].matrixWorld).multiply(m.skeleton.boneInverses[m.skeleton.bones.indexOf(bones[b.place[0]])]))]), m.bindMatrix);
  }
  return new Performer(T, root);
}
const THREE_PIECES = [['piece_a', 'lower', 1 / 3], ['piece_b', 'lower', 2 / 3], ['piece_c', 'lower', 0.95]];
/** A movement of the plain man: his left arm rolls by `arm(t)` and his left hand by `hand(t)` round the lines they go along, the elbow bends by `bend(t)` and the hand by `fold(t)`. `limb` — another limb. */
async function rolling({ arm = () => 0, hand = () => 0, bend = () => 0, fold = () => 0, who = 'man', limb = 'armL' }) {
  const { root } = await figure({ who }), perf = new Performer(T, root), l = perf.rig.limbs[limb], times = Array.from({ length: LONG * FPS + 1 }, (_, f) => f / FPS);
  const line = (i, k) => perf.restWorld[k].clone().sub(perf.restWorld[i]).normalize(), held = (i, world) => perf.restTurn[perf.parentOf[i]].clone().invert().multiply(world).multiply(perf.restTurn[i]);
  const hinge = line(l.upper, l.lower).cross(new T.Vector3(0, 0, l.kind === 'leg' ? -1 : 1)).normalize(), track = (i, turn) => new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, times.flatMap(t => held(i, turn(t)).toArray()));
  return { perf, clip: new T.AnimationClip('roll', LONG, [track(l.upper, t => about(line(l.upper, l.lower), arm(t))), track(l.lower, t => about(hinge, bend(t))), track(l.end, t => about(hinge, fold(t)).multiply(about(line(l.lower, l.end), hand(t))))]) };
}
/** How far a bone is rolled in the world round the line of the bone `i` → `k`, seen from where the bone `from` has gone. */
const rolled = (perf, i, [a, b], from) => {
  const line = perf.restWorld[b].clone().sub(perf.restWorld[a]).normalize(), q = perf.turnOf(from).invert().multiply(perf.turnOf(i));
  const v = 2 * Math.atan2(line.x * q.x + line.y * q.y + line.z * q.z, q.w) / RAD; return v - 360 * Math.round(v / 360);
};
/** The left arm of that movement goes down by so many degrees besides. */
function lowered({ perf, clip }, by) {
  const i = perf.rig.limbs.armL.upper, side = new T.Vector3(0, 0, 1).applyQuaternion(perf.restTurn[perf.parentOf[i]].clone().invert()), { values } = clip.tracks.find(t => t.name === `${perf.bones[i].name}.quaternion`);
  for (let k = 0; k < values.length; k += 4) new T.Quaternion().fromArray(values, k).premultiply(about(side, -by)).toArray(values, k);
  return { perf, clip };
}
/** The movement lies in a file of another skeleton: another figure of the workshop. */
function opened(to, { perf, clip }, clips = []) {
  const file = { key: 'from', place: 'figures', path: 'from.glb', name: 'from.glb', stamp: 1, root: perf.root, clips: [clip], perf }, me = { key: 'me', place: 'figures', path: 'me.glb', name: 'me.glb', stamp: 1, root: to.root, clips };
  const it = { file: me, baseFile: me, perf: to, sources: {}, doc: {} };
  lay(T, it, file, clip); it.doc.stance = {};
  assert.ok(it.sources.base.carried, 'it is another skeleton');
  return it;
}
const poseAt = (perf, clip, t) => { perf.pose(t, newDoc(), { base: perf.source(clip), strips: new Map() }, false); };

test('the roll of a hand in a movement from elsewhere goes along the whole forearm, whatever its pieces are called', async () => {
  const to = await pieced(THREE_PIECES), { perf, clip } = await rolling({ hand: t => 80 * Math.sin(Math.PI * t) }), made = carryClip(T, perf, clip, to, FPS), l = to.rig.limbs.armL;
  for (const t of [0.5, 1.5]) {
    poseAt(to, made, t);
    const whole = rolled(to, l.end, [l.lower, l.end], l.lower), parts = THREE_PIECES.map(([n]) => rolled(to, to.byName.get(n), [l.lower, l.end], l.lower) / whole);
    assert.ok(Math.abs(Math.abs(whole) - 80) < 3, `the hand: ${whole}`);
    parts.forEach((v, i) => assert.ok(Math.abs(v - [0.38, 0.76, 1][i]) < 0.12, `${t}: ${parts}`));
  }
});

test('the roll of an upper arm is taken off the shoulder when its pieces hold it to the elbow, and the arm stands as it stood', async () => {
  const three = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95]], turn = { arm: t => 90 * Math.sin(Math.PI * t / 2), bend: () => 60 };
  const [to, bare] = [await pieced(three), new Performer(T, (await figure()).root)], { perf, clip } = await rolling(turn), l = to.rig.limbs.armL, up = to.parentOf[l.upper];
  const [made, plain] = [to, bare].map(p => carryClip(T, perf, clip, p, FPS));
  poseAt(to, made, 1); poseAt(bare, plain, 1);
  assert.ok(Math.abs(rolled(bare, l.upper, [l.upper, l.lower], up)) > 80, 'nobody takes the roll off a bone without pieces');
  assert.ok(Math.abs(rolled(to, l.upper, [l.upper, l.lower], up)) < 2);
  const parts = three.map(([n]) => rolled(to, to.byName.get(n), [l.upper, l.lower], up));
  parts.forEach((v, i) => assert.ok(Math.abs(Math.abs(v) - 90 * [0.38, 0.76, 1][i]) < 11, String(parts)));
  for (const i of [l.lower, l.end]) {
    assert.ok(to.bones[i].getWorldPosition(new T.Vector3()).distanceTo(bare.bones[i].getWorldPosition(new T.Vector3())) < 1e-4);
    assert.ok(to.turnOf(i).angleTo(bare.turnOf(i)) < 1e-3);
  }
});

test('a piece at the shoulder holds the roll back when the bone itself goes to the elbow', async () => {
  const to = await pieced([['up_a', 'upper', 0.2]], { far: true }), { perf, clip } = await rolling({ arm: t => 90 * Math.sin(Math.PI * t / 2) }), made = carryClip(T, perf, clip, to, FPS), l = to.rig.limbs.armL, up = to.parentOf[l.upper];
  poseAt(to, made, 1);
  const own = rollsOf(T, to).bones.map(i => to.names[i]);
  assert.deepEqual(own, ['up_a']);
  const [bone, piece] = [l.upper, to.byName.get('up_a')].map(i => Math.abs(rolled(to, i, [l.upper, l.lower], up)));
  assert.ok(bone > 85 && piece < bone - 15, `${bone} ${piece}`);
});

test('what is fastened to the arm goes as the skin under it', async () => {
  const to = await pieced([['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95]]), l = to.rig.limbs.armL, strap = (name, s) => { const b = new T.Bone(); b.name = name; b.position.copy(to.rest[l.lower].p).multiplyScalar(s); to.bones[l.upper].add(b); };
  strap('elbow_out', 1); strap('strap', 0.5); strap('top', 0);
  const perf = new Performer(T, to.root), { perf: from, clip } = await rolling({ arm: () => 80 }), up = perf.parentOf[l.upper];
  poseAt(perf, carryClip(T, from, clip, perf, FPS), 1);
  const [elbow, strapped, top] = ['elbow_out', 'strap', 'top'].map(n => Math.abs(rolled(perf, perf.byName.get(n), [l.upper, l.lower], up)));
  assert.ok(Math.abs(elbow - 80) < 5 && strapped > 30 && strapped < 60 && top < 3, `${elbow} ${strapped} ${top}`);
});

test('a piece that hangs on a piece has its own share, not the sum of both', async () => {
  const to = await pieced([['piece_a', 'lower', 1 / 3], ['piece_b', 'lower', 0.95, 'piece_a']]), { perf, clip } = await rolling({ hand: () => 80 }), made = carryClip(T, perf, clip, to, FPS), l = to.rig.limbs.armL;
  poseAt(to, made, 1);
  const parts = ['piece_a', 'piece_b'].map(n => Math.abs(rolled(to, to.byName.get(n), [l.lower, l.end], l.lower)));
  assert.ok(parts[0] > 15 && parts[0] < 50 && parts[1] > 65 && parts[1] < 85, String(parts));
});

test('a roll that goes over half a round goes on in the pieces', async () => {
  const to = await pieced(THREE_PIECES), { perf, clip } = await rolling({ hand: t => 100 * t }), made = carryClip(T, perf, clip, to, FPS), piece = made.tracks.find(t => t.name === 'piece_a.quaternion'), q = f => new T.Quaternion().fromArray(piece.values, 4 * f);
  for (let f = 1; f < piece.times.length; f += 1) assert.ok(q(f - 1).angleTo(q(f)) / RAD < 5, `frame ${f}: ${q(f - 1).angleTo(q(f)) / RAD}`);
});

test('a hand folded right over its forearm has no roll to tell, and the pieces do not leap there', async () => {
  const to = await pieced(THREE_PIECES), { perf, clip } = await rolling({ hand: () => 70, fold: t => 100 * t }), made = carryClip(T, perf, clip, to, FPS);
  for (const [name] of THREE_PIECES) {
    const { values, times } = made.tracks.find(t => t.name === `${name}.quaternion`), q = f => new T.Quaternion().fromArray(values, 4 * f);
    for (let f = 1; f < times.length; f += 1) assert.ok(q(f - 1).angleTo(q(f)) / RAD < 720 / FPS, `${name}, frame ${f}: ${q(f - 1).angleTo(q(f)) / RAD}`);
  }
});

test('the clips of the figure tell its shares better than its skin, and volumes go with the joint', async () => {
  const to = await pieced(THREE_PIECES), l = to.rig.limbs.armL, { perf, clip } = await rolling({ hand: () => 60 }), line = to.rest[l.end].p.clone().normalize();
  const rule = (name, twist, lean) => ({ i: to.byName.get(name), by: l.end, axis: line, side: null, twist, lean, off: 0 });
  const made = carryClip(T, perf, clip, to, FPS, { rules: [rule('piece_a', 0.1, 0), rule('piece_b', 0.5, 0.5)] });
  poseAt(to, made, 1);
  const parts = THREE_PIECES.map(([n]) => Math.abs(rolled(to, to.byName.get(n), [l.lower, l.end], l.lower)));
  assert.ok(Math.abs(parts[0] - 6) < 1 && Math.abs(parts[1] - 30) < 2 && parts[2] > 55, String(parts));
});

test('a volume goes aside with its joint in a movement from elsewhere, as it does in the clips of the figure', async () => {
  const to = await pieced([...THREE_PIECES, ['pad', 'lower', 1, null, 0.02]]), l = to.rig.limbs.armL, pad = to.byName.get('pad'), { perf, clip } = await rolling({ hand: t => 30 * Math.sin(Math.PI * t), fold: t => 50 * Math.sin(2 * Math.PI * t) });
  const rule = { i: pad, by: l.end, axis: to.rest[l.end].p.clone().normalize(), side: null, twist: 1, lean: 1, off: 0 };
  // as if it were fastened to the hand, a hand's breadth from the wrist
  const off = new T.Vector3(0.03, 0.05, -0.02), k = [0, 1, 2].map(row => [0, 1, 2].flatMap(col => [0, 1, 2].map(r => (r === row ? off.getComponent(col) : 0)))), slide = { i: pad, by: l.end, leans: null, k, low: Array(12).fill(-2), high: Array(12).fill(2) };
  const made = carryClip(T, perf, clip, to, FPS, { rules: [rule], slides: [slide] }), plain = carryClip(T, perf, clip, to, FPS, { rules: [rule] });
  let most = 0;
  for (const t of [0, 0.25, 0.7, 1.25, 1.8]) {
    poseAt(to, plain, t);
    assert.ok(to.bones[pad].position.distanceTo(to.rest[pad].p) < 1e-6);
    poseAt(to, made, t);
    const turn = to.bones[l.end].quaternion.clone().multiply(to.rest[l.end].q.clone().invert()), goal = off.clone().applyQuaternion(turn).sub(off);
    most = Math.max(most, goal.length());
    assert.ok(to.bones[pad].position.clone().sub(to.rest[pad].p).distanceTo(goal) < 1e-4, `at ${t}`);
  }
  assert.ok(most > 0.02, `it went only ${1000 * most} mm`);
  assert.ok(made.helpers.slides.includes(slide), 'and whoever turns the hand afterwards knows of it');
});

test('a hand turned on the bench afterwards takes the pieces along, and the file has them so', async () => {
  const to = await pieced(THREE_PIECES), it = opened(to, await rolling({ hand: () => 30, who: 'woman' })), l = to.rig.limbs.armL;
  const seen = () => { to.pose(1, it.doc, it.sources); return [l.end, ...['piece_a', 'piece_b', 'piece_c'].map(n => to.byName.get(n))].map(i => Math.abs(rolled(to, i, [l.lower, l.end], l.lower))); }, [stood, ...before] = seen();
  const line = to.rest[l.end].p.clone().normalize().applyQuaternion(to.rest[l.end].q.clone().invert()), e = new T.Euler().setFromQuaternion(about(line, 40)), v = [e.x, e.y, e.z].map(x => x / RAD), layer = newLayer('Правки');
  layer.bones[to.names[l.end]] = { r: [{ t: 0, v }, { t: LONG, v }] }; it.doc.layers.push(layer);
  const [whole, ...after] = seen();
  assert.ok(Math.abs(whole - stood) > 20, `${stood} → ${whole}`);
  before.forEach((b, i) => assert.ok(Math.abs(after[i] / whole - b / stood) < 0.03, `${i}: ${before} → ${after} of ${whole}`));
  const track = bake(it).baked.tracks.find(t => t.name === 'piece_b'), i = to.byName.get('piece_b'), k = Math.round(track.rotation.length / 4 * 0.5);
  assert.ok(new T.Quaternion().fromArray(track.rotation, 4 * k).angleTo(to.bones[i].quaternion) / RAD < 1);
});

const stands = (perf, i) => perf.bones[i].getWorldPosition(new T.Vector3());
/** The joints of both stand in the same places and the same ways. */
function alike(a, b, joints, what = '') {
  for (const i of joints) {
    assert.ok(stands(a, i).distanceTo(stands(b, b.byName.get(a.names[i]))) < 2e-4, `${what} ${a.names[i]}: ${stands(a, i).distanceTo(stands(b, b.byName.get(a.names[i])))}`);
    assert.ok(a.turnOf(i).angleTo(b.turnOf(b.byName.get(a.names[i]))) < 2e-3, `${what} ${a.names[i]} is turned`);
  }
}
const plain = async () => new Performer(T, (await figure()).root);

test('a bone beside the line of the limb goes round it with the skin it holds', async () => {
  const to = await pieced([...THREE_PIECES, ['bump', 'lower', 0.5, null, 0.03]]), { perf, clip } = await rolling({ hand: () => 80 }), l = to.rig.limbs.armL, made = carryClip(T, perf, clip, to, FPS), i = to.byName.get('bump');
  poseAt(to, made, 1);
  const turn = rolled(to, i, [l.lower, l.end], l.lower), line = to.restWorld[l.end].clone().sub(to.restWorld[l.lower]).normalize(), due = to.restWorld[i].clone().sub(to.restWorld[l.lower]).applyQuaternion(about(line, turn)).applyQuaternion(to.turnOf(l.lower)).add(stands(to, l.lower));
  assert.ok(Math.abs(turn) > 25 && stands(to, i).distanceTo(due) < 1e-4, `${turn}°, off by ${stands(to, i).distanceTo(due)}`);
  const it = opened(to, await rolling({ hand: () => 80, who: 'woman' })), file = bake(it).baked.tracks.find(t => t.name === 'bump');
  to.pose(1, it.doc, it.sources);
  assert.ok(file.translation && new T.Vector3().fromArray(file.translation, 3 * Math.round(file.translation.length / 6)).distanceTo(to.bones[i].position) < 1e-3, 'the file has the place too');
});

test('pieces that hang beside the arm and not on it go with it', async () => {
  const to = await pieced([['up_a', 'upper', 1 / 3, 'beside'], ['up_b', 'upper', 2 / 3, 'beside'], ['up_c', 'upper', 0.95, 'beside']]), l = to.rig.limbs.armL, { perf, clip } = lowered(await rolling({ arm: t => 90 * Math.sin(Math.PI * t / 2), bend: () => 60 }), 50);
  const bare = await plain(), up = to.parentOf[l.upper]; poseAt(to, carryClip(T, perf, clip, to, FPS), 1); poseAt(bare, carryClip(T, perf, clip, bare, FPS), 1);
  alike(to, bare, [l.lower, l.end]);
  [[1 / 3, 0.38], [2 / 3, 0.76], [0.95, 1]].forEach(([s, part], k) => {
    const i = to.byName.get(['up_a', 'up_b', 'up_c'][k]);
    assert.ok(stands(to, i).distanceTo(stands(to, l.upper).lerp(stands(to, l.lower), s)) < 1e-4, `${k} has stayed behind by ${stands(to, i).distanceTo(stands(to, l.upper).lerp(stands(to, l.lower), s))}`);
    const d = Math.abs(rolled(to, i, [l.upper, l.lower], l.upper)); assert.ok(Math.abs(d - 90 * part) < 12, `${k}: ${d}`);
  });
  assert.ok(up >= 0);
});

test('a bone that keeps the elbow full and hangs on the upper arm does not go with the forearm, nor does what it hangs on', async () => {
  const to = await pieced([['up_a', 'upper', 1 / 3], ['up_b', 'upper', 0.9], ['elbow', 'lower', 0.02, 'up_b'], ...THREE_PIECES]), l = to.rig.limbs.armL, { perf, clip } = await rolling({ arm: () => 60, bend: () => 80, hand: () => 60 });
  poseAt(to, carryClip(T, perf, clip, to, FPS), 1);
  const [elbow, over] = ['elbow', 'up_b'].map(n => to.byName.get(n));
  assert.ok(to.bones[elbow].quaternion.angleTo(to.rest[elbow].q) < 1e-3 && to.bones[elbow].position.distanceTo(to.rest[elbow].p) < 1e-4 && to.bones[over].position.distanceTo(to.rest[over].p) < 1e-4);
  assert.ok(to.turnOf(over).angleTo(to.turnOf(l.lower)) / RAD > 50, 'the forearm is bent from it');
});

test('a joint that hangs on a piece, on the line or off it, stands as the movement has it', async () => {
  for (const off of [0, 0.02]) {
    const to = await pieced([['up_a', 'upper', 1 / 3], ['up_b', 'upper', 0.9, null, off], ['low_a', 'lower', 1 / 3], ['low_b', 'lower', 0.9, null, off]], { on: { upper: 'up_b', lower: 'low_b' } }), bare = await plain(), l = to.rig.limbs.armL;
    assert.equal(to.names[to.parentOf[l.lower]], 'up_b');
    const { perf, clip } = await rolling({ arm: t => 70 * t, hand: t => 40 * t, bend: t => 50 * t });
    const [a, b] = [to, bare].map(p => carryClip(T, perf, clip, p, FPS));
    for (const t of [0.5, 1, 1.5]) {
      poseAt(to, a, t); poseAt(bare, b, t); alike(to, bare, [l.lower, l.end], `${off} ${t}`);
      const [up, low] = [Math.abs(rolled(to, to.byName.get('up_a'), [l.upper, l.lower], to.parentOf[l.upper])), Math.abs(rolled(to, to.byName.get('low_a'), [l.lower, l.end], l.lower))];
      assert.ok(up > 20 * t && up < 40 * t && low > 10 * t && low < 24 * t, `${t}: ${up} ${low}`);
    }
  }
});

test('the legs share out their roll too, and the foot stands as it stood', async () => {
  const three = (what, n) => [[`${n}_a`, what, 1 / 3], [`${n}_b`, what, 2 / 3], [`${n}_c`, what, 0.95]], to = await pieced([...three('upper', 'th'), ...three('lower', 'sh')], { limb: 'legL' }), bare = await plain(), l = to.rig.limbs.legL;
  const { perf, clip } = await rolling({ arm: t => 30 * t, hand: t => 20 * t, bend: t => 35 * t, limb: 'legL' }), [a, b] = [to, bare].map(p => carryClip(T, perf, clip, p, FPS));
  poseAt(to, a, 1.5); poseAt(bare, b, 1.5);
  alike(to, bare, [l.lower, l.end, l.toe]);
  const shares = (n, [i, k], from) => ['a', 'b', 'c'].map(x => Math.abs(rolled(to, to.byName.get(`${n}_${x}`), [i, k], from))), th = shares('th', [l.upper, l.lower], to.parentOf[l.upper]), sh = shares('sh', [l.lower, l.end], l.lower);
  assert.ok(Math.abs(rolled(to, l.upper, [l.upper, l.lower], to.parentOf[l.upper])) < 3 && Math.abs(rolled(bare, l.upper, [l.upper, l.lower], to.parentOf[l.upper])) > 30);
  assert.ok(th[0] > 10 && th[0] < th[1] && th[1] < th[2] && Math.abs(th[2] - 45) < 8, String(th));
  assert.ok(sh[0] > 5 && sh[0] < sh[1] && sh[1] < sh[2] && Math.abs(sh[2] - 30) < 8, String(sh));
});

test('the way a figure stands while it is read tells nothing: the same movement comes out', async () => {
  const where = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 0.95], ...THREE_PIECES], { perf, clip } = await rolling({ arm: () => 50, hand: () => 60, bend: () => 70 }), [calm, moved] = [await pieced(where), await pieced(where)], l = moved.rig.limbs.armL;
  moved.bones[l.lower].quaternion.multiply(about(new T.Vector3(0, 0, 1), 100)); moved.bones[l.upper].quaternion.multiply(about(new T.Vector3(1, 0, 0), 70)); moved.root.updateMatrixWorld(true);
  const [a, b] = [calm, moved].map(p => carryClip(T, perf, clip, p, FPS));
  assert.deepEqual(a.tracks.map(t => t.name), b.tracks.map(t => t.name));
  a.tracks.forEach((t, k) => t.values.forEach((v, n) => assert.ok(Math.abs(v - b.tracks[k].values[n]) < 1e-5, `${t.name} ${n}`)));
});

test('an arm the bench moves aside to keep the hand out of the body bends round the elbow it has', async () => {
  const where = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95], ...THREE_PIECES], to = await pieced(where), bare = await plain(), l = to.rig.limbs.armL;
  for (const [arm, bend, low, moved] of [[45, 0, 60, 0.1], [45, 100, 60, 0.015], [-45, 60, 90, 0.02]]) {  // the hand goes into the belly
    const { perf, clip } = lowered(await rolling({ arm: () => arm, bend: () => bend }), low), [a, b] = [to, bare].map(p => carryClip(T, perf, clip, p, FPS));
    poseAt(to, a, 1); poseAt(bare, b, 1); poseAt(perf, clip, 1); alike(to, bare, [l.lower, l.end], `${arm} ${bend}`);
    assert.ok(stands(bare, l.end).distanceTo(stands(perf, l.end)) > moved, `the hand has been moved: ${stands(bare, l.end).distanceTo(stands(perf, l.end))}`);
  }
});

test('where the pieces have the roll of the arm, the forearm tells which way the elbow looks', async () => {
  const to = await pieced([['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95]]), bare = await plain(), l = to.rig.limbs.armL, { perf, clip } = await rolling({ arm: () => 80, bend: () => 60 });
  poseAt(to, carryClip(T, perf, clip, to, FPS), 1); poseAt(bare, carryClip(T, perf, clip, bare, FPS), 1);
  const [a, b] = [[to, l], [bare, bare.rig.limbs.armL]].map(([p, limb]) => bendOf(T, p, limb));
  assert.ok(b.back < 10 && Math.abs(a.back - b.back) < 3 && Math.abs(a.angle - b.angle) < 0.1, `${a.back} ${b.back}`);
});

test('where a piece only holds the shoulder back, the elbow goes with the bone itself and not with the piece or the palm', async () => {
  const to = await pieced([['piece', 'upper', 0.05]], { far: true }), l = to.rig.limbs.armL, back = to.restTurn.map(q => q.clone().invert());
  const line = (a, b) => to.restWorld[b].clone().sub(to.restWorld[a]).normalize().applyQuaternion(back[a]), rest = to.bones.map(b => b.quaternion.clone());
  const axis = hingeOf(T, to, l).applyQuaternion(to.turnOf(l.upper).invert());
  for (const palm of [-90, -40, 0, 40, 90]) for (const bend of [3, 50]) {
    to.bones.forEach((b, i) => b.quaternion.copy(rest[i]));
    to.bones[l.upper].quaternion.multiply(about(line(l.upper, l.lower), 60)); to.bones[to.byName.get('piece')].quaternion.premultiply(about(to.rest[l.lower].p.clone().normalize(), -60));
    to.bones[l.lower].quaternion.multiply(about(new T.Vector3(0, -1, 0).applyQuaternion(back[l.lower]), bend)).multiply(about(line(l.lower, l.end), palm)); to.root.updateMatrixWorld(true);
    const off = hingeOf(T, to, l).angleTo(axis.clone().applyQuaternion(to.turnOf(l.upper))) / RAD;
    assert.ok(off < 0.1, `the palm at ${palm}°, bent by ${bend}°: the axis is ${off}° off`);
  }
});

test('the piece at the elbow is asked also where the bone has a good part of the roll and another piece holds the shoulder back', async () => {
  const to = await pieced([['back', 'upper', 0.05], ['half', 'upper', 0.5], ['whole', 'upper', 0.95]]), l = to.rig.limbs.armL, line = to.restWorld[l.lower].clone().sub(to.restWorld[l.upper]).normalize(), rest = to.bones.map(b => b.quaternion.clone());
  const turn = (i, by) => { const b = to.bones[i]; b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(about(line, by)).multiply(to.restTurn[i])); b.updateMatrixWorld(true); }, home = hingeOf(T, to, l);
  for (const own of [0, 0.3, 0.6, 0.8]) for (const roll of [-60, 60, 110]) {
    to.bones.forEach((b, i) => b.quaternion.copy(rest[i])); to.root.updateMatrixWorld(true);
    turn(l.upper, own * roll); for (const [name, s] of [['back', 0], ['half', 0.5], ['whole', 1]]) turn(to.byName.get(name), s * roll); turn(l.lower, roll);
    const off = hingeOf(T, to, l).angleTo(home.clone().applyQuaternion(about(line, roll))) / RAD;
    assert.ok(off < 0.1, `the bone has ${own} of ${roll}°: the axis is ${off}° off`);
  }
});

test('the laws of a rig count its pieces from the roll of the bone: it stays there', async () => {
  const where = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 0.95]], to = await pieced(where), l = to.rig.limbs.armL;
  to.laws = { names: new Set(['up_a', 'up_b']), leads: new Set([to.names[l.upper]]) };
  const r = rollsOf(T, to); assert.ok(!r.bones.some(i => to.names[i].startsWith('up_')), 'the laws lay them');
  to.bones[l.upper].quaternion.multiply(about(to.rest[l.lower].p.clone().normalize(), 50)); to.root.updateMatrixWorld(true);
  const was = to.bones[l.upper].quaternion.clone(); r.apply(0);
  assert.ok(was.angleTo(to.bones[l.upper].quaternion) < 1e-6);
});

/** The movement of the plain man on the man with pieces, his pieces by these shares: a clip of his own. */
function ownClip(to, { perf, clip }, shares) {
  const bare = clip.tracks.map(t => t.clone()), l = to.rig.limbs.armL, hand = bare.find(t => t.name === `${perf.bones[perf.rig.limbs.armL.end].name}.quaternion`), line = to.rest[l.end].p.clone().normalize();
  for (const [name, share] of Object.entries(shares)) bare.push(new T.QuaternionKeyframeTrack(`${name}.quaternion`, hand.times, Array.from(hand.times).flatMap((_, f) => {
    const d = new T.Quaternion().fromArray(hand.values, 4 * f).multiply(to.rest[l.end].q.clone().invert()), turn = 2 * Math.atan2(line.dot(d), d.w) / RAD; return about(line, share * turn).multiply(to.rest[to.byName.get(name)].q).toArray();
  })));
  return new T.AnimationClip('own', clip.duration, bare);
}
test('the shares are read off the clips of the figure, in its own file or in the file of the movement on the stage', async () => {
  const turn = { hand: t => 60 * Math.sin(Math.PI * t) }, shares = { piece_a: 0.1, piece_b: 0.5, piece_c: 0.8 }, from = await rolling({ hand: () => 60, who: 'woman' });
  const seen = (to, src) => { const l = to.rig.limbs.armL; to.pose(1, newDoc(), { base: src, strips: new Map() }, false); return Object.keys(shares).map(n => rolled(to, to.byName.get(n), [l.lower, l.end], l.lower) / rolled(to, l.end, [l.lower, l.end], l.lower)); };
  const fits = list => list.every((v, k) => Math.abs(v - Object.values(shares)[k]) < 0.06), to = await pieced(THREE_PIECES), own = ownClip(to, await rolling(turn), shares), it = opened(to, from, [own]);
  assert.ok(fits(seen(to, it.sources.base)), String(seen(to, it.sources.base)));
  const bare = await pieced(THREE_PIECES), me = { key: 'me', place: 'figures', path: 'me.glb', name: 'me.glb', stamp: 1, root: bare.root, clips: [] }, twin = await pieced(THREE_PIECES), moves = { key: 'moves', place: 'figures', path: 'moves.glb', name: 'moves.glb', stamp: 1, root: twin.root, clips: [ownClip(twin, await rolling(turn), shares)] };
  const other = { key: 'from', place: 'figures', path: 'from.glb', name: 'from.glb', stamp: 1, root: from.perf.root, clips: [from.clip], perf: from.perf }, stage = { file: me, baseFile: me, perf: bare, sources: {}, doc: {} };
  const first = sourceOf(T, stage, other, from.clip);
  assert.ok(!fits(seen(bare, first)), 'without clips the skin tells');
  lay(T, stage, moves, moves.clips[0]);
  const second = sourceOf(T, { ...stage, baseFile: moves }, other, from.clip);
  assert.ok(second.clip !== first.clip && fits(seen(bare, second)), String(seen(bare, second)));
  assert.equal(sourceOf(T, { ...stage, baseFile: moves }, other, from.clip).clip, second.clip, 'and it is not worked out again');
});

test('a bone that goes half of the bend has the roll of the arm whole where the shoulder had it in the clips of the figure', async () => {
  const where = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95]], { root } = await pieced(where), half = new T.Bone(); half.name = 'half';
  const first = new Performer(T, root), limb = first.rig.limbs.armL; half.position.copy(first.rest[limb.lower].p); first.bones[limb.upper].add(half);
  const to = new Performer(T, root), bare = await plain(), l = to.rig.limbs.armL, i = to.byName.get('half'), { perf, clip } = await rolling({ arm: () => 80, bend: () => 60 });
  const told = { rules: [{ i, by: l.lower, axis: to.rest[l.lower].p.clone().normalize(), side: null, twist: 0, lean: 0.5, off: 0 }], rolled: new Set([l.upper]) };
  poseAt(to, carryClip(T, perf, clip, to, FPS, told), 1); poseAt(bare, carryClip(T, perf, clip, bare, FPS), 1);
  const due = bare.turnOf(bare.rig.limbs.armL.upper).slerp(bare.turnOf(bare.rig.limbs.armL.lower), 0.5);
  assert.ok(to.turnOf(i).angleTo(due) / RAD < 2, `${to.turnOf(i).angleTo(due) / RAD}° off`);
});

test('a volume at the elbow keeps its place on the arm when the roll of the shoulder comes to the pieces', async () => {
  const where = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95]], { root } = await pieced(where), first = new Performer(T, root), limb = first.rig.limbs.armL, pads = ['pad', 'still'].map((name, k) => {
    const b = new T.Bone(); b.name = name; b.position.copy(first.rest[limb.lower].p).add(new T.Vector3(0.01, k ? 0.03 : -0.02, 0.03)); first.bones[limb.upper].add(b); return b; });
  const to = new Performer(T, root), bare = await plain(), l = to.rig.limbs.armL, line = to.rest[l.lower].p.clone().normalize(), [pad, still] = pads.map(b => to.byName.get(b.name)), off = new T.Vector3(0.02, 0.03, -0.03);
  const k = [0, 1, 2].map(row => [0, 1, 2].flatMap(col => [0, 1, 2].map(r => (r === row ? off.getComponent(col) : 0)))), rule = i => ({ i, by: l.lower, axis: line, side: null, twist: 0, lean: 0.5, off: 0 });
  const told = { rules: [rule(pad), rule(still)], slides: [{ i: pad, by: l.lower, leans: null, k, low: Array(12).fill(-2), high: Array(12).fill(2) }], rolled: new Set([l.upper]) };
  const { perf, clip } = await rolling({ arm: t => 80 * Math.sin(Math.PI * t / LONG), bend: t => 50 + 40 * Math.sin(Math.PI * t) }), made = carryClip(T, perf, clip, to, FPS, told), own = carryClip(T, perf, clip, bare, FPS);
  for (const t of [0.1, 0.5, 1, 1.6]) {
    poseAt(to, made, t); poseAt(bare, own, t);
    // in the clips of the figure the arm has its roll itself, the forearm only bends, and the volume is counted from that; the axis of this elbow is guessed: a part of a millimetre
    const arm = bare.rig.limbs.armL, bend = bare.bones[arm.lower].quaternion.clone().multiply(bare.rest[arm.lower].q.clone().invert()), due = i => to.rest[i].p.clone().add(i === pad ? off.clone().applyQuaternion(bend).sub(off) : new T.Vector3());
    for (const i of [pad, still]) {
      const goal = bare.bones[arm.upper].localToWorld(due(i)), is = to.bones[i].getWorldPosition(new T.Vector3());
      assert.ok(is.distanceTo(goal) < 1e-3, `${to.names[i]} at ${t}: ${(1000 * is.distanceTo(goal)).toFixed(1)} mm off`);
    }
  }
});

test('pieces that hang beside a bone go with it, and keep their place, when a person turns it afterwards', async () => {
  const to = await pieced([['up_a', 'upper', 1 / 3, 'beside'], ['up_b', 'upper', 0.9, 'beside'], ['low_a', 'lower', 0.5, 'above']]), l = to.rig.limbs.armL, it = opened(to, await rolling({ arm: () => 20, bend: () => 60, who: 'woman' }));
  const seen = () => { to.pose(1, it.doc, it.sources); return [['up_a', l.upper], ['up_b', l.upper], ['low_a', l.lower]].map(([n, bone]) => { const i = to.byName.get(n), back = to.turnOf(bone).invert(); return [back.clone().multiply(to.turnOf(i)), stands(to, i).sub(stands(to, bone)).applyQuaternion(back)]; }); }, before = seen();
  assert.equal(to.parentOf[to.byName.get('low_a')], l.upper);
  const layer = newLayer('Правки'), held = (i, v) => { layer.bones[to.names[i]] = { r: [{ t: 0, v }, { t: LONG, v }] }; }; held(l.upper, [0, 0, 35]); held(l.lower, [0, 0, 30]); it.doc.layers.push(layer);
  seen().forEach(([turn, at], k) => assert.ok(turn.angleTo(before[k][0]) / RAD < 1 && at.distanceTo(before[k][1]) < 1e-3, `${k}: ${turn.angleTo(before[k][0]) / RAD}° ${at.distanceTo(before[k][1])}`));
  const file = bake(it).baked.tracks.find(t => t.name === 'up_b'), k = Math.round(file.translation.length / 6);
  to.pose(1, it.doc, it.sources);
  assert.ok(new T.Vector3().fromArray(file.translation, 3 * k).distanceTo(to.bones[to.byName.get('up_b')].position) < 2e-3, 'and so it is in the file');
});

test('a forearm with a roll of its own does not take the elbow along, with the laws of a rig or without', async () => {
  const to = await pieced([['up_a', 'upper', 1 / 3], ['up_b', 'upper', 0.95]]), l = to.rig.limbs.armL, back = to.restTurn.map(q => q.clone().invert());
  const line = (a, b) => to.restWorld[b].clone().sub(to.restWorld[a]).normalize().applyQuaternion(back[a]);
  to.bones[l.lower].quaternion.multiply(about(new T.Vector3(0, -1, 0).applyQuaternion(back[l.lower]), 60)).multiply(about(line(l.lower, l.end), 60)); to.root.updateMatrixWorld(true);  // the forearm has a roll of its own
  const before = bendOf(T, to, l).back; to.laws = { names: new Set(), leads: new Set([to.names[l.upper]]) };  // the hinge guessed for this figure is some 19° off as it is
  assert.ok(before < 25 && bendOf(T, to, l).back < 25, `${before} ${bendOf(T, to, l).back}`);
});

test('which bone has the roll in the clips of a figure', async () => {
  const where = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95]], to = await pieced(where), l = to.rig.limbs.armL, { perf, clip } = await rolling({ arm: t => 70 * Math.sin(Math.PI * t), bend: t => 60 * t });
  const has = p => [...rolledIn(T, to, [p])].includes(l.upper), whole = new T.AnimationClip('own', clip.duration, clip.tracks.map(t => t.clone()));
  assert.ok(has(to.source(whole)));
  assert.ok(!has(to.source(carryClip(T, perf, clip, to, FPS))), 'the pieces have it');
});

test('a sleeve the bench has laid on its arm still counts as cloth that stands frozen', async () => {
  const to = await pieced(THREE_PIECES), l = to.rig.limbs.armL;
  for (const name of ['sleeve_cloth_l', 'sleeve_cloth_l_2']) { const b = new T.Bone(); b.name = name; b.position.copy(to.rest[l.end].p).multiplyScalar(0.6); (to.root.getObjectByName('sleeve_cloth_l') || to.bones[l.lower]).add(b); }
  const perf = new Performer(T, to.root), it = opened(perf, await rolling({ hand: t => 80 * Math.sin(Math.PI * t), who: 'woman' })), part = frozenParts(it).map(p => p.id);
  assert.ok(it.sources.helpers.laid.includes(perf.byName.get('sleeve_cloth_l')), 'the bench has laid it');
  assert.ok(part.includes('cloth'), String(part));
});

test('a joint that leaps is told of once, not again for each of its helpers', async () => {
  const to = await pieced(THREE_PIECES), it = opened(to, await rolling({ hand: t => (t < 1 ? 0 : 120), who: 'woman' }));
  const leaps = to.check(it.doc, it.sources, LONG, FPS).marks.filter(m => m.kind === 'jump').map(m => m.bone);
  assert.deepEqual(leaps, [to.names[to.rig.limbs.armL.end]]);
});

test('where a joint tosses for some frames and its roll leaps in one of them, its helpers are not blamed', async () => {
  const to = await pieced(THREE_PIECES), step = (t, f) => t * FPS > f - 0.5, it = opened(to, await rolling({ hand: t => (step(t, 31) ? 100 : 0), fold: t => 50 * [30, 31, 32].filter(f => step(t, f)).length, who: 'woman' }));
  const leaps = to.check(it.doc, it.sources, LONG, FPS).marks.filter(m => m.kind === 'jump').map(m => m.bone);
  assert.deepEqual(leaps, [to.names[to.rig.limbs.armL.end]], 'the joint is, and once');
  it.sources.helpers.laid = [];
  assert.ok(to.check(it.doc, it.sources, LONG, FPS).marks.some(m => m.kind === 'jump' && m.bone.startsWith('piece')), 'a helper that is not laid here is told of');
});

test('a helper that leaps while its joint only goes its way is told of itself', async () => {
  for (const [speed, leap] of [[400 / FPS, 90], [16, 30], [60, 110]]) {
    const to = await pieced(THREE_PIECES), it = opened(to, await rolling({ hand: t => 16 * t, fold: () => 0, who: 'woman' })), i = to.byName.get('piece_a'), l = to.rig.limbs.armL, track = it.sources.base.tracks.get(i).quaternion, evaluate = track.evaluate.bind(track);
    const hand = it.sources.base.tracks.get(l.end).quaternion, own = hand.evaluate.bind(hand);
    hand.evaluate = t => new T.Quaternion().fromArray(own(0)).multiply(about(new T.Vector3(0, 0, 1), speed * Math.round(t * FPS))).toArray();  // as fast in every frame
    track.evaluate = t => (t > 1 ? new T.Quaternion().fromArray(evaluate(t)).multiply(about(new T.Vector3(0, 1, 0), leap)).toArray() : evaluate(t));
    assert.ok(it.sources.helpers.laid.includes(i));
    assert.deepEqual(to.check(it.doc, it.sources, LONG, FPS).marks.filter(m => m.kind === 'jump').map(m => m.bone), ['piece_a'], `${speed} ${leap}`);
  }
});
