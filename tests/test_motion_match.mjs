// The character against its video: what is not like it is found by the tool. And the carry that puts a hand where it was.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { carryClip } from '../src/buildbible/extensions/motion_studio/ui/bench/carry.mjs';
import { lay, looseFeet, takePart } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';
import { compare, differences, filmedInside, lack, leaveOut, likeness, timesInside, videoStart } from '../src/buildbible/extensions/motion_studio/ui/bench/match.mjs';

const V = (...a) => new THREE.Vector3(...a);

/** A figure in a T-pose that looks along +Z. `upper`/`fore` are the two halves of its arms, `tip` how its last phalanx is bent. */
function figure({ upper = 0.3, fore = 0.25, thigh = 0.45, shin = 0.45, tip = 0 } = {}) {
  const root = new THREE.Group();
  const make = (name, parent, x, y, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, z); parent.add(b); return b; };
  const hips = make('Hips', root, 0, thigh + shin + 0.08, 0), spine = make('Spine', hips, 0, 0.15, 0), chest = make('Spine1', spine, 0, 0.2, 0);
  const neck = make('Neck', chest, 0, 0.2, 0); make('HeadTop_End', make('Head', neck, 0, 0.08, 0), 0, 0.2, 0);
  for (const [side, s] of [['Left', 1], ['Right', -1]]) {
    const up = make(`${side}UpLeg`, hips, 0.1 * s, 0, 0), leg = make(`${side}Leg`, up, 0, -thigh, 0), foot = make(`${side}Foot`, leg, 0, -shin, 0);
    make(`${side}ToeBase`, foot, 0, -0.08, 0.15);
    const arm = make(`${side}Arm`, chest, 0.18 * s, 0.15, 0), low = make(`${side}ForeArm`, arm, upper * s, 0, 0), hand = make(`${side}Hand`, low, fore * s, 0, 0);
    for (const [name, z] of [['Index', 0.03], ['Middle', 0], ['Pinky', -0.04]]) {
      const a = make(`${side}Hand${name}1`, hand, 0.08 * s, 0, z), b = make(`${side}Hand${name}2`, a, 0.03 * s, 0, 0), c = make(`${side}Hand${name}3`, b, 0.02 * s, 0, 0);
      make(`${side}Hand${name}4`, c, 0.02 * s * Math.cos(tip), -0.02 * Math.sin(tip), 0);
    }
  }
  root.updateMatrixWorld(true);
  return root;
}
const quats = (name, list) => new THREE.QuaternionKeyframeTrack(`${name}.quaternion`, list.map(([t]) => t),
  list.flatMap(([, x, y, z]) => new THREE.Quaternion().setFromEuler(new THREE.Euler(x, y, z)).toArray()));
const world = (p, name) => p.bones[p.byName.get(name)].getWorldPosition(V());

const wave = () => new THREE.AnimationClip('wave', 2, [quats('LeftArm', [[0, 0, 0, -1.2], [1, 0, 0, 0.6], [2, 0, 0, -1.2]]), quats('RightArm', [[0, 0, 0, 1.2], [2, 0, 0, 1.2]]),
  quats('LeftForeArm', [[0, 0, -0.4, 0], [2, 0, -0.4, 0]]), quats('LeftUpLeg', [[0, 0, 0, 0], [1, -0.7, 0, 0], [2, 0, 0, 0]]), quats('LeftLeg', [[0, 0, 0, 0], [1, 0.9, 0, 0], [2, 0, 0, 0]])]);

const FPS = 24, N = 48;
const POINTS = { ear_l: ['Head', 0.07, 0.1, 0], ear_r: ['Head', -0.07, 0.1, 0], nose: ['Head', 0, 0.1, 0.1] };
for (const [S, s] of [['Left', 'l'], ['Right', 'r']]) Object.assign(POINTS, { [`shoulder_${s}`]: [`${S}Arm`], [`elbow_${s}`]: [`${S}ForeArm`], [`wrist_${s}`]: [`${S}Hand`], [`hip_${s}`]: [`${S}UpLeg`],
  [`knee_${s}`]: [`${S}Leg`], [`ankle_${s}`]: [`${S}Foot`], [`heel_${s}`]: [`${S}Foot`, 0, -0.08, -0.05], [`toe_${s}`]: [`${S}ToeBase`] });

