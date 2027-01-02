// Keys of movement: what a value is between them, how they are written by the hand, where they carry particles.
import test from 'node:test';
import assert from 'node:assert/strict';

const U = new URL('../src/buildbible/extensions/effects/ui/', import.meta.url);
const K = await import(new URL('keys.mjs', U)), E = await import(new URL('effect.mjs', U)), P = await import(new URL('particles.mjs', U));
const near = (a, b, by = 1e-6) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`);
const layer = (mode, more = {}) => E.readLayer({ id: 'one', asset: '', renderMode: mode, start: 1, end: 3, ...more }, 4, 0);

test('a smooth way goes through its keys without a stop and never beyond them', () => {
  const keys = [{ at: 0, ease: 'smooth', x: 0 }, { at: 1, ease: 'smooth', x: 2 }, { at: 2, ease: 'smooth', x: 5 }, { at: 3, ease: 'smooth', x: 5 }], at = t => K.valueAt(keys, 'x', t, 0);
  for (const k of keys) near(at(k.at), k.x);
  near(at(-1), 0); near(at(9), 5);
  assert.ok((at(1.01) - at(0.99)) / 0.02 > 1.5, 'it goes on through the middle key');
  for (let t = 0; t < 3; t += 0.05) assert.ok(at(t + 0.05) >= at(t) - 1e-9 && at(t) <= 5 + 1e-9);
  near(K.valueAt([{ at: 0, ease: 'hold', x: 1 }, { at: 1, ease: 'smooth', x: 3 }], 'x', 0.99, 0), 1);
  near(K.valueAt(keys, 'y', 1, 7), 7);
});

test('the first key of a value that was moving keeps its way; a thing lifted at one key stays as high at the others', () => {
  const l = layer('symbol3d', { xStart: -2, xEnd: 2, easing: 'linear' });
  K.putKey(l, 1, { x: 1 }, 2);
  assert.deepEqual(l.keys.map(k => [k.at, k.x]), [[0, -2], [1, 1], [2, 2]]);
  K.putKey(l, 1, { y: 3 }, 2);
  assert.deepEqual(l.keys.map(k => k.y), [0, 3, 0]);
  assert.equal(K.moveKey(l, 1, 2, 2), 1, 'no key goes onto another');
  assert.equal(K.moveKey(l, 1, 0.5, 2), 0.5);
  for (const at of [0, 0.5, 2]) K.dropKey(l, at);
  assert.equal(l.keys, undefined);
});

test('a ready movement comes back to what was there; one that comes from nothing has nothing before it', () => {
  for (const id of Object.keys(K.MOVES)) {
    const l = layer('symbol3d', { scaleStart: 2, scaleEnd: 2 }), now = K.poseAt(l, 1.5); K.addMove(l, id, 0.5, 2, c => now[c]);
    E.readLayer(structuredClone(l), 4, 0);
    if (['pop', 'squash', 'jump', 'swing', 'shake', 'pulse', 'flyIn'].includes(id)) assert.deepEqual(K.poseAt(l, 2.9), now, id);
    if (id === 'pop') near(K.poseAt(l, 1.2).scale, 0);
    if (id === 'shut') near(K.poseAt(l, 2.9).scale, 0);
  }
});

test('a cloud goes along its keys whole, or leaves its particles where they were born', () => {
  const keys = [{ at: 0, x: -4, y: 1 }, { at: 2, x: 4, y: 1, turn: 90 }], whole = layer('burst3d', { keys, particleCount: 20, particleSpeed: 0, gravity: 0 }), left = { ...whole, behind: true };
  const sway = P.swayAt(whole, 3), p = P.particleAt(whole, 19, 2.6), q = P.particleAt(left, 19, 2.6), born = 1 + whole.emissionDuration;
  const c = K.brought(sway, P.sourceAt(whole, 3)); near(c.x, 4); near(c.y, 1);
  assert.equal(P.swayAt(left, 3), null); assert.ok(P.particleAt(whole, 0, 1.1).alive); near(P.particleAt(left, 0, 1.1).x, -4);
  if (p.alive) near(p.x, 0); if (q.alive) near(q.x, K.valueAt(left.keys, 'x', born - 1, 0));
});

test('a trail told to go by keys keeps the way it had', () => {
  const l = layer('trail3d', { xStart: -2, xEnd: 2, trailPath: 'arc', trailCurve: 2 }), was = [0, 0.25, 0.5, 0.75, 1].map(p => P.pathPoint(l, p));
  P.layWay(l); const goes = l.end - l.start - l.trailLength;
  was.forEach((p, i) => { const q = P.trailPoint(l, l.start + goes * i / 4); near(q.x, p.x, 1e-3); near(q.y, p.y, 1e-3); });
});

test('a ready movement of the camera is a movement a file may hold; a hit dies down, the dizzy one keeps the size of what it looks at', async () => {
  const C = await import(new URL('camera.mjs', U)), first = { at: 0, x: 0, y: 1, z: 0, away: 6, around: 20, rise: 10 }, made = id => { const camera = { keys: [{ ...first, ease: 'smooth' }] }, now = C.cameraAt({ camera }, 0); K.addMove(camera, id, 0.5, 4, c => now[c], K.CAMERA); return { camera }; };
  for (const id of Object.keys(K.SHOTS)) K.readKeys(made(id).camera.keys, K.CAMERA, id);
  const hit = made('hit'); near(C.cameraAt(hit, 0.4).shake, 0); near(C.cameraAt(hit, 0.53).shake, 1); near(C.cameraAt(hit, 2).shake, 0); near(C.cameraAt(hit, 2).away, 6);
  const big = t => { const p = C.cameraAt(made('vertigo'), t); return p.away * Math.tan(p.lens * Math.PI / 360); };
  for (let t = 0.5; t < 2; t += 0.1) near(big(t) / big(0), 1, 0.03);
  assert.deepEqual(C.frameIn(1000, 400, 200, 1), { x: 400, y: 0, w: 400, h: 400 });
});

test('the four sliders stretch the keys with the effect', () => {
  const e = E.readEffect({ schema: 'sample.vfx/1.6', duration: 2, keys: [{ at: 1, x: 2 }], camera: { keys: [{ at: 1.5, away: 3 }] }, layers: [{ id: 'one', renderMode: 'burst3d', end: 2, keys: [{ at: 0.5, x: 1 }] }] }), t = E.tuned(e, { ...E.PLAIN, duration: 2 });
  assert.deepEqual([t.keys[0].at, t.layers[0].keys[0].at, t.camera.keys[0].at], [2, 1, 3]);
});
