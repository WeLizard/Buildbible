// The floor goes under a movement and its speed is found by eye: what the figure does over it is counted from the figure,
// a wrong speed shows by how far a foot leaves its mark, and the legs, the tempo or the way of the body are put right by it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { FPS, man, T, walker } from './motion_man.mjs';
import { paceAt, outTime, setPace, setWhole } from '../src/buildbible/extensions/motion_studio/ui/bench/tempo.mjs';
const { bake, fileOf, inspect, lay, lengthOf, pinFeet } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');
const { feetTo, floorUnder, rateFor, setSpeed, tempoTo, wayLayer } = await import('../src/buildbible/extensions/motion_studio/ui/bench/floor.mjs');

const { speedInside } = await import('../src/buildbible/extensions/motion_studio/ui/bench/match.mjs');
const { loadModel } = await import('../src/buildbible/web/viewer3d.js');
const MAN = new URL('../src/buildbible/extensions/motion_studio/ui/figures/man.glb', import.meta.url);

const near = (a, b, e, says = '') => assert.ok(Math.abs(a - b) <= e, `${says} ${a} is not ${b}`);
const looked = it => { inspect(it); return it; };
const slides = it => inspect(it).filter(m => m.kind === 'slide' && !m.drag).length;

test('under a walk in place the floor goes as its feet tell, and the feet stay on their marks', async () => {
  const it = looked(await walker({ speed: 1.3, inPlace: true })), f = floorUnder(it), long = lengthOf(it), { front } = it.perf;
  assert.equal(f.stays, true);
  near(f.speed, 1.3, 0.03, 'speed'); near(f.tells, 1.3, 0.03, 'told by the feet'); near(f.lap, 1.3 * long, 0.12, 'one round');
  assert.ok(f.worst < f.limit / 2, `${f.worst}`);
  const floor = f.floor(1);
  near(floor[0], -front.x * 1.3, 0.04); near(floor[1], -front.z * 1.3, 0.04);  // it goes back under him
  near(Math.hypot(...f.lead(1)), 0, 0.01, 'the figure stays');
});

test('a walk that travels goes over a floor that rests, and its way has no sway in it', async () => {
  const it = looked(await walker({ speed: 1.3, over: t => 0.03 * Math.sin(2 * Math.PI * t / (32 / FPS)) })), f = floorUnder(it), { front } = it.perf;
  assert.equal(f.stays, false);
  near(f.speed, 1.3, 0.03); near(f.tells, 1.3, 0.05); near(Math.hypot(...f.floor(2)), 0, 1e-6);
  const [x, z] = f.lead(1), ahead = x * front.x + z * front.z, aside = Math.hypot(x - ahead * front.x, z - ahead * front.z);
  near(ahead, 1.3, 0.03); near(aside, 0, 0.006, 'sway');
  assert.ok(f.worst < f.limit, `${f.worst}`);
});

test('the count goes on over the end of a round without a jump', async () => {
  for (const inPlace of [true, false]) {
    const it = looked(await walker({ speed: 2, inPlace })), f = floorUnder(it), long = lengthOf(it), d = 1 / 120;
    near(f.gone(long + d) - f.gone(long - d), 2 * 2 * d, 0.004);
    near(f.gone(long + 0.5), f.lap + f.gone(0.5), 1e-6);
    near(Math.hypot(...f.round), f.lap, 0.02);
  }
});

test('the farther the speed of the floor is from that of the feet, the farther they leave their marks', async () => {
  for (const inPlace of [true, false]) {
    const it = looked(await walker({ speed: 1.3, inPlace })), stand = 0.62 * 32 / FPS, by = [1.3, 1.6, 2.2].map(speed => floorUnder(it, { speed }));
    by.forEach(f => near(f.lap / lengthOf(it), f.speed, 1e-6));
    near(by[1].speed, 1.6, 0.03); near(by[1].worst, 0.3 * stand, 0.05, 'one stand'); near(by[2].worst, 0.9 * stand, 0.1);
    assert.ok(by[0].worst < by[0].limit && by[1].worst > by[1].limit);
    near(by[2].tells, 1.3, 0.05, 'what the feet tell does not change');
  }
});

