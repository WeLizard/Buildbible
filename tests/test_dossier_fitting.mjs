// The geometry of the fitting room: what a body measures, where a thing sits, whether it goes into the body.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import './motion_man.mjs';

const F = await import('../src/buildbible/extensions/dossier/ui/fit-math.mjs');
const { neckAt } = await import('../src/buildbible/web/viewer3d.js');
const PLACES = JSON.parse(fs.readFileSync(new URL('../catalog/fitting.json', import.meta.url), 'utf8')).places, place = id => PLACES.find(p => p.id === id);
const near = (a, b, by = 1e-4, say = '') => assert.ok(Math.abs(a - b) <= by, `${say} ${a} вместо ${b} ± ${by}`);

/** Twelve triangles of a box. */
function box([cx, cy, cz], [w, h, d]) {
  const v = i => [cx + (i & 1 ? w : -w) / 2, cy + (i & 2 ? h : -h) / 2, cz + (i & 4 ? d : -d) / 2];
  return [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]].flatMap(([a, b, c, e]) => [a, b, c, a, c, e]).flatMap(v);
}
const dots = (triangles, count = 20000) => F.spread(new Float32Array(triangles), count).points;
const turnedBy = (list, angle) => { const [s, c] = [Math.sin(angle), Math.cos(angle)], out = [...list]; for (let i = 0; i < list.length; i += 3) { out[i] = list[i] * c + list[i + 2] * s; out[i + 2] = list[i + 2] * c - list[i] * s; } return out; };
/** A figure of 1.8 m: legs, a trunk, a neck, a head; the arms level or hanging. */
const figure = (arms = 'level') => [
  ...box([-.1, .42, 0], [.14, .84, .16]), ...box([.1, .42, 0], [.14, .84, .16]), ...box([0, 1.12, 0], [.4, .6, .22]), ...box([0, 1.46, 0], [.12, .08, .12]), ...box([0, 1.65, .01], [.2, .3, .22]),
  ...(arms === 'level' ? [...box([.5, 1.36, 0], [.6, .09, .09]), ...box([-.5, 1.36, 0], [.6, .09, .09])] : [...box([.3, 1.05, 0], [.09, .7, .09]), ...box([-.3, 1.05, 0], [.09, .7, .09])]),
];
const measured = (triangles, more = {}) => F.measure(dots(triangles), { neckAt, ...more });

test('a body is measured the same with its arms held level and hanging', () => {
  for (const arms of ['level', 'hanging']) {
    const b = measured(figure(arms));
    near(b.tall, 1.8, 1e-3, 'рост'); near(b.floor, 0, 1e-3);
    near(b.neck, 1.46, .06, `шея (${arms})`); near(b.crotch, .84, .04, 'пах'); near(b.skull, 1.8, .04, 'макушка');
    near(b.head.w, .2, .03, 'ширина головы'); near(b.torso.w, .4, .05, `ширина тела (${arms})`); near(b.torso.d, .22, .03);
    assert.ok(b.waist > .84 && b.waist < 1.1, `пояс ${b.waist}`);
  }
  const level = measured(figure()).hands, down = measured(figure('hanging')).hands;
  near(level.l[0], .78, .04, 'кисть левая'); near(level.l[1], 1.36, .04); near(level.r[0], -.78, .04, 'кисть правая');
  near(down.l[0], .3, .06, 'опущенная кисть'); near(down.l[1], .74, .08); near(down.r[0], -.3, .06);
});

test('a body that looks aside keeps its measures and its hands, and the bones know better', () => {
  const angle = .9, aside = measured(turnedBy(figure(), angle), { front: angle });
  near(aside.head.w, .2, .03); near(aside.torso.w, .4, .05);
  near(aside.hands.l[0], .78, .05); near(aside.hands.l[2], 0, .05);   // every measure is told as if the body looked straight ahead
  const boned = measured(figure(), { bones: { head: [0, 1.5, 0], hand_l: [.7, 1.3, .02], hand_r: [-.7, 1.3, .02] } });
  near(boned.neck, 1.5); assert.deepEqual(boned.hands.l.map(v => +v.toFixed(3)), [.7, 1.3, .02]);
  const both = measured(turnedBy(figure(), Math.PI / 2), { front: Math.PI / 2, bones: { hand_l: [.02, 1.3, -.7] } });
  assert.deepEqual(both.hands.l.map(v => +v.toFixed(3)), [.7, 1.3, .02]);
});

