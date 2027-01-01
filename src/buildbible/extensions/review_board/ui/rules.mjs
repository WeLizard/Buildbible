// What the board decides without a screen: which mark holds, what needs the owner, which files are shown and in which order.
// ``board`` holds what the Studio said of the project: {verdicts, notes, info: Map by the key of a file, roots: settings by source}.

export const KINDS = [['video', 'Видео', 'film'], ['image', 'Фото', 'make'], ['audio', 'Аудио', 'note']];
/** The owner's marks: what the button does, what is said of the file then, its sign, the key of the keyboard. */
export const MARKS = [
  { id: 'like', act: 'Утвердить', now: 'Утверждено', sign: 'tick', key: '1' },
  { id: 'rework', act: 'На доработку', now: 'На доработку', sign: 'refresh', key: '2' },
  { id: 'dislike', act: 'Брак', now: 'Брак', sign: 'close', key: '3' },
];
export const markWords = id => MARKS.find(m => m.id === id)?.now || 'Без оценки';

export const keyOf = file => `${file.root}:${file.path}`;

/** The files of a source as the Studio tells of them (review_files.py), by their kind. ``says``: the words of a file among its other
 *  ``forms`` [{title, kind, frames, files}]; ``frames``: a row of numbered pictures this file is the first of. */
export function filesOf(told, source) {
  const root = source.id, sourceName = source.name || source.id, out = {};
  const join = (folder, name) => (folder ? `${folder}/${name}` : name);
  for (const [kind] of KINDS) out[kind] = Object.entries(told[kind] || {}).flatMap(([folder, rows]) => rows.map(r => ({
    root, sourceName, path: join(folder, r.name), name: r.name, size: r.size || 0, modified: r.modified || 0, copyOf: r.copy_of || '', earlierOf: r.earlier_of ? `${root}:${r.earlier_of}` : '', says: r.says || '', frames: r.frames || null,
    forms: (r.forms || []).map(form => ({ ...form, files: form.files.map(f => ({ root, ...f, name: f.path.slice(f.path.lastIndexOf('/') + 1) })) })),
  })));
  return out;
}

/** The pictures that stand behind one tab: the files themselves, or every frame of a row. */
export function pagesOf({ frames, files }) {
  if (!frames) return files;
  const [{ root, modified }] = files, out = [];
  for (const [from, to, step] of frames.spans) for (let n = from; n <= to; n += step) {
    const path = `${frames.prefix}${String(n).padStart(frames.digits, '0')}${frames.ext}`;
    out.push({ root, path, name: path.slice(path.lastIndexOf('/') + 1), modified: frames.modified || modified });
  }
  return out;
}
/** Everything that stands in one card, the file itself first. */
export const wholeOf = file => [...(file.frames ? pagesOf({ frames: file.frames, files: [file] }) : [file]), ...(file.forms || []).flatMap(pagesOf)];
/** His files and what was sent to BuildBible go to the bin; the working files of the Studio (runs, saved versions) do not. */
export const canGo = file => file.root !== 'companion' || /^assets\/[^/]+\/revs\/[^/]+\/[^/]+$/.test(file.path);
const holds = ({ frames, files }, key) => files.some(f => keyOf(f) === key)
  || Boolean(frames) && key.startsWith(`${files[0].root}:${frames.prefix}`) && key.endsWith(frames.ext) && /^\d+$/.test(key.slice(files[0].root.length + 1 + frames.prefix.length, -frames.ext.length));
/** The tab of a card where the file lies; nothing for the main one. */
export const formOf = (file, key) => file.forms?.find(form => holds(form, key)) || null;
export const natural = (a, b) => String(a).localeCompare(String(b), 'ru', { numeric: true, sensitivity: 'base' });
const seconds = iso => { const t = Date.parse(iso || ''); return Number.isFinite(t) ? t / 1000 : 0; };
const NOTHING = { verdict: '', comment: '', updated_at: '' };

