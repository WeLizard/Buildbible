// «Лицо из видео»: what the page counts by itself (extensions/face_video/ui/rules.mjs).
import assert from 'node:assert/strict';
import test from 'node:test';

const R = await import('../src/buildbible/extensions/face_video/ui/rules.mjs');
const { still, groupOf } = await import('../src/buildbible/extensions/face_video/ui/edit.mjs');
const { ARKIT, FEELINGS } = await import('../src/buildbible/extensions/motion_studio/ui/bench/facelang.mjs');
const { shapeTitle } = await import('../src/buildbible/extensions/motion_studio/ui/bench/faces.mjs');

const FPS = 20;
/** A track of a second a row: {channel: [value at every frame]}. */
function track(n, courses = {}, head = null) {
  const data = Array.from({ length: n * ARKIT.length }, (_, k) => courses[ARKIT[k % ARKIT.length]]?.[Math.floor(k / ARKIT.length)] ?? 0);
  return { fps: FPS, n, channels: ARKIT, data, head: head || new Array(n * 3).fill(0) };
}
const hill = (n, at, v, wide = 3) => Array.from({ length: n }, (_, i) => Math.max(0, v * (1 - Math.abs(i - at) / wide)));

test('every channel of the face has its row, and the head has one', () => {
  const rows = new Set(R.ROWS.map(r => r[0])), t = track(4);
  for (const c of ARKIT) assert.ok(rows.has(groupOf(c)), c);
  assert.equal(R.ROWS.flatMap(([g]) => R.channelsOf(t, g)).length, ARKIT.length + 3);
  assert.deepEqual(R.channelsOf({ ...t, head: undefined }, 'head'), [], 'a track of a voice has no head');
});

test('where a face is lively and where it goes farthest', () => {
  const blink = hill(60, 20, 1, 3).map((v, i) => Math.max(v, hill(60, 30, .8, 3)[i])), t = track(60, { eyeBlinkLeft: blink, eyeLookUpLeft: hill(60, 50, .1) }), life = R.lifeOf(t, 'eyes');
  assert.deepEqual(R.topsOf(life, FPS).map(k => [k.t, k.c]), [[1, 'eyeBlinkLeft'], [1.5, 'eyeBlinkLeft']], 'a look that is hardly seen is no top');
  const spans = R.spansOf(life, FPS);
  assert.equal(spans.length, 2);
  assert.ok(spans[0][0] <= 1 && spans[0][1] > 1 && spans[1][0] < 1.5);
  assert.deepEqual(R.spansOf(R.lifeOf(track(60), 'eyes'), FPS), []);
});

test('what the reader has not seen is told, and the next stretch of it is found', () => {
  const t = { ...track(100), unseen: [[20, 40], [70, 76]] };
  assert.deepEqual(R.unseenOf(t), [[1, 2], [3.5, 3.8]]);
  assert.deepEqual([19, 20, 39, 40, 71].map(i => R.isUnseen(t, i)), [false, true, true, false, true]);
  assert.equal(R.unseenWords(t).words, 'Не видно лица: 1,3 с');
  assert.ok(R.unseenWords(t).title.startsWith('0:01,00–0:02,00, 0:03,50–0:03,80.'));
  assert.deepEqual([0, 1, 2, 3.5, 4.9].map(at => R.nextUnseen(t, at)), [1, 3.5, 3.5, 1, 1], 'after the last one comes the first');
  assert.deepEqual([R.unseenWords(track(9)), R.unseenWords(null), R.nextUnseen(track(9), 0), R.isUnseen(track(9), 3)], [null, null, null, false]);
});

test('a course that has not come back by the end still has its top, one that stands from the start has not', () => {
  const up = Array.from({ length: 40 }, (_, i) => Math.min(1, Math.max(0, (i - 20) / 10)));
  assert.deepEqual(R.topsOf(R.lifeOf(track(40, { jawOpen: up }), 'mouth'), FPS).map(k => k.t), [1.5]);
  assert.deepEqual(R.topsOf(R.lifeOf(track(40, { jawOpen: new Array(40).fill(.5) }), 'mouth'), FPS), []);
});