test('a head wider than the shoulders is no arm', () => {
  const ball = []; const at = (a, b) => [.45 * Math.sin(a) * Math.cos(b), 1.45 + .45 * Math.cos(a), .45 * Math.sin(a) * Math.sin(b)];
  for (let i = 0; i < 16; i += 1) for (let k = 0; k < 24; k += 1) { const [a, c, b, d] = [i / 16 * Math.PI, (i + 1) / 16 * Math.PI, k / 12 * Math.PI, (k + 1) / 12 * Math.PI]; ball.push(...at(a, b), ...at(c, b), ...at(c, d), ...at(a, b), ...at(c, d), ...at(a, d)); }
  const small = [...ball, ...box([0, .7, 0], [.36, .6, .24]), ...box([-.09, .2, 0], [.12, .4, .14]), ...box([.09, .2, 0], [.12, .4, .14]), ...box([.36, .85, 0], [.36, .09, .09]), ...box([-.36, .85, 0], [.36, .09, .09])], b = measured(small);
  near(b.neck, 1.0, .1, 'шея'); near(b.head.w, .88, .09, 'голова'); near(b.hands.l[0], .52, .05, 'кисть'); near(b.crotch, .4, .05, 'пах');
});

test('ears stand over the skull, and legs under a skirt show no crotch', () => {
  const eared = measured([...figure(), ...box([-.08, 1.9, 0], [.04, .24, .04]), ...box([.08, 1.9, 0], [.04, .24, .04])]);
  near(eared.tall, 2.02, 1e-3); near(eared.skull, 1.8, .05, 'макушка между ушами');
  const skirt = measured([...figure(), ...box([0, .5, 0], [.5, .98, .4])]);
  assert.ok(skirt.crotch > .4 && skirt.crotch < .9, `пах ${skirt.crotch}`);
});

test('every place puts a thing where it belongs, whatever the file is measured in', () => {
  const b = measured(figure());
  for (const unit of [1, 100]) {
    const put = (id, size, more) => { const pose = F.settle(place(id), size.map(v => v * unit), b, more), [w, h, d] = size.map(v => v * unit * pose.size); return { ...pose, w, h, d, top: pose.c[1] + h / 2, low: pose.c[1] - h / 2 }; };
    const cap = put('head', [1, .6, 1]);
    near(cap.w, .22, .04, 'шапка'); assert.ok(cap.top > 1.78 && cap.low > 1.55 && cap.low < 1.78, `шапка от ${cap.low} до ${cap.top}`);
    const pack = put('back', [1, 1.2, .6]);
    assert.ok(pack.c[2] + pack.d / 2 < -.08 && pack.c[2] < 0, 'рюкзак за спиной'); assert.ok(pack.top < 1.46 && pack.low > .8); assert.equal(pack.turn[1], 180);
    const belt = put('waist', [1, .25, .7]);
    assert.ok(belt.w > .4 && belt.d > .22 && Math.abs(belt.c[1] - b.waist) < .02, 'пояс вокруг тела');
    const glasses = put('face', [1, .3, .8]);
    assert.ok(glasses.c[2] + glasses.d / 2 > .12 && glasses.c[1] > 1.5 && glasses.c[1] < 1.75, 'очки на лице');
    const [left, right] = [put('hand_l', [.2, 1, .2]), put('hand_r', [.2, 1, .2])];
    assert.ok(left.c[0] > .6 && right.c[0] < -.6, 'у каждой руки своя сторона'); near(left.h, 1.8 * .14, .01);
    const cane = put('hand_r', [.2, 1, .2], { share: .5 });
    assert.ok(cane.low >= -1e-6 && cane.top > 1.3, 'трость достаёт от пола до кисти');
    const beside = put('aside', [1, 1, 1]);
    near(beside.low, 0, 1e-3, 'стоит на полу'); assert.ok(beside.c[0] - beside.w / 2 > .8, 'рядом, а не в теле');
    const tail = put('tail', [.3, 1, .3]); assert.ok(tail.c[2] < -.05, 'хвост сзади');
  }
  const twice = [0, 1].map(nth => F.settle(place('hand_r'), [1, .3, .3], b, { nth }).c); assert.notDeepEqual(twice[0], twice[1]);   // two tools of one hand do not hide each other
});

