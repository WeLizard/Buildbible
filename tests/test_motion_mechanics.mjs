// The laws a body on two legs moves by (mechanics.mjs) and what the bench does about a broken one. The walks are made by
// numbers, so it is known what is wrong with each of them: the check has to name that and nothing else.
import test from 'node:test';
import assert from 'node:assert/strict';
import { feetApart, figure, FPS, G, laid, man, onAndOn, T, walker } from './motion_man.mjs';
const { bear, crooked, inMetres, inspect, looseWeight, putUpright, settleWeight } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');
const { mostlyRuns, readMechanics, saysBody } = await import('../src/buildbible/extensions/motion_studio/ui/bench/mechanics.mjs');
const { carryClip } = await import('../src/buildbible/extensions/motion_studio/ui/bench/carry.mjs');
const { shoulderOnChest } = await import('../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs');
const { newDoc } = await import('../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs');

const RUN = { speed: 3.6, cycle: 22 / FPS, on: 0.36, ahead: 16, low: 0.09, bob: 0.03, lift: 0.2 };
const kinds = found => found.map(m => m.kind), does = it => saysBody(it.laws, FPS).map(s => s.says);
const mean = list => list.reduce((s, v) => s + v, 0) / list.length;
/** The movement with the assembly as it is now against the one that `was`: how far the feet have gone. */
const moved = (it, was) => feetApart(it, t => it.perf.pose(t, was.doc, was.sources, false), t => it.perf.pose(t, it.doc, it.sources, false), it.sources.base.duration);
const now = it => ({ doc: structuredClone(it.doc), sources: { ...it.sources } });

test('a sound walk and a sound run break no law, over the floor and in place', async () => {
  for (const [how, says] of [[{}, 'идёт 1,3 м/с'], [{ inPlace: true, steps: 1 }, /^идёт 1,[23] м\/с$/], [RUN, 'бежит 3,6 м/с'], [{ ...RUN, inPlace: true, steps: 1 }, /^бежит 3,[56] м\/с$/]]) {
    const it = await walker(how);
    assert.deepEqual(kinds(inspect(it)), [], JSON.stringify(how));
    assert.equal(does(it).length, 1);
    assert.match(does(it)[0], says instanceof RegExp ? says : new RegExp(`^${says}$`));
    assert.equal(mostlyRuns(it.laws), /бежит/.test(does(it)[0]), 'the bearing of a run is judged as a run');
  }
});

test('each broken law of a walk is told of by its own name, and nothing besides it', async () => {
  const cases = [
    [{ list: -8 }, 'list', /^Корпус кренится вправо на 7°/], [{ list: 8 }, 'list', /^Корпус кренится влево/],
    [{ tilt: 7 }, 'tilt', /^Таз перекошен: левый бок выше на 7°/], [{ tilt: -7 }, 'tilt', /правый бок выше/],
    [{ ahead: 25 }, 'stoop', /^Корпус завален вперёд на 21°, таким шагом обычно до 11°$/], [{ ahead: -16 }, 'stoop', /завален назад/],
    [{ nod: 16 }, 'nod', /^Голова набок: вправо/], [{ chin: 16 }, 'chin', /^Голова запрокинута: всю дорогу смотрит вверх на 16°$/], [{ over: 0.13 }, 'aside', /левее того, на чём стоит$/],
    [{ hang: 0.08 }, 'float', /^Висит над полом/], [{ arms: 1 }, 'amble', /^Рука идёт вместе с ногой своей стороны/],
    [{ stands: k => (k ? 0.5 : 0.74), low: 0.09 }, 'limp', /^Хромает: на левой ноге стоит/],
    [{ speed: 3.2, cycle: 0.5, on: 0.55, low: 0.14 }, 'hurry', /уже бегут$/],
  ];
  for (const [how, kind, text] of cases) {
    const found = inspect(await walker(how));
    assert.deepEqual(kinds(found), [kind], JSON.stringify(how));
    assert.match(found[0].text, text);
  }
});

test('what sways within a step is a walk, only what stays is a lean', async () => {
  const beat = 32 / FPS, sway = (size, more = 0) => t => more + size * Math.sin(2 * Math.PI * t / beat);
  assert.deepEqual(kinds(inspect(await walker({ tilt: sway(6), list: sway(7) }))), []);
  assert.deepEqual(kinds(inspect(await walker({ list: sway(7, 8) }))), ['list']);
});

