// «Seeked» comes before the picture of the place: what is drawn has to be the frame of the moment, not the one before it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { frameAt, settled } from '../src/buildbible/web/kit/frame-at.mjs';

/** A film as a browser plays it: its place is found in `found` ms, its picture comes `late` ms after that. `rate` — frames a second. */
function film({ found = 5, late = 30, rate = 25, tells = true } = {}) {
  const ears = new Map(), calls = new Map();
  let at = 0, count = 0;
  const video = { picture: 0, seeking: false,
    addEventListener: (name, f) => ears.set(name, f), removeEventListener: (name, f) => { if (ears.get(name) === f) ears.delete(name); },
    get currentTime() { return at; },
    set currentTime(t) {
      at = t; video.seeking = true; video.heard = calls.size > 0;
      setTimeout(() => { video.seeking = false; ears.get('seeked')?.(); setTimeout(() => video.show(Math.floor(t * rate) / rate), late); }, found);
    },
    show(media) { video.picture = media; for (const [id, f] of [...calls]) { calls.delete(id); f(0, { mediaTime: media }); } },
    fail() { ears.get('error')?.(); }, left: () => ears.size + calls.size };
  if (tells) Object.assign(video, { requestVideoFrameCallback: f => { calls.set(count += 1, f); return count; }, cancelVideoFrameCallback: id => calls.delete(id) });
  return video;
}

test('the picture of the moment is waited for, every time anew', async () => {
  const video = film();
  for (const t of [0, 1, 1.5, 5, 5, 0.02]) {
    assert.equal(await frameAt(video, t), true);
    assert.ok(Math.abs(video.picture - t) < 0.05, `${video.picture} instead of ${t}`);
    assert.ok(video.heard, 'asked before the winding: a short one is over sooner than a later word would be heard');
  }
  assert.equal(video.left(), 0, 'nobody listens to the film any more');
});

test('a picture of the place before that comes late is not taken for the one asked for', async () => {
  const video = film({ found: 30, late: 30 }), come = frameAt(video, 5);
  setTimeout(() => video.show(3), 5); setTimeout(() => video.show(3), 40);
  await come;
  assert.equal(video.picture, 5);
});

test('a browser that tells of no pictures is believed at once; a page nobody looks at is not waited for for ever', async () => {
  const silent = film({ tells: false, late: 400 }), start = Date.now();
  assert.equal(await frameAt(silent, 2), true);
  assert.ok(Date.now() - start < 300);
  const hidden = film({ late: 2000 });
  assert.equal(await frameAt(hidden, 2, { patience: 20 }), true);
  assert.equal(hidden.left(), 0);
  const next = film({ late: 2000 }), again = Date.now();
  await frameAt(next, 2);
  assert.ok(Date.now() - again < 600, 'after one silence the next pictures are not waited for long');
  next.show(2);
  const seen = film({ late: 300 });
  await frameAt(film(), 1);
  await frameAt(seen, 2);
  assert.equal(seen.picture, 2, 'and after a word they are again');
});

test('a film that stands is ready; one that is lost or too slow says no', async () => {
  const video = film();
  assert.equal(await settled(video), true);
  const broken = film({ found: 500 }), come = frameAt(broken, 1);
  broken.fail();
  assert.equal(await come, false);
  assert.equal(await frameAt(film({ found: 500 }), 1, { longest: 20 }), false);
});
