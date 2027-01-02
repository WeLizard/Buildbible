// What the page «Эффекты» works out of an effect and of the library: words, what a layer of each kind has, the line of time.
// No document here: node tests read this file as it is.
import { N, clamp, isDrawn, round, writeValue } from './effect.mjs';

export const TOOL = 'effects', ENGINE = 'effect-to-engine', FILM = 'effect-to-film';

// ---- words -----------------------------------------------------------------------------------------------------------------

export const KINDS = [
  ['billboard', 'Картинка к камере'], ['plane3d', 'Картинка на плоскости'], ['orbit3d', 'Орбита'], ['burst3d', 'Частицы'], ['mesh3d', 'Объёмные кусочки'],
  ['trail3d', 'След движения'], ['surface3d', 'Пятно на поверхности'], ['symbol3d', 'Знак'],
];
export const DRAWN_KINDS = KINDS.filter(([id]) => isDrawn({ renderMode: id }));
export const ABOUT_KINDS = { burst3d: 'Светлые точки. Всё остальное делаешь сам: настройками или нодами.', mesh3d: 'Осколки, капли, трубы, купола и волны из объёма.', trail3d: 'Лента, которая тянется по пути: взмах, комета, молния.', surface3d: 'Пятно или след, который лежит на полу или на теле.', symbol3d: 'Мысль, реплика, вопрос, нота и другие знаки.' };
export const kindOf = l => KINDS.find(k => k[0] === l.renderMode)[1];
/** What pictures are good for: the filter of the library. */
export const GOOD_FOR = [['', 'Любые'], ['burst3d', 'Частицы'], ['billboard', 'Вспышки, акценты'], ['trail3d', 'След движения'], ['mesh3d', 'Кусочки'], ['surface3d', 'Пятна'], ['orbit3d', 'Орбита, звёзды']];
export const PHASES = [['', 'Без такта'], ['anticipation', 'Каст, замах'], ['flight', 'Полёт'], ['contact', 'Попадание'], ['consequence', 'Последствия'], ['residue', 'Остаток']];
export const CHOICES = {
  blend: ['Наложение', [['normal', 'Обычное'], ['additive', 'Светится']]],
  easing: ['Ход', [['linear', 'Ровно'], ['smooth', 'Плавно'], ['easeOut', 'Резко, потом медленно'], ['outBack', 'С перехлёстом']]],
  aspectMode: ['Стороны картинки', [['native', 'Как в файле'], ['square', 'Квадрат']]],
  trailPath: ['Форма следа', [['arc', 'Дуга'], ['sweep', 'Взмах'], ['spiral', 'Спираль'], ['lightning', 'Молния']]],
  burstShape: ['Рисунок частицы', [
    ['soft', 'Мягкий', 'Свет'], ['glow', 'Сияние', 'Свет'], ['light', 'Отсвет', 'Свет'], ['spark', 'Искра', 'Свет'], ['mote', 'Пылинка', 'Свет'], ['glint', 'Блик', 'Свет'], ['star', 'Вспышка-звезда', 'Свет'], ['ring', 'Кольцо', 'Свет'], ['shock', 'Ударная волна', 'Свет'], ['streak', 'Штрих', 'Свет'],
    ['beam', 'Луч', 'Свет'], ['bolt', 'Молния', 'Свет'], ['slash', 'Взмах', 'Свет'], ['veil', 'Северное сияние', 'Свет'],
    ['puff', 'Облачко', 'Дым, огонь, вода'], ['smoke', 'Объёмный дым', 'Дым, огонь, вода'], ['toon', 'Рисованный клуб', 'Дым, огонь, вода'], ['blast', 'Взрыв', 'Дым, огонь, вода'], ['flame', 'Пламя', 'Дым, огонь, вода'], ['comet', 'Комета', 'Дым, огонь, вода'], ['clash', 'Рисованный удар', 'Вихри и знаки'], ['star5', 'Звёздочка', 'Вихри и знаки'], ['wave', 'Волна', 'Дым, огонь, вода'], ['bubble', 'Пузырь', 'Дым, огонь, вода'],
    ['swirl', 'Водоворот', 'Вихри и знаки'], ['funnel', 'Смерч', 'Вихри и знаки'], ['hole', 'Чёрная дыра', 'Вихри и знаки'], ['rune', 'Магический круг', 'Вихри и знаки'], ['hex', 'Соты щита', 'Вихри и знаки'], ['plus', 'Плюс', 'Вихри и знаки'], ['pixel', 'Помехи', 'Вихри и знаки'],
    ['petal', 'Лепесток', 'Природа'], ['leaf', 'Лист', 'Природа'], ['feather', 'Перо', 'Природа'], ['moth', 'Мотылёк', 'Природа'], ['snow', 'Снежинка', 'Природа'], ['crystal', 'Кристалл', 'Природа'], ['crack', 'Трещины', 'Природа']]],
  meshShape: ['Форма кусочка', [['chip', 'Скол'], ['droplet', 'Капля'], ['shard', 'Тонкий осколок'], ['splinter', 'Щепка'], ['rind', 'Корка'], ['crumb', 'Комок, крошка'], ['leaf', 'Лист'], ['fiber', 'Волокно'], ['mist', 'Объёмное свечение'], ['tube', 'Труба'], ['funnel', 'Воронка'], ['dome', 'Купол'], ['globe', 'Сфера'], ['ground', 'Кольцо на земле'], ['hoop', 'Обруч'], ['crescent', 'Серп взмаха'], ['helix', 'Спиральная лента'], ['surge', 'Гребень волны']]],
  symbolShape: ['Какой знак', [['thought', 'Облако мысли'], ['speech', 'Реплика'], ['cat', 'Кот'], ['mouse', 'Мышь'], ['food', 'Еда'], ['sound', 'Звук'], ['question', 'Вопрос'], ['alarm', 'Внимание'], ['ellipsis', 'Раздумье'], ['anger', 'Злость'], ['bite', 'Укус'], ['flame', 'Язык пламени']]],
  phase: ['Такт', PHASES],
};
export const BACKGROUNDS = [['checker', 'Шахматка'], ['dark', 'Тёмный'], ['light', 'Светлый'], ['transparent', 'Без фона']];
export const QUICK = [['GoldenSparks', 'Искры'], ['SmokeSoot', 'Дым'], ['ElectricalFault', 'Разряд'], ['KettleSteam', 'Пар']];
export const TUNES = [['strength', 'Сила', 0.3, 2.5], ['spread', 'Размах', 0.3, 2.5], ['density', 'Плотность', 0.3, 2.5], ['duration', 'Длительность', 0.25, 2.5]];

