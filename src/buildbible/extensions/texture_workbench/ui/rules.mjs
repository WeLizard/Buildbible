// What «Текстуры» knows without a page: which pictures are shown, what is said of them, sets of settings, files of a material.
// Tested by tests/test_textures_page.mjs.
import { PLAIN } from './tilekit.mjs';

const number = (x, digits = 1) => Number(x).toLocaleString('ru-RU', { maximumFractionDigits: digits });

export const TOOL = 'textures', TILE = 'texture-tile', MATERIAL = 'texture-material', UPSCALE = 'picture-upscale';
export const MODES = [['library', 'Библиотека'], ['editor', 'Редактор'], ['material', 'Комплект материала'], ['review', 'Сверка']];
/** The seven places of a material: [id, words, what it is]. */
export const SLOTS = [['basecolor', 'Цвет', 'Сама картинка поверхности'], ['normal', 'Рельеф', 'Куда смотрит каждая точка: свет ложится на выступы и впадины'], ['roughness', 'Шероховатость', 'Светлое — матовое, тёмное — блестящее'],
  ['ao', 'Затенение', 'Во впадинах темнее'], ['metallic', 'Металл', 'Белое — металл, чёрное — всё остальное'], ['height', 'Высота', 'Светлое выше, тёмное ниже'], ['emissive', 'Свечение', 'Что светится само']];
export const slotWords = id => SLOTS.find(s => s[0] === id)?.[1] || { orm: 'ORM', packed: 'Склейка карт', mask: 'Маска' }[id] || id;
export const PICTURE_FILE = /\.(png|jpe?g|webp)$/i;
export const NEW_DAYS = 3;

export const titleOf = (kinds, id) => kinds.find(k => k.id === id)?.title || '';
export const bare = name => String(name).replace(/\.[a-z0-9]{3,4}$/i, '');
/** How it is called: the name of its signature, else that of its file without «_basecolor». */
export const calledOf = e => e.meta?.title || bare(e.name).replace(/[ _-](?:base[ _-]?colou?r|albedo|diffuse|diff)$/i, '');
/** The name of a copy: with a number at its end, within the 80 letters a title may have. */
export const another = (title, more = ' 2') => `${title.slice(0, 80 - more.length)}${more}`;
export const isNew = (e, now = Date.now()) => Boolean(e.at) && now - Date.parse(e.at) < NEW_DAYS * 86400000;
/** Nothing is known of it: neither he nor the words of its name say where it goes. */
export const isRaw = e => !e.signed && !e.surfaces.length && !e.material;

/** Where the file of an entry lies: things made here and files of the cards of things are kept by BuildBible, the others are the project's own. */
export const rootOf = e => (e.pack || e.own ? 'companion' : 'product');
export const pathOf = path => String(path).replace(/^(companion|product):/, '');
/** Pictures the 3D window can wear; a picture that is not a map of the material is only shown. */
export const WORN = new Set([...SLOTS.map(s => s[0]), 'orm']);
/** How a surface without its own maps shines. */
const SHINE = { tile: [.32, 0], wood: [.55, 0], metal: [.38, .85], leather: [.5, 0], stone: [.7, 0], shingle: [.75, 0] };
export const shineOf = material => { const [roughness, metal] = SHINE[material] || [.9, 0]; return { roughness, metal }; };

// ---- the list -----------------------------------------------------------------------------------------------------------------------