test('the head is measured in degrees, both ways', () => {
  const t = track(40, {}, Array.from({ length: 120 }, (_, k) => (k % 3 === 0 ? -hill(40, 20, 24, 8)[Math.floor(k / 3)] : 0))), [top] = R.topsOf(R.lifeOf(t, 'head'), FPS);
  assert.deepEqual([top.t, top.c, Math.round(top.v * 100)], [1, 'headYaw', 80]);
  assert.equal(R.valueWords('headYaw', -12.4), '−12°');
  assert.equal(R.valueWords('jawOpen', .624), '62 %');
});

test('a face is called by the feeling it looks like, a calm one by none', () => {
  const at = shapes => R.feelingAt(track(9, Object.fromEntries(Object.entries(shapes).map(([c, v]) => [c, new Array(9).fill(v)]))), 4, FEELINGS);
  for (const id of ['joy', 'surprise', 'anger', 'sadness']) { const f = FEELINGS.find(x => x.id === id), seen = at(f.shapes); assert.equal(seen?.id, id); assert.ok(seen.share > .95 && seen.share < 1.0001); }
  assert.equal(at({}), null);
  assert.equal(at(Object.fromEntries(ARKIT.map(c => [c, .05]))), null, 'a little of everything is noise');
  assert.equal(at({ jawLeft: 1 }), null, 'it looks like none of them');
});

test('two sides of a face are one line, and two eyes look one way', () => {
  assert.equal(R.pairOf('mouthSmileLeft'), 'mouthSmileRight');
  assert.equal(R.pairOf('eyeLookInLeft'), 'eyeLookOutRight');
  for (const c of ['jawLeft', 'mouthRight', 'jawOpen', 'headYaw']) assert.equal(R.pairOf(c), '');
  const t = track(20, { mouthSmileRight: hill(20, 10, .9), jawOpen: hill(20, 10, .4) }), both = R.linesOf(t, 'mouth', true, shapeTitle), each = R.linesOf(t, 'mouth', false, shapeTitle);
  assert.deepEqual([both[0].c, both[0].pair, both[0].title, both[1].title], ['mouthSmileLeft', 'mouthSmileRight', 'Улыбка', 'Рот открыт']);
  assert.equal(each[0].title, 'Улыбка, право');
  assert.equal(each.length, R.channelsOf(t, 'mouth').length);
  assert.equal(both.reduce((n, l) => n + (l.pair ? 2 : 1), 0), each.length, 'no channel is lost in a pair');
  assert.ok(R.linesOf(t, 'eyes', true, shapeTitle).some(l => l.title === 'Взгляд вправо' && l.pair === 'eyeLookOutRight'));
  assert.deepEqual(R.linesOf(t, 'head', true, shapeTitle).map(l => l.title), ['Поворот', 'Вперёд и назад', 'К плечу']);
});

test('keys: put on a frame, over the one that stands there, with the other side', () => {
  const one = R.put(still(), { c: 'mouthSmileLeft', pair: 'mouthSmileRight', t: 1.013, v: .7 }, FPS);
  assert.deepEqual(one.keys.map(k => [k.c, k.t, k.v]), [['mouthSmileLeft', 1, .7], ['mouthSmileRight', 1, .7]]);
  const wide = R.shift(one, ['mouthSmileLeft', 'mouthSmileRight'], 1, FPS, { spread: .8 }), again = R.put(wide, { c: 'mouthSmileLeft', t: 1, v: .2 }, FPS);
  assert.deepEqual(again.keys.map(k => [k.c, k.v, k.spread]), [['mouthSmileLeft', .2, .8], ['mouthSmileRight', .7, .8]], 'its reach stays, the other side too');
  assert.equal(R.keyAt(again, 'mouthSmileLeft', 1.02, FPS).v, .2);
  assert.equal(R.keyAt(again, 'mouthSmileLeft', 1.05, FPS), null);
});

test('a key is moved over another one and takes its place', () => {
  let e = R.put(R.put(still(), { c: 'jawOpen', t: 1, v: .3 }, FPS), { c: 'jawOpen', t: 2, v: .9 }, FPS);
  e = R.shift(e, ['jawOpen'], 1, FPS, { to: 2, v: .5 });
  assert.deepEqual(e.keys.map(k => [k.t, k.v]), [[2, .5]]);
  assert.deepEqual(R.drop(e, ['jawOpen'], 2, FPS).keys, []);
});

