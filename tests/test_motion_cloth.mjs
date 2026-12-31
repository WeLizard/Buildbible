// Clothes counted as cloth: what the engine is given, where the bones it moved come back to, how the clip lives with it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';
import { GLTFLoader } from '../src/buildbible/web/vendor/three/loaders/GLTFLoader.js';
import { giveCloth, takeCloth } from '../src/buildbible/extensions/motion_studio/cloth_make.mjs';
import { FABRICS } from '../src/buildbible/extensions/motion_studio/ui/bench/cloth.mjs';
import { newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { movementMark } from '../src/buildbible/extensions/motion_studio/ui/bench/orders.mjs';
import { Performer } from '../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs';
import { layPiece, pieceNote } from '../src/buildbible/extensions/motion_studio/ui/bench/piece.mjs';
import { besideCloth } from '../src/buildbible/extensions/motion_studio/ui/bench/springs.mjs';
import { frozenParts } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';

const FPS = 30, LONG = 1, SIDES = 6, clothOn = (doc, part) => doc.strips.find(s => s.cloth && s.part === part);

/** A figure in a skirt of six bones; every point of the skirt is led by one of them, its upper edge by the hips. */
function figure() {
  const root = new THREE.Group();
  const make = (name, parent, x, y, z) => { const b = new THREE.Bone(); b.name = name; b.position.set(x, y, z); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 1, 0), spine = make('Spine', hips, 0, 0.2, 0);
  make('Head', make('Neck', spine, 0, 0.35, 0), 0, 0.1, 0);
  for (const [side, s] of [['Left', 1], ['Right', -1]]) {
    make(`${side}Foot`, make(`${side}Leg`, make(`${side}UpLeg`, hips, 0.1 * s, 0, 0), 0, -0.45, 0.02), 0, -0.45, -0.02);
    make(`${side}Hand`, make(`${side}ForeArm`, make(`${side}Arm`, spine, 0.2 * s, 0.3, 0), 0.3 * s, 0, 0), 0.25 * s, 0, 0);
  }
  const round = k => [Math.sin(k / SIDES * 2 * Math.PI), Math.cos(k / SIDES * 2 * Math.PI)];
  const skirt = Array.from({ length: SIDES }, (_, k) => make(`skirt_0${k + 1}_a`, hips, 0.15 * round(k)[0], 0, 0.15 * round(k)[1]));
  const at = [], who = [], weight = [], index = [];
  for (let k = 0; k < SIDES; k += 1) for (const [r, y, b] of [[0.15, 1, 0], [0.3, 0.6, k + 1]]) { const [x, z] = round(k); at.push(r * x, y, r * z); who.push(b, 0, 0, 0); weight.push(1, 0, 0, 0); }
  for (let k = 0; k < SIDES; k += 1) { const a = 2 * k, b = 2 * ((k + 1) % SIDES); index.push(a, a + 1, b, b, a + 1, b + 1); }
  const g = new THREE.BufferGeometry().setIndex(index);
  g.setAttribute('position', new THREE.Float32BufferAttribute(at, 3)); g.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(who, 4)); g.setAttribute('skinWeight', new THREE.Float32BufferAttribute(weight, 4));
  root.updateMatrixWorld(true);
  const mesh = new THREE.SkinnedMesh(g, new THREE.MeshBasicMaterial());
  root.add(mesh); mesh.bind(new THREE.Skeleton([hips, ...skirt]));
  return root;
}

function bench() {
  const perf = new Performer(THREE, figure()), it = { perf, file: { place: 'product', path: 'girl.glb' }, doc: newDoc({ fps: FPS, base: { root: 'product', path: 'turn.glb', clip: 'turn' }, character: { root: 'product', path: 'girl.glb' } }) };
  const times = Array.from({ length: LONG * FPS + 1 }, (_, f) => f / FPS), turn = new THREE.QuaternionKeyframeTrack('Hips.quaternion', times, times.flatMap(t => new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 2 * t, 0)).toArray()));
  it.sources = { base: perf.source(new THREE.AnimationClip('turn', LONG, [turn])), strips: new Map() };
  return it;
}
const world = (it, t) => { it.perf.pose(t, it.doc, it.sources, false); return new Map(it.perf.bones.map((b, i) => [it.perf.names[i], b.matrixWorld.clone()])); };
const apart = (a, b) => Math.max(...a.elements.map((v, i) => Math.abs(v - b.elements[i])));
const row = m => [0, 1, 2].flatMap(r => [0, 1, 2, 3].map(c => m.elements[r + c * 4]));
const read = (dir, name, As) => { const b = readFileSync(join(dir, name)); return new As(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)); };