// A reply is attached to the owner's decision. Only an explicit request or the current gate asks for a decision.
export function markOf(file, board) {
  const key = keyOf(file), status = board.attention?.get(key);
  const said = board.verdicts.get(key) || NOTHING, at = seconds(said.updated_at);
  // ``same_at``: the file was written anew with the same contents, so it is the version he has seen.
  const stale = Boolean(status?.stale || ((said.verdict || said.remarks?.length) && at > 0 && (file.modified || 0) > at + 2 && Math.abs(file.modified - (said.same_at || 0)) > .05));
  const replies = said.verdict ? notesOf(file, board).filter(n => seconds(n.created_at) > at) : [];
  const answered = replies.length > 0, unread = replies.some(n => !board.readIds?.has(n.id));
  const changed = status?.modified && file.modified && Math.abs(status.modified - file.modified) > .01;
  const verdict = stale || status?.due ? '' : said.verdict || '';
  const bucket = changed ? 'materials' : status?.bucket || (verdict ? 'decision' : 'materials');
  const reason = changed ? 'Файл изменился. Обновите список.' : status?.reason || (stale
    ? `Файл изменён после ${said.verdict ? 'оценки' : 'ваших пометок'}: посмотрите новую версию` : answered ? 'Агент ответил после оценки' : '');
  return { said, stale, answered, unread, replies, reason, verdict, bucket, waits: bucket === 'waits',
    protected: Boolean(changed || status?.protected), token: changed ? '' : status?.token || '' };
}
/** Marks of the earlier versions of a file, the latest first. */
export const marksBefore = mark => [...(mark.stale ? [mark.said] : []), ...(mark.said.previous || [])];

/** What the agents said of the file and of its other forms, in the order it was said. */
export function notesOf(file, board) {
  const own = board.notes.get(keyOf(file)) || [];
  if (!file.forms?.length && !file.frames) return own;
  const main = keyOf(file), forms = [...file.forms || [], ...(file.frames ? [{ frames: file.frames, files: [file] }] : [])];
  const more = [...board.notes].flatMap(([key, notes]) => (key === main ? [] : forms.filter(form => holds(form, key)).slice(0, 1).flatMap(form => notes.map(n => ({ ...n, of: form.title || 'Кадры' })))));
  return more.length ? [...own, ...more].sort((a, b) => seconds(a.created_at) - seconds(b.created_at)) : own;
}
export const infoOf = (file, board) => board.info.get(keyOf(file)) || { title: '', generator: '', series: '' };
export const titleOf = (file, board) => infoOf(file, board).title || file.name;

// ---- sources ------------------------------------------------------------------------------------------------------

// Files given to BuildBible to be looked at (``import_asset``) are kept in the companion, which the project's own sources do
// not list. Of the companion only these folders are for the owner's eyes; the rest (runs, journals) is the kitchen.
const COMPANION = { id: 'companion', name: 'Присланное в BuildBible' };
const COMPANION_FOLDERS = ['assets'];

export function sourcesOf(project) {
  const own = (project?.sources || []).filter(s => s && s.available !== false);
  return !project || own.some(s => s.id === COMPANION.id) ? own : [...own, COMPANION];
}
export const foldersByItself = root => (root === COMPANION.id ? COMPANION_FOLDERS : []);
export const settingsOf = (root, board) => board.roots[root] || { under: foldersByItself(root), skip: [] };
/** A source of working files (agents' runs) is not part of the common list unless the owner set it so. */
export function isApart(source, board) { const { hidden } = settingsOf(source.id, board); return typeof hidden === 'boolean' ? hidden : Boolean(source.temp); }

export const folderOf = path => (path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '');
export const linesOf = text => text.split(/\r?\n/).map(x => x.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '')).filter(Boolean);

/** The settings of the board after the form «Что показывать»: ``rows`` are {source, shown, under, skip}; ``roots`` are the
 *  settings as they are in the Studio now: a source that is not on this screen keeps its own. */
export function rootsAfter(roots, rows) {
  const out = { ...roots };
  for (const { source, shown, under, skip } of rows) {
    const entry = { under, skip }, itself = under.join('\n') === foldersByItself(source.id).join('\n');
    // A source shown whole keeps nothing, unless whole is not how it is shown by itself: then the choice is written down
    // through ``hidden`` (the Studio drops an entry that says nothing).
    if (shown === Boolean(source.temp) || (!itself && !under.length && !skip.length)) entry.hidden = !shown;
    if (!itself || skip.length || 'hidden' in entry) out[source.id] = entry; else delete out[source.id];
  }
  return out;
}

