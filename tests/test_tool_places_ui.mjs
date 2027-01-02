// The menu of a project: every tool by what it is for, the owner's own tools first, and a tool of BuildBible that gave its
// place to a better one of his is kept aside and not lost.
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = name => readFileSync(new URL(`../src/buildbible/web/${name}`, import.meta.url), 'utf8');

async function studio(answers, read_through = true) {
  const node = () => { const n = { dataset: {}, style: {}, children: [], classList: { toggle() {}, add() {}, remove() {}, contains: () => false }, append(...c) { n.children.push(...c); }, appendChild(c) { n.children.push(c); }, replaceChildren(...c) { n.children = c; }, setAttribute(k, v) { n[k] = v; }, getAttribute: k => n[k], addEventListener(ev, fn) { n[`on${ev}`] = fn; }, querySelector: () => null, querySelectorAll: () => [] }; return n; };
  const parts = {}, by = id => (parts[id] ??= node());
  const document = { readyState: 'complete', hidden: true, documentElement: { dataset: {} }, createElement: node, createElementNS: node, createTextNode: t => t, getElementById: by, querySelector: () => null, querySelectorAll: () => [], addEventListener() {} };
  const window = { addEventListener() {}, BBConnected: { row: () => ({ tracks: ['game'] }), current: () => 'game', onPage: () => false }, BBWords: { plural: (n, one) => one }, open: (...a) => { window.opened = a; } };
  const ground = vm.createContext({ window, document, console, URL, setTimeout, setInterval() {}, encodeURIComponent, navigator: {}, localStorage: { getItem: () => null, setItem() {} }, sessionStorage: { getItem: () => null, setItem() {} }, location: { hash: '', search: '', href: 'http://127.0.0.1/' }, history: { replaceState() {} }, URLSearchParams,
    fetch: async url => ({ ok: url in answers, statusText: 'нет', json: async () => answers[url] || {} }) });
  for (const name of ['kit/controls.js', 'icons.js', 'tool-cards.js', 'toolview.js']) vm.runInContext(read(name), ground);
  const both = window.BBTools.refresh();
  if (read_through) await both;
  return window;
}

const program = (id, more) => ({ id, title: id, kind: 'service', state: 'ready', can_start: true, open_url: `http://127.0.0.1:9${id.length}00/`, projects: [], pages: [], tool: true, ...more });
const shop = (id, more) => ({ id, title: id, offers: [], ...more });
const names = ({ groups }) => Object.fromEntries(Array.from(groups, g => [g.id, Array.from(g.tools, t => t.id)]));

test('tools stand by what they are for, the review first and the owner’s own before those of BuildBible', async () => {
  const { BBTools } = await studio({ '/api/connected': [{ id: 'game', name: 'Игра' }],
    '/api/workbench/tools': { tools: [shop('sound-fx'), shop('textures'), shop('review-board'), shop('motion-studio')] },
    '/api/services': { services: [program('my-tiles', { group: 'textures', icon: 'bricks', about: 'Плитка по раскладке.' }), program('strange', { group: 'no-such' })] } });
  const said = BBTools.places('game'), ids = names(said);
  assert.equal(said.groups[0].id, 'first'); assert.deepEqual(ids.first, ['review-board']);
  assert.deepEqual(ids.models, ['my-tiles', 'textures'], 'models and textures lie on one shelf');
  assert.deepEqual(ids.media, ['sound-fx']); assert.ok(ids.characters.includes('motion-studio'));
  assert.deepEqual(ids.other, ['strange'], 'a group nobody knows is «Другое», the tool is not lost');
  assert.equal(said.groups.find(g => g.id === 'models').tools[0].badge, 'bricks');
  assert.equal(said.away.length, 0);
});

test('a shelf keeps the order of work, whatever order the tools are read in', async () => {
  const { BBTools } = await studio({ '/api/connected': [], '/api/services': { services: [program('mine', { group: 'textures' })] },
    '/api/workbench/tools': { tools: ['font-viewer', 'projection', 'effects', 'stranger', 'mesh-check', 'face', 'textures', 'world', 'speech-text', 'models', 'dossier', 'sound-fx'].map(id => shop(id, id === 'stranger' ? { offers: [{ roles: { out: 'mesh' } }] } : {})) } });
  const ids = names(BBTools.places('game'));
  assert.deepEqual(Object.keys(ids), ['characters', 'models', 'world', 'media']);
  assert.deepEqual(ids.characters, ['dossier', 'face']);
  assert.deepEqual(ids.models, ['models', 'mesh-check', 'stranger', 'mine', 'textures', 'projection'], 'kind by kind, his own first in its kind');
  assert.deepEqual(ids.world, ['world', 'effects']); assert.deepEqual(ids.media, ['sound-fx', 'speech-text', 'font-viewer']);
});

