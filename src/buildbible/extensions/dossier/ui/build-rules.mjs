// What the page of a build says and chooses, without the page itself (node tests import it). The board comes from dossier/build.py.
import { extOf, fileName, modelsOf } from './rules.mjs';

/** A part of the board: its state in words, its colour and its sign. */
export const CELL = {
  work: ['Делается', 'is-live', 'loop'], review: ['Ждёт оценки', 'is-wait', 'eye'], approved: ['Принято', 'is-done', 'done'], rejected: ['На переделку', 'is-back', 'warn'],
  old: ['Устарело', 'is-wait', 'refresh'], failed: ['Не получилось', 'is-bad', 'warn'], cancelled: ['Остановлено', '', 'pause'], off: ['Не нужно', 'is-off', 'minus'], empty: ['Ещё нет', '', ''],
};
const STAGE = { work: ['идёт работа', 'is-live'], wait: ['ждёт оценки', 'is-wait'], off: ['не нужен', 'is-off'], given: ['взято готовое', 'is-done'], done: ['готово', 'is-done'], back: ['на переделку', 'is-back'], old: ['устарело', 'is-wait'], empty: ['впереди', ''] };
/** What the buttons of a stage say: to make the first take, to accept it, to send it back. */
const SAY = {
  grid: ['Нарисовать', 'Принять вид', 'Переделать вид'], model: ['Сделать модель', 'Принять модель', 'Переделать модель'], join: ['Посадить голову', 'Принять посадку', 'Посадить заново'],
  rig: ['Поставить скелет', 'Принять скелет', 'Переделать скелет'], face: ['Сделать мимику', 'Принять лицо', 'Переделать лицо'],
  test: ['Дать движения', 'Принять движения', 'Переделать движения'], pack: ['Собрать файл', 'Принять файл', 'Собрать заново'],
};
export const LIVE = new Set(['queued', 'running']);
export const JUDGED = new Set(['review', 'approved', 'rejected']);
const BAD = 2.6;   // the same limit as in poses_cli.mjs: under it a place is worth a look, over it the skin is torn

export const say = (look, what) => (SAY[look] || SAY.model)[['make', 'yes', 'again'].indexOf(what)];
/** The button that makes the take he has set by hand. */
export const sayAnew = (look, fields, chosen = {}) => (look === 'join' ? 'Посадить так' : look === 'face' && fields.includes('points') ? (Object.keys(chosen.points || {}).length ? 'Сделать лицо по этим точкам' : 'Найти лицо заново') : look === 'pack' ? 'Собрать с этими настройками' : look === 'test' ? 'Дать эти движения' : 'Сделать с этими настройками');
export const cellWords = cell => CELL[cell.state] || CELL.empty;
/** A take in words: one that was made of what has changed since is told to be old, whatever he had said of it before. */
export const takeWords = take => CELL[LIVE.has(take.status) ? 'work' : take.stale?.length && take.status !== 'rejected' && JUDGED.has(take.status) ? 'old' : take.status] || CELL.empty;
export const stageWords = stage => STAGE[stage.state] || STAGE.empty;
export const stageOf = (b, id) => b.stages.find(s => s.id === id) || b.stages.find(s => s.id === b.now) || b.stages[0];
export const cellsOf = (b, stage) => stage.cells.map(id => b.cells[id]);

/** The model he has brought, that passes this stage; null when the stage is done here. */
export const broughtTo = (b, stage) => (stage.state === 'given' ? stage.given.map(i => ({ ...b.inputs[i], input: i })).find(i => i.file) || null : null);
/** The stage to go to after this one: not one that is passed or not needed. */
export const nextStage = (b, stage) => b.stages.slice(b.stages.indexOf(stage) + 1).find(s => !['off', 'given'].includes(s.state)) || null;

/** The part of a stage to stand on: the one that was chosen, else the one that waits for a word, else the first that is needed. */
export function cellFor(b, stage, wanted = '') {
  const all = cellsOf(b, stage);
  return all.find(c => c.id === wanted) || all.find(c => c.state === 'review') || all.find(c => c.state === 'work') || all.find(c => c.state === 'old') || all.find(c => c.must && c.state !== 'off') || all[0];
}
/** The take to look at: the one that was chosen, else what is being made, else a new one that waits for his word, though another is approved,
 *  else what the next parts take, else the latest. */
