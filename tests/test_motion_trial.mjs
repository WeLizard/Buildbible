// The animator of a game gone through without its engine: which cases are taken (cases.mjs) and what is found in them
// (trial.mjs). The graph is invented, the clips are walks and poses laid by numbers, so what has to be found is known.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, man, walker } from './motion_man.mjs';
import { anySources, bonds, casesOf, middles, neighbours, ownCase, points, spread } from '../src/buildbible/extensions/motion_studio/ui/bench/cases.mjs';
import { graphOfSet } from '../src/buildbible/extensions/motion_studio/ui/bench/states.mjs';
import { Trial, Unheard, oneAfterAnother, wayFrom } from '../src/buildbible/extensions/motion_studio/ui/bench/trial.mjs';

const clip = name => ({ clip: name }), at = (motion, x) => ({ motion, at: x, rate: 1, offset: 0 });
const speed = (...pairs) => ({ blend: 'line', name: 'Ход', x: 'Speed', parts: pairs.map(([m, x]) => at(clip(m), x)) });
const ways = { blend: 'directional', name: 'Стороны', x: 'X', y: 'Y', parts: [at(clip('stand'), [0, 0]), at(clip('fore'), [0, 1]), at(clip('left'), [-1, 0]), at(clip('right'), [1, 0]), at(clip('run'), [0, 3])] };
const num = value => ({ type: 'float', value }), arrow = (to, more = {}) => ({ to, seconds: 0.2, offset: 0, exit: null, when: [], breaks: '', ordered: true, ...more });
const state = (id, name, motion, to = []) => ({ id, name, motion, speed: 1, offset: 0, defaults: true, to });
const layer = (name, first, states, more = {}) => ({ name, adds: false, weight: 1, mask: null, first, states, any: [], ...more });
const GRAPH = {
  name: 'hero', parameters: { Speed: num(0), X: num(0), Y: num(0), Land: { type: 'trigger', value: false } },
  layers: [layer('Тело', 'a', [
    state('a', 'Стоит', clip('stand'), [arrow('b', { when: [{ param: 'Speed', is: 'over', value: 0.5 }] })]),
    state('b', 'Идёт', ways, [arrow('a', { when: [{ param: 'Speed', is: 'under', value: 0.5 }] })]),
    state('c', 'Прыжок', clip('jump'), [arrow('a', { exit: 0.9 })]),
    state('d', 'Машет', clip('wave')),
  ]), layer('Руки', 'n', [state('n', 'Пусто', null), state('h', 'Держит', clip('hold'))], { weight: 0, mask: ['LeftArm'] })],
  clips: Object.fromEntries(['stand', 'fore', 'left', 'right', 'run', 'jump', 'wave', 'hold'].map(k => [k, { path: `${k}.glb`, loop: true }])), notes: [],
};

test('the points of a tree are the places where one clip sounds alone, trees inside trees with both their parameters', () => {
  assert.deepEqual(points(clip('one')), [{}]);
  assert.deepEqual(points(speed(['stand', 0], ['walk', 1.4])), [{ Speed: 0 }, { Speed: 1.4 }]);
  const slope = { blend: 'line', name: 'Уклон', x: 'Slope', parts: [at(speed(['downSlow', 1], ['down', 2]), -0.5), at(clip('flat'), 0)] };
  assert.deepEqual(points(slope), [{ Speed: 1, Slope: -0.5 }, { Speed: 2, Slope: -0.5 }, { Slope: 0 }]);
  const mid = middles(slope);
  assert.ok(mid.some(m => m.params.Slope === -0.25 && 'Speed' in m.params), 'between the slopes, at a speed of the inner tree');
  assert.ok(mid.some(m => m.params.Slope === -0.5 && m.params.Speed === 1.5 && m.of.join() === 'downSlow,down'), 'and inside the inner tree');
});

test('neighbours in a plane are those that sound the loudest between them: not the ones behind one another', () => {
  const pairs = neighbours(ways).map(([a, b]) => `${ways.parts[a].motion.clip}+${ways.parts[b].motion.clip}`);
  for (const p of ['stand+fore', 'stand+left', 'fore+run']) assert.ok(pairs.includes(p), `${p} of ${pairs}`);
  assert.ok(!pairs.includes('stand+run'), 'the walk stands between them');
  assert.ok(!pairs.includes('left+right'), 'the figure that stands is between them');
});

