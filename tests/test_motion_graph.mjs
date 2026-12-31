// The animator of a game without its engine: blend trees, transitions, layers (ui/bench/graph.mjs).
import test from 'node:test';
import assert from 'node:assert/strict';
import { Machine, voices, weights } from '../src/buildbible/extensions/motion_studio/ui/bench/graph.mjs';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);
const all = (a, b, e = 1e-6) => { assert.equal(a.length, b.length); a.forEach((v, i) => near(v, b[i], e)); };
const c = clip => ({ clip }), part = (clip, at, more = {}) => ({ motion: c(clip), at, rate: 1, offset: 0, ...more });
const arrow = (to, more = {}) => ({ to, seconds: 0.2, offset: 0, exit: null, when: [], breaks: '', ordered: false, ...more });
const state = (id, motion, to = [], more = {}) => ({ id, name: id, motion, speed: 1, offset: 0, defaults: true, to, ...more });
const graph = (states, { any = [], parameters = {}, more = [] } = {}) => ({ parameters, layers: [{ name: 'Body', adds: false, weight: 1, mask: null, first: states[0].id, states, any }, ...more] });
const CLIPS = { idle: { length: 2, loop: true }, walk: { length: 1, loop: true }, run: { length: 0.6, loop: true }, jump: { length: 1, loop: false } };
const sum = list => list.reduce((s, v) => s + v.w, 0), of = (list, clip) => list.filter(v => v.clip === clip).reduce((s, v) => s + v.w, 0);

test('a tree of one parameter goes straight from clip to clip and stops at its ends', () => {
  const tree = { blend: 'line', x: 'v', parts: [part('idle', 0), part('walk', 1), part('run', 3)] };
  all(weights(tree, { v: -1 }), [1, 0, 0]); all(weights(tree, { v: 0.25 }), [0.75, 0.25, 0]); all(weights(tree, { v: 2 }), [0, 0.5, 0.5]); all(weights(tree, { v: 9 }), [0, 0, 1]);
});

test('a tree of directions plays one clip in its own point and shares the turn between two evenly', () => {
  const tree = { blend: 'directional', x: 'x', y: 'y', parts: [part('idle', [0, 0]), part('f', [0, 1]), part('r', [1, 0]), part('b', [0, -1]), part('l', [-1, 0]), part('run', [0, 3])] };
  tree.parts.forEach((p, i) => all(weights(tree, { x: p.at[0], y: p.at[1] }), tree.parts.map((_, k) => (k === i ? 1 : 0)), 1e-6));
  const w = weights(tree, { x: Math.SQRT1_2, y: Math.SQRT1_2 });
  near(w[1], w[2], 1e-6); near(w.reduce((a, b) => a + b), 1); assert.ok(w[1] > w[0] && w[0] > 0.2, 'between two directions the clip in the middle sounds too, as in the engine'); assert.ok(w[3] + w[4] + w[5] < 1e-6);
  const half = weights(tree, { x: 0, y: 0.5 });
  near(half[0], 0.5, 1e-6); near(half[1], 0.5, 1e-6);
});

test('the other two trees of a plane keep their points too', () => {
  for (const blend of ['cartesian', 'simple']) {
    const tree = { blend, x: 'x', y: 'y', parts: [part('m', [0, 0]), part('f', [0, 1]), part('r', [1, 0]), part('b', [0, -1]), part('l', [-1, 0])] };
    tree.parts.forEach((p, i) => all(weights(tree, { x: p.at[0], y: p.at[1] }), tree.parts.map((_, k) => (k === i ? 1 : 0)), 1e-6));
    const w = weights(tree, { x: 0.25, y: 0.25 });
    near(w.reduce((a, b) => a + b), 1); near(w[1], w[2], 1e-6); assert.ok(w[0] > 0 && w[3] === 0 && w[4] === 0);
  }
  near(weights({ blend: 'direct', parts: [part('a', 0, { by: 'p' })] }, { p: 0.3 })[0], 0.3);
});

