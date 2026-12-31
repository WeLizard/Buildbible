export const PROCEDURAL = 'procedural-motion';
export const AJIAN = 'ajian-motion';

const MODES = {
  gesture: ['Жест', 1.2, 18],
  walk: ['Ходьба', 1.5, 9, [1.18, 0.85, 1.48]],
  run: ['Бег', 1.5, 9, [3.42, 1.92, 4.05]],
  sprint: ['Спринт', 1.5, 9],
  reconstruct: ['Восстановление из поз', 0.1, 18],
};
const SIDE = ['Сторона персонажа', 'right'];
const CYCLES = ['Повторов', 1, 1, 3, 1];
const EVENTS = {
  shift: ['Перенос веса', 0.42, { side: SIDE, amount: ['Смещение, м', 0.042, 0, 0.064, 0.001] }],
  wave: ['Взмах кистью', 0.86, { side: SIDE, cycles: ['Взмахов', 2, 0.25, 5, 0.01], size: ['Размах, доля', 0.68, 0.1, 1, 0.01], yaw: ['Поворот, °', 0, -60, 60] }],
  nod: ['Кивок', 0.42, { amount: ['Наклон, °', 12, 2, 22], cycles: CYCLES }],
  look: ['Взгляд', 0.42, { yaw: ['Поворот, °', 25, -68, 68], pitch: ['Наклон, °', 0, -20, 40], roll: ['Крен, °', 0, -15, 15] }],
  shake: ['Покачивание головой', 0.42, { amount: ['Поворот, °', 14, 3, 30], cycles: CYCLES }],
  bow: ['Поклон', 0.42, { amount: ['Наклон, °', 19, 3, 36] }],
  arm: ['Движение руки', 0.86, { side: SIDE, lift: ['Подъём, °', 25, -30, 115], spread: ['Отведение, °', 10, -10, 70], bend: ['Сгиб локтя, °', 18, -5, 95], twist: ['Поворот предплечья, °', 0, -52, 52], wrist: ['Сгиб кисти, °', 0, -30, 30], roll: ['Крен кисти, °', 0, -30, 30] }],
  squat: ['Приседание', 0.42, { depth: ['Глубина, м', 0.29, 0.05, 0.4, 0.01] }],
  walk: ['Шаги', 0.84, { side: SIDE, count: ['Шагов', 2, 2, 14, 1], stride: ['Длина шага, м', 0.39, 0.15, 0.54, 0.01] }],
};

export const forAjian = kind => kind === 'human' || kind === 'upright';
export const ajianOff = env => env.engines(PROCEDURAL).find(x => x.id === AJIAN)?.off ?? 'Движок Ajian Motion не подключён';

export function greeting() {
  return { mode: 'gesture', label: 'Приветствие', seconds: 4, events: [
    { kind: 'shift', at: 0.25, duration: 3.35, side: 'right', amount: 0.042 },
    { kind: 'wave', at: 0.75, duration: 2.25, side: 'right', cycles: 2, size: 0.68, yaw: 0 },
    { kind: 'nod', at: 1.25, duration: 0.8, amount: 12, cycles: 1 },
  ] };
}

export function newRecipe(mode) {
  const [label, , , rate] = MODES[mode];
  if (mode === 'gesture') return greeting();
  return { mode, label, seconds: 4, ...(rate ? { speed: rate[0] } : {}), ...(mode === 'reconstruct' ? { keys: 7, poses: [] } : {}) };
}

export function eventOf(kind, at = 0.1, seconds = 4) {
  const [, min, fields] = EVENTS[kind];
  return { kind, at: kind === 'walk' ? Math.max(at, 0.24) : at, duration: Math.max(min, Math.min(kind === 'wave' ? 1.5 : 1, seconds - at - 0.01)),
    ...Object.fromEntries(Object.entries(fields).map(([key, [, value]]) => [key, value])) };
}

function within(n, min, max) { return Number.isFinite(n) && n >= min && n <= max; }

