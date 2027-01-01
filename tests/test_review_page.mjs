// «Просмотр и оценка» without a browser: which mark holds, which files are shown and in which order, what the settings keep;
// and the numbers of the kit's player. The page itself is looked at in tools/e2e/review_board_check.py.
import assert from 'node:assert/strict';
import test from 'node:test';

import * as R from '../src/buildbible/extensions/review_board/ui/rules.mjs';
import { FRAME, endOf, framesAway, inStretch, markAt, minutes, moment, nextSpeed, restOf, soundStep, SOUND_SPEEDS, speedWords, stickTo, stretchAt, stretchOf } from '../src/buildbible/web/kit/film.mjs';
import { WHOLE, isWhole, momentsOf, pathOf, pinAt } from '../src/buildbible/web/spots.js';

const T = iso => Date.parse(iso) / 1000, DAY = '2026-01-02T12:00:00Z';
const file = (path, more = {}) => ({ root: 'product', path, name: path.split('/').pop(), size: 10, modified: T('2026-01-01T12:00:00Z'), copyOf: '', ...more });
const board = (more = {}) => ({ roots: {}, ...more, verdicts: new Map(Object.entries(more.verdicts || {})), notes: new Map(Object.entries(more.notes || {})), info: new Map(Object.entries(more.info || {})) });

test('discovery, changes to unassigned materials and answers never request a verdict by themselves', () => {
  const f = file('v/a.mp4'), said = { verdict: 'like', comment: '', updated_at: DAY }, key = 'product:v/a.mp4';
  assert.deepEqual([R.markOf(f, board()).waits, R.markOf(f, board()).reason], [false, ''], 'unassigned material');
  const rated = R.markOf(f, board({ verdicts: { [key]: said } }));
  assert.deepEqual([rated.verdict, rated.waits], ['like', false]);
  const anew = R.markOf({ ...f, modified: T(DAY) + 60 }, board({ verdicts: { [key]: said } }));
  assert.deepEqual([anew.verdict, anew.stale, anew.waits], ['', true, false]);
  assert.deepEqual(R.marksBefore(anew), [said]);
  assert.equal(R.markOf({ ...f, modified: T(DAY) + 1 }, board({ verdicts: { [key]: said } })).stale, false, 'the clocks of a disk and of the Studio differ a little');
  assert.equal(R.markOf({ ...f, modified: T(DAY) + 60 }, board({ verdicts: { [key]: { ...said, same_at: T(DAY) + 60 } } })).stale, false, 'written anew with the same contents');
  assert.equal(R.markOf({ ...f, modified: T(DAY) + 90 }, board({ verdicts: { [key]: { ...said, same_at: T(DAY) + 60 } } })).stale, true, 'and changed after that');
  const notes = at => ({ verdicts: { [key]: said }, notes: { [key]: [{ agent: 'x', observation: 'y', created_at: at }] } });
  assert.equal(R.markOf(f, board(notes('2026-01-02T12:05:00Z'))).answered, true);
  assert.equal(R.markOf(f, board(notes('2026-01-02T11:00:00Z'))).waits, false);
  assert.equal(R.markOf(f, board({ verdicts: { [key]: { ...said, verdict: '', comment: 'слова' } } })).waits, false, 'words are not a request');
  const remarked = R.markOf({ ...f, modified: T(DAY) + 60 }, board({ verdicts: { [key]: { ...said, verdict: '', remarks: [{ id: 'a', at: 1, text: 'нога' }] } } }));
  assert.deepEqual([remarked.stale, remarked.reason], [true, 'Файл изменён после ваших пометок: посмотрите новую версию'], 'remarks are of the pictures that were there');
});

