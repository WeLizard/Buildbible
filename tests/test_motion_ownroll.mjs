// The roll of an upper bone that leaves the roll of the limb to its pieces: it stands as its rig puts it, wherever the bench has taken the limb.
import test from 'node:test';
import assert from 'node:assert/strict';
import { figure, laid, pieced, T } from './motion_man.mjs';
const B = '../src/buildbible/extensions/motion_studio/ui/bench/';
const { Performer } = await import(`${B}performer.mjs`), { bake, ownRules } = await import(`${B}take.mjs`), { carryClip } = await import(`${B}carry.mjs`), { newDoc, newLayer } = await import(`${B}doc.mjs`), { lawOf, NO_ROLL } = await import(`${B}ownroll.mjs`), { hingeOf } = await import(`${B}anatomy.mjs`);
const { handsOnFloor } = await import('../src/buildbible/extensions/motion_studio/piece_make.mjs');

const RAD = Math.PI / 180, FPS = 30, LONG = 4, V = (...v) => new T.Vector3(...v), about = (v, by) => new T.Quaternion().setFromAxisAngle(v, by * RAD), apart = (a, b) => 2 * Math.acos(Math.min(1, Math.abs(a.dot(b)))) / RAD;
const ARM = [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95]], LEG = [['thigh_a', 'upper', 1 / 3], ['thigh_b', 'upper', 2 / 3], ['thigh_c', 'upper', 0.95]], SHARES = [0.3, 0.7, 1];
/** How the rig of the test rolls an arm: the two points its bone is told by, in lengths of the bone from the joint. */
const O = [0.28, 0.05, 0.2], P = [-0.1, -0.42, 0.06];
const WAYS = [t => [55 * Math.sin(1.7 * t), 40 * Math.sin(2.9 * t + 1), 20 * Math.sin(4.1 * t)]];
const across = (v, line) => v.clone().addScaledVector(line, -v.dot(line)).normalize();

/** The turn this rig gives its upper bone when the limb goes along `way`: the side of it that looks at P at rest looks at P still, and P has gone round O with the elbow. */
function byRig(line, way, law) {
  if (!law) return new T.Quaternion().setFromUnitVectors(line, way);
  const [o, p] = law.map(x => V(...x)), goes = new T.Quaternion().setFromUnitVectors(line.clone().sub(o).normalize(), way.clone().sub(o).normalize()), at = p.clone().sub(o).applyQuaternion(goes).add(o);
  const frame = (along, to) => { const side = across(to, along); return new T.Matrix4().makeBasis(along, side, along.clone().cross(side)); };
  return new T.Quaternion().setFromRotationMatrix(frame(way, at).multiply(frame(line, p).invert()));
}

/** The man with pieces on a limb and the clips of a rig that counts them: the limb leans as `ways[k](t)` tells (degrees round three lines), is rolled by `roll(t)` more than the
 *  shortest way, and its joint bends by `bend(t)`. `law` — how the rig rolls the upper bone, `besides(t)` — what the clip on the stage does with it besides, `where` — other
 *  pieces (`pieced`), `apart` — how far from its place at rest the clips hold the next bone. */