/** What a video of the figure would show; `change(name, frame, [left, front up, side up, ahead], [front, side])` spoils it. */
function filmOf(p, sources, change = () => {}) {
  const names = Object.keys(POINTS), at = [], sure = [], doc = newDoc();
  for (let f = 0; f < N; f += 1) {
    p.pose(f / FPS, doc, sources, false);
    for (const name of names) {
      const [bone, x = 0, y = 0, z = 0] = POINTS[name], v = p.bones[p.byName.get(bone)].localToWorld(V(x, y, z)), q = [v.x, v.y, v.y, v.z], c = [1, 1];
      change(name, f, q, c);
      at.push(...q); sure.push(...c);
    }
  }
  const long = (...l) => l.slice(1).reduce((s, n, i) => s + p.restWorld[p.byName.get(n)].distanceTo(p.restWorld[p.byName.get(l[i])]), 0);
  return { names, n: N, fps: FPS, at, sure, reach: { arm: long('LeftArm', 'LeftForeArm', 'LeftHand'), leg: long('LeftUpLeg', 'LeftLeg', 'LeftFoot'), upper: long('LeftArm', 'LeftForeArm'), thigh: long('LeftUpLeg', 'LeftLeg'),
    trunk: p.restWorld[p.byName.get('LeftArm')].y - p.restWorld[p.byName.get('LeftUpLeg')].y, hips: 0.98 } };
}
function scene(options) {
  const p = new Performer(THREE, figure(options)), sources = { base: p.source(wave()), strips: new Map() }, doc = newDoc();
  return { p, sources, against: film => compare(p, t => p.pose(t, doc, sources, false), film) };
}

test('a character that does what the video shows has nothing to be told about', () => {
  const { p, sources, against } = scene(), r = against(filmOf(p, sources));
  assert.equal(likeness(r), 1);
  assert.deepEqual(differences(r), []);
});

test('a hand that is elsewhere is told once: which one, where, how far and when', () => {
  const { p, sources, against } = scene();
  const film = filmOf(p, sources, (name, f, q) => { if (/^(wrist|elbow)_l$/.test(name) && f >= 10 && f <= 20) { q[1] += name === 'wrist_l' ? 0.15 : 0.08; q[2] += name === 'wrist_l' ? 0.15 : 0.08; } });
  const [first, ...more] = differences(against(film));
  assert.equal(more.length, 0, 'the elbow goes with its hand');
  assert.equal(first.part, 'armL');
  assert.match(first.text, /^Левая кисть на 1[3-5] см ниже/);
  assert.ok(Math.abs(first.from * FPS - 10) <= 2 && Math.abs(first.to * FPS - 20) <= 2, `${first.from * FPS}–${first.to * FPS}`);
  assert.ok(likeness(against(film)) < 1);
});

test('views that contradict each other: everything between them is right, and a view that does not see does not count', () => {
  assert.deepEqual(lack({ v: [0, 1, 3, 0], front: true, side: true }, [0, 2, 0]), [0, 0, 0]);
  assert.deepEqual(lack({ v: [5, 1, 3, 4], front: false, side: true }, [0, 2, 0]), [0, 1, 4]);
  const { p, sources, against } = scene();
  const blind = filmOf(p, sources, (name, f, q, c) => { if (name === 'wrist_r') { q[3] += 0.5; c[1] = 0.05; } });
  assert.deepEqual(differences(against(blind)), []);
});

test('one trembling point of two frames is no trouble', () => {
  const { p, sources, against } = scene();
  assert.deepEqual(differences(against(filmOf(p, sources, (name, f, q) => { if (name === 'wrist_l' && f > 14 && f < 17) q[1] += 0.4; }))), []);
});

test('a foot turned another way for a while is told in degrees, one that is always so is how the figure is made', () => {
  const { p, sources, against } = scene(), lift = (from, to) => (name, f, q) => { if (name === 'toe_r' && f >= from && f <= to) { q[1] += 0.2; q[2] += 0.2; } };
  assert.match(differences(against(filmOf(p, sources, lift(20, 30))))[0].text, /^Правая стопа повёрнута не так, как в ролике: разница [3-6]\d°/);
  assert.deepEqual(differences(against(filmOf(p, sources, lift(0, N)))).filter(d => d.name === 'soleR'), []);
});

