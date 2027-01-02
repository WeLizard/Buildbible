import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';

const three = new URL('../src/buildbible/web/vendor/three/three.module.js', import.meta.url);
const file = new URL('../src/buildbible/extensions/effects/ui/thumbnails.mjs', import.meta.url);
const source = (await readFile(file, 'utf8'))
  .replace("'/static/vendor/three/three.module.js'", JSON.stringify(three.href))
  .replace(/'\.\/([a-z]+)\.mjs'/g, (_, name) => JSON.stringify(new URL(`${name}.mjs`, file).href));
const { thumbnails, samples, frameBounds, askedWidth } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

const flush = () => new Promise(resolve => setImmediate(resolve));
const reply = key => ({ home: 'loaded-home', at: 0.46, effect: { schema: 'sample.vfx/1.4', name: key, duration: 1, layers: [] } });
const canvas = key => {
  const view = { setAttribute() {} };
  return { view, button: { dataset: { id: key }, querySelector: () => view } };
};

function harness(open) {
  const calls = [], writes = [], commands = [], jobs = new Map(), watching = new Set();
  let onVisibility, created = 0, disposed = 0, token = 0;
  const app = {
    data: { recipes: ['a', 'b', 'c'].map(key => ({ key, home: 'listing-home', at: 0.2 })) },
    act(action, { key }) { calls.push([action, key]); return open(key); },
    picture(path, home) { return path === 'smoke.png' ? { path, home } : null; },
    url(picture, small) { return [picture.home, picture.path, small].join('/'); },
  };
  const list = { buttons: [], querySelectorAll() { return this.buttons; } };
  const driver = {
    observe(fn) {
      onVisibility = fn;
      return { observe: canvas => watching.add(canvas), disconnect: () => watching.clear(), takeRecords() {} };
    },
    schedule(task) { jobs.set(++token, task); return token; },
    cancel(id) { jobs.delete(id); },
    show(target, result) { writes.push([target, result]); },
    painter() {
      created++;
      return {
        async render(effect, at, address, wanted) {
          commands.push({ effect: effect.name, at, sprite: address('smoke.png'), missing: address('missing.png'), wanted: wanted() });
          return { pixels: effect.name };
        },
        dispose() { disposed++; },
      };
    },
  };
  const panel = thumbnails(app, list, driver);
  return {
    panel, app, calls, writes, commands, watching, jobs,
    get created() { return created; }, get disposed() { return disposed; },
    rows(...keys) {
      const shown = keys.map(canvas);
      list.buttons = shown.map(row => row.button);
      panel.refresh();
      return shown.map(row => row.view);
    },
    show(...canvases) {
      onVisibility(canvases.map(target => ({ target, isIntersecting: true, intersectionRatio: 1 })));
    },
    hide(...canvases) {
      onVisibility(canvases.map(target => ({ target, isIntersecting: false, intersectionRatio: 0 })));
    },
    async step() {
      const next = jobs.entries().next().value;
      if (next) { jobs.delete(next[0]); next[1](); }
      await flush();
    },
  };
}

test('the authored preview instant takes priority and particle fallback samples their live window', () => {
  const effect = { duration: 4, layers: [
    { visible: false, start: 0, end: 4 },
    { visible: true, renderMode: 'burst3d', start: 2, end: 4, particleLife: 0.1, emissionDuration: 0.1 },
  ] };
  assert.deepEqual(samples(effect, 9), [4, 2.09]);
  assert.deepEqual(samples(effect, null), [1, 2.09]);
  assert.equal(samples(effect, -1)[0], 0);
});

