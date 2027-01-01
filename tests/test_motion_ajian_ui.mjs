import assert from 'node:assert/strict';
import test from 'node:test';
import { AJIAN, checkRecipe, greeting, newRecipe, readPoses } from '../src/buildbible/extensions/motion_studio/ui/bench/ajian.mjs';
import { GAIT, newGait } from '../src/buildbible/extensions/motion_studio/ui/bench/gait.mjs';
import { PROCEDURAL } from '../src/buildbible/extensions/motion_studio/ui/bench/recipes.mjs';
import { mountRelay } from '../src/buildbible/extensions/motion_studio/ui/bench/relay.mjs';

test('Ajian validates recipe limits for gestures, gait and fixed-foot poses', () => {
  const recipe = greeting();
  assert.equal(checkRecipe(recipe), '');
  assert.deepEqual(recipe.events.map(({ kind, side, cycles }) => [kind, side, cycles]), [
    ['shift', 'right', undefined], ['wave', 'right', 2], ['nod', undefined, 1],
  ]);
  recipe.events[1].duration = 1;
  assert.match(checkRecipe(recipe), /1,8/);
  const run = newRecipe('run');
  assert.equal(checkRecipe(run), '');
  run.speed = 6;
  assert.match(checkRecipe(run), /Скорость/);
  assert.throws(() => readPoses({ poses: [[0], [1]] }), /207/);
  const recover = newRecipe('reconstruct');
  const pose = [0, 0.9, 0, ...Array.from({ length: 51 }, () => [0, 0, 0, 1]).flat()];
  recover.poses = readPoses({ poses: [pose, pose] });
  assert.equal(checkRecipe(recover), '');
});

/** The capture tab of a movement with one maker of recipes, and the jobs it was given. */
function stage(t, engine, outputs, more = {}) {
  t.mock.method(globalThis, 'setTimeout', () => 0);
  const oldDocument = globalThis.document, OldImage = globalThis.Image;
  globalThis.document = { createElement: () => ({ style: { setProperty() {} }, append() {} }) };
  globalThis.Image = class {};
  t.after(() => { globalThis.document = oldDocument; globalThis.Image = OldImage; });

  const el = (tag, attrs, ...children) => ({ tag, attrs, children: children.flat(Infinity).filter(Boolean) });
  const find = (node, yes) => yes(node) ? node : node?.children?.map(child => find(child, yes)).find(Boolean);
  const checks = [], sent = [], saved = new Map(), kept = [], opened = [], feedback = [];
  const move = { code: 'a01', track: 'a', title: 'Приветствие', required: [1, 2, 3], names: [], steps: [[], [], [], []] };
  const ctx = {
    env: {
      pid: () => 'p1', engines: id => id === PROCEDURAL ? [{ id: engine, off: '' }] : [], makeIn: w => assert.equal(w, 'capture'),
      fileUrl: (_, file) => file, request: async file => structuredClone(sent.find(j => file.includes(j.id)).recipe),
      figures: () => [], files: () => ({ models: [] }),
      jobs: {
        start: async (operation, inputs, params, key, binding) => {
          assert.equal(operation, PROCEDURAL);
          assert.deepEqual(inputs, {});
          assert.equal(params.engine, engine);
          const id = 'j-' + String(sent.length + 1).padStart(24, '0');
          const job = { id, operation, key, binding, params, recipe: JSON.parse(params.recipe_json), at: id, status: 'queued' };
          sent.push(job);
          return job;
        },
        list: async () => sent.map(job => ({ ...job, finished: true, status: 'preview', outputs: Object.fromEntries(outputs.map(key => [key, { sha: key }])) })),
        kept: name => saved.get(name),
        keep: async (id, output, asset, binding) => {
          const value = { asset, file: asset + '.bin', sha: output };
          kept.push({ id, output });
          if (output === 'motion_glb') {
            assert.equal(kept.filter(x => x.id === id).length, outputs.length);
            assert.deepEqual(binding, sent.find(j => j.id === id).binding);
            assert.deepEqual([binding.code, binding.stage, binding.output, binding.role], ['a01', 1, output, 'attempt']);
            move.steps[1].push({ key: 'companion:' + value.file, note: `${binding.note} · Задание ${id}` });
          } else assert.equal(binding, undefined);
          saved.set(asset, value);
          return value;
        },
      },
      board: async (action, params) => {
        assert.equal(params.stage, 1);
        assert.equal(params.code, 'a01');
        if (action === 'check_movement_stage') {
          checks.push(sent.length);
          return { ok: true };
        }
        assert.fail('Unexpected second registration: ' + action);
      },
    },
    el, press: (text, click, attrs) => el('button', { text, ...attrs, on: { click } }),
    toast: text => feedback.push(text), bench: {}, repaint() {}, repaintRight() {}, ...more,
    moves: {
      state: { data: { movements: [move], stages: ['', '', '', ''], groups: [], ways: { a: { kind: 'human' } } } },
      current: () => move, load: async () => {}, open: (...args) => opened.push(args),
    },
  };
  const relay = mountRelay(ctx);
  t.after(() => relay.forget());
  const paint = () => relay.captureForm();
  const submit = async page => {
    find(page, node => node.tag === 'form').attrs.on.submit({ preventDefault() {} });
    await new Promise(setImmediate);
    await relay.sync();
  };
  return { relay, paint, submit, find, sent, opened, move, saved, checks, feedback };
}