test('a hand nobody sees is said to be a guess', () => {
  const { p, sources, against } = scene(), film = filmOf(p, sources);
  film.hands = { L: Array.from({ length: N }, (_, f) => (f > 20 && f < 40 ? 0 : 0.8)), R: Array.from({ length: N }, (_, f) => (f > 20 && f < 25 ? 0 : 0.8)) };
  const told = differences(against(film));
  assert.equal(told.length, 1);
  assert.equal(told[0].part, 'fingersL');
  assert.ok(told[0].guess && /Левой кисти в ролике не видно/.test(told[0].text));
});

test('a head and legs nobody sees are said to be a guess, a short gap is not', () => {
  const { p, sources, against } = scene(), film = filmOf(p, sources);
  film.guessed = { head: [[5, 7], [20, N - 1]], legs: [[10, 30]] };
  const told = differences(against(film));
  assert.deepEqual(told.map(d => [d.part, d.guess, Math.round(d.from * FPS), Math.round(d.to * FPS)]), [['head', true, 20, N - 1], ['legL', true, 10, 30]]);
  assert.match(told[0].text, /Головы в ролике не видно/);
  assert.match(told[1].text, /Ног в ролике толком не видно/);
});

test('a video that contradicts itself is told first, with its frames', () => {
  const { p, sources, against } = scene();
  const film = filmOf(p, sources, (name, f, q, c) => { if (f >= 20) { q[0] += 0.6; c[0] = 0; } });
  film.argue = [[20, N - 1]];
  const told = differences(against(film));
  assert.equal(told.length, 1);
  assert.ok(told[0].guess && told[0].part === 'torso' && Math.abs(told[0].from - 20 / FPS) < 1e-6 && /виды в ролике спорят/i.test(told[0].text));
});

test('the points of the video are taken only whole', () => {
  const { p, sources } = scene(), film = filmOf(p, sources), root = new THREE.Group(), inner = new THREE.Group();
  root.add(inner); inner.userData.filmed = film;
  assert.equal(filmedInside(root), film);
  inner.userData.filmed = { ...film, at: film.at.slice(4) };
  assert.equal(filmedInside(root), null);
});

test('arms divided differently: the hand still comes to the same place of its reach', () => {
  const from = new Performer(THREE, figure()), to = new Performer(THREE, figure({ upper: 0.2, fore: 0.4, thigh: 0.35, shin: 0.5 }));
  const clip = new THREE.AnimationClip('bent', 1, [quats('LeftArm', [[0, 0, 0, -0.6], [1, 0, 0, -0.6]]), quats('LeftForeArm', [[0, 0, -1.4, 0], [1, 0, -1.4, 0]])]);
  const doc = newDoc(), a = { base: from.source(clip), strips: new Map() }, b = { base: to.source(carryClip(THREE, from, clip, to, FPS)), strips: new Map() };
  from.pose(0.5, doc, a); to.pose(0.5, doc, b);
  const way = (p, whole) => world(p, 'LeftHand').sub(world(p, 'LeftArm')).divideScalar(whole);
  assert.ok(way(from, 0.55).distanceTo(way(to, 0.6)) < 0.01, `${way(from, 0.55).toArray()} is not ${way(to, 0.6).toArray()}`);
});

test('a finger bent at rest is straight where the movement has it straight, to its very tip', () => {
  const from = new Performer(THREE, figure()), to = new Performer(THREE, figure({ tip: 0.7 }));
  const clip = new THREE.AnimationClip('still', 1, [quats('LeftArm', [[0, 0, 0, 0], [1, 0, 0, 0]])]);
  to.pose(0.5, newDoc(), { base: to.source(carryClip(THREE, from, clip, to, FPS)), strips: new Map() });
  const last = world(to, 'LeftHandIndex4').sub(world(to, 'LeftHandIndex3')).normalize(), first = world(to, 'LeftHandIndex2').sub(world(to, 'LeftHandIndex1')).normalize();
  assert.ok(last.angleTo(first) < 0.03, `bent by ${last.angleTo(first)}`);
});