test('a speed beside the two sides of a way is their length; an animator without such a pair binds nothing', () => {
  assert.deepEqual(bonds(GRAPH), { Speed: ['X', 'Y'] });
  assert.deepEqual(bonds({ ...GRAPH, layers: [layer('Тело', 'a', [state('a', 'Стоит', speed(['stand', 0], ['walk', 1]))])] }), {});
});

test('every arrow, every blend, every state the code calls and every upper layer comes into the list', () => {
  const all = casesOf(GRAPH, () => 1), of = kind => all.filter(c => c.kind === kind), titles = kind => [...new Set(of(kind).map(c => c.title))];
  assert.deepEqual(titles('arrow'), ['Стоит → Идёт', 'Идёт → Стоит', 'Прыжок → Стоит']);
  assert.equal(of('arrow').filter(c => c.title === 'Стоит → Идёт').length, 4, 'from four moments of the state it leaves');
  for (const c of of('arrow').filter(x => x.title === 'Стоит → Идёт')) assert.ok(c.params.Speed > 0.5 && Math.abs(c.params.Speed - Math.hypot(c.params.X, c.params.Y)) < 1e-6, JSON.stringify(c.params));
  for (const c of of('arrow').filter(x => x.title === 'Идёт → Стоит')) assert.ok(c.params.Speed < 0.5, JSON.stringify(c.params));
  assert.match(of('arrow').find(c => c.title === 'Прыжок → Стоит').where, /90 %/, 'an arrow at the exit is taken there');
  assert.ok(titles('call').includes('Стоит → Машет') && titles('call').includes('Машет → Стоит'), 'nothing leads to it by itself');
  assert.ok(titles('call').includes('Стоит → Прыжок'), 'a state with a way out and no way in is called too');
  assert.ok(titles('blend').some(t => t.includes('fore + run')));
  assert.ok(titles('layer').some(t => t === 'Держит поверх Идёт'));
  assert.deepEqual([...new Set(casesOf(GRAPH, () => 1, { only: ['машет'] }).flatMap(c => c.states))].sort(), ['Машет', 'Стоит']);
  assert.deepEqual(spread([1, 2, 3, 4, 5], 3), [1, 3, 5]);
});

test('an arrow that waits for a number alone is looked at on its edge, one that waits for more at any speed', () => {
  const way = (...when) => casesOf({ ...GRAPH, parameters: { ...GRAPH.parameters, Free: { type: 'bool', value: true } }, layers: [layer('Тело', 'a', [state('a', 'Стоит', clip('stand'), [arrow('b', { when })]), state('b', 'Идёт', ways)])] }, () => 1).filter(c => c.kind === 'arrow').map(c => c.params.Speed);
  const over = { param: 'Speed', is: 'over', value: 0.5 };
  assert.ok(way(over).every(v => v > 0.5 && v < 0.6), 'nobody stands till he runs: the arrow opens at once');
  assert.ok(way(over, { param: 'Free', is: 'yes' }).some(v => v > 2), 'he may have been running already when the other word was said');
});

test('a layer that takes the feet is not laid over a walk', () => {
  const g = mask => ({ ...GRAPH, layers: [GRAPH.layers[0], { ...GRAPH.layers[1], mask }] }), over = mask => casesOf(g(mask), () => 1, { feet: ['LeftFoot', 'RightFoot'] }).filter(c => c.kind === 'layer').length;
  assert.deepEqual([over(['LeftArm']), over(['LeftArm', 'LeftFoot']), over(null)], [1, 0, 0]);
});

test('a case of an agent is checked against the animator and told in its words', () => {
  const c = ownCase(GRAPH, { steps: [{ at: 1, state: 'Прыжок', fade: 0.1 }, { at: 0, set: { X: 0, Y: 1 } }] });
  assert.deepEqual([c.steps[0].at, c.steps[1].state, c.long], [0, 'Прыжок', 3]);
  assert.throws(() => ownCase(GRAPH, { steps: [{ state: 'Полёт' }] }), /нет состояния «Полёт»/);
  assert.throws(() => ownCase(GRAPH, { steps: [{ set: { Fast: 1 } }] }), /нет параметра «Fast»; есть: Speed/);
  assert.throws(() => ownCase(GRAPH, {}), /список шагов/);
});