export function takeFor(cell, wanted = '') {
  const waits = cell.takes.findLast(t => t.status === 'review' && !t.stale?.length && t.files[cell.output]), after = waits && cell.takes.indexOf(waits) > cell.takes.findIndex(t => t.id === cell.current?.id) ? waits : null;
  return cell.takes.find(t => t.id === wanted) || cell.takes.findLast(t => LIVE.has(t.status)) || after || cell.current || cell.takes.at(-1) || null;
}
/** What the next parts are made of now, else the latest take that has given a file. */
export const shownOf = cell => cell.current || cell.takes.findLast(t => t.files[cell.output]) || null;
/** The same take as in the window, as a picture of its part: while it is being made, the one before it. */
export const seenOf = (cell, wanted = '') => { const t = takeFor(cell, wanted); return t?.files[cell.output] ? t : shownOf(cell); };
/** What the tile of a part says: the word on the take in the window, though the picture on the tile may be of the one before it. */
export function tileWords(cell, wanted = '') {
  const t = takeFor(cell, wanted);
  return !t || cell.state === 'off' || cell.takes.some(x => LIVE.has(x.status)) ? cellWords(cell) : takeWords(t);
}
export const nthOf = (cell, take) => cell.takes.findIndex(t => t.id === take.id) + 1;

export const checkOf = (take, id) => take?.checks?.[id] || null;
/** What to say of a look of the program that has no report: ``{words, bad}``; one that has ended without it (``bad``) may be asked for again. */
export function lookWords(check, what, live) {
  if (LIVE.has(check.status)) return { words: check.progress?.text || live, bad: false };
  const why = check.error?.startsWith(`${what}: `) ? check.error.slice(what.length + 2) : check.error;      // a job tells its own name before what has gone wrong
  return { words: `${what}: ${why || { cancelled: 'остановлено', interrupted: 'прервано, пока BuildBible был закрыт' }[check.status] || 'отчёт не прочитался'}`, bad: true };
}
export const busy = b => Boolean(b.go?.on) || Object.values(b.cells).some(c => c.takes.some(t => LIVE.has(t.status) || Object.values(t.checks || {}).some(k => LIVE.has(k.status))));

/** What the card already has to begin with, while nothing is begun here: its model ``{path, name, input}``, one with a skeleton first, or its
 *  drawings of the body ``{views: [{cell, path}], name}``. A view «from the side» is left to the person: the card does not say which side it is. */
export function ownStart(b, media, parts = []) {
  if (Object.values(b.inputs).some(i => i.file) || Object.values(b.cells).some(c => c.takes.length)) return null;
  const all = modelsOf(media).filter(m => extOf(m.path) === '.glb'), boned = m => m.role === 'rig' || m.kept?.role === 'rig', m = all.find(boned) || all[0];
  if (m) return { path: m.path, name: fileName(m.path), input: boned(m) ? 'rigged' : 'model' };
  const drawn = parts.flatMap(p => p.files), views = Object.values(b.cells).filter(c => c.row === 'body' && c.column && c.state !== 'off')
    .map(c => ({ cell: c.id, column: c.column, words: c.title.split(', ').at(-1), path: drawn.find(f => f.kind === 'image' && f.role === `view.${c.column}`)?.path })).filter(v => v.path);
  return views.some(v => v.column === 'front') ? { views: views.map(({ cell, path }) => ({ cell, path })), name: views.map(v => v.words).join(', ') } : null;
}

/** The one green button of the page: ``{words, sign, stop, note, idle, own}``; ``own`` — what of the card it begins with. */
export function goOf(b, own = null) {
  const live = Object.values(b.cells).find(c => c.state === 'work'), must = Object.values(b.cells).filter(c => c.must && c.state !== 'off'), rest = must.filter(c => !c.current || c.current.stale.length);
  if (b.go?.on) return { words: 'Остановиться', sign: 'pause', stop: true, note: live ? `Сборка идёт: ${live.title.toLowerCase()}` : 'Сборка идёт' };
  const note = b.go?.why ? `Сборка стоит. ${b.go.why}` : '';
  if (!rest.length) return { words: 'Собрано', sign: 'done', idle: true, note };
  if (own?.views) return { words: 'Собрать по готовым рисункам', sign: 'bolt', own, note: note || `В карточке есть рисунки: ${own.name}. Модель сделается по ним` };
  if (own) return { words: 'Собрать с готовой моделью', sign: 'bolt', own, note: note || `В карточке есть ${own.name}. Рисовать и лепить заново не нужно` };
  return { words: 'Собрать до конца', sign: 'bolt', note };
}