test('the tiles count what they show, and what he writes on does not go away', () => {
  const files = ['a', 'b', 'c', 'd'].map((n, i) => file(`v/${n}.mp4`, { modified: T('2026-01-01T12:00:00Z') + i }));
  const b = board({ verdicts: { 'product:v/a.mp4': { verdict: 'like', updated_at: DAY }, 'product:v/b.mp4': { verdict: 'rework', updated_at: DAY } } });
  b.attention = new Map(files.slice(2).map(f => [R.keyOf(f), { bucket: 'waits' }]));
  const pick = (tile, sort = 'newest', stay) => R.selectionOf(files, b, { tile, sort, stay });
  const { counts } = pick('all');
  assert.deepEqual(counts, { all: 4, waits: 2, answers: 0, materials: 0, history: 0, none: 2, like: 1, rework: 1, dislike: 0 });
  for (const [id] of R.TILES) assert.equal(pick(id).places.length, counts[id], id);
  assert.deepEqual(pick('all').places.map(p => R.latest(p).name), ['d.mp4', 'c.mp4', 'b.mp4', 'a.mp4']);
  assert.deepEqual(pick('waits', 'name', new Set(['product:v/a.mp4'])).places.map(p => R.latest(p).name), ['a.mp4', 'c.mp4', 'd.mp4']);
});

test('versions of one result take one place, numbered in the order they were made', () => {
  const t = T('2026-01-01T12:00:00Z'), files = [file('v/x.mp4', { modified: t + 9 }), file('v/j2.mp4', { modified: t + 5 }), file('v/j1.mp4', { modified: t + 1 }), file('v/j3.mp4', { modified: t + 7 })];
  const b = board({ info: Object.fromEntries(['j1', 'j2', 'j3'].map(n => [`product:v/${n}.mp4`, { series: 'Прыжок', title: '', generator: '' }])) });
  const places = R.placesOf(files, b);
  assert.deepEqual(places.map(p => p.files.map(f => f.name)), [['x.mp4'], ['j1.mp4', 'j2.mp4', 'j3.mp4']]);
  const found = R.selectionOf(files, b, { query: 'j2', tile: 'all' });
  assert.deepEqual(found.places, [places[1]]);
  assert.equal(R.latest(found.places[0]), files[3]);
  assert.equal(found.counts.all, 1);
});

test('an old copy laid aside is a version of the file in work, not one more result', () => {
  const t = T('2026-01-01T12:00:00Z'), live = file('v/walk.mp4', { modified: t }), alone = file('v/run.mp4', { modified: t + 9 });
  const copy = file('_backup/walk.mp4', { modified: t + 50, earlierOf: 'product:v/walk.mp4' }), names = places => places.map(p => p.files.map(f => f.path));
  assert.deepEqual(names(R.placesOf([copy, alone, live], board())), [['_backup/walk.mp4', 'v/walk.mp4'], ['v/run.mp4']], 'before the file in work, though its date is later');
  assert.equal(R.placesOf([copy, live], board())[0].series, 'v/walk.mp4');
  const b = board({ info: { 'product:v/walk.mp4': { series: 'Ходьба' }, 'product:v/run.mp4': { series: 'Ходьба' } } });
  assert.deepEqual(names(R.placesOf([copy, alone, live], b)), [['_backup/walk.mp4', 'v/walk.mp4', 'v/run.mp4']], 'with the series of the file in work');
  assert.deepEqual(names(R.placesOf([copy, alone], board())), [['_backup/walk.mp4'], ['v/run.mp4']], 'the file in work is not on the screen');
  const told = R.filesOf({ video: { _backup: [{ name: 'walk.mp4', earlier_of: 'v/walk.mp4' }] } }, { id: 'product' });
  assert.equal(told.video[0].earlierOf, 'product:v/walk.mp4');
});