test('the faster the pace, the further it leans ahead: one lean is right for a run and wrong for a walk', async () => {
  assert.deepEqual(kinds(inspect(await walker(RUN))), []);
  assert.deepEqual(kinds(inspect(await walker({ ahead: 17 }))), ['stoop']);
  assert.deepEqual(kinds(inspect(await walker({ ...RUN, ahead: 42 }))), ['stoop']);
});

test('one who steals along bends his knees and his back on purpose', async () => {
  assert.deepEqual(kinds(inspect(await walker({ low: 0.3, ahead: 32, speed: 0.8 }))), []);
});

/** What the gauge would read of a figure of a metre eighty that runs a circle, leaned aside by `lean` degrees. */
function circle(lean, speed = 5, radius = 8, long = 3, more = {}) {
  const perf = { height: 1.8, rig: { hips: 0, partOf: ['root'], parts: [] }, names: ['Hips'] }, g = { leg: 0.9, home: { tilt: 0, ahead: 0, aside: 0 } }, cycle = 0.7, tan = Math.tan(lean * Math.PI / 180), rows = [], weight = [];
  for (let f = 0; f <= long * FPS; f += 1) {
    const t = f / FPS, at = x => [radius * Math.cos(speed * x / radius), radius * Math.sin(speed * x / radius)], a = speed * t / radius, front = [-Math.sin(a), Math.cos(a)], inside = [-Math.cos(a), -Math.sin(a)], l = Math.hypot(1, tan);
    const feet = [0, 1].map(k => { const p = ((t / cycle + k / 2) % 1), since = p * cycle, down = p < 0.38, x = down ? t - since + 0.19 * cycle : t; return { p: at(x), lift: down ? 0 : 0.15 }; }), [x, z] = at(t);
    rows.push({ hips: [x, 0.93, z], low: 0.98, front, chest: front, tilt: 0, trunk: [inside[0] * tan / l, 1 / l, inside[1] * tan / l], head: 0, knees: [15, 40], legs: [0, 0], arms: [0, 0], feet, ankles: feet.map(v => v.p), mass: [x, 1, z] });
    weight.push({ feet: [], press: null, flies: false });
  }
  return readMechanics(perf, g, rows, FPS, { weight: { rows: weight, marks: [] }, ...more }).marks;
}

test('who runs round a bend leans into it, and that is paid for; upright he would be thrown out, leaned the other way he falls', () => {
  const due = Math.atan(25 / 8 / G) * 180 / Math.PI;  // 17.7°
  assert.deepEqual(circle(due), []);
  assert.deepEqual(kinds(circle(-due)), ['list']);
  assert.deepEqual(kinds(circle(due, 1.2, 40)), ['list'], 'nothing pays for the same lean on a straight way at a walk');
  const round = 2 * Math.PI * 8 / 5;  // the whole circle as a clip that repeats: its ends meet, and the bend is there all the same
  assert.deepEqual(circle(due, 5, 8, Math.round(round * FPS) / FPS, { cyclic: true }), []);
  assert.deepEqual(kinds(circle(-due, 5, 8, Math.round(round * FPS) / FPS, { cyclic: true })), ['list']);
});

test('who stands may lean aside for a while; a hip above the leg he rests on is ease, above the other one a mistake', async () => {
  const still = (more, long = 4) => walker({ speed: 0, cycle: long, steps: 1, on: 1, bob: 0, arms: 0, ...more }), sway = t => 14 * Math.sin(Math.PI * Math.min(1, Math.max(0, (t - 1) / 1.6)));
  assert.deepEqual(kinds(inspect(await still({}))), []);
  assert.deepEqual(kinds(inspect(await still({ list: sway }))), []);
  assert.deepEqual(kinds(inspect(await still({ list: 12 }))), ['list']);
  assert.deepEqual(kinds(inspect(await still({ tilt: 9, over: 0.05 }))), []);
  assert.deepEqual(kinds(inspect(await still({ tilt: 9, over: -0.05 }))), ['tilt']);
});