test('Ajian keeps every output, then edits one event of a saved take and opens a new take', async t => {
  const { relay, paint, submit, find, sent, opened, move, saved, checks, feedback } = stage(t, AJIAN, ['motion_glb', 'sheet_png', 'checks_json', 'recipe_json', 'motion_json', 'motion_bvh']);
  relay.goRecipe('ajian', 'a01');
  await submit(paint());
  assert.deepEqual(sent[0].recipe, greeting());
  assert.deepEqual(opened[0], ['a01', 1, move.steps[1][0].key]);
  move.steps[1][0].verdict = 'like';

  // Start with a new controller so the editor reads the asset instead of its unsaved draft.
  relay.forget();
  relay.goRecipe('ajian', 'a01', move.steps[1][0]);
  await new Promise(setImmediate);
  const page = paint(), nod = find(page, n => n.attrs?.['data-focus'] === 'ajian-amount-2');
  nod.attrs.on.input({ target: { valueAsNumber: 16 } });
  await submit(page);
  assert.deepEqual(sent[1].recipe, { ...greeting(), events: greeting().events.map(x => x.kind === 'nod' ? { ...x, amount: 16 } : x) });
  assert.deepEqual(opened[1], ['a01', 1, move.steps[1][1].key]);
  assert.equal(move.steps[1][0].verdict, 'like');
  assert.equal(new Set([...saved.keys()]).size, 12);
  assert.deepEqual(checks, [0, 1]);
  assert.deepEqual(feedback, []);
});

test('a walk takes the height of the character in the scene, its take is opened again and made with a longer step', async t => {
  const { relay, paint, submit, find, sent, opened, move, saved, feedback } = stage(t, GAIT, ['motion_glb', 'sheet_png', 'checks_json', 'recipe_json'], { standOf: () => 0.98 });
  relay.goRecipe('gait', 'a01');
  relay.state.recipes.get('gait a01').recipe = newGait('walk', 0.98);  // what the form does by itself when he is there
  await submit(paint());
  assert.deepEqual(sent[0].recipe, { mode: 'walk', label: 'Ходьба', seconds: 4, speed: 1.4, step: null, hips: 0.98 });
  assert.equal(sent[0].binding.note, 'Ходьба и бег');
  assert.deepEqual(opened[0], ['a01', 1, move.steps[1][0].key]);

  relay.forget();
  relay.goRecipe('gait', 'a01', move.steps[1][0]);
  await new Promise(setImmediate);
  const box = find(paint(), n => n.attrs?.['data-focus'] === 'gait-own-step');
  assert.equal(box.attrs.checked, true);
  box.attrs.on.change({ target: { checked: false } });
  const step = find(paint(), n => n.attrs?.['data-focus'] === 'gait-step');
  step.attrs.on.input({ target: { value: '0.9' } });
  await submit(paint());
  assert.deepEqual(sent[1].recipe, { ...sent[0].recipe, step: 0.9 });
  assert.equal(new Set(saved.keys()).size, 8);
  assert.ok([...saved.keys()].every(name => name.startsWith('gait-j-')));
  assert.deepEqual(feedback, []);
});
