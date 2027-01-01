// A stretch of a movement made anew: where it lies, how it meets the frames around it, who makes it.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { GLTFLoader } from '../src/buildbible/web/vendor/three/loaders/GLTFLoader.js';
import { bendOf, easeArms, easeHinges, isHuman, posture, twistOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { bestEngine, humanBody, joins, pieceKey } from '../src/buildbible/extensions/motion_studio/ui/bench/anew.mjs';
import { PEOPLE } from '../src/buildbible/extensions/motion_studio/ui/bench/limits.mjs';
import { clipMark } from '../src/buildbible/extensions/motion_studio/ui/bench/orders.mjs';
import { freed, moveEdge, newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { Performer, giveBack } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { layPiece, movementFile, pieceNote, together } from '../src/buildbible/extensions/motion_studio/ui/bench/piece.mjs';
import { describeRig } from '../src/buildbible/extensions/motion_studio/ui/bench/rig.mjs';
import { mendArms, standUp, windowOf } from '../src/buildbible/extensions/motion_studio/piece_make.mjs';

const near = (a, b, e = 1e-4) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);
const FPS = 30, LONG = 3;

function figure() {
  const root = new THREE.Group();
  const make = (name, parent, x, y, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, z); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 1, 0), spine = make('Spine', hips, 0, 0.2, 0);
  make('Head', make('Neck', spine, 0, 0.35, 0), 0, 0.1, 0);
  for (const [side, s] of [['Left', 1], ['Right', -1]]) {
    const leg = make(`${side}Leg`, make(`${side}UpLeg`, hips, 0.1 * s, 0, 0), 0, -0.45, 0.02);
    make(`${side}ToeBase`, make(`${side}Foot`, leg, 0, -0.45, -0.02), 0, -0.08, 0.15);
    make(`${side}Hand`, make(`${side}ForeArm`, make(`${side}Arm`, spine, 0.2 * s, 0.3, 0), 0.3 * s, 0, 0), 0.25 * s, 0, 0);
  }
  root.updateMatrixWorld(true);
  return root;
}
/** A clip where these bones are turned about z as the functions say, and the hips are where `place` says. */
function clip(name, long, turns, place) {
  const times = Array.from({ length: Math.round(long * FPS) + 1 }, (_, f) => f / FPS);
  const tracks = Object.entries(turns).map(([bone, of]) => new THREE.QuaternionKeyframeTrack(`${bone}.quaternion`, times, times.flatMap(t => new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0, of(t))).toArray())));
  if (place) tracks.push(new THREE.VectorKeyframeTrack('Hips.position', times, times.flatMap(place)));
  return new THREE.AnimationClip(name, long, tracks);
}
/** The bench's own state with a movement: the arm swings evenly, the body goes ahead. */
function bench() {
  const perf = new Performer(THREE, figure()), it = { perf, doc: newDoc({ fps: FPS, title: 'walk', base: { root: 'product', path: 'walk.glb', clip: 'walk' }, character: { root: 'product', path: 'man.glb' } }) };
  it.sources = { base: perf.source(clip('walk', LONG, { LeftArm: t => 0.4 * t, RightArm: t => -0.2 * t }, t => [0, 1, 0.5 * t])), strips: new Map() };
  return it;
}
/** The file of a piece over 1–2 s with half a second of the movement on both sides, made a little off its place. */
function pieceFile(note = {}, turns = { LeftArm: t => 0.9 + Math.sin(t * 3), Hips: () => 0 }) {
  const root = figure();
  root.userData.piece = { at: 1, len: 1, from: 0.5, rate: 1, says: 'машет рукой', asked: 'waves', engine: 'e', seed: 1, parts: [], ...note };
  return { place: 'companion', path: 'assets/piece.glb', name: 'piece.glb', root, clips: [clip('piece', 2, turns, t => [0.05, 1, 0.5 * (t + 0.5) + 0.08])] };
}
const at = (it, t) => { it.perf.pose(t, it.doc, it.sources, false); return it.perf.bones.map(b => ({ q: b.quaternion.clone(), p: b.getWorldPosition(new THREE.Vector3()) })); };
const off = (a, b) => Math.max(...a.map((x, i) => x.p.distanceTo(b[i].p) + x.q.angleTo(b[i].q)));