export const NO_FILTER = { surfaces: [], materials: [], seamless: false, raw: false, own: false, relief: false, folder: '', query: '' };
/** A map of a material stands in the card of its colour, not beside it. */
export const listed = entries => entries.filter(e => !e.of);
/** What covers a surface comes first, then what nobody has sorted, then stickers, photographs and labels. */
export const ordered = entries => { const late = e => (isRaw(e) ? 1 : e.surfaces.length && e.surfaces.every(s => s === 'decor') ? 2 : 0); return [...entries].sort((a, b) => late(a) - late(b)); };
const fits = {
  surfaces: (e, f) => !f.surfaces.length || f.surfaces.some(id => e.surfaces.includes(id)),
  materials: (e, f) => !f.materials.length || f.materials.includes(e.material),
  seamless: (e, f) => !f.seamless || e.meta.seamless === true,
  raw: (e, f) => !f.raw || isRaw(e),
  own: (e, f) => !f.own || Boolean(e.own),
  relief: (e, f) => !f.relief || Boolean(e.maps?.normal || e.maps?.height),
  folder: (e, f) => !f.folder || e.folder === f.folder || e.folder.startsWith(`${f.folder}/`),
  query: (e, f) => f.query.trim().toLowerCase().split(/\s+/).every(w => !w || `${e.meta.title || ''} ${e.name} ${e.path} ${e.meta.applies_to || ''} ${e.meta.note || ''}`.toLowerCase().includes(w)),
};
/** The entries that pass every part of the filter but ``except``: beside a choice stands how many it would show. */
export const passing = (entries, filter, except = '') => entries.filter(e => Object.entries(fits).every(([name, test]) => name === except || test(e, filter)));
export function counted(entries, filter, kinds) {
  const bySurface = passing(entries, filter, 'surfaces'), byMaterial = passing(entries, filter, 'materials'), how = (list, test) => list.filter(test).length;
  return {
    surfaces: Object.fromEntries(kinds.surfaces.map(k => [k.id, how(bySurface, e => e.surfaces.includes(k.id))])),
    materials: Object.fromEntries(kinds.materials.map(k => [k.id, how(byMaterial, e => e.material === k.id)])),
    seamless: how(passing(entries, filter, 'seamless'), e => e.meta.seamless === true), raw: how(passing(entries, filter, 'raw'), isRaw),
    own: how(passing(entries, filter, 'own'), e => e.own), relief: how(passing(entries, filter, 'relief'), e => e.maps?.normal || e.maps?.height),
  };
}
export const filtered = f => f.surfaces.length + f.materials.length > 0 || f.seamless || f.raw || f.own || f.relief || Boolean(f.folder);

// ---- the size of one repeat ------------------------------------------------------------------------------------------------------------

/** Width and height of one repeat in metres: he gives the width, the height follows from the picture. ``known`` is false for the metre that is shown until he has measured. */
export function repeatOf(e) {
  const w = Number(e.meta?.tile_size_m) || 0, ratio = e.width && e.height ? e.height / e.width : 1;
  return { known: w > 0, size: [w || 1, (w || 1) * ratio] };
}
export const metres = ([w, h]) => `${number(w, 2)} × ${number(h, 2)} м`;
export const pixelsOf = e => (e.width ? `${e.width} × ${e.height}` : 'размер не прочитан');
export const bytesOf = n => (n >= 1048576 ? `${number(n / 1048576)} МБ` : `${Math.max(1, Math.round(n / 1024))} КБ`);
/** The size of a picture that hangs on the wall alone: 60 cm wide while nobody has measured it, and never taller than the wall lets it. */
export function hungSize(e) { const { known, size: [w, h] } = repeatOf(e), k = Math.min(1, 1.7 / (known ? h : h * .6), 2 / (known ? w : w * .6)) * (known ? 1 : .6); return [w * k, h * k]; }
/** Which part of the room a texture is tried on. */
export const PLACES = [['wall', 'Стены'], ['floor', 'Пол'], ['soft', 'Мебель'], ['decor', 'Наклейка']];
export const placeOf = e => (e.surfaces.length && e.surfaces.every(s => s === 'decor') ? 'decor' : e.surfaces.some(s => ['floor', 'ground'].includes(s)) && !e.surfaces.includes('wall') ? 'floor' : e.surfaces.some(s => ['fabric', 'furniture'].includes(s)) && !e.surfaces.includes('wall') ? 'soft' : 'wall');

// ---- the editor --------------------------------------------------------------------------------------------------------------------------

/** What a set of settings keeps: everything but the frame, which belongs to one picture. */
export const KEPT = ['width', 'height', 'seam_x', 'seam_y', 'blend', 'columns', 'rows', 'rotation', 'flip_x', 'flip_y', 'brightness', 'contrast', 'saturation', 'nearest'];
const set = more => ({ ...Object.fromEntries(KEPT.map(k => [k, PLAIN[k]])), ...more });
export const BUILT_IN = [
  ['tile-512', 'Плитка 512, без смешивания', set({})], ['tile-1024', 'Плитка 1024, без смешивания', set({ width: 1024, height: 1024 })],
  ['photo-1024', 'Фото поверхности 1024, края свести', set({ width: 1024, height: 1024, seam_x: true, seam_y: true })],
  ['strip-512', 'Полоса: свести только бока', set({ seam_x: true })], ['canvas-3', 'Полотно 3 × 3 из плитки 512', set({ columns: 3, rows: 3 })],
  ['pixel-64', 'Пиксель-арт 64, без сглаживания', set({ width: 64, height: 64, nearest: true })],
];
export const keptOf = s => Object.fromEntries(KEPT.map(k => [k, s[k]]));
/** ``linked``: the height follows the frame, so it does not tell one set from another. */
export const sameSet = (a, b, linked = false) => KEPT.every(k => (linked && k === 'height') || a[k] === (b[k] ?? PLAIN[k]));
/** A set of settings out of what was saved: only known names of the known kind. */
export const readSet = raw => Object.fromEntries(KEPT.filter(k => typeof raw?.[k] === typeof PLAIN[k]).map(k => [k, raw[k]]));