/** A value of a layer: its name and its unit. */
const FIELDS = {
  start: ['Начало', 'с'], end: ['Конец', 'с'], fadeIn: ['Появление', 'с'], fadeOut: ['Затухание', 'с'],
  xStart: ['Вправо: в начале'], xEnd: ['Вправо: в конце'], yStart: ['Вверх: в начале'], yEnd: ['Вверх: в конце'],
  scaleStart: ['Размер в начале', '×'], scaleEnd: ['Размер в конце', '×'], rotationStart: ['Поворот в начале', '°'], rotationEnd: ['Поворот в конце', '°'], opacityStart: ['Непрозрачность в начале', '%'], opacityEnd: ['Непрозрачность в конце', '%'],
  tiltX: ['Наклон вперёд', '°'], tiltY: ['Разворот вбок', '°'],
  orbitCount: ['Сколько по кругу'], orbitRadius: ['Радиус круга'], orbitSize: ['Размер одного'],
  particleCount: ['Количество частиц'], particleLife: ['Жизнь частицы', 'с'], emissionDuration: ['Время испускания', 'с'], emitterRadius: ['Радиус источника'], particleSpeed: ['Скорость разлёта'], particleSpread: ['Конус разлёта', '°'],
  strength: ['Сила', '×'], gravity: ['Тяжесть'], drag: ['Сопротивление воздуха'], particleSize: ['Размер в начале жизни'], sizeEnd: ['Размер в конце жизни'], spin: ['Вращение', '°'], seed: ['Вариант случайности'],
  trailWidth: ['Ширина следа'], trailLength: ['Длина следа', 'с'], trailCurve: ['Изгиб пути'], surfaceRadius: ['Радиус пятна'], surfaceRoughness: ['Неровность края'], surfaceGrowth: ['Растекается за', 'с'],
};
export const titleOf = key => FIELDS[key][0];
export const unitOf = key => FIELDS[key][1] || '';
/** A value as it stands in its field: a share is written in percent. */
export const shown = (key, value) => (unitOf(key) === '%' ? round(value * 100, 1) : round(value, 3));
export const meant = (key, said) => (unitOf(key) === '%' ? said / 100 : said);
/** What a slider goes over; the ends of the time and of a fade are those of this layer. */
export function rangeOf(key, layer, duration) {
  const [from, to, step] = N[key], most = key === 'start' || key === 'end' ? duration : key.startsWith('fade') ? Math.max(0.05, round(layer.end - layer.start)) : to, one = unitOf(key) === '%' ? 100 : 1;
  return { from: from * one, to: Math.max(most * one, shown(key, layer[key])), step: step * one };
}