test('a piece changes only its own frames and meets the ones around it in place and in speed', () => {
  const it = bench(), times = Array.from({ length: LONG * FPS + 1 }, (_, f) => f / FPS), was = times.map(t => at(it, t));
  const laid = layPiece(THREE, it, pieceFile());
  assert.deepEqual([laid.at, laid.to], [1, 2]);
  const now = times.map(t => at(it, t));
  times.forEach((t, f) => { if (t <= 1 || t >= 2) near(off(was[f], now[f]), 0, 1e-6); });
  assert.ok(off(was[45], now[45]) > 0.3, 'in its middle it goes its own way');
  // one frame past the edge it has gone about as far as the movement goes in a frame: no jerk
  for (const [edge, next] of [[30, 31], [60, 59]]) assert.ok(off(now[edge], now[next]) < 0.06, `${edge}: ${off(now[edge], now[next])}`);
});

test('a hand turned half round from where the movement has it comes back without spinning', () => {
  // at the edge the piece is 179° away from the movement, a frame before it 181°: the short way is another one
  const it = bench(), rate = 2 * Math.PI / 180 * FPS, half = Math.PI - Math.PI / 180;
  layPiece(THREE, it, pieceFile({}, { LeftArm: t => 0.4 * (t + 0.5) + half + (t < 0.5 ? (0.5 - t) * rate : 0) }));
  let last = null;
  for (let f = 28; f <= 62; f += 1) {
    const q = at(it, f / FPS)[it.perf.byName.get('LeftArm')].q;
    if (last) assert.ok(q.angleTo(last) < 0.35, `frame ${f}: ${(q.angleTo(last) * 180 / Math.PI).toFixed(0)}° in a frame`);
    last = q;
  }
});

test('what is lacking at an edge is given back whole at first and is gone at the end', () => {
  assert.deepEqual(giveBack(0, 1), [1, 0]);
  assert.deepEqual(giveBack(1, 1), [0, 0]);
  assert.deepEqual(giveBack(5, 1), [0, 0]);
  near((giveBack(1e-4, 1)[1] - 0) / 1e-4, 1, 1e-2);  // it leaves with the speed it is given
  near((giveBack(1e-4, 1)[0] - 1) / 1e-4, 0, 1e-2);  // and does not add any of its own
});

test('a piece is one thing: its strips are found together and another try takes its place', () => {
  const it = bench(), first = layPiece(THREE, it, pieceFile()), strips = it.doc.strips;
  assert.ok(strips.length > 1 && strips.every(s => s.piece === first.id && s.meet && s.says === 'машет рукой'));
  assert.deepEqual(together(it.doc, strips[0].id), strips);
  const second = layPiece(THREE, it, pieceFile({ at: 1.2, len: 0.7, from: 0.5 }), first.id);
  assert.deepEqual([...new Set(it.doc.strips.map(s => s.piece))], [second.id]);
  const alone = { id: 'x', part: 'armL', at: 0, len: 0.5 };
  it.doc.strips.push(alone);
  assert.deepEqual(together(it.doc, 'x'), [alone]);
  assert.deepEqual(together(it.doc, 'gone'), []);
});

test('a file that is no piece, or a piece of a longer movement, is refused in words', () => {
  const it = bench(), other = pieceFile();
  delete other.root.userData.piece;
  assert.equal(pieceNote(other), null);
  assert.throws(() => layPiece(THREE, it, other), /не догенерированный кусок/);
  assert.throws(() => layPiece(THREE, it, pieceFile({ at: 2.5 })), /сделан для другого движения/);
  assert.equal(it.doc.strips.length, 0);
});