/** The settings a new picture opens with: the whole of it, 512 pixels on its longer side. A finished tile (``whole``) keeps its own size. */
export function opening(picture, whole = false) {
  const side = Math.max(picture.width, picture.height), k = whole ? Math.min(1, 4096 / side) : 512 / side;
  return { ...PLAIN, crop_width: picture.width, crop_height: picture.height, width: Math.max(1, Math.round(picture.width * k)), height: Math.max(1, Math.round(picture.height * k)) };
}
/** The settings a version was made with, whole again: zeros of the operation mean «as the frame is». */
export function reopened(params, picture) {
  const s = { ...PLAIN, ...Object.fromEntries(Object.entries(params || {}).filter(([k]) => k in PLAIN)) };
  s.crop_width ||= picture.width - s.x; s.crop_height ||= picture.height - s.y;
  const odd = s.rotation % 2;
  s.width ||= odd ? s.crop_height : s.crop_width; s.height ||= odd ? s.crop_width : s.crop_height;
  return s;
}
/** How wide the tile of these settings is, in pixels of the picture it is cut from. */
const across = s => (s.rotation % 2 ? s.crop_height : s.crop_width) * s.columns;
/** The width of the tile in metres, when it can be told. ``from``: the entry the picture was opened from; ``into``: the tile whose next version
 *  is made. The size of a tile that is there is only recounted, by the version that is now; undefined: it stays what he has written. */
export function metresOf({ s, picture, ref = '', from = null, into = null }) {
  const old = Number(into?.meta?.tile_size_m) || 0, round = v => Math.round(v * 1000) / 1000;
  if (into && old) {
    if (ref && ref.split('@')[0] === into.asset) return round(old * across(s) / picture.width);
    const now = into.versions?.find(v => v.now);
    return ref && now?.params && now.inputs?.image?.ref === ref ? round(old * across(s) / across(reopened(now.params, picture))) : undefined;
  }
  const given = (!into || !into.signed) && Number(from?.meta?.tile_size_m);
  return given && from.key !== into?.key ? round(given * across(s) / picture.width) : undefined;
}
/** Another width with the shape of the frame kept (and the other way round). */
export function linked(s, side, value) {
  const odd = s.rotation % 2, ratio = odd ? s.crop_height / s.crop_width : s.crop_width / s.crop_height, near = v => Math.max(1, Math.min(4096, Math.round(v)));
  return side === 'width' ? { width: value, height: near(value / ratio) } : { height: value, width: near(value * ratio) };
}
export const sideOf = value => { const n = Math.round(Number(String(value).replace(',', '.'))); return Number.isFinite(n) ? Math.max(1, Math.min(4096, n)) : 0; };
export const paramsOf = s => ({ ...Object.fromEntries(Object.keys(PLAIN).map(k => [k, s[k]])), repeat: 3 });

export const clamp = (n, a, b) => Math.max(a, Math.min(b, n));

/** The frame after the pointer went from ``start`` to ``now``: ``kind`` — «move», «new» or the letters of the sides that are held. */
export function dragged(s, kind, start, now, size) {
  const dx = now.x - start.x, dy = now.y - start.y;
  if (kind === 'move') return { ...s, x: clamp(s.x + dx, 0, size.width - s.crop_width), y: clamp(s.y + dy, 0, size.height - s.crop_height) };
  if (kind === 'new') return { x: Math.min(start.x, now.x, size.width - 1), y: Math.min(start.y, now.y, size.height - 1), crop_width: Math.max(1, Math.abs(dx)), crop_height: Math.max(1, Math.abs(dy)) };
  let left = s.x, top = s.y, right = s.x + s.crop_width, bottom = s.y + s.crop_height;
  if (kind.includes('w')) left = clamp(left + dx, 0, right - 1);
  if (kind.includes('e')) right = clamp(right + dx, left + 1, size.width);
  if (kind.includes('n')) top = clamp(top + dy, 0, bottom - 1);
  if (kind.includes('s')) bottom = clamp(bottom + dy, top + 1, size.height);
  return { x: left, y: top, crop_width: right - left, crop_height: bottom - top };
}

