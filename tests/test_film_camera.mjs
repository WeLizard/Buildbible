import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from '../src/buildbible/web/vendor/three/three.module.js';
import { fit, hazeAt, lookedAt, putOn, roomIn, takeAt, wayOf } from '../src/buildbible/extensions/motion_studio/ui/bench/film-camera.mjs';
import { timeline } from '../src/buildbible/extensions/motion_studio/ui/bench/film-time.mjs';
import { filmRecipe } from '../src/buildbible/extensions/motion_studio/ui/bench/film-dialog.mjs';

const vec = (...args) => new T.Vector3(...args), FPS = 30;
/** Two seconds it stands; in the next two a foot is under the floor and the arms are wide; then it stands again. */
const stood = i => ({ wide: i >= 60 && i < 120 ? 1.5 : 0.3, low: i >= 60 && i < 120 ? -0.04 : 0 });
const figure = (of = stood) => i => {
  const { wide, low, x = 0 } = of(i);
  return { box: new T.Box3(vec(x - wide, low, -0.2), vec(x + wide, 1.7, 0.2)), head: vec(x, 1.6, 0), face: vec(x, 1.55, 0.1) };
};
const CUTS = [{ at: 0, camera: 'wide' }, { at: 2, camera: 'wide' }, { at: 4, camera: 'face' }].map(s => ({ yaw: 0, elevation: 0, framing: 1, ...s, cut: true }));
function filmed(shots, of, { camera = 'wide', format = 9 / 16, face = 0.2 } = {}) {
  const clock = timeline(filmRecipe({ fps: FPS, shots, camera, yaw: 0, elevation: 0, framing: 1 }), 6), way = wayOf(T, clock, figure(of), face);
  const cam = new T.PerspectiveCamera(33, format, 0.015, 80);
  return { clock, way, at: i => { const distance = fit(T, cam, clock, way, 0, i); return { distance, eye: cam.position.clone(), aim: cam.getWorldDirection(vec()).multiplyScalar(distance).add(cam.position) }; },
    /** How much of the height of the picture the figure takes at this moment. */
    tall: i => { fit(T, cam, clock, way, 0, i); const k = 1.7 * way.scale, y = v => vec(0, v, 0).project(cam).y; return (y(k) - y(0)) / 2; } };
}

test('what lies between two hard cuts is a take of its own, and a smooth pan does not end one', () => {
  const takes = shots => timeline(filmRecipe({ fps: FPS, shots }), 6).takes;
  assert.deepEqual(takes([]), [{ from: 0, to: 180 }]);
  assert.deepEqual(takes(CUTS), [{ from: 0, to: 59 }, { from: 60, to: 119 }, { from: 120, to: 180 }]);
  assert.deepEqual(takes(CUTS.map((s, i) => ({ ...s, cut: i === 2 }))), [{ from: 0, to: 119 }, { from: 120, to: 180 }]);
  assert.deepEqual(takes([{ ...CUTS[0] }, { ...CUTS[1], at: 2.001 }, { ...CUTS[2], at: 2.01 }]).map(t => t.from), [0, 61], 'a take that no frame falls into is not one');
});

test('a wide plan holds its own take: arms spread later do not make the one who stands small', () => {
  const cut = filmed(CUTS), one = filmed([]);
  assert.ok(cut.tall(30) > 0.8, 'it stands over the whole height of the picture');
  assert.ok(one.tall(30) < 0.55, 'without a cut the camera stays, so the whole movement has to be seen');
  assert.ok(Math.abs(cut.tall(90) - one.tall(90)) < 0.03, 'the take with the wide arms is seen as it was');
});

test('the camera is in its place on the very first frame after a cut', () => {
  const { at, way } = filmed(CUTS);
  for (const [first, later] of [[60, 90], [120, 150]]) {
    assert.ok(at(first).aim.distanceTo(at(later).aim) < 1e-6 && Math.abs(at(first).distance - at(later).distance) < 1e-6);
    assert.ok(at(first - 1).aim.distanceTo(at(first - 30).aim) < 1e-6, 'and does not leave before it');
  }
  assert.ok(at(120).aim.distanceTo(takeAt(way, 120).smoothed[0].face) < 1e-6, 'the face is in the middle at once');
  const far = filmed(CUTS, i => ({ ...stood(i), x: i < 60 ? 0 : 2 }));
  assert.ok(Math.abs(far.at(60).aim.x - far.at(59).aim.x - 2 * far.way.scale) < 1e-6, 'one who stands elsewhere after the cut is looked at there');
});