test('a thing made on this very body is left where it was made', () => {
  const b = measured(figure()), made = F.first(place('head'), [.24, .14, .24], [0, 1.76, .01], b);
  assert.deepEqual(made, { c: [0, 1.76, .01], turn: [0, 0, 0], size: 1 });
  const loose = F.first(place('head'), [1, .6, 1], [0, .3, 0], b);
  assert.ok(loose.size < .3 && loose.c[1] > 1.6, 'а вещь сама по себе садится на голову');
});

test('a thing goes round with the body it is put on', () => {
  const angle = Math.PI / 2, b = measured(turnedBy(figure(), angle), { front: angle }), pack = F.settle(place('back'), [1, 1.2, .6], b);
  assert.ok(pack.c[0] < -.1 && Math.abs(pack.c[2]) < .05, `рюкзак ${pack.c}`); near(((pack.turn[1] % 360) + 360) % 360, 270, .01);
});

test('the zero of the file and the middle of the thing are told apart and back', () => {
  const mid = [3, -2, 7], pose = { c: [.1, 1.2, -.3], turn: [20, -75, 140], size: .031 }, at = F.originOf(pose, mid), back = F.centreOf({ ...pose, at }, mid);
  back.forEach((v, k) => near(v, pose.c[k], 1e-9));
  const spot = F.placed(new Float32Array([1, 0, 0]), { c: [0, 0, 0], turn: [0, 90, 0], size: 2 });   // a turn about Y takes +X to −Z, as in the model window
  near(spot[0], 0, 1e-6); near(spot[2], -2, 1e-6);
});

test('on another body a thing keeps its place, counted from the floor', () => {
  const cap = { name: 'Кепка', at: [.1, .7, .2], turn: [0, 0, 0], size: .5, body: { tall: 1.6, floor: -.8 } };   // the zero of that model was at its waist
  const item = F.scaled(cap, { tall: 3.2, floor: 0 });
  item.at.forEach((v, k) => near(v, [.2, 3, .4][k], 1e-9)); near(item.size, 1, 1e-9);
  assert.equal(F.scaled(cap, { tall: 1.6, floor: -.8 }), cap, 'на той же модели числа не трогаются');
  const plain = { ...cap, body: undefined }; assert.equal(F.scaled(plain, { tall: 9, floor: 0 }), plain, 'о чём не сказано, то не пересчитывается');
});

test('a turn is told by the numbers nearest to those it had', () => {
  assert.deepEqual(F.likeTurn([-180, -10, -180], [0, 180, 0]).map(Math.round), [0, -170, 0]);
  assert.deepEqual(F.likeTurn([10, 20, 30], [8, 18, 28]).map(Math.round), [10, 20, 30]);
  const [a, b] = [[-180, -10, -180], F.likeTurn([-180, -10, -180], [0, 180, 0])].map(F.matrixOf); a.forEach((v, k) => near(v, b[k], 1e-9));
});

test('a model in centimetres is understood', () => {
  assert.equal(F.unitOf(1.7), 1); assert.equal(F.unitOf(170), .01); assert.equal(F.unitOf(1700), .001);
  assert.equal(F.unitOf(28, .3), .01, 'кот ростом тридцать сантиметров'); assert.equal(F.unitOf(12, 12), 1, 'великан в метрах'); assert.equal(F.unitOf(.9, 1.7), 1);
});

test('the turn is the same as in the model window', async () => {
  const { THREE } = await import('../src/buildbible/web/viewer3d.js');
  const turn = [33, -118, 71], e = new THREE.Matrix4().makeRotationFromEuler(new THREE.Euler(...turn.map(v => v * Math.PI / 180), 'XYZ')).elements, m = F.matrixOf(turn);
  [0, 1, 2].forEach(r => [0, 1, 2].forEach(c => near(m[r * 3 + c], e[c * 4 + r], 1e-12)));
});

test('a point knows whether it is inside and how far the way out is', () => {
  const s = new F.Solid(new Float32Array(box([0, 0, 0], [2, 4, 6])));
  assert.equal(s.out(1.1, 0, 0), null); assert.equal(s.out(0, 0, 3.01), null);
  assert.deepEqual(s.out(.9, 0, 0).map(v => +v.toFixed(2)), [.1, 0, 0]);
  assert.deepEqual(s.out(0, -1.8, 0).map(v => +v.toFixed(2)), [0, -.2, 0]);
  const hollow = new F.Solid(new Float32Array([...box([0, 0, 0], [2, 2, 2]), ...box([0, 0, 0], [1, 1, 1])]));
  assert.equal(hollow.out(0, 0, 0), null, 'полость внутри — не тело'); assert.ok(hollow.out(.75, 0, 0));
  const open = box([0, 0, 0], [2, 2, 2]).slice(18);   // one wall is gone
  const holed = new F.Solid(new Float32Array(open));
  assert.ok(holed.out(.1, .2, .3), 'дыра в одной стенке не выворачивает тело'); assert.equal(holed.out(3, 0, 0), null);
});

