// Fields of a walk and a run made by numbers: how fast, how long a step, how long the clip. The numbers and the usual
// step repeat ../../gait.py; tests/test_motion_gait_ui.mjs holds them equal.
export const GAIT = 'gait-motion';

import { joints, standing } from './carry.mjs';

const BASE = 0.85;  // the hips of a grown man over his toe joints, metres: the limits below are for him
const LEG = 0.76;   // and over his ankles
export const LIMITS = { walk: { speed: [0.3, 2.2], step: [0.2, 0.85] }, run: { speed: [1.6, 5], step: [0.4, 1.7] } };
export const RHYTHM = { walk: [25, 200], run: [110, 240] };  // steps a minute: more often the legs jerk, more rarely a run turns into leaps
export const SECONDS = [0.3, 20], HIPS = [0.05, 5];
const TITLE = { walk: 'Ходьба', run: 'Бег' }, USUAL = { walk: 1.3, run: 3 };
const PACES = { walk: [['Не спеша', 0.8], ['Обычно', 1.3], ['Быстро', 1.9]], run: [['Трусцой', 2.2], ['Обычно', 3], ['Быстро', 4.4]] };

const near = v => Math.round(v * 100) / 100;
const said = v => String(near(v)).replace('.', ',');
const within = (v, [low, high]) => Number.isFinite(v) && v >= low - 5e-3 && v <= high + 5e-3;

/** A small body walks slower and by shorter steps: lengths go by the size, speeds by its root. At a named speed the step is
 *  held to what still looks like a walk or a run. */
export function limits(mode, hips = BASE, speed = NaN) {
  const size = hips / BASE, root = Math.sqrt(size), by = (pair, k) => pair.map(v => v * k), [short, long] = LIMITS[mode].step;
  const minute = 60 * speed / root, step = Number.isFinite(minute) ? [Math.max(short, minute / RHYTHM[mode][1]), Math.min(long, minute / RHYTHM[mode][0])] : [short, long];
  return { speed: by(LIMITS[mode].speed, root), step: by(step, size) };
}

/** The step people take by themselves at this speed. */
export function usualStep(mode, speed, hips = BASE) {
  const size = hips / BASE, pace = speed / Math.sqrt(size);
  return (mode === 'walk' ? 0.62 * (pace / 1.16) ** 0.42 : pace / (2.55 + 0.1 * pace)) * size;
}

export const newGait = (mode = 'walk', hips = BASE) => ({ mode, label: TITLE[mode], seconds: 4, speed: near(USUAL[mode] * Math.sqrt(hips / BASE)), step: null, hips: near(hips) });

export function checkGait(recipe) {
  if (!TITLE[recipe.mode]) return 'Выберите ходьбу или бег.';
  if (!recipe.label?.trim() || Array.from(recipe.label).length > 32) return 'Введите название до 32 знаков.';
  if (!within(recipe.hips, HIPS)) return `Высота таза от ${said(HIPS[0])} до ${said(HIPS[1])} м.`;
  if (!within(recipe.seconds, SECONDS)) return `Длительность от ${said(SECONDS[0])} до ${said(SECONDS[1])} с.`;
  const { speed, step } = limits(recipe.mode, recipe.hips, recipe.speed), who = TITLE[recipe.mode];
  if (!within(recipe.speed, speed)) return `${who} при таком росте: скорость от ${said(speed[0])} до ${said(speed[1])} м/с.`;
  if (recipe.step !== null && !within(recipe.step, step)) return `${who} при таких росте и скорости: длина шага от ${said(step[0])} до ${said(step[1])} м.`;
  return '';
}

/** What will come out: a clip is a whole number of rounds of two steps, or it would not repeat without a seam. */
export function outcome(recipe) {
  const step = recipe.step ?? usualStep(recipe.mode, recipe.speed, recipe.hips), rounds = Math.max(1, Math.round(recipe.seconds * recipe.speed / (2 * step)));
  return { step, steps: rounds * 2, seconds: rounds * 2 * step / recipe.speed, perMinute: Math.round(60 * recipe.speed / step) };
}

export const outcomeWords = recipe => {
  if (checkGait(recipe)) return checkGait(recipe);
  const o = outcome(recipe);
  return `Выйдет ${said(o.seconds)} с: ${o.steps} ${o.steps % 10 > 1 && o.steps % 10 < 5 && (o.steps < 10 || o.steps > 20) ? 'шага' : 'шагов'} по ${said(o.step)} м, ${o.perMinute} в минуту. Повторяется без шва.`;
};

/** A step of his own goes along with the speed: at another one it may be too long or too short. */
const held = recipe => {
  if (recipe.step === null) return recipe;
  const [short, long] = limits(recipe.mode, recipe.hips, recipe.speed).step;
  return { ...recipe, step: Math.min(near(long), Math.max(near(short), recipe.step)) };
};
/** The same gait of another body: its steps are longer and rarer by its size. */
const grown = (recipe, hips) => {
  const k = hips / recipe.hips;
  return within(hips, HIPS) && within(recipe.hips, HIPS) ? { hips, speed: near(recipe.speed * Math.sqrt(k)), step: recipe.step === null ? null : near(recipe.step * k) } : { hips };
};

/** The height of the hips the recipe is to have for this body. The clip is put on him by the joints both have (carry.mjs): one without
 *  toes is measured by the ankles, and a clip of that height would go faster than was asked. */
