// A movement by a recipe: the programs that make it from numbers, the fields each of them has, and what of a finished
// job is kept beside the movement. The recipe is kept too, so a take can be opened again, changed and made anew.
import { AJIAN, checkRecipe, greeting, recipeFields } from './ajian.mjs';
import { GAIT, checkGait, gaitFields, newGait } from './gait.mjs';

export const PROCEDURAL = 'procedural-motion';

/** `way` — its name among the ways of the capture tab and in the names of the kept files; `title` stands in the note of a take;
    `measured` — it is made to the size of the character, so he is wanted in the scene. */
export const MAKERS = [
  { id: GAIT, way: 'gait', title: 'Ходьба и бег', about: 'Скорость и длина шага — числами. Клип повторяется без шва и считается за секунды', doing: 'Делаю шаги', fresh: stand => newGait('walk', stand || undefined), check: checkGait, fields: gaitFields, measured: true,
    files: { recipe_json: 'Рецепт JSON', sheet_png: 'Кадры спереди и сбоку', checks_json: 'Проверки JSON' } },
  { id: AJIAN, way: 'ajian', title: 'Ajian Motion', about: 'Ходьба, бег, жесты по событиям и восстановление из поз', doing: 'Делаю движение в Ajian Motion', fresh: greeting, check: checkRecipe, fields: recipeFields,
    files: { recipe_json: 'Рецепт JSON', motion_json: 'Движение JSON', motion_bvh: 'Движение BVH', sheet_png: 'Кадры спереди и сбоку', checks_json: 'Проверки JSON' } },
];

export const forRecipes = kind => kind === 'human' || kind === 'upright';
export const makerOf = engine => MAKERS.find(x => x.id === engine) || MAKERS.find(x => x.id === AJIAN);
export const makerBy = way => MAKERS.find(x => x.way === way) || null;
/** Why this one cannot be begun here now, '' when it can. */
export const makerOff = (env, maker) => env.engines(PROCEDURAL).find(x => x.id === maker.id)?.off ?? `Движок «${maker.title}» не подключён`;

/** The job a take came out of: its note ends with it (workbench/movement_binding.py), older ones have it after a comma. */
export const jobIn = note => /(?:, з| · З)адание (j-[a-z0-9]+)$/.exec(note || '');
/** Who made this take by a recipe and in which job, or null. */
export function recipeOf(item) {
  const job = jobIn(item?.note), maker = job && MAKERS.find(x => x.title === item.note.slice(0, job.index));
  return maker ? { maker, job: job[1] } : null;
}
export const assetOf = (maker, job, output) => `${maker.way}-${job}-${output.replaceAll('_', '-')}`;
