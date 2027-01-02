// The page «Текстуры» without a browser: the filters of the library, the frame of a tile, the repeat of a pattern, the seam, sets of settings.
import assert from 'node:assert/strict';
import test from 'node:test';

import * as R from '../src/buildbible/extensions/texture_workbench/ui/rules.mjs';
import { joinEdges, periodOf, PLAIN, seamSeen, tooBig } from '../src/buildbible/extensions/texture_workbench/ui/tilekit.mjs';

const kinds = { surfaces: [{ id: 'wall', title: 'Стены' }, { id: 'floor', title: 'Пол' }], materials: [{ id: 'brick', title: 'Кирпич' }, { id: 'wood', title: 'Дерево' }] };
const entry = (name, more = {}) => ({ key: name, path: `art/${name}`, name, folder: 'art', surfaces: [], material: null, signed: false, meta: {}, width: 100, height: 50, ...more });
test('a texture is called by its signature, else by its file without the name of the map', () => {
  assert.equal(R.calledOf({ name: 'beach_sand_basecolor.png', meta: { title: 'Песок у воды' } }), 'Песок у воды');
  assert.equal(R.calledOf({ name: 'beach_sand_basecolor.png', meta: {} }), 'beach_sand');
  assert.equal(R.calledOf({ name: 'rock_color.png' }), 'rock_color');
});

const all = [entry('red.png', { surfaces: ['wall'], material: 'brick', signed: true, meta: { seamless: true, tile_size_m: 1.2, applies_to: 'камин' }, maps: { normal: 'x' } }),
  entry('red_normal.png', { of: 'art/red.png', role: 'normal' }), entry('oak.png', { surfaces: ['floor'], material: 'wood', folder: 'art/floors' }), entry('x.png'), entry('mine', { own: 'tile', surfaces: ['floor', 'wall'], material: 'wood' })];

test('the library shows materials, not their maps, and beside a choice stands how many it would show', () => {
  const list = R.listed(all);
  assert.deepEqual(list.map(e => e.name), ['red.png', 'oak.png', 'x.png', 'mine']);
  const f = { ...R.NO_FILTER, surfaces: ['wall'] };
  assert.deepEqual(R.passing(list, f).map(e => e.name), ['red.png', 'mine']);
  const n = R.counted(list, f, kinds);
  assert.deepEqual(n.surfaces, { wall: 2, floor: 2 }, 'the other surfaces do not turn to zero when one is chosen');
  assert.deepEqual([n.materials, n.seamless, n.own, n.raw, n.relief], [{ brick: 1, wood: 1 }, 1, 1, 0, 1]);
  assert.deepEqual(R.passing(list, { ...R.NO_FILTER, query: 'КАМИН red' }).map(e => e.name), ['red.png']);
  assert.deepEqual(R.passing(list, { ...R.NO_FILTER, folder: 'art/floors' }).map(e => e.name), ['oak.png']);
  assert.deepEqual(R.passing(list, { ...R.NO_FILTER, raw: true }).map(e => e.name), ['x.png']);
  assert.equal(R.filtered({ ...R.NO_FILTER, query: 'a' }), false);
});

test('maps of a thing stand in the card of its colour, version by version', () => {
  const file = (version, role, more = {}) => ({ ref: `pack:t-1@${version}/${role}.png`, thing: 't-1', name: 'Плита', title: role, version, role: `maps.${role}`, path: `companion:packages/t-1/v${version}/${role}.png`, ...more });
  const [first, second, alone] = R.ofPacks([file(1, 'normal'), file(1, 'basecolor'), file(2, 'basecolor'), file(1, 'orm'), file(3, 'height')]);
  assert.deepEqual([first.name, first.maps], ['Плита', { normal: 'companion:packages/t-1/v1/normal.png', orm: 'companion:packages/t-1/v1/orm.png' }]);
  assert.deepEqual([second.pack.version, second.maps], [2, {}]);
  assert.deepEqual([alone.name, alone.maps], ['Плита: height', undefined]);
});

test('one repeat: the width is measured, the height follows from the picture', () => {
  assert.deepEqual(R.repeatOf(all[0]), { known: true, size: [1.2, 0.6] });
  assert.deepEqual(R.repeatOf(all[3]), { known: false, size: [1, 0.5] });
  assert.deepEqual([all[0], all[2], entry('rug', { surfaces: ['fabric'] }), all[3], all[4]].map(R.placeOf), ['wall', 'floor', 'soft', 'wall', 'wall']);
});

test('surfaces come first, what nobody has sorted after them, stickers last', () => {
  const sticker = entry('cat.png', { surfaces: ['decor'] }), rug = entry('rug.png', { surfaces: ['fabric', 'decor'] });
  assert.deepEqual(R.ordered([sticker, all[3], rug, all[0]]).map(e => e.name), ['rug.png', 'red.png', 'x.png', 'cat.png']);
  assert.equal(R.placeOf(sticker), 'decor');
  assert.deepEqual(R.hungSize(sticker), [0.6, 0.3], '60 cm while nobody has measured it');
  assert.deepEqual(R.hungSize({ ...sticker, meta: { tile_size_m: 1.2 } }), [1.2, 0.6]);
  assert.deepEqual(R.hungSize({ ...sticker, meta: { tile_size_m: 8 } }).map(v => Math.round(v * 100)), [200, 100], 'no wider than the wall');
});

