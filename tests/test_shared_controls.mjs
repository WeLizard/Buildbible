import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { el, setChildren } from '../src/buildbible/web/kit/kit.mjs';
import * as motion from '../src/buildbible/extensions/motion_studio/ui/dom.mjs';

const { shell, form } = globalThis.BBControls;

class Element {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.children = []; this.events = {}; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { this.events[name] = fn; }
}
globalThis.document = { createElement: tag => new Element(tag), createTextNode: text => ({ text }) };

test('Studio loads the renderer before any classic consumer', () => {
  const html = readFileSync(new URL('../src/buildbible/web/index.html', import.meta.url), 'utf8');
  const at = html.indexOf('/static/kit/controls.js');
  assert.ok(at >= 0 && at < html.indexOf('/static/pc-queue.js'));
  const dossier = readFileSync(new URL('../src/buildbible/extensions/dossier/ui/index.html', import.meta.url), 'utf8');
  const controls = dossier.indexOf('/static/kit/controls.js');
  assert.ok(controls >= 0 && controls < dossier.indexOf('/static/packages.js'));
  assert.equal(motion.el, el);
  assert.equal(motion.setChildren, setChildren);
});

test('a request nobody answered is told in Russian, and everything else as it was', async () => {
  let answer;
  const context = vm.createContext({ location: { href: 'http://127.0.0.1:8790/', origin: 'http://127.0.0.1:8790' }, URL, TypeError, fetch: async () => answer() });
  vm.runInContext(readFileSync(new URL('../src/buildbible/web/kit/controls.js', import.meta.url), 'utf8'), context);
  const wrong = error => { answer = () => { throw error; }; return where => context.fetch(where).then(() => null, e => e); };
  for (const words of ['Failed to fetch', 'Load failed', 'NetworkError when attempting to fetch resource.']) {
    const said = new TypeError(words), got = await wrong(said)('/api/duty');
    assert.deepEqual([got.name, got.message, got.cause], ['TypeError', 'Нет связи со Студией', said]);
  }
  assert.equal((await wrong(new TypeError('Failed to fetch'))({ url: 'https://example.net/a' })).message, 'Нет связи с сайтом');
  for (const other of [Object.assign(new Error('The user aborted a request.'), { name: 'AbortError' }), new TypeError("Failed to execute 'fetch': bad header")])
    assert.equal(await wrong(other)('/api/duty'), other, 'what was stopped or asked wrongly is not a lost connection');
  answer = () => 'ответ';
  assert.equal(await context.fetch('/api/duty'), 'ответ');
});

test('shell defaults stay attributes and workshop values stay properties', () => {
  const attrs = { checked: true, disabled: false, value: '01', 'aria-pressed': 'false' };
  const initial = shell.check(attrs);
  assert.deepEqual(initial.attrs, { type: 'checkbox', checked: '', value: '01', 'aria-pressed': 'false' });
  for (const create of [el, form]) {
    const current = create.check(attrs);
    assert.equal(current.value, '01');
    assert.equal(current.checked, true);
    assert.equal(current.attrs.checked, undefined);
  }
  assert.equal(el.option({ selected: false }).selected, false);
});

test('short messages share status semantics and keep their local duration', t => {
  const box = new Element('body');
  document.body = { appendChild: child => box.append(child) };
  const timer = t.mock.method(globalThis, 'setTimeout', () => 0);
  globalThis.BBControls.toastFor(3500)('<b>текст</b>', true);
  assert.equal(box.children[0].attrs.role, 'status');
  assert.equal(box.children[0].className, 'cx-toast bad');
  assert.equal(box.children[0].textContent, '<b>текст</b>');
  assert.equal(timer.mock.calls[0].arguments[1], 3500);
});

test('labels, search, events and literal text survive composition', () => {
  const handler = () => {};
  const name = '<img src=x>';
  const search = el.search({ placeholder: name, on: { input: handler }, 'data-focus': 'filter' });
  assert.equal(search.attrs['aria-label'], name);
  assert.equal(search.events.input, handler);
  assert.equal(search.attrs['data-focus'], 'filter');
  assert.equal(el.search({ placeholder: name, 'aria-labelledby': 'heading' }).attrs['aria-label'], undefined);
  const field = el.field(name, search);
  assert.equal(field.tag, 'label');
  assert.deepEqual(field.children[0].children, [{ text: name }]);
  assert.equal(field.children[1], search);
  const panel = el.panel({ class: 'local' }, el.panelHead(name), field);
  assert.equal(panel.className, 'k-panel local');
  assert.equal(panel.children[0].className, 'k-panel-head');
  const action = el.action({ on: handler }, 'ok');
  assert.equal(action.attrs.type, 'button');
  assert.equal(action.events.click, handler);
  setChildren(panel, [null, [false, 0, el.actions(action)]]);
  assert.equal(panel.children[0].text, '0');
  assert.equal(panel.children[1].children[0], action);
});