test('only replies to a previous mark travel with the series, without asking for another decision', () => {
  const files = ['a', 'b', 'c'].map(n => file(`v/${n}.mp4`)), [first, old, current] = files.map(R.keyOf);
  const rated = { verdict: 'like', updated_at: DAY }, reply = { created_at: '2026-01-02T12:01:00Z', observation: 'исправлено' };
  const b = board({
    info: Object.fromEntries(files.map(f => [R.keyOf(f), { series: 'Шаг' }])),
    verdicts: { [first]: rated, [old]: { ...rated, verdict: 'rework' }, [current]: rated },
    notes: { [first]: [reply], [old]: [{ created_at: DAY, observation: 'проба' }, reply], [current]: [{ created_at: DAY, observation: 'итог' }] },
  });
  const { replies, warning } = R.historyOf(files, b);
  assert.deepEqual(replies, [{ ...reply, iteration: 1, previous: false }, { ...reply, iteration: 2, previous: true }]);
  assert.equal(warning, '');
  assert.deepEqual(R.notesOf(files[2], b), b.notes.get(current));
  const options = { tile: 'waits', stay: new Set([old]) };
  const { places, counts } = R.selectionOf(files, b, options);
  assert.deepEqual(counts, { all: 1, waits: 0, answers: 2, materials: 0, history: 1, none: 0, like: 1, rework: 0, dislike: 0 });
  assert.deepEqual(places, []);
  assert.deepEqual(R.selectionOf(files, b, { tile: 'answers' }).places.map(p => R.keyOf(R.latest(p))).sort(), [first, old]);
  b.notes.get(old)[1] = { ...reply, id: "read" };
  b.readIds = new Set(["read"]);
  assert.equal(R.selectionOf(files, b, options).counts.answers, 1);
  assert.equal(R.markOf(files[1], b).verdict, 'rework');
  const writing = R.selectionOf(files, b, options, f => f === files[1]);
  assert.equal(writing.places.length, 1);
  assert.equal(writing.kept.size, 0, 'a draft on the old version must not pin the new one');
  const removed = R.selectionOf([files[0], files[1], { ...files[2], gone: {} }], b, options);
  assert.equal(removed.counts.all, 1);
  assert.equal(removed.counts.rework, 1);
  assert.equal(removed.places.length, 2, 'the removed version has a separate undo slip');
});

test('the search looks into names, folders, his words, remarks and what agents wrote', () => {
  const f = file('art/barsik/d1.mp4'), key = 'product:art/barsik/d1.mp4';
  const b = board({ info: { [key]: { title: 'Прыжок', generator: 'Engine Q', series: 'S' } }, verdicts: { [key]: { verdict: '', comment: 'хвост', updated_at: '', remarks: [{ part_title: 'Левая нога', text: 'пятка' }] } }, notes: { [key]: [{ agent: 'R', observation: 'swing', suggested_uses: ['guard'], issues: '' }] } });
  for (const q of ['прыж', 'engine q', 'barsik', 'ХВОСТ', 'левая', 'guard', '']) assert.equal(R.fits(f, b, q), true, q);
  assert.equal(R.fits(f, b, 'нет такого'), false);
});

