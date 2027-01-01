// A thing in the hands (hold.mjs, grip.mjs): it lies in the palm by its handle, the fingers lie on the handle and not in it,
// the other hand comes to it, and what goes wrong is told. The things are made here by numbers, so how thick a handle is
// and where it goes is known without the code that is being checked.
import test from 'node:test';
import assert from 'node:assert/strict';
import { laid, man, T, FPS } from './motion_man.mjs';
const { TOUCH, among, closeHand, followThing, handleOf, holdAgain, holdOf, holdThing, reachOf, standTarget, takeHold, thingMarks } = await import('../src/buildbible/extensions/motion_studio/ui/bench/hold.mjs');
const { newLayer } = await import('../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs');
const { palmOf } = await import('../src/buildbible/extensions/motion_studio/ui/bench/grip.mjs');
const { swingOf } = await import('../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs');
const { lengthOf } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');

const part = (geometry, x, y = 0, z = 0) => { const m = new T.Mesh(geometry, new T.MeshBasicMaterial()); m.position.set(x, y, z); return m; };
/** A pan: its handle goes along x from −0.2 to 0 and is `r` thick (half of it), round or with edges; its flat head is ahead of it. */
function pan({ r = 0.018, square = 0, head = 0.12 } = {}) {
  const root = new T.Group(), rod = square ? new T.BoxGeometry(0.2, 2 * r, 2 * square) : new T.CylinderGeometry(r, r, 0.2, 48, 8).rotateZ(Math.PI / 2);
  root.add(part(rod, -0.1), part(new T.CylinderGeometry(head, head, 0.03, 48), head));
  return root;
}
/** How far every point of the skin of these bones is from the handle of that pan, metres; less than nothing — inside of it. */
function gaps(perf, prop, bones, { r = 0.018, square = 0 } = {}) {
  const out = [], v = new T.Vector3(), k = prop.long / prop.file;
  perf.root.updateMatrixWorld(true);
  perf.root.traverse(o => {
    if (!o.isSkinnedMesh) return;
    o.skeleton.update();
    const { position, skinIndex, skinWeight } = o.geometry.attributes;
    for (let p = 0; p < position.count; p += 1) {
      const own = [0, 1, 2, 3].reduce((b, j) => (skinWeight.getComponent(p, j) > skinWeight.getComponent(p, b) ? j : b), 0);
      if (!bones.includes(perf.bones.indexOf(o.skeleton.bones[skinIndex.getComponent(p, own)]))) continue;
      prop.model.worldToLocal(o.getVertexPosition(p, v).applyMatrix4(o.matrixWorld));
      if (v.x > 0 || v.x < -0.2) continue;
      const [y, z] = [Math.abs(v.y), Math.abs(v.z)];
      out.push(k * (square ? Math.hypot(Math.max(0, y - r), Math.max(0, z - square)) + Math.min(0, Math.max(y - r, z - square)) : Math.hypot(y, z) - r));
    }
  });
  return out;
}
const still = (turns = {}) => man(0.5, () => [0, 0, 0], turns);

test('the handle is the thin end of a thing, however the thing lies in its file, and its section is known', () => {
  const round = handleOf(T, pan()), flat = handleOf(T, pan({ r: 0.01, square: 0.02 }));
  assert.ok(Math.abs(round.from.x + 0.2) < 0.005 && round.dir.x > 0.99, 'it begins at its end and goes to the head');
  assert.ok(round.long > 0.18 && round.long < 0.24, `${round.long}`);
  assert.ok(Math.abs(round.half[0] - 0.018) < 0.002 && round.edge > 0.8, `round: ${round.half} ${round.edge}`);
  assert.ok(Math.abs(flat.half[0] - 0.02) < 0.002 && Math.abs(flat.half[1] - 0.01) < 0.002 && flat.edge < 0.35, `with edges: ${flat.half} ${flat.edge}`);
  const turned = new T.Group(), inside = pan();
  inside.rotation.y = Math.PI / 2; turned.add(inside);  // the same pan along another axis, its handle ahead
  assert.ok(Math.abs(Math.abs(handleOf(T, turned).dir.z) - 1) < 0.01);
  assert.throws(() => handleOf(T, new T.Group()), /держать нечего/);
});