export function readPoses(raw) {
  const poses = Array.isArray(raw) ? raw : raw?.poses;
  if (!Array.isArray(poses) || poses.length < 2 || poses.length > 241 || poses.some(row => !Array.isArray(row) || row.length !== 207 || !row.every(Number.isFinite))) {
    throw new Error('В файле нужны позы Ajian Motion: от 2 до 241 строки по 207 чисел.');
  }
  return poses;
}

export function checkRecipe(recipe) {
  const mode = MODES[recipe.mode];
  if (!mode) return 'Выберите тип движения.';
  const [, min, max, rate] = mode;
  if (!within(recipe.seconds, min, max)) return `Длительность должна быть от ${min} до ${max} с.`;
  if (!recipe.label.trim() || /[<>&"\u0000-\u001f]/u.test(recipe.label) || Array.from(recipe.label).length > 32) return 'Введите название до 32 букв, цифр или знаков без кавычек, угловых скобок и &.';
  if (rate && !within(recipe.speed, rate[1], rate[2])) return `Скорость должна быть от ${rate[1]} до ${rate[2]} м/с.`;
  if (recipe.mode === 'reconstruct') {
    try { readPoses(recipe.poses); } catch (e) { return e.message; }
    if (![7, 13, 21].includes(recipe.keys)) return 'Выберите 7, 13 или 21 ключевую позу.';
  }
  if (recipe.mode !== 'gesture') return '';
  if (!recipe.events.length || recipe.events.length > 48) return 'В рецепте должно быть от 1 до 48 событий.';
  if (recipe.events.filter(event => event.kind === 'walk').length > 1) return 'Добавьте только одну группу шагов в жест.';
  for (const [i, event] of recipe.events.entries()) {
    const rule = EVENTS[event.kind];
    // Recipes opened from the CLI can have additional documented event kinds. The worker validates these.
    const [title, minimum, fields] = rule || [event.kind, 0.42, {}];
    const prefix = `Событие ${i + 1} «${title}»`;
    if (!within(event.at, 0.01, recipe.seconds - 0.1) || !within(event.duration, minimum, recipe.seconds) || event.at + event.duration > recipe.seconds - 0.009) {
      return `${prefix}: проверьте начало и длительность. До конца клипа должно оставаться 0,01 с.`;
    }
    for (const [key, [label, , low, high, step]] of Object.entries(fields)) {
      if (key === 'side' ? !['left', 'right'].includes(event.side ?? (event.kind === 'walk' ? 'right' : null)) : event[key] !== undefined && (!within(event[key], low, high) || step === 1 && !Number.isInteger(event[key]))) {
        return `${prefix}: проверьте поле «${label}».`;
      }
    }
    if (event.kind === 'walk' && (!within(event.duration / (event.count ?? 2), 0.42, 0.92) || event.at < 0.24 || recipe.seconds - (event.at + event.duration) < 0.28)) return `${prefix}: шаг должен занимать 0,42–0,92 с. Оставьте 0,24 с перед шагами и 0,28 с после.`;
    if (event.kind === 'wave' && (event.cycles ?? 1.45) / event.duration > 1.8) return `${prefix}: не больше 1,8 взмаха в секунду.`;
    if (['nod', 'shake'].includes(event.kind) && (event.cycles ?? 1) / event.duration > 2.4) return `${prefix}: не больше 2,4 повтора в секунду.`;
  }
  return '';
}

export function recipeFields(ctx, draft) {
  const { el, press } = ctx;
  const { recipe } = draft;
  const repaint = () => ctx.repaint();
  const [, minimum, maximum, rate] = MODES[recipe.mode];
  const set = (key, value) => { recipe[key] = value; };
  const pick = (title, items, value, change) => el('label', { class: 'bn-stack' }, title,
    el('select', { on: { change: ev => change(ev.target.value) } }, items.map(([id, name]) =>
      el('option', { value: id, selected: String(id) === String(value) }, name))));
  const field = (title, id, value, low, high, step, change) => el('label', { class: 'bn-stack' }, title,
    el('input', { type: 'number', required: true, min: low, max: high, step: step === 1 ? 1 : 'any', value, 'data-focus': id,
      on: { input: ev => change(ev.target.valueAsNumber) } }));
  const sides = [['right', 'Правая'], ['left', 'Левая']];
  const kinds = Object.entries(EVENTS).map(([id, [title]]) => [id, title]);

  function eventFields(event, i) {
    const [title, min, fields] = EVENTS[event.kind] || [event.kind, 0.42, {}];
    const change = (key, value) => { event[key] = value; };
    return el('fieldset', { class: 'bn-ajian-event' }, el('legend', {}, title),
      el('div', { class: 'bn-pair' },
        field('Начало, с', `ajian-at-${i}`, event.at, 0.01, maximum, 0.01, v => change('at', v)),
        field('Длительность, с', `ajian-span-${i}`, event.duration, min, maximum, 0.01, v => change('duration', v)),
        Object.entries(fields).map(([key, [label, fallback, low, high, step]]) => key === 'side'
          ? pick(label, sides, event.side || fallback, v => change('side', v))
          : field(label, `ajian-${key}-${i}`, event[key] ?? fallback, low, high, step, v => change(key, v)))),
      el('div', { class: 'bn-acts' }, press('Удалить событие', () => { recipe.events.splice(i, 1); repaint(); }, { cls: 'is-low' })));
  }

  async function loadPoses(file) {
    if (!file) return;
    try {
      if (file.size > 2_000_000) throw new Error('Размер файла с позами должен быть до 2 МБ.');
      const raw = JSON.parse(await file.text());
      const poses = readPoses(raw);
      set('poses', poses);
      const seconds = raw.seconds ?? raw.duration;
      if (within(seconds, minimum, maximum)) set('seconds', seconds);
      draft.poseFile = file.name;
    } catch (e) { ctx.toast(`Позы не прочитаны: ${e.message}`, 'bad'); }
    repaint();
  }

  return [
    pick('Тип движения', Object.entries(MODES).map(([id, [title]]) => [id, title]), recipe.mode, mode => { draft.recipe = newRecipe(mode); draft.poseFile = ''; repaint(); }),
    el('label', { class: 'bn-stack' }, 'Название', el('input', { type: 'text', value: recipe.label, required: true, maxlength: 32, 'data-focus': 'ajian-label', on: { input: ev => set('label', ev.target.value) } })),
    el('div', { class: 'bn-pair' }, field('Длительность, с', 'ajian-seconds', recipe.seconds, minimum, maximum, 0.01, v => set('seconds', v)),
      rate ? field('Скорость, м/с', 'ajian-speed', recipe.speed ?? rate[0], rate[1], rate[2], 0.01, v => set('speed', v)) : null),
    recipe.mode === 'reconstruct' ? [
      el('label', { class: 'bn-stack' }, 'Файл JSON с позами на месте', el('input', { type: 'file', accept: '.json,application/json', on: { change: ev => loadPoses(ev.target.files[0]) } }),
        recipe.poses.length ? el('small', {}, [draft.poseFile, `Поз в файле: ${recipe.poses.length}`].filter(Boolean).join(' · ')) : null),
      pick('Ключевых поз', [[7, '7'], [13, '13'], [21, '21']], recipe.keys, v => set('keys', Number(v))),
    ] : null,
    recipe.mode === 'gesture' ? [
      recipe.events.map(eventFields),
      el('div', { class: 'bn-pair' },
        pick('Новое событие', kinds, draft.nextKind, v => { draft.nextKind = v; }),
        el('div', { class: 'bn-acts' }, press('Добавить событие', () => { recipe.events.push(eventOf(draft.nextKind, 0.1, recipe.seconds)); repaint(); }, { disabled: recipe.events.length >= 48 }))),
    ] : null,
  ];
}