test('a foot held by hand is let go inside a piece that moves the leg, and only there', () => {
  const it = bench();
  it.doc.pins.push({ id: 'pin', limb: 'legL', at: 0, len: 3, fadeIn: 0, fadeOut: 0, pos: [0.1, 0.1, 0] });
  layPiece(THREE, it, pieceFile({}, { LeftUpLeg: () => 0.2, LeftArm: () => 0 }));
  const [pin] = it.doc.pins;
  assert.deepEqual([0.5, 1.5, 2.5].map(t => freed(it.doc, pin, t)), [0, 1, 0]);
  it.doc.strips.forEach(s => { s.on = false; });
  assert.equal(freed(it.doc, pin, 1.5), 0);
});

test('what goes out to be made anew is the movement as it stands, without the piece that is to be made again', async () => {
  const it = bench(), read = bytes => new Promise((ok, no) => new GLTFLoader().parse(bytes, '', ok, no)), toBytes = async f => (f instanceof Blob ? f.arrayBuffer() : f.buffer ? f.buffer.slice(f.byteOffset, f.byteOffset + f.byteLength) : f);
  const was = at(it, 1.5), laid = layPiece(THREE, it, pieceFile()), now = at(it, 1.5);
  for (const [instead, want] of [['', now], [laid.id, was]]) {
    const { scene, animations } = await read(await toBytes(movementFile(it, instead))), p = new Performer(THREE, scene), out = { perf: p, doc: newDoc({ fps: FPS }), sources: { base: p.source(animations[0]), strips: new Map() } };
    near(animations[0].duration, LONG, 1e-3);
    const got = at(out, 1.5);
    it.perf.names.forEach((name, i) => near(got[p.byName.get(name)].p.distanceTo(want[i].p), 0, 1e-3));
  }
  assert.equal(it.doc.strips.filter(s => s.piece === laid.id).length > 0, true, 'the piece in the scene stays');
});

test('the engine sees the frames around the stretch, as many as there are and as it can take', () => {
  const it = bench(), can = { margin: 20, most: 80, least: 8 };
  const w = windowOf(it, [1, 2], can);
  assert.deepEqual([w.first, w.last, w.count, w.before, w.after], [20, 50, 71, true, true]);
  const start = windowOf(it, [0, 1], can);
  assert.deepEqual([start.first, start.before, start.after], [0, false, true]);
  assert.equal(windowOf(it, [0.5, 2.5], can).first, 9, 'a long stretch leaves less room for its neighbours');
  assert.throws(() => windowOf(it, [1, 1.1], can), /короче 0,27 с/);
  assert.throws(() => windowOf(it, [0.1, 2.9], can), /длиннее 2,37 с/);
  assert.throws(() => windowOf(it, [2, 4], can), /не лежит в движении длиной 3 с/);
});

test('an edge typed past the other one takes the whole stretch along', () => {
  assert.deepEqual(moveEdge([1, 2], 0, 1.5, 5), [1.5, 2]);
  assert.deepEqual(moveEdge([1, 2], 1, 4, 5), [1, 4]);
  assert.deepEqual(moveEdge([0, 1], 0, 3, 5), [3, 4]);
  assert.deepEqual(moveEdge([3, 4], 1, 1, 5), [0, 1]);
  assert.deepEqual(moveEdge([0, 1], 0, 9, 5, 0.04), [4.96, 5]);
  assert.deepEqual(moveEdge([3, 4], 1, -2, 5, 0.04), [0, 0.04]);
});