test('a stretch is counted by itself', async () => {
  const it = looked(await walker({ speed: 1.3, inPlace: true })), f = floorUnder(it, { from: 1, to: 2 });
  near(f.gone(1), 0, 1e-9); near(f.lap, 1.3, 0.04); near(f.speed, 1.3, 0.04);
  assert.ok(f.slips.every(s => s.from < 2 && s.to > 1));
});

test('the speed a person has given to a clip in place is what its feet are judged by, and the bones stay', async () => {
  const it = looked(await walker({ speed: 1.3, inPlace: true })), before = bake(it).baked;
  assert.equal(slides(it), 0);
  setSpeed(it, 1.7);
  assert.equal(it.doc.speed, 1.7);
  near(it.pace, 1.7, 1e-6); near(it.made, 1.3, 0.03); near(floorUnder(it).speed, 1.7, 1e-6);
  assert.ok(slides(it) > 0, 'the feet slide over a floor that goes so');
  assert.deepEqual(bake(it).baked.tracks.map(t => [...t.rotation || t.translation || []]), before.tracks.map(t => [...t.rotation || t.translation || []]));
  setSpeed(it, 0);
  near(floorUnder(it).speed, 1.3, 0.03); assert.equal(slides(it), 0);
});

test('a figure standing on the spot goes over the floor when a person says so', async () => {
  const it = looked(await walker({ speed: 0.0001, inPlace: true, lift: 0 }));
  near(floorUnder(it).speed, 0, 0.01); near(floorUnder(it).tells, 0, 0.01);
  const f = floorUnder(it, { speed: 1 });
  near(f.speed, 1, 1e-6); assert.equal(rateFor(it, 1), null);
  setSpeed(it, 1);  // his feet rest and the floor goes: they are left behind by all of it
  const said = floorUnder(it);
  assert.equal(new Set(said.slips.map(s => s.limb)).size, 2);
  assert.ok(said.worst > 0.9 * lengthOf(it), `${said.worst}`);
});

test('the legs go with the floor: the steps get longer and the feet stay on their marks', async () => {
  for (const inPlace of [true, false]) {
    const it = looked(await walker({ speed: 1.3, inPlace }));
    const was = floorUnder(it, { speed: 1.55 }).worst;
    feetTo(it, 1.55);
    const now = floorUnder(it);
    near(now.speed, 1.55, 0.03); assert.ok(was > now.limit && now.worst < now.limit, `${inPlace ? 'in place' : 'travels'}: ${was} → ${now.worst}`);
    assert.equal(slides(it), 0);
    assert.equal(Boolean(wayLayer(it.doc)), !inPlace);
    setSpeed(it, 1.4);  // another floor: the feet that were held are held to it
    assert.ok(floorUnder(it).worst < now.limit, `${floorUnder(it).worst}`);
  }
});

test('the way of a travelling clip is told anew and not twice', async () => {
  const it = looked(await walker({ speed: 1.3 }));
  setSpeed(it, 2); near(floorUnder(it).speed, 2, 0.02);
  setSpeed(it, 1); near(floorUnder(it).speed, 1, 0.02);
  assert.equal(it.doc.layers.filter(l => l.way).length, 1);
  assert.notEqual(it.doc.layers.at(-1), wayLayer(it.doc));  // what is corrected by hand is written in another layer
  setSpeed(it, 0); near(floorUnder(it).speed, 1.3, 0.02); assert.equal(wayLayer(it.doc), null);
});

test('a travelling clip told to go very slowly still travels, and goes again as it did', async () => {
  const it = looked(await walker({ speed: 1.3 })), way = floorUnder(it).lap;
  setSpeed(it, 0.1);
  const slow = floorUnder(it);
  assert.equal(slow.stays, false); near(slow.speed, 0.1, 0.01); assert.equal(it.doc.speed, 0);
  assert.equal(it.pace, 0, 'the check knows it as well: the floor does not go back under it');
  setSpeed(it, 1.3); near(floorUnder(it).lap, way, 0.03, 'the whole way again');
  setSpeed(it, 0); near(floorUnder(it).lap, way, 1e-6); assert.equal(wayLayer(it.doc), null);
});

