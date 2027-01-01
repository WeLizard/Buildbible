// What the shelf of models says: which cards are shown, in what words, and which file of a card is meant. Nothing here touches the page.

export const OPENS = ['.glb', '.gltf', '.fbx', '.obj'];   // the window shows these; a scene of a 3D editor only through its neighbour
export const HEAVY = 48 * 1024 * 1024;                    // a heavier model is opened by a press
const PICTURED = { '.fbx': 14, '.obj': 14, '.glb': 24, '.gltf': 24 };   // megabytes: a heavier file is not opened only for its picture

export const extOf = path => (/\.[a-z0-9]+$/i.exec(path || '')?.[0] || '').toLowerCase();
export const nameOf = path => String(path || '').split('/').pop();
export const folderOf = path => String(path || '').split('/').slice(0, -1).join('/');
export const opens = path => OPENS.includes(extOf(path));
export const sizeOf = bytes => (bytes >= 1048576 ? `${(bytes / 1048576).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} МБ` : `${Math.max(1, Math.round(bytes / 1024))} КБ`);
export const dayOf = seconds => new Date(seconds * 1000).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short', year: 'numeric' });

/** The states a card may be asked by: id, words of the filter, words on the card, its colour, sign, hint. In the order of importance: a card shows the first two it has. */
export const STATES = [
  ['review', 'На проверке', 'на проверке', 'warm', 'eye', 'Файл ждёт вашего решения в карточке вещи'],
  ['behind', 'В игре старее', 'в игре старее', 'warm', 'warn', 'В движке лежит версия старше исходника: её ещё не вынесли заново'],
  ['game', 'В игре', 'в игре', 'good', 'tick', 'Копия модели лежит в папке движка'],
  ['pack', 'Из набора', 'из набора', '', '', 'Готовый набор в папке движка: ни один файл рядом не повторяет модели проекта'],
  ['empty', 'Пустые', 'пустая', 'bad', 'warn', 'В файле нет ни сетки, ни движения'],
  ['old', 'Старые', 'старая', '', '', 'Остались только старые копии: папка или имя говорят, что файл уже не нужен'],
  ['fresh', 'Новые', 'новая', 'new', '', 'Файл изменился за последние семь дней'],
];
const stateOf = id => STATES.find(s => s[0] === id);

const inGroup = (card, group) => !group || card.group === group;
const words = card => `${card.name} ${card.path} ${card.thing?.name || ''} ${card.thing?.kind || ''} ${card.origin || ''} ${card.versions.flatMap(v => v.files.map(f => f.path)).join(' ')}`.toLowerCase();
export function shownOf(data, { group = '', state = '', query = '' }) {
  const asked = query.toLowerCase().split(/\s+/).filter(Boolean);
  return (data?.cards || []).filter(c => inGroup(c, group) && (!state || c.states.includes(state)) && (!asked.length || asked.every(w => (c.words ||= words(c)).includes(w))));
}

/** The tiles of groups: [id, words, count, icon]; the first one is everything. */
export const groupsOf = data => [['', 'Все', data.cards.length, 'shelf'], ...data.groups.map(g => [g.id, g.title, g.count, signOf(g.id)])];
const signOf = id => (id === 'clips' ? 'walk' : id === 'packs' ? 'layers' : id === 'engine' ? 'play' : id.startsWith('in:') || id === 'free' || id === 'rest' ? 'folder' : id === 'jobs' ? 'tools' : 'cube');
/** An answer given before the cards of things have been read says less than a list that knows them. */
export const poorer = (data, shown) => Boolean(data.later && shown?.things && !data.things);
/** The states that are met in the group, with their counts; the chosen one stays while it is chosen. */
export const statesOf = (data, group = '', chosen = '') => STATES.map(([id, title, , , , hint]) => [id, title, data.cards.filter(c => inGroup(c, group) && c.states.includes(id)).length, hint]).filter(([id, , n]) => n || id === chosen);

/** The words of a card: its badges [words, colour, sign, hint], and the lines under its name. */
export const badgesOf = card => STATES.filter(s => card.states.includes(s[0])).slice(0, 2).map(([, , said, look, sign, hint]) => [said, look, sign, hint]);
export const formsOf = version => [...new Set(version.files.map(f => extOf(f.path).slice(1).toUpperCase()))];
export const numberOf = version => (version.number ? `v${version.number}` : '');
export function linesOf(card) {
  const n = card.versions.length, first = card.versions[0];
  return [card.thing ? [card.thing.name, card.thing.kind].filter(Boolean).join(', ') : card.origin || folderOf(card.path) || 'в корне проекта',
    [formsOf(first).join(' '), sizeOf(card.size), dayOf(card.time)].join(' • '), n > 1 ? `Версий: ${n}` : ''];
}

// ---- one card -------------------------------------------------------------------------------------------------

export const findCard = (data, key) => data?.cards.find(c => c.key === key) || null;
/** The card and the version a file belongs to: the page may be opened for one file. */
export function whereIs(data, path) {
  for (const card of data?.cards || []) { const at = card.versions.findIndex(v => v.files.some(f => f.path === path)); if (at >= 0) return { card, at }; }
  return null;
}
/** The file of a version that is shown: the one asked for, else the best form the window opens, else the first. */
export const fileOf = (version, path = '') => version.files.find(f => f.path === path) || version.files.find(f => opens(f.path)) || version.files[0];
/** What stands in the window for a file it does not open: the same version in another form. */
export const twinOf = (version, file) => (opens(file.path) ? file : version.files.find(f => opens(f.path)) || null);

const PLACES = { work: 'Прошлая', engine: 'В движке', aside: 'Проба или проверка', old: 'Старая копия', kept: 'Прошлая' };
/** «v2 — свежая», «В движке: та же», with the look of its dot. */
export function versionWords(card, at) {
  const v = card.versions[at], number = numberOf(v), first = card.versions[0];
  if (v.place === 'engine') {
    const said = v.same === true ? 'та же, что исходник' : v.same === false ? (v.time < first.time ? 'старее исходника' : 'отличается, вынесена позже') : '';
    return [[at ? 'В движке' : 'Только в движке', number].filter(Boolean).join(' '), said, v.same === false && v.time < first.time ? 'warm' : 'good'];
  }
  if (!at) return [number || 'Свежая', number ? 'свежая' : '', v.place === 'old' ? '' : 'new'];
  return [number || PLACES[v.place], number && v.place !== 'work' && v.place !== 'kept' ? PLACES[v.place].toLowerCase() : '', ''];
}

/** What a 3D editor opens of a version: the chosen scene, else its main scene (not an auxiliary one when several lie beside), else the file itself. */
export const sourceOf = (version, file, program) => (extOf(file.path) === '.blend' && program.opens.includes('.blend') ? file : version.files.find(f => extOf(f.path) === '.blend' && program.opens.includes('.blend')) || (program.opens.includes(extOf(file.path)) ? file : null));

/** Whether the page may open the file only to take its picture. */
export const pictured = file => opens(file.path) && !file.has && file.size <= (PICTURED[extOf(file.path)] || 0) * 1048576;
export const toolsFor = (tools, root, path) => (opens(path) ? tools.filter(t => t.id !== 'models' && (root !== 'companion' || t.opens_kept !== false)) : []);   // he is in «Модели» already
export const pictureOf = card => card.versions.flatMap(v => v.files).find(f => f.path === card.path) || null;

/** «Моделей: 12 из 873» */
export const countWords = (shown, all) => (shown === all ? `Моделей: ${all.toLocaleString('ru-RU')}` : `${shown.toLocaleString('ru-RU')} из ${all.toLocaleString('ru-RU')}`);