// ---- the figure ------------------------------------------------------------------------------------------------------

/** One figure, and clips laid on others of its make. */
async function stage(graph, clips, more = {}) {
  const it = await man(1), files = new Map(Object.entries(clips).map(([k, made]) => [k, { file: it.file, clip: Object.assign(made.sources.base.clip, { name: k }) }]));
  return new Trial(T, it, { name: 'hero', notes: [], clips: Object.fromEntries(Object.keys(clips).map(k => [k, { path: '', loop: true }])), parameters: { Speed: num(0) }, ...graph }, files, more);
}
const two = (seconds, a = 'one', b = 'two') => ({ layers: [layer('Тело', 'a', [state('a', a, clip(a), [arrow('b', { seconds })]), state('b', b, clip(b), [arrow('a', { seconds })])])] });
const kinds = r => [...new Set(r.found.map(m => m.kind))];

test('a passage between two poses far apart jerks when it is short and does not when it is long', async () => {
  const clips = { one: await man(1), two: await man(1, () => [0, 0, 0], { Spine: () => 0.9, LeftArm: () => 1.2 }) };
  for (const [seconds, jerks] of [[0, true], [0.5, false]]) {
    const t = await stage(two(seconds), clips), c = casesOf(t.graph, (s, p) => t.roundOf(s, p))[0], r = await t.run(c);
    assert.equal(kinds(r).includes('jump'), jerks, `${seconds} s: ${JSON.stringify(r.found.map(m => m.text))}`);
    if (jerks) assert.ok(r.found.every(m => m.from > 0.05), 'told at the passage, not before it');
  }
});

test('what the clip has by itself is not told as trouble of the passage', async () => {
  const jerk = await man(1, () => [0, 0, 0], { LeftArm: t => (t > 0.5 ? 1.4 : 0) }), t = await stage(two(0.4), { one: jerk, two: jerk });
  const known = await t.learn('one');
  assert.ok(known.found.some(m => m.kind === 'jump'), 'the clip itself jerks');
  const c = casesOf(t.graph, (s, p) => t.roundOf(s, p)).find(x => x.where.startsWith('с 50 %')), r = await t.run(c);
  assert.ok(!kinds(r).includes('jump'), JSON.stringify(r.found.map(m => m.text)));
  assert.ok(r.had > 0, 'and it is counted that the clip had it');
});

test('the speed the owner has set to a clip is what its feet are judged by under the animator', async () => {
  const graph = { layers: [layer('Тело', 'a', [state('a', 'walk', clip('walk'))])] }, make = () => walker({ inPlace: true, steps: 2 });
  const plain = await (await stage(graph, { walk: await make() })).learn('walk'), told = await (await stage(graph, { walk: await make() }, { speeds: { walk: { '': 2 } } })).learn('walk');
  assert.ok(Math.abs(plain.pace - 1.3) < 0.05 && Math.abs(told.pace - 2) < 1e-6, `${plain.pace} and ${told.pace}`);
  assert.ok(!plain.found.some(m => m.kind === 'slide') && told.found.some(m => m.kind === 'slide'), 'at another speed the same feet slide');
  // in a file of many clips a number is of one of them, and «as the feet tell» goes before what the file itself says
  const many = await stage(graph, { walk: await make() }, { speeds: { walk: { run: 3 } } }), of = many.files.get('walk');
  of.file.clips = [of.clip, { name: 'run' }];
  assert.ok(Math.abs((await many.learn('walk')).pace - 1.3) < 0.05, 'the speed of the run is not of the walk');
  const said = await stage(graph, { walk: await make() }, { speeds: { walk: { '': 0 } } }), own = said.files.get('walk');
  own.file.clips = [own.clip];
  own.file.root.userData.speed_m_s = 2;
  assert.ok(Math.abs((await said.learn('walk')).pace - 1.3) < 0.05);
});

