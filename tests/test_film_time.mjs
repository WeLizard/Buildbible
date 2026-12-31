import test from 'node:test';
import assert from 'node:assert/strict';
import { timeline } from '../src/buildbible/extensions/motion_studio/ui/bench/film-time.mjs';
import { filmRecipe } from '../src/buildbible/extensions/motion_studio/ui/bench/film-dialog.mjs';

const make = (p, length = 20) => timeline(filmRecipe(p), length);

test('a baked 550-frame dance keeps the last pose and its full frame of audio', () => {
  for (const length of [18.3, Math.fround(18.3), 18.300000634]) {
    const clock = make({}, length);
    assert.equal(clock.count, 550);
    assert.equal(clock.duration, 550 / 30);
    assert.ok(Math.abs(clock.source(549) - length) < .00001);
  }
  assert.equal(make({ start_s: 16.4 }, Math.fround(18.3)).count, 58);
});

test('trim and speed change the pose clock only, sync points are exact and monotone', () => {
  const anchors = [{ at: .1, source: 2.45 }, { at: 2.6, source: 2.46 }, { at: 3, source: 6.8 }];
  const clock = make({ fps: 30, duration_s: 4, start_s: 2, audio_start_s: 100, speed: 1.5, sync: anchors });
  assert.equal(clock.source(0), 2);
  assert.equal(clock.count, 120);
  for (const a of anchors) assert.equal(clock.source(Math.round(a.at * 30)), a.source);
  for (let i = 1; i < clock.count; i++) {
    assert.ok(clock.source(i) > clock.source(i - 1));
    assert.equal(clock.time(i), i / 30);
  }
  assert.equal(clock.source(119), 2 + 119 / 30 * 1.5);
});

test('smooth pan crosses 180 by the short arc and a cut holds the previous shot', () => {
  const shots = [
    { at: 1, camera: 'follow', yaw: -170, elevation: 25, framing: 1.2, cut: false },
    { at: 2, camera: 'close', yaw: 0, elevation: 84, framing: 1, cut: true },
  ];
  const c = make({ camera: 'wide', yaw: 170, elevation: 5, shots });
  assert.equal(c.view(15).yaw, 180);
  assert.equal(c.view(15).elevation, 15);
  assert.equal(c.view(15).blend, .5);
  assert.equal(c.view(59).yaw, -170);
  assert.equal(c.view(60).camera, 'close');
  assert.equal(c.view(60).elevation, 84);
});

test('impossible cuts and timings fail before encoding', () => {
  for (const p of [
    { start_s: 2 }, { duration_s: .03 }, { duration_s: 3 }, { fade_s: 3 },
    { audio_fade_s: 4 }, { eyes: true }, { accents: [3] },
    { sync: [{ at: .2, source: 2 }] }, { sync: [{ at: 2, source: 1.5 }] },
    { shots: [{ at: 2.1, camera: 'wide', yaw: 0, elevation: 0, framing: 1, cut: false }] },
  ]) assert.throws(() => make(p, 2), Error);
});
