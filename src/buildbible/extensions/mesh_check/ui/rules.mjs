// What the page «Проверка модели» says of a model: its state, its count against the budget, its size against the card and its maps.
// Nothing here touches the document (tests/test_mesh_check_page.mjs).

const num = (n, digits = 0) => Number(n).toLocaleString('ru-RU', { maximumFractionDigits: digits });
const plural = (n, ...forms) => globalThis.BBWords.plural(n, ...forms);
export const fileOf = path => String(path || '').split('/').pop();
/** Confirm the server opened exactly the requested dossier source or accepted package. */
export function openedCardModel(request, exact) {
  if (!request || !exact || exact.thing !== request.card || exact.sha256 !== request.sha256 ||
      (request.role && exact.role !== request.role)) return null;
  const source = String(request.path || '').startsWith('product:');
  const expected = source ? request.path.slice('product:'.length) : '';
  const safe = path => typeof path === 'string' && path.split('/').every(part => part && part !== '.' && part !== '..' && !/[\\:]/.test(part));
  if (source) return exact.root === 'product' && exact.path === expected && safe(exact.path) && /\.glb$/i.test(exact.path)
    ? { root: 'product', path: exact.path, source: true } : null;
  return exact.root !== 'product' && /^packages\/[a-z0-9-]+\/v[1-9][0-9]*\/[^/\\:]+$/i.test(exact.path || '')
    ? { root: 'companion', path: exact.path, source: false } : null;
}
const stemOf = path => fileOf(path).replace(/\.\w+$/, '').toLowerCase();

/** One of: ``ok``, ``over``, ``under`` — against the budget; ``failed`` — the file did not open, ``unmeasured``, ``empty`` — no meshes in it, ``none`` — measured, but its object has no tier. */
export function stateOf(m) {
  if (!m.measure) return 'unmeasured';
  if (m.measure.state !== 'measured') return 'failed';
  if (['ok', 'over', 'under'].includes(m.verdict.state)) return m.verdict.state;
  return m.measure.meshes === 0 ? 'empty' : 'none';
}
/** The state in words: [words, icon, hint]. */
export function stateWords(m) {
  const state = stateOf(m);
  if (state === 'unmeasured') return m.stale ? ['изменилась', 'refresh', 'Файл изменился после замера: замерьте его снова'] : ['не замерена', '', 'Замера ещё не было'];
  return { ok: ['в бюджете', 'tick', ''], over: ['больше бюджета', 'close', ''], under: ['ниже минимума', 'warn', ''],
    failed: ['не открылась', 'close', m.measure?.reason || ''], empty: ['сеток нет', '', 'В файле только скелет или движение'], none: ['нет уровня', '', m.verdict.text || m.tier?.why || ''] }[state];
}

const mapped = m => m.textures.coverage.covered.length;
const insideOf = m => m.measure?.images_inside || 0;
/** Neither a map beside the model nor a picture in the file, though it has something to put them on. Of a model that was not measured nobody knows what is inside. */
const bare = m => !mapped(m) && !insideOf(m) && !['empty', 'failed', 'unmeasured'].includes(stateOf(m));

/** The tiles over the list: [id, words, icon, hint]. The first six stand always, the others when there is something in them. */
const FILTERS = [
  ['', 'Все', '', 'Все модели проекта'], ['ok', 'В бюджете', 'tick', 'Полигонов столько, сколько разрешают правила'], ['over', 'Больше бюджета', 'close', 'Полигонов больше, чем разрешают правила'],
  ['under', 'Ниже минимума', 'warn', 'Полигонов меньше, чем правила ждут от такого объекта'], ['scale', 'Габарит не сходится', 'warn', 'Модель больше или меньше, чем написано в карточке, на четверть и сильнее'],
  ['unmeasured', 'Не замерено', '', 'Замера ещё не было, или файл с тех пор изменился'],
  ['failed', 'Не открылись', 'close', 'Замер не смог открыть файл'], ['none', 'Без уровня', '', 'Замерены, но непонятно, с каким бюджетом сравнивать'],
  ['empty', 'Без сеток', '', 'В файле только скелет или движение'], ['bare', 'Без карт', '', 'Замерены, и карт материала нет ни рядом с моделью, ни внутри файла'],
];
const ALWAYS = 6;
export const fits = (m, filter) => !filter || (filter === 'scale' ? Boolean(m.scale?.off) : filter === 'bare' ? bare(m) : stateOf(m) === filter);
const modelsOf = data => (data?.objects || []).flatMap(o => o.models);
export function filtersOf(data, chosen = '') {
  const all = modelsOf(data);
  return FILTERS.map(([id, words, icon, hint]) => ({ id, words, icon, hint, count: all.filter(m => fits(m, id)).length })).filter((f, i) => i < ALWAYS || f.count || f.id === chosen);
}
/** The models the button «Замерить незамеренные» is for: new ones, changed ones and those that did not open. */
export const waiting = data => modelsOf(data).filter(m => ['unmeasured', 'failed'].includes(stateOf(m))).length;