test('a human goes to the engine that knows a human body, an animal to the one that moves any skeleton', () => {
  const list = [{ id: 'own', kind: 'own' }, { id: 'human', kind: 'human' }], man = new Performer(THREE, figure());
  assert.ok(isHuman(man));
  assert.equal(bestEngine(list, man), 'human');
  assert.equal(bestEngine(list, man, 'animal'), 'own', 'the owner said who it is');
  assert.equal(bestEngine(list, man, 'human', ['armL']), 'human');
  assert.equal(bestEngine(list, man, 'upright', ['armL']), 'human', 'a beast built like a human moves like one');
  assert.equal(bestEngine(list, man, 'human', ['fingersL']), 'own', 'a human body of an engine has no fingers');
  assert.equal(bestEngine([{ ...list[0] }, { ...list[1], off: 'не установлен' }], man), 'own');
  assert.equal(bestEngine([], man), '');
});

test('an engine that joins without words is known by what it says, and leads the whole body only', () => {
  const list = [{ id: 'joins', kind: 'human', words: false, whole: true }, { id: 'told', kind: 'human' }], man = new Performer(THREE, figure());
  assert.deepEqual(list.map(joins), [true, false]);
  assert.deepEqual([bestEngine(list, man, 'human'), bestEngine(list, man, 'human', ['armL'])], ['joins', 'told']);
  assert.deepEqual(['', 'human', 'animal'].map(kind => humanBody(man, kind)), [true, true, false]);
});

test('a job is found again by the clip it was asked for', () => {
  const { doc } = bench(), key = pieceKey(doc, 1000);
  assert.ok(key.startsWith(`pc:${clipMark(doc)}:`));
  assert.notEqual(clipMark(doc), clipMark({ ...doc, base: { ...doc.base, clip: 'run' } }));
  assert.equal(clipMark(doc), clipMark({ ...doc, title: 'другое имя', strips: [{}] }));
  assert.match(pieceKey({ base: null, character: null }), /^pc:\w+:\w+$/);
});

test('a thigh named as a leg above a shin is still the thigh', () => {
  const names = ['Hips', 'LeftLeg', 'LeftShin', 'LeftFoot', 'LeftToeBase'], rig = describeRig(names.map((name, i) => ({ name, parent: i - 1 })));
  assert.deepEqual([rig.limbs.legL.upper, rig.limbs.legL.lower, rig.limbs.legL.end], [1, 2, 3]);
  const usual = describeRig(['Hips', 'LeftUpLeg', 'LeftLeg', 'LeftFoot'].map((name, i) => ({ name, parent: i - 1 })));
  assert.deepEqual([usual.limbs.legL.upper, usual.limbs.legL.lower], [1, 2]);
});

test('a knee a model has bent back bends forward, the foot where it was and as it was turned', () => {
  const p = new Performer(THREE, figure()), of = name => p.bones[p.byName.get(name)], leg = p.rig.limbs.legL;
  const pose = (knee, thigh = 0) => { p.bones.forEach((b, i) => b.quaternion.copy(p.rest[i].q)); of('LeftUpLeg').quaternion.setFromEuler(new THREE.Euler(-0.3, 0, thigh)); of('LeftLeg').quaternion.setFromEuler(new THREE.Euler(knee, 0, 0)); p.root.updateMatrixWorld(true); };
  const foot = () => ({ at: of('LeftFoot').getWorldPosition(new THREE.Vector3()), turn: of('LeftFoot').getWorldQuaternion(new THREE.Quaternion()) });
  pose(-0.9);
  const was = foot(), bad = bendOf(THREE, p, leg);
  assert.ok(bad.back > 170, 'it is bent back');
  easeHinges(THREE, p);
  const now = foot(), good = bendOf(THREE, p, leg);
  near(good.angle, bad.angle, 0.1); near(good.back, 0, 1);
  near(now.at.distanceTo(was.at), 0, 1e-5); near(now.turn.angleTo(was.turn), 0, 1e-3);
  pose(0.9, 0.2);
  const own = p.bones.map(b => b.quaternion.clone());
  easeHinges(THREE, p);
  p.bones.forEach((b, i) => assert.ok(b.quaternion.equals(own[i]), 'a knee that bends as it can is left alone'));
  // through straight and back again: no jump between two near poses
  let last = null;
  for (let k = 0.6; k >= -0.6; k -= 0.02) {
    pose(k);
    easeHinges(THREE, p);
    const at = of('LeftLeg').getWorldPosition(new THREE.Vector3());
    if (last) assert.ok(at.distanceTo(last) < 0.012, `a jump at ${k}: ${at.distanceTo(last)}`);
    last = at;
  }
});