test('one who walks on the spot goes over the floor under the animator, and his feet stand on it', async () => {
  const walk = await walker({ inPlace: true, steps: 2 }), t = await stage({ layers: [layer('Тело', 'a', [state('a', 'walk', clip('walk'))])] }, { walk });
  const known = await t.learn('walk');
  assert.ok(known.drift && known.pace > 0, 'his way is read from his feet');
  const r = await t.run({ kind: 'blend', title: 'walk', where: '', layer: 0, states: ['walk'], params: {}, begins: [{ layer: 0, state: 'a', at: 0 }], weights: {}, calls: [], long: 2 });
  const hips = r.clip.tracks.find(x => /[Hh]ips\.position/.test(x.name)), first = new T.Vector3().fromArray(hips.values), last = new T.Vector3().fromArray(hips.values, hips.values.length - 3);
  const up = t.perf.bones[t.perf.rig.hips].parent, gone = up.localToWorld(last).sub(up.localToWorld(first)).setY(0).length();
  assert.ok(Math.abs(gone - 2 * 1.3) < 0.15, `${gone} m in two seconds at 1.3 m a second`);
  assert.ok(!kinds(r).includes('slide'), JSON.stringify(r.found.map(m => m.text)));
});

test('a walk mixed with a figure that stands slides its feet: that is what a blend is looked at for', async () => {
  const clips = { stand: await man(1), walk: await walker({ inPlace: true, steps: 2, speed: 1.6 }) }, t = await stage({ layers: [layer('Тело', 'a', [state('a', 'Ход', speed(['stand', 0], ['walk', 1.6]))])] }, clips);
  const [c] = casesOf(t.graph, (s, p) => t.roundOf(s, p)), r = await t.run(c);
  assert.deepEqual([c.kind, c.params.Speed], ['blend', 0.8]);
  assert.equal(r.heard.length, 2);
  assert.ok(Math.abs(r.seconds - Math.round(r.seconds * FPS) / FPS) < 1e-6);
});

// ---- why it is so ----------------------------------------------------------------------------------------------------

const blendOf = async (clips, motion, params) => { const t = await stage({ parameters: { Speed: num(0) }, layers: [layer('Тело', 'a', [state('a', 'Ход', motion)])] }, clips); return t.run({ kind: 'blend', title: 'Ход', where: '', layer: 0, states: ['Ход'], params, begins: [{ layer: 0, state: 'a', at: 0 }], weights: {}, calls: [], long: null }); };
const step = more => walker({ inPlace: true, steps: 1, speed: 1.6, ...more });

test('a long clip that stands draws the step out, and the reason is told with its name', async () => {
  const clips = { stand: await man(4), walk: await step() }, tree = speed(['stand', 0], ['walk', 1.6]), r = await blendOf(clips, tree, { Speed: 0.8 });
  assert.equal(r.found[0].kind, 'slide', JSON.stringify(r.found.map(m => m.text)));
  assert.match(r.why, /такт смеси 2,5 с, а у самих шагов 1,1 с.*«stand» длиной 4,0 с/);
  assert.equal(r.root, 'a|stand', 'every blend with it has one reason');
  const short = await blendOf({ ...clips, stand: await man(1) }, tree, { Speed: 0.8 });
  assert.ok(!short.why, 'a clip as long as the step draws nothing out');
});

test('two walks out of step are told of, by how much and which is late; in step they are not', async () => {
  const clips = { one: await step(), two: await step() }, tree = offset => ({ blend: 'line', name: 'Ход', x: 'Speed', parts: [at(clip('one'), 1), { ...at(clip('two'), 2), offset }] });
  const late = await blendOf(clips, tree(-0.25), { Speed: 1.4 }), even = await blendOf(clips, tree(0), { Speed: 1.4 });
  assert.equal(late.found[0]?.kind, 'slide', JSON.stringify(late.found.map(m => m.text)));
  assert.match(late.why, /в «two» стопы встают на 25 % круга позже, чем в «one»/);
  const other = await blendOf(clips, tree(0.5), { Speed: 1.4 });
  assert.match(other.why || JSON.stringify(other.found.map(m => m.text)), /«one» и «two» начинают шаг с разных ног/, 'half a round is neither later nor earlier');
  assert.ok(!even.why && !kinds(even).includes('slide'), JSON.stringify(even.found.map(m => m.text)));
});