test('where the file of an entry lies and what a surface without maps looks like', () => {
  assert.deepEqual([all[0], all[4], { pack: {} }].map(R.rootOf), ['product', 'companion', 'companion']);
  assert.deepEqual(['companion:textures/a.png', 'art/a.png'].map(R.pathOf), ['textures/a.png', 'art/a.png']);
  assert.ok(R.shineOf('metal').metal > .5 && R.shineOf('brick').metal === 0);
  assert.deepEqual([R.slotWords('normal'), R.slotWords('packed'), R.slotWords('other')], ['Рельеф', 'Склейка карт', 'other']);
});

test('how many times a picture can be enlarged', () => {
  assert.deepEqual([[512, 512], [2048, 2048], [2048, 1024], [3000, 1000], [3000, 3000], [5000, 400]].map(([width, height]) => R.timesOf({ width, height })), [4, 4, 4, 2, 2, 0]);
});

test('finished work nobody has kept is shown for two days', () => {
  const now = Date.parse('2026-12-24T12:00:00Z'), job = (id, more = {}) => ({ id, operation: R.TILE, status: 'preview', at: '2026-12-24T10:00:00Z', ...more });
  const jobs = [job('new'), job('kept'), job('old', { at: '2026-12-20T10:00:00Z' }), job('failed', { status: 'failed' }), job('other', { operation: 'sound-edit' }), job('large', { operation: R.UPSCALE })];
  assert.deepEqual(R.unkept(jobs, [{ versions: [{ job: 'kept' }] }, {}], now).map(j => j.id), ['new', 'large']);
});

test('a set of settings is known by itself, and a height that follows the frame does not hide it', () => {
  const s = { ...PLAIN, ...R.BUILT_IN[0][2] };
  assert.equal(R.sameSet({ ...s, height: 616 }, R.BUILT_IN[0][2]), false);
  assert.equal(R.sameSet({ ...s, height: 616 }, R.BUILT_IN[0][2], true), true);
  assert.equal(R.sameSet({ ...s, blend: 33 }, R.BUILT_IN[0][2], true), false);
});

test('the frame is moved, stretched by its sides and drawn anew, never past the picture', () => {
  const s = { x: 10, y: 10, crop_width: 30, crop_height: 20 }, size = { width: 100, height: 60 }, from = { x: 20, y: 20 };
  assert.deepEqual(R.dragged(s, 'move', from, { x: 200, y: 0 }, size), { x: 70, y: 0, crop_width: 30, crop_height: 20 });
  assert.deepEqual(R.dragged(s, 'se', from, { x: 25, y: 100 }, size), { x: 10, y: 10, crop_width: 35, crop_height: 50 });
  assert.deepEqual(R.dragged(s, 'nw', from, { x: 90, y: 15 }, size), { x: 39, y: 5, crop_width: 1, crop_height: 25 });
  assert.deepEqual(R.dragged(s, 'new', { x: 50, y: 40 }, { x: 40, y: 60 }, size), { x: 40, y: 40, crop_width: 10, crop_height: 20 });
});

const image = (width, height, of) => { const data = new Uint8ClampedArray(width * height * 4); for (let y = 0, p = 0; y < height; y += 1) for (let x = 0; x < width; x += 1, p += 4) { const v = of(x, y); data[p] = data[p + 1] = data[p + 2] = v; data[p + 3] = 255; } return { width, height, data }; };
const noise = (x, y) => ((x * 7919 + y * 104729) % 17);

test('the repeat of a wall of bricks is two rows high: every second row is shifted', () => {
  const wall = image(260, 200, (x, y) => (y % 20 < 3 || (x + 26 * (Math.floor(y / 20) % 2)) % 52 < 3 ? 60 : 180) + noise(x, y));
  assert.equal(periodOf(wall, wall, 'x'), 52);
  assert.equal(periodOf(wall, wall, 'y'), 40);
  assert.equal(periodOf(image(200, 200, () => 90), image(200, 200, () => 90), 'x'), null, 'one colour repeats nowhere for sure');
  let seed = 1; const rand = () => (seed = seed * 48271 % 2147483647) % 256;
  const random = image(200, 200, rand);
  assert.equal(periodOf(random, random, 'x'), null);
});

test('joined edges close the seam', () => {
  const slope = image(64, 48, x => x * 4);
  assert.equal(seamSeen(slope), true);
  joinEdges(slope, 'x', 20);
  assert.equal(seamSeen(slope), false);
});

