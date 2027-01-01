// The fields of a walk and a run: the limits and the usual step are those of the program that makes it, and a body of another size walks its own way.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const HOME = new URL('../src/buildbible/extensions/motion_studio/', import.meta.url);
const { HIPS, LIMITS, RHYTHM, SECONDS, checkGait, fitTo, gaitFields, hipsOf, limits, newGait, outcome, outcomeWords, usualStep } = await import(new URL('ui/bench/gait.mjs', HOME));
const { MAKERS, assetOf, jobIn, makerOff, recipeOf } = await import(new URL('ui/bench/recipes.mjs', HOME));

const el = (tag, attrs, ...children) => ({ tag, attrs, children: children.flat(Infinity).filter(x => x !== null && x !== undefined) });
const all = (node, yes) => [node].flat(Infinity).flatMap(n => (n?.tag ? [...(yes(n) ? [n] : []), ...all(n.children, yes)] : []));
const form = (draft, stand, more = {}) => gaitFields({ el, press: (text, click) => el('button', { text, on: { click } }), repaint() {} }, draft, { stand, place: stand ? 'here' : 'away', ...more });
const by = (nodes, focus) => all(nodes, n => n.attrs?.['data-focus'] === focus)[0];

test('the page and the program have the same limits', () => {
  const text = readFileSync(new URL('gait.py', HOME), 'utf8');
  const pair = (name, mode) => (mode ? new RegExp(`^${name} = .*"${mode}": \\(([\\d., ]+)\\)`, 'm') : new RegExp(`^${name} = \\(([\\d., ]+)\\)`, 'm')).exec(text)[1].split(',').map(Number);
  for (const mode of ['walk', 'run']) assert.deepEqual(LIMITS[mode], { speed: pair('SPEED', mode), step: pair('STEP', mode) });
  for (const mode of ['walk', 'run']) assert.deepEqual(RHYTHM[mode], pair('RHYTHM', mode));
  assert.deepEqual([HIPS, SECONDS], [pair('HIPS'), pair('SECONDS')]);
});

test('a body without toes is measured by its ankles and still goes at the speed that was asked', () => {
  const text = readFileSync(new URL('gait.py', HOME), 'utf8'), base = Number(/^BASE = ([\d.]+)/m.exec(text)[1]), leg = /^THIGH, SHIN = ([\d.]+), ([\d.]+)/m.exec(text).slice(1).reduce((a, b) => a + Number(b), 0);
  const heights = [0.95, 0.94, 0.5, 0.95 - leg, 0.1];  // hips, thigh, shin, ankle, toe
  const body = toe => ({ names: ['hips', 'thigh', 'shin', 'foot', 'toes'], parentOf: [-1, 0, 1, 2, 3], restWorld: heights.map(y => ({ y })), rig: { hips: 0, partOf: ['torso', 'legL', 'legL', 'legL', 'legL'], fingers: { L: {}, R: {} }, limbs: { legL: { upper: 1, lower: 2, end: 3, toe } } } });
  assert.ok(Math.abs(hipsOf(body(4)) - 0.85) < 1e-9 && Math.abs(hipsOf(body(-1)) - base) < 1e-9);
});

test('a small body walks slower by shorter and more frequent steps', () => {
  const man = newGait('walk', 0.85), cub = newGait('walk', 0.3);
  assert.ok(cub.speed < man.speed && usualStep('walk', cub.speed, 0.3) < usualStep('walk', man.speed, 0.85));
  assert.ok(outcome(cub).perMinute > outcome(man).perMinute);
  assert.equal(checkGait(cub), '');
  assert.match(checkGait({ ...cub, speed: 2 }), /при таком росте: скорость от 0,18 до 1,31/);
  assert.match(checkGait({ ...man, step: 1.2 }), /при таких росте и скорости: длина шага от 0,39 до 0,85/);
  assert.match(checkGait({ ...newGait('run'), speed: 1.6, step: 1.7 }), /длина шага от 0,4 до 0,87/);  // not a run any more but leaps
  assert.match(checkGait({ ...man, seconds: NaN }), /Длительность/);
});

test('the words say what comes out: whole rounds of two steps', () => {
  const o = outcome({ ...newGait('walk'), seconds: 4 });
  assert.equal(o.steps % 2, 0);
  assert.ok(Math.abs(o.seconds - o.steps * o.step / 1.3) < 1e-9);
  assert.match(outcomeWords(newGait('walk')), /^Выйдет [\d,]+ с: 8 шагов по 0,65 м, 120 в минуту/);
  assert.match(outcomeWords({ ...newGait('walk'), seconds: 1 }), /: 2 шага по/);
  assert.equal(outcome({ ...newGait('walk'), speed: 1, step: 0.5, seconds: 2.5 }).steps, 6);  // half a round goes up in the program too
  assert.match(outcomeWords({ ...newGait('walk'), speed: 9 }), /скорость/);
});

test('an untouched recipe takes the height of the character, a saved one offers it', () => {
  const draft = { recipe: newGait('walk'), source: undefined };
  form(draft, 0.98);
  assert.deepEqual([draft.recipe.hips, draft.recipe.speed], [0.98, 1.4]);
  form(draft, 0);  // he went out of the scene: the height stays
  assert.equal(draft.recipe.hips, 0.98);
  const saved = { recipe: newGait('walk'), source: 'j-1' }, take = all(form(saved, 0.425), n => /Взять с персонажа/.test(n.attrs?.text))[0];
  assert.equal(saved.recipe.hips, 0.85);
  take.attrs.on.click();
  assert.deepEqual([saved.recipe.hips, saved.recipe.speed], [0.43, 0.92]);  // the same walk of a body half as tall
  assert.equal(checkGait(saved.recipe), '');
  const mine = { recipe: newGait('walk') };
  by(form(mine, 0), 'gait-hips').attrs.on.change({ target: { valueAsNumber: 0.7 } });
  fitTo(mine, 0.98);
  assert.equal(mine.recipe.hips, 0.7);  // typed by hand
});

