import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const file = new URL('../src/buildbible/extensions/effects/ui/reference.mjs', import.meta.url);
const kit = new URL('../src/buildbible/web/kit/kit.mjs', import.meta.url);
const source = (await readFile(file, 'utf8')).replace("'/static/kit/kit.mjs'", JSON.stringify(kit.href));
const { frameTime, referenceClock } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

function clip() {
  let current = 0;
  return {
    duration: 5, readyState: 2, paused: true, seeking: false, playbackRate: 1, plays: 0, seeks: [],
    get currentTime() { return current; },
    set currentTime(to) { current = to; this.seeks.push(to); },
    advance(to) { current = to; },
    async play() { this.plays++; this.paused = false; },
    pause() { this.paused = true; },
  };
}

const sample = (time, attrs = {}) => ({ time, offset: 1, speed: 1, playing: true, fps: 30, visible: true, ...attrs });

test('step uses the selected frame rate, even after app.seek rounds or a scrub lands between frames', () => {
  for (const fps of [23.976, 25, 30, 59.94, 120]) {
    let second = 0;
    for (let frame = 1; frame <= 100; frame++) {
      const next = frameTime(second, fps, 1, 10);
      assert.equal(next, frame / fps);
      second = Number(next.toFixed(3));
    }
    assert.equal(frameTime(second, fps, -1, 10), 99 / fps);
  }
  assert.equal(frameTime(0.319, 30, -1, 10), 9 / 30);
  assert.equal(frameTime(0.319, 30, 1, 10), 10 / 30);
  assert.equal(frameTime(0, 30, -1, 10), 0);
  assert.equal(frameTime(2.095, 30, 1, 2.1), 2.1);
  assert.equal(frameTime(2.11, 30, -1, 2.11), 2.1);
});

test('native playback follows speed, corrects drift and jumps back on scene loop', () => {
  const video = clip(), sync = referenceClock(video);
  sync(sample(0.3, { speed: 1.5 }));
  assert.equal(video.currentTime, 1.3);
  assert.equal(video.playbackRate, 1.5);
  assert.equal(video.paused, false);
  video.advance(1.34);
  sync(sample(0.36, { speed: 1.5 }));
  assert.deepEqual(video.seeks, [1.3], 'normal drift does not trigger a seek');
  sync(sample(0.8, { speed: 1.5 }));
  assert.equal(video.currentTime, 1.8);
  sync(sample(0.01));
  assert.equal(video.currentTime, 1.01);
  assert.equal(video.playbackRate, 1);
});

test('paused edits, steps and offset changes seek to the selected time', () => {
  const video = clip(), sync = referenceClock(video);
  sync(sample(0.2));
  video.advance(1.24);
  sync(sample(0.2, { playing: false }));
  assert.equal(video.currentTime, 1.2);
  assert.equal(video.paused, true);
  sync(sample(0.233, { playing: false }));
  assert.equal(video.currentTime, 1.233);
  video.seeking = true;
  sync(sample(0.233, { offset: 1.5, playing: false }));
  assert.equal(video.currentTime, 1.733);
  sync(sample(3.233, { offset: 4, playing: false }));
  assert.equal(video.currentTime, 5);
});

test('video ending early stays stopped, and hide/resume keeps the effect time as the source', async () => {
  const video = clip(), sync = referenceClock(video);
  sync(sample(4.4));
  assert.equal(video.currentTime, 5);
  assert.equal(video.plays, 0);
  sync(sample(0.3));
  assert.equal(video.paused, false);
  sync({ visible: false });
  assert.equal(video.paused, true);
  await Promise.resolve();
  sync(sample(0.8));
  assert.equal(video.currentTime, 1.8);
  assert.equal(video.paused, false);
});

test('unknown video is idle, while slow or blocked playback still advances the displayed frame', async () => {
  const video = clip(), sync = referenceClock(video);
  video.readyState = 0;
  sync(sample(0.5));
  assert.deepEqual(video.seeks, []);
  video.readyState = 2;
  sync(sample(0.5, { speed: 0.1 }));
  sync(sample(0.56, { speed: 0.1 }));
  assert.ok(Math.abs(video.currentTime - 1.56) < 1e-10);
  assert.equal(video.plays, 0);
  video.play = async () => { video.plays++; throw Error('autoplay blocked'); };
  sync(sample(0.6));
  await Promise.resolve();
  sync(sample(0.65));
  assert.equal(video.plays, 1);
  assert.equal(video.currentTime, 1.65);
});