/** The objects with the models that suit the tile and the words: of the object's name, folder and kind, or of the model's path. */
export function shownOf(data, filter, query) {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean), out = [];
  for (const o of data?.objects || []) {
    const about = `${o.key} ${o.name} ${o.kind} ${o.role}`.toLowerCase();
    const models = o.models.filter(m => fits(m, filter) && words.every(w => about.includes(w) || m.path.toLowerCase().includes(w)));
    if (models.length) out.push({ ...o, models });
  }
  return out;
}
/** What is shown of an object with many models: all of them, or the first ones and the chosen one. */
export const FOLD = 8;
export function foldOf(models, open, chosen) {
  if (open || models.length <= FOLD) return { shown: models, hidden: 0 };
  const shown = models.filter((m, i) => i < FOLD - 2 || m.path === chosen);
  return { shown, hidden: models.length - shown.length };
}
/** The model the page opens with: the one looked at last, else the first that is over the budget, else the first of all. */
export function firstOf(data, last) {
  const all = modelsOf(data);
  return (all.find(m => m.path === last) || all.find(m => stateOf(m) === 'over') || all[0])?.path || '';
}
export function findModel(data, path) {
  for (const object of data?.objects || []) { const model = object.models.find(m => m.path === path); if (model) return { object, model }; }
  return null;
}

// ---- numbers in words -----------------------------------------------------------------------------------------