test('framing omits hidden geometry and accounts for sprite rotation and projected surfaces', () => {
  const root = new THREE.Group();
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ rotation: Math.PI / 2 }));
  sprite.scale.set(4, 2, 1);
  sprite.position.set(1, 3, 0);
  root.add(sprite);
  const hidden = new THREE.Mesh(new THREE.BoxGeometry(10, 10, 10), new THREE.MeshBasicMaterial());
  hidden.position.set(100, 100, 100);
  hidden.visible = false;
  root.add(hidden);
  const flat = frameBounds(root);
  assert.ok(flat.min.distanceTo(new THREE.Vector3(0, 1, 0)) < 1e-10);
  assert.ok(flat.max.distanceTo(new THREE.Vector3(2, 5, 0)) < 1e-10);

  root.remove(sprite);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial());
  floor.rotation.x = -Math.PI / 2;
  root.add(floor);
  const turn = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 4);
  assert.ok(frameBounds(root).getSize(new THREE.Vector3()).y < 1e-9);
  assert.ok(frameBounds(root, turn).getSize(new THREE.Vector3()).y > 1);
});

test('visible recipes are opened serially, share a renderer, and reuse cached pixels after search', async () => {
  const pending = new Map();
  const h = harness(key => new Promise(resolve => pending.set(key, () => resolve(reply(key)))));
  const [a, b, c] = h.rows('a', 'b', 'c');
  assert.equal(h.calls.length, 0);
  assert.equal(h.created, 0);
  h.show(a, b, c);
  h.hide(c);
  await h.step();
  assert.deepEqual(h.calls, [['open', 'a']]);
  assert.equal(h.jobs.size, 0, 'another job is not scheduled while open is pending');
  pending.get('a')();
  await flush();
  assert.equal(h.created, 1);
  await h.step();
  assert.deepEqual(h.calls, [['open', 'a'], ['open', 'b']]);
  pending.get('b')();
  await flush();
  await h.step();
  assert.deepEqual(h.commands[0], { effect: 'a', at: 0.46, sprite: `loaded-home/smoke.png/${askedWidth([], 'smoke.png')}`, missing: '', wanted: true });
  assert.equal(h.jobs.size, 0);
  const [found] = h.rows('a');
  h.show(found);
  await h.step();
  assert.deepEqual(h.writes.at(-1), [found, { pixels: 'a' }]);
  assert.equal(h.calls.length, 2);
  assert.equal(h.created, 1);
  h.panel.dispose();
  h.panel.dispose();
  assert.equal(h.disposed, 1);
  assert.equal(h.watching.size, 0);
});

test('an in-flight result from older data is discarded, even when the recipe key survives', async () => {
  const pending = [];
  const h = harness(() => new Promise(resolve => pending.push(resolve)));
  const [old] = h.rows('a');
  h.show(old);
  await h.step();
  h.app.data = structuredClone(h.app.data);
  const [fresh] = h.rows('a');
  h.show(fresh);
  pending.shift()(reply('obsolete'));
  await flush();
  assert.equal(h.created, 0);
  await h.step();
  pending.shift()(reply('new'));
  await flush();
  await h.step();
  assert.deepEqual(h.writes.at(-1), [fresh, { pixels: 'new' }]);
});

test('an unreadable recipe gets a fallback without blocking the next visible recipe', async () => {
  const h = harness(async key => {
    if (key === 'a') throw Error('Спрайт отсутствует');
    return reply(key);
  });
  const [a, b] = h.rows('a', 'b');
  h.show(a, b);
  await h.step();
  await h.step();
  await h.step();
  assert.ok(h.writes.some(([target, value]) => target === a && value?.message === 'Спрайт отсутствует'));
  assert.deepEqual(h.writes.at(-1), [b, { pixels: 'b' }]);
  assert.equal(h.created, 1);
  const [again] = h.rows('a');
  h.show(again);
  await h.step();
  assert.deepEqual(h.writes.at(-1), [again, { message: 'Спрайт отсутствует' }]);
  assert.equal(h.calls.length, 2);
});

test('disposing while a read is pending starts no WebGL work or follow-up reads', async () => {
  let finish;
  const h = harness(() => new Promise(resolve => { finish = resolve; }));
  const [a, b] = h.rows('a', 'b');
  h.show(a, b);
  await h.step();
  h.panel.dispose();
  finish(reply('a'));
  await flush();
  assert.equal(h.created, 0);
  assert.equal(h.calls.length, 1);
  assert.equal(h.jobs.size, 0);
});