test('the other forms of a file come with it, are searched and bring what was said of them', () => {
  const told = { video: { v: [{ name: 'walk.mp4', size: 5, modified: 9, says: 'Ролик', forms: [
    { title: 'Кадры', kind: 'image', frames: { prefix: 'v/f_', digits: 4, ext: '.png', spans: [[0, 12, 6], [20, 20, 1]], count: 4, modified: 7 }, files: [{ path: 'v/f_0000.png', size: 1, modified: 6 }] },
    { title: 'Лист', kind: 'image', files: [{ path: 'assets/s/revs/a/sheet.png', size: 1, modified: 6, root: 'companion' }] }] }] }, image: { '': [{ name: 'a.png', size: 1, modified: 2 }] } };
  const files = R.filesOf(told, { id: 'product', name: 'Игра' }), [f] = files.video;
  assert.deepEqual([f.path, files.image[0].path, files.audio], ['v/walk.mp4', 'a.png', []]);
  assert.deepEqual(R.pagesOf(f.forms[0]).map(p => p.name), ['f_0000.png', 'f_0006.png', 'f_0012.png', 'f_0020.png']);
  assert.deepEqual(R.pagesOf(f.forms[1]).map(R.keyOf), ['companion:assets/s/revs/a/sheet.png']);
  assert.equal(R.formOf(f, 'product:v/f_0006.png').title, 'Кадры');
  for (const other of ['product:v/walk.mp4', 'product:v/f_x.png', 'companion:v/f_0006.png', 'product:v/f_.png']) assert.equal(R.formOf(f, other), null, other);
  const note = (at, observation) => ({ agent: 'R', observation, created_at: at });
  const b = board({ verdicts: { 'product:v/walk.mp4': { verdict: 'like', comment: '', updated_at: DAY } }, notes: { 'product:v/f_0012.png': [note('2026-01-02T12:05:00Z', 'стопа')], 'product:v/walk.mp4': [note('2026-01-02T11:00:00Z', 'хорошо')] } });
  assert.deepEqual(R.notesOf(f, b).map(n => [n.observation, n.of]), [['хорошо', undefined], ['стопа', 'Кадры']]);
  assert.equal(R.markOf(f, b).answered, true, 'a word on a frame is a word on the work');
  for (const q of ['sheet.png', 'лист', 'стопа', 'walk']) assert.equal(R.fits(f, b, q), true, q);
});

test('a copy taken into work stays out until someone writes on it', () => {
  const own = file('v/a.mp4'), copy = file('assets/a/revs/abc/a.mp4', { root: 'companion', copyOf: 'product:v/a.mp4' }), key = R.keyOf(copy);
  assert.deepEqual(R.withoutCopies([own, copy], board()), [own]);
  assert.deepEqual(R.withoutCopies([copy], board()), [copy], 'its own file is not on the board');
  const holder = { ...own, path: 'v/holder.mp4', name: 'holder.mp4', forms: [{ title: 'Кадр', kind: 'image', files: [own] }] };
  assert.deepEqual(R.withoutCopies([holder, copy], board()), [holder], 'its own file stands behind a tab');
  assert.deepEqual(R.withoutCopies([copy], { ...board(), gone: new Map([['x', holder]]) }), [], 'its own file has just gone to the bin');
  assert.equal(R.withoutCopies([own, copy], board({ verdicts: { [key]: { verdict: '', comment: '', remarks: [{ text: 'x' }] } } })).length, 2);
  assert.equal(R.withoutCopies([own, copy], board({ notes: { [key]: [{ observation: 'x' }] } })).length, 2);
});

test('sources: the project’s own, and of the companion only what was sent', () => {
  const list = R.sourcesOf({ sources: [{ id: 'product', name: 'P' }, { id: 'gone', available: false }, { id: 'temp', name: 'T', temp: true }] });
  assert.deepEqual(list.map(s => s.id), ['product', 'temp', 'companion']);
  assert.deepEqual(R.sourcesOf(null), []);
  assert.deepEqual(R.settingsOf('companion', board()), { under: ['assets'], skip: [] });
  assert.deepEqual(list.map(s => R.isApart(s, board())), [false, true, false], 'working files of agents stand apart by themselves');
  assert.deepEqual(list.map(s => R.isApart(s, board({ roots: { temp: { under: [], skip: [], hidden: false }, product: { under: [], skip: [], hidden: true } } }))), [true, false, false]);
});

test('«Что показывать» writes down only what differs from how a source is shown by itself', () => {
  const product = { id: 'product' }, temp = { id: 'temp', temp: true }, companion = { id: 'companion' };
  const row = (source, shown, under = [], skip = []) => ({ source, shown, under, skip });
  assert.deepEqual(R.rootsAfter({ product: { under: ['x'], skip: [] }, elsewhere: { under: ['y'], skip: [] } }, [row(product, true), row(temp, false), row(companion, true, ['assets'])]), { elsewhere: { under: ['y'], skip: [] } });
  assert.deepEqual(R.rootsAfter({}, [row(product, false), row(temp, true), row(companion, true)]), { product: { under: [], skip: [], hidden: true }, temp: { under: [], skip: [], hidden: false }, companion: { under: [], skip: [], hidden: false } });
  assert.deepEqual(R.rootsAfter({}, [row(product, true, ['art'], ['art/raw'])]), { product: { under: ['art'], skip: ['art/raw'] } });
  assert.deepEqual(R.linesOf(' \\docs\\a/ \n\n b \r\n'), ['docs/a', 'b']);
});

