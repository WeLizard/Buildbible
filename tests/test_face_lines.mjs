// How the points of a face lie down on a line drawn with a pencil (dossier/ui/face-lines.mjs).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import * as L from '../src/buildbible/extensions/dossier/ui/face-lines.mjs';

const near = (a, b, far = 1.2) => assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1]) <= far, `${a} and ${b}`);
const drawn = p => { const loop = p.closed && p.id !== 'nose', q = L.even(p.path, 200, loop); return loop ? [...q, q[0]] : q; };
const shaken = q => q.map(([x, y], i) => [x + .5 * Math.sin(i * 2.4), y + .5 * Math.cos(i * 1.7)]);
const part = id => L.PARTS.find(p => p.id === id);

test('the parts hold every point of the program, each once', () => {
  const text = readFileSync(new URL('../src/buildbible/extensions/character/marks.py', import.meta.url), 'utf8');
  const s = ['l', 'r'], ring = [...text.match(/^RING = (.*)$/m)[1].matchAll(/\("(\w+)",/g)].map(m => m[1]);
  assert.equal(ring.length, 8);
  const eyes = s.flatMap(x => ring.map(k => `eye_${x}_${k}`));
  assert.equal(L.pointsOf('').length, 75);
  assert.deepEqual([...new Set(L.pointsOf(''))].length, 75);
  assert.deepEqual(L.pointsOf('eye').sort(), eyes.sort());
  assert.equal(L.partOf('mouth_l'), 'mouth');
  for (const p of L.PARTS) assert.ok(L.pointsOf(p.id).length, p.id);
});

test('the hint of every part lays all of its points, on both sides alike', () => {
  for (const p of L.PARTS) {
    const { points, say } = L.pencil(p.id, drawn(p));
    assert.equal(say, undefined, `${p.id}: ${say}`);
    const without = L.pointsOf(p.id).filter(id => !points[id]);
    assert.deepEqual(without.sort(), p.id === 'jaw' ? ['chin_front', 'chin_top', 'neck'] : [], p.id);
    for (const [id, [x, y]] of Object.entries(points)) near(points[L.twin(id)], [-x, y], .01);
  }
});

test('it is all the same which way the line is drawn, from where, and that the hand shakes', () => {
  for (const p of L.PARTS) {
    const { points } = L.pencil(p.id, drawn(p)), line = drawn(p), turned = p.closed && p.id !== 'nose' ? [...line.slice(70), ...line.slice(1, 71)] : line;
    for (const [how, q] of [['backwards', [...line].reverse()], ['from elsewhere', turned], ['on the other side', p.sided ? line.map(([x, y]) => [-x, y]) : line]]) {
      const again = L.pencil(p.id, q).points;
      for (const id of Object.keys(points)) assert.ok(Math.hypot(points[id][0] - again[id][0], points[id][1] - again[id][1]) < 2.5, `${p.id}, ${how}: ${id} ${points[id]} ${again[id]}`);
    }
    const shaky = L.pencil(p.id, shaken(line)).points;
    for (const id of Object.keys(points)) assert.ok(Math.hypot(points[id][0] - shaky[id][0], points[id][1] - shaky[id][1]) < 7, `${p.id}, shaky: ${id} ${points[id]} ${shaky[id]}`);
  }
});

test('a half of the mouth is enough, and a crooked face keeps its sides apart', () => {
  const half = [[0, -52], [14, -50], [27, -45]], whole = L.pencil('mouth', half).points;
  near(whole.mouth_l, [27, -45]); near(whole.mouth_r, [-27, -45]); near(whole.mouth_mid, [0, -52]);
  const alone = L.pencil('mouth', half, { pairs: false }).points;
  assert.equal(alone.mouth_r, undefined);
  near(alone.mouth_l, [27, -45]);
  const grin = L.pencil('mouth', [[-24, -52], [0, -52], [30, -38]], { pairs: false }).points;
  near(grin.mouth_r, [-24, -52]); near(grin.mouth_l, [30, -38]);
  const even = L.pencil('mouth', [[-24, -52], [0, -52], [30, -38]]).points;
  near(even.mouth_l, [27, -45]); near(even.mouth_r, [-27, -45]);
});

test('the middle of a face that leans leans with it', () => {
  const line = { x: 3, y: 10, slope: .1 }, axis = L.axisOf(line), lean = p => axis.back(p), eye = part('eye');
  const { points } = L.pencil('eye', drawn(eye).map(lean), { line }), straight = L.pencil('eye', drawn(eye)).points;
  for (const id of Object.keys(straight)) near(points[id], lean(straight[id]), 1.5);
  for (const id of Object.keys(points)) near(axis.other(points[id]), points[L.twin(id)], .01);
  near(axis.onto(axis.back([12, 5])), axis.back([0, 5]), 1e-9);
});

test('a brow may be run round and not along', () => {
  const round = [[14, 35], [36, 43], [59, 34], [60, 40], [36, 51], [13, 41], [14, 35]], { points } = L.pencil('brow', round);
  near(points.brow_l_mid, [37, 47], 2.5); near(points.brow_l_in, [15, 38], 3); near(points.brow_l_out, [58, 38], 3);
});

test('a line that will not do is told about in words', () => {
  assert.match(L.pencil('eye', [[10, 10], [12, 11], [13, 12]]).say, /короткая/);
  assert.match(L.pencil('eye', [[16, 6], [35, 22], [55, 8]]).say, /не замкнулась/);
  assert.match(L.pencil('brow', [[-40, 40], [0, 45], [40, 40]]).say, /другую сторону/);
  assert.match(L.pencil('lips', [[-27, -46], [0, -44], [27, -46]]).say, /целиком/);
});

test('what nobody sees goes along until he sets it himself', () => {
  const was = { eye_l_top: [30, 20], fold_l_top: [30, 30], brow_l_in: [10, 40], brow_r_in: [-10, 40], front: [0, 70], front_l_in: [10, 70] };
  assert.deepEqual(L.trail(was, { eye_l_top: [32, 25] }), { fold_l_top: [32, 35] });
  assert.deepEqual(L.trail(was, { eye_l_top: [32, 25], fold_l_top: [30, 31] }), {});
  assert.deepEqual(L.trail(was, { brow_l_in: [10, 44] }), { front: [0, 72], front_l_in: [10, 74] });
  assert.deepEqual(L.trail(was, {}), {});
});

test('a place on the flat face and on the model are one place', () => {
  const frame = [[0, 0, -1], [0, 1, 0], [1, 0, 0]], p = [.3, 1.2, -.4];
  assert.deepEqual(L.flat(p, frame), [.4, 1.2, .3]);
  L.solid(L.flat(p, frame), frame).forEach((v, k) => assert.ok(Math.abs(v - p[k]) < 1e-12));
  const skin = Float32Array.from([-1, -1, 0, 1, -1, 0, 0, 1, 0, -1, -1, 1, 1, -1, 1, 0, 1, 1]);
  assert.deepEqual(L.hitOf(skin, [0, 0, 5], [0, 0, -1]), [0, 0, 1]);
  assert.deepEqual(L.hitOf(skin, [0, 0, -5], [0, 0, 1]), [0, 0, 0]);
  assert.equal(L.hitOf(skin, [3, 0, 5], [0, 0, -1]), null);
});

test('a line is taken by even steps and drawn smooth', () => {
  const q = L.even([[0, 0], [10, 0], [10, 10]], 5);
  assert.deepEqual(q, [[0, 0], [5, 0], [10, 0], [10, 5], [10, 10]]);
  assert.equal(L.even([[0, 0], [4, 0], [4, 4], [0, 4]], 8, true).length, 8);
  assert.equal(L.even([[1, 1], [1, 1]], 3).length, 3);
  assert.match(L.curve([[0, 0], [1, 1], [2, 0]], true), /^M0\.0 0\.0C.*Z$/);
  assert.equal(L.curve([[0, 0]]), '');
});