test('a thing lies across the palm, on the skin, its head at the thumb; its size is that of the file when a hand can hold such a handle', async () => {
  for (const side of ['L', 'R']) {
    const { perf } = await still(), palm = palmOf(T, perf, side), prop = holdThing(T, perf, pan(), side), ax = new T.Vector3(1, 0, 0).applyQuaternion(prop.model.getWorldQuaternion(new T.Quaternion()));
    assert.ok(Math.abs(prop.long - prop.file) < 1e-9, 'as in the file');
    assert.ok(ax.dot(palm.across) > 0.9 && Math.abs(ax.dot(palm.out)) < 0.05, `${side}: across the palm, to the thumb`);
    const skin = gaps(perf, prop, [palm.bone]);
    assert.ok(Math.min(...skin) > -0.012 && Math.min(...skin) < 0.006, `${side}: on the skin of the palm, ${Math.min(...skin)}`);
  }
  const { perf } = await still(), wide = palmOf(T, perf, 'R').wide;
  const beam = holdThing(T, perf, pan({ r: 0.09, head: 0.4 }), 'R'), wire = holdThing(T, perf, pan({ r: 0.006 }), 'R');
  assert.ok(beam.long < beam.file && beam.thick <= 0.31 * wide, 'a beam is made as thick as a hand can hold');
  assert.ok(wire.long > wire.file && wire.thick >= 0.09 * wide, 'and a wire is made thicker');
  assert.equal(holdThing(T, perf, pan(), 'R', { long: 0.7 }).long, 0.7, 'what is asked for is done');
});

test('the fingers lie on the handle, round or with edges, and do not go into it; the thumb closes over them', async () => {
  for (const [side, how] of [['R', {}], ['L', {}], ['R', { r: 0.03, head: 0.2 }], ['L', { r: 0.012, square: 0.02 }]]) {
    const it = await still(), { perf } = it, prop = holdThing(T, perf, pan(how), side, { long: how.r === 0.03 ? 0.6 : 0.44 }), F = perf.rig.fingers[side], names = ['index', 'middle', 'ring', 'pinky'];
    perf.pose(0.2, it.doc, it.sources, false);
    const open = names.map(n => Math.min(...gaps(perf, prop, [F[n][2]], how)));
    const layer = closeHand(it, prop, side, lengthOf(it), FPS);
    assert.match(layer.name, side === 'L' ? /^Левая кисть/ : /^Правая кисть/);
    perf.pose(0.2, it.doc, it.sources, false);
    names.forEach((n, k) => {
      const tip = Math.min(...gaps(perf, prop, [F[n][2]], how));
      assert.ok(open[k] > 0.03, `${n} was open: ${open[k]}`);
      assert.ok(tip < 0.004 && tip > -0.006, `${side} ${JSON.stringify(how)} ${n}: ${(tip * 1000).toFixed(1)} mm from the handle`);
      // the tip is on the far side of the handle: a fist beside it touches it too, but holds nothing
      const palm = palmOf(T, perf, side), q = perf.bones[palm.bone].getWorldQuaternion(new T.Quaternion()).multiply(perf.restTurn[palm.bone].clone().invert()), out = palm.out.clone().applyQuaternion(q);
      const axis = prop.hand.getWorldPosition(new T.Vector3());
      assert.ok(perf.bones[F[n][3]].getWorldPosition(new T.Vector3()).sub(axis).dot(out) > -0.3 * prop.thick, `${n} is round the handle`);
    });
    assert.ok(Math.min(...gaps(perf, prop, F.thumb.slice(1, 3), how)) > -0.006, 'the thumb is not in it either');
  }
});

test('fingers that play in the movement itself lie still on the handle all the way', async () => {
  const played = Object.fromEntries(['Index', 'Middle', 'Ring', 'Pinky'].flatMap(f => [1, 2, 3].map(k => [`RightHand${f}${k}`, t => 1.2 * Math.sin(Math.PI * t / 2) ** 2])));  // open, a fist in the middle, open
  const it = await man(2, () => [0, 0, 0], played), { perf } = it, F = perf.rig.fingers.R, last = F.index[1], shown = t => { perf.pose(t, it.doc, it.sources, false); return perf.bones[last].quaternion.clone(); };
  assert.ok(shown(0).angleTo(shown(1)) > 0.8, 'they do play');
  const prop = holdThing(T, perf, pan(), 'R', { long: 0.44 });
  closeHand(it, prop, 'R', lengthOf(it), FPS);
  const first = shown(0);
  for (const t of [0.3, 0.55, 1, 1.4, 2]) assert.ok(first.angleTo(shown(t)) < 0.03, `${t} s: turned away by ${first.angleTo(shown(t))}`);
});