test('while one of the two lists is on its way, a service and what replaced it are never seen together', async () => {
  let give;
  const late = new Promise(done => { give = done; });
  const { BBTools } = await studio({ '/api/connected': [], '/api/services': { services: [program('fonts-service', { group: 'media' })] },
    '/api/workbench/tools': late.then(() => ({ tools: [shop('font-viewer', { ui_url: '/api/workbench/ui/font-viewer/index.html', replaces_services: ['fonts-service'] })] })) }, false);
  await new Promise(done => setTimeout(done, 20));   // the services have answered by now
  assert.deepEqual(names(BBTools.places('game')), {}, 'the old list stands until both are here');
  give();
  await new Promise(done => setTimeout(done, 20));
  assert.deepEqual(names(BBTools.places('game')).media, ['font-viewer']);
});

test('a better tool of the owner takes the place of ours, and ours is kept aside', async () => {
  const { BBTools } = await studio({ '/api/connected': [], '/api/workbench/tools': { tools: [shop('sound-fx'), shop('textures')] },
    '/api/services': { services: [program('my-tiles', { group: 'textures', instead: ['textures'] })] } });
  const said = BBTools.places('game');
  assert.deepEqual(names(said).models, ['my-tiles']);
  assert.deepEqual(Array.from(said.away, t => t.id), ['textures']);
});

test('a tool of another project is not in the menu of this one, a program without the mark is no tool', async () => {
  const { BBTools } = await studio({ '/api/connected': [], '/api/workbench/tools': { tools: [shop('own', { project: 'game' }), shop('theirs', { project: 'film' })] },
    '/api/services': { services: [program('elsewhere', { projects: ['film'] }), program('editor', { tool: false }), program('paged', { tool: false, pages: [{ id: 'fonts', title: 'Буквы', url: 'http://127.0.0.1:9100/f/', tool: true, group: 'media' }, { id: 'queue', title: 'Очередь', url: 'http://127.0.0.1:9100/q/' }] })] } });
  const all = Object.values(names(BBTools.places('game'))).flat();
  for (const id of ['theirs', 'elsewhere', 'editor', 'paged', 'paged#queue']) assert.ok(!all.includes(id), id);
  assert.ok(all.includes('own') && all.includes('paged#fonts'));
});

test('only available shipped editors share a menu row, project workbenches stay independent', async () => {
  const ui = id => shop(id, { ui_url: '/api/workbench/ui/' + id + '/index.html' });
  const list = async tools => {
    const { BBTools } = await studio({ '/api/connected': [], '/api/workbench/tools': { tools }, '/api/services': { services: [] } });
    return names(BBTools.places('game')).models.sort();
  };
  assert.deepEqual(await list([ui('textures'), ui('tileforge'), ui('tilelab'), ui('projection'), ui('texturelab')]), ['projection', 'textures']);
  assert.deepEqual(await list([ui('textures'), { ...ui('tileforge'), project: 'game' }]), ['textures', 'tileforge']);
  assert.deepEqual(await list([ui('tileforge'), shop('textures')]), ['textures', 'tileforge']);
  assert.deepEqual(await list([ui('texturelab')]), ['texturelab']);
});

test('an emblem is asked for only where one is drawn: a missing one is an error in every page that shows the tools', async () => {
  const { BBToolCards } = await studio({ '/api/connected': [], '/api/workbench/tools': { tools: [] }, '/api/services': { services: [] } });
  const drawn = id => existsSync(new URL(`../src/buildbible/web/tools/${id}.webp`, import.meta.url)), emblems = Array.from(BBToolCards.emblems());
  assert.ok(emblems.length > 10);
  assert.deepEqual(emblems.filter(id => !drawn(id)), [], 'draw it, or say in tool-cards.js that there is none yet');
  assert.deepEqual(Array.from(BBToolCards.bare()).filter(drawn), [], 'it is drawn now: take it out of the list of those without one');
});