test('folders: the freshest first, a sent file by the name it was given', () => {
  const t = 1000, sha = 'ab12cd'.padEnd(64, '0'), other = 'ff00aa'.padEnd(64, '1');
  const rows = R.foldersOf([file('old/a.mp4', { modified: t }), file('root.mp4', { modified: t + 1 }), file(`assets/jump/revs/${sha}/j.mp4`, { modified: t + 5 }), file(`assets/run/revs/${sha}/r.mp4`, { modified: t + 4 }), file(`assets/jump/revs/${other}/j.mp4`, { modified: t + 2 })]);
  assert.deepEqual(rows.map(d => d.words), ['jump (ab12cd)', 'run', 'jump (ff00aa)', '', 'old']);
  assert.equal(rows[0].name, `assets/jump/revs/${sha}`);
});

test('words of a card', () => {
  assert.deepEqual([0, 900, 23_000, 1_150_000, 25_000_000].map(R.sizeWords), ['0 Б', '900 Б', '22 КБ', '1,1 МБ', '24 МБ']);
  assert.equal(R.remarkWords({ part_title: 'Левая нога', what: 'fix', text: 'стоит на пятке' }), 'Левая нога: стоит на пятке');
  assert.equal(R.remarkWords({ part: 'tail', what: 'keep', text: '' }), 'tail: оставить как есть');
  assert.equal(R.remarkWords({ what: 'fix', text: '' }), 'Исправить');
  assert.deepEqual([{ done: true }, { done: false, fixed: {} }, { done: false }].map(R.remarkState), ['исправлено', 'вы вернули', '']);
});

test('the player: time, speed, a step of a frame', () => {
  assert.deepEqual([0, 7.4, 65, 3723, NaN, Infinity].map(minutes), ['0:00', '0:07', '1:05', '1:02:03', '0:00', '0:00']);
  assert.deepEqual([nextSpeed(1), nextSpeed(0.5), nextSpeed(0.25), nextSpeed(3)], [0.5, 0.25, 1, 1]);
  assert.equal(speedWords(0.25), '0,25x');
  assert.ok(Math.abs(framesAway(1, 2, 5) - (1 + 2 * FRAME)) < 1e-9);
  assert.deepEqual([framesAway(0, -1, 5), framesAway(5, 1, 5)], [0, 5]);
  assert.deepEqual([1, 1.5, 2, 0.5].map(s => nextSpeed(s, SOUND_SPEEDS)), [1.5, 2, 0.5, 1]);
  assert.deepEqual([1, 60, 180, 3600, NaN].map(soundStep), [0.05, 1, 3, 5, 0.05]);  // a click of a second, a song, an hour of talk
});

test('a stretch lies inside the film, in the order of the seconds, and what is shorter than a frame is none', () => {
  assert.deepEqual(stretchOf(5, 3, 10), [3, 5]);
  assert.deepEqual(stretchOf(-1, 30, 10), [0, 10]);
  assert.equal(stretchOf(3, 3.01, 10), null);
  assert.deepEqual([inStretch(4, null), inStretch(4, [3, 5]), inStretch(5.2, [3, 5]), inStretch(1, [3, 5])], [4, 4, 3, 3], 'round and round');
  assert.deepEqual(stretchAt(2, 60), [2, 4]);
  assert.deepEqual(stretchAt(59.9, 60), [58, 60], 'at the very end it still can be taken by both ends');
  assert.deepEqual(stretchAt(0, 0.1), [0, 0.1], 'a film shorter than that is taken whole');
  assert.deepEqual([3, 3.24, 62.96, NaN].map(moment), ['0:03', '0:03,2', '1:03', '0:00']);
});