test('how deep a thing goes, and moving it apart', () => {
  const body = new F.Solid(new Float32Array(figure())), thing = dots(box([0, 0, 0], [.2, .2, .1]), 3000), at = z => ({ c: [0, 1.15, z], turn: [0, 0, 0], size: 1 });
  assert.equal(F.clipping(F.placed(thing, at(-.3)), body).depth, 0);
  const hit = F.clipping(F.placed(thing, at(-.12)), body);
  near(hit.depth, .04, .012); assert.ok(hit.push[2] < -.9, `наружу назад: ${hit.push}`); assert.ok(hit.share > .2 && hit.share < .8);
  const free = F.apart(thing, at(-.12), [body], { enough: .002 });
  assert.ok(free.depth <= .002, `осталось ${free.depth}`); assert.ok(free.pose.c[2] < -.15 && free.pose.c[2] > -.2, `отошла недалеко: ${free.pose.c}`); assert.equal(free.pose.size, 1);
  const kept = F.apart(thing, at(-.3), [body]); assert.deepEqual(kept.pose, at(-.3));   // what does not touch is not moved
});

test('what goes round the body is judged by its outside, and grows when it is tight', () => {
  const body = new F.Solid(new Float32Array(figure())), ring = (w, d, h, wall) => F.spread(new Float32Array([...box([0, 0, d / 2 - wall / 2], [w, h, wall]), ...box([0, 0, -d / 2 + wall / 2], [w, h, wall]), ...box([w / 2 - wall / 2, 0, 0], [wall, h, d]), ...box([-w / 2 + wall / 2, 0, 0], [wall, h, d])]), 6000);
  const pose = { c: [0, 1.0, 0], turn: [0, 0, 0], size: 1 }, snug = ring(.44, .26, .08, .04), tight = ring(.37, .2, .08, .02);
  assert.ok(F.clipping(F.placed(snug.points, pose), body).depth > .005, 'подкладка под кожей есть');
  assert.ok(F.clipping(F.placed(F.outside(snug), pose), body).depth < .004, 'но снаружи пояс целый');
  const out = F.outside(tight), hit = F.clipping(F.placed(out, pose), body); assert.ok(hit.depth > .008, `узкий пояс утонул: ${hit.depth}`);
  const free = F.apart(out, pose, [body], { grows: 1.33, enough: .003 });
  assert.ok(free.depth <= .003 && free.pose.size > 1.05 && free.pose.size <= 1.33, `стал больше: ${free.pose.size}, осталось ${free.depth}`);
  assert.equal(F.apart(out, pose, [body], { enough: .003 }).pose.size, 1, 'без разрешения размер не меняется');
});

test('moving apart changes no more than it must, and never takes a thing off the body', () => {
  const body = new F.Solid(new Float32Array(figure())), thing = dots(box([0, 0, 0], [.3, .1, .3]), 3000), at = y => ({ c: [0, y, .01], turn: [0, 0, 0], size: 1 });
  // a flat cap a little too low: it goes up by as much as it is sunk, it does not grow and does not slide off
  const cap = F.apart(thing, at(1.82), [body], { grows: 1.12, enough: .003, reach: .14, level: 2 });
  assert.ok(cap.depth <= .003, `осталось ${cap.depth}`); near(cap.pose.c[1], 1.85, .008, 'вверх'); near(cap.pose.size, 1, .02); assert.ok(Math.hypot(cap.pose.c[0], cap.pose.c[2] - .01) < .01, `вбок ${cap.pose.c}`);
  // a knife through the trunk: the only way out is far, so it stays and what is left is told
  const long = dots(box([0, 0, 0], [.9, .1, .1]), 3000), stuck = F.apart(long, { c: [0, 1.1, 0], turn: [0, 0, 0], size: 1 }, [body], { enough: .003, reach: .05 });
  assert.ok(stuck.depth > .01 && Math.hypot(stuck.pose.c[0], stuck.pose.c[1] - 1.1, stuck.pose.c[2]) <= .051, `ушёл на ${stuck.pose.c}`);
});