export const unitOf = data => data?.rules?.unit || 'полигонов';
export function countOf(m, unit) {
  const v = m.verdict.value;
  if (typeof v === 'number') return `${m.verdict.estimate ? '≈ ' : ''}${num(v)} ${unit}`;
  const n = m.measure?.state === 'measured' && m.measure.meshes ? m.measure.faces : null;
  return n === null ? '' : `${num(n)} ${plural(n, 'полигон', 'полигона', 'полигонов')}`;
}
/** The line of the budget: where the count, the least and the most stand on it, in hundredths of its length. */
export function gauge(v) {
  if (typeof v?.value !== 'number' || !v.max) return null;
  const whole = Math.max(v.value, v.max) || 1, at = n => Math.round(n / whole * 1000) / 10;
  return { fill: at(v.value), min: v.min ? at(v.min) : null, max: v.value > v.max ? at(v.max) : null };
}
export function tierWords(tier, unit) {
  if (!tier?.tier) return tier?.why || 'уровень бюджета не выбран';
  const how = tier.by === 'size' ? `, по габариту ${metres(tier.size_m)}${tier.size_from === 'model' ? ' самой модели' : ''}` : '';
  return `${tier.label}: ${num(tier.min)}–${num(tier.max)} ${unit}${how}`;
}
export const metres = v => (v < 1 ? `${num(v * 100, 1)} см` : `${num(v, 2)} м`);
/** «42 × 35 × 58 см» out of metres: one unit for all three sides. */
export function sizeWords(sides) {
  const small = Math.max(...sides) < 1;
  return `${sides.map(v => num(small ? v * 100 : v, small ? 1 : 2)).join(' × ')} ${small ? 'см' : 'м'}`;
}
const times = r => { const n = r < 10 ? Math.round(r * 10) / 10 : Math.round(r); return `в ${num(n, 1)} ${Number.isInteger(n) ? plural(n, 'раз', 'раза', 'раз') : 'раза'}`; };
/** The size against the card, by the longest side: [state, words], the state ``ok``, ``off`` or ''. */
export function scaleWords(object, m) {
  const s = m.scale;
  if (s) return s.off ? ['off', `${s.ratio > 1 ? `${times(s.ratio)} больше` : `${times(1 / s.ratio)} меньше`} карточки: ${metres(s.model_m)} вместо ${metres(s.card_m)}`] : ['ok', 'габарит сходится'];
  if (!object.card) return ['', 'без карточки'];
  return ['', object.card.size_m ? 'габарит не замерен' : 'в карточке нет габарита'];
}
export const statusWords = s => ({ approved: 'правила утверждены', draft: 'правила — черновик', proposed: 'правила предложены' }[s] || (s ? `правила: ${s}` : ''));
/** The words beside the name of the tool: the file of the rules and what it counts. */
export function chipOf(data) {
  const r = data?.rules;
  if (!r) return '';
  return !r.path ? 'правил бюджета нет' : r.error ? `${fileOf(r.path)} не читается` : `${fileOf(r.path)} • ${r.counts === 'triangles' ? 'треугольники' : 'полигоны'}`;
}
export const kindWords = o => (!o.card ? 'без карточки' : o.kind ? `вид «${o.kind}${o.role ? `:${o.role}` : ''}»` : 'вид в карточке не назван');
/** The numbers of a measurement: [name, value]. */
export function factsOf(object, m) {
  const me = m.measure;
  if (me?.state !== 'measured') return [];
  const parts = [me.quads ? `квадов ${num(me.quads)}` : '', me.ngons ? `многоугольников ${num(me.ngons)}` : ''].filter(Boolean).join(', ');
  const sides = size => (Array.isArray(size) && size.length === 3 && size.every(v => Number(v) > 0) ? sizeWords(size.map(Number)) : '');
  return [sides(me.dimensions) ? ['Габарит модели', sides(me.dimensions)] : null, sides(object.card?.size_m) ? ['Габарит в карточке', sides(object.card.size_m)] : null, ['Полигонов', num(me.faces) + (parts ? ` (${parts})` : '')], ['Треугольников', num(me.triangles)], ['Вершин', num(me.vertices)], ['Сеток', num(me.meshes)], ['Материалов', num(me.materials)],
    ['Картинок', num(me.images) + (me.images_inside ? `, внутри файла ${num(me.images_inside)}` : '')], me.armatures ? ['Скелетов', num(me.armatures)] : null].filter(Boolean);
}
export const megabytes = bytes => (bytes < 1048576 ? `${num(Math.max(1, bytes / 1024))} КБ` : `${num(bytes / 1048576, bytes < 10485760 ? 1 : 0)} МБ`);
/** What to know of a model besides its budget. */
export function remarksOf(object, m) {
  const me = m.measure, out = [];
  if (me?.state === 'failed') out.push(`Замер не открыл файл: ${me.reason}`);
  if (m.stale) out.push('Файл изменился после замера: замерьте его снова.');
  if (m.verdict.estimate) out.push(`В ${m.format.toUpperCase()} хранятся только треугольники, поэтому счёт примерный: два треугольника за полигон. Точный даст .blend или .fbx.`);
  if (me?.unapplied_count) out.push(`Не применены масштаб или поворот: ${me.unapplied.join(', ')}${me.unapplied_count > me.unapplied.length ? ` и ещё ${me.unapplied_count - me.unapplied.length}` : ''}.`);
  if (object.card?.error) out.push(`Карточка ${object.card.path} не читается.`);
  return out;
}

// ---- the model in the window -----------------------------------------------------------------------------------

/** What the window opens; the first of them is the best stand-in for a file it does not open. */
const OPENS = ['glb', 'fbx', 'gltf', 'obj'];
/** A heavier file is opened by a press only. */
export const HEAVY = 48 * 1048576;
/** The file to show for a model: itself, or for a .blend the file of the same name beside it, or in another folder of the object. */
export function twinOf(object, m) {
  if (OPENS.includes(m.format)) return m;
  const folder = m.path.slice(0, -fileOf(m.path).length), same = object.models.filter(x => OPENS.includes(x.format) && stemOf(x.path) === stemOf(m.path));
  const best = list => list.sort((a, b) => OPENS.indexOf(a.format) - OPENS.indexOf(b.format))[0];
  return best(same.filter(x => x.path.startsWith(folder) && !x.path.slice(folder.length).includes('/'))) || best(same) || null;
}
/** How much larger than the model the box of its card is; null when there is nothing to compare or the box would only hide the model. */
export function cardBox(m) {
  if (!m.scale?.off) return null;
  const k = 1 / m.scale.ratio;
  return k >= .2 && k <= 5 ? k : null;
}

// ---- maps ----------------------------------------------------------------------------------------------------

/** The name of a map in the window (model-maps.js) for its slot. */
export const channelOf = slot => (slot === 'emissive' ? 'emission' : slot);
/** The six maps of a material: ``{id, label, hint, path, part, inside}`` — the file beside the model (``part`` — its channel when it keeps three maps) and whether the model in the
 *  window has this map of its own; ``own`` — those maps, by their names there. */