async function rigged({ limb = 'armL', where = limb.startsWith('arm') ? ARM : LEG, law = [O, P], ways = WAYS, roll = t => 35 * Math.sin(2.3 * t), bend = t => 45 + 30 * Math.sin(3.1 * t), besides = null, apart: gap = null } = {}) {
  const perf = await pieced(where, { limb }), l = perf.rig.limbs[limb], up = perf.rest[l.upper].q, low = perf.rest[l.lower].q, line = perf.rest[l.lower].p.clone().normalize().applyQuaternion(up), names = where.map(x => x[0]);
  const hinge = across(hingeOf(T, perf, l).applyQuaternion(perf.restTurn[perf.parentOf[l.upper]].clone().invert()), line);
  /** All of the limb at `t`, in the axes of the bone it hangs on. */
  const at = (t, lean, own) => {
    const way = line.clone().applyQuaternion(new T.Quaternion().setFromEuler(new T.Euler(...lean(t).map(x => x * RAD)))), whole = about(way, roll(t)).multiply(new T.Quaternion().setFromUnitVectors(line, way));
    const upper = about(way, own?.(t) || 0).multiply(byRig(line, way, law)), left = whole.clone().multiply(upper.clone().invert()), angle = 2 * Math.atan2(way.x * left.x + way.y * left.y + way.z * left.z, left.w), more = angle - 2 * Math.PI * Math.round(angle / (2 * Math.PI));
    return { way, upper, lower: whole.multiply(about(hinge, bend(t))), pieces: SHARES.map(s => new T.Quaternion().setFromAxisAngle(way, s * more).multiply(upper)) };
  };
  const times = Array.from({ length: LONG * FPS + 1 }, (_, f) => f / FPS), clips = ways.map((lean, k) => {
    const own = k ? null : besides, rows = times.map(t => at(t, lean, own)), track = (name, of) => new T.QuaternionKeyframeTrack(`${name}.quaternion`, times, rows.flatMap(r => of(r).toArray())), back = perf.restTurn[perf.parentOf[l.upper]].clone().invert();
    // every bone goes by what it hangs on: the upper one, another piece, or — beside the bone — what that one hangs on, and then its place goes too
    const turn = (r, i) => (i === l.upper ? r.upper : r.pieces[names.indexOf(perf.names[i])] ?? new T.Quaternion()).clone().multiply(back).multiply(perf.restTurn[i]), held = (r, i) => turn(r, perf.parentOf[i]).invert();
    const beside = names.map((n, j) => [perf.byName.get(n), j]).filter(([i]) => perf.parentOf[i] === perf.parentOf[l.upper]), goes = (r, j, i) => perf.rest[i].p.clone().sub(perf.rest[l.upper].p).applyQuaternion(r.pieces[j]).add(perf.rest[l.upper].p).toArray();
    return new T.AnimationClip(`move ${k}`, LONG, [track(perf.bones[l.upper].name, r => r.upper.clone().multiply(up)), track(perf.bones[l.lower].name, r => held(r, l.lower).multiply(r.lower).multiply(up).multiply(low)), track(perf.bones[l.end].name, () => perf.rest[l.end].q),
      ...names.map(n => track(n, r => held(r, perf.byName.get(n)).multiply(turn(r, perf.byName.get(n))))), ...beside.map(([i, j]) => new T.VectorKeyframeTrack(`${perf.names[i]}.position`, times, rows.flatMap(r => goes(r, j, i)))),
      ...(gap ? [new T.VectorKeyframeTrack(`${perf.bones[l.lower].name}.position`, [0, LONG], [0, 1].flatMap(() => perf.rest[l.lower].p.clone().add(V(...gap)).toArray()))] : [])]);
  });
  const it = laid(perf, LONG, clips[0].tracks);
  it.file.clips.push(...clips);
  /** Where the rig would have the upper bone now, and by how much it is off. */
  const above = () => perf.turnOf(perf.parentOf[l.upper]), now = () => perf.bones[l.upper].quaternion.clone().multiply(up.clone().invert()), goes = () => line.clone().applyQuaternion(now()), off = () => apart(now(), byRig(line, goes(), law));
  return { it, perf, l, names, line, up, above, now, goes, off, at };
}
/** The law as the file of a rig tells it: metres from the joint, the axes of Blender; `size` — of a model so many times larger. */
const spoken = (perf, l, size = 1) => { const over = perf.restTurn[perf.parentOf[l.upper]], k = size * perf.restWorld[l.upper].distanceTo(perf.restWorld[l.lower]), [round, to] = [O, P].map(v => V(...v).multiplyScalar(k).applyQuaternion(over)).map(w => [w.x, -w.z, w.y]); return { round, to }; };
const pin = (limb, pos, quat = null) => ({ id: 'pin', limb, at: 0, len: LONG, fadeIn: 0, fadeOut: 0, pos: pos.toArray(), ...(quat ? { quat: quat.toArray() } : {}) });
const end = (perf, l) => perf.bones[l.end].getWorldPosition(V()), TIMES = [0.4, 1.3, 2.2, 3.1], MOVES = [[0, 0.1, 0], [0.05, -0.05, 0.14], [-0.12, 0.05, 0.05]];