test('what was chosen while the character was on his way is kept and made to his size', () => {
  const draft = { recipe: newGait('walk') };
  all(form(draft, 0), n => n.tag === 'button' && n.children.includes('Быстро'))[0].attrs.on.click();
  by(form(draft, 0), 'gait-label').attrs.on.input({ target: { value: 'Спешит' } });
  const nodes = form(draft, 0.98);
  assert.deepEqual([draft.recipe.hips, draft.recipe.speed, draft.recipe.label], [0.98, 2.04, 'Спешит']);
  assert.equal(all(nodes, n => n.tag === 'button' && n.children.includes('Быстро'))[0].attrs['aria-pressed'], 'true');
});

test('a step of his own goes along with the speed', () => {
  const draft = { recipe: { ...newGait('run'), step: 1.05 } }, speed = by(form(draft, 0.85), 'gait-speed');
  speed.attrs.on.input({ target: { value: '5' } });
  assert.equal(draft.recipe.step, 1.05);  // while he drags nothing jumps
  speed.attrs.on.change();
  assert.deepEqual([draft.recipe.speed, draft.recipe.step, checkGait(draft.recipe)], [5, 1.25, '']);
  assert.equal(by(form(draft, 0.85), 'gait-step').attrs.min, 1.25);
});

test('with nobody in the scene the form says whose height it took and offers to bring the character', () => {
  let brought = 0;
  const words = nodes => all(nodes, n => n.tag === 'p').flatMap(n => n.children).join(' '), offer = nodes => all(nodes, n => n.attrs?.text === 'Поставить персонажа в сцену');
  const away = form({ recipe: newGait('walk') }, 0, { bring: () => { brought++; } });
  assert.match(words(away), /Его там пока нет, поэтому взят взрослый человек/);
  offer(away)[0].attrs.on.click();
  assert.equal(brought, 1);
  const nobody = form({ recipe: newGait('walk') }, 0, { place: 'none' });
  assert.match(words(nobody), /Персонаж не выбран/);
  assert.equal(offer(nobody).length, 0);
  const coming = form({ recipe: newGait('walk') }, 0, { place: 'coming', bring() {} });
  assert.match(words(coming), /Открываю персонажа/);
  assert.equal(offer(coming).length, 0);
  const odd = form({ recipe: newGait('walk') }, 0, { place: 'here', bring() {} });  // he stands there, but his feet are not known
  assert.match(words(odd), /не нашлись таз или стопы/);
  assert.equal(offer(odd).length, 0);
  const here = form({ recipe: newGait('walk') }, 0.98, { bring() {} });
  assert.doesNotMatch(words(here), /взрослый человек/);
  assert.equal(offer(here).length, 0);
});

test('run instead of walk keeps the body, the length and a name of his own', () => {
  const draft = { recipe: { ...newGait('walk', 0.98), seconds: 6, label: 'Крадётся' } }, nodes = form(draft, 0.98);
  all(nodes, n => n.tag === 'button' && n.children.includes('Бег'))[0].attrs.on.click();
  assert.deepEqual([draft.recipe.mode, draft.recipe.label, draft.recipe.seconds, draft.recipe.hips, draft.recipe.step], ['run', 'Крадётся', 6, 0.98, null]);
  assert.equal(checkGait(draft.recipe), '');
  by(form(draft, 0.98), 'gait-own-step').attrs.on.change({ target: { checked: false } });
  assert.ok(Math.abs(draft.recipe.step - usualStep('run', draft.recipe.speed, 0.98)) < 0.006);
  assert.deepEqual(limits('run', 0.98, draft.recipe.speed).step.map(v => Math.round(v * 100) / 100), [Number(by(form(draft, 0.98), 'gait-step').attrs.min), Number(by(form(draft, 0.98), 'gait-step').attrs.max)]);
});

test('a take says who made it, and nothing else is taken for a recipe', () => {
  for (const maker of MAKERS) {
    for (const said of [', задание ', ' · Задание ']) assert.equal(recipeOf({ note: `${maker.title}${said}j-0a1` }).maker, maker);
    const made = recipeOf({ note: `${maker.title} · Задание j-0a1` });
    assert.deepEqual([made.maker, made.job, assetOf(maker, made.job, 'recipe_json')], [maker, 'j-0a1', `${maker.way}-j-0a1-recipe-json`]);
  }
  for (const note of ['Захват, задание j-1', 'Ходьба и бег', 'Ходьба и бег, задание j-1; правка', 'Захват · Задание j-1', '', undefined]) assert.equal(recipeOf({ note }), null);
  assert.match(makerOff({ engines: () => [] }, MAKERS[0]), /не подключён/);
  const server = readFileSync(new URL('../workbench/movement_binding.py', HOME), 'utf8');  // the page reads what the server writes
  assert.match(server, /\(note \+ " · " if note else ""\) \+ "Задание " \+ entry\["job"\]/);
  assert.equal(jobIn('По описанию · Задание j-0a1')[1], 'j-0a1');
});
