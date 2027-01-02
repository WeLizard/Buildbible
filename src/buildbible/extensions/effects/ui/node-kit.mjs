// What a node is, in words, and what can be done with a graph. No document here: the board is drawn by node-editor.mjs.
import { chain, control, normalOf, signal, spec } from './flow.mjs';

export const PARTS = [['birth', 'Рождение', 'где и когда'], ['move', 'Движение', 'что их несёт'], ['look', 'Вид', 'как выглядят'], ['paint', 'Рисунок', 'сама картинка'], ['signal', 'Управление', 'что ведёт силу']];
/** Every node: [part, name, what it does]. */
export const NODES = {
  shape: ['birth', 'Форма выпуска', 'Кольцо, диск, шар, линия: откуда летят и куда'],
  throw: ['birth', 'Бросок', 'Начальная скорость по сторонам: снаряд, стрела, метеор'],
  waves: ['birth', 'Волны', 'Выпускает порциями, с паузами'],
  born: ['birth', 'Из частиц слоя', 'Брызги там, где упала капля; дым за искрой'],
  frames: ['birth', 'По кадрам', 'Рисует рывками, как рисованный мультфильм'],
  wind: ['move', 'Ветер', 'Сносит в одну сторону'],
  gravity: ['move', 'Тяжесть', 'Тянет вниз, с минусом — вверх'],
  curl: ['move', 'Живые завихрения', 'Плавный поток, как дым и волшебная пыль'],
  turbulence: ['move', 'Дрожь', 'Мелко трясёт каждую частицу'],
  vortex: ['move', 'Закрутка', 'Поворачивает путь частиц вокруг вертикали'],
  orbit: ['move', 'Кружение', 'Водит по кругу вокруг середины и стягивает к ней'],
  attract: ['move', 'Притяжение', 'Тянет к точке, с минусом — отталкивает'],
  chaos: ['move', 'Странный аттрактор', 'Ведёт по бесконечной фигуре из формул: бабочка Лоренца, клубок, лента'],
  brake: ['move', 'Торможение', 'Гасит скорость'],
  floor: ['move', 'Пол', 'Частицы ударяются и отскакивают'],
  block: ['move', 'Преграда', 'Плоскость, шар, столб или ящик: частицы бьются, катятся и обтекают. Или не выпускает изнутри'],
  size: ['look', 'Размер', 'Меняет размер за жизнь'],
  pop: ['look', 'Пружинка', 'Раздувается с перехлёстом и дрожит'],
  stretch: ['look', 'Вытянуть по ходу', 'Чем быстрее, тем длиннее: искры, дождь'],
  ramp: ['look', 'Градиент', 'Четыре цвета от рождения до конца'],
  color: ['look', 'Два цвета', 'От одного цвета к другому'],
  opacity: ['look', 'Прозрачность', 'Появление и угасание'],
  glow: ['look', 'Свечение', 'Накаляет цвет и даёт ореол'],
  lamp: ['look', 'Свет вокруг', 'Слой светит как лампа: на стены, на персонажа и на дым рядом'],
  bend: ['look', 'Искажение воздуха', 'Жар, ударная волна, линза или воронка: гнётся всё, что за частицей'],
  erode: ['look', 'Разъедание', 'Тает с краёв клочьями, а не бледнеет'],
  ink: ['look', 'Контур и тень', 'Обводка вокруг всего клуба, рисованная тень'],
  tail: ['look', 'Хвост', 'Лента по пройденному пути'],
  web: ['look', 'Нити', 'Соединяет близкие частицы светящимися нитями'],
  bolt: ['look', 'Разряд', 'Ветвистая молния от частицы к точке, к середине или к соседке'],
  flat: ['look', 'Лежит на плоскости', 'Рисунок лежит на земле или стене, а не смотрит на камеру'],
  face: ['look', 'Куда смотрит', 'Остриём или плоскостью: от середины, по ходу или вверх'],
  stream: ['paint', 'Поток по форме', 'Рисунок течёт по трубе, куполу, кольцу или серпу и рвётся клочьями'],
  sheet: ['paint', 'Кадры с листа', 'Картинка с сеткой рисунков: движение по кадрам или каждой частице свой рисунок'],
  warp: ['paint', 'Исказить потоком', 'Языки, волны, дымка из любого рисунка'],
  twist: ['paint', 'Скрутить', 'Закручивает рисунок водоворотом'],
  repeat: ['paint', 'Размножить по кругу', 'Лепестки, лучи, венец из одного рисунка'],
  texture: ['paint', 'Фактура', 'Облака, гребни, мрамор, блики воды, узор Тьюринга или ячейки поверх рисунка'],
  mask: ['paint', 'Маска', 'Показывает часть: круг, снизу вверх, сбоку, по дуге'],
  tones: ['paint', 'Рисованные тона', 'Несколько ровных тонов, как в аниме'],
  hue: ['paint', 'Оттенок', 'Перекрашивает любую картинку: поворот по радуге, насыщенность, яркость'],
  tinge: ['paint', 'Окрасить стихией', 'Перекрашивает всё, что нарисовано, в четыре цвета: тёмное — тёмным, яркое — ярким'],
  flare: ['paint', 'Проблески внутри', 'Вспышки освещают тело изнутри в разных местах, как молния в туче'],
  heat: ['paint', 'Цвет по яркости', 'Тёмный край, яркая середина: огонь, плазма, лёд'],
  curve: ['signal', 'Кривая', 'Своя сила в начале, середине и конце'],
  wave: ['signal', 'Волна', 'Ровно нарастает и спадает'],
  bell: ['signal', 'Колокол Гаусса', 'Мягко поднимается к одному мгновению и так же мягко уходит'],
  spring: ['signal', 'Пружина', 'Доходит до полной силы с перехлёстом и успокаивается'],
  kick: ['signal', 'Удар', 'Быстро вспыхивает и долго гаснет'],
  flicker: ['signal', 'Мерцание', 'Неровно дрожит, как свеча'],
  window: ['signal', 'Отрезок жизни', 'Включает ноду только на время'],
  touch: ['signal', 'После удара', 'Молчит, пока частица не коснётся пола или преграды'],
};
export const names = Object.fromEntries(Object.entries(NODES).map(([type, n]) => [type, n[1]]));
export const partOf = type => NODES[type][0];