test('in the air a lean is judged by nothing: a leap, a somersault and a fall keep to the arc and not to the plumb line', async () => {
  const long = 0.6, leap = t => { const x = t - 0.6; return [0, x > 0 && x < long ? 0.5 * G * x * (long - x) : 0, 0]; }, turn = t => 0.7 * Math.sin(Math.PI * Math.min(1, Math.max(0, (t - 0.45) / 0.9)));
  const it = await man(2, leap, { Spine: turn }), found = inspect(it);
  assert.deepEqual(kinds(found), []);
  assert.deepEqual(does(it), ['стоит', 'прыжок', 'стоит']);
  const over = await man(2, leap, { Hips: t => 2 * Math.PI * Math.min(1, Math.max(0, (t - 0.6) / long)) });
  assert.deepEqual(kinds(inspect(over)).filter(k => ['tilt', 'list', 'stoop', 'nod', 'aside'].includes(k)), []);
  assert.ok(does(over).includes('кувырок'), does(over).join());
});

test('a lean the clip has brought is put upright, and the feet stay on their way', async () => {
  for (const [how, kind, key] of [[{ list: -9 }, 'list', 'side'], [{ tilt: 8 }, 'tilt', 'level'], [{ ahead: 28 }, 'stoop', 'ahead'], [{ nod: -18 }, 'nod', 'head'], [{ chin: 18 }, 'chin', 'chin']]) {
    const it = await walker(how), found = inspect(it), was = now(it);
    assert.deepEqual(kinds(crooked(it, found)), [kind]);
    assert.deepEqual(kinds(putUpright(it, found)), [], kind);
    assert.equal(it.doc.stance[key], 1);
    assert.ok(moved(it, was) < 0.004, `${kind}: the feet went ${moved(it, was)}`);
    it.doc.stance = { ...it.doc.stance, [key]: 0 };
    bear(T, it);
    assert.deepEqual(kinds(inspect(it)), [kind], 'the slider at nothing gives the clip back');
  }
});

test('a pelvis brought level takes neither the trunk nor the head with it', async () => {
  const it = await walker({ tilt: 8 }), found = inspect(it), chest = () => { it.perf.pose(1, it.doc, it.sources, false); const { armL, armR } = it.perf.rig.limbs; return shoulderOnChest(T, it.perf, armL.upper).sub(shoulderOnChest(T, it.perf, armR.upper)).normalize(); }, was = chest();
  putUpright(it, found);
  assert.ok(was.angleTo(chest()) < 0.01);
});

test('the weight that goes beside the feet comes over them', async () => {
  const it = await walker({ over: -0.13 }), found = inspect(it), was = now(it);
  assert.deepEqual(kinds(looseWeight(found)), ['aside']);
  assert.deepEqual(kinds(settleWeight(it, found)), []);
  assert.ok(it.doc.stance.over.length === 1 && it.doc.stance.over[0].by > 0.03 && it.doc.stance.over[0].by < 0.15, JSON.stringify(it.doc.stance.over));
  assert.ok(moved(it, was) < 0.004);
});

test('two walks in one clip that miss the feet on different sides are put right each by its own measure', async () => {
  const still = { speed: 0, cycle: 2, steps: 1, on: 1, bob: 0, arms: 0 }, it = await onAndOn({ over: -0.13 }, still, { over: 0.13 }), asides = () => inspect(it).filter(m => m.kind === 'aside');
  assert.deepEqual(asides().map(m => m.sign), [-1, 1]);
  settleWeight(it, asides());
  assert.deepEqual(asides(), []);
  const [a, b] = it.doc.stance.over;
  assert.ok(a.by > 0.03 && b.by < -0.03 && a.to <= b.from, JSON.stringify(it.doc.stance.over));
});

test('a figure that hangs over the floor all the time comes down by one measure: a walk keeps its rise, a run its flights', async () => {
  for (const how of [{ hang: 0.09 }, { hang: 0.09, inPlace: true, steps: 1 }, { ...RUN, hang: 0.09 }]) {
    const it = await walker(how), sound = await walker({ ...how, hang: 0 }), found = inspect(it);
    assert.deepEqual(kinds(found), ['float'], JSON.stringify(how));
    assert.deepEqual(kinds(settleWeight(it, looseWeight(found))), [], JSON.stringify(how));
    inspect(sound);
    const gaps = x => x.weight.rows.map(r => r.gap), apart = gaps(it).map((v, f) => Math.abs(v - gaps(sound)[f]));
    assert.ok(Math.max(...apart) < 0.02, `${JSON.stringify(how)}: ${Math.max(...apart)} from the walk that never hung`);
  }
});