/** A number that goes from one to hundreds of thousands: its slider goes by times and not by pieces, from 0 to 1000. */
const MOST = N.particleCount[5], neat = v => { const by = 10 ** Math.max(0, Math.floor(Math.log10(v)) - 1); return Math.round(v / by) * by; };
export const bendOf = key => (key === 'particleCount' ? { to: v => Math.log(v) / Math.log(MOST) * 1000, from: at => clamp(neat(MOST ** (at / 1000)), 1, MOST) } : null);

const CLOUD = ['particleCount', 'particleLife', 'emissionDuration', 'emitterRadius', 'particleSpeed', 'particleSpread', 'strength', 'gravity', 'drag', 'particleSize', 'sizeEnd', 'spin', 'seed'];
/** The parts of the panel of a layer: [name, what is in it, whether it is open at first]. A pair of values stands in one row. */
export function partsOf(l) {
  const mode = l.renderMode, cloud = mode === 'burst3d' || mode === 'mesh3d', still = mode === 'surface3d';
  const shape = mode === 'mesh3d' ? ['meshShape'] : mode === 'symbol3d' ? ['symbolShape'] : mode === 'burst3d' && !l.asset ? ['burstShape'] : [];
  return [
    ['Как выглядит', [...shape, 'blend', ...(isDrawn(l) ? ['tint'] : []), ['opacityStart', 'opacityEnd'], ['scaleStart', 'scaleEnd'], ...(cloud ? [] : still ? ['rotationStart'] : mode === 'trail3d' ? [] : [['rotationStart', 'rotationEnd']]), 'fadeIn', 'fadeOut'], true],
    ...(cloud ? [['Частицы', CLOUD, true]] : []),
    ...(mode === 'mesh3d' ? [['Эмиттер', ['trailPath', ...(l.trailPath === 'arc' ? [] : ['trailCurve'])], true]] : []),
    ...(mode === 'trail3d' ? [['След', ['trailPath', 'trailWidth', 'trailLength', 'trailCurve', ...(l.trailPath === 'lightning' ? ['seed'] : [])], true]] : []),
    ...(still ? [['Пятно', ['surfaceRadius', 'surfaceRoughness', 'surfaceGrowth', 'seed'], true]] : []),
    ...(mode === 'orbit3d' ? [['Орбита', ['orbitCount', 'orbitRadius', 'orbitSize'], true]] : []),
    ['Время', [['start', 'end'], 'easing', 'phase'], false],
    ['Место и наклон', [['xStart', 'xEnd'], ['yStart', 'yEnd'], ...(mode === 'billboard' || mode === 'symbol3d' ? [] : ['tiltX', 'tiltY']), ...(l.asset ? ['aspectMode'] : []), ...(l.asset || mode === 'symbol3d' ? ['flips'] : [])], false],
  ];
}
export const nameOf = l => l.name || kindOf(l);
/** The words under the name of a layer: what it is and its beat. */
export const underName = l => [kindOf(l), PHASES.find(p => p[0] === l.phase && p[0])?.[1]].filter(Boolean).join(', ');

// ---- the library ---------------------------------------------------------------------------------------------------------------

const has = (word, ...said) => said.some(s => String(s || '').toLowerCase().includes(word));
export function recipesBy(list, { action = '', material = '', q = '' } = {}) {
  const word = q.trim().toLowerCase();
  return list.filter(r => (!action || r.action === action) && (!material || r.materials.includes(material)) && (!word || has(word, r.title, r.about, r.id)))
    .sort((a, b) => Number(b.action === 'showcase') - Number(a.action === 'showcase'));
}
/** Only what some recipe has stands in a filter. */
export const inUse = (words, list, of) => { const held = new Set(list.flatMap(of)); return Object.entries(words).filter(([id]) => held.has(id)); };
export function picturesBy(list, { mode = '', q = '' } = {}) {
  const word = q.trim().toLowerCase();
  return list.filter(p => !p.gone && (!mode || p.modes.includes(mode)) && (!word || has(word, p.name, p.path)));
}
/** Pictures by what a layer calls them; BuildBible's own are the same for every effect. */
export const common = path => /^(bb|set)\//.test(path);   // BuildBible's own picture or one of the common set: found whatever the home is
export const pictureKey = (home, path) => `${common(path) ? '' : home}|${path}`;
/** Whether a picture is of the common set, the same in every project. */
export const ofSet = p => p.path.startsWith('set/');
/** Whether a picture may be put into an effect: a layer looks for pictures only beside its own effect. */
export const near = (picture, home, layers) => !picture.home || picture.home === home || !layers.some(l => l.asset && !common(l.asset));