/** What the person is told about a take before he judges it: [words, colour]. */
export function warnings(b, cell, take, form = {}) {
  const out = [];
  if (take?.error) out.push([take.error, 'is-bad']);
  const last = cell.takes.at(-1);
  if (last?.error && last !== take && last.status === 'failed' && take === cell.current) out.push([`Новый дубль не получился: ${last.error}`, 'is-bad']);
  const from = sourcesOf(b, cell, form), old = from.filter(s => s.stale).map(s => s.title), named = list => list.map(t => `«${t}»`).join(', ');
  if (old.length && (!take?.stale?.length || take.stale.every(t => old.includes(t)))) out.push([`Источник ${named(old)} сам сделан из прежнего. Начните с него, потом переделайте это.`, 'is-wait']);
  else if (take?.stale?.length) out.push([`Сделан из прежнего: ${named(take.stale)} с тех пор ${take.stale.length > 1 ? 'изменились' : 'изменилось'}. Переделать — и новый дубль возьмёт свежее.`, 'is-wait']);
  const other = take && !take.given ? Object.entries(cell.card || {}).filter(([f, v]) => (take.params?.[f] ?? null) !== v).map(([f]) => b.operations[cell.operation].fields?.[f]?.title?.toLowerCase() || f) : [];
  if (other.length) out.push([`В карточке теперь другое: ${other.join(', ')}. Новый дубль возьмёт из карточки.`, 'is-wait']);
  if (!take || !JUDGED.has(take.status)) {
    const draft = from.filter(s => s.draft).map(s => `«${s.title}»`);
    if (draft.length) out.push([`Возьмёт ещё не принятое: ${draft.join(', ')}.`, '']);
  }
  return out;
}

const unread = (b, cell, form) => b.operations[cell.operation]?.fields?.engine?.enum_unread?.[form?.engine] || {};
/** What the next take is made from: a source the chosen engine cannot read is not among them. */
export const sourcesOf = (b, cell, form) => { const no = unread(b, cell, form); return Object.entries(cell.sources).filter(([name]) => !(name in no)).map(([, s]) => s); };
/** What is there and will not be taken, and why, in one sentence; '' when everything is taken. */
export function leftOut(b, cell, form) {
  const no = unread(b, cell, form), out = Object.entries(cell.sources).filter(([name]) => name in no), why = out.map(([name]) => no[name]).find(Boolean);
  return out.length ? `Не возьмёт: ${out.map(([, s]) => `«${s.title}»`).join(', ')}. ${why ? `${why[0].toUpperCase()}${why.slice(1)}` : 'Этот движок их не читает'}.` : '';
}

/** By which of the drawings a take was made, for a part that has more than one; '' when there is nothing to tell. */
export function madeBy(cell, take) {
  const helps = cell.helps || [], used = helps.filter(n => take?.inputs?.[n]);
  if (!take || take.given || !used.length && !helps.some(n => cell.sources[n])) return '';
  return used.length ? `Сделана по видам: ${Object.keys(take.inputs).map(n => cell.sources[n]?.title).filter(Boolean).map(t => `«${t}»`).join(', ')}.` : 'Сделана по одному виду. Как выглядит остальное, движок додумал сам.';
}

/** Why the button that makes a take cannot be pressed; '' when it can. */
export const refusal = (b, cell) => b.operations[cell.operation].problem || (cell.lacks.length ? `Сначала нужно: ${cell.lacks.join(', ')}` : '');

/** The remark that goes with «Переделать»: what he has marked in the list, then his own words. */
export const remark = (marks, words) => [...marks.map(m => m.replace(/[.\s]+$/, '')), words.trim()].filter(Boolean).join('. ');

/** The settings of the next take: what he has chosen, else what the card knows, else what the take he looks at (``seen``) or the last one was made
 *  with, else the plan's and
 *  the operation's own. A field nobody has filled is left out: the operation decides by itself. What was said of a model that is another by now
 *  (``loose``) does not go on. */
export function formOf(b, cell, chosen = {}, seen = null) {
  const fields = b.operations[cell.operation].fields || {}, one = seen && !seen.given ? seen : cell.takes.findLast(t => !t.given), last = Object.fromEntries(Object.entries(one?.params || {}).filter(([f]) => !one.loose?.includes(f)));
  return Object.fromEntries(cell.choose.filter(f => fields[f]).map(f => [f, chosen[f] ?? cell.card?.[f] ?? last[f] ?? cell.params[f] ?? fields[f].default]).filter(([, v]) => v !== null && v !== undefined));
}
/** What the next take would be made with that this one was not: the names of the fields. */
export function changed(b, cell, take, chosen = {}) {
  const fields = b.operations[cell.operation].fields || {}, was = take?.params || {};
  return take && !take.given ? Object.entries(formOf(b, cell, chosen, take)).filter(([f, v]) => JSON.stringify(v) !== JSON.stringify(was[f] ?? fields[f].default)).map(([f]) => f) : [];
}
/** What he has set by himself and the take was not made with: until it is made, the take in the window is not what he sees. */
export const asked = (b, cell, take, chosen = {}) => changed(b, cell, take, chosen).filter(f => f in chosen);
/** What a take was made with, whole: a field that was not sent had the value of the operation. */
export function madeWith(b, cell, take) {
  const fields = b.operations[cell.operation].fields || {};
  return Object.fromEntries(Object.entries(fields).map(([f, x]) => [f, take?.params?.[f] ?? x.default]));
}
/** How a field of an operation is asked: «choice», «switch», «slide», «number», or '' — it is not asked in a line of its own. */
export function askOf(field) {
  const own = field.anyOf?.find(x => x.type !== 'null') || field;
  if (own.enum) return 'choice';
  if (own.type === 'boolean') return 'switch';
  if (own.type !== 'number' && own.type !== 'integer') return '';
  return typeof field.default === 'number' && own.minimum !== undefined && own.maximum !== undefined && own.type === 'number' ? 'slide' : 'number';
}
export const limitsOf = field => { const own = field.anyOf?.find(x => x.type !== 'null') || field; return { min: own.minimum, max: own.maximum, whole: own.type === 'integer' }; };
/** How tall the person says it is, in metres; 0 when nobody has said. */
export const tallOf = b => Object.values(b.cells).map(c => c.card?.height).find(Boolean) || 0;
/** The price of the chosen engine in words, '' for one that costs nothing. */
export const priceOf = (b, cell, form) => b.operations[cell.operation].fields?.engine?.enum_paid?.[form.engine] || '';
/** The chosen engine does not read this field. */
export const idleField = (b, cell, form, field) => (b.operations[cell.operation].fields?.engine?.enum_idle?.[form.engine] || []).includes(field);