test('a key dragged past another one leaves it where it stands; by the arrows it goes round it', () => {
  const base = R.put(R.put(still(), { c: 'jawOpen', t: .1, v: .5 }, 20), { c: 'jawOpen', t: .2, v: .9 }, 20);
  // every move of a dragging is counted from the press: over the other key, then beyond it
  const over = R.shift(base, ['jawOpen'], .1, 20, { to: .2, v: .4 }), beyond = R.shift(base, ['jawOpen'], .1, 20, { to: .3, v: .4 });
  assert.deepEqual(over.keys.map(k => [k.t, k.v]), [[.2, .4]]);
  assert.deepEqual(beyond.keys.map(k => [k.t, k.v]), [[.2, .9], [.3, .4]]);
  assert.equal(R.freeFrame(base, ['jawOpen'], .15, 1, 20, 1), .25);
  assert.equal(R.freeFrame(base, ['jawOpen'], .1, -1, 20, 1), .05);
  assert.equal(R.freeFrame(base, ['jawOpen'], 1, 1, 20, 1), 1, 'there is nothing beyond the end');
  let now = 0;
  const way = R.history(base, () => now);
  for (const to of [.15, .2, .3]) { now += 5000; way.put(R.shift(base, ['jawOpen'], .1, 20, { to }), 'drag-1'); }
  way.undo();
  assert.equal(way.edit, base, 'one dragging is one step, however long it is held');
});

test('a part is made calm or held and taken back', () => {
  const e = R.turned(R.turned(still(), 'off', 'mouth'), 'off', 'brows');
  assert.deepEqual(e.off, ['brows', 'mouth']);
  assert.deepEqual(R.turned(e, 'off', 'mouth').off, ['brows']);
});

test('the way back: moves of one slider are one step, a new change cuts the way forth', () => {
  let time = 0;
  const h = R.history(still(), () => time);
  for (const calm of [.1, .2, .3]) { time += 100; h.put({ ...h.edit, calm }, 'calm'); }
  time += 5000; h.put({ ...h.edit, calm: .4 }, 'calm');
  h.undo(); assert.equal(h.edit.calm, .3); h.undo(); assert.equal(h.edit.calm, 0); assert.ok(!h.back && h.forth);
  h.redo(); time += 10; h.put({ ...h.edit, gain: 1.5 }, 'gain');
  assert.ok(!h.forth && h.edit.calm === .3); h.undo(); assert.equal(h.edit.gain, 1);
});

test('what is opened for a video: the later of the reading and the saved track, with the saved changes', () => {
  const kept = { asset: 'a-face', sha: 's2', file: 'assets/a-face/revs/s2/a.face.json', at: '2026-12-25T10:00', edit: { calm: .3, gain: 1, off: [], held: [], keys: [], of: 'a-face@s1' } };
  const read = { job: 'j-1', track: 'jobs/j-1/out/a.face.json', at: '2026-12-25T09:00' };
  const saved = R.openedOf({ read, kept });
  assert.deepEqual([saved.start, saved.file, saved.last, saved.edit.calm], ['asset:a-face@s2', 'assets/a-face/revs/s1/a.face.json', kept.file, .3]);
  assert.ok(!('of' in saved.edit) && !R.unsaved(saved, saved.edit) && R.unsaved(saved, { ...saved.edit, calm: 0 }));
  const newer = R.openedOf({ read: { ...read, at: '2026-12-25T11:00' }, kept });
  assert.deepEqual([newer.start, newer.edit.calm], ['job:j-1', .3]);
  assert.ok(R.unsaved(newer, newer.edit), 'a new reading is not kept yet');
  assert.equal(R.openedOf({ kept: { ...kept, edit: undefined } }).file, kept.file);
  assert.equal(R.openedOf({}), null);
});

test('the row of videos: the ones with work and the brought ones, the latest first', () => {
  const v = (asset, read, kept) => ({ asset, read: read && { at: read }, kept: kept && { at: kept } });
  assert.deepEqual(R.rowOf([v('old', '1'), v('none'), v('new', '1', '5'), v('mine')], ['mine']).map(x => x.asset), ['mine', 'new', 'old']);
});