async function counted(it, sway) {
  const dir = mkdtempSync(join(tmpdir(), 'bb-cloth-'));
  try {
    giveCloth(THREE, it, { parts: ['cloth'] }, dir);
    const told = JSON.parse(readFileSync(join(dir, 'figure.json'), 'utf8')), way = read(dir, 'way.f32', Float32Array), names = told.soft.map(i => told.names[i]), wanted = [];
    for (let f = 0; f < told.count; f += 1) for (const i of told.soft) {
      const from = (told.lead + f * told.sub) * told.names.length * 12 + i * 12, m = new THREE.Matrix4().set(...way.subarray(from, from + 12), 0, 0, 0, 1);
      wanted.push(sway(f, new THREE.Matrix4()).multiply(m));
    }
    writeFileSync(join(dir, 'made.f32'), Buffer.from(Float32Array.from(wanted.flatMap(row)).buffer));
    writeFileSync(join(dir, 'made.json'), JSON.stringify({ names, count: told.count, about: { inside_body_was: { percent: 3.2 }, inside_body: { percent: 0 } } }));
    const { bytes, about } = takeCloth(THREE, it, { parts: ['cloth'], note: { says: 'Ткань: обычная', fabric: 'usual', engine: 'e' } }, dir), file = await new GLTFLoader().parseAsync(bytes instanceof ArrayBuffer ? bytes : bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '');
    return { told, way, names, wanted, about, dir, piece: { place: 'companion', path: 'assets/cloth.glb', name: 'cloth.glb', root: file.scene, clips: file.animations } };
  } finally { rmSync(dir, { recursive: true, force: true }); }
}

