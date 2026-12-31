import test from 'node:test';
import assert from 'node:assert/strict';
import { findFiles, oneAtATime } from '../src/buildbible/extensions/motion_studio/ui/reading.mjs';

const later = () => { let done; const wait = new Promise(r => { done = r; }); return { wait, done }; };
const turn = () => new Promise(r => { setTimeout(r); });

test('asked again while it reads, it reads once more after, never beside', async () => {
  const runs = []; let beside = 0, most = 0;
  const read = oneAtATime(() => 1, async () => { most = Math.max(most, beside += 1); const one = later(); runs.push(one); await one.wait; beside -= 1; });
  let first = false, second = false;
  read().then(() => { first = true; }); read().then(() => { second = true; }); read();
  assert.equal(runs.length, 1);
  assert.equal(read.busy(), true);
  runs[0].done(); await turn();
  assert.deepEqual([runs.length, first, second], [2, false, false], 'whoever asked after a change waits for the reading that saw it');
  runs[1].done(); await turn();
  assert.deepEqual([runs.length, first, second, most, read.busy()], [2, true, true, 1, false]);
  read(); assert.equal(runs.length, 3);
});

test('another project does not wait for the one that was left', async () => {
  let era = 1; const runs = [];
  const read = oneAtATime(() => era, () => { const one = later(); runs.push([era, one]); return one.wait; });
  read(); read(); era = 2;
  assert.equal(read.busy(), false);
  read();
  assert.deepEqual(runs.map(r => r[0]), [1, 2]);
  runs[0][1].done(); await turn();
  assert.deepEqual(runs.map(r => r[0]), [1, 2], 'the left project is not read again');
  assert.equal(read.busy(), true);
});

test('a failed reading does not hold the next one', async () => {
  let n = 0;
  const read = oneAtATime(() => 1, async () => { n += 1; throw Error('нет связи'); });
  await assert.rejects(read()); await assert.rejects(read());
  assert.equal(n, 2);
});

const sources = [{ id: 'product', name: 'Игра' }, { id: 'temp', temp: true }];
const at = (source, path) => ({ source, path, name: path.split('/').pop() });

test('a part of a folder is never passed off as the whole of it', async () => {
  const before = [at('product', 'a/one.glb'), at('product', 'a/two.glb'), at('temp', 'old.glb')];
  const got = await findFiles(sources, before, async s => s.id === 'product' ? { files: [{ path: 'a/new.glb' }, { path: 'a/one.glb' }], truncated: true, stopped: true } : { files: [] });
  assert.deepEqual(got.files.map(f => f.source + ':' + f.path), ['product:a/new.glb', 'product:a/one.glb', 'product:a/two.glb']);
  assert.deepEqual(got.unread, ['Папка «Игра» прочитана не до конца: компьютер занят']);
  const shut = await findFiles(sources.slice(0, 1), before, async () => ({ files: [], truncated: false, unread: 3 }));
  assert.deepEqual([shut.files.length, shut.unread], [2, ['В папке «Игра» не открылись вложенные папки: 3']]);
});

test('a folder with more files than an answer holds is walked whole: what is gone from it leaves the list', async () => {
  const got = await findFiles(sources.slice(0, 1), [at('product', 'gone.glb')], async () => ({ files: [{ path: 'a/new.glb' }], truncated: true, stopped: false, unread: 0 }));
  assert.deepEqual([got.files.map(f => f.path), got.unread, got.large], [['a/new.glb'], [], 'В папке «Игра» файлов очень много: здесь 1 самых новых.']);
});

test('a folder that did not answer keeps its files and is named; a whole answer leaves only what is there', async () => {
  const before = [at('product', 'gone.glb'), at('temp', 'kept.glb')];
  const got = await findFiles(sources, before, async s => { if (s.id === 'temp') throw Error('диск отключён'); return { files: [{ path: 'a/one.glb', size: 5, modified: 7 }], truncated: false }; });
  assert.deepEqual(got.files, [{ source: 'product', temp: false, path: 'a/one.glb', name: 'one.glb', size: 5, modified: 7 }, before[1]]);
  assert.deepEqual(got.unread, ['Папка «temp» не прочитана: диск отключён']);
  assert.deepEqual((await findFiles(sources, before, async () => ({ files: [] }))).unread, []);
});