test('a hold of one stretch takes nothing from the others, and what a person corrected over a hold stays when it is laid again', async () => {
  assert.deepEqual(among([{ from: 0, to: 2, both: false }], { from: 0.5, to: 1, both: true }), [{ from: 0, to: 0.5, both: false }, { from: 0.5, to: 1, both: true }, { from: 1, to: 2, both: false }]);
  assert.deepEqual(among([{ from: 0.2, to: 0.6, both: true }], { from: 0, to: 2, both: false }), [{ from: 0, to: 2, both: false }]);
  const it = await man(2), { perf } = it, long = lengthOf(it), prop = Object.assign(holdThing(T, perf, pan(), 'R', { long: 0.44 }), { path: 'pan.glb' }), own = it.doc.layers.length, tip = perf.rig.fingers.R.index[1], left = perf.rig.limbs.armL.upper;
  const shown = (t, i) => { perf.pose(t, it.doc, it.sources, false); return perf.bones[i].quaternion.clone(); }, open = shown(0, tip), hangs = shown(0, left);
  holdAgain(it, prop, long, FPS, among([], { from: 0, to: long, both: false }));
  assert.equal(it.doc.layers.length, own + 1);
  prop.put({ ...prop.place(), both: true });
  const laid = holdAgain(it, prop, long, FPS, among(holdOf(it.doc, 'pan.glb').parts, { from: 0.8, to: 1.4, both: true }));
  assert.deepEqual(laid.map(l => l.name), ['Правая кисть держит предмет', 'Левая рука держится за предмет', 'Левая кисть держит предмет']);
  const shut = shown(0, tip);
  assert.ok(open.angleTo(shut) > 0.3);
  for (const t of [0.4, 0.8, 0.9, 1.1, 1.4, 1.5, 2]) assert.ok(shut.angleTo(shown(t, tip)) < 0.03, `the first hand holds at ${t} s too`);
  assert.ok(hangs.angleTo(shown(1.1, left)) > 0.2 && hangs.angleTo(shown(0.4, left)) < 0.02 && hangs.angleTo(shown(1.8, left)) < 0.02, `the other one only where it was asked to: ${[0.4, 0.8, 1.1, 1.4, 1.8].map(t => hangs.angleTo(shown(t, left)))}`);

  const mine = { ...newLayer('Мои правки'), bones: { [perf.names[tip]]: { r: [{ t: 0, v: [0, 0, 15], e: 'line' }] } } }, weak = it.doc.layers.find(l => l.name.startsWith('Левая рука')), held = shown(0.2, tip);
  it.doc.layers.push(mine); weak.weight = 0.5;
  const moved = held.angleTo(shown(0.2, tip));
  assert.ok(moved > 0.2);
  prop.turnTo({ round: 0.0001 });
  holdAgain(it, prop, long, FPS, holdOf(it.doc, 'pan.glb').parts, true);
  assert.ok(it.doc.layers.at(-1) === mine && Math.abs(held.angleTo(shown(0.2, tip)) - moved) < 0.02, 'the correction is still there and still does the same');
  assert.equal(it.doc.layers.find(l => l.name === weak.name).weight, 0.5);
  assert.equal(it.doc.layers.length, own + 4, 'and nothing is laid twice');

  const kept = [...it.doc.layers];
  assert.throws(() => holdAgain(it, prop, long, FPS, [{ from: 0.4, to: 0.4, both: false }]), /отрезок/);
  assert.deepEqual(it.doc.layers, kept, 'a hold that failed leaves all as it was');
});

