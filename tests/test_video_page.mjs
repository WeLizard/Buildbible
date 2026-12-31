// «Видео и GIF»: what the page counts by itself (extensions/video_gif/ui/rules.mjs, gif.mjs).
import assert from 'node:assert/strict';
import test from 'node:test';

const R = await import('../src/buildbible/extensions/video_gif/ui/rules.mjs');
const { decodeLZW, parseGIF } = await import('../src/buildbible/extensions/video_gif/ui/gif.mjs');

const film = { kind: 'film', bytes: 5 * 1048576, width: 1280, height: 720, seconds: 8, fps: 24, codec: 'h264', sound: true };
const gif = { kind: 'gif', bytes: 40000, width: 320, height: 240, seconds: .75, count: 4, codec: 'gif', sound: false };
const all = f => ({ from: 0, to: f.seconds });
const pictures = (...ms) => ms.map((v, i) => ({ file: `frames/f${i}.png`, ms: v, on: true }));

test('sizes and moments are told in words', () => {
  assert.deepEqual([900, 500000, 1048576 * 3.456, 1048576 * 42.31].map(R.weight), ['1 КБ', '0,48 МБ', '3,46 МБ', '42,3 МБ']);
  assert.deepEqual([0, 1.24, 59.96, 125.5, -1].map(R.moment), ['0:00,0', '0:01,2', '1:00,0', '2:05,5', '0:00,0']);
  assert.deepEqual(R.factsOf(film), ['5 МБ', '0:08,0', '1280×720', '24 кадр/с', 'H.264', 'со звуком']);
  assert.deepEqual(R.factsOf(gif), ['39 КБ', '0:00,8', '320×240', 'кадров 4', 'GIF']);
  assert.deepEqual([[100, 21], [100, 100], [100, 120], [100, 250], [0, 5]].map(([a, b]) => R.saving(a, b)), ['меньше на 79 %', 'столько же', 'больше на 20 %', 'больше в 2,5 раза', '']);
});

test('only what the source can give is offered', () => {
  assert.deepEqual(R.heights(film).map(([v]) => v), [0, 480, 360, 240]);
  assert.deepEqual(R.rates(film, 'squeeze').map(([v]) => v), [0, 15, 12, 10], 'not more than the film has');
  assert.equal(R.rates(film, 'frames')[0][1], 'Каждый кадр, 24');
  assert.ok(R.rates({ ...film, fps: 60 }, 'gif').every(([v]) => v <= 24));
  assert.ok(R.fits('Ролик.MP4') && R.fits('кадры.zip') && !R.fits('модель.glb'));
});

test('what he has chosen stands among the choices, or it would be asked for unseen', () => {
  const large = { ...film, height: 2160, fps: 120 }, values = list => list.map(([v]) => v);
  assert.deepEqual(values(R.heights(large, 480)), [0, 1440, 1080, 720, 480], 'the four usual ones end above it');
  assert.deepEqual(values(R.heights(large, 360)), [0, 1440, 1080, 720, 480, 360]);
  assert.deepEqual(values(R.heights(film, 1080)), [0, 480, 360, 240], 'larger than the source: as it is');
  assert.deepEqual(values(R.rates(large, 'squeeze', 10)), [0, 60, 30, 24, 15, 10]);
  assert.equal(R.orderOf('squeeze', { ...R.START.squeeze, height: 360 }, large, all(large)).height, 360);
});

test('an animation is asked for no more pictures than it can show', () => {
  const fast = { ...film, fps: 60 };
  assert.equal(R.rates(fast, 'gif')[0][1], 'Как можно чаще, 50');
  assert.equal(R.rates(fast, 'frames')[0][1], 'Каждый кадр, 60');
  assert.deepEqual([R.paceOf('gif', 0, fast), R.paceOf('frames', 0, fast), R.paceOf('gif', 12, fast), R.paceOf('gif', 0, film)], [50, 0, 12, 0]);
  assert.match(R.refusalOf('gif', { ...R.START.gif, fps: 0 }, { ...fast, seconds: 13 }, { from: 0, to: 13 }), /650 кадров/);
});

test('a film whose pictures come at uneven moments', () => {
  const uneven = { ...film, seconds: 2, fps: 6, count: 12, uneven: true }, ms = [100, 100, 100, 200, 500, 40, 40, 40, 380, 400, 100];
  assert.equal(R.factsOf(uneven)[3], 'в среднем 6 кадр/с');
  assert.equal(R.rates(uneven, 'frames')[0][1], 'Каждый кадр');
  assert.equal(R.countOf(uneven, { from: .7, to: 1.1 }, 0, ms), 4, 'the one that stands at the beginning is counted');
  assert.equal(R.countOf(uneven, { from: 0, to: 2 }, 3, ms), 6);
  assert.equal(R.countOf(uneven, { from: 0, to: 1 }, 0), 6, 'a long film is not counted picture by picture');
});

