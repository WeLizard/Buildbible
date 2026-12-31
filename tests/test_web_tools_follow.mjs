// The built-in tools stay open between visits: which project they show (web/connected.js) and how a new file is named.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const web = name => readFileSync(new URL(`../src/buildbible/web/${name}`, import.meta.url), 'utf8');
const piece = (text, start) => { const at = text.indexOf(start); assert.ok(at >= 0, start); return text.slice(at, text.indexOf('\n  }', at) + 4); };

test('a tool moves to the project opened since, once, and never away from unsaved work', () => {
  const page = new Function(`let current = null; ${piece(web('connected.js'), 'function follow(')} return { open: id => { current = id; }, follow };`)();
  const memo = {}, known = [{ id: 'a' }, { id: 'b' }];
  assert.equal(page.follow(memo, known), null, 'no project is open');
  page.open('a');
  assert.equal(page.follow(memo, known), 'a');
  assert.equal(page.follow(memo, known), null, 'a project picked by hand stays');
  page.open('b');
  assert.equal(page.follow(memo, known, true), null, 'unsaved work');
  assert.equal(page.follow(memo, known), 'b', 'it moves when the work is saved');
  page.open('new');
  assert.equal(page.follow(memo, known), null, 'a project the tool does not know yet');
  assert.equal(page.follow(memo, [...known, { id: 'new' }]), 'new', 'and moves to it as soon as it does');
});

test('a new file never takes the name of another, whatever the letters', () => {
  const free = new Function('st', `${piece(web('workbench.js'), 'function freeName(')} return freeName;`)(() => ({ data: { assets: [{ asset: 'Door' }, { asset: 'door-2' }] } }));
  assert.equal(free('p', 'door'), 'door-3');
  assert.equal(free('p', 'window'), 'window');
});

test('counting words', () => {
  const window = {};
  new Function('window', web('words.js'))(window);
  assert.deepEqual([1, 2, 5, 11, 12, 21, 22, 111].map(n => window.BBWords.plural(n, 'вещь', 'вещи', 'вещей')),
    ['вещь', 'вещи', 'вещей', 'вещей', 'вещей', 'вещь', 'вещи', 'вещей']);
});