const LABELS = { x: 'Вправо', y: 'Вверх', z: 'К зрителю', g: 'Сила', power: 'Сила', frequency: 'Частота', speed: 'Скорость', level: 'Высота', bounce: 'Отскок', friction: 'Трение', start: 'Начало', mid: 'Середина', end: 'Конец', phase: 'Сдвиг',
  form: 'Форма', size: 'Размер', out: 'Наружу', around: 'По кругу', even: 'Ровно', count: 'Сколько', pause: 'Пауза, с', layer: 'Слой', when: 'Когда', carry: 'Берут скорость', scale: 'Мелкость', flow: 'Течение', near: 'Ближе не тянет',
  axis: 'Ось', pull: 'К середине', lift: 'Вдоль оси', a: 'Рождение', b: 'Дальше', c: 'Потом', d: 'Конец', halo: 'Ореол', amount: 'Сила', most: 'Не длиннее, раз', grain: 'Мелкость', soft: 'Мягкость края', width: 'Ширина', color: 'Цвет', shade: 'Тень',
  to: 'До', jag: 'Излом', forks: 'Ветки', turns: 'Обороты', spin: 'Вращение', radius: 'От середины', turn: 'Поворот, °', kind: 'Какая', always: 'Длиннее всегда',
  time: 'Длина, с', reach: 'Длина нити', bright: 'Яркость', rate: 'Кадров в секунду', peak: 'Вспышка на', fall: 'Гаснет', lift: 'Жарче', cool: 'Остывает', columns: 'Кадров в ряд', rows: 'Рядов', smooth: 'Плавность', times: 'Повторов', depth: 'Глубина', by: 'Куда', how: 'Чем', rise: 'Ближе к вертикали', roll: 'Повернуть, °', swirl: 'Закрутка', relief: 'Рельеф', cut: 'Прорехи', fade: 'Тает к концу', rim: 'Края формы', from: 'С', edge: 'Плавность',
  particleCount: 'Количество', particleLife: 'Жизнь, с', particleSpeed: 'Скорость', emissionDuration: 'Выпуск, с', particleSpread: 'Конус, °', emitterRadius: 'Радиус', particleSize: 'Размер', sizeEnd: 'Размер в конце', gravity: 'Тяжесть', drag: 'Воздух', seed: 'Случайность' };