test('what a person has called meant is told of no more, and comes back with the word taken back', async () => {
  const it = await walker({ list: 9, nod: 16 });
  assert.deepEqual(kinds(inspect(it)).sort(), ['list', 'nod']);
  it.doc.fine = ['list'];
  assert.deepEqual(kinds(inspect(it)), ['nod']);
  assert.deepEqual(kinds(it.meant), ['list']);
  it.doc.fine = [];
  assert.equal(inspect(it).length, 2);
});

test('shoulders thrust forward on one body do not bend the back of another', async () => {
  const from = await figure(), to = await figure(), long = 1, times = [0, long], turned = i => from.rest[i].q.clone().premultiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(0, 1, 0).applyQuaternion(from.bones[i].parent.getWorldQuaternion(new T.Quaternion()).invert()), (/Left/.test(from.names[i]) ? -1 : 1) * 0.5));
  const clip = new T.AnimationClip('shrug', long, from.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, [0, 1].flatMap(() => (/Shoulder$/.test(from.names[i]) ? turned(i) : from.rest[i].q).toArray()))));
  const back = perf => { const { armL, armR } = perf.rig.limbs, mid = [armL, armR].map(l => shoulderOnChest(T, perf, l.upper)), hips = perf.bones[perf.rig.hips].getWorldPosition(new T.Vector3()); return mid[0].add(mid[1]).multiplyScalar(0.5).sub(hips).normalize(); }, rest = back(to);
  to.pose(0.5, newDoc(), { base: to.source(carryClip(T, from, clip, to, FPS)), strips: new Map() });
  assert.ok(rest.angleTo(back(to)) < 0.02, `${rest.angleTo(back(to)) * 57.3}° of a bend nobody made`);
});

test('what the body does is told stretch by stretch, short ones of no meaning left out', () => {
  const s = (state, a, b, more) => ({ state, a, b, ...more }), said = stretches => saysBody({ stretches }, FPS).map(x => x.says);
  assert.deepEqual(said([s('stands', 0, 29), s('goes', 30, 89, { speed: 1.24 }), s('goes', 90, 120, { speed: 1.3 }), s('leaps', 121, 130), s('air', 131, 145), s('leaps', 146, 155), s('stands', 156, 158), s('lies', 159, 200)]), ['стоит', 'идёт 1,2 м/с', 'прыжок', 'лежит']);
  assert.deepEqual(said([s('goes', 0, 60, { speed: 0.1 })]), ['переступает на месте']);
  assert.deepEqual(said([s('air', 0, 60)]), ['в воздухе']);
  assert.deepEqual(said([]), []);
});

const soft = (t, a, b) => { const x = Math.min(1, Math.max(0, (t - a) / (b - a))); return x * x * (3 - 2 * x); };
const STILL = { speed: 0, cycle: 5, steps: 1, on: 1, bob: 0, arms: 0 };

test('a lean taken away from one who then bows to the ground lets go of him on the way, he is not thrown over', async () => {
  const it = await walker({ ...STILL, list: 13, ahead: t => 2 + 103 * soft(t, 3.2, 3.9) }), found = inspect(it), { legL, legR, armL, armR } = it.perf.rig.limbs, at = i => it.perf.bones[i].getWorldPosition(new T.Vector3());
  const quickest = () => { let was = null, most = 0; for (let f = 0; f <= 5 * FPS; f += 1) { it.perf.pose(f / FPS, it.doc, it.sources, false); const v = at(armL.upper).add(at(armR.upper)).sub(at(legL.upper)).sub(at(legR.upper)).normalize(); if (was) most = Math.max(most, v.angleTo(was) * 57.3); was = v; } return most; }, before = quickest();
  assert.deepEqual(kinds(crooked(it, found)), ['list']);
  putUpright(it, found);
  assert.ok(quickest() < before + 2.5, `${quickest()}° in a frame, ${before}° as it came`);
});

test('a clip that never comes down is a flight, however it goes over the floor', () => {
  const n = 40, perf = { height: 1.8, rig: { hips: 0, partOf: ['root'], parts: [] }, names: ['Hips'] }, g = { leg: 0.9, home: { tilt: 0, ahead: 0, aside: 0 } };
  const rows = Array.from({ length: n }, (_, f) => ({ hips: [0, 1.4, f * 0.1], low: 1.5, front: [0, 1], chest: [0, 1], tilt: 0, trunk: [0.5, 0.8, 0.33], head: 0, knees: [20, 20], legs: [0, 0], arms: [0, 0], feet: [{ p: [0.1, f * 0.1], lift: 0.5 }, { p: [-0.1, f * 0.1], lift: 0.5 }], ankles: [[0.1, f * 0.1], [-0.1, f * 0.1]], mass: [0, 1.5, f * 0.1] }));
  const r = readMechanics(perf, g, rows, FPS, { cyclic: true, weight: { rows: rows.map(() => ({ feet: [], press: null, flies: true, under: null })), marks: [] } });
  assert.deepEqual(r.stretches.map(s => s.state), ['air']);
  assert.deepEqual(r.marks, []);
});