test('a knee is told to bend back by what goes back of its bend: a shin that leans aside is not a broken knee', () => {
  const p = new Performer(THREE, figure()), shin = p.bones[p.byName.get('LeftLeg')];
  const said = (ahead, aside) => {  // degrees the shin goes ahead of the thigh, against the knee, and aside of it
    shin.quaternion.setFromEuler(new THREE.Euler(-ahead * Math.PI / 180, 0, aside * Math.PI / 180)); shin.updateMatrixWorld(true);
    return posture(THREE, p).filter(x => x.bone === 'LeftLeg').map(x => x.text);
  };
  assert.deepEqual(said(0, 0), []); assert.deepEqual(said(-60, 0), []);
  assert.deepEqual(said(4, 16), [], 'aside, hardly back at all');
  const [back] = said(30, 0), [both] = said(30, 16);  // at rest the knee is 5 degrees bent its own way, so 25 are left
  assert.match(back, /^Левое колено согнуто в обратную сторону на 2[3-7]°/);
  assert.match(both, /^Левое колено согнуто в обратную сторону на 2[3-7]°/);
});

test('a shoulder a model has lifted to the ear comes down to its limit, the arm stays turned as it was', () => {
  const root = figure(), spine = root.getObjectByName('Spine'), arm = root.getObjectByName('LeftArm'), collar = new THREE.Bone();
  collar.name = 'LeftShoulder'; collar.position.set(0.05, 0.3, 0); spine.add(collar); collar.add(arm); arm.position.set(0.15, 0, 0);
  root.updateMatrixWorld(true);
  const p = new Performer(THREE, root), of = name => p.bones[p.byName.get(name)], angle = () => of('LeftShoulder').quaternion.angleTo(new THREE.Quaternion()) * 180 / Math.PI;
  const lift = deg => {
    of('LeftShoulder').quaternion.setFromEuler(new THREE.Euler(0, 0, deg * Math.PI / 180)); of('LeftArm').quaternion.setFromEuler(new THREE.Euler(0, 0.2, 0.5)); root.updateMatrixWorld(true);
    const was = of('LeftArm').getWorldQuaternion(new THREE.Quaternion()), said = posture(THREE, p).filter(x => x.bone === 'LeftShoulder').length;
    easeArms(THREE, p);
    near(was.angleTo(of('LeftArm').getWorldQuaternion(new THREE.Quaternion())), 0, 1e-5);
    return [angle(), said, posture(THREE, p).filter(x => x.bone === 'LeftShoulder').length];
  };
  assert.equal(isHuman(p), true);
  assert.deepEqual(lift(12).map(Math.round), [12, 0, 0]);
  const [now, before, after] = lift(65);
  assert.deepEqual([before, after], [1, 0]);
  assert.ok(now > 25 && now < 31, `${now}`);
  near(lift(15.2)[0], lift(14.8)[0], 0.5);  // nothing jerks where the limit begins
});

test('a wrist bent past what a wrist can do comes back to its limit, a usual one is left alone', () => {
  const p = new Performer(THREE, figure()), hand = p.bones[p.byName.get('LeftHand')], turn = deg => { hand.quaternion.setFromEuler(new THREE.Euler(0, 0, deg * Math.PI / 180)); hand.updateMatrixWorld(true); easeArms(THREE, p); return hand.quaternion.angleTo(new THREE.Quaternion()) * 180 / Math.PI; };
  near(turn(30), 30, 1e-3);
  const bent = [80, 100, 140].map(turn);
  assert.ok(bent[0] < bent[1] && bent[1] < bent[2] && bent[2] < 100, bent.join());
});