const OWN = { lamp: { reach: 'Как далеко' }, bend: { kind: 'Как', size: 'Шире частицы', body: 'Видна сама частица' }, hue: { turn: 'По радуге, °', rich: 'Насыщенность', bright: 'Яркость' }, block: { size: 'Ширина', tall: 'Высота', turn: 'Наклон вбок, °', lean: 'Наклон к зрителю, °', gap: 'Отступ', side: 'Частицы' }, vortex: { speed: 'Вращение' }, gravity: { g: 'Ускорение' }, pop: { speed: 'Дрожь' }, stretch: { amount: 'Вытянуть' }, flicker: { speed: 'Быстрота' }, bolt: { to: 'Куда бьёт', rate: 'Меняется, раз/с' }, flat: { x: 'Наклон, °', y: 'Разворот, °' }, tones: { count: 'Тонов' }, touch: { soft: 'Нарастает, с' }, sheet: { count: 'Всего кадров', take: 'Как', lift: 'Приподнять' }, heat: { a: 'Край', b: 'Ближе', c: 'Ярче', d: 'Середина' }, tinge: { a: 'Тёмное', b: 'Темнее', c: 'Светлее', d: 'Светлое', lift: 'Светлее всё', shine: 'Яркое светит' }, flare: { rate: 'Вспышек в секунду' }, bell: { peak: 'Вершина на' }, spring: { times: 'Качнётся, раз', fall: 'Успокаивается' }, mask: { form: 'Как' } };
export const labelOf = (type, key) => OWN[type]?.[key] || LABELS[key];
const SAID = { heat: 'Жар', lens: 'Линза', wave: 'Ударная волна', twist: 'Воронка', in: 'Внутри', plane: 'Плоскость', pillar: 'Столб', ring: 'Кольцо', disc: 'Диск', sphere: 'Сфера', ball: 'Шар', line: 'Линия', box: 'Куб', dome: 'Купол', helix: 'Спираль', wings: 'Крылья', out: 'От середины', way: 'По ходу', top: 'Вверх', tip: 'Остриём', plate: 'Плоскостью', tongues: 'Языки огня', veins: 'Жилки', billows: 'Клубы', bands: 'Ленты вокруг', death: 'Когда исчезла', hit: 'Когда ударилась', along: 'По всему пути', y: 'Вертикаль', z: 'К зрителю',
  point: 'В точку', middle: 'В середину', next: 'По цепочке', near: 'В ближайшую', axis: 'К оси', hexes: 'Соты', ridges: 'Гребни', marble: 'Мрамор', caustics: 'Блики воды', maze: 'Узор Тьюринга', gauss: 'Облако Гаусса', sunflower: 'Подсолнух', knot: 'Узел', heart: 'Сердце', lorenz: 'Бабочка Лоренца', aizawa: 'Шар с осью', thomas: 'Клубок', halvorsen: 'Три петли', clouds: 'Облака', streaks: 'Струи', cells: 'Зёрна', scales: 'Чешуя', life: 'Один раз за жизнь', loop: 'По кругу, вразнобой', own: 'Каждой свой рисунок', round: 'По кругу от центра', up: 'Снизу вверх', side: 'Слева направо', arc: 'По дуге' };
const OWN_SAID = { block: { out: 'Не пускает внутрь', in: 'Не выпускает наружу', box: 'Ящик' } };
export const choiceOf = (value, type = '') => OWN_SAID[type]?.[value] || SAID[value] || value;

const firstDrive = type => (['color', 'size', 'opacity', 'ramp', 'erode', 'sheet'].includes(type) || (signal(type) && type !== 'touch') ? 'life' : 'one');
/** Puts a new node into the graph: one of the stream goes after the chosen one (or where its kind belongs), a signal takes the chosen one in hand. */
export function insert(flow, type, id, chosen = '', { drive = '' } = {}) {
  const at = flow.nodes.find(n => n.id === chosen), n = { id, type, enabled: true, params: Object.fromEntries(Object.entries(spec.params[type]).map(([k, v]) => [k, normalOf(v)])), drive: drive || firstDrive(type) };
  if (signal(type)) {
    const to = at || flow.nodes.find(one => one.id === flow.output);
    if (drive) { /* it is led by the wire the person has pulled, and leads nothing yet */ } else {
      if (!to) throw new Error('Сначала добавь ноду частиц, например «Размер»: этой нодой управляют другой.');
      if (to.drive !== 'one') n.drive = to.drive;
      to.drive = id;
    }
  } else {
    const births = pathOf(flow).filter(one => partOf(one.type) === 'birth');
    const after = at && !signal(at.type) ? at.id : chosen === 'source' ? 'source' : partOf(type) === 'birth' ? births.at(-1)?.id || 'source' : flow.output;
    for (const one of flow.nodes) if (one.from === after) one.from = id;
    if (flow.output === after) flow.output = id;
    n.from = after;
  }
  flow.nodes.push(n);
  return n;
}
/** Takes a node out; what went through it goes on past it. */
export function remove(flow, id) {
  const old = flow.nodes.find(n => n.id === id);
  if (!old) return;
  flow.nodes = flow.nodes.filter(n => n !== old);
  for (const n of flow.nodes) { if (n.from === id) n.from = old.from; if (n.drive === id) n.drive = old.drive; }
  if (flow.output === id) flow.output = old.from;
}
/** The nodes of the stream from the source to the way out. */
export function pathOf(flow) {
  const nodes = new Map(flow.nodes.map(n => [n.id, n])), path = [];
  for (let id = flow.output; nodes.has(id) && path.length <= nodes.size; id = nodes.get(id).from) path.unshift(nodes.get(id));
  return path;
}

