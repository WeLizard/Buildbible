// Poses mixed as an engine mixes them (blend.mjs) and bones no clip moves (bonelaws.mjs), on a figure of two arms and two
// legs whose bones stand along the axes, so what has to come out is known by heart.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from '../src/buildbible/web/vendor/three/three.module.js';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { GraphPose } from '../src/buildbible/extensions/motion_studio/ui/bench/blend.mjs';
import { boneLaws } from '../src/buildbible/extensions/motion_studio/ui/bench/bonelaws.mjs';
import { newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';

const DEG = Math.PI / 180, X = new T.Vector3(1, 0, 0), Y = new T.Vector3(0, 1, 0), Z = new T.Vector3(0, 0, 1);
const near = (a, b, e = 1e-4) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);
const at = (v, x, y, z, e = 1e-4) => { near(v.x, x, e); near(v.y, y, e); near(v.z, z, e); };
const about = (axis, deg) => new T.Quaternion().setFromAxisAngle(axis, deg * DEG);

/** The left arm goes along +X; under the forearm hang a twist piece and a volume bone at the elbow. */
function figure() {
  const root = new T.Group(), make = (name, up, x, y, z) => { const b = new T.Bone(); b.name = name; b.position.set(x, y, z); up.add(b); return b; };
  const hips = make('Hips', make('Root', root, 0, 0, 0), 0, 1, 0), spine = make('Spine', hips, 0, 0.2, 0);
  for (const [s, k] of [['Left', 1], ['Right', -1]]) {
    const foot = make(`${s}Foot`, make(`${s}Leg`, make(`${s}UpLeg`, hips, 0.1 * k, 0, 0), 0, -0.5, 0.01), 0, -0.4, -0.01);
    make(`${s}ToeBase`, foot, 0, -0.05, 0.1);
    make(`${s}Hand`, make(`${s}ForeArm`, make(`${s}Arm`, spine, 0.15 * k, 0.2, 0), 0.3 * k, 0, 0), 0.3 * k, 0, 0);
  }
  const upper = root.getObjectByName('LeftArm');
  make('piece', upper, 0.45, 0, 0); make('elbow', upper, 0.3, 0, 0); make('LeftToe2', root.getObjectByName('LeftFoot'), 0.02, -0.05, 0.1); make('skirt', hips, 0, 0, 0.1);
  root.updateMatrixWorld(true);
  return new Performer(T, root);
}
const bone = (perf, n) => perf.bones[perf.byName.get(n)], D = (perf, n) => perf.turnOf(perf.byName.get(n)), where = (perf, n) => bone(perf, n).getWorldPosition(new T.Vector3());
// vectors in the file are in the axes of Blender: (x, y, z) there is (x, z, −y) here
const LAWS = {
  segments: [{ name: 'forearm', A: 'LeftForeArm', B: 'LeftHand', P: 'LeftArm', D: 'LeftForeArm', a_rest: [1, 0, 0] }],
  twist: [{ bone: 'piece', segment: 'forearm', f: 0.5 }],
  inputs: [{ name: 'bend', segment: 'forearm', k: [0, 0, 1] }],  // around the vertical
  helpers: [{ bone: 'elbow', X: 'LeftArm', Y: 'LeftForeArm', pivot: 'LeftForeArm', w: 0.5, loc: [{ input: 'bend', x: [0, 60, 120], t: [0, 0, 0, 0, 0, 0.02, 0, 0, 0.06], r: [0, 0, 0, 0, 0, 0, 0, 0, 0] }] }],
  toes: [{ bone: 'LeftToe2', src: 'LeftToeBase', share: 0.5 }],
  follow: [{ bone: 'skirt', src: 'LeftUpLeg', share: 0.4, orient: 'owner' }],
};

test('a piece of a forearm takes the bend whole and the twist by its share', () => {
  const perf = figure(), laws = boneLaws(T, perf, LAWS), fore = bone(perf, 'LeftForeArm');
  assert.deepEqual([laws.bones, laws.lost], [4, []]);
  fore.quaternion.copy(about(X, 80)); perf.root.updateMatrixWorld(true); laws.apply();
  near(D(perf, 'piece').angleTo(about(X, 40)), 0, 1e-3);
  fore.quaternion.copy(about(Z, 90)); perf.root.updateMatrixWorld(true); laws.apply();
  near(D(perf, 'piece').angleTo(about(Z, 90)), 0, 1e-3);
});