test('two walks in step whose feet stand for different shares of the round: that is the reason then', async () => {
  const clips = { one: await step({ on: 0.7, speed: 1.2 }), two: await step({ on: 0.4, speed: 2.4, cycle: 0.8 }) }, tree = { blend: 'line', name: 'Ход', x: 'Speed', parts: [at(clip('one'), 1.2), { ...at(clip('two'), 2.4), offset: -0.15 }] };
  const t = await stage({ layers: [layer('Тело', 'a', [state('a', 'Ход', tree)])] }, clips), [c] = casesOf(t.graph, () => 1);
  for (const k of ['one', 'two']) await t.learn(k);
  const why = t._why(c, 'slide').why, [, one, two] = why.match(/шаги идут в такт, но опора разная: в «one» стопа стоит (\d+) % круга, в «two» — (\d+) %/) || assert.fail(why);
  // the walker keeps the foot on the floor for 70 % and 40 % of its round; the moments of landing and leaving are not counted as standing
  assert.ok(one > 55 && one <= 70 && two > 28 && two <= 40, why);
  assert.equal(t._why(c, 'squash'), null, 'a shape that breaks has nothing to do with steps');
});

test('a figure pulled aside on a passage: the clip that has walked away is named', async () => {
  const t = await stage(two(0.2, 'gone', 'here'), { gone: await walker({ steps: 2 }), here: await man(1) }), c = casesOf(t.graph, (s, p) => t.roundOf(s, p)).find(x => x.title === 'gone → here' && x.where.startsWith('с 75 %')), r = await t.run(c);
  assert.match(r.why || JSON.stringify(r.found.map(m => m.text)), /в клипе «gone» тело уходит на 2,\d м от того места, где оно в клипе «here»/);
});

test('a clip that stands while the code already carries the figure drags its feet, and that is told', async () => {
  const clips = { land: await man(1), stand: await man(1), walk: await step({ speed: 1.2 }), jog: await step({ speed: 2 }) };
  const t = await stage({ parameters: { Speed: num(0) }, layers: [layer('Тело', 'a', [state('a', 'Приземлился', clip('land'), [arrow('b', { exit: 0.5 })]), state('b', 'Ход', speed(['stand', 0], ['walk', 1.2], ['jog', 2]))])] }, clips);
  t.gauge();
  const all = casesOf(t.graph, (s, p) => t.roundOf(s, p)).filter(c => c.kind === 'arrow'), fast = await t.run(all.find(c => c.params.Speed === 2)), still = await t.run(all.find(c => c.params.Speed === 0));
  assert.match(fast.why || JSON.stringify(fast.found.map(m => m.text)), /клип «land» стоит на месте, а фигуру уже везёт со скоростью 2,0 м\/с/);
  assert.ok(!still.why && !kinds(still).includes('slide'));
});

test('a blow over a walk is judged up to its last frame: going round from its end to its beginning is not its way in a game', async () => {
  const blow = await man(1, () => [0, 0, 0], { LeftArm: s => 1.4 * s }), clips = { stand: await man(1), walk: await step({ speed: 1.2 }), blow };
  const t = await stage({ parameters: { Speed: num(0) }, layers: [layer('Тело', 'a', [state('a', 'Ход', speed(['stand', 0], ['walk', 1.2]))]), layer('Руки', 'n', [state('n', 'Пусто', null), state('h', 'Удар', clip('blow'))], { weight: 0, mask: ['mixamorigLeftArm', 'mixamorig:LeftArm'] })] }, clips);
  const c = casesOf(t.graph, (s, p) => t.roundOf(s, p)).find(x => x.kind === 'layer'), r = await t.run(c), arm = r.clip.tracks.find(x => /LeftArm\.quaternion/.test(x.name)), q = s => new T.Quaternion().fromArray(arm.createInterpolant().evaluate(s));
  assert.ok(q(0).angleTo(q(r.seconds)) > 1.2, 'the layer is heard to its end');
  assert.ok(!r.found.some(m => m.kind === 'jump'), JSON.stringify(r.found.map(m => m.text)));
});