test('the clip of a rig tells the two points its arm is rolled by, and a thigh that has no roll of its own', async () => {
  const arm = await rigged(), leg = await rigged({ limb: 'legL', law: null, bend: t => 40 + 30 * Math.sin(3.1 * t) }), [own] = arm.it.sources.helpers.owns;
  assert.deepEqual(arm.it.sources.helpers.owns.map(o => o.i), [arm.l.upper]);
  [...O, ...P].forEach((v, k) => assert.ok(Math.abs(own.law.aim[k] - v) < 0.01, `${own.law.aim.map(x => x.toFixed(3))}`));
  assert.deepEqual(leg.it.sources.helpers.owns.map(o => [o.i, o.law]), [[leg.l.upper, NO_ROLL]]);
});

test('a limb held elsewhere has its upper bone rolled as its rig would have it, and nothing beyond the joint moves for it', async () => {
  for (const limb of ['armL', 'armR', 'legL']) {
    const { it, perf, l, names, off } = await rigged({ limb, law: limb === 'legL' ? null : [O, P] });
    let most = 0;
    for (const t of TIMES) for (const by of MOVES) {
      it.doc.pins = [];
      perf.pose(t, it.doc, it.sources);
      const goal = end(perf, l).add(V(...by)), turn = perf.bones[l.end].getWorldQuaternion(new T.Quaternion());
      it.doc.pins = [pin(limb, goal, turn)];
      perf.pose(t, it.doc, { ...it.sources, helpers: null });
      most = Math.max(most, off());
      const bare = [l.lower, l.end].map(i => perf.bones[i].matrixWorld.clone());
      perf.pose(t, it.doc, it.sources);
      assert.ok(off() < 0.2, `${limb} at ${t}: ${off().toFixed(2)}° off its rig`);
      [l.lower, l.end].forEach((i, k) => bare[k].elements.forEach((v, n) => assert.ok(Math.abs(perf.bones[i].matrixWorld.elements[n] - v) < 1e-5, `${perf.names[i]} at ${t}`)));
      // the pieces between share out what is left, each its own part
      const own = perf.bones[l.upper].getWorldQuaternion(new T.Quaternion()).invert(), axis = perf.rest[l.lower].p.clone().normalize(), rolls = names.map(n => { const i = perf.byName.get(n), q = own.clone().multiply(perf.bones[i].getWorldQuaternion(new T.Quaternion())).multiply(perf.rest[i].q.clone().invert()); return 2 * Math.atan2(axis.x * q.x + axis.y * q.y + axis.z * q.z, q.w) / RAD; }).map(v => v - 360 * Math.round(v / 360));
      if (Math.abs(rolls[2]) < 150) rolls.forEach((v, k) => assert.ok(Math.abs(v - SHARES[k] * rolls[2]) < 1.5, `${limb} at ${t}: ${rolls.map(x => x.toFixed(1))}`));
    }
    assert.ok(most > (limb === 'legL' ? 3 : 8), `the solver alone leaves ${most.toFixed(1)}°, or this tells nothing`);
  }
});

test('a clip nobody has corrected plays as it came, and a small correction moves the bone a little', async () => {
  const { it, perf, l, now, at } = await rigged({ besides: t => (Math.abs(t - 2.2) < 0.15 ? 25 : 0) });
  for (const t of TIMES) { const f = Math.round(t * FPS) / FPS; perf.pose(f, it.doc, it.sources); assert.ok(apart(now(), at(f, WAYS[0], x => (Math.abs(x - 2.2) < 0.15 ? 25 : 0)).upper) < 0.01); }
  // there the clip itself holds the bone 25° off the law: the farther the hand is taken, the less is left of that, without a leap
  const t = 2.2;
  perf.pose(t, it.doc, it.sources);
  const begin = end(perf, l);
  let last = null;
  for (let cm = 0; cm <= 20; cm += 0.25) {
    it.doc.pins = [pin('armL', begin.clone().add(V(0, cm / 100, 0)))];
    perf.pose(t, it.doc, it.sources);
    if (last) assert.ok(apart(last, now()) < 2.5, `${cm} cm: ${apart(last, now()).toFixed(2)}° at once`);
    last = now();
  }
});

