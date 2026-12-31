// The page «Звуки и музыка» and the sound part of the kit, without a browser: numbers of the wave, requests, results.
import assert from 'node:assert/strict';
import test from 'node:test';

import { freeName, stem } from '../src/buildbible/web/kit/kit.mjs';
import { blocksOf, clock, closer, columns, pieceIn, ticks } from '../src/buildbible/web/kit/wave.mjs';
import * as rules from '../src/buildbible/extensions/sound_studio/ui/rules.mjs';

test('a wave far away and close shows the same peaks', () => {
  const data = new Float32Array(100000);
  data[50000] = 0.9; data[50001] = -0.7;
  const blocks = blocksOf(data);
  for (const [from, to, width] of [[0, 100000, 100], [49900, 50100, 200], [0, 100000, 7]]) {
    const cols = columns(data, blocks, from, to, width);
    assert.equal(cols.length, width * 2);
    assert.ok(Math.abs(Math.max(...cols) - 0.9) < 1e-6 && Math.abs(Math.min(...cols) + 0.7) < 1e-6, `${from}–${to}`);
  }
  const past = columns(data, blocks, 99990, 100030, 40);
  assert.ok(past.every(v => v === 0), 'after the end there is nothing, not Infinity');
});

test('the time under the wave is round and not crowded', () => {
  assert.deepEqual(ticks(0, 3, 1040).at.slice(0, 4), [0, 0.5, 1, 1.5]);
  for (const [a, b, w] of [[0, 3, 300], [0, 3600, 800], [1.23, 1.31, 900], [0, 0.4, 320]]) {
    const { at, step } = ticks(a, b, w);
    assert.ok(at.length >= 1 && at.length <= w / 72 + 1, `${a}–${b}: ${at.length}`);
    assert.ok(at.every(t => t >= a - 1e-9 && t <= b + step * 1e-5));
  }
  assert.deepEqual([clock(0.8, 0.1), clock(3, 1), clock(65.25, 0.01), clock(59.99, 0.1), clock(-1, 1)], ['0,8 с', '3 с', '1:05,25', '1:00,0', '0 с']);
});

test('a piece is put in order and kept inside the recording', () => {
  assert.deepEqual(pieceIn(2, 1, 3), { from: 1, to: 2 });
  assert.deepEqual(pieceIn(-1, 9, 3), { from: 0, to: 3 });
  assert.deepEqual(pieceIn(2.999, 3, 3), { from: 2.98, to: 3 });
  assert.equal(pieceIn(4, 5, 3), null);
  assert.equal(pieceIn(1, 1, 3), null);
});

test('closer and farther keep the place under the pointer and stay inside', () => {
  const near = closer({ a: 0, b: 10 }, 2, 4, 10);
  assert.ok(Math.abs((4 - near.a) / (near.b - near.a) - 0.4) < 1e-9 && Math.abs(near.b - near.a - 5) < 1e-9);
  assert.deepEqual(closer({ a: 8, b: 10 }, 0.1, 9, 10), { a: 0, b: 10 });
  assert.ok(closer({ a: 0, b: 0.06 }, 9, 0.03, 10).b >= 0.05 - 1e-9);
});

test('names of files in work', () => {
  assert.equal(stem('Металлическое ведро падает.wav'), 'metallicheskoe-vedro-padaet');
  assert.equal(stem('sfx/door_01.OGG'), 'door_01');
  assert.equal(stem('…', 'sound'), 'sound');
  assert.equal(freeName('a', ['a', 'a-2']), 'a-3');
});

test('takes: the whole by words, or the chosen piece only', () => {
  const form = { kind: 'effect', prompt: ' удар ', duration: 200, takes: 2 };
  assert.deepEqual(rules.takesOrder(form, null, 0), { kind: 'effect', prompt: 'удар', takes: 2, duration: 30 });
  assert.deepEqual(rules.takesOrder(form, { from: 0.8, to: 2.1 }, 3.2), { kind: 'effect', prompt: 'удар', takes: 2, duration: 4, part_from: 0.8, part_to: 2.1 });
  assert.equal(rules.takesOrder(form, { from: 1, to: 2 }, 900).duration, 120);
  assert.match(rules.takesRefusal({ ...form, prompt: ' а ' }, null), /Опишите/);
  assert.match(rules.takesRefusal(form, { from: 0, to: 61 }), /минуты/);
  assert.equal(rules.takesRefusal(form, null), '');
});

test('processing: only what was changed is asked for', () => {
  const form = { ...rules.EDIT_START };
  assert.match(rules.editRefusal(form, null, 3), /Выберите/);
  assert.deepEqual(rules.editOrder({ ...form, format: 'ogg', part: 'keep' }, null), { format: 'ogg' });
  assert.deepEqual(rules.editOrder({ ...form, part: 'remove', fade_in: 0.5 }, { from: 1, to: 2 }), { part: 'remove', part_from: 1, part_to: 2, fade_in: 0.5 });
  assert.match(rules.editRefusal({ ...form, part: 'remove' }, { from: 0, to: 3 }, 3), /вырезать/i);
});

test('results: takes and processed files, and what changed in them', () => {
  const jobs = [{ id: 'j-1', operation: rules.GENERATE, status: 'preview', params: { prompt: 'дождь' }, at: 'x', outputs: { take1: { file: 'out/take_1.wav', sha: 'a' }, report: { file: 'out/report.json', sha: 'b' } } },
    { id: 'j-2', operation: rules.EDIT, status: 'failed', params: {}, outputs: {} }];
  assert.deepEqual(rules.madeSounds(jobs).map(m => [m.ref, m.path, m.title]), [['job:j-1/take1@a', 'jobs/j-1/out/take_1.wav', 'Дубль 1: дождь']]);
  const chain = [{ id: 'j-3', operation: rules.EDIT, status: 'preview', at: 'z', inputs: { sound: { job: 'j-2', output: 'sound' } }, params: {}, outputs: { sound: { file: 'out/sound.ogg', sha: 'c' } } },
    { ...jobs[1], inputs: { sound: { job: 'j-1', output: 'take1' } } }, jobs[0], { id: 'j-4', operation: 'motion', status: 'preview', params: {}, outputs: { video: { file: 'out/video.mp4', sha: 'd' } } }];
  assert.deepEqual(rules.madeSounds(chain).map(m => m.title), ['дождь, обработка', 'Дубль 1: дождь'], 'named by what it was made of; the work of other tools is not here');
  assert.equal(rules.titleOf({ operation: rules.EDIT, inputs: { sound: { asset: 'door' } }, params: {} }, 'sound'), 'door, обработка');
  const was = { seconds: 3, rate: 44100, channels: 2, lufs: -23.4, peak: -6 };
  assert.deepEqual(rules.changes({ before: was, after: { ...was, seconds: 1.25, lufs: null } }), [['Длина', '3 с', '1,25 с'], ['На слух', '−23,4 LUFS', 'тише измеримого']]);
});