const withoutThem = new WeakMap();
/** The files that are judged here. Those of a movement, and copies of them, live in «Анимация персонажа» and nowhere else. */
export function ofBoard(files, board) {
  const { movements } = board;
  if (!files || !movements?.size) return files;
  let had = withoutThem.get(files);
  if (had?.movements !== movements) withoutThem.set(files, had = { movements, left: files.filter(f => !codeOf(f, board)) });
  return had.left;
}
/** The code of the movement a file belongs to. */
export const codeOf = (file, board) => placeOf(file, board)?.code || '';
const placeOf = (file, board) => board.movements?.get(keyOf(file));
/** The movements whose files are not shown among ``files``: [{code, key}], ``key`` of the newest one; by the words he looks for, when there are any. */
export function movedAway(files, board, query = '') {
  const out = new Map(), q = query.trim().toLowerCase();
  for (const f of files) {
    const code = codeOf(f, board), had = out.get(code);
    if (code && (!had || f.modified > had.modified) && (!q || code.toLowerCase().includes(q) || fits(f, board, query))) out.set(code, f);
  }
  return [...out].map(([code, f]) => ({ code, key: placeOf(f, board).open || keyOf(f) })).sort((a, b) => natural(a.code, b.code));
}

/** A video taken into work is copied from the project. While the board shows the file itself, its copy asks for a mark that was
 *  given already: it is left out until someone writes on it. Nor does it come forward when he has just taken the file away. */
export function withoutCopies(files, board) {
  const shown = new Set([...files, ...(board.gone?.values() || [])].flatMap(f => [keyOf(f), ...(f.forms || []).flatMap(form => form.files.map(keyOf))]));
  return files.filter(f => {
    if (!f.copyOf || !(shown.has(f.copyOf) || board.movements?.has(f.copyOf)) || board.attention?.get(keyOf(f))?.bucket === 'waits') return true;
    const v = board.verdicts.get(keyOf(f)) || NOTHING, info = infoOf(f, board);
    return Boolean(v.verdict || v.comment || v.remarks?.length || info.title || info.series || notesOf(f, board).length);
  });
}

/** A file sent to BuildBible lies in a folder named by its content: the name it was given says more. */
const sentAs = folder => /^assets\/([^/]+)\/revs\/([0-9a-f]{6})[0-9a-f]*$/.exec(folder);

/** Folders of the files, the one with the newest file first: [{name, words, count}]. */
export function foldersOf(files) {
  const all = new Map();
  for (const f of files) {
    const name = folderOf(f.path), had = all.get(name) || { name, count: 0, newest: 0 };
    had.count += 1; had.newest = Math.max(had.newest, f.modified || 0);
    all.set(name, had);
  }
  const out = [...all.values()].sort((a, b) => b.newest - a.newest || natural(a.name, b.name)), times = {};
  for (const d of out) { d.words = sentAs(d.name)?.[1] || d.name; times[d.words] = (times[d.words] || 0) + 1; }
  for (const d of out) if (times[d.words] > 1 && sentAs(d.name)) d.words += ` (${sentAs(d.name)[2]})`;
  return out;
}

// ---- what is shown ------------------------------------------------------------------------------------------------

export function fits(file, board, query) {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const info = infoOf(file, board), v = board.verdicts.get(keyOf(file)) || NOTHING;
  return [info.title, info.generator, info.series, file.path, ...(file.forms || []).flatMap(form => [form.title, ...form.files.flatMap(f => [f.name, infoOf(f, board).title])]), v.comment, ...(v.remarks || []).map(r => `${r.part_title} ${r.text}`),
    ...notesOf(file, board).flatMap(n => [n.agent, n.observation, ...(n.suggested_uses || []), n.issues])].join('\n').toLowerCase().includes(q);
}

export const TILES = [['all', 'Все'], ['waits', 'Внимание'], ['answers', 'Ответы'], ['materials', 'Материалы'], ['history', 'История'], ['none', 'Без оценки'], ...MARKS.map(m => [m.id, m.id === 'like' ? 'Утверждено' : m.act])];
const inTile = (mark, tile) => tile === 'all' || tile === mark.bucket || (tile === 'answers' ? mark.unread : tile === 'none' ? !mark.verdict : mark.verdict === tile);

const older = (a, b) => Number(!a.earlierOf) - Number(!b.earlierOf) || (a.modified || 0) - (b.modified || 0) || natural(a.name, b.name);
export const latest = place => place.files.at(-1);

/** The places of the grid: a file alone, or the versions of one result (one ``series``) in the order they were made; the
 *  newest one shows for all of them. An old copy laid aside (``earlierOf``) is a version before the file in work, whatever its
 *  date says; a series written for the copy itself wins. */