// ---- what the program has found ----

const n = (x, digits = 0) => Number(x).toLocaleString('ru-RU', { maximumFractionDigits: digits });
const many = (x, one, few, lots) => `${n(x)} ${x % 10 === 1 && x % 100 !== 11 ? one : [2, 3, 4].includes(x % 10) && ![12, 13, 14].includes(x % 100) ? few : lots}`;

/** The look over a mesh as rows: [name, value, colour]. */
export function meshRows(r) {
  if (!r) return [];
  const crumbs = r.crumbs_all ?? r.crumbs.length, holes = r.holes_all ?? r.holes.length;
  return [['Треугольники', n(r.triangles), ''], ['Связные куски', n(r.pieces), ''], ['Дыры', n(holes), holes ? 'is-wait' : 'is-done'], ['Лишние обломки', n(crumbs), crumbs ? 'is-wait' : 'is-done'],
    ...(r.knots ? [['Слипшиеся места', n(r.knots), 'is-wait']] : []), ['Рост в файле', `${n(r.size[1], 2)} м`, '']];
}
/** Places to point at on the model: crumbs and holes, the largest first. */
export const meshPins = (r, most = 6) => (!r ? [] : [...r.crumbs.map(c => ({ at: c.at, words: `Обломок, ${many(c.triangles, 'треугольник', 'треугольника', 'треугольников')}`, mood: 'is-wait', size: c.triangles })),
  ...r.holes.map(h => ({ at: h.at, words: `Дыра, ${many(h.edges, 'ребро', 'ребра', 'рёбер')}`, mood: 'is-bad', size: h.edges * 4 }))].sort((a, b) => b.size - a.size).slice(0, most));

const MOOD = { ok: 'is-done', warn: 'is-wait', bad: 'is-bad' };
/** Where a movement is done, seen from where the figure stood when it was made: ``places`` — its hips at even moments, ``rest`` — then.
 *  Returns part of the time → [x, 0, z]: the middle of the movement, and with it the road of one that goes away. */
export function wayOf(places, rest) {
  const last = places.length - 1, mean = k => places.reduce((s, p) => s + p[k], 0) / places.length - rest[k], road = k => places[last][k] - places[0][k];
  return part => [0, 1, 2].map(k => (k === 1 ? 0 : mean(k) + road(k) * (part - .5)));
}

export const markMood = mark => MOOD[mark.mood] || 'is-wait';
/** The colour of the worst of these findings, '' when there is none. */
export const worstMood = marks => (!marks?.length ? '' : marks.some(m => m.mood === 'bad') ? 'is-bad' : 'is-wait');
/** What was found in the movements, the worst first: the same trouble of one movement is told once, at its worst moment. */
export function moveFindings(report) {
  const out = new Map();
  for (const c of report?.clips || []) for (const m of c.marks) {
    const key = `${c.name}/${m.title}`, was = out.get(key);
    if (!was || was.mark.over < m.over) out.set(key, { clip: c.name, title: m.title, note: `${c.title}, ${n(m.at, 1)} с`, mark: m, mood: markMood(m) });
  }
  return [...out.values()].sort((a, b) => (b.mood === 'is-bad') - (a.mood === 'is-bad') || b.mark.over - a.mark.over);
}

// ---- the show of a character: the same film of every take ----
export const SHOW = 'character-show';
export const filmed = take => { const check = checkOf(take, SHOW); return Boolean(check?.report && check.files?.film); };
/** The takes to look at beside this one, and the one that stands there: his choice, else the nearest before it, else the nearest after. */
export function besideOf(cell, take, wanted = '') {
  const all = cell.takes.filter(t => t.id !== take?.id && filmed(t)), at = cell.takes.findIndex(t => t.id === take?.id);
  return { all, one: wanted === 'none' ? null : all.find(t => t.id === wanted) || all.findLast(t => cell.takes.indexOf(t) < at) || all[0] || null };
}
export const chapterAt = (report, t) => report.chapters.findLast(c => c.at <= t + 1e-3) || report.chapters[0];
/** The moment of another film where the same is done, ``{at, over}``; null when it is not there. ``over`` — its chapter is shorter and has come
 *  to its end. Never the last frame of a chapter: the next one begins right after it. */