test('a hand holds one thing at a time: where it takes another one it lets go of the first, and neither spoils the other', async () => {
  const thing = (perf, name, how, side = 'R', both = false) => Object.assign(holdThing(T, perf, pan(how), side, { long: how.r > 0.02 ? 0.6 : 0.44, both }), { path: name });
  const alone = await man(2), broom = thing(alone.perf, 'broom.glb', { r: 0.03, head: 0.2 }), tip = alone.perf.rig.fingers.R.index[1];
  const shown = (it, t, i) => { it.perf.pose(t, it.doc, it.sources, false); return it.perf.bones[i].quaternion.clone(); };
  holdAgain(alone, broom, 2, FPS, [{ from: 0.8, to: 1.4, both: false }]);
  const round = shown(alone, 1.1, tip);

  const it = await man(2), { perf } = it, first = thing(perf, 'pan.glb', {});
  holdAgain(it, first, 2, FPS, [{ from: 0, to: 2, both: false }]);
  it.doc.layers.at(-1).bones[perf.names[perf.rig.hips]] = { p: [{ t: 1, v: [0, 0.05, 0] }] };  // what a person moves by hand may land in the layer of the hold itself
  const shut = shown(it, 0.3, tip);
  assert.ok(shut.angleTo(round) > 0.05, 'a thick handle and a thin one are held differently');
  holdAgain(it, thing(perf, 'broom.glb', { r: 0.03, head: 0.2 }), 2, FPS, [{ from: 0.8, to: 1.4, both: false }]);
  const both = when => { for (const [t, q] of [[0.3, shut], [1.1, round], [1.9, shut]]) assert.ok(shown(it, t, tip).angleTo(q) < 0.02, `${when}: at ${t} s the fingers lie on the thing that is held then, ${shown(it, t, tip).angleTo(q)}`); };
  both('taken');
  assert.deepEqual(holdOf(it.doc, 'pan.glb').parts, [{ from: 0, to: 0.8, both: false }, { from: 1.4, to: 2, both: false }]);
  holdAgain(it, first, 2, FPS, holdOf(it.doc, 'pan.glb').parts, true);
  both('the first one laid again');

  const two = await man(2), arm = two.perf.rig.limbs.armL.upper, hangs = shown(two, 1.1, arm), pair = thing(two.perf, 'pan.glb', {}, 'R', true);
  holdAgain(two, pair, 2, FPS, [{ from: 0, to: 2, both: true }]);
  const right = shown(two, 1.1, tip);
  assert.ok(hangs.angleTo(shown(two, 1.1, arm)) > 0.2);
  holdAgain(two, thing(two.perf, 'broom.glb', { r: 0.03, head: 0.2 }, 'L'), 2, FPS, [{ from: 0.8, to: 1.4, both: false }]);
  assert.ok(hangs.angleTo(shown(two, 1.1, arm)) < 0.02 && hangs.angleTo(shown(two, 0.3, arm)) > 0.2, 'the helping hand leaves the first thing for the other one and comes back');
  assert.ok(right.angleTo(shown(two, 1.1, tip)) < 0.02, 'the hand that leads holds on');
  assert.deepEqual(holdOf(two.doc, 'pan.glb').parts.map(p => p.both), [true, false, true]);
});

test('stretches of one hold keep each its own strength when it is laid again', async () => {
  const it = await man(2), { perf } = it, prop = Object.assign(holdThing(T, perf, pan(), 'R', { long: 0.44, both: true }), { path: 'pan.glb' }), parts = [{ from: 0.2, to: 0.7, both: true }, { from: 1.2, to: 1.7, both: true }];
  holdAgain(it, prop, 2, FPS, parts);
  const arms = () => it.doc.layers.filter(l => l.name === 'Левая рука держится за предмет');
  assert.equal(arms().length, 2);
  arms()[0].on = false; arms()[1].weight = 0.5;
  holdAgain(it, prop, 2, FPS, parts, true);
  assert.deepEqual(arms().map(l => [l.on, l.weight]), [[false, 1], [true, 0.5]]);
});

test('the layers of a hold remember how the thing lay, through a file too', async () => {
  const it = await still(), { perf } = it, long = lengthOf(it), prop = Object.assign(holdThing(T, perf, pan(), 'R', { long: 0.44 }), { path: 'pan.glb' });
  prop.hand.position.x = 0.03; prop.turnTo({ round: Math.PI / 2 });
  holdAgain(it, prop, long, FPS, [{ from: 0, to: long, both: false }]);
  const { place, parts } = holdOf(JSON.parse(JSON.stringify(it.doc)), 'pan.glb'), where = prop.holder.position.clone();
  assert.ok(parts.length === 1 && holdOf(it.doc, 'broom.glb') === null);
  prop.put({ long: 0.6, both: true, at: [0, 0, 0], turn: [0, 0, 0] });
  assert.ok(prop.holder.position.distanceTo(where) > 1e-4);
  prop.put(place);
  assert.ok(prop.long === 0.44 && !prop.both && prop.hand.position.x === 0.03 && Math.abs(prop.turns().round - Math.PI / 2) < 1e-9 && prop.holder.position.distanceTo(where) < 1e-9);
});