test('a version opens in the editor with its own settings', () => {
  const picture = { width: 1000, height: 500 };
  assert.deepEqual([R.opening(picture).width, R.opening(picture).height, R.opening(picture).crop_width], [512, 256, 1000]);
  const s = R.reopened({ x: 100, crop_width: 0, crop_height: 200, width: 0, height: 0, rotation: 1, repeat: 3, strange: 1 }, picture);
  assert.deepEqual([s.crop_width, s.crop_height, s.width, s.height], [900, 200, 200, 900]);
  assert.equal('strange' in s || 'repeat' in s, false);
  assert.deepEqual(R.linked({ ...PLAIN, crop_width: 400, crop_height: 200 }, 'width', 100), { width: 100, height: 50 });
  assert.deepEqual(R.linked({ ...PLAIN, crop_width: 400, crop_height: 200, rotation: 1 }, 'width', 100), { width: 100, height: 200 });
  assert.deepEqual(['12,6', 'x', '9000', '-3'].map(R.sideOf), [13, 0, 4096, 1]);
  assert.deepEqual(R.readSet({ width: 64, seam_x: 'yes', nearest: true, x: 5 }), { width: 64, nearest: true });
  assert.ok(R.BUILT_IN.every(([, , set]) => !tooBig(set)));
  assert.match(tooBig({ ...PLAIN, width: 2048, height: 2048, columns: 4, rows: 2 }), /16 Мп/);
  const whole = p => { const o = R.opening(p, true); return [o.width, o.height]; };
  assert.deepEqual([whole(picture), whole({ width: 8192, height: 4096 })], [[1000, 500], [4096, 2048]], 'a finished tile is not made smaller by being opened');
});

test('the width of a tile in metres goes along with the frame, and a signature is not guessed over', () => {
  const picture = { width: 1000, height: 500 }, s = { ...PLAIN, crop_width: 500, crop_height: 250, columns: 1 }, wall = { key: 'wall', meta: { tile_size_m: 2 } };
  const tile = (meta, more = {}) => ({ key: 'asset:t', asset: 't', signed: Boolean(Object.keys(meta).length), meta, versions: [{ now: true, params: { crop_width: 500, crop_height: 250, columns: 1 }, inputs: { image: { ref: 'wall@1' } } }], ...more });
  assert.equal(R.metresOf({ s, picture, from: wall }), 1, 'half of the picture');
  assert.equal(R.metresOf({ s: { ...s, columns: 3 }, picture, from: wall }), 3);
  assert.equal(R.metresOf({ s: { ...s, rotation: 1 }, picture, from: wall }), .5, 'a turned tile is as wide as its frame was high');
  assert.equal(R.metresOf({ s, picture, from: { key: 'x', meta: {} } }), undefined);
  const his = tile({ tile_size_m: 1.4 });  // he has corrected what was counted
  assert.equal(R.metresOf({ s, picture, ref: 'wall@1', from: wall, into: his }), 1.4);
  assert.equal(R.metresOf({ s: { ...s, crop_width: 250 }, picture, ref: 'wall@1', from: wall, into: his }), .7);
  assert.equal(R.metresOf({ s, picture, ref: 'other@1', from: wall, into: his }), undefined, 'cut from something else: nothing is known, his size stays');
  assert.equal(R.metresOf({ s, picture, ref: 't@9', from: his, into: his }), .7, 'half of the tile itself');
  assert.equal(R.metresOf({ s, picture, ref: 'wall@1', from: wall, into: tile({ note: 'a' }) }), undefined, 'he has signed it without a size');
});

test('the name of a copy fits', () => {
  assert.equal(R.another('Кирпич'), 'Кирпич 2');
  assert.equal(R.another('я'.repeat(80), ' ×4'), `${'я'.repeat(77)} ×4`);
});

test('in an archive the description names the files that lie beside it', () => {
  const files = [['brick_basecolor.png', 'textures/materials/brick/v2/basecolor.png'], ['brick_normal.png', 'textures/materials/brick/v2/normal.png']];
  const told = JSON.parse(R.renamed(JSON.stringify({ id: 'brick', maps: { basecolor: 'basecolor.png', normal: 'normal.png', emissive: null } }), files));
  assert.deepEqual(told, { id: 'brick', maps: { basecolor: 'brick_basecolor.png', normal: 'brick_normal.png', emissive: null } });
});

test('an archive is read by everybody: sizes, sums and places are right', () => {
  const parts = R.zipped([['цвет.png', new TextEncoder().encode('123456789')], ['b.json', new Uint8Array([1])]]), whole = Buffer.concat(parts.map(p => Buffer.from(p)));
  assert.equal(whole.readUInt32LE(0), 0x04034b50);
  assert.equal(whole.readUInt32LE(14), 0xcbf43926, 'the check sum of «123456789»');
  const end = whole.length - 22, start = whole.readUInt32LE(end + 16);
  assert.deepEqual([whole.readUInt32LE(end), whole.readUInt16LE(end + 10), whole.readUInt32LE(start)], [0x06054b50, 2, 0x02014b50]);
  const name = whole.readUInt16LE(start + 28), second = start + 46 + name;
  assert.equal(whole.readUInt32LE(whole.readUInt32LE(second + 42)), 0x04034b50);
});