export function hipsOf(perf) {
  const body = joints(perf), high = standing(perf);
  return body.toeL >= 0 || body.toeR >= 0 ? high : high * BASE / LEG;
}

/** The height of the hips is the character's own, whenever he comes into the scene. One typed by hand stays, and a saved recipe keeps what it was made with. */
export function fitTo(draft, stand) {
  if (!stand || draft.source || draft.ownHips || Math.abs(draft.recipe.hips - stand) < 0.005) return;
  draft.recipe = held({ ...draft.recipe, ...grown(draft.recipe, near(stand)) });
}

/** Why the height was not taken from the character, in words for the person. */
const WHY = {
  none: 'Персонаж не выбран, поэтому взят рост взрослого человека. На другом росте скорость выйдет другой.',
  away: 'Высота таза меряется по персонажу в сцене. Его там пока нет, поэтому взят взрослый человек. На другом росте скорость выйдет другой.',
  coming: 'Открываю персонажа, чтобы взять его рост…',
  here: 'У персонажа не нашлись таз или стопы. Впишите высоту таза сами.',
};

/** ctx: { el, press, repaint }; draft: { recipe, source, ownHips }; body — the character it is made for: `stand`, the height of his hips,
    0 when it is not known; `place` — here in the scene, coming, away, none; `bring` puts him there. */
export function gaitFields(ctx, draft, { stand = 0, place = 'none', bring = null } = {}) {
  const { el, press } = ctx;
  fitTo(draft, stand);
  const { recipe } = draft, bounds = limits(recipe.mode, recipe.hips, recipe.speed);
  const line = el('p', { class: 'bn-muted', role: 'status' }, outcomeWords(recipe));
  const touch = change => { Object.assign(recipe, change); line.textContent = outcomeWords(held(recipe)); };
  const again = change => { touch(change); Object.assign(recipe, held(recipe)); ctx.repaint(); };
  const seg = (name, list, chosen, on) => el('div', { class: 'bn-seg', role: 'group', 'aria-label': name }, list.map(([id, title]) => el('button', { type: 'button', 'aria-pressed': String(id === chosen), on: { click: () => on(id) } }, title)));
  const slide = (key, title, unit, value, [low, high]) => {
    const words = v => `${said(v)} ${unit}`, told = el('output', {}, words(value));
    return el('label', { class: 'bn-stack' }, title, el('span', { class: 'bn-weight' },
      el('input', { type: 'range', min: near(low), max: near(high), step: 0.01, value, 'aria-label': title, 'aria-valuetext': words(value), 'data-focus': `gait-${key}`,
        on: { input: ev => { const v = Number(ev.target.value); touch({ [key]: v }); told.textContent = words(v); }, change: () => again({}) } }), told));
  };
  const number = (key, title, [low, high]) => el('label', { class: 'bn-stack' }, title, el('input', { type: 'number', required: true, min: low, max: high, step: 'any', value: recipe[key], 'data-focus': `gait-${key}`,
    on: { change: ev => { if (key === 'hips') draft.ownHips = true; again(key === 'hips' ? grown(recipe, ev.target.valueAsNumber) : { [key]: ev.target.valueAsNumber }); } } }));
  const paces = PACES[recipe.mode].map(([title, v]) => [near(v * Math.sqrt(recipe.hips / BASE)), title]);
  const other = stand && Math.abs(stand - recipe.hips) >= 0.005;
  return [
    seg('Ходьба или бег', Object.entries(TITLE), recipe.mode, mode => { if (mode === recipe.mode) return; const own = Object.values(TITLE).includes(recipe.label) ? {} : { label: recipe.label }; again({ ...newGait(mode, recipe.hips), seconds: recipe.seconds, ...own }); }),
    slide('speed', 'Скорость', 'м/с', recipe.speed, bounds.speed),
    el('div', { class: 'bn-chips' }, paces.map(([v, title]) => el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(Math.abs(v - recipe.speed) < 0.005), on: { click: () => again({ speed: v }) } }, title))),
    el('label', { class: 'bn-check-line' }, el('input', { type: 'checkbox', checked: recipe.step === null, 'data-focus': 'gait-own-step', on: { change: ev => again({ step: ev.target.checked ? null : Math.min(bounds.step[1], Math.max(bounds.step[0], near(usualStep(recipe.mode, recipe.speed, recipe.hips)))) }) } }), 'Длина шага сама, по скорости'),
    recipe.step === null ? null : slide('step', 'Длина шага', 'м', recipe.step, bounds.step),
    el('div', { class: 'bn-pair' }, number('seconds', 'Длительность, с', SECONDS), number('hips', 'Высота таза, м', HIPS)),
    other ? press(`Взять с персонажа: ${said(stand)} м`, () => { draft.ownHips = false; again(grown(recipe, near(stand))); }, { cls: 'is-low' })
      : stand || draft.source || draft.ownHips ? null : [el('p', { class: 'bn-muted', role: place === 'coming' ? 'status' : undefined }, WHY[place]), place === 'away' && bring ? press('Поставить персонажа в сцену', bring, { cls: 'is-low' }) : null],
    el('label', { class: 'bn-stack' }, 'Название', el('input', { type: 'text', value: recipe.label, required: true, maxlength: 32, 'data-focus': 'gait-label', on: { input: ev => touch({ label: ev.target.value }) } })),
    line,
  ];
}
