import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

async function operations() {
  const window = { addEventListener() {} };
  const code = await readFile(new URL('../src/buildbible/web/workbench.js', import.meta.url), 'utf8');
  const context = vm.createContext({ window, console });
  vm.runInContext(await readFile(new URL('../src/buildbible/web/kit/controls.js', import.meta.url), 'utf8'), context);
  vm.runInContext(code, context);
  return window.BBWorkbench;
}

test('the card assigns individual material maps and leaves ambiguous roles for the owner', async () => {
  const { inputFor, fill } = await operations();
  const op = { inputs: ['basecolor'], optional: ['normal'], input_roles: { basecolor: ['maps.basecolor'], normal: ['custom.normal'] },
    input_formats: { basecolor: ['png'], normal: ['png'] } };
  const color = { file: 'clay.PNG', ref: 'a', role: 'maps.basecolor' };
  const normal = { file: 'surface.png', ref: 'b', role: 'custom.normal' };
  assert.equal(inputFor(op, normal), 'normal');
  assert.equal(inputFor(op, { ...normal, file: 'broken.txt' }), null);
  assert.deepEqual({ ...fill(op, [normal, color]) }, { basecolor: 'a', normal: 'b' });
  assert.deepEqual({ ...fill(op, [normal, { ...normal, ref: 'c' }, color]) }, { basecolor: 'a' });
  assert.deepEqual({ ...fill(op, [{ ...color, temporary: true }]) }, {});
});

test('GIF and frame archives are suggested only for operations that can open them', async () => {
  const { inputFor, fill } = await operations();
  const frames = { inputs: ['video'], input_formats: { video: ['gif', 'zip', 'mp4'] } };
  const gif = { role: 'preview', file: 'shot.gif', ref: 'preview' };
  assert.equal(inputFor(frames, gif), 'video');
  assert.equal(inputFor(frames, { ...gif, file: 'frames.zip' }), 'video');
  assert.equal(inputFor({ inputs: ['video'] }, gif), null);
  assert.deepEqual({ ...fill(frames, [gif, { role: 'video', file: 'take.mp4', ref: 'take' }]) }, { video: 'take' });
  assert.deepEqual({ ...fill(frames, [gif]) }, {});
});

