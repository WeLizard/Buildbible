// V-112: every order the Studio sends carries its own number; an order the server only queued is not shown as done.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const SOURCE = readFileSync(new URL('../src/buildbible/web/pc-queue.js', import.meta.url), 'utf8');

function studio(answer) {
  const sent = [];
  const store = new Map();
  const window = new EventTarget();
  window.fetch = async (input, init) => {
    sent.push({ url: String(input instanceof Request ? input.url : input), method: (init && init.method) || 'GET' });
    return answer(sent[sent.length - 1]);
  };
  const context = {
    window, location: { href: 'https://bb.example.net/', origin: 'https://bb.example.net' },
    localStorage: { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
    document: { getElementById: () => null },
    crypto, URL, Request, Response, CustomEvent, setTimeout, clearTimeout, console,
  };
  vm.createContext(context);
  vm.runInContext(readFileSync(new URL('../src/buildbible/web/kit/controls.js', import.meta.url), 'utf8'), context);
  vm.runInContext(SOURCE, context);
  return { fetch: window.fetch, sent, store, window };
}

const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

test('an order gets its own number, other requests stay as they are', async () => {
  const s = studio(() => json(200, { id: 'e-1' }));
  await s.fetch('/api/connected/app/events', { method: 'POST', body: '{}' });
  await s.fetch('/api/connected/app/events', { method: 'POST', body: '{}' });
  await s.fetch('/api/connected/app/runs', { method: 'POST', body: '{}' });
  await s.fetch('/api/connected/app/events');
  await s.fetch('/api/connected/app/notes', { method: 'POST', body: '{}' });
  const keys = s.sent.slice(0, 3).map(r => new URL(r.url).searchParams.get('idem'));
  assert.ok(keys.every(k => /^[A-Za-z0-9-]{16,64}$/.test(k)), keys.join());
  assert.equal(new Set(keys).size, 3, 'two clicks are two orders');
  assert.ok(s.sent.slice(3).every(r => !r.url.includes('idem=')));
  // A key given by the caller (the same order sent again) is kept.
  await s.fetch('/api/connected/app/events?idem=order-0000000000000001', { method: 'POST', body: '{}' });
  assert.equal(new URL(s.sent.at(-1).url, 'https://bb.example.net').searchParams.getAll('idem').join(), 'order-0000000000000001');
});

test('an order the server only queued comes back as «not done yet», not as a result', async () => {
  const s = studio(() => json(202, { queued: true, detail: 'Ждёт домашний ПК', order: { key: 'x' } }));
  let changed = 0;
  s.window.addEventListener('bb-orders-changed', () => { changed += 1; });
  const response = await s.fetch('/api/connected/app/runs', { method: 'POST', body: '{}' });
  assert.equal(response.status, 503);
  assert.match((await response.json()).detail, /ждёт в очереди и уйдёт на ПК один раз/);
  assert.equal(changed, 1);
  // Pressed again with the same text: the same order, not a second one.
  await s.fetch('/api/connected/app/runs', { method: 'POST', body: '{}' });
  await s.fetch('/api/connected/app/runs', { method: 'POST', body: '{"other":1}' });
  const keys = s.sent.map(r => new URL(r.url).searchParams.get('idem'));
  assert.equal(keys[1], keys[0]);
  assert.notEqual(keys[2], keys[0]);
});

test('the project list is remembered for the form that works without the PC', async () => {
  const s = studio(() => json(200, [{ id: 'app', name: 'Игра' }, { id: 'site', name: 'Сайт' }]));
  await s.fetch('/api/connected');
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(JSON.parse(s.store.get('bb.orders.projects')), [{ id: 'app', name: 'Игра' }, { id: 'site', name: 'Сайт' }]);
});