test('a clip that holds the bone off its law leaves it there at the least correction, also where the limb is swung nearly right round', async () => {
  const far = t => (Math.abs(t - 2.2) < 0.3 ? [150 + 20 * (t - 2.2), 0, 0] : WAYS[0](t)), { it, perf, l, line, now, goes } = await rigged({ ways: [far], besides: t => (Math.abs(t - 2.2) < 0.15 ? 25 : 0) }), t = 2.2;
  perf.setJoints({ reference: { title: 'Мастерская', rolls: { leftUpperArm: spoken(perf, l) } } });
  perf.pose(t, it.doc, it.sources);
  const swing = goes().angleTo(line) / RAD;
  assert.ok(swing > 145 && swing < 156, `${swing}`);
  const layer = newLayer('Правки'), name = perf.names[l.upper];
  it.doc.layers.push(layer);
  let last = now();
  for (let by = 0.3; by < 6; by += 0.3) {
    layer.bones[name] = { r: [{ t: 0, v: [0, 0, by] }, { t: LONG, v: [0, 0, by] }] };
    perf.pose(t, it.doc, it.sources);
    assert.ok(apart(last, now()) < 2.5, `${by.toFixed(1)}°: ${apart(last, now()).toFixed(2)}° at once`);
    last = now();
  }
});

test('a handle that turns the upper bone goes on from where it was taken, however many times the mouse moves', async () => {
  const { it, perf, l, off } = await rigged(), t = 1.3, name = perf.names[l.upper], layer = newLayer('Правки'), world = i => perf.bones[i].getWorldQuaternion(new T.Quaternion());
  layer.bones[name] = { r: [{ t: 0, v: [12, -25, 18] }, { t: LONG, v: [12, -25, 18] }] };
  it.doc.layers.push(layer);
  perf.pose(t, it.doc, it.sources);
  const eased = it.sources.helpers.eased.get(l.upper).clone(), turned = world(l.upper), below = world(l.lower);
  assert.ok(2 * Math.acos(Math.min(1, Math.abs(eased.w))) / RAD > 3, 'its law has rolled the bone, or this tells nothing');
  for (const by of [5, 14, 30, 30, 30, 30, 30]) {
    const d = about(V(0.3, 0.2, 1).normalize(), by);
    perf.pose(t, it.doc, it.sources);
    perf.turnTo(l.upper, d.clone().multiply(turned), eased, t, it.doc, it.sources, layer, 0.3, LONG);
    perf.pose(t, it.doc, it.sources);
    assert.ok(apart(world(l.lower), d.clone().multiply(below)) < 0.05, `${by}°: the next bone is ${apart(world(l.lower), d.clone().multiply(below)).toFixed(2)}° off`);
    assert.ok(off() < 0.2, `${by}°: ${off()}`);
  }
});

const ODD = { hung: [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95, 'up_b']], beside: [['up_a', 'upper', 1 / 3], ['up_b', 'upper', 2 / 3], ['up_c', 'upper', 0.95, 'beside']] };
test('a limb whose pieces do not all go by the next joint keeps the roll it is given: no piece is left behind', async () => {
  for (const [what, where] of Object.entries(ODD)) {
    const { it, perf, l } = await rigged({ where }), line = perf.restWorld[l.lower].clone().sub(perf.restWorld[l.upper]).normalize(), c = perf.byName.get('up_c'), goes = i => perf.turnOf(i);
    /** How far the piece at the elbow is rolled from the next bone. */
    const wrung = () => { const q = goes(c).invert().multiply(goes(l.lower)), a = 2 * Math.atan2(line.x * q.x + line.y * q.y + line.z * q.z, q.w) / RAD; return a - 360 * Math.round(a / 360); };
    for (const t of TIMES) for (const by of MOVES) {
      it.doc.pins = [];
      perf.pose(t, it.doc, it.sources);
      const own = wrung();
      it.doc.pins = [pin('armL', end(perf, l).add(V(...by)))];
      perf.pose(t, it.doc, { ...it.sources, helpers: null });
      const bare = Math.abs(wrung() - own);
      perf.pose(t, it.doc, it.sources);
      assert.ok(Math.abs(wrung() - own) < bare + 2, `${what} at ${t}: ${Math.abs(wrung() - own).toFixed(1)}° wrung, ${bare.toFixed(1)}° by the solver alone`);
    }
    assert.deepEqual(it.sources.helpers.owns, [], what);
  }
});