test('a thing is tilted to the fingers and off the palm alike in either hand', async () => {
  for (const side of ['R', 'L']) {
    const { perf } = await still(), palm = palmOf(T, perf, side), prop = holdThing(T, perf, pan(), side, { long: 0.44 }), head = () => { prop.holder.updateWorldMatrix(true, true); return new T.Vector3(1, 0, 0).applyQuaternion(prop.hand.getWorldQuaternion(new T.Quaternion())); };
    const plain = head();
    prop.turnTo({ fingers: 0.5 });
    assert.ok(head().dot(palm.along) > plain.dot(palm.along) + 0.3, `${side}: to the fingers`);
    prop.turnTo({ fingers: 0, off: 0.5 });
    assert.ok(head().dot(palm.out) > plain.dot(palm.out) + 0.3, `${side}: off the palm`);
    assert.deepEqual(Object.values(prop.turns()).map(v => Math.round(v * 1000) / 1000 + 0), [0, 0, 0.5]);
  }
});

/** Both hands are before the belly, a little apart, as they are when something is held in both. */
async function before() {
  const { perf } = await still(), { armL, armR } = perf.rig.limbs, belly = perf.restWorld[perf.rig.hips].clone().addScaledVector(perf.front, 0.34).add(new T.Vector3(0, 0.2, 0)), aside = new T.Vector3(0, 1, 0).cross(perf.front);
  perf.bones.forEach((b, i) => { b.position.copy(perf.rest[i].p); b.quaternion.copy(perf.rest[i].q); }); perf.root.updateMatrixWorld(true);
  perf.solveLimb(armL, belly.clone().addScaledVector(aside, 0.08)); perf.solveLimb(armR, belly.clone().addScaledVector(aside, -0.08));
  const track = [armL, armR].flatMap(l => [l.upper, l.lower, l.end]).map(i => new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, [0, 2], [0, 1].flatMap(() => perf.bones[i].quaternion.toArray())));
  return laid(perf, 2, track);
}

test('the other hand takes the handle beside the first one, does not break its wrist and lets go where it is told to', async () => {
  const own = await before(), { perf } = own, { armL } = perf.rig.limbs, long = lengthOf(own), prop = holdThing(T, perf, pan(), 'R', { long: 0.6, both: true });
  const layers = takeHold(own, prop, long, 24, [{ from: 0.5, to: long, both: true }]);
  assert.deepEqual(layers.map(l => l.name), ['Правая кисть держит предмет', 'Левая рука держится за предмет', 'Левая кисть держит предмет']);
  const near = t => { perf.pose(t, own.doc, own.sources, false); return Math.min(...gaps(perf, prop, [armL.end])); };
  assert.ok(near(1.2) < 0.008 && near(1.2) > -0.02, `the left palm is on the handle: ${near(1.2)}`);
  assert.ok(near(0.2) > 0.05, 'before that the hand is where the movement has it');
  assert.ok(Math.max(...prop.missed.map(m => m.by)) < 0.01, 'and it reaches');
  perf.pose(1.2, own.doc, own.sources, false);
  assert.ok(swingOf(T, perf, armL.end) < 95, `the wrist is bent by ${swingOf(T, perf, armL.end)}`);
  assert.throws(() => takeHold(own, prop, long, 24, [{ from: 1, to: 1, both: true }]), /конец должен быть позже начала/);
});