/** The graph as far as this node: what the particles are once it has done its part. */
export function upTo(flow, id) {
  const nodes = new Map(flow.nodes.map(n => [n.id, n])), kept = new Set();
  for (const way = [id]; way.length;) { const n = nodes.get(way.pop()); if (n && !kept.has(n)) { kept.add(n); way.push(n.drive, n.from); } }
  return { ...flow, nodes: flow.nodes.filter(n => kept.has(n)), output: id };
}
/** The cards of the stream that stand side by side and do one part of the work: [{part, title, box}]. ``boxes`` — id → [x, y, width, height]. Where another card
 *  has been put among them there is no frame round them. */
export function zonesOf(flow, boxes, pad = 11) {
  const runs = [];
  for (const [id, part] of [['source', 'birth'], ...pathOf(flow).map(n => [n.id, partOf(n.type)])]) { if (runs.at(-1)?.part === part) runs.at(-1).ids.push(id); else runs.push({ part, ids: [id] }); }
  const around = ids => {   // null when somebody else's card stands inside
    const mine = ids.map(id => boxes.get(id)), x = Math.min(...mine.map(b => b[0])) - pad, y = Math.min(...mine.map(b => b[1])) - pad, right = Math.max(...mine.map(b => b[0] + b[2])) + pad, low = Math.max(...mine.map(b => b[1] + b[3])) + pad;
    const mixed = [...boxes].some(([id, b]) => !ids.includes(id) && b[0] < right && b[0] + b[2] > x && b[1] < low && b[1] + b[3] > y);
    return mixed ? null : [x, y, right - x, low - y];
  };
  return runs.flatMap(({ part, ids }) => {
    const heaps = [];
    for (const id of ids) { const last = heaps.at(-1); if (last && around([...last, id])) last.push(id); else heaps.push([id]); }   // a card taken away from its own gets a frame of its own
    return heaps.flatMap(heap => { const box = around(heap); return box ? [{ part, title: PARTS.find(p => p[0] === part)[1], box }] : []; });
  });
}

/** The smallest scale at which the cards can still be read. */
export const READ = 0.5;
/** Where the cards stand: the stream goes in a row, and each signal lies under what it leads. A long stream goes on in a second row, a third, when the cards are seen larger
 *  so. ``sizes`` — id → [width, height]; ``room`` — [width, height] of the board. */