test('a clip that holds the next bone off its place keeps the elbow where it was', async () => {
  const { it, perf, l } = await rigged({ apart: [0.03, 0.01, 0.02] }), layer = newLayer('Правки'), t = 1.3;
  layer.bones[perf.names[l.upper]] = { r: [{ t: 0, v: [12, -25, 18] }, { t: LONG, v: [12, -25, 18] }] };
  it.doc.layers.push(layer);
  perf.pose(t, it.doc, { ...it.sources, helpers: null });
  const bare = [l.lower, l.end].map(i => perf.bones[i].matrixWorld.clone());
  perf.pose(t, it.doc, it.sources);
  assert.ok(it.sources.helpers.eased.has(l.upper));
  [l.lower, l.end].forEach((i, k) => bare[k].elements.forEach((v, n) => assert.ok(Math.abs(perf.bones[i].matrixWorld.elements[n] - v) < 1e-5, perf.names[i])));
});

test('rules of the rig that share the roll out themselves are heard when they come after the clip', async () => {
  const { it, perf, l } = await rigged(), { helpers } = it.sources, [A, B, above] = [l.upper, l.lower, perf.parentOf[l.upper]].map(i => perf.names[i]), line = perf.restWorld[l.lower].clone().sub(perf.restWorld[l.upper]).normalize();
  assert.equal(helpers.owns.length, 1);
  assert.equal(ownRules(T, it).owns.length, 1);
  perf.setCorrectives({ params: {}, bones: { segments: [{ name: 'up', A, B, P: above, D: A, a_rest: [line.x, -line.z, line.y] }], twist: ARM.map(([bone], k) => ({ bone, segment: 'up', f: SHARES[k] })) } });
  assert.deepEqual([helpers.owns, ownRules(T, it).owns], [[], []]);
  perf.setCorrectives(null);
  assert.deepEqual([helpers.owns.length, ownRules(T, it).owns.length], [1, 1]);
});

test('a turn given to the upper bone by hand is kept as it was given, and its roll is no correction of its own', async () => {
  const { it, perf, l, off, now } = await rigged(), t = 1.3, name = perf.names[l.upper], layer = newLayer('Правки'), given = [12, -25, 18];
  layer.bones[name] = { r: [{ t: 0, v: given }, { t: LONG, v: given }] };
  it.doc.layers.push(layer);
  perf.pose(t, it.doc, it.sources);
  const stood = now();
  assert.ok(off() < 0.2, `${off()}`);
  perf.offsetNow(l.upper, t, it.doc, it.sources, layer).forEach((v, k) => assert.ok(Math.abs(v - given[k]) < 1e-3, `${v}`));
  for (const v of perf.offsetNow(l.lower, t, it.doc, it.sources, layer)) assert.ok(Math.abs(v) < 1e-3, `the next bone: ${v}`);
  // keys put by the pose, as the bench does when the mouse is let go, give the same pose again and again
  for (let k = 0; k < 3; k += 1) { perf.keep([l.upper, l.lower, l.end], t, it.doc, it.sources, layer, 0.3, LONG); perf.pose(t, it.doc, it.sources); assert.ok(apart(stood, now()) < 0.05, `${k}: ${apart(stood, now())}`); }
});