test('a tree inside a tree is counted through', () => {
  const inner = { blend: 'line', x: 'v', parts: [part('walk', 1), part('run', 3)] }, tree = { blend: 'line', x: 's', parts: [part('idle', 0), { motion: inner, at: 1, rate: 1, offset: 0 }] };
  assert.deepEqual(voices(tree, { s: 0.5, v: 2 }).map(v => [v.clip, v.w]), [['idle', 0.5], ['walk', 0.25], ['run', 0.25]]);
});

test('clips of a tree keep step: one share of the length for both, and the length is between theirs', () => {
  const m = new Machine(graph([state('go', { blend: 'line', x: 'v', parts: [part('walk', 1), part('run', 3)] })], { parameters: { v: { type: 'float', value: 2 } } }), CLIPS);
  near(m.lengthOf(m.state(0, 'go')), 0.8);
  m.tick(0.4);
  const [walk, run] = m.now()[0].voices;
  near(walk.at, 0.5); near(run.at, 0.3);
});

test('an arrow is taken when its condition comes true and passes evenly', () => {
  const m = new Machine(graph([state('idle', c('idle'), [arrow('walk', { when: [{ param: 'v', is: 'over', value: 0.1 }] })]), state('walk', c('walk'))], { parameters: { v: { type: 'float', value: 0 } } }), CLIPS);
  m.tick(0.1); assert.equal(m.now()[0].passes, null);
  m.set('v', 1); m.tick(0.1); near(m.now()[0].passes, 0);
  m.tick(0.05);
  const { voices: v } = m.now()[0];
  near(of(v, 'idle'), 0.75); near(of(v, 'walk'), 0.25); near(v.find(x => x.clip === 'walk').at, 0.05);
  m.tick(0.16);
  assert.deepEqual(m.now()[0].voices.map(x => [x.clip, x.w]), [['walk', 1]]);
  assert.throws(() => m.set('speed', 1), /нет параметра «speed»; есть: v/);
});

test('an arrow by the time of exit waits for its share, every round again when it is less than one', () => {
  assert.ok(Machine.passed(0.75, 0.7, 0.8) && !Machine.passed(0.75, 0.8, 0.9) && Machine.passed(0.75, 1.7, 1.8) && Machine.passed(1.2, 1.1, 1.3) && !Machine.passed(1.2, 0.1, 0.3));
  const m = new Machine(graph([state('jump', c('jump'), [arrow('idle', { exit: 0.8, share: 0.1, seconds: undefined })]), state('idle', c('idle'))]), CLIPS);
  for (let k = 0; k < 7; k += 1) m.tick(0.1);
  assert.equal(m.now()[0].passes, null);
  m.tick(0.101); near(m.now()[0].passes, 0);
  m.tick(0.05); near(m.now()[0].passes, 0.5);
});

test('a trigger is spent by the arrow it opened, and a clip played once stays in its last frame', () => {
  const m = new Machine(graph([state('idle', c('idle')), state('jump', c('jump'))], { any: [arrow('jump', { when: [{ param: 'hop', is: 'yes', value: 0 }] })], parameters: { hop: { type: 'trigger', value: false } } }), CLIPS);
  m.set('hop', true); m.tick(0.01);
  assert.equal(m.params.hop, false);
  for (let k = 0; k < 30; k += 1) m.tick(0.1);
  assert.deepEqual(m.now()[0].voices.map(v => [v.clip, v.at, v.goes]), [['jump', 1, 0]]);
});

test('a passage broken off goes on from the pose it was in, and that pose stands still', () => {
  const m = new Machine(graph([state('idle', c('idle')), state('walk', c('walk')), state('run', c('run'))]), CLIPS);
  m.pass(0, 'walk', { seconds: 0.2 }); m.tick(0.1);
  const before = m.now()[0].voices;
  m.pass(0, 'run', { seconds: 0.4 });
  assert.deepEqual(m.now()[0].voices.filter(v => v.w > 0).map(v => [v.clip, v.w, v.at]), before.map(v => [v.clip, v.w, v.at]), 'nothing jumps at that moment');
  m.tick(0.1);
  const now = m.now()[0].voices;
  near(of(now, 'run'), 0.25); near(of(now, 'walk'), 0.375); near(now.find(v => v.clip === 'walk').at, before.find(v => v.clip === 'walk').at); near(sum(now), 1);
});