test('a part taken from another clip is not compared with the video while it is there', () => {
  const { p, sources, against } = scene();
  const film = filmOf(p, sources, (name, f, q) => { if (/^(wrist|elbow)_l$/.test(name) && f >= 10 && f <= 20) { q[1] += 0.15; q[2] += 0.15; } });
  const r = against(film), was = likeness(r);
  leaveOut(r, [{ part: 'armL', at: 0, len: 2, on: false }]);
  assert.equal(likeness(r), was, 'a strip that is switched off changes nothing');
  leaveOut(r, [{ part: 'armL', at: 9 / FPS, len: 13 / FPS }]);
  assert.equal(likeness(r), 1);
  assert.deepEqual(differences(r), []);
  assert.ok(r.rows.find(o => o.part === 'armL').far.some(v => !Number.isNaN(v)), 'the rest of the arm is still compared');
});

test('a clip tells at which second of its video it begins', () => {
  const root = new THREE.Group(), scene = new THREE.Group();
  root.add(scene);
  assert.equal(videoStart(root), null);
  scene.userData.video_start_s = 0;
  assert.equal(videoStart(root), 0);
  scene.userData.video_start_s = 'x';
  assert.equal(videoStart(root), null);
});

test('the times of the video a finished clip carries are read only when they go forward', () => {
  const root = new THREE.Group();
  assert.equal(timesInside(root), null);
  root.userData.video_times = [[0, 2], [1, 3.5]];
  assert.deepEqual(timesInside(root), [[0, 2], [1, 3.5]]);
  for (const bad of [[[0, 2]], [[0, 2], [0, 3]], [[0, 2], [1, null]], [[0, 2], 1], 'x']) { root.userData.video_times = bad; assert.equal(timesInside(root), null, JSON.stringify(bad)); }
});

/** Legs that swing one against the other, `cycles` a clip, begun at a share of the cycle. */
function steps(name, length, cycles, begun = 0) {
  const at = side => Array.from({ length: 49 }, (_, i) => [length * i / 48, 0.5 * side * Math.sin(2 * Math.PI * (cycles * i / 48 + begun)), 0, 0]);
  return new THREE.AnimationClip(name, length, [quats('LeftUpLeg', at(1)), quats('RightUpLeg', at(-1))]);
}

test('a part of the body from another walk goes in step with this one', () => {
  const root = figure(), file = { key: 'a', place: 'product', path: 'a.glb', name: 'a.glb', stamp: 1, root, clips: [] };
  const it = { file, perf: new Performer(THREE, root) };
  lay(THREE, it, file, steps('walk', 1, 1));
  assert.ok(it.perf.cyclic);
  const other = { key: 'b', place: 'product', path: 'b.glb', name: 'b.glb', stamp: 1, root: figure(), clips: [] };
  const strip = takePart(THREE, it, 'legL', other, steps('slow walk', 1.25, 1, 0.25));
  assert.ok(Math.abs(strip.rate - 1.25) < 1e-6 && strip.loop, `rate ${strip.rate}`);
  assert.ok(Math.abs(strip.from / 1.25 - 0.75) < 0.03, `begins at ${strip.from / 1.25} of the cycle`);
  assert.deepEqual([strip.at, strip.len, strip.fadeIn, strip.fadeOut], [0, 1, 0, 0]);
  const again = takePart(THREE, it, 'legL', other, steps('slow walk', 1.25, 1, 0.25));
  assert.deepEqual(it.doc.strips.map(s => s.id), [again.id], 'the same part taken anew replaces the former one');
  const fast = takePart(THREE, it, 'legR', other, steps('run', 0.6, 1));
  assert.ok(Math.abs(fast.rate - 1.2) < 1e-6, 'two short cycles go into one long');
  const crawl = takePart(THREE, it, 'legR', other, steps('crawl', 1.5, 1));
  assert.equal(crawl.rate, 1, 'a movement so far from this pace is not stretched to it');
  assert.throws(() => takePart(THREE, it, 'head', other, steps('walk', 1, 1)), /нет костей части/);
});

test('a foot that shuffles in truth is told of and not nailed down', () => {
  assert.deepEqual(looseFeet([{ kind: 'slide' }, { kind: 'slide', drag: true }, { kind: 'sink' }, { kind: 'jump' }]).map(m => m.kind), ['slide', 'sink']);
});
