// Whether a video shows its figure twice: then its depth is measured and not guessed.
import test from 'node:test';
import assert from 'node:assert/strict';
import { bothViews, figures, readVideo, roomOf, twoViews } from '../src/buildbible/extensions/motion_studio/ui/bench/views.mjs';

const W = 288, H = 192;
function picture(boxes, ground = () => [235, 236, 238]) {
  const data = new Uint8ClampedArray(W * H * 4);
  for (let y = 0; y < H; y += 1) for (let x = 0; x < W; x += 1) {
    const inside = boxes.find(b => x >= b[0] && x < b[1] && y >= b[2] && y < b[3]);
    data.set([...(inside ? [70, 60, 50] : ground(x, y)), 255], (y * W + x) * 4);
  }
  return data;
}
const MAN = [60, 100, 30, 170], SIDE = [190, 214, 32, 170];

test('one figure from the front and from the side is two views', () => {
  const p = picture([MAN, SIDE]);
  assert.deepEqual(figures(p, W, H).map(f => [f.from, f.to]), [[60, 100], [190, 214]]);
  assert.equal(twoViews(p, W, H), true);
});
test('a figure alone, or with a thing beside it, is one', () => {
  assert.equal(twoViews(picture([MAN]), W, H), false);
  assert.equal(twoViews(picture([MAN, [150, 162, 158, 170]]), W, H), false);  // a small thing on the floor
  assert.equal(twoViews(picture([MAN, [150, 230, 130, 170]]), W, H), false);  // a table: as much of it, but low
});
test('an arm held apart does not make two figures', () => {
  assert.equal(figures(picture([MAN, [102, 112, 60, 70]]), W, H).length, 1);
});
test('a real place behind the figure: nothing can be told', () => {
  assert.equal(twoViews(picture([MAN, SIDE], (x, y) => [(x * 7 + y * 3) % 256, (x * 3 + y * 11) % 256, (x * 13) % 256]), W, H), false);
});
test('where a view ever is: its places through the video together, with room around, inside of the picture', () => {
  const jump = [bothViews(picture([MAN, SIDE]), W, H), bothViews(picture([[60, 100, 6, 146], SIDE]), W, H)];
  const [x, y, wide, high] = roomOf(jump.map(b => b[0]), W, H);
  assert.ok(x > 0 && x * W < 60 && (x + wide) * W > 100 && (x + wide) * W < 190, 'the front view alone');
  assert.ok(y === 0 && y * H + high * H > 170 && y + high <= 1, 'from the leap to the floor');
  assert.equal(bothViews(picture([MAN]), W, H), null);
});

/** A video element that plays back what a browser does. `named` — its length is known at once; a recording of a camera names
 *  it only when it is wound to its end, and a broken one never. */
function page(whole, { named = true, broken = false } = {}) {
  const at = [];
  const video = { listeners: {}, duration: named ? whole : Infinity, videoWidth: 640, videoHeight: 360,
    addEventListener(name, f) { this.listeners[name] = f; }, removeEventListener(name) { delete this.listeners[name]; }, removeAttribute() {}, load() {},
    set src(url) { setTimeout(() => this.onloadeddata()); },
    set currentTime(t) {
      if (!Number.isFinite(t)) throw new TypeError('non-finite');
      at.push(t);
      setTimeout(() => { if (t > whole && !broken) { this.duration = whole; this.listeners.durationchange?.(); } this.onseeked?.(); });
    } };
  const canvas = { getContext: () => ({ drawImage() {}, getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) }) };
  return { at, createElement: name => (name === 'video' ? video : canvas) };
}
test('a video recorded in the browser is read like any other', async () => {
  const usual = page(4), camera = page(4, { named: false });
  assert.equal((await readVideo('a.mp4', usual, [0.25, 0.5])).seconds, 4);
  assert.deepEqual(usual.at, [1, 2]);
  const read = await readVideo('b.webm', camera, [0.25, 0.5]);
  assert.equal(read.seconds, 4);
  assert.deepEqual(camera.at.slice(1), [1, 2], 'after its length is known it is looked at in the same places');
});
test('a video that never names its length is said to be unreadable, and nobody waits for it for ever', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const read = readVideo('c.webm', page(4, { named: false, broken: true })), failed = assert.rejects(read, /длины/);
  for (let k = 0; k < 4; k += 1) { t.mock.timers.tick(5000); await Promise.resolve(); }
  await failed;
});