test('two clips that hold one joint half a turn apart are told of: the way between them is chance', async () => {
  const far = await man(1, () => [0, 0, 0], { LeftForeArm: () => 1.5 }), back = await man(1, () => [0, 0, 0], { LeftForeArm: () => -1.5 }), t = await stage(two(0.3), { one: far, two: back });
  const r = await t.run(casesOf(t.graph, (s, p) => t.roundOf(s, p))[0]), m = r.found.find(x => x.kind === 'flip');
  assert.ok(m, JSON.stringify(r.found.map(x => x.text)));
  assert.match(m.text, /LeftForeArm: в двух клипах повёрнута на 17\d° по-разному/);
});

test('a way told in a file: ahead, to the left and the turn, between its frames too', async () => {
  const { perf } = await man(1), way = wayFrom(T, perf, { fps: 10, forward: [0, 1, 2], left: [0, 0, 0.5], yaw: [0, 0, 1] }), [x, z, turn] = way.at(0.15), side = new T.Vector3(0, 1, 0).cross(perf.front);
  assert.ok(Math.hypot(x - perf.front.x * 1.5 - side.x * 0.25, z - perf.front.z * 1.5 - side.z * 0.25) < 1e-6);
  assert.ok(Math.abs(turn - 0.5) < 1e-6);
});

test('a figure is carried by the code of the game when the points of its tree are the speeds of its clips, and then its feet are judged at that speed', async () => {
  const make = pace => walker({ inPlace: true, steps: 2, speed: pace }), clips = { stand: await man(1), walk: await make(1.2), jog: await make(2) };
  const tree = (...at) => ({ parameters: { Speed: num(0) }, layers: [layer('Тело', 'a', [state('a', 'Ход', speed(['stand', 0], ['walk', at[0]], ['jog', at[1]]))])] });
  const right = await stage(tree(1.2, 2), clips), wrong = await stage(tree(0.5, 1), clips), late = await stage(tree(1.2, 2.5), clips);
  assert.equal(right.gauge()?.x, 'Speed');
  assert.equal(wrong.gauge(), null, 'a share from nothing to one is not a speed');
  late.gauge();
  const slides = async (t, key) => (await t.learn(key)).found.filter(m => m.kind === 'slide').length;
  assert.equal(await slides(right, 'jog'), 0);
  assert.ok(await slides(late, 'jog') > 0, 'the code takes him farther than his steps');
});

test('in the air and on a slope the feet are not judged by an even floor', async () => {
  const clips = { one: await man(1), two: await man(1, () => [0, -0.2, 0]) };
  for (const [params, sinks] of [[{}, true], [{ Grounded: 0 }, false], [{ Slope: 0.5 }, false]]) {
    const t = await stage({ ...two(0.2), parameters: { Grounded: { type: 'bool', value: true }, Slope: num(0) } }, clips);
    const quiet = await t.learn('two');
    quiet.found = [];  // what he does there by himself is not asked here
    const [c] = casesOf(t.graph, (s, p) => t.roundOf(s, p)), r = await t.run({ ...c, params });
    assert.equal(kinds(r).includes('sink'), sinks, `${JSON.stringify(params)}: ${JSON.stringify(r.found.map(m => m.text))}`);
  }
});

test('clips one after another stand in one film without running into each other', async () => {
  const a = (await man(1, () => [0, 0, 0], { LeftArm: () => 1 })).sources.base.clip, b = await man(0.5), { clip: made, from } = oneAfterAnother(T, b.perf, [a, b.sources.base.clip]);
  assert.ok(Math.abs(from[1] - 1 - 1 / FPS) < 1e-6 && Math.abs(made.duration - 1.5 - 1 / FPS) < 1e-6);
  const track = made.tracks.find(x => /LeftArm\.quaternion/.test(x.name)), at = s => new T.Quaternion().fromArray(track.createInterpolant().evaluate(s));
  assert.ok(at(1).angleTo(at(from[1])) > 0.9, 'the arm is down from the first frame of the second');
});