test('only what an arrow allows may break it off', () => {
  const when = p => [{ param: p, is: 'yes', value: 0 }], parameters = { a: { type: 'bool', value: false }, b: { type: 'bool', value: false } };
  const made = breaks => new Machine(graph([state('idle', c('idle'), [arrow('run', { when: when('b') }), arrow('walk', { when: when('a'), breaks })]), state('walk', c('walk')), state('run', c('run'))], { parameters }), CLIPS);
  for (const [breaks, ends] of [['', 'walk'], ['from', 'run']]) {
    const m = made(breaks);
    m.set('a', true); m.tick(0.05); m.tick(0.05); m.set('b', true); m.tick(0.05); m.tick(0.05);
    assert.equal(m.layers[0].next.side.state.id, ends);
  }
});

test('a state may be turned back, sped up by a parameter, and call a wrong name out', () => {
  const m = new Machine(graph([state('walk', { blend: 'line', x: 'z', parts: [part('walk', 0, { rate: -1 })] }, [], { speedBy: 'rate' })], { parameters: { rate: { type: 'float', value: 2 }, z: { type: 'float', value: 0 } } }), CLIPS);
  m.tick(0.1);
  near(m.now()[0].voices[0].at, 0.8);
  assert.throws(() => m.pass(0, 'nowhere'), /нет состояния «nowhere»/);
});

test('in a tree of single directions what stands between the point and the middle goes to the clip of the middle, and without one to every clip evenly', () => {
  const four = [part('f', [0, 1]), part('r', [1, 0]), part('b', [0, -1]), part('l', [-1, 0])], bare = { blend: 'simple', x: 'x', y: 'y', parts: four };
  all(weights(bare, { x: 0, y: 0.5 }), [0.625, 0.125, 0.125, 0.125]);
  all(weights(bare, { x: 0, y: 0 }), [0.25, 0.25, 0.25, 0.25]);
  all(weights(bare, { x: 2, y: 2 }), [0.5, 0.5, 0, 0]);
  all(weights({ ...bare, parts: [...four, part('idle', [0, 0])] }, { x: 0.3, y: 0.2 }), [0.2, 0.3, 0, 0, 0.5]);
  all(weights({ blend: 'simple', x: 'x', y: 'y', parts: [part('f', [0, 1]), part('r', [1, 0]), part('idle', [0, 0])] }, { x: -1, y: -1 }), [0, 0, 1], 1e-6);  // away from both: only the middle is left
});

test('the cycle offset of a state stands however it is entered, and its time of exit does not know of it', () => {
  const m = new Machine(graph([state('idle', c('idle'), [arrow('walk', { when: [{ param: 'go', is: 'yes', value: 0 }] })]), state('walk', c('walk'), [arrow('idle', { exit: 0.5 })], { offset: 0.25 })], { parameters: { go: { type: 'trigger', value: false } } }), CLIPS);
  m.enter(0, 'walk'); near(m.now()[0].voices[0].at, 0.25);
  m.enter(0, 'idle'); m.set('go', true); m.tick(0.01);
  near(of(m.now()[0].voices, 'walk'), 0); m.tick(0.1);
  near(m.now()[0].voices.find(v => v.clip === 'walk').at, 0.35, 1e-6);
  m.tick(0.1); assert.equal(m.now()[0].voices.length, 1, 'the passage is over');
  for (let i = 0; i < 4; i += 1) m.tick(0.1);
  assert.ok(m.now()[0].voices.some(v => v.clip === 'idle'), 'half a round of its own later it leaves');
});

test('a passage told in shares lasts so much of the state as it really plays, at the speed a parameter gives it', () => {
  const at = rate => { const m = new Machine(graph([state('walk', c('walk'), [], { speedBy: 'rate' }), state('idle', c('idle'))], { parameters: { rate: { type: 'float', value: rate } } }), CLIPS); m.auto = false; m.pass(0, 'idle', { share: 0.5 }); return m.layers[0].next.long; };
  near(at(1), 0.5); near(at(2), 0.25); near(at(0), 10, 1e-6);
});
