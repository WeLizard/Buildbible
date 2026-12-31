import test from 'node:test';
import assert from 'node:assert/strict';

import { resolveCues, validateCues } from '../src/buildbible/extensions/effects/ui/cues.mjs';

const layer = (id, start, end) => ({ id, start, end });
const link = (from, to, edge, delay) => ({ from, to, edge, delay });
const effect = (layers, cues) => ({ duration: 3, layers, cues });
const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-10, `${actual} ≠ ${expected}`);

test('start, end and signed offsets follow a source transitively in any layer order', () => {
  const draft = effect([layer('smoke', 0, 0.6), layer('sparks', 1, 1.2), layer('hit', 0.25, 0.8)], [
    link('sparks', 'smoke', 'end', -0.02), link('hit', 'sparks', 'start', 0.13),
  ]);
  const before = structuredClone(draft);
  validateCues(draft);
  assert.deepEqual(draft, before);
  resolveCues(draft);
  const [smoke, sparks, hit] = draft.layers;
  near(sparks.start, 0.38);
  near(sparks.end, 0.58);
  near(smoke.start, 0.56);
  near(smoke.end, 1.16);
  hit.start = 0.75;
  resolveCues(draft);
  near(sparks.start, 0.88);
  near(smoke.start, 1.06);
  const compiled = structuredClone(draft);
  resolveCues(draft);
  assert.deepEqual(draft, compiled, 'another edit keeps compiled timing stable');
});

test('one node can launch several layers while source and destination retain their geometry and fades', () => {
  const first = { ...layer('a', 0.25, 0.75), fadeIn: 0.11, xStart: 2 };
  const draft = effect([first, layer('b', 0, 0.5), layer('c', 0, 0.25)], [
    link('a', 'b', 'start', 0), link('a', 'c', 'end', 0),
  ]);
  resolveCues(draft);
  assert.deepEqual(draft.layers, [first, layer('b', 0.25, 0.75), layer('c', 0.75, 1)]);
  assert.equal(first.fadeIn, 0.11);
  assert.equal(first.xStart, 2);
});

test('cycle, self-reference and two inputs fail before any edits are applied', () => {
  const layers = [layer('a', 0, 0.3), layer('b', 1, 1.5), layer('c', 1, 1.5), layer('d', 1, 1.5)];
  for (const [cues, message] of [
    [[link('a', 'b', 'end', 0), link('c', 'd', 'start', 0), link('d', 'c', 'end', 0)], /цикл/],
    [[link('a', 'a', 'start', 0)], /цикл/],
    [[link('a', 'c', 'start', 0), link('b', 'c', 'start', 0)], /одну входящую/],
  ]) {
    const draft = effect(structuredClone(layers), cues);
    const before = structuredClone(draft);
    assert.throws(() => validateCues(draft), message);
    assert.throws(() => resolveCues(draft), message);
    assert.deepEqual(draft, before);
  }
});

test('links cannot run before zero or past effect duration, even through a chain', () => {
  const layers = [layer('a', 0.25, 0.75), layer('b', 0, 0.5), layer('c', 0, 0.75)];
  for (const cues of [
    [link('a', 'b', 'start', -0.26)],
    [link('a', 'b', 'end', 0.75), link('b', 'c', 'end', 0.26)],
  ]) {
    const draft = effect(structuredClone(layers), cues);
    assert.throws(() => resolveCues(draft), /выходит за длительность/);
    assert.deepEqual(draft.layers, layers);
  }
  const exact = effect(layers, [link('a', 'b', 'start', -0.25), link('b', 'c', 'end', 1.75)]);
  resolveCues(exact);
  assert.deepEqual(exact.layers, [layer('a', 0.25, 0.75), layer('b', 0, 0.5), layer('c', 2.25, 3)]);
});

test('an authored orphan is invalid, but after a layer deletion its links are removed', () => {
  const draft = effect([layer('a', 0.25, 0.75), layer('b', 0, 0.25), layer('c', 0, 0.25)], [
    link('a', 'b', 'end', 0), link('b', 'c', 'end', 0),
  ]);
  resolveCues(draft);
  draft.layers.shift();
  const previous = structuredClone(draft.layers);
  assert.throws(() => validateCues(draft), /отсутствующий слой/);
  resolveCues(draft);
  assert.deepEqual(draft.cues, [link('b', 'c', 'end', 0)]);
  assert.deepEqual(draft.layers, previous, 'unlinked timing stays where it last played');
  validateCues(draft);
});

test('legacy effects need no graph; malformed entries or extra fields remain errors after deletion', () => {
  const layers = [layer('a', 0, 1), layer('b', 0, 0.5)];
  for (const cues of [null, {}, [null], [link('missing', 'b', ['start'], 0)],
    [link('a', 'b', 'start', '0')], [link('a', 'b', 'start', Infinity)],
    [{ ...link('a', 'b', 'start', 0), extra: 1 }],
  ]) {
    const draft = effect(layers, cues);
    assert.throws(() => validateCues(draft), /связи|Связи/);
    assert.throws(() => resolveCues(draft), /связи|Связи/);
  }
  const legacy = { duration: 3, layers };
  const snapshot = structuredClone(legacy);
  validateCues(legacy);
  resolveCues(legacy);
  assert.deepEqual(legacy, snapshot);
});