test('a hand wound round the forearm unwinds without a jump, a usual turn of it is left alone', () => {
  const p = new Performer(THREE, figure()), hand = p.bones[p.byName.get('LeftHand')];  // the forearm goes along x
  const wind = deg => { hand.quaternion.setFromEuler(new THREE.Euler(deg * Math.PI / 180, 0, 0)); hand.updateMatrixWorld(true); easeArms(THREE, p); return twistOf(THREE, p, p.byName.get('LeftHand')); };
  near(wind(70), 70, 1e-3); near(wind(-79), -79, 1e-3);
  near(wind(0.9 * PEOPLE.wrist.turn_in + 10), 0.9 * PEOPLE.wrist.turn_in, 2);  // a little past the limit it stops there and does not turn back half the way
  let was = wind(-180);
  // from 108° to nothing in the 72° that are left to half a turn: no gentler than 3° for each of them at the steepest
  for (let deg = -179; deg <= 180; deg += 1) { const now = wind(deg); assert.ok(now < 0.901 * PEOPLE.wrist.turn_in && now > -0.901 * PEOPLE.wrist.turn_out && Math.abs(now - was) < 3.1, `${deg}: ${was} → ${now}`); was = now; }
  assert.equal(posture(THREE, p).filter(x => x.bone === 'LeftHand').length, 0);
});

test('a hand the engine throws over in one frame is turned over several, the frames far from it stay as they were made', () => {
  const p = new Performer(THREE, figure()), frames = 40, wound = f => (f < 20 ? 60 : 160) * Math.PI / 180, times = Array.from({ length: frames }, (_, f) => f / FPS);
  const made = new THREE.AnimationClip('made', (frames - 1) / FPS, [new THREE.QuaternionKeyframeTrack('LeftHand.quaternion', times, times.flatMap((_, f) => new THREE.Quaternion().setFromEuler(new THREE.Euler(wound(f), 0, 0)).toArray()))]);
  const was = made.tracks[0].values.slice();
  mendArms(THREE, p, made, frames);
  const at = f => new THREE.Quaternion().fromArray(made.tracks[0].values, f * 4);
  const steps = times.slice(1).map((_, f) => at(f).angleTo(at(f + 1)) * 180 / Math.PI);
  assert.ok(Math.max(...steps) < (160 - 60) / 5, `${Math.max(...steps)}`);
  assert.deepEqual([...made.tracks[0].values.slice(0, 16 * 4)], [...was.slice(0, 16 * 4)]);
});

test('a leg that goes into the floor lifts the body, its knee does not jerk, the ends stay', () => {
  const p = new Performer(THREE, figure()), frames = 40, times = Array.from({ length: frames }, (_, f) => f / FPS), dip = f => (f >= 18 && f < 23 ? 0.04 : 0);
  const made = new THREE.AnimationClip('made', (frames - 1) / FPS, [new THREE.VectorKeyframeTrack('Hips.position', times, times.flatMap((_, f) => [0, 1 - dip(f), 0]))]);
  assert.equal(standUp(THREE, p, made, 5, 35), true);
  const y = f => made.tracks[0].values[f * 3 + 1];
  times.forEach((_, f) => { if (f <= 5 || f >= 35 || f < 12 || f > 28) near(y(f), 1, 1e-6); if (f > 5 && f < 35) assert.ok(y(f) > 1 - 1e-6, `${f}: ${y(f)}`); });
  assert.ok(Math.max(...times.slice(1).map((_, f) => Math.abs(y(f + 1) + dip(f + 1) - y(f) - dip(f)))) < 0.011, 'it goes up over several frames');
  assert.equal(standUp(THREE, p, new THREE.AnimationClip('arm', 1, []), 5, 35), false);  // the hips are not of this piece
});