test('where a person has moved the arm that leads, the other hand comes after it when the hold is laid again', async () => {
  const it = await before(), { perf } = it, { armL, armR } = perf.rig.limbs, prop = Object.assign(holdThing(T, perf, pan(), 'R', { long: 0.6, both: true }), { path: 'pan.glb' }), parts = [{ from: 0, to: 2, both: true }];
  const near = () => { perf.pose(1, it.doc, it.sources, false); return Math.min(...gaps(perf, prop, [armL.end])); }, close = () => Math.abs(near()) < 0.012;
  holdAgain(it, prop, 2, FPS, parts);
  assert.ok(close(), `${near()}`);
  it.doc.layers.push({ ...newLayer('Правки поверх хвата'), bones: { [perf.names[armR.upper]]: { r: [{ t: 0, v: [0, 0, 25], e: 'line' }] } } });  // far enough whichever side of the handle the other palm lies on
  assert.ok(!close(), `the handle went away from the other hand: ${near()}`);
  perf.pose(1, it.doc, it.sources, false);
  const lead = perf.bones[armR.end].getWorldPosition(new T.Vector3());
  holdAgain(it, prop, 2, FPS, parts, true);
  assert.ok(close(), `and it is on the handle again: ${near()}`);
  assert.ok(perf.bones[armR.end].getWorldPosition(new T.Vector3()).distanceTo(lead) < 1e-3, 'the arm that leads is where the person has put it');
});

test('a hand that cannot reach the handle, a thing in the floor and a thing in the body are told with their frames', async () => {
  const it = await still(), { perf } = it, long = lengthOf(it), prop = holdThing(T, perf, pan(), 'R', { long: 0.6, both: true });
  takeHold(it, prop, long, FPS);  // the arms are apart: the left one does not come to the right hand
  const pose = t => perf.pose(t, it.doc, it.sources, false);
  const texts = p => thingMarks(perf, p, followThing(T, perf, p, pose, long, FPS), FPS).map(m => m.text);
  assert.ok(texts(prop).some(t => /^Левая рука не дотягивается до рукояти на \d+ см$/.test(t)), texts(prop).join('; '));
  const short = () => thingMarks(perf, prop, followThing(T, perf, prop, pose, long, FPS), FPS).find(m => /не дотягивается/.test(m.text));
  assert.ok(short().part === 'armL' && short().bone === perf.names[perf.rig.limbs.armL.end], 'it is told of the hand that is short, not of the one that holds');
  holdAgain(it, prop, long, FPS, [{ from: 0.2, to: 0.4, both: true }]);
  assert.ok(short().from > 0.2 - 1e-6 && short().to < 0.4 + 1e-6, `and of its own stretch: ${short().from}–${short().to}`);
  prop.drop();
  const pole = holdThing(T, perf, pan({ r: 0.02 }), 'R', { long: 4 });
  pole.hand.rotation.z = 0; pole.size(4);
  const way = new T.Vector3(1, 0, 0).applyQuaternion(pole.hand.getWorldQuaternion(new T.Quaternion()));
  pole.hand.quaternion.premultiply(new T.Quaternion().setFromUnitVectors(way, new T.Vector3(0, -1, 0)).premultiply(pole.holder.getWorldQuaternion(new T.Quaternion()).invert()).multiply(pole.holder.getWorldQuaternion(new T.Quaternion())));
  const marks = thingMarks(perf, pole, followThing(T, perf, pole, pose, long, FPS), FPS);
  assert.ok(marks.some(m => /^Предмет уходит в пол на \d+ см$/.test(m.text) && m.kind === 'thing' && m.from === 0), marks.map(m => m.text).join('; '));
});

test('a target stands on the floor with the size it is given, and a touch of it is a distance of nothing', async () => {
  const it = await still(), { perf } = it, prop = holdThing(T, perf, pan(), 'R', { long: 0.6 }), ball = new T.Group();
  ball.add(part(new T.SphereGeometry(1, 48, 32), 5, 7, 3));  // far from the middle of its file
  const target = standTarget(T, perf, ball, { long: 0.3 }), pose = t => perf.pose(t, it.doc, it.sources, false);
  const box = new T.Box3().setFromObject(target.root);
  assert.ok(Math.abs(box.min.y) < 1e-3 && Math.abs(box.max.y - 0.3) < 2e-3 && Math.abs(box.min.x + box.max.x) < 2e-3);
  pose(0);
  const head = new T.Vector3(0.12, 0, 0).applyMatrix4(prop.model.matrixWorld);
  target.root.position.copy(head).setY(head.y - 0.15); target.root.updateMatrixWorld(true);
  assert.ok(reachOf(T, prop, target, pose, [0])[0] <= TOUCH, 'the ball is right at the head of the pan');
  target.root.position.x += 0.12 * 2.9 + 0.15 + 0.5; target.root.updateMatrixWorld(true);
  assert.ok(reachOf(T, prop, target, pose, [0])[0] > 0.2);
});