test('a still PNG is told from a moving one before it is taken', async () => {
  const file = words => new Blob([words]);
  assert.equal(await R.moves(file('\x89PNG....IHDR....acTL....IDAT....')), true);
  assert.equal(await R.moves(file('\x89PNG....IHDR....IDAT..acTL')), false);
});

test('what was made of ticked pictures begins with the first of them', () => {
  const set = { params: { from_s: 1, to_s: 3, fps: 0 }, frames: [1, 1.4, 1.5, 2.9].map(t => ({ t })) };
  assert.equal(R.beginsAt({ from_s: 1, to_s: 3, fps: 0, picks: [[2, 80]] }, film, set), 1.5);
  assert.equal(R.beginsAt({ from_s: 1, to_s: 3, fps: 10, picks: [[5, 80]] }, film, set), 1.5, 'of other pictures: by their pace');
  assert.deepEqual([R.beginsAt({ from_s: 2 }, film), R.beginsAt({ picks: [[0, 80], [4, 80]] }, film)], [2, 0]);
});

test('the whole of a source is asked without its ends', () => {
  assert.deepEqual(R.stretchOf(all(film), film.seconds), { from_s: 0, to_s: 0 });
  assert.deepEqual(R.stretchOf({ from: 1.23456, to: 8 }, 8), { from_s: 1.235, to_s: 0 });
  assert.deepEqual(R.stretchOf({ from: 0, to: 2.5 }, 8), { from_s: 0, to_s: 2.5 });
});

test('how many pictures come out', () => {
  assert.equal(R.countOf(film, all(film), 0), 192);
  assert.equal(R.countOf(film, { from: 1, to: 3 }, 12), 24);
  assert.equal(R.countOf(film, { from: 1, to: 3 }, 60), 48, 'a film gives no more than it has');
  assert.equal(R.countOf(gif, all(gif), 0), 4);
  assert.equal(R.countOf(gif, { from: .2, to: .75 }, 0), null, 'without the delays it is not known');
  assert.equal(R.countOf(gif, { from: .2, to: .75 }, 0, [100, 200, 50, 400]), 3);
  assert.equal(R.countOf(gif, { from: .3, to: .35 }, 0, [100, 200, 50, 400]), 1);
});

test('an order of each mode', () => {
  const squeeze = { ...R.START.squeeze, height: 480, fps: 15 };
  assert.deepEqual(R.orderOf('squeeze', squeeze, film, { from: 1, to: 4 }), { from_s: 1, to_s: 4, height: 480, fps: 15, sound: true, crf: 23 });
  assert.deepEqual(R.orderOf('squeeze', { ...squeeze, by: 'limit', limit: 7, height: 1080 }, film, all(film)), { from_s: 0, to_s: 0, height: 0, fps: 15, sound: true, max_mib: 7 }, 'a height above the own one is «как есть»');
  assert.deepEqual(R.orderOf('frames', { height: 0, fps: 6 }, film, all(film)), { from_s: 0, to_s: 0, height: 0, fps: 6 });
  assert.deepEqual(R.orderOf('gif', { ...R.START.gif, kind: 'png' }, film, all(film)), { from_s: 0, to_s: 0, height: 480, fps: 12, loop: 0, kind: 'png' }, 'colours are of a GIF only');
});

test('the ticked pictures are asked by the stretch they were taken from, not by the one on the screen', () => {
  const frames = pictures(80, 80, 200); frames[1].on = false;
  const set = { params: { from_s: 2, to_s: 5, fps: 12, height: 240 }, frames };
  const asked = R.orderOf('gif', { ...R.START.gif, of: 'picks', height: 0 }, film, { from: 0, to: 1 }, set);
  assert.deepEqual([asked.from_s, asked.to_s, asked.fps, asked.height, asked.picks], [2, 5, 12, 0, [[0, 80], [2, 200]]]);
  assert.equal(R.orderOf('gif', { ...R.START.gif, of: 'picks' }, film, all(film)).picks, undefined, 'no pictures yet: the stretch');
});