export function sameMoment(from, to, t) {
  const c = chapterAt(from, t), d = to.chapters.find(x => x.id === c.id);
  if (!d) return null;
  const gone = Math.max(0, t - c.at), end = Math.max(0, d.seconds - .05);
  return { at: d.at + Math.min(gone, end), over: gone > end };
}
/** Why a take has no film to show. ``title`` — how the job that films calls itself, ``last`` — how many of the latest takes are filmed. */
export function unfilmed(cell, take, title, last = 2) {
  if (!take) return 'Здесь ещё ничего не сделано.';
  if (LIVE.has(take.status)) return 'Дубль ещё делается. Потом программа сама снимет смотр.';
  if (!take.files[cell.output]) return 'Этот дубль не получился, снимать нечего.';
  const check = checkOf(take, SHOW), ready = cell.takes.filter(t => t.files[cell.output]);
  if (check) return lookWords(check, title, 'Снимаю смотр…').words;
  return ready.indexOf(take) >= ready.length - last ? 'Сейчас программа начнёт снимать смотр.' : 'Ролик есть у двух последних дублей и у того, что идёт дальше. У этого его нет.';
}
/** Which picture of the sheet stands for a chapter: the turn by its beginning, a thing by its being held, the rest by their second moment. */
export const pictureOf = c => c.pics[{ turn: 0, thing: c.pics.length - 1 }[c.id] ?? Math.min(1, c.pics.length - 1)]?.n ?? 0;
/** Where a picture of a sheet lies, for the ground of a node. */
export const onSheet = (n, { columns, rows }) => ({ size: `${columns * 100}% ${rows * 100}%`, place: `${columns > 1 ? n % columns / (columns - 1) * 100 : 0}% ${rows > 1 ? Math.floor(n / columns) / (rows - 1) * 100 : 0}%` });
/** The chapters in words, and what has become of each since the other take: [title, words, colour, note]. */
export function showRows(report, other = null, words = '') {
  const heavy = c => c.marks.reduce((sum, m) => sum + m.over * (m.mood === 'bad' ? 3 : 1), 0);
  return report.chapters.map(c => {
    const was = other?.chapters.find(x => x.id === c.id), now = heavy(c), then = was ? heavy(was) : 0;
    const note = !other ? '' : !was ? `В ${words} этого нет` : now > then * 1.15 + .2 ? `Хуже, чем в ${words}` : then > now * 1.15 + .2 ? `Лучше, чем в ${words}` : '';
    return [c.title, c.marks.length ? `замечаний: ${c.marks.length}` : 'чисто', worstMood(c.marks) || 'is-done', note];
  });
}
export const showFindings = report => moveFindings({ clips: report.chapters.map(c => ({ name: c.id, title: c.title, marks: c.marks })) });

const WHAT = { stretch: 'кожа растянута', squash: 'сминается', fold: 'залом' };
/** The findings of the poses, the worst first: one for each part of the body, with the pose it is worst in. */
export function findings(report) {
  const out = new Map();
  for (const pose of report?.poses || []) for (const m of pose.marks) {
    const was = out.get(m.part), one = { part: m.part, title: `${m.text.split(', у кости')[0]}: ${WHAT[m.kind] || m.kind}`, note: m.text.replace(/^[^:]*:\s*/, '').split(';')[0], pose: pose.id, posed: pose.title, at: m.at, over: m.over, mood: m.over >= BAD ? 'is-bad' : 'is-wait' };
    if (!was || was.over < one.over) out.set(m.part, { ...one, poses: [...(was?.poses || []), pose.title] }); else was.poses.push(pose.title);
  }
  return [...out.values()].sort((a, b) => b.over - a.over);
}
export const poseMood = pose => MOOD[pose.state] || '';
/** Colours of the parts of a skeleton: far from one another and the same for the same part of any figure. */
export const layerColour = i => `hsl(${(i * 137.5 + 190) % 360} 72% 62%)`;

/** The line at the foot of the page. */
export function footOf(b, stage) {
  const must = Object.values(b.cells).filter(c => c.must && c.state !== 'off'), done = must.filter(c => c.state === 'approved').length, waits = Object.values(b.cells).filter(c => c.state === 'review').length, live = Object.values(b.cells).filter(c => c.state === 'work');
  return [`${stage.title}: ${stageWords(stage)[0]}`, `Принято частей: ${done} из ${must.length}`, waits ? `Ждёт оценки: ${waits}` : '', live.length ? `Сейчас делается: ${live.map(c => c.title.toLowerCase()).join(', ')}` : ''].filter(Boolean);
}