test('the file that goes out has the upper bone, the next one and the pieces where the screen shows them', async () => {
  const { it, perf, l, names } = await rigged(), t = 1.3, f = Math.round(t * FPS), layer = newLayer('Правки');
  layer.bones[perf.names[l.upper]] = { r: [{ t: 0, v: [20, -30, 10] }, { t: LONG, v: [20, -30, 10] }] };
  it.doc.layers.push(layer);
  const { baked, touched } = bake(it, 'move');
  perf.pose(f / FPS, it.doc, it.sources);
  for (const n of [perf.names[l.upper], perf.names[l.lower], ...names]) {
    assert.ok(touched.has(n), `${n} is not in the file`);
    assert.ok(apart(new T.Quaternion().fromArray(baked.tracks.find(x => x.name === n).rotation, 4 * f), perf.bones[perf.byName.get(n)].quaternion) < 0.1, n);
  }
});

test('a movement from elsewhere has the upper bone as the clips of the figure have it', async () => {
  const { it, perf, l, off } = await rigged(), { root } = await figure(), from = new Performer(T, root), i = from.rig.limbs.armL.upper, times = Array.from({ length: 2 * FPS + 1 }, (_, f) => f / FPS), rest = from.rest[i].q;
  const clip = new T.AnimationClip('from', 2, [new T.QuaternionKeyframeTrack(`${from.bones[i].name}.quaternion`, times, times.flatMap(t => new T.Quaternion().setFromEuler(new T.Euler(0.9 * Math.sin(3 * t), 0.5 * Math.sin(2 * t), 0.7 * Math.cos(2.5 * t))).multiply(rest).toArray()))]);
  const plain = carryClip(T, from, clip, perf, FPS), made = carryClip(T, from, clip, perf, FPS, ownRules(T, it)), at = (c, t) => perf.pose(t, newDoc(), { base: perf.source(c), strips: new Map() }, false);
  let most = 0;
  for (const t of [0.3, 0.9, 1.4, 1.9]) {
    at(plain, Math.round(t * FPS) / FPS);
    most = Math.max(most, off());
    const was = [l.lower, l.end].map(k => perf.bones[k].matrixWorld.clone());
    at(made, Math.round(t * FPS) / FPS);
    assert.ok(off() < 0.3, `${t}: ${off()}`);
    [l.lower, l.end].forEach((k, n) => was[n].elements.forEach((v, e) => assert.ok(Math.abs(perf.bones[k].matrixWorld.elements[e] - v) < 1e-4, `${perf.names[k]} at ${t}`)));
  }
  assert.ok(most > 5, `without the clips of the figure the bone has no roll: ${most}`);
  // and who turns a joint of it afterwards finds the same law in it
  assert.deepEqual(made.helpers.owns.filter(o => o.i === l.upper).map(o => o.law), ownRules(T, it).owns.map(o => o.law));
});

test('a movement from elsewhere stands by the law also where the pieces hang on one another or beside the bone', async () => {
  const { root } = await figure(), from = new Performer(T, root), i = from.rig.limbs.armL.upper, times = Array.from({ length: 2 * FPS + 1 }, (_, f) => f / FPS);
  const clip = new T.AnimationClip('from', 2, [new T.QuaternionKeyframeTrack(`${from.bones[i].name}.quaternion`, times, times.flatMap(t => new T.Quaternion().setFromEuler(new T.Euler(0.9 * Math.sin(3 * t), 0.5 * Math.sin(2 * t), 0.7 * Math.cos(2.5 * t))).multiply(from.rest[i].q).toArray()))]);
  for (const [what, where] of Object.entries(ODD)) for (const file of [false, true]) {
    const { it, perf, l, off } = await rigged({ where });
    if (file) perf.setJoints({ reference: { title: 'Мастерская', rolls: { leftUpperArm: spoken(perf, l) } } });
    const made = carryClip(T, from, clip, perf, FPS, ownRules(T, it));
    for (const t of [0.3, 0.9, 1.4, 1.9]) { perf.pose(Math.round(t * FPS) / FPS, newDoc(), { base: perf.source(made), strips: new Map() }, false); assert.ok(off() < 0.3, `${what}${file ? ', with the file' : ''} at ${t}: ${off().toFixed(1)}°`); }
    assert.deepEqual(made.helpers.owns.filter(o => o.i === l.upper), [], `${what}: a hand that turns it later would leave a piece behind`);
  }
});