test('the engine is given the surface with its bones, and the figure gets from its rest into the movement on the spot', () => {
  const it = bench(), dir = mkdtempSync(join(tmpdir(), 'bb-cloth-'));
  try {
    giveCloth(THREE, it, { parts: ['cloth'] }, dir);
    const told = JSON.parse(readFileSync(join(dir, 'figure.json'), 'utf8')), way = read(dir, 'way.f32', Float32Array), count = told.names.length;
    assert.equal(way.length, (told.lead + (told.count - 1) * told.sub + 1) * count * 12);
    assert.ok(told.count === LONG * FPS + 1 && 1 / told.step >= 60 - 1e-6, 'thin enough for a quick arm');
    assert.deepEqual(told.soft.map(i => told.names[i]), Array.from({ length: SIDES }, (_, k) => `skirt_0${k + 1}_a`));
    assert.equal(read(dir, 'points.f32', Float32Array).length / 3, 2 * SIDES);
    // a point at rest under its bone in the first pose of the way stands where the model has it
    const back = read(dir, 'back.f32', Float32Array), slots = read(dir, 'slots.u32', Uint32Array), points = read(dir, 'points.f32', Float32Array);
    for (let i = 0; i < 2 * SIDES; i += 1) {
      const s = slots[4 * i], own = told.owner[s], p = new THREE.Vector3(...points.subarray(3 * i, 3 * i + 3)), was = p.clone();
      p.applyMatrix4(new THREE.Matrix4().set(...back.subarray(12 * s, 12 * s + 12), 0, 0, 0, 1)).applyMatrix4(new THREE.Matrix4().set(...way.subarray(12 * own, 12 * own + 12), 0, 0, 0, 1));
      assert.ok(p.distanceTo(was) < 1e-5);
    }
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('the bones of the clothes stand where the engine put them, the body is not touched', async () => {
  const it = bench(), was = world(it, 0.5), sway = (f, m) => m.makeRotationX(0.3 * Math.sin(f / 4)).setPosition(0.01 * f, 0, 0), { told, names, wanted, piece } = await counted(it, sway);
  const laid = layPiece(THREE, it, piece), strip = clothOn(it.doc, 'cloth');
  assert.deepEqual([laid.parts, laid.at], [['cloth'], 0]);
  assert.deepEqual(pieceNote(piece).inside, [3.2, 0], 'the file itself tells how much of the clothes stood inside the body');
  assert.ok(strip.cloth && strip.meet === false && Math.abs(strip.len - LONG) < 1e-3, 'it lies over the whole movement and meets nothing');
  for (const f of [0, 7, 15, LONG * FPS]) {
    const now = world(it, f / FPS);
    names.forEach((n, k) => assert.ok(apart(now.get(n), wanted[f * told.soft.length + k]) < 2e-3, `${n}, frame ${f}`));
  }
  const now = world(it, 0.5);
  for (const n of told.names) if (!names.includes(n)) assert.ok(apart(now.get(n), was.get(n)) < 1e-6, n);
});

test('clothes that hang lower from the first frame on stay the size they were counted', async () => {
  // bones moved far from where they sit at rest look like a file in other units: a piece is made on this very skeleton
  const it = bench(), { told, names, wanted, piece } = await counted(it, (f, m) => m.setPosition(0, -0.06, 0));
  layPiece(THREE, it, piece);
  const now = world(it, 0.5);
  names.forEach((n, k) => assert.ok(apart(now.get(n), wanted[15 * told.soft.length + k]) < 1e-4, n));
  // the ready clip has the body in it as well: that is what tells the units, however many bones the clothes have
  const times = [0, 1], tracks = it.perf.bones.map((b, i) => new THREE.VectorKeyframeTrack(`${b.name}.position`, times, times.flatMap(() => (names.includes(it.perf.names[i]) ? b.position.clone().multiplyScalar(1.3) : it.perf.rest[i].p).toArray())));
  assert.equal(it.perf.source(new THREE.AnimationClip('ready', 1, tracks), figure()).unit, 1);
});

test('what the clothes were given by hand lies under the cloth and shows again without it', async () => {
  const it = bench(), hand = { id: 'hand', part: 'cloth', at: 0.2, len: 0.4, from: 0, rate: 1, loop: false, fadeIn: 0, fadeOut: 0 };
  it.doc.strips.push(hand);
  const was = movementMark(it.doc), first = await counted(it, (f, m) => m);
  const laid = layPiece(THREE, it, first.piece);
  assert.ok(it.doc.strips.includes(hand) && movementMark(it.doc) === was, 'the clip is not called changed by the cloth itself');
  layPiece(THREE, it, first.piece);  // counted once more: cloth takes the place of cloth
  assert.deepEqual(it.doc.strips.map(s => Boolean(s.cloth)), [false, true]);
  assert.ok(!it.doc.strips.some(s => s.piece === laid.id));
});

test('counted clothes are not swung by springs as well and are not called frozen', async () => {
  const it = bench();
  it.doc.physics = { chains: { cloth: { part: 'cloth', on: true }, tail: { part: 'tail', on: true } }, colliders: [] };
  assert.deepEqual(Object.keys(besideCloth(it.doc).chains), ['cloth', 'tail']);
  layPiece(THREE, it, (await counted(it, (f, m) => m)).piece);
  assert.deepEqual(Object.keys(besideCloth(it.doc).chains), ['tail']);
  it.doc.physics = null;
  assert.ok(!frozenParts(it).some(p => p.id === 'cloth'));
  clothOn(it.doc, 'cloth').on = false;  // shown as it was: the clothes stand still again
  assert.ok(frozenParts(it).some(p => p.id === 'cloth'));
});

test('a movement that has changed since the cloth was counted is told from one that has not', async () => {
  const it = bench(), was = movementMark(it.doc);
  layPiece(THREE, it, (await counted(it, (f, m) => m)).piece);
  it.doc.title = 'поворот'; it.doc.range = [0.1, 0.6];
  assert.equal(movementMark(it.doc), was, 'neither the cloth itself nor a name or a cut changes what the body does');
  it.doc.stance = { legs: 1, back: 0, collars: 0 };
  assert.notEqual(movementMark(it.doc), was, 'straightened legs');
  it.doc.stance = null; it.doc.face = { src: { root: 'product', path: 'face.json' }, at: 0, from: 0, len: 1, head: 0 };
  assert.equal(movementMark(it.doc), was, 'a face alone does not move the body');
  it.doc.face.head = 1;
  assert.notEqual(movementMark(it.doc), was, 'the head goes after the face');
  it.doc.face = null;
  it.doc.layers[0].bones.LeftArm = { rot: [{ t: 0.2, v: [0, 0, 0.1, 1] }] };
  assert.notEqual(movementMark(it.doc), was);
});

test('a figure without clothes on bones is refused in words', () => {
  const it = bench();
  assert.throws(() => giveCloth(THREE, it, { parts: ['cape'] }, tmpdir()), /нет костей одежды/);
  it.perf.skinned = false;
  assert.throws(() => giveCloth(THREE, it, { parts: ['cloth'] }, tmpdir()), /нет поверхности/);
  assert.equal(new Set(FABRICS.map(f => f.id)).size, 4);
});