test('a pull takes hold of a moment close to the hand, and the film comes back to the frame that was drawn on', () => {
  assert.equal(stickTo(3.04, [3, 9], .1), 3);
  assert.equal(stickTo(3.04, [3.1, 3], .1), 3, 'the nearest of them');
  assert.equal(stickTo(3.4, [3, null], .1), 3.4, 'none is near');
  assert.deepEqual([restOf([2, 5], 3), restOf([2, 5], 7), restOf([2, 5])], [3, 2, 2]);
});

test('of marks that lie on each other the one under the hand is pressed', () => {
  const close = [[252, 258], [256, 262]];
  assert.deepEqual([249, 254, 256.5, 258, 266].map(x => markAt(x, close)), [0, 0, 0, 1, 1]);
  assert.deepEqual([100, 121, 150].map(x => markAt(x, [[90, 200], [118, 124]])), [0, 1, 0], 'a moment inside a stretch can be pressed, and the stretch beside it');
  assert.equal(markAt(5, []), -1);
});

test('six frames tell a stretch, the one he pointed at among them', () => {
  assert.deepEqual(momentsOf([1, 6], 6), [1, 2, 3, 4, 5, 6]);
  assert.deepEqual(momentsOf([1, 6], 6, 3.4), [1, 2, 3.4, 4, 5, 6]);
  assert.deepEqual(momentsOf([1, 5], 6, 9), [1, 2, 3, 4, 5, 9], 'a place of another moment stands after them');
  assert.deepEqual(momentsOf([1, 5], 6, 0.5), [0.5, 1, 2, 3, 4, 5]);
});

test('a film that does not tell its length is sent to its end and back', () => {
  const film = Object.assign(new EventTarget(), { duration: NaN, currentTime: 0 }), end = endOf(film), happens = name => film.dispatchEvent(new Event(name));
  assert.equal(end.length, 0);
  film.duration = Infinity; film.currentTime = 1.5; happens('loadedmetadata');
  assert.deepEqual([end.length, end.now, film.currentTime > 1e6], [0, 1.5, true]);
  end.go(2.5);
  assert.equal(end.now, 2.5, 'where he went meanwhile is where it comes back to');
  film.duration = 4; happens('durationchange');
  assert.deepEqual([end.length, end.now, film.currentTime], [4, 2.5, 2.5]);
  end.go(3); happens('durationchange');
  assert.equal(film.currentTime, 3, 'once');
});

test('a ring round everything is no place, a click is a ring round its point', () => {
  assert.equal(isWhole(WHOLE), true);
  assert.equal(isWhole([[0.5, 0.5]]), false);
  assert.equal(isWhole([[0, 0], [1, 1]]), false, 'a stroke from corner to corner is a place');
  assert.match(pathOf([[100, 50]], false), /^M89,50a11,11/);
  assert.equal(pathOf([[1, 2], [3, 4], [5, 2]], true), 'M1.0,2.0L3.0,4.0L5.0,2.0Z');
  assert.deepEqual(pinAt([[0, 0], [10, 0], [10, 10]]), [10, 0]);
});

test('a new remark has a name of its own', () => {
  const names = new Set(Array.from({ length: 50 }, R.newId));
  assert.equal(names.size, 50);
  assert.ok([...names].every(n => /^[0-9a-f]{12}$/.test(n)));
});

test('a remark sent back changed is told by its own words alone', () => {
  const given = { id: 'abcdefabcdef', at: 1, until: null, text: 'слово', says: 'всё одной строкой', shot: 'a.jpg', created_at: DAY, fixed: null, spot: null };
  const sent = R.toSend(given);
  assert.equal(sent.id, given.id);
  assert.ok(!('says' in sent) && !('shot' in sent), 'what the Studio makes itself is not sent to it');
});