export function arrange(flow, sizes, { gap = 34, left = 24, top = 44, room = null } = {}) {
  const wide = id => sizes.get(id)?.[0] ?? 190, high = id => sizes.get(id)?.[1] ?? 120, path = pathOf(flow), rest = flow.nodes.filter(n => !signal(n.type) && !path.includes(n));
  const drivers = flow.nodes.filter(n => signal(n.type)).sort((a, b) => lead(flow, a.id) - lead(flow, b.id)), stream = ['source', ...path.map(n => n.id), 'sink'], parts = ['birth', ...path.map(n => partOf(n.type)), ''];
  const long = ids => ids.reduce((sum, id) => sum + wide(id) + gap, -gap), all = long(stream);
  /** The stream cut into rows no longer than this; where a part of the work would be torn, the row ends before it. */
  function cut(most) {
    const rows = [[]];
    for (const [i, id] of stream.entries()) {
      const row = rows.at(-1), fresh = parts[i] !== parts[i - 1], whole = fresh ? stream.slice(i, parts.findIndex((p, j) => j > i && p !== parts[i]) >>> 0) : [];   // >>> 0: to the very end, when it is the last
      if (row.length && (long([...row, id]) > most || (fresh && long(row) > most * 0.6 && long([...row, ...whole]) > most))) rows.push([id]); else row.push(id);
    }
    return rows;
  }
  function stand(rows) {
    const at = new Map(), placed = new Set(); let y = top, last = top;
    for (const row of rows) {
      let x = left;
      for (const id of row) { at.set(id, [x, y]); x += wide(id) + gap; }
      const from = row[0] === 'source' ? left + wide('source') + gap : left, own = [], ends = [];
      for (const n of drivers) { if (placed.has(n.id)) continue; const led = flow.nodes.find(one => one.drive === n.id && (at.has(one.id) || own.includes(one))); if (led || row === rows.at(-1)) { own.push(n); placed.add(n.id); } }
      const tall = Math.max(0, ...own.map(n => high(n.id))) + gap, low = y + Math.max(0, ...row.filter(id => id !== 'source').map(high)) + gap;   // how far each line of signals is taken
      for (const n of own) {
        const led = flow.nodes.find(one => one.drive === n.id && at.has(one.id)), want = Math.max(from, led ? at.get(led.id)[0] - (signal(led.type) ? wide(n.id) + gap : 0) : 0);
        let line = ends.findIndex(end => end <= want); if (line < 0) { line = ends.length; ends.push(0); }
        at.set(n.id, [want, low + line * tall]); ends[line] = want + wide(n.id) + gap;
      }
      last = low + ends.length * tall;
      y = Math.max(last, row[0] === 'source' ? y + high('source') + gap : 0) + gap;
    }
    let x = left + wide('source') + gap;
    for (const n of rest) { at.set(n.id, [x, last]); x += wide(n.id) + gap; }
    return at;
  }
  /** How large the cards come out on the board. */
  const seen = at => Math.min(1, room[0] / (Math.max(...[...at].map(([id, p]) => p[0] + wide(id))) + 40), room[1] / (Math.max(...[...at].map(([id, p]) => p[1] + high(id))) + 30));
  let best = stand([stream]);
  if (!room?.[0] || !room[1]) return best;
  let size = seen(best);
  for (let n = 2; n <= 5 && n < stream.length; n += 1) {
    let most = all / n, rows = cut(most);
    while (rows.length > n) { most += 40; rows = cut(most); }
    const made = stand(rows), now = seen(made);
    if (now > size * 1.12) { best = made; size = now; }
  }
  return size < READ ? stand(cut(room[0] / READ - left - 40)) : best;   // a small board: as wide as it is, the rest lower down
}
const lead = (flow, id) => { const path = pathOf(flow), at = path.findIndex(n => n.drive === id); return at < 0 ? 999 : at; };

/** What a signal gives through the life of a particle: points from 0 to 1 for a small drawing. */
export function courseOf(flow, id, points = 48) {
  const nodes = new Map(flow.nodes.map(n => [n.id, { ...n, enabled: n.id === id || n.enabled }]));
  return Array.from({ length: points + 1 }, (_, i) => [i / points, control(nodes, id, i / points, 0.37, i / points > 0.5 ? i / points - 0.5 : Infinity)]);
}

const SVG = 'http://www.w3.org/2000/svg';
/** The course of a signal as a line; ``look`` — its class. */
export function courseLine(points, look) {
  const s = document.createElementNS(SVG, 'svg'), path = document.createElementNS(SVG, 'path');
  for (const [k, v] of Object.entries({ class: look, viewBox: '0 0 100 34', preserveAspectRatio: 'none', 'aria-hidden': 'true' })) s.setAttribute(k, v);
  path.setAttribute('d', points.map(([x, y], i) => `${i ? 'L' : 'M'}${(x * 100).toFixed(1)} ${(31 - y * 28).toFixed(1)}`).join('')); s.append(path);
  return s;
}
/** How a signal goes when it has just been added. */
export function courseIcon(type) { const flow = chain([['glow', {}, [type, {}]]]); return courseLine(courseOf(flow, flow.nodes[0].id), 'ef-node-pic ef-course'); }

const plain = text => text.toLowerCase().replaceAll('ё', 'е');
/** The nodes found by words, by parts; ``stream``: true — only those of the stream, false — only signals. */
export function found(words = '', stream = null) {
  const asked = plain(words.trim()).split(/\s+/).filter(Boolean);
  const hit = type => { const [part, name, about] = NODES[type], all = plain(`${name} ${about} ${PARTS.find(p => p[0] === part)[1]} ${type}`); return asked.every(w => all.includes(w)); };
  const fit = Object.keys(NODES).filter(type => (stream === null || stream !== signal(type)) && hit(type));
  const first = type => Number(!plain(names[type]).includes(asked[0] || ''));
  return PARTS.map(([part, title, about]) => ({ part, title, about, types: fit.filter(t => partOf(t) === part).sort((a, b) => first(a) - first(b)) })).filter(p => p.types.length);
}

/** One step of a value under the hand, and the value put on it. */
export const stepOf = ([from, to], whole = false) => (whole ? 1 : 10 ** Math.floor(Math.log10(Math.max(1e-6, to - from) / 200)));
export const onStep = (value, [from, to], whole = false) => { const s = stepOf([from, to], whole), v = Math.round(value / s) * s; return Number(Math.max(from, Math.min(to, v)).toFixed(6)); };