test('words and marks', () => {
  assert.equal(R.clock(61.05), '1:01,05');
  assert.equal(R.clock(NaN), '0:00,00');
  assert.equal(R.pictureWords(1920, 1080, 23.976), '1080p, 23,98 к/с');
  assert.equal(R.pictureWords(720, 1280, 30), '720×1280, 30 к/с');
  assert.deepEqual(R.marksOf(0, 2), [0, .5, 1, 1.5, 2]);
  assert.ok(R.marksOf(3.2, 63.2).length <= 8);
  const near = R.closer({ from: 0, to: 10 }, 10, 2, 9);
  assert.deepEqual([near.from, near.to], [4.5, 9.5]);
  assert.deepEqual(R.closer(near, 10, .1, 9), { from: 0, to: 10 });
});

test('a look that is gone in a moment is not told, one that stays is', () => {
  const smile = FEELINGS.find(f => /улыб/i.test(f.title)), n = 60, on = (from, to) => Array.from({ length: n }, (_, i) => (i >= from && i < to ? 1 : 0));
  const courses = way => Object.fromEntries(Object.entries(smile.shapes).map(([c, v]) => [c, way.map(k => k * v)]));
  const names = way => R.feelingsOf(track(n, courses(way)), FEELINGS).map(f => f?.id || '');
  const long = names(on(20, 45)), short = names(on(20, 21));
  assert.equal(long[32], smile.id); assert.equal(long[2], ''); assert.equal(long[58], '');
  assert.deepEqual(new Set(short), new Set(['']));
  assert.equal(names(new Array(n).fill(1))[0], smile.id, 'a face that smiles from the first frame');
});

test('the row over the page: videos and tracks without a video, the latest work first', () => {
  const kept = at => ({ asset: 'x', sha: 'a', file: 'f', at }), shelf = { videos: [{ asset: 'old', name: 'old.mp4', kept: kept('2026-01-01') }, { asset: 'bare', name: 'bare.mp4' }, { asset: 'new', name: 'new.mp4', read: { at: '2026-01-05' } }], tracks: [{ asset: 'voice', at: '2026-01-03' }] };
  assert.deepEqual(R.tabsOf(shelf).map(t => t.key), ['new', 'track:voice', 'old']);
  assert.deepEqual(R.tabsOf(shelf, ['bare']).map(t => [t.key, t.kind]), [['bare', 'video'], ['new', 'video'], ['track:voice', 'track'], ['old', 'video']], 'what was brought now has no work yet and stands first');
});

test('the same changes made in another order are the same', () => {
  const key = (c, t) => ({ c, t, v: .5, spread: .25 }), a = { ...still(), off: ['brows', 'eyes'], keys: [key('jawOpen', 1), key('jawOpen', 2)] };
  assert.ok(R.sameEdit(a, { ...still(), off: ['eyes', 'brows'], keys: [key('jawOpen', 2), key('jawOpen', 1)] }));
  assert.ok(!R.sameEdit(a, { ...a, calm: .1 }));
});

test('characters are found by the name and the folder; what a face cannot play is told', () => {
  const faces = [{ name: 'Кот', path: 'art/cat/models/cat.glb' }, { name: 'Повар', path: 'art/cook/models/cook.glb' }];
  assert.deepEqual(R.headsOf(faces, ' КОТ ').map(f => f.name), ['Кот']);
  assert.deepEqual(R.headsOf(faces, 'models cook').map(f => f.name), ['Повар']);
  assert.equal(R.headsOf(faces, '').length, 2);
  assert.deepEqual([52, 40, 14].map(n => R.playsWords(n, 52).slice(0, 2)), [['Сыграет всю мимику', 'ok'], ['Сыграет 40 форм из 52', 'ok'], ['Сыграет 14 форм из 52', 'some']]);
});

test('a profile that is finished and not kept is offered, a kept one is not', () => {
  const job = (id, sha, more) => ({ id, operation: 'face-calibrate', status: 'preview', outputs: { profile: { sha } }, ...more });
  assert.deepEqual(R.waitingProfiles([job('a', '1'), job('b', '2'), job('c', '3', { status: 'failed' }), job('d', '4', { operation: 'face-track' })], [{ sha: '2' }]).map(j => j.id), ['a']);
  assert.equal(R.profileTitle('face-profile-kolya'), 'kolya');
});

test('a picture stands in the middle of its box, whole', () => {
  assert.deepEqual(R.pictureRect(400, 200, 100, 100), { x: 100, y: 0, width: 200, height: 200 });
  assert.deepEqual(R.pictureRect(200, 400, 1920, 1080), { x: 0, y: 143.75, width: 200, height: 112.5 });
});
