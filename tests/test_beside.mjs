// What a model refers to (web/beside.js): a picture or a .bin by its way from the folder of the model.
import assert from 'node:assert/strict';
import test from 'node:test';

import { besideOf } from '../src/buildbible/web/beside.js';

const at = (path, rel) => besideOf(path, p => `/${p}`)(rel);

test('the way is read as it is written in the file: with %20, backslashes and the folder above', () => {
  assert.equal(at('art/chair/gltf/chair.gltf', '../textures/my%20wood.png'), '/art/chair/textures/my wood.png');
  assert.equal(at('art/chair.gltf', 'tex..v2.png'), '/art/tex..v2.png');
  assert.equal(at('art/chair.fbx', '.\\maps\\a.png'), '/art/maps/a.png');
  assert.equal(at('chair.gltf', '100%.png'), '/100%.png');
});

test('nothing is asked for outside the root or of another machine', () => {
  for (const rel of ['../../a.png', 'C:\\work\\a.png', 'https://example.com/a.png']) assert.equal(at('art/chair.gltf', rel), 'data:,');
});

test('the server is told which model asks, so a picture renamed since can be found beside it', () => {
  const ask = (path, rel) => besideOf(path, p => `/file?path=${p}`)(rel);
  assert.equal(ask('art/my hero.fbx', 'painted.png'), '/file?path=art/painted.png&model=art%2Fmy%20hero.fbx');
  assert.equal(ask('companion:packages/lamp.gltf', 'a.png'), '/file?path=companion:packages/a.png&model=packages%2Flamp.gltf');
  assert.equal(ask('art/hero.fbx', '../../a.png'), 'data:,');
});

test('a path with its place keeps the place, and does not climb into another one', () => {
  assert.equal(at('companion:packages/lamp/v1/lamp.gltf', 'maps/a.png'), '/companion:packages/lamp/v1/maps/a.png');
  assert.equal(at('companion:lamp.gltf', '../a.png'), 'data:,');
});