test('every take stands on the floor, but one that is filmed in the air stays there', () => {
  const lows = of => { const { way } = filmed(CUTS, of); return way.takes.map(t => Math.min(...t.smoothed.map(k => k.whole.min.y)) / way.scale); };
  assert.ok(lows().every(y => Math.abs(y) < 1e-9), 'a foot that went through the floor in one take does not lift the others over it');
  const jump = lows(i => ({ ...stood(i), low: i >= 60 && i < 120 ? 0.4 : 0 }));
  assert.ok(Math.abs(jump[0]) < 1e-9 && jump[1] > 0.35, 'a jump is not put on the ground');
  const { way: cut } = filmed(CUTS), group = new T.Group();
  for (const [take, low] of [[cut.takes[0], 0], [cut.takes[1], -0.04]]) {
    putOn(group, cut, take);
    assert.ok(Math.abs(vec(0, low, 0).applyMatrix4(group.matrixWorld).y) < 1e-9, 'and the figure is put there when it is drawn');
  }
  const { way } = filmed([]);
  assert.equal(way.takes[0].drop, 0, 'a film without cuts stands as it did');
});

test('a figure that does not reach the corners of its box is taken closer, up to the margin and no further', () => {
  // it turns round with a tail: the box round all of it is a square the figure never fills
  const points = i => { const a = i / 180 * 2 * Math.PI; return [vec(0, 0, 0), vec(0, 1.7, 0), vec(0.6 * Math.sin(a), 0.9, 0.6 * Math.cos(a))]; }, at = i => ({ box: new T.Box3().setFromPoints(points(i)), head: vec(0, 1.6, 0), face: vec(0, 1.6, 0) });
  const framed = framing => {
    const clock = timeline(filmRecipe({ fps: FPS, shots: [{ at: 0, camera: 'wide', yaw: 0, elevation: 6, framing, cut: true }] }), 6), way = wayOf(T, clock, at);
    return roomIn(T, clock, way, points, 0, { aspect: 9 / 16, every: 1 })[0];
  };
  const room = framed(1);
  assert.ok(room > 1.1, String(room));
  const left = framed(room);
  assert.ok(left > 0.93 && left < 1.001, `the camera has come up to the figure and nothing of it is lost: ${left}`);
});

test('the front is where the shoulders say, a small tilt of them does not turn the camera', () => {
  const bones = (turn, names) => names.map((name, k) => { const b = new T.Bone(); b.name = name; b.position.set(k ? -0.2 : 0.2, 1.4, 0).applyAxisAngle(vec(0, 1, 0), turn); b.updateMatrixWorld(true); return b; });
  const rig = { limbs: { armL: { upper: 0 }, armR: { upper: 1 } } }, seen = (turn, names = ['a', 'b'], limbs = rig) => lookedAt(T, bones(turn, names), limbs);
  assert.equal(seen(0.2).facing, 0);
  assert.ok(Math.abs(seen(0.2).heading - 0.2) < 1e-6);
  assert.ok(Math.abs(seen(Math.PI / 2 + 0.1).facing - Math.PI / 2) < 1e-6 && Math.abs(seen(0.7).facing - 0.7) < 1e-6);
  assert.ok(Math.abs(seen(0.7, ['shoulder.l', 'Shoulder_R'], { limbs: {} }).facing - 0.7) < 1e-6, 'a rig nobody has read tells its shoulders by name');
  assert.deepEqual(lookedAt(T, [], { limbs: {} }), { heading: 0, facing: 0, found: false });
});

test('the haze does not grow over a figure that is taken from afar, and is as it was from near', () => {
  assert.equal(hazeAt(0.6), 1);
  assert.equal(hazeAt(3.5), 1);
  for (const far of [6, 10]) assert.ok(Math.abs(hazeAt(far) * far - 3.5) < 1e-9, 'as much of it lies before the figure as from near');
});