test('one who hangs over the floor for a moment is found and put down for that moment', async () => {
  const it = await walker({ ...STILL, hang: t => 0.1 * soft(t, 2, 2.05) * (1 - soft(t, 2.35, 2.4)) }), found = inspect(it);
  assert.deepEqual(kinds(found), ['float']);
  assert.ok(found[0].from > 1.8 && found[0].to < 2.7);
  assert.deepEqual(kinds(settleWeight(it, looseWeight(found))), []);
});

test('who has stepped up on a box hangs over nothing; who hangs all the time and leaps from there does', async () => {
  const box = await walker({ ...STILL, hang: t => 0.25 * soft(t, 1.4, 1.9) });
  assert.deepEqual(kinds(inspect(box)), []);
  const glides = await walker({ ...STILL, hang: t => 0.28 * (1 - soft(t, 0.4, 4)) });  // so high at first too, but nothing holds him there
  assert.deepEqual(kinds(inspect(glides)), ['float']);
  const long = 0.55, jump = t => { const x = t - 2; return 0.08 + (x > 0 && x < long ? 0.5 * G * x * (long - x) : 0); }, it = await walker({ ...STILL, hang: jump });
  assert.ok(kinds(inspect(it)).includes('float'));
  assert.deepEqual(kinds(settleWeight(it, looseWeight(it.bodyMarks))).filter(k => k === 'float'), []);
  assert.ok(Math.max(...it.weight.rows.map(r => r.gap)) > 0.3, 'the leap is left to him');
});

/** How the man goes over as a post does, about his ankles, by `turn(t)` radians, + ahead: his feet stay where they are. */
const topple = (perf, turn) => { const long = perf.restWorld[perf.rig.hips].y - perf.restWorld[perf.rig.limbs.legL.end].y; return [t => [0, -long * (1 - Math.cos(turn(t))), long * Math.sin(turn(t))], { Hips: turn }]; };

/** The man on his back, `over` metres over the floor: his hips turned over, his height by what is lowest of him. */
const lying = async over => {
  const flat = { Hips: () => -Math.PI / 2 }, it = await man(3, () => [0, -0.8, 0], flat);
  inspect(it);
  return man(3, () => [0, -0.8 - it.weight.rows[30].under + over, 0], flat);
};

test('who lies rests on the floor with his body: sunk or over it he is told of and laid down, on a couch he is left alone', async () => {
  for (const [over, text] of [[0, null], [-0.09, /^Лежит в полу: тело ушло в него на 9/], [0.1, /^Лежит, но не на полу: до него 10 см$/], [0.45, null]]) {
    const it = await lying(over), found = inspect(it).filter(m => ['lies', 'float', 'balance', 'list', 'stoop'].includes(m.kind));
    assert.deepEqual(does(it), ['лежит']);
    assert.deepEqual(kinds(found), text ? ['lies'] : [], String(over));
    if (!text) continue;
    assert.match(found[0].text, text);
    settleWeight(it, found);
    assert.deepEqual(it.bodyMarks.filter(m => m.kind === 'lies'), []);
    assert.ok(Math.abs(it.weight.rows[45].under) < 0.01);
  }
});

test('a toe in the floor under one who lies does not lift the whole movement carried to another body', async () => {
  const from = await figure(), to = await figure(), [hips, turns] = topple(from, t => -Math.PI / 2 * soft(t, 1, 1.6)), it = await man(4, hips, { ...turns, LeftFoot: t => 1.2 * soft(t, 1.4, 1.7) });
  const clip = carryClip(T, from, it.sources.base.clip, to, FPS), source = to.source(clip);
  to.pose(0.4, newDoc(), { base: source, strips: new Map() });
  const foot = to.rig.limbs.legL.end;
  assert.ok(Math.abs(to.bones[foot].getWorldPosition(new T.Vector3()).y - to.restWorld[foot].y) < 0.01);
});