test('of a cut clip the piece that goes out goes so fast, not the whole movement', async () => {
  const it = looked(await man(4, t => [0, 0, t < 2 ? t : 2 + 2.6 * (t - 2)]));  // 1 m a second, then 2.6
  it.doc.range = [2.5, 4]; inspect(it);
  near(floorUnder(it).speed, 2.6, 0.1, 'what goes out'); near(floorUnder(it, { from: 0, to: 1 }).speed, 2.6, 0.1, 'whatever is played');
  setSpeed(it, 2);
  const f = floorUnder(it), gone = f.way(4).map((v, c) => v - f.way(2.5)[c]);
  near(f.speed, 2, 0.02); near(Math.hypot(...gone) / 1.5, 2, 0.02, 'metres of the piece');
});

test('the feet that were held stay held where they were put, and only they', async () => {
  for (const inPlace of [true, false]) {
    const it = looked(await walker({ speed: 1.3, inPlace })), g = it.grounds.find(x => x.a > 5 && x.b - x.a > 8), left = [0.03, 0, 0];
    pinFeet(it, [{ kind: 'slide', limb: g.limb, from: g.from, to: g.to }]);
    const [pin] = it.doc.pins, put = pin.pos.map((v, c) => v + left[c]);
    pin.pos = put; inspect(it);
    const off = { ...structuredClone(pin), id: 'off', on: false, limb: g.limb === 'legL' ? 'legR' : 'legL' };
    it.doc.pins.push(off);
    setSpeed(it, 1.6);
    assert.deepEqual(it.doc.pins.map(p => [p.id, p.on !== false]), [[pin.id, true], ['off', false]], 'no foot is held that was not');
    const [now] = it.doc.pins, at = now.since ?? g.from, floor = floorUnder(it), free = structuredClone(it.doc.pins);
    it.doc.pins = []; inspect(it);
    const own = it.grounds.find(x => x.limb === g.limb && x.from < g.to && x.to > g.from), under = own.at.map((v, c) => v + (now.drift ? own.goes[c] * (at - own.from) : 0));
    near(now.pos[0] - under[0], 0.03, 0.004, 'put aside by the hand'); near(now.pos[2] - under[2], 0, 0.004);
    if (inPlace) near(Math.hypot(...now.drift), 1.6, 0.01, 'it goes with the new floor');
    it.doc.pins = free; inspect(it);
    const slip = floor.slips.find(s => s.limb === g.limb && s.from < g.to && s.to > g.from);
    assert.ok(slip?.by < floor.limit, `${inPlace ? 'in place' : 'travels'}: ${JSON.stringify(slip)}`);
    feetTo(it, 1.6);  // asked for all of them: the one put by hand stays, the rest is held beside it
    assert.ok(it.doc.pins.some(p => p.id === pin.id) && it.doc.pins.length > 3); assert.ok(floorUnder(it).worst < floor.limit, `${floorUnder(it).worst}`);
  }
});

test('the tempo goes with the floor: the clip is shorter, its steps are as long as they were', async () => {
  for (const inPlace of [true, false]) {
    const it = looked(await walker({ speed: 1.3, inPlace })), long = lengthOf(it), lap = floorUnder(it).lap;
    near(rateFor(it, 1.95), 1.5, 0.05);
    tempoTo(it, 1.95);
    const f = floorUnder(it);
    near(f.speed, 1.95, 0.03); near(f.lap, lap, 0.1); near(outTime(it.doc, 0, long).long, long / 1.5, 0.1);
    assert.ok(f.worst < f.limit, `${f.worst}`);
    tempoTo(it, 1.3);
    near(outTime(it.doc, 0, long).long, long, 0.1); near(floorUnder(it).speed, 1.3, 0.03);
  }
});

test('the pace of the whole clip lies under the pace of its stretches', () => {
  const doc = {};
  setWhole(doc, 4, 1.5); setPace(doc, 1, 3, 2);
  assert.deepEqual([0.5, 2, 3.5].map(t => paceAt(doc, t, [0, 4])), [1.5, 3, 1.5]);
  setPace(doc, 0, 4, 1); assert.deepEqual(doc.tempo, [{ from: 0, to: 4, rate: 1.5, whole: true }]);
  setWhole(doc, 4, 2); assert.equal(doc.tempo.length, 1);
  setWhole(doc, 4, 1); assert.deepEqual(doc.tempo, []);
});