test('what cannot go round the body is not blown up until it does', () => {
  const b = measured(figure()), size = (id, dims, more) => { const pose = F.settle(place(id), dims, b, more); return { pose, dims: dims.map(v => v * pose.size) }; };
  const knife = size('waist', [1, .5, .3], { share: .13 });
  near(knife.dims[0], 1.8 * .13, 1e-6, 'нож остаётся ножом'); assert.ok(knife.pose.c[2] - knife.dims[2] / 2 > .08 && knife.pose.c[1] < b.waist, 'и висит спереди у пояса');
  const goggles = size('head', [1, .4, .2]);
  assert.ok(goggles.dims[0] < .2 && goggles.pose.c[1] > 1.68 && goggles.pose.c[2] > .1, `плоское лежит на лбу: ${goggles.pose.c}`);
});

test('a thing of one flat sheet keeps a size of its own', () => {
  const b = measured(figure());
  for (const p of PLACES) for (const box of [[1, 1.4, 0], [0, 1, .6], [1, 0, 1], [0, 0, 1]]) {
    const pose = F.settle(p, box, b, {});
    assert.ok([...pose.c, pose.size].every(Number.isFinite) && pose.size > 0 && Math.max(...box) * pose.size <= b.tall * 1.21, `${p.id} ${box}: ${pose.size} ${pose.c}`);
  }
  const apron = F.settle(place('body'), [1, 1.4, 0], b); assert.ok(apron.c[2] > b.torso.z1 && apron.size < .5, 'фартук висит перед грудью');
});

test('a ring made standing up lies down round the neck, whichever way the body looks', () => {
  for (const front of [0, 1.1]) {
    const b = measured(turnedBy(figure(), front), { front }), pose = F.settle(place('neck'), [.9, 1, .4], b), m = F.matrixOf(pose.turn), top = [m[1], m[4], m[7]];   // where the top of the file looks now
    assert.ok(top[1] > .1 && top[1] < .5, `верх почти лёг: ${top}`);
    near(top[0] / Math.hypot(top[0], top[2]), -Math.sin(front), .01, 'и ушёл за спину'); near(top[2] / Math.hypot(top[0], top[2]), -Math.cos(front), .01);
    assert.ok(pose.c[1] < b.neck && pose.c[1] > b.neck - .15 && pose.size * .9 < b.head.w, `на шее: ${pose.c}`);
  }
  const collar = F.settle(place('neck'), [1, .3, .9], measured(figure())); assert.deepEqual(collar.turn, [0, 0, 0]);   // a collar lies already
});

test('a place finds its bone under any names', () => {
  const rigify = ['spine_fk', 'DEF-hand.L', 'DEF-hand.R', 'DEF-spine.006', 'head'], mixamo = ['mixamorig:Hips', 'mixamorig:Spine2', 'mixamorig:LeftHand', 'mixamorig:LeftHandIndex1', 'mixamorig:RightHand', 'mixamorig:Head', 'mixamorig:HeadTop_End'];
  assert.equal(F.boneFor(place('hand_l'), rigify), 'DEF-hand.L'); assert.equal(F.boneFor(place('hand_r'), rigify), 'DEF-hand.R'); assert.equal(F.boneFor(place('head'), rigify), 'head');
  assert.equal(F.boneFor(place('hand_l'), mixamo), 'mixamorig:LeftHand'); assert.equal(F.boneFor(place('hand_r'), mixamo), 'mixamorig:RightHand'); assert.equal(F.boneFor(place('head'), mixamo), 'mixamorig:Head');
  assert.equal(F.boneFor(place('waist'), mixamo), 'mixamorig:Hips'); assert.equal(F.boneFor(place('aside'), mixamo), ''); assert.equal(F.boneFor(place('head'), ['Bone', 'Bone.001']), '');
});

test('the call-outs keep their sides and do not pile up on one', () => {
  const order = PLACES.map(p => p.id), names = list => list.map(i => i.name), at = (...list) => list.map(([name, id]) => ({ name, place: id }));
  const { left, right } = F.columns(at(['сумка', 'hand_l'], ['кепка', 'head'], ['пояс', 'waist'], ['отвёртка', 'hand_r']), order);
  assert.deepEqual([names(left), names(right)], [['пояс', 'отвёртка'], ['кепка', 'сумка']]);
  const many = F.columns(at(...['а', 'б', 'в', 'г', 'д'].map(n => [n, 'hand_r'])), order); assert.ok(Math.abs(many.left.length - many.right.length) <= 2 && many.left.length + many.right.length === 5);
});