test('a quick bow is no somersault, and one who comes to lie after it has fallen', async () => {
  const bow = await walker({ ...STILL, ahead: t => 2 + 88 * soft(t, 2, 2.4) * (1 - soft(t, 3, 3.4)) });
  inspect(bow);
  assert.ok(!does(bow).some(s => /кувырок|падает/.test(s)), does(bow).join());
  const deep = await walker({ ...STILL, low: t => 0.035 + 0.33 * soft(t, 1.5, 2.5), ahead: t => 2 + 84 * soft(t, 1.5, 2.5) });  // he reaches for the floor on bent knees
  inspect(deep);
  assert.deepEqual(does(deep), ['стоит', 'наклонился']);
  const falls = await man(3, ...topple(await figure(), t => Math.PI / 2 * soft(t, 1, 1.45)));
  inspect(falls);
  assert.deepEqual(does(falls), ['стоит', 'падает', 'лежит']);
  const kicked = await man(3, t => [0, -0.85 * soft(t, 1, 1.45), 0], { Hips: t => Math.PI / 2 * soft(t, 1, 1.45) });  // his feet fly back from under him
  inspect(kicked);
  assert.equal(kicked.pace, 0, 'a kick of the feet is no walk in place');
  assert.deepEqual(does(kicked), ['стоит', 'падает', 'лежит']);
});

test('an assembly made before the units of a file were read stands where the figure stands now', () => {
  const turn = new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0, 0), -Math.PI / 2), root = { userData: { way: { turn: turn.toArray(), scale: 0.01 } } };
  const old = { layers: [{ bones: { Hips: { p: [{ t: 0, v: [10, 0, 50] }], r: [{ t: 0, v: [0, 0, 1] }] } } }], pins: [{ pos: [0, 0, 100], quat: [0, 0, 0, 1], drift: [0, -100, 0] }], physics: { colliders: [{ from: [0, 0, 90], to: [0, 0, 120], radius: 12 }], chains: { a: { radius: 3 }, b: {} } } };
  const near = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-9, `${a} is not ${b}`)), now = inMetres(T, old, root);
  near(now.layers[0].bones.Hips.p[0].v, [0.1, 0.5, 0]); near(now.pins[0].pos, [0, 1, 0]); near(now.pins[0].drift, [0, 0, 1]); near(now.pins[0].quat, turn.toArray());
  near(now.physics.colliders[0].to, [0, 1.2, 0]);
  assert.ok(Math.abs(now.physics.colliders[0].radius - 0.12) < 1e-9 && Math.abs(now.physics.chains.a.radius - 0.03) < 1e-9);
  assert.deepEqual(now.layers[0].bones.Hips.r, old.layers[0].bones.Hips.r);
  assert.equal(inMetres(T, now, root), now, 'once is enough');
  assert.equal(inMetres(T, old, { userData: {} }), old, 'a file in metres has nothing to turn');
  assert.equal(newDoc().space, 'metres');
});

test('one shift from foot to foot is standing, only step after step on the spot is a walk with whole steps to judge', async () => {
  const still = { speed: 0.01, steps: 1, cycle: 1.4, lift: 0, bob: 0, stands: () => 1 };
  for (const [steps, says] of [[1, 'стоит'], [3, 'переступает на месте']]) {
    const it = await onAndOn(still, { speed: 0.02, steps, cycle: 1.2 }, still);
    inspect(it);
    assert.deepEqual(does(it), [says]);
  }
});

test('a head that hangs upside down is told of, one bowed or thrown back as far as a neck goes is not', async () => {
  const RAD = Math.PI / 180, told = async deg => {
    const it = await man(2, () => [0, 0, 0], { Neck: () => deg / 2 * RAD, Head: () => deg / 2 * RAD });
    return it.perf.check(it.doc, it.sources, 2, FPS).marks.filter(m => m.part === 'head').map(m => m.text);
  };
  for (const deg of [60, -60]) assert.deepEqual((await told(deg)).filter(s => /от оси плеч/.test(s)), [], String(deg));
  for (const [deg, says] of [[160, 'опущена вперёд на 160° от оси плеч, у людей до 85°'], [-160, 'запрокинута назад на 160° от оси плеч, у людей до 100°']]) assert.ok((await told(deg)).join().includes(`Голова ${says}: висит вверх ногами`), (await told(deg)).join());
});