export function mapsOf(m, slots, own = {}) {
  return slots.filter(s => s.channel).map(s => {
    const single = m.textures.slots[s.id], packed = !single && s.packed_by ? m.textures.slots[s.packed_by] : '';
    return { id: s.id, label: s.label, hint: s.hint, path: single || packed || '', part: packed ? s.packed_channel : '', inside: Boolean(own[channelOf(s.id)]) };
  });
}
/** Where a map is, in words. The one inside the model is named first: it is what the model wears. ``within`` — «внутри модели», or the name of the file that stands in for it. */
export function placeOf(x, within = 'внутри модели') {
  const file = x.path ? `${x.part ? `канал ${x.part}, ` : ''}${fileOf(x.path)}` : '';
  return x.inside ? `${within}${file ? `; рядом ${file}` : ''}` : file || 'нет';
}
/** What the row of a model says of its maps: [state, words, hint]. */
export function mapWords(m) {
  const n = mapped(m), all = m.textures.coverage.total;
  if (!n && insideOf(m)) return ['some', 'карты внутри', `Картинок внутри файла: ${num(insideOf(m))}`];
  return [n === all ? 'all' : n ? 'some' : '', `карты ${n}/${all}`, 'Сколько из шести карт материала лежит рядом с моделью'];
}
/** The files beside the model as they are put on it in the window: ``{files: {name: path}, down}``. */
export function wornOf(m) {
  const files = Object.fromEntries(Object.entries(m.textures.slots).map(([slot, path]) => [channelOf(slot), path]));
  return { files, down: Boolean(m.textures.files.find(f => f.path === files.normal)?.directx) };
}
/** One word for what stands in the window: another one when the file, or a picture it wears, has been written anew. */
export const standsAs = (file, m) => [file.path, file.stamp, ...m.textures.files.filter(f => Object.values(m.textures.slots).includes(f.path)).map(f => `${f.path} ${f.stamp}`)].join('|');
export const stampOf = (m, path) => m.textures.files.find(f => f.path === path)?.stamp || '';
/** The pictures beside the model that are none of the six maps, or are, with something to know: [name, words]. */
export function otherFiles(m, slots) {
  const name = id => slots.find(s => s.id === id)?.label || id;
  return m.textures.files.filter(f => !f.slot || f.note || f.warnings?.length || !['exact', 'short'].includes(f.confidence)).map(f => [f.name,
    [f.slot ? name(f.slot) : f.candidates ? `непонятно: ${f.candidates.map(name).join(' или ')}` : '', f.note, ...(f.warnings || [])].filter(Boolean).join('. ') || 'по имени непонятно, что это']);
}

// ---- the settings --------------------------------------------------------------------------------------------

const lines = text => text.split('\n').map(s => s.trim()).filter(Boolean);
/** What the window «Правила и папки» sends: only what was changed in it (``was`` — how it opened), so a folder that is no longer there does not keep the rest from being saved. An empty
 *  field is «найти автоматически». Choices for kinds that are not on the page now are kept. */
export function settingsOf(form, was, kinds) {
  const own = { ...kinds };
  for (const [key, tier] of Object.entries(form.kinds)) { if (tier) own[key] = tier; else delete own[key]; }
  const roots = lines(form.roots);
  const all = { rules: form.rules.trim() || null, roots: roots.length ? roots : null, card_name: form.card_name.trim() || null, kinds: own };
  return Object.fromEntries(Object.entries(all).filter(([key]) => JSON.stringify(form[key]) !== JSON.stringify(was[key])));
}

/** What an agent is asked to do with a model: the owner's remarks in words, his seams, where the rest is read and how to answer. */
export function errandOf({ path, marks, seams }) {
  const fix = marks.filter(m => m.state === 'fix').sort((a, b) => a.n - b.n), cut = [seams.own && `проведены: ${seams.own}`, seams.gone && `зашиты: ${seams.gone}`].filter(Boolean).join('; ');
  return [`Доработай модель ${fileOf(path)} (${path}).`,
    ...(fix.length ? ['', `Пометки прямо на модели, исправить: ${fix.length}`, ...fix.slice(0, 40).map(m => `${m.n}. ${m.words.length > 160 ? `${m.words.slice(0, 159)}…` : m.words}`), ...(fix.length > 40 ? [`И ещё ${fix.length - 40}.`] : [])] : []),
    ...(cut ? ['', `Швы, ${cut}. Разрежь модель по ним, разверни заново и перенеси рисунок на новую развёртку.`] : []),
    '', `Места, грани и снимки пометок, точки швов: инструмент mesh-check, действие look, path «${path}».`,
    ...(fix.length ? ['Сделан пункт — ответь на него действием answer: было → стало. Закрывает пометки владелец.'] : [])].join('\n');
}