test('a later file in a series cannot hide a real gate and a covered mark still counts', () => {
  const files = ['first', 'later', 'unrelated'].map((n, i) => file(n + '.mp4', { modified: 100 + i }));
  const [first, later] = files.map(R.keyOf);
  const b = board({ info: { [first]: { series: 'S' }, [later]: { series: 'S' } },
    verdicts: { [later]: { verdict: 'like', updated_at: DAY } },
    attention: new Map([[first, { bucket: 'waits', token: 'a', modified: 100 }],
      [later, { bucket: 'history', protected: true, reason: 'Проверено', token: 'b' }]]) });
  const result = R.selectionOf(files, b, { tile: 'waits' });
  assert.deepEqual(result.places.map(p => R.keyOf(R.latest(p))), [first]);
  assert.equal(result.counts.materials, 1);
  assert.equal(result.counts.like, 1);
  assert.equal(R.markOf(files[1], b).protected, true);
  assert.equal(R.markOf({ ...files[0], modified: 105 }, b).waits, false);
});

test('a recording of a movement is not on the board: it is judged in «Анимация персонажа», and so is its copy', () => {
  const walk = file('shots/a01_walk_v02.mp4', { modified: 20 }), old = file('shots/a01_walk_v01.mp4', { modified: 10 }), lamp = file('props/lamp.mp4'), side = file('shots/a01_side.mp4', { modified: 40 });
  const copy = { ...file('assets/x/revs/1/walk.mp4', { modified: 30 }), root: 'companion', copyOf: R.keyOf(walk) };
  const here = { ...board(), movements: new Map([[R.keyOf(walk), { code: 'a01' }], [R.keyOf(old), { code: 'a01' }], [R.keyOf(side), { code: 'a01', open: R.keyOf(walk) }], [R.keyOf(copy), { code: 'a01', open: R.keyOf(walk) }]]) }, all = [walk, old, lamp, copy];
  assert.deepEqual(R.ofBoard(all, here).map(f => f.path), ['props/lamp.mp4']);
  assert.equal(R.ofBoard(all, here), R.ofBoard(all, here), 'the same list is not sifted anew at every painting');
  assert.deepEqual(R.movedAway(all, here), [{ code: 'a01', key: R.keyOf(walk) }], 'the copy leads to what it was made from');
  assert.deepEqual(R.movedAway([...all, side], here), [{ code: 'a01', key: R.keyOf(walk) }], 'a view that is no attempt leads to the attempt it belongs to');
  assert.deepEqual(R.movedAway(all, here, 'a01').map(m => m.code), ['a01']);
  assert.deepEqual(R.movedAway(all, here, 'walk').map(m => m.code), ['a01'], 'by the name of its file too');
  assert.deepEqual(R.movedAway(all, here, 'lamp'), []);
  const older = { ...file('assets/y/revs/1/walk.mp4', { modified: 5 }), root: 'companion', copyOf: R.keyOf(walk) }, own = board({ verdicts: { [R.keyOf(older)]: { verdict: 'rework', updated_at: '2026-01-01T00:00:00Z' } } });
  assert.deepEqual(R.withoutCopies(R.ofBoard([older, lamp], here), here).map(f => f.path), ['props/lamp.mp4'], 'a copy of a file written over since says nothing by itself');
  assert.deepEqual(R.withoutCopies(R.ofBoard([older, lamp], { ...own, movements: here.movements }), { ...own, movements: here.movements }).map(f => f.path), [older.path, 'props/lamp.mp4'], 'with his mark on it it stays before him: no other screen shows it');
  const free = { ...here, movements: new Map() };
  assert.equal(R.ofBoard(all, free), all, 'a project without movements keeps everything here');
  assert.equal(R.ofBoard(undefined, here), undefined, 'what has not been read yet stays unread');
});