// ---- files -------------------------------------------------------------------------------------------------------------------------------------

const ofPack = f => ({ key: f.ref, pack: f, name: `${f.name}: ${f.title.toLowerCase()}`, path: f.path, ref: f.ref, where: 'companion', folder: '', surfaces: [], material: null, signed: true, meta: {}, width: f.width || null, height: f.height || null, bytes: f.size || 0, at: f.at || '' });
/** Files of the cards of things as textures: the other maps of a version stand in the card of its colour. ``files``: maps only. */
export function ofPacks(files) {
  const mine = f => `${f.thing}@${f.version}`, colours = new Map(files.filter(f => f.role === 'maps.basecolor').map(f => [mine(f), { ...ofPack(f), name: f.name, maps: {} }])), alone = [];
  for (const f of files) if (f.role !== 'maps.basecolor') { const colour = colours.get(mine(f)); if (colour) colour.maps[f.role.slice(5)] = f.path; else alone.push(ofPack(f)); }
  return [...colours.values(), ...alone];
}

/** The files of a material that lies in the library, for one archive. */
export const filesOfSet = e => [['basecolor', e.path], ...Object.entries(e.maps || {}).filter(([role]) => role !== 'mask')];
/** The description of a material (``material.json``) for an archive where its files are called otherwise. ``files``: [name in the archive, path]. */
export function renamed(text, files) {
  const told = JSON.parse(text), names = new Map(files.map(([name, path]) => [path.split('/').pop(), name]));
  told.maps = Object.fromEntries(Object.entries(told.maps).map(([role, file]) => [role, names.get(file) || null]));
  return `${JSON.stringify(told, null, 1)}\n`;
}
/** A material is counted of a picture no larger than this (textures.py says the same). */
export const COUNTED = 16_777_216;

// ---- larger ----------------------------------------------------------------------------------------------------------------------------------------

/** How many times a picture can be enlarged: the engine takes 4 megapixels and gives 8192 a side (comfy_workflow/enlarge.py). */
export const timesOf = ({ width, height }) => (width * height > 4_194_304 ? 0 : [4, 2].find(k => Math.max(width, height) * k <= 8192) || 0);

/** Finished work of the tool nobody has kept: made while the page was closed, or by an agent. ``held`` — ids of the jobs whose results lie in the library. */
export function unkept(jobs, entries, now = Date.now()) {
  const held = new Set(entries.flatMap(e => (e.versions || []).map(v => v.job)));
  return jobs.filter(j => [TILE, MATERIAL, UPSCALE].includes(j.operation) && j.status === 'preview' && !held.has(j.id) && now - Date.parse(j.at) < 2 * 86400000);
}

/** A store-only ZIP: pictures are packed already. ``files``: [name, Uint8Array]. */
export function zipped(files) {
  const table = Uint32Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
  const crc = data => { let c = 0xffffffff; for (const b of data) c = table[(c ^ b) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const parts = [], central = [];
  let at = 0;
  for (const [name, data] of files) {
    const words = new TextEncoder().encode(name), sum = crc(data), head = (extra, sign) => {
      const h = new DataView(new ArrayBuffer(extra ? 46 : 30));
      let p = 0;
      const u16 = v => { h.setUint16(p, v, true); p += 2; }, u32 = v => { h.setUint32(p, v, true); p += 4; };
      u32(sign); if (extra) u16(20); u16(20); u16(0x0800); u16(0); u16(0); u16(0x21); u32(sum); u32(data.length); u32(data.length); u16(words.length); u16(0);
      if (extra) { u16(0); u16(0); u16(0); u32(0); u32(at); }
      return new Uint8Array(h.buffer);
    };
    central.push(head(true, 0x02014b50), words);
    const local = head(false, 0x04034b50);
    parts.push(local, words, data);
    at += local.length + words.length + data.length;
  }
  const size = central.reduce((n, p) => n + p.length, 0), end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true); end.setUint32(12, size, true); end.setUint32(16, at, true);
  return [...parts, ...central, new Uint8Array(end.buffer)];
}
