import test from 'node:test';
import assert from 'node:assert/strict';
import { filmRecipe } from '../src/buildbible/extensions/motion_studio/ui/bench/film-dialog.mjs';

const shot = { at: 0, camera: 'follow', yaw: 20, elevation: 5, framing: 1.2, cut: true };

test('a film recipe round-trips the settings without storing input references', () => {
  const clean = filmRecipe({
    format: 'square', fps: 24, clip: 'walk', duration_s: 2, start_s: 1,
    accents: [0.5, 1.5], shots: [{ ...shot, path: 'D:/private/rig.glb' }], sync: [{ at: 1, source: 2 }],
    motion: 'private-motion@sha', audio: 'D:/private/audio.mp3',
  });
  assert.equal(clean.fps, 24);
  assert.equal(clean.quality, 'draft');
  assert.equal(clean.clip, 'walk');
  assert.deepEqual(clean.shots, [shot]);
  assert.deepEqual(clean.sync, [{ at: 1, source: 2 }]);
  assert.doesNotMatch(JSON.stringify(clean), /private/);
  assert.deepEqual(filmRecipe(JSON.parse(JSON.stringify(clean))), clean);
  assert.throws(() => filmRecipe({ clip: 'D:/private/rig.glb' }), /Имя анимации/);
});

test('film settings reject invalid formats, empty numbers and inconsistent time points', () => {
  assert.throws(() => filmRecipe({ fps: 12 }), /Кадров в секунду/);
  assert.throws(() => filmRecipe({ duration_s: NaN }), /Длина видео/);
  assert.throws(() => filmRecipe({ shots: [shot, { ...shot }] }), /ключей камеры/);
  assert.throws(() => filmRecipe({ shots: [{ at: 0 }] }), /План/);
  assert.throws(() => filmRecipe({ sync: [{ at: 1, source: 3 }, { at: 2, source: 2 }] }), /строго возрастать/);
  assert.throws(() => filmRecipe({ duration_s: 2, sync: [{ at: 2, source: 3 }] }), /внутри отрезка/);
  assert.throws(() => filmRecipe({ start_s: 1, sync: [{ at: 0.5, source: 1 }] }), /внутри отрезка/);
});
