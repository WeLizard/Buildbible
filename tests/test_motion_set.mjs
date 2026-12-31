// The game set: what follows what, and the figure that goes over the floor from state to state.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { arrows, exitOf, goesRound, passage, place, suited, turningOf } from '../src/buildbible/extensions/motion_studio/ui/bench/states.mjs';
import { Animator, wayOf } from '../src/buildbible/extensions/motion_studio/ui/bench/animator.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';

const near = (a, b, e = 1e-3) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);
const states = ids => ids.map(id => ({ id, title: id }));

test('a state goes round by its name until the owner says otherwise', () => {
  assert.deepEqual(['idle', 'walk', 'jog', 'walk_start', 'idle_stretch', 'turn_l45', 'jump', 'wave'].map(id => goesRound({ id })), [true, true, true, false, false, false, false, false]);
  assert.equal(goesRound({ id: 'wave', autoLoop: true }), true);
  assert.equal(goesRound({ id: 'walk', loop: false }), false);
  assert.equal(goesRound({ id: 'jump', loop: true }), true);
});

test('a start and a stop stand between two states when the set has them', () => {
  const all = states(['idle', 'walk_start', 'walk', 'walk_stop', 'sprint_start', 'sprint']), ready = new Set(all.map(s => s.id));
  assert.deepEqual(passage(all, 'walk', 'idle', ready), { play: 'walk_start', next: 'walk', says: 'idle, потом walk_start, потом walk' });
  assert.equal(passage(all, 'walk', 'idle', ready, false).play, 'walk');
  assert.equal(passage(all, 'idle', 'walk', ready).play, 'walk_stop');
  assert.equal(passage(all, 'idle', 'walk', new Set(['idle', 'walk'])).play, 'idle', 'an empty stop is passed by');
  assert.equal(passage(all, 'sprint', 'walk', ready).play, 'sprint', 'a walk becomes a run without a start');
  assert.equal(exitOf('turn_l45', new Set(['walk', 'turn_l45']), 'walk'), 'walk');
  assert.equal(turningOf(states(['turn_l45', 'turn_right_90']), new Set(['turn_l45', 'turn_right_90']), 'r'), 'turn_right_90');
});

test('the scheme keeps every state in its own place and an arrow leads only to states of the set', () => {
  const all = states(['idle', 'walk_start', 'walk', 'walk_stop', 'jog', 'turn_l45', 'turn_r45', 'sprint_start', 'sprint_stop', 'idle_nails', 'idle_hip', 'jump', 'attack', 'victory', 'dodge']);
  const p = place(all), boxes = [...p.at.values()];
  assert.equal(boxes.length, all.length);
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach(b => assert.ok(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y, `${a.state.id} lies on ${b.state.id}`)));
  assert.ok(boxes.every(b => b.x + b.w <= p.width && b.y + b.h <= p.height));
  // what is made once stands in one frame at the left of the standing figure, what it does going at the right
  const idle = p.at.get('idle'), [once, pauses] = ['once', 'pauses'].map(id => p.frames.find(f => f.id === id));
  assert.ok(['jump', 'attack', 'turn_l45'].every(id => p.at.get(id).frame === 'once' && p.at.get(id).x + p.at.get(id).w < idle.x));
  assert.ok(['walk', 'jog'].every(id => !p.at.get(id).frame && p.at.get(id).x > idle.x + idle.w) && pauses.y > idle.y + idle.h);
  for (const b of boxes.filter(x => x.frame)) { const f = b.frame === 'once' ? once : pauses; assert.ok(b.x > f.x && b.y > f.y && b.x + b.w < f.x + f.w && b.y + b.h < f.y + f.h, `${b.state.id} is out of its frame`); }
  const ids = new Set(all.map(s => s.id));
  assert.ok(arrows(all).every(a => ids.has(a.from) && ids.has(a.to)));
  assert.ok(arrows(states(['idle', 'walk'])).some(a => a.from === 'walk' && a.to === 'idle'));
});