test('why a work cannot be ordered', () => {
  const say = (mode, form, f = film, range = all(f || film), set = null) => R.refusalOf(mode, { ...R.START[mode], ...form }, f, range, set);
  assert.match(say('squeeze', {}, null), /Выберите/);
  assert.equal(say('squeeze', {}), '');
  assert.match(say('squeeze', { by: 'limit', limit: 0 }), /мегабайт/);
  assert.match(say('squeeze', {}, { ...gif, kind: 'pictures' }), /собирается GIF/);
  assert.match(say('frames', { fps: 0 }, { ...film, seconds: 60 }), /1440 кадров, а можно до 600/);
  assert.match(say('frames', { fps: 0 }, { ...film, seconds: 0 }), /сколько он длится/);
  assert.match(say('gif', { of: 'picks' }), /разберите/);
  assert.match(say('gif', { of: 'picks' }, film, all(film), { params: {}, frames: R.ticked(pictures(80, 80), 'none') }), /хотя бы один/);
  assert.equal(say('gif', { of: 'picks' }, film, all(film), { params: {}, frames: pictures(80) }), '');
});

test('delays and ticks', () => {
  assert.deepEqual(['80', 84, '5', '99999999', '', 'а'].map(R.delayOf), [80, 80, 20, 60000, null, null]);
  const second = R.ticked(R.ticked(pictures(10, 20, 30, 40, 50), 'second'), 'second');
  assert.deepEqual(second.map(p => p.on), [true, false, false, false, true]);
  assert.equal(R.lengthOf(second), .06);
  assert.ok(R.ticked(second, 'all').every(p => p.on));
});

test('the archive tells its pictures and how long each stands', () => {
  const frames = pictures(100, 200, 50); frames[1].on = false;
  const { rows, manifest, timing } = R.papersOf(frames, 'ролик.mp4', 2);
  assert.deepEqual(rows, [{ file: 'frames/f0.png', t: 0, duration_ms: 100 }, { file: 'frames/f2.png', t: .1, duration_ms: 50 }]);
  assert.deepEqual(JSON.parse(manifest), { source: 'ролик.mp4', loop: 2, count: 2, frames: rows });
  assert.equal(timing, 'file;start_s;duration_ms\r\nframes/f0.png;0;100\r\nframes/f2.png;0.1;50\r\n');
});

test('only finished works of this tool are listed', () => {
  const job = (id, operation, more = {}) => ({ id, operation, status: 'preview', at: '2026-01-01', params: { from_s: 1.5 }, inputs: { video: { asset: 'film', sha: 'aa' } }, outputs: { mp4: { file: 'out/film-compressed.mp4', sha: 'bb', size: 7 }, gif: { file: 'out/film.gif', sha: 'cc' }, report: { file: 'out/frames.json', sha: 'dd' } }, ...more });
  const made = R.madeOf([job('a', 'video-compress'), job('b', 'gif-make'), job('c', 'film-frames'), job('d', 'video-compress', { status: 'failed' }), job('e', 'sound-edit'), job('f', 'gif-make', { outputs: {} })], { film: 'Мой ролик.mp4' });
  assert.deepEqual(made.map(m => [m.job, m.mode, m.path, m.folder, m.source, m.name]), [
    ['a', 'squeeze', 'jobs/a/out/film-compressed.mp4', 'jobs/a/out', 'film@aa', 'Мой ролик.mp4'], ['b', 'gif', 'jobs/b/out/film.gif', 'jobs/b/out', 'film@aa', 'Мой ролик.mp4'], ['c', 'frames', 'jobs/c/out/frames.json', 'jobs/c/out', 'film@aa', 'Мой ролик.mp4']]);
  const from = R.madeOf([job('b', 'gif-make'), job('g', 'video-compress', { inputs: { video: { job: 'b', output: 'gif', sha: 'cc' } } })])[1];
  assert.deepEqual([from.source, from.name], ['job:b/gif@cc', 'film.gif'], 'what another work has made is a source too');
});

test('a broken GIF is refused, not shown wrong', () => {
  const bytes = (...parts) => Uint8Array.from(parts.flatMap(p => (typeof p === 'string' ? [...p].map(c => c.charCodeAt(0)) : p))).buffer;
  assert.throws(() => parseGIF(bytes('\x89PNG\r\n\x1a\n')), /не GIF/);
  assert.throws(() => parseGIF(bytes('GIF89a', [1, 0, 1, 0, 0, 0, 0])), /нет завершённой/);
  assert.throws(() => parseGIF(bytes('GIF89a', [1, 0])), /обрезан/);
  assert.throws(() => parseGIF(bytes('GIF89a', [255, 255, 255, 255, 0, 0, 0])), /4 мегапикс/);
  assert.throws(() => decodeLZW(2, Uint8Array.from([0b100]), 4), /обрезаны|неполный/);
});