export function placesOf(files, board) {
  const out = [], bySeries = new Map(), byKey = new Map(files.filter(f => !f.gone && !f.earlierOf).map(f => [keyOf(f), f]));
  const copied = new Set(files.filter(f => byKey.has(f.earlierOf)).map(f => f.earlierOf));
  const seriesOf = f => infoOf(f, board).series || (byKey.has(f.earlierOf) ? seriesOf(byKey.get(f.earlierOf)) : copied.has(keyOf(f)) ? f.path : '');
  for (const f of files) {
    const series = f.gone ? '' : seriesOf(f);   // a slip stands by itself: the version before it shows for the series
    if (series && bySeries.has(series)) { bySeries.get(series).files.push(f); continue; }
    const place = { series, files: [f] };
    if (series) bySeries.set(series, place);
    out.push(place);
  }
  for (const p of bySeries.values()) {
    p.files.sort(older);
    // A series may span more than one gate. A newer file must not hide an outstanding request.
    const active = p.files.slice(0, -1).filter(f => markOf(f, board).waits);
    for (const file of active) out.push({ series: '', files: [file] });
    if (active.length) p.files = p.files.filter(f => !active.includes(f));
  }
  return out;
}

/** Replies belong to the version the owner saw. Show them on the folded card without changing its own mark or notes. */
export function historyOf(files, board) {
  const replies = [], warnings = [];
  for (const [i, file] of files.slice(0, -1).entries()) {
    const mark = markOf(file, board);
    if (mark.stale) warnings.push(`Версия ${i + 1}: ${mark.reason.toLowerCase()}`);
    for (const note of mark.replies) replies.push({ ...note, iteration: i + 1, previous: i === files.length - 2 });
  }
  return { replies, warning: warnings.join('\n') };
}

/** Find a series by any of its versions. Count replies separately and keep current gates visible.
 *  Keep a card while he writes on it, even if a newer version arrives with a different mark. */
export function selectionOf(files, board, { query = '', tile, sort, stay = new Set() }, busy = () => false) {
  const counts = Object.fromEntries(TILES.map(([id]) => [id, 0])), places = [], kept = new Set();
  for (const place of placesOf(files, board)) {
    const file = latest(place);
    if (file.gone) { places.push(place); continue; }  // a slip for undo, no longer a result
    if (query && !place.files.some(f => fits(f, board, query))) continue;
    const mark = markOf(file, board);
    // Replies are counted by the exact file, even inside a collapsed series.
    const history = mark.bucket === 'history' || place.files.length > 1 || marksBefore(mark).length > 0;
    for (const previous of place.files.slice(0, -1)) {
      const earlier = markOf(previous, board);
      if (earlier.unread) counts.answers += 1;
      if (tile === 'answers' && earlier.unread) {
        places.push({ series: '', files: [previous] }); kept.add(keyOf(previous));
      }
    }
    const matches = id => id === 'history' ? history : inTile(mark, id);
    for (const [id] of TILES) if (matches(id)) counts[id] += 1;
    if (matches(tile) || stay.has(keyOf(file))) kept.add(keyOf(file));
    else if (!place.files.some(f => f !== file && busy(f))) continue;
    places.push(tile === 'answers' ? { series: '', files: [file] } : place);
  }
  places.sort((left, right) => {
    const a = latest(left), b = latest(right);
    return sort === 'name' ? natural(titleOf(a, board), titleOf(b, board)) : (b.modified || 0) - (a.modified || 0) || natural(a.name, b.name);
  });
  return { counts, places, kept };
}

// ---- words --------------------------------------------------------------------------------------------------------

const WHAT = { fix: '', drop: 'не использовать', keep: 'оставить как есть' };
/** The words of a remark of the owner without its moment. */
export const remarkWords = r => [r.part_title || r.part, WHAT[r.what], r.text].filter(Boolean).join(': ') || 'Исправить';
/** The name of a new remark: given here, so that it is one remark however many times it is sent. */
export const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(6)), b => b.toString(16).padStart(2, '0')).join('');
/** What the Studio takes of a remark it gave out. */
export const toSend = r => Object.fromEntries(['id', 'at', 'until', 'fps', 'part', 'part_title', 'what', 'where', 'text', 'done', 'spot'].filter(k => r[k] !== undefined).map(k => [k, r[k]]));
export const remarkState = r => (r.done ? 'исправлено' : r.fixed ? 'вы вернули' : '');

export function sizeWords(bytes) {
  if (!(bytes > 0)) return '0 Б';
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 ** 2) return `${Math.round(bytes / 1024)} КБ`;
  return `${(bytes / 1024 ** 2).toLocaleString('ru-RU', { maximumFractionDigits: bytes < 10 * 1024 ** 2 ? 1 : 0 })} МБ`;
}