test('a volume bone stands half-way in the bend and is pushed out by the table, whichever way the whole figure is turned', () => {
  for (const turned of [0, 130]) {
    const perf = figure(), laws = boneLaws(T, perf, LAWS), round = about(Y, turned);
    perf.root.quaternion.copy(round);
    bone(perf, 'LeftForeArm').quaternion.copy(about(Y, 90)); perf.root.updateMatrixWorld(true); laws.apply();
    near(laws.values().bend, 90, 1e-3);
    near(D(perf, 'elbow').angleTo(round.clone().multiply(about(Y, 45))), 0, 1e-3);
    const out = where(perf, 'elbow').sub(where(perf, 'LeftForeArm'));
    at(out, 0, 0.04, 0);  // half-way between the two rows of the table: up in the file, up here
  }
});

test('toes follow one bone, and a bone may follow another in its own axes', () => {
  const perf = figure(), laws = boneLaws(T, perf, LAWS);
  bone(perf, 'LeftToeBase').quaternion.copy(about(X, -40)); bone(perf, 'LeftUpLeg').quaternion.copy(about(X, 50)); perf.root.updateMatrixWorld(true); laws.apply();
  near(bone(perf, 'LeftToe2').quaternion.angleTo(about(X, -20)), 0, 1e-3);
  near(bone(perf, 'skirt').quaternion.angleTo(about(X, 20)), 0, 1e-3);
});

test('names the figure does not have are told, and the laws without them still work', () => {
  const laws = boneLaws(T, figure(), { ...LAWS, toes: [{ bone: 'Tail', src: 'LeftToeBase', share: 1 }] });
  assert.deepEqual([laws.lost, laws.bones], [['Tail'], 3]);
  assert.equal(boneLaws(T, figure(), null), null);
});

test('the rules of a figure bring its bones into every pose, a distance between two bones may drive a shape', () => {
  const perf = figure(), mesh = new T.Mesh(new T.BufferGeometry());
  Object.assign(mesh, { morphTargetDictionary: { Corr_near: 0 }, morphTargetInfluences: [0] }); perf.shapes.set('Corr_near', [{ mesh, index: 0 }]);
  perf.setCorrectives({ rules: [{ name: 'Corr_near', kind: 'table', input: { type: 'distance', a: 'LeftHand', b: 'LeftArm' }, x: [0.3, 0.6], y: [1, 0] }], params: {}, bones: LAWS });
  const clip = new T.AnimationClip('bend', 1, [new T.QuaternionKeyframeTrack('LeftForeArm.quaternion', [0, 1], [...about(Y, 90).toArray(), ...about(Y, 90).toArray()])]);
  perf.pose(0.5, newDoc(), { base: perf.source(clip), strips: new Map() }, false);
  near(D(perf, 'elbow').angleTo(about(Y, 45)), 0, 1e-3);
  near(mesh.morphTargetInfluences[0], (0.6 - Math.hypot(0.3, 0.3)) / 0.3);
});

// ---- the figure under an animator ----------------------------------------------------------------------------------

const still = (perf, turns, more = []) => ({ src: perf.source(new T.AnimationClip('c', 1, [...Object.entries(turns).map(([n, q]) => new T.QuaternionKeyframeTrack(`${n}.quaternion`, [0, 1], [...q.toArray(), ...q.toArray()])), ...more])), way: null, drift: null });
const voice = (clip, w, more = {}) => ({ clip, w, at: 0, goes: 1, ...more }), layer = (voices, more = {}) => ({ weight: 1, adds: false, mask: null, voices, ...more });

test('two clips are mixed by turn, and one that does not move a bone leaves it at rest', () => {
  const perf = figure(), p = new GraphPose(T, perf, new Map([['a', still(perf, { Spine: about(X, 0), LeftArm: about(Z, 40) })], ['b', still(perf, { Spine: about(X, 60) })]]));
  p.pose([layer([voice('a', 0.5), voice('b', 0.5)])]);
  near(bone(perf, 'Spine').quaternion.angleTo(about(X, 30)), 0, 1e-3);
  near(bone(perf, 'LeftArm').quaternion.angleTo(about(Z, 20)), 0, 2e-3);
  // the same turn written with the other sign is the same turn
  const flipped = still(perf, { Spine: new T.Quaternion(-Math.sin(30 * DEG), 0, 0, -Math.cos(30 * DEG)) });
  p.clips.set('b', flipped); p.pose([layer([voice('a', 0.5), voice('b', 0.5)])]);
  near(bone(perf, 'Spine').quaternion.angleTo(about(X, 30)), 0, 1e-3);
});

