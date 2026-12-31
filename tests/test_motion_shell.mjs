// Around the bench of «Анимация персонажа»: the owner's game set as it is read and changed, the connections, clips read without their
// pictures, several movements written one after another, first frames of a video from the project's table.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const UI = new URL('../src/buildbible/extensions/motion_studio/ui/', import.meta.url);
const { bestOf, clipFrom, clipOf, readPack, takeSet, whose } = await import(new URL('bench/pack.mjs', UI));
const { connectionsOf, fieldsOf } = await import(new URL('connections.mjs', UI));
const { readGlb, withoutPictures } = await import(new URL('bench/glb.mjs', UI));
const { seedsFor, stepsOf } = await import(new URL('bench/relay.mjs', UI));
const { readCatalog, resolveChoice, staleChoice } = await import(new URL('bench/first-frames.mjs', UI));

const saved = () => ({ schema: 'motion-studio-pack/v1', riggedCharRef: 'hero@1', selectedSlotId: 'walk', somethingElse: { kept: 1 },
  slots: [{ id: 'walk', title: 'Шаг', provider: 'pipeline:x', videoRecipe: { choice: 'a' }, pipelineRun: 'p-1', candidates: [{ file: 'a.glb' }], accepted: { file: 'a.glb', clipName: 'Walk' } }, { title: 'Покой' }] });

test('a set is read with all that others wrote into it', () => {
  const pack = readPack(saved());
  assert.deepEqual(pack.somethingElse, { kept: 1 });
  assert.deepEqual([pack.slots[0].provider, pack.slots[0].videoRecipe, pack.slots[0].pipelineRun], ['pipeline:x', { choice: 'a' }, 'p-1']);
  assert.deepEqual(clipOf(pack.slots[0]), { root: 'companion', path: 'a.glb', clip: 'Walk', from: '' });  // an old record names only a file
  assert.equal(clipOf(pack.slots[1]), null);
  assert.deepEqual(readPack(null, [{ id: 'idle', title: 'Покой' }]).slots.map(s => [s.id, s.candidates, s.accepted]), [['idle', [], null]]);
});

test('the set of another character goes aside whole and comes back the same', () => {
  const pack = readPack(saved()), was = structuredClone(pack);
  assert.equal(whose(pack, [{ track: 'k', names: ['hero'] }, { track: 'm', names: ['mouse'] }], 'Hero_v2.glb'), 'k');
  assert.equal(whose(pack, [{ track: 'm', names: ['mouse'] }], 'hero.glb', 'm'), '');  // something is chosen in it: it is not given to anybody silently
  takeSet(pack, 'k', 'm', [{ id: 'idle', title: 'Покой' }]);
  assert.deepEqual([pack.setOf, pack.slots.map(s => s.id), pack.riggedCharRef, pack.somethingElse], ['m', ['idle'], undefined, { kept: 1 }]);
  takeSet(pack, 'm', 'k');
  assert.deepEqual([pack.slots, pack.riggedCharRef], [was.slots, was.riggedCharRef]);
});

test('the clip for the game is the one on the character, liked before new, never a declined one', () => {
  const step = (model, verdict) => ({ model: `companion:${model}`, verdict }), m = { code: 'k01', steps: [[], [step('cap.glb', 'like')], [step('a.glb', 'like'), step('b.glb', ''), step('c.glb', 'dislike')]] };
  assert.deepEqual(clipFrom(m), { root: 'companion', path: 'a.glb', clip: 'k01', from: 'k01' });
  assert.deepEqual([bestOf({ steps: [[], [step('cap.glb', '')], []] }).stage, bestOf({ steps: [[{ video: 'v' }], [], [step('c.glb', 'dislike')]] })], [1, null]);
});

test('a program that serves several steps is one connection, what is saved and not declared is shown too', () => {
  const list = connectionsOf({ stages: { motion: [{ runtime_key: 'k', title: 'Первый', state: 'ready' }], video: [{ runtime_key: 'k', title: 'Второй' }] },
    toolbox: [{ tools: [{ runtime_key: 'far', title: 'Внешний', state: 'off', says: 'нет папки' }, { title: 'Без настроек' }] }] });
  assert.deepEqual(list.map(c => [c.key, c.titles, c.state]), [['k', ['Первый', 'Второй'], 'ready'], ['far', ['Внешний'], 'unavailable']]);
  assert.deepEqual(fieldsOf({ dir: 'Папка', steps: { label: 'Шагов', type: 'integer' } }, { dir: 'x', extra: 1 }).map(f => [f.key, f.label, f.number]), [['dir', 'Папка', false], ['steps', 'Шагов', true], ['extra', 'extra', false]]);
});

test('a clip read without its pictures keeps its bones and movements', () => {
  const file = readFileSync(new URL('figures/fox.glb', UI)), own = file.buffer.slice(file.byteOffset, file.byteOffset + file.byteLength), before = readGlb(own).json, light = readGlb(withoutPictures(own)).json;
  assert.ok(before.images.length && !light.images && !light.materials && !light.textures);
  assert.deepEqual([light.animations.map(a => a.name), light.skins, light.nodes.length], [before.animations.map(a => a.name), before.skins, before.nodes.length]);
});

test('several lines are several movements, the time goes by the length of the words', () => {
  assert.equal(stepsOf('идёт вперёд', 4), null);
  const steps = stepsOf('идёт\n\nостанавливается и машет рукой', 6);
  assert.deepEqual(steps.map(s => s.prompt), ['идёт', 'останавливается и машет рукой']);
  assert.ok(Math.abs(steps[0].seconds + steps[1].seconds - 6) < 0.02 && steps[0].seconds >= 1 && steps[1].seconds > steps[0].seconds);
});

test('variants of one movement start from different numbers, and no more than three are asked for at once', () => {
  const same = [0.5, 0.5, 0.5, 0.25, 0.75], three = seedsFor(3, () => same.shift());
  assert.deepEqual(three, [1000000001, 500000001, 1500000001]);
  assert.deepEqual([seedsFor(1).length, seedsFor(0).length, seedsFor(undefined).length, seedsFor(9).length], [1, 1, 1, 3]);
});

test('a first frame from the table: what is gone or turned the wrong way is told, not guessed', () => {
  const cat = readCatalog({ looks: { day: { title: 'Днём', dir: 'art\\looks/', ratio: '2:3', images: { front: { base: 'f.png' }, side: { base: 's.png' } }, angles: { side: { base: { deg: 20, near: 'left' } } } } },
    views: { front: '', side: '' }, view_angles: { side: { deg: [80, 100], near: 'right' } }, view_pair: { text: 'два вида' } });
  const both = resolveChoice(cat, { look: 'day', views: ['front', 'side'] });
  assert.deepEqual([both.files, both.shape, both.wrongAngle.map(w => w.view)], [['art/looks/f.png', 'art/looks/s.png'], [4, 3], ['side']]);
  assert.match(staleChoice(cat, { look: 'night' }), /night/);
  assert.equal(staleChoice(cat, { look: 'day', views: ['front'] }), '');
  assert.throws(() => readCatalog({ looks: {} }));
});