class Element {
  constructor(tag) { this.tagName = tag; this.children = []; this.listeners = {}; this.attributes = {}; this.hidden = false; this.open = false; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  setAttribute(name, value) { this.attributes[name] = value; this[name] = value; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  get childNodes() { return this.children; }
  set textContent(text) { this.replaceChildren(text); }
  get textContent() { return this.children.map(item => item instanceof Element ? item.textContent : String(item)).join(''); }
}

async function harness(data) {
  const opened = [];
  const shops = [{ id: 'motion-studio', title: 'Анимация персонажа', ui_title: 'Стенд рига', opens: ['model'], opens_kept: true }];
  const window = { BBWords: { plural: () => 'файлов' }, BBTools: {
    shops: () => shops,
    openShop: (shop, options) => opened.push({ shop: shop.id, options })
  } };
  const document = { body: new Element('body'), createTextNode: text => text, createElement: tag => new Element(tag), querySelector: () => null };
  const source = await readFile(new URL('../src/buildbible/web/packages.js', import.meta.url), 'utf8');
  const context = vm.createContext({ window, document, Node: Element, fetch: async () => ({ ok: true, json: async () => ({ ...data, items: [] }) }),
    Date, Map, Set, String, Number, Math, encodeURIComponent, console });
  vm.runInContext(await readFile(new URL('../src/buildbible/web/kit/controls.js', import.meta.url), 'utf8'), context);
  vm.runInContext(source, context);
  const block = window.BBPackages.block({ projectId: 'p1', openFile: path => opened.push({ file: path }), openThing() {} });
  await block.open('thing-1');
  return { block, opened, body: document.body };
}

test('template appears without package and opens a tool with immutable resource identity', async () => {
  const resourceId = 'r-' + 'e'.repeat(32);
  const { block, opened } = await harness({ name: 'Фигура', resource_id: resourceId, versions: [], current: null,
    template: { kind: 'character', title: 'Персонаж', steps: [{ id: 'rig', title: 'Риг' }], roles: ['rig'], tools: ['motion-studio'] }, candidates: [] });
  assert.equal(block.node.hidden, false);
  assert.equal(block.node.open, true);
  assert.match(block.node.textContent, /Что хранится в карточке · Персонаж/);
  assert.match(block.node.textContent, /Стенд рига/);
  assert.doesNotMatch(block.node.textContent, /\brig\b/);
  const toolButton = findText(block.node, /Стенд рига/);
  toolButton.listeners.click();
  assert.equal(opened.length, 1);
  assert.equal(opened[0].options.card, 'thing-1');
  assert.equal(opened[0].options.thing.resource_id, resourceId);
  assert.equal(opened[0].options.open, undefined);
});

test('only one approved rig file is passed to the motion studio', async () => {
  const { block, opened } = await harness({ name: 'Фигура', current: 2, candidates: [],
    template: { steps: [], roles: ['rig'], role_titles: { rig: 'Модель со скелетом' }, tools: ['motion-studio'], inputs: { 'motion-studio': ['rig'] } },
    roles: [{ id: 'rig', title: 'Модель со скелетом' }],
    versions: [
      { version: 1, state: 'acc', kept: true, checks: [], made_with: [], needs: [], licenses: [], measures: {},
        files: [{ role: 'rig', kind: 'model', path: 'companion:assets/old.glb', title: 'Старый риг' }] },
      { version: 2, state: 'acc', kept: true, checks: [], made_with: [], needs: [], licenses: [], measures: {},
        files: [{ role: 'rig', kind: 'model', path: 'companion:assets/rig.glb', title: 'Риг' }] }
    ] });
  findText(block.node, /версия 2/).listeners.click();
  assert.equal(opened[0].options.open, 'companion:assets/rig.glb');
  assert.equal(opened[0].options.card, 'thing-1');
});

test('candidates are visible and their exact path can be opened', async () => {
  const { block, opened } = await harness({ name: 'Фигура', versions: [], current: null,
    template: null, roles: [{ id: 'rig', title: 'Модель со скелетом' }], candidates: [{ state: 'outdated', thing: 'thing-1', role: 'rig', path: 'companion:assets/new.glb', file: 'new.glb' }] });
  assert.match(block.node.textContent, /Кандидаты на приёмку/);
  assert.match(block.node.textContent, /Основание устарело/);
  assert.match(block.node.textContent, /Модель со скелетом/);
  assert.doesNotMatch(block.node.textContent, /\brig\b/);
  findText(block.node, /Открыть файл/).listeners.click();
  assert.deepEqual(opened, [{ file: 'companion:assets/new.glb' }]);
  assert.ok(findText(block.node, /Всё равно вынести на приёмку/));
});

function findText(node, pattern) {
  if (node instanceof Element && node.tagName === 'button' && pattern.test(node.textContent)) return node;
  for (const child of node.children || []) if (child instanceof Element) {
    const found = findText(child, pattern);
    if (found) return found;
  }
  return null;
}

test('choose the intended prop revision and forward its exact provenance, never a draft or an unrelated role', async () => {
  const prop = (name, more={}) => ({ path: `companion:packages/t-11111111/v1/${name}.glb`, file: name + '.glb', kind: 'model', title: 'Модель', role: 'mesh', sha256: name.repeat(64), ...more });
  const data = { name: 'Фигура', current: 1, candidates: [], roles: [],
    template: { kind: 'prop', tools: ['motion-studio'], steps: [], inputs: { 'motion-studio': ['mesh'] } },
    versions: [{ state: 'acc', version: 1, kept: true, checks: [], made_with: [], needs: [], licenses: [], measures: {},
      files: [prop('a'), prop('b'), prop('c', { temporary: true }), prop('d', { role: 'rig' })] }] };
  const { block, opened, body } = await harness(data);
  findText(block.node, /выбрать \(2\)/).listeners.click();
  assert.equal(opened.length, 0);
  assert.doesNotMatch(body.textContent, /[cd]\.glb/);
  findText(body, /b\.glb/).listeners.click();
  const { options } = opened[0];
  assert.equal(options.open, prop('b').path);
  assert.equal(options.thing.kind, 'prop');
  assert.equal(options.role, 'mesh');
  assert.equal(options.sha256, 'b'.repeat(64));
  for (const override of [{ missing: true }, { temporary: true }, { current: 2 }]) {
    const trial = await harness({ ...data, ...override });
    findText(trial.block.node, /Стенд рига/).listeners.click();
    assert.equal(trial.opened[0].options.open, undefined);
  }
});