test('a movement is offered to the state it is named for, the liked one first', () => {
  const list = [{ code: 'k01', title: 'Крадётся вдоль стены' }, { code: 'k02', title: 'Бежит со всех ног' }, { code: 'k03', title: 'Идёт вразвалку' }, { code: 'k04', title: 'Идёт бодро', liked: true }, { code: 'walk', title: 'ходьба' }];
  assert.deepEqual(suited({ id: 'walk' }, list).map(x => x.movement.code), ['walk', 'k04', 'k03']);
  assert.deepEqual(suited({ id: 'sprint' }, list).map(x => x.movement.code), ['k02']);
  assert.deepEqual(suited({ id: 'wave' }, list), []);
});

// ---- a small figure under an armature measured in centimetres, as games keep it -----------------------------
function figure() {
  const root = new THREE.Group(), armature = new THREE.Group();
  armature.scale.setScalar(0.01); armature.rotation.x = Math.PI / 2;  // Z up inside, as from Blender
  root.add(armature);
  const make = (name, parent, x, y, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, z); parent.add(b); return b; };
  const base = make('Root', armature, 0, 0, 0), hips = make('Hips', base, 0, 0, -100);
  for (const [side, x] of [['Left', 10], ['Right', -10]]) {
    const up = make(`${side}UpLeg`, hips, x, 0, 0), leg = make(`${side}Leg`, up, 0, 2, 45), foot = make(`${side}Foot`, leg, 0, -2, 45);
    make(`${side}ToeBase`, foot, 0, 15, 8);
  }
  root.updateMatrixWorld(true);
  return root;
}
const TAU = Math.PI * 2, times = (len, n = 31) => Array.from({ length: n }, (_, f) => len * f / (n - 1));
/** `way(t)` → [x, z, turn] of the pelvis in metres; `leg(t)` — how far the left thigh is swung. */
function clip(name, len, way, leg = () => 0) {
  const at = times(len), up = new THREE.Quaternion(), swing = new THREE.Quaternion();
  return new THREE.AnimationClip(name, len, [
    new THREE.VectorKeyframeTrack('Hips.position', at, at.flatMap(t => { const [x, z] = way(t); return [x * 100, z * 100, -100]; })),
    new THREE.QuaternionKeyframeTrack('Hips.quaternion', at, at.flatMap(t => up.setFromAxisAngle(new THREE.Vector3(0, 0, -1), way(t)[2] || 0).toArray())),
    new THREE.QuaternionKeyframeTrack('LeftUpLeg.quaternion', at, at.flatMap(t => swing.setFromAxisAngle(new THREE.Vector3(1, 0, 0), leg(t)).toArray())),
  ]);
}
const stand = clip('idle', 2, t => [0.02 * Math.sin(TAU * t / 2), 0], t => 0.05 * Math.sin(TAU * t / 2));
const walk = clip('walk', 1, t => [0.03 * Math.sin(TAU * t), 1.2 * t], t => 0.5 * Math.sin(TAU * t));
const run = clip('run', 0.8, t => [0, 2.4 * t], t => 0.8 * Math.sin(TAU * (t / 0.8 + 0.25)));
const turn = clip('turn_l90', 1, t => [0, 0, Math.PI / 2 * t], t => 0.2 * Math.sin(TAU * t));

function player(ids) {
  const perf = new Performer(THREE, figure()), a = new Animator(THREE, perf), all = { idle: stand, walk, run, turn_l90: turn };
  a.states = states(ids); a.pauses = false;
  ids.forEach(id => a.learn({ id }, { perf, sources: { base: perf.source(all[id]), strips: new Map() }, doc: newDoc() }));
  const hips = () => perf.bones[perf.byName.get('Hips')].getWorldPosition(new THREE.Vector3());
  const go = (sec, see = () => {}) => { for (let k = 0; k < Math.round(sec * 60); k += 1) { a.step(1 / 60); a.pose(); see(); } };
  return { a, perf, hips, go, leg: () => perf.bones[perf.byName.get('LeftUpLeg')].getWorldQuaternion(new THREE.Quaternion()) };
}