test('with a stretch made faster the floor under a clip in place keeps the speed a person has said', async () => {
  const it = looked(await walker({ speed: 1.3, inPlace: true }));
  setPace(it.doc, 1, 3, 1.5); setSpeed(it, 1.6);
  const f = floorUnder(it), d = 0.05;
  near(f.speed, 1.6, 0.02);
  near((f.gone(2 + d) - f.gone(2 - d)) / (2 * d), 1.6 / 1.5, 0.02);  // in seconds of the movement it goes slower there: they pass faster
});

test('one slip is told by one number, on the panel and in the check', async () => {
  for (const speed of [1.42, 1.7, 2.8]) {
    const it = looked(await walker({ speed: 1.3, inPlace: true, steps: 2 }));
    setSpeed(it, speed);
    const marks = inspect(it).filter(m => m.kind === 'slide' && !m.drag), most = Math.max(...marks.map(m => m.value)) / 100;
    near(floorUnder(it).worst, most, 0.012, `at ${speed} m a second`);
  }
});

test('the camera is told where the figure is without its sway, and a print lies where the foot trod', async () => {
  const sway = t => 0.03 * Math.sin(2 * Math.PI * t / (32 / FPS));
  for (const inPlace of [true, false]) {
    const it = looked(await walker({ speed: 1.3, inPlace, over: sway })), f = floorUnder(it), { front } = it.perf, a = f.place(0.4), b = f.place(1.4);
    const ahead = (b[0] - a[0]) * front.x + (b[1] - a[1]) * front.z;
    near(ahead, inPlace ? 0 : 1.3, 0.03, 'its way'); near(Math.hypot(b[0] - a[0], b[1] - a[1]), Math.abs(ahead), 0.006, 'and nothing aside');
    const [first, second] = [...f.slips].sort((x, y) => x.from - y.from).slice(1), long = Math.hypot(first.sole[2] - first.sole[0], first.sole[3] - first.sole[1]);
    assert.ok(long > 0.06 && long < 0.3, `a foot is as long as a foot: ${long}`);
    assert.notEqual(first.limb, second.limb);
    // two prints one after another are half of a cycle apart on the floor, whoever of the two moves
    const lies = s => { const w = f.floor(s.from); return s.sole.slice(0, 2).map((v, c) => v - w[c]); }, [p, q] = [lies(first), lies(second)];
    near(Math.abs((q[0] - p[0]) * front.x + (q[1] - p[1]) * front.z), 1.3 * (second.from - first.from), 0.06, 'one step');
  }
});

test('the speed set by eye goes out in the file and is there when the file is opened', async () => {
  const it = looked(await walker({ speed: 1.3, inPlace: true })), body = readFileSync(MAN);
  setSpeed(it, 1.84);
  const file = async made => { const { root, clips } = await loadModel(`data:application/octet-stream;base64,${Buffer.from(fileOf(made, body.buffer.slice(body.byteOffset, body.byteOffset + body.length))).toString('base64')}`, '.glb', () => 'data:,'); return { key: 'walk', place: 'file', path: 'walk.glb', name: 'walk.glb', stamp: '', root, clips }; };
  const own = await file(bake(it, 'walk')), next = { file: it.file, perf: it.perf };
  assert.equal(own.clips.length, 1);
  assert.equal(speedInside(own.root), 1.84);
  lay(T, next, own, own.clips[0]);
  assert.equal(next.doc.speed, 1.84);
  near(floorUnder(looked(next)).speed, 1.84, 0.01, 'the floor goes so');
  setSpeed(next, 0);  // taken back: the number does not stay in the next file
  assert.equal(speedInside((await file(bake(next, 'walk'))).root), 0);
  const far = looked(await walker({ speed: 1.3 }));
  setSpeed(far, 2.6);  // a clip that travels carries its speed in the way itself
  const gone = await file(bake(far, 'walk')), again = { file: far.file, perf: far.perf };
  assert.equal(speedInside(gone.root), 0);
  lay(T, again, gone, gone.clips[0]);
  near(floorUnder(looked(again)).speed, 2.6, 0.04, 'the way in the file');
});
