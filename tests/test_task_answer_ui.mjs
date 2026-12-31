// Where a task stands and which answers it has (V-173): the plain part of web/task-answer.js.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const window = {};
const context = vm.createContext({ window, document: {}, Date, Number, Math });
for (const name of ['kit/controls.js', 'task-answer.js']) {
  vm.runInContext(readFileSync(new URL('../src/buildbible/web/' + name, import.meta.url), 'utf8'), context);
}
const { STEPS, QUIET, silence, stepOf, attemptsOf, lastOf, pagesOf, called } = window.BBAnswer;
const plain = x => JSON.parse(JSON.stringify(x));

test('every state of a task has its step, a returned one stays at the acceptance', () => {
  const at = (state, quiet = null) => STEPS[stepOf(state, quiet).at];
  assert.equal(at('todo'), 'Новая');
  assert.equal(at('blocked'), 'Новая');
  assert.equal(at('mine'), 'В работе');
  assert.equal(at('review'), 'На приёмке');
  assert.equal(at('done'), 'Принята');
  assert.equal(at('accepted'), 'Принята');
  assert.deepEqual(plain(stepOf('returned', 0)), { at: 4, back: true });
});

test('a task in work nobody writes about falls back to «Взята»', () => {
  assert.equal(STEPS[stepOf('work', null).at], 'В работе');
  assert.equal(STEPS[stepOf('work', QUIET - 1).at], 'В работе');
  assert.equal(STEPS[stepOf('work', QUIET).at], 'Взята');
});

test('silence is counted in whole days from the last word, else from the day it is watched', () => {
  const now = Date.parse('2026-12-24T12:00:00Z');
  assert.equal(silence('2026-12-24T01:00:00Z', null, now), 0);
  assert.equal(silence('2026-12-20T11:00:00Z', '2026-12-01T00:00:00Z', now), 4);
  assert.equal(silence(null, '2026-12-22T00:00:00Z', now), 2);
  assert.equal(silence('2026-12-25T00:00:00Z', null, now), 0);
  assert.equal(silence(null, null, now), null);
});

test('words of the list are the last answer, unless a handed one waits or they are among the answers already', () => {
  const said = { id: 'said:1', text: 'ждёт', decision: null }, handed = { id: 'e1', from: 'handed', decision: { kind: 'return' } };
  assert.deepEqual(plain(attemptsOf({ said }, null)), [{ ...said, from: 'said' }]);
  assert.deepEqual(plain(attemptsOf({ said }, { attempts: [handed], result: { id: 'e1' }, decision: handed.decision })).map(a => a.id), ['e1', 'said:1']);
  assert.deepEqual(plain(attemptsOf({ said }, { attempts: [{ ...handed, decision: null }], result: { id: 'e1' }, decision: null })).map(a => a.id), ['e1']);
  const settled = { id: 'said:1', from: 'said', decision: { kind: 'return' } };
  assert.deepEqual(plain(attemptsOf({ said: { ...said, decision: { kind: 'return' } } }, { attempts: [settled] })), [settled]);
  assert.deepEqual(plain(attemptsOf({}, null)), []);
  const accepted = { id: 'said:1', from: 'said', decision: { kind: 'accept' } }; // the tick was taken back: the same words wait again, once
  assert.deepEqual(plain(attemptsOf({ said }, { attempts: [accepted, handed], result: null, decision: null })).map(a => [a.id, !!a.decision]), [['e1', true], ['said:1', false]]);
});

test('only the answer that is on the table waits for his word', () => {
  const answer = { id: 'e1', from: 'handed', decision: null };
  assert.equal(lastOf({}, { attempts: [answer], result: { id: 'e1' }, decision: null }).waits, true);
  assert.equal(lastOf({}, { attempts: [answer], result: null, decision: null }).waits, false, 'taken off the agent before he said a word');
  assert.equal(lastOf({ said: { id: 's', decision: null } }, null).waits, true);
  assert.equal(lastOf({}, null).waits, false);
  const key = stamp => lastOf({ said: { id: 's', decision: null, shows: [{ now: { path: 'a.png', stamp } }] } }, null).key;
  assert.notEqual(key('1'), key('2'), 'another picture under the same words is another answer to look at');
});

test('files without «было» stand two at a time and carry their own names, a pair stands alone', () => {
  const lone = n => ({ now: { path: `art/${n}.png` }, note: n === 'b' ? 'Исходная спинка' : undefined }), pair = { was: { path: 'x.png' }, now: { path: 'y.png' }, note: 'слева' };
  const shape = shows => plain(pagesOf(shows)).map(page => page.map(one => one.show));
  assert.deepEqual(shape([lone('a'), lone('b'), lone('c')]), [[0, 1], [2]]);
  assert.deepEqual(shape([lone('a'), pair, lone('b'), lone('c'), pair]), [[0], [1], [2, 3], [4]]);
  assert.deepEqual([called(pair, 'was'), called(pair, 'now'), called(lone('b'), 'now'), called(lone('a'), 'now')], ['Было', 'Стало', 'Исходная спинка', 'a.png']);
});