test('the file of the rig tells the law where the figure has no clips, in metres from the joint, also for a model of another size', async () => {
  const perf = await pieced(ARM), l = perf.rig.limbs.armL, long = (x, y) => perf.restWorld[x].distanceTo(perf.restWorld[y]), line = perf.rest[l.lower].p.clone().normalize().applyQuaternion(perf.rest[l.upper].q), over = perf.restTurn[perf.parentOf[l.upper]];
  const off = () => { const d = perf.bones[l.upper].quaternion.clone().multiply(perf.rest[l.upper].q.clone().invert()); return apart(d, byRig(line, line.clone().applyQuaternion(d), [O, P])); };
  const { root } = await figure(), from = new Performer(T, root), i = from.rig.limbs.armL.upper, times = Array.from({ length: 2 * FPS + 1 }, (_, f) => f / FPS);
  const clip = new T.AnimationClip('from', 2, [new T.QuaternionKeyframeTrack(`${from.bones[i].name}.quaternion`, times, times.flatMap(t => new T.Quaternion().setFromEuler(new T.Euler(0.9 * Math.sin(3 * t), 0.5 * Math.sin(2 * t), 0.7 * Math.cos(2.5 * t))).multiply(from.rest[i].q).toArray()))]);
  const worst = () => { const made = carryClip(T, from, clip, perf, FPS, ownRules(T, { file: { clips: [] }, perf })); return Math.max(...[0.3, 0.9, 1.4, 1.9].map(t => { perf.pose(Math.round(t * FPS) / FPS, newDoc(), { base: perf.source(made), strips: new Map() }, false); return off(); })); };
  assert.ok(worst() > 5, 'nobody has told it');
  for (const size of [1, 2.5]) {
    perf.setJoints({ reference: { title: 'Мастерская', lengths: { leftUpperArm: size * long(l.upper, l.lower), leftLowerArm: size * long(l.lower, l.end) }, rolls: { leftUpperArm: spoken(perf, l, size), leftUpperLeg: 0 } } });
    assert.ok(worst() < 0.1, `${size}: ${worst()}`);
    assert.equal(perf.reference.rolls.get(perf.rig.limbs.legL.upper).law, NO_ROLL);
  }
  // told from another rest than the one this figure has: the bone stands as it would there
  const spin = V(0.3, -0.2, 1).normalize(), from30 = over.clone().invert().multiply(about(spin, 30)).multiply(over), there = line.clone().applyQuaternion(from30);
  for (const law of [[O, P], null]) {
    perf.setJoints({ reference: { title: 'Мастерская', rolls: { leftUpperArm: { ...(law ? spoken(perf, l) : {}), rest: [30 * spin.x, -30 * spin.z, 30 * spin.y] } } } });
    const made = carryClip(T, from, clip, perf, FPS, ownRules(T, { file: { clips: [] }, perf }));
    for (const t of [0.3, 0.9, 1.4, 1.9]) {
      perf.pose(Math.round(t * FPS) / FPS, newDoc(), { base: perf.source(made), strips: new Map() }, false);
      const d = perf.bones[l.upper].quaternion.clone().multiply(perf.rest[l.upper].q.clone().invert()).multiply(from30.clone().invert()), by = apart(d, byRig(there, there.clone().applyQuaternion(d), law));
      assert.ok(by < 0.1, `${law ? 'two points' : 'no roll'} at ${t}: ${by.toFixed(2)}°`);
    }
  }
});

test('the word of the file goes before what the clips tell', async () => {
  const { it, perf, l } = await rigged(), { helpers } = it.sources;
  assert.ok(helpers.owns[0].law.aim);
  perf.setJoints({ reference: { title: 'Мастерская', rolls: { leftUpperArm: 0 } } });
  assert.deepEqual(helpers.owns.map(o => [o.i, o.law]), [[l.upper, NO_ROLL]]);
  assert.equal(ownRules(T, it).owns[0].law, NO_ROLL);
  perf.setJoints(null);
  assert.ok(helpers.owns[0].law.aim && ownRules(T, it).owns[0].law.aim, 'taken away, the clips tell again');
});