test('the set gathered on the screen is an animator too: its arrows, its gaits in step, its ends', async () => {
  const slots = [{ id: 'idle', title: 'Покой' }, { id: 'walk', title: 'Шаг' }, { id: 'run', title: 'Бег' }, { id: 'wave', title: 'Машет' }], g = graphOfSet(slots, s => ({ path: `${s.id}.glb`, clip: '' }), 0.25);
  assert.deepEqual([g.layers[0].first, g.clips.walk.loop, g.clips.wave.loop], ['idle', true, false]);
  const all = casesOf(g, () => 2), of = title => all.filter(c => c.title === title);
  assert.ok(of('Шаг → Бег').every(c => Math.abs(c.calls[0].how.offset - (c.begins[0].at + 0.15 / 2)) < 1e-6), 'a run is entered in the same step');
  assert.equal(of('Машет → Покой').length, 1);
  assert.match(of('Машет → Покой')[0].where, /с 88 %/, 'at its end, so that the passage is over with it');
});

test('a passage out of any state is looked at from several of them, and the one the layer begins with is entered too', () => {
  const hop = { ...GRAPH.layers[0], any: [arrow('c', { when: [{ param: 'Land', is: 'yes', value: 0 }] }), arrow('a', { when: [{ param: 'Speed', is: 'under', value: 0 }] })] }, all = casesOf({ ...GRAPH, layers: [hop] }, () => 1).filter(x => x.title.startsWith('любое'));
  assert.deepEqual(anySources(hop).map(s => s.name), ['Стоит', 'Идёт', 'Прыжок', 'Машет']);
  assert.deepEqual([...new Set(all.map(x => x.title))].sort(), ['любое (Идёт) → Прыжок', 'любое (Идёт) → Стоит', 'любое (Машет) → Прыжок', 'любое (Машет) → Стоит', 'любое (Прыжок) → Стоит', 'любое (Стоит) → Прыжок'], 'never from a state into itself');
  assert.ok(all.filter(x => x.title === 'любое (Стоит) → Прыжок').length > all.filter(x => x.title === 'любое (Машет) → Прыжок').length, 'the state it begins with is looked at from more moments');
  assert.deepEqual(anySources(GRAPH.layers[0]), [], 'no such passage, nowhere to go from');
});

test('a clip that does not go round waits for its time of exit at its end; one that does comes round to it', () => {
  const moment = loop => casesOf({ ...GRAPH, clips: { ...GRAPH.clips, jump: { path: 'x', loop } }, layers: [layer('Тело', 'c', [state('c', 'Прыжок', clip('jump'), [arrow('a', { exit: 1.25 })]), state('a', 'Стоит', clip('stand'))])] }, () => 1)[0].where;
  assert.match(moment(false), /100 %/); assert.match(moment(true), /25 %/);
});

test('a state whose speed the code has not set yet is looked at with its own', () => {
  const quick = { ...state('b', 'Удар', clip('wave'), [arrow('a', { exit: 0.9 })]), speedBy: 'Rate' }, of = value => casesOf({ ...GRAPH, parameters: { Rate: num(value) }, layers: [layer('Тело', 'b', [quick, state('a', 'Стоит', clip('stand'))])] }, (s, p) => 1 / (p.Rate ?? value))[0];
  assert.equal(of(0).params.Rate, 1); assert.ok(!('Rate' in of(2).params)); assert.ok(of(2).begins[0].at < of(0).begins[0].at, 'a faster one goes over more of itself before the passage');
});

test('a place where a clip that cannot be played sounds is not judged, the rest of its tree is', async () => {
  const tree = speed(['one', 1], ['two', 2], ['lost', 3]), t = await stage({ parameters: { Speed: num(1) }, layers: [layer('Тело', 'a', [state('a', 'Ход', tree)])], clips: { one: {}, two: {}, lost: { gone: 'её записали кривыми' } } }, { one: await walker({}), two: await walker({}) });
  const [near, far] = casesOf(t.graph, (s, p) => t.roundOf(s, p));
  assert.ok((await t.run(near)).seconds > 0);
  await assert.rejects(t.run(far), e => e instanceof Unheard && e.clip === 'lost' && /её записали кривыми/.test(e.message));
});