/** Words beside places of a model do not lie on each other: ``[place, how far its words go down]``. The words of one side stand in a column. */
export function spread(places, tall = 27) {
  const out = [];
  for (const side of [false, true]) {
    let floor = -Infinity;
    for (const p of places.filter(q => Boolean(q.flip) === side).sort((a, b) => a.y - b.y)) { const y = Math.max(p.y, floor); out.push([p, Math.round(y - p.y)]); floor = y + tall; }
  }
  return out;
}

/** ``{left, top, right, bottom}`` in shares of the picture, ``ground`` and the middles of its rows, by what differs from the colour of its corners. */
export function boxOf(data, w, h) {
  const px = (x, y) => { const i = (y * w + x) * 4; return [data[i], data[i + 1], data[i + 2], data[i + 3]]; }, corners = [px(1, 1), px(w - 2, 1), px(1, h - 2), px(w - 2, h - 2)];
  const ground = [0, 1, 2, 3].map(k => corners.map(c => c[k]).sort((a, b) => a - b).slice(1, 3).reduce((a, b) => a + b, 0) / 2), far = p => Math.abs(p[0] - ground[0]) + Math.abs(p[1] - ground[1]) + Math.abs(p[2] - ground[2]) + 2 * Math.abs(p[3] - ground[3]) > 72;
  const rows = new Array(h).fill(0), columns = new Array(w).fill(0), seen = [];
  for (let y = 0; y < h; y += 1) for (let x = 0; x < w; x += 1) if (far(px(x, y))) { rows[y] += 1; columns[x] += 1; seen.push([(x + .5) / w, (y + .5) / h]); }
  const ends = (list, least) => [list.findIndex(v => v >= least), list.findLastIndex(v => v >= least)], [top, bottom] = ends(rows, Math.max(2, w * .012)), [left, right] = ends(columns, Math.max(2, h * .012));
  const whole = top < 0 || left < 0;
  const inside = whole ? [] : seen.filter(([x, y]) => x >= left / w && x <= (right + 1) / w);
  return { middles: middlesOf(inside, top / h, (bottom + 1) / h), left: whole ? 0 : left / w, right: whole ? 1 : (right + 1) / w, top: whole ? 0 : top / h, bottom: whole ? 1 : (bottom + 1) / h, ground: ground[3] < 128 ? '' : `rgb(${ground.slice(0, 3).map(Math.round).join(' ')})` };
}

const ROWS = 40;
/** The middle of a figure in each of its rows from the top down, ``null`` in an empty one. ``points`` — [x, y], y goes down. */
export function middlesOf(points, top, bottom) {
  const ends = Array.from({ length: ROWS }, () => [Infinity, -Infinity]), step = (bottom - top) / ROWS;
  for (const [x, y] of points) { const row = ends[Math.floor((y - top) / step)]; if (row) { row[0] = Math.min(row[0], x); row[1] = Math.max(row[1], x); } }
  return ends.map(([a, b]) => (a > b ? null : (a + b) / 2));
}
/** How far a drawing goes to the right for its figure to stand where the model does: by the half of the rows, for a tail or a hand held
 *  otherwise takes the middle of the whole figure away with it. ``null`` when there is nothing to compare. */
export function standAt(model, drawn) {
  const apart = model.map((x, i) => (x === null || drawn[i] === null || drawn[i] === undefined ? null : x - drawn[i])).filter(v => v !== null).sort((a, b) => a - b);
  return apart.length < ROWS / 4 ? null : (apart[(apart.length - 1) >> 1] + apart[apart.length >> 1]) / 2;
}

// ---- a head on a body ----

/** What he has moved by hand, as a matrix of rows: about ``pivot``, by heights of the head — the same as ``make`` of character/join.py. */
export function handOf(form, pivot, high) {
  const { size = 1, side = 0, up = 0, forward = 0, nod = 0, turn = 0 } = form, n = nod * Math.PI / 180, t = turn * Math.PI / 180, [cn, sn, ct, st] = [Math.cos(n), Math.sin(n), Math.cos(t), Math.sin(t)];
  const m = [[ct, st * sn, st * cn], [0, cn, -sn], [-st, ct * sn, ct * cn]].map(row => row.map(v => v * size)), move = [side, up, forward].map(v => v * high);
  return [...m.map((row, i) => [...row, pivot[i] - row.reduce((sum, v, k) => sum + v * pivot[k], 0) + move[i]]), [0, 0, 0, 1]];
}
/** The sliders of the head: field, name, ends, step, and what it says. ``cm`` — centimetres in one height of the head. */
export const JOIN = [
  ['size', 'Размер', .5, 1.6, .01, v => `${Math.round(v * 100)} %`], ['side', 'Вправо — влево', -.5, .5, .005, (v, cm) => signed(v * cm, 'см')], ['up', 'Ниже — выше', -.5, .5, .005, (v, cm) => signed(v * cm, 'см')],
  ['forward', 'Назад — вперёд', -.5, .5, .005, (v, cm) => signed(v * cm, 'см')], ['nod', 'Наклон вперёд', -45, 45, .5, v => signed(v, '°')], ['turn', 'Поворот', -90, 90, 1, v => signed(v, '°')]];