test('a hand laid on the floor in a piece made anew has its upper bone rolled as its rig has it', async () => {
  const { it, perf, l, off } = await rigged(), clip = it.sources.base.clip, before = clip.tracks.map(t => t.values.slice()), src = { base: perf.source(clip), strips: new Map() }, y = f => { perf.pose(f / FPS, newDoc(), src, false); return end(perf, l).y; };
  let low = 0;
  for (let f = 1; f < LONG * FPS; f += 1) if (y(f) < y(low)) low = f;
  perf.root.position.y -= y(low) + 0.08;  // there the hand is eight centimetres under the floor
  const deep = y(low);
  handsOnFloor(T, perf, clip, LONG * FPS, it.sources.helpers);
  assert.ok(y(low) > deep + 0.08, 'the hand was lifted');
  assert.ok(off() < 0.2, `${off()}`);
  assert.ok(clip.tracks.some((t, k) => t.name.startsWith('up_') && t.values.some((v, n) => Math.abs(v - before[k][n]) > 0.01)), 'the pieces went along');
});

test('clips that say too little of the roll leave the bone as the solver puts it', async () => {
  const line = V(0.3, -1, 0.1).normalize(), ways = Array.from({ length: 200 }, (_, k) => line.clone().applyQuaternion(new T.Quaternion().setFromEuler(new T.Euler(Math.sin(0.31 * k), 0.7 * Math.sin(0.17 * k), 0.6 * Math.cos(0.23 * k)))));
  const twist = (q, a) => { const v = 2 * Math.atan2(a.x * q.x + a.y * q.y + a.z * q.z, q.w); return v - 2 * Math.PI * Math.round(v / (2 * Math.PI)); };
  const rows = (list, roll) => list.map((way, k) => ({ way: way.toArray(), roll: roll(way, k), third: Math.floor(12 * k / list.length) % 3 })), rig = way => twist(byRig(line, way, [O, P]), line), told = (list, roll) => lawOf(rows(list, roll), line.toArray());
  assert.equal(told(ways, () => 0), NO_ROLL);
  assert.ok(told(ways, rig)?.aim);
  assert.equal(told(ways, (_, k) => 0.5 * Math.sin(1.3 * k)), undefined, 'a roll that goes its own way is no law');
  assert.equal(told(ways.map(() => ways[0]), rig), undefined, 'an arm that stands still');
  assert.equal(told(ways.map(w => line.clone().lerp(w, 0.03).normalize()), () => 0), undefined, 'a thigh that hardly moves does not say it has no roll');
  const narrow = ways.map((w, k) => line.clone().applyQuaternion(about(V(1, 0, 0), 25 * Math.sin(0.2 * k)))), law = told(narrow, rig);
  if (law) for (const way of ways) assert.ok(Math.abs(twist(byRig(line, way, [law.aim.slice(0, 3), law.aim.slice(3)]), line) - rig(way)) / RAD < 12, 'what an arm that went to and fro along one line tells of other ways');
  assert.equal(told(ways.slice(0, 8), rig), undefined, 'a few frames');
});

test('a figure without pieces on its limbs has no such bones, and nothing is read for it', async () => {
  const { root } = await figure(), perf = new Performer(T, root), i = perf.rig.limbs.armL.upper, times = [0, 1, 2], it = laid(perf, 2, [new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, times.flatMap(t => about(V(0, 0, 1), 30 * t).multiply(perf.rest[i].q).toArray()))]), { helpers } = it.sources;
  helpers.clips = () => { throw new Error('the clips were read'); };
  it.doc.pins = [pin('armL', perf.restWorld[perf.rig.limbs.armL.end].clone().add(V(0, 0.1, 0.1)))];
  perf.pose(1, it.doc, it.sources);
  assert.deepEqual(helpers.owns, []);
  assert.equal(helpers.eased.size, 0);
});
