// The six knobs over a layer, a group or the whole effect: whatever they are turned to, the effect can still be kept, and turned back it is what it was.
import assert from 'node:assert/strict';
import test from 'node:test';

const UI = '../src/buildbible/extensions/effects/ui/';
const { emptyEffect, readEffect, schemaOf } = await import(`${UI}effect.mjs`);
const { readKnobs, turned, turnKnobs } = await import(`${UI}knobs.mjs`);
const { putStart, STARTS } = await import(`${UI}starts.mjs`);

const TURNS = [{ size: 0.3 }, { size: 2 }, { count: 0.1 }, { count: 3 }, { pace: 0.5 }, { pace: 4 }, { hue: 150 }, { glow: 4, lamp: 5 }, { glow: 0, lamp: 0 }, { size: 1.5, count: 2, pace: 1.5, hue: -60, glow: 2, lamp: 3 }];
const kept = effect => JSON.stringify(readEffect({ ...effect, schema: schemaOf('bb', effect) }));

test('every ready thing bears every turn of the knobs and comes back', () => {
  for (const { id: kind } of STARTS) for (const whole of [false, true]) for (const by of TURNS) {
    const effect = emptyEffect(), id = putStart(effect, kind), base = structuredClone(effect), words = `${kind} ${whole} ${JSON.stringify(by)}`;
    turnKnobs(effect, base, whole ? '' : id, by);
    assert.doesNotThrow(() => kept(effect), words);
    turnKnobs(effect, base, whole ? '' : id, {});
    assert.equal(kept(effect), kept(base), words);
  }
});

test('the knobs say what the effect is', () => {
  const effect = emptyEffect(), id = putStart(effect, 'fire'), before = readKnobs(effect, id), base = structuredClone(effect);
  turnKnobs(effect, base, id, { count: 2, lamp: 1 });
  const after = readKnobs(effect, id);
  assert.ok(after.count > before.count * 1.8 && after.lamp === 1, JSON.stringify([before, after]));
});

test('a colour goes round the rainbow, a grey one stays', () => {
  assert.equal(turned('#ff8a34', 0), '#ff8a34');
  assert.equal(turned('#808080', 90), '#808080');
  const [r, , b] = turned('#ff3000', 180).match(/\w\w/g).map(x => parseInt(x, 16));
  assert.ok(b > r);
});