test('a layer covers only the bones of its mask and only those its clip moves, by its strength', () => {
  const perf = figure(), p = new GraphPose(T, perf, new Map([['walk', still(perf, { Spine: about(X, 20), LeftArm: about(Z, 10), LeftUpLeg: about(X, 30) })], ['wave', still(perf, { LeftArm: about(Z, 90), LeftUpLeg: about(X, -80) })]]));
  p.pose([layer([voice('walk', 1)]), layer([voice('wave', 1)], { mask: ['Spine', 'LeftArm'], weight: 0.5 })]);
  near(bone(perf, 'LeftArm').quaternion.angleTo(about(Z, 50)), 0, 1e-3);
  near(bone(perf, 'Spine').quaternion.angleTo(about(X, 20)), 0, 1e-3);
  near(bone(perf, 'LeftUpLeg').quaternion.angleTo(about(X, 30)), 0, 1e-3);
  p.pose([layer([voice('walk', 1)]), layer([voice('wave', 1)], { weight: 0 })]);
  near(bone(perf, 'LeftArm').quaternion.angleTo(about(Z, 10)), 0, 1e-3);
});

test('a layer that is added brings how far its clip is from its first frame', () => {
  const perf = figure(), nod = { src: perf.source(new T.AnimationClip('nod', 1, [new T.QuaternionKeyframeTrack('Spine.quaternion', [0, 1], [...about(X, 15).toArray(), ...about(X, 35).toArray()])])), way: null, drift: null };
  const p = new GraphPose(T, perf, new Map([['base', still(perf, { Spine: about(X, 10) })], ['nod', nod]]));
  p.pose([layer([voice('base', 1)]), layer([voice('nod', 1, { at: 1 })], { adds: true })]);
  near(bone(perf, 'Spine').quaternion.angleTo(about(X, 30)), 0, 1e-3);
});

test('helper bones and shapes are counted from the mixture, not mixed', () => {
  const perf = figure();
  perf.setCorrectives({ params: {}, bones: LAWS });
  const p = new GraphPose(T, perf, new Map([['a', still(perf, { LeftForeArm: about(Y, 0) })], ['b', still(perf, { LeftForeArm: about(Y, 120) })]]));
  p.pose([layer([voice('a', 0.5), voice('b', 0.5)])]);
  near(where(perf, 'elbow').y - where(perf, 'LeftForeArm').y, 0.02, 1e-3);  // at 60° the table says 0.02; half of 120° would be 0.03
});

test('the figure goes over the floor with its clips, also through the end of a round, and turns with them', () => {
  const perf = figure(), straight = { at: t => [0, 2 * t, 0] }, walk = { ...still(perf, { Spine: about(X, 5) }), way: straight }, stand = still(perf, { Spine: about(X, 0) });
  const p = new GraphPose(T, perf, new Map([['walk', walk], ['stand', stand], ['treadmill', { ...stand, drift: [0, 1] }], ['turn', { ...stand, way: { at: t => [0, 0, Math.PI / 2 * t] } }]]));
  p.go([layer([voice('walk', 1, { at: 0.9 })])], 0.2);
  near(p.place.z, 0.4);
  p.go([layer([voice('walk', 0.5, { at: 0.1 }), voice('stand', 0.5)])], 0.1); near(p.place.z, 0.5);
  p.go([layer([voice('treadmill', 1)])], 0.1); near(p.place.z, 0.6);
  p.go([layer([voice('turn', 1)])], 1); near(p.place.turn, Math.PI / 2);
  p.go([layer([voice('walk', 1)])], 0.5); near(p.place.x, 1); near(p.place.z, 0.6);
  p.pose([layer([voice('stand', 1)])]);
  at(where(perf, 'Hips'), 1, 1, 0.6); near(perf.facing().x, 1, 1e-3);
});