test('the figure faces where its toes point and a walk is told from a sway', () => {
  const perf = new Performer(THREE, figure()), of = (c, round) => wayOf(THREE, perf, { sources: { base: perf.source(c), strips: new Map() }, doc: newDoc() }, round);
  near(perf.front.z, 1);
  const w = of(walk, true), i = of(stand, true), t = of(turn, false);
  near(w.end[1], 1.2); near(w.end[0], 0); near(w.speed, 1.2, 0.01); assert.equal(w.moves, true);
  assert.equal(i.moves, false); near(i.at(0.5)[0], 0);
  near(t.end[2], Math.PI / 2);
});

test('a walk goes on over the floor round after round without a jump back', () => {
  const { a, hips, go } = player(['idle', 'walk']);
  a.ask('walk'); a.pose();
  let last = hips(), most = 0;
  go(5, () => { const now = hips(); most = Math.max(most, now.distanceTo(last)); last = now; });
  near(hips().z, 6, 0.05);
  assert.ok(most < 1.3 / 60 + 0.004, `a step of ${most} m in a frame`);
  near(a.speed, 1.2, 0.02);
});

test('after a turn the figure goes the way it has turned to', () => {
  const { a, hips, go, perf } = player(['idle', 'walk', 'turn_l90']);
  a.ask('idle'); a.pose(); go(0.5);
  a.ask('turn_l90'); go(1.6);
  assert.equal(a.now, 'idle', 'a turn made once leads back to standing');
  near(perf.facing().x, 1, 0.02);
  const from = hips();
  a.ask('walk'); go(3);
  const way = hips().sub(from);
  assert.ok(way.x > 3 && Math.abs(way.z) < 0.15, `went ${way.x}, ${way.z}`);
});

test('a crossfade has no jump, and interrupted in the middle has none either', () => {
  const { a, go, leg } = player(['idle', 'walk', 'run']);
  a.ask('idle'); a.pose(); go(0.7);
  let last = leg(), most = 0;
  const see = () => { const now = leg(); most = Math.max(most, now.angleTo(last)); last = now; };
  a.ask('walk'); go(0.1, see); a.ask('run'); go(0.08, see); a.ask('idle'); go(1, see);
  assert.ok(most < 0.16, `a turn of ${most} in a frame`);
  assert.equal(a.layers.length, 1, 'what has faded away is let go of');
});

test('from a walk into a run the legs go on from where they are', () => {
  const { a, go } = player(['idle', 'walk', 'run']);
  a.ask('walk', false); go(1.35);
  const before = a.layers.at(-1).t;
  a.ask('run');
  const l = a.layers.at(-1), phase = (l.t / 0.8 + 0.25) % 1;
  assert.ok(Math.abs(((phase - before) + 1.5) % 1 - 0.5) < 0.06, `the walk is at ${before}, the run at ${phase}`);
});

test('two states mixed by half take steps together at a speed between them', () => {
  const { a, go } = player(['idle', 'walk', 'run']);
  a.mix('walk', 'run', 0.5); go(4);
  const [x, y] = a.layers;
  assert.equal(a.now, '');
  assert.ok(Math.abs((((y.t / 0.8 + 0.25) - x.t) + 2.5) % 1 - 0.5) < 0.06, 'one phase');
  assert.ok(a.speed > 1.4 && a.speed < 2.3, String(a.speed));
});

test('a figure that stands does something by itself and comes back to rest', () => {
  const { a, go, perf } = player(['idle']);
  a.learn({ id: 'idle_nails' }, { perf, sources: { base: perf.source(clip('n', 1, () => [0, 0], t => 0.3 * Math.sin(Math.PI * t))), strips: new Map() }, doc: newDoc() });
  a.pauses = true; a.ask('idle');
  // when it comes is up to chance, so it is waited for: once it has begun, it must end by itself
  let seen = 0, back = false;
  go(12, () => { if (back) return; if (a.now === 'idle_nails') seen += 1; else if (seen) back = true; });
  assert.ok(back && seen > 20 && seen < 90, String(seen));
  a.stop();
  near(perf.root.position.length(), 0); near(perf.root.quaternion.w, 1);
});