// ---- the line of time --------------------------------------------------------------------------------------------------------------

export const PARTS = [['start', 'начало'], ['in', 'видна целиком'], ['out', 'начинает гаснуть'], ['end', 'конец']];
/** Where the four marks of a layer stand, in seconds. */
export function marksOf(l) {
  const long = l.end - l.start, full = l.start + Math.min(l.fadeIn, long);
  return { start: l.start, in: full, out: Math.max(l.start, l.end - Math.min(l.fadeOut, long)), end: l.end };
}
/** Puts a mark of a layer on a second; the others stay where they are as long as they can. */
export function putMark(l, part, at, duration) {
  const long = () => Math.max(0, l.end - l.start), was = marksOf(l);
  if (part === 'start' || part === 'end') {
    writeValue(l, part, round(at), duration);
    if (l.fadeIn > 0) l.fadeIn = round(clamp((part === 'start' ? was.in : l.start + l.fadeIn) - l.start, 0, long()));
    if (l.fadeOut > 0) l.fadeOut = round(clamp(part === 'end' ? l.end - was.out : l.fadeOut, 0, long()));
  } else if (part === 'in') l.fadeIn = round(clamp(at - l.start, 0, long()));
  else l.fadeOut = round(clamp(l.end - at, 0, long()));
}
/** The step between two numbers of the ruler, so that they do not touch each other. */
export const rulerStep = (duration, width, room = 58) => [0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10].find(s => s / duration * width >= room) || 30;
export const ruler = (duration, step) => Array.from({ length: Math.floor(duration / step + 1e-6) + 1 }, (_, i) => round(i * step));
/** The beats of an effect: from the first layer of each to its last. Those that go on at the same time stand in lines of their own. */
export function beatsOf(layers) {
  const free = [];   // when each line is free again
  return PHASES.slice(1).flatMap(([id, words]) => { const of = layers.filter(l => l.visible && l.phase === id); return of.length ? [{ id, words, from: Math.min(...of.map(l => l.start)), to: Math.max(...of.map(l => l.end)) }] : []; })
    .sort((a, b) => a.from - b.from).map(b => { let line = free.findIndex(t => t <= b.from); if (line < 0) line = free.length; free[line] = b.to; return { ...b, line }; });
}
export const seconds = (v, digits = 3) => v.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits });

// ---- an effect in work ------------------------------------------------------------------------------------------------------------

export const PICTURE = /\.(png|webp)$/i;
/** What of an effect is worth keeping, as one line of text: two states with the same line are the same work. The folder of pictures counts
 *  when some layer has a picture from it. */
export const stateOf = doc => JSON.stringify([doc.title, doc.name, doc.effect.duration, doc.effect.unity, doc.effect.layers, ...(doc.effect.cues?.length || doc.effect.stage?.pixel ? [doc.effect.cues, doc.effect.stage?.pixel] : []), ...(doc.effect.stage?.light ? [doc.effect.stage.light] : []), ...(doc.effect.keys ? [{ keys: doc.effect.keys }] : []), ...(doc.effect.camera ? [{ camera: doc.effect.camera }] : []), ...(doc.effect.loop ? [{ loop: true }] : []), doc.effect.layers.some(l => l.asset && !l.asset.startsWith('bb/')) ? doc.home : '']);
/** The name for the engine. An effect made of a recipe under a title of its own gets a name of its own too: '' — by its title. So does a file
 *  whose name no engine takes: nobody has chosen that name. */
export const engineName = doc => ((doc.id || doc.named || doc.title === doc.first) && NAME.test(doc.name) ? doc.name : '');
/** Where the effect in work is kept: a few words beside its title. */
export function standing(doc, dirty) {
  if (doc.id) return dirty ? `версия ${doc.version}, есть правки` : `версия ${doc.version}`;
  return !dirty && doc.file ? 'файл проекта' : 'не сохранён';
}
/** The name of the file and of the engine: Latin letters, digits, dot, dash and underscore. */
export const NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