export const signed = (v, unit) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${n(Math.abs(v), 1)}${unit === '°' ? '' : ' '}${unit}`;

/** How the head sits: [name, value, colour]. ``metres`` — of the real world in one unit of the file. */
export function joinRows(r, metres = 1) {
  if (!r) return [];
  const { seam } = r, near = seam && Math.max(seam.ratio, 1 / seam.ratio), heads = r.height / r.head_height;
  return [['В росте голов', n(heads, 1), ''], ['Высота головы', `${n(r.head_height * metres * 100, 1)} см`, ''],
    ...(seam ? [['Толщина шеи', near < 1.08 ? 'совпала' : `разница в ${n(near, 2)} раза`, near < 1.25 ? 'is-done' : 'is-wait'], ['Цвет на стыке', seam.colour < .06 ? 'совпал' : seam.colour <= .14 ? 'немного другой' : 'видна граница', seam.colour <= .14 ? 'is-done' : 'is-wait']] : []),
    ['Щель', r.welded ? 'закрыта' : seam ? 'не сшита' : 'шея не видна', r.welded ? 'is-done' : 'is-wait']];
}
/** Marks of a ruler for a figure so tall, in centimetres: about eight of them, on even numbers. */
export function ruler(cm) {
  const step = [.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000].find(s => cm / s <= 9) || 2000;
  return Array.from({ length: Math.floor(cm / step + 1e-9) + 1 }, (_, i) => i * step);
}

// ---- a face ----

const SIDES = ['Left', 'Right'], pair = (...names) => names.flatMap(x => SIDES.map(s => x + s));
/** The sliders of a face by the parts of it: id, name, shapes; ``less`` — what a value under zero does; ``own`` — the two halves go apart. */
export const KNOBS = [
  ['Веки и взгляд', [{ id: 'blink', title: 'Моргание', shapes: pair('eyeBlink'), own: true }, { id: 'squint', title: 'Прищур', shapes: pair('eyeSquint'), own: true }, { id: 'wide', title: 'Глаза шире', shapes: pair('eyeWide'), own: true },
    { id: 'gaze', title: 'Взгляд вправо — влево', shapes: ['eyeLookOutLeft', 'eyeLookInRight'], less: ['eyeLookInLeft', 'eyeLookOutRight'] }, { id: 'lift', title: 'Взгляд вниз — вверх', shapes: pair('eyeLookUp'), less: pair('eyeLookDown') }]],
  ['Губы и челюсть', [{ id: 'smile', title: 'Улыбка', shapes: pair('mouthSmile'), own: true }, { id: 'frown', title: 'Уголки вниз', shapes: pair('mouthFrown'), own: true }, { id: 'jaw', title: 'Рот открыт', shapes: ['jawOpen'] },
    { id: 'pucker', title: 'Губы трубочкой', shapes: ['mouthPucker'] }, { id: 'teeth', title: 'Верхняя губа вверх', shapes: pair('mouthUpperUp'), own: true }, { id: 'press', title: 'Губы сжаты', shapes: pair('mouthPress'), own: true }]],
  ['Брови', [{ id: 'raise', title: 'Подъём бровей', shapes: ['browInnerUp', ...pair('browOuterUp')], own: true }, { id: 'inner', title: 'Домиком', shapes: ['browInnerUp'] }, { id: 'frownup', title: 'Брови сдвинуты', shapes: pair('browDown'), own: true }]],
];
const half = (shape, side) => !side || !SIDES.some(s => shape.endsWith(s)) || shape.endsWith(side);

/** The strengths of the common shapes: a ready face by its share, then what the sliders say on top. ``hand``: {knob: [left, right]},
 *  ``bare``: {shape: strength} of single shapes. */
export function mixFace({ ready = {}, share = 1, hand = {}, bare = {} } = {}) {
  const out = {}, add = (k, v) => { out[k] = Math.min(1, (out[k] || 0) + v); };
  for (const [k, v] of Object.entries(ready)) add(k, v * share);
  for (const [, list] of KNOBS) for (const knob of list) {
    const now = hand[knob.id];
    if (!now) continue;
    SIDES.forEach((side, i) => { for (const k of now[i] < 0 ? knob.less || [] : knob.shapes) if (SIDES.some(s => k.endsWith(s)) ? half(k, side) : i === 0) add(k, Math.abs(k.endsWith(side) || !knob.own ? now[i] : Math.max(now[0], now[1]))); });
  }
  for (const [k, v] of Object.entries(bare)) out[k] = Math.max(out[k] || 0, v);
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v > 0));
}

/** The test of a face: one stop after another, each comes in and stands. ``lang`` — facelang.mjs of the bench. */
export const MOODS = ['joy', 'smile', 'sadness', 'anger', 'surprise', 'fear', 'disgust', 'smirk'], SOUNDS = [['aa', 'А'], ['I', 'И'], ['U', 'У'], ['E', 'Э'], ['O', 'О']];
export function stopsOf(lang) {
  const mood = id => { const f = lang.FEELINGS.find(x => x.id === id); return { id, title: f.title, shapes: f.shapes }; }, sound = ([id, letter]) => ({ id: `v-${id}`, title: letter, shapes: lang.VISEMES.find(v => v.id === id).shapes }), rest = { id: 'rest', title: 'Покой', shapes: {} };
  return [rest, { id: 'shut', title: 'Глаза закрыты', shapes: { eyeBlinkLeft: 1, eyeBlinkRight: 1 } }, ...['smile', 'joy'].map(mood), ...SOUNDS.map(sound), ...['surprise', 'anger', 'sadness'].map(mood), { ...rest, id: 'end' }];
}
export const COME = .4, STAY = .6;     // seconds: a stop comes in and stands
export const lengthOf = stops => stops.length * (COME + STAY);
export const stopAt = (stops, t) => Math.min(stops.length - 1, Math.max(0, Math.floor(t / (COME + STAY))));
export function faceAt(stops, t) {
  const i = stopAt(stops, t), x = Math.min(1, (t - i * (COME + STAY)) / COME), k = x * x * (3 - 2 * x), was = i ? stops[i - 1].shapes : {}, now = stops[i].shapes;
  return Object.fromEntries([...new Set([...Object.keys(was), ...Object.keys(now)])].map(name => [name, (was[name] || 0) * (1 - k) + (now[name] || 0) * k]).filter(([, v]) => v > 1e-4));
}
/** The lids close and open once in a while: how far shut they are at this moment, seconds. */
export function blinkAt(t) {
  const into = t % 3.4 - 2.9;
  return into < 0 || into > .3 ? 0 : into < .1 ? into / .1 : into < .14 ? 1 : 1 - (into - .14) / .16;
}
/** A blink on a face: eyes that are shut or nearly so do not blink, and a shut eye is neither narrowed nor wide open. */
export const blinked = (face, shut) => (!shut ? face : { ...face, ...Object.fromEntries([...pair('eyeBlink').map(k => [k, Math.max(face[k] || 0, shut)]), ...pair('eyeSquint', 'eyeWide').filter(k => face[k]).map(k => [k, face[k] * (1 - shut)])]) });

/** The name of one common shape in words: what muscle it is, and which side. */
export function shapeWords(lang, name) {
  const side = SIDES.find(s => name.endsWith(s) && !/^(jaw|mouth)(Left|Right)$/.test(name)), u = lang.UNITS.find(x => !x.near && Object.keys(x.shapes)[0] === name) || lang.UNITS.find(x => !x.near && name in x.shapes);
  const own = { mouthClose: 'Губы сомкнуты при открытой челюсти', mouthLeft: 'Рот влево', mouthRight: 'Рот вправо', mouthRollLower: 'Нижняя губа внутрь', mouthRollUpper: 'Верхняя губа внутрь', mouthShrugUpper: 'Верхняя губа надута', mouthShrugLower: 'Нижняя губа надута' }[name];
  const look = /^eyeLook(\w+?)(Left|Right)$/.exec(name), words = own || (look ? `Взгляд ${{ Down: 'вниз', Up: 'вверх', In: 'к носу', Out: 'к виску' }[look[1]]}` : u?.title || name);
  return side ? `${words}, ${side === 'Left' ? 'слева' : 'справа'}` : words;
}

// ---- the file for a game ----

/** What was compared after the file had been opened anew: [name, value, colour, note]. */
/** The files of a finished character a person takes away, under its own name. */
export const away = (name, files) => [['model', '.glb', 'Скачать GLB', 'Один файл: модель, кости, лицо и картинки внутри'], ['fbx', '-fbx.zip', 'Скачать FBX', 'Архив: FBX и картинки рядом с ним. Для движков, которые не читают GLB']]
  .filter(([id]) => files?.[id]).map(([id, end, words, about]) => ({ path: files[id].path, name: `${name.replace(/\s*[\\/:*?"<>|]+\s*/g, ' ').trim() || 'character'}${end}`, words, about }));
export const packRows = r => (r?.rows || []).map(x => [x.title, x.value, MOOD[x.state] || '', x.note]);
