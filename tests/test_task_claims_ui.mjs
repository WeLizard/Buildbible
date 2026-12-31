import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const source = readFileSync(new URL('../src/buildbible/web/task-claims.js', import.meta.url), 'utf8');

function fake({remote = false} = {}) {
  const calls = [], notices = [], asked = [];
  const window = {BBControls: {askFor: field => {asked.push(field);}}};
  vm.runInNewContext(source, {window, document: {documentElement: {dataset: {publicGateway: String(remote)}}}});
  function el(tag, attrs, ...children) {
    return {tag, attrs, childNodes: children.flat(), listeners: {}, value: '', disabled: false,
      append(...items) {this.childNodes.push(...items);},
      replaceChildren(...items) {this.childNodes = items;},
      addEventListener(name, fn) {this.listeners[name] = fn;},
      focus() {this.focused = true;}
    };
  }
  const opts = {el, api: async (url, init) => {calls.push({url, body: JSON.parse(init.body)});},
    toast: msg => notices.push(msg), reload: async () => {notices.push('reload');},
    projectId: 'p/one', task: 'T1'};
  const walk = function* (node) {
    if (!node || typeof node !== 'object') return;
    yield node;
    for (const child of node.childNodes || []) yield* walk(child);
  };
  const button = (root, label) => [...walk(root)].find(n => n.tag === 'button' && n.childNodes.includes(label));
  return {window, calls, notices, asked, opts, button, walk};
}
const cp = {id:'cp2', text:'done', next_step:'next', revision:'abc'};
const a = {status:'active', holder:'agent:alpha', claim_id:'claim2', checkpoint:cp};

test('a task held by another agent does not offer a blind manual take', () => {
  const f = fake();
  assert.equal(f.window.BBClaims.canTake(a), false);
  assert.equal(f.window.BBClaims.canTake({status:'free'}), true);
  assert.equal(f.window.BBClaims.canTake({status:'conflict'}), false);
});
test('handoff requires explicit click and submits the exact displayed claim and checkpoint', async () => {
  const f = fake();
  const view = f.window.BBClaims.render({...f.opts, claim:a});
  f.button(view, 'Передать другому').attrs.on.click();
  const [name, reason] = [...f.walk(view)].filter(n => n.tag === 'input' || n.tag === 'textarea');
  const confirm = f.button(view, 'Передать');
  await confirm.listeners.click();
  assert.equal(f.calls.length, 0);
  assert.deepEqual(f.asked, [name]); // the press is not silent: the empty field asks for itself
  name.value = 'beta'; reason.value = 'смена';
  await confirm.listeners.click();
  assert.deepEqual(f.calls, [{url:'/api/connected/p%2Fone/task-handoff',
    body:{task:'T1', claim_id:'claim2', checkpoint_id:'cp2', successor:'agent:beta', reason:'смена'}}]);
  assert.ok(f.notices.includes('reload'));
});
test('owner can persist and release own checkpoint, remote view only displays', async () => {
  const f = fake();
  const view = f.window.BBClaims.render({...f.opts, claim:{...a, holder:'owner'}});
  f.button(view,'Записать, на чём остановились').attrs.on.click();
  const [summary, next, revision] = [...f.walk(view)].filter(n => n.tag === 'input' || n.tag === 'textarea');
  summary.value='saved'; next.value='run test'; revision.value='head1';
  await f.button(view,'Сохранить запись').listeners.click();
  assert.equal(f.calls[0].body.previous_checkpoint_id, 'cp2');
  const remote = fake({remote:true});
  const readOnly = remote.window.BBClaims.render({...remote.opts, claim:a});
  assert.equal(remote.button(readOnly,'Передать другому'), undefined);
});
test('inherited checkpoint is visible but is not mistaken for a fresh checkpoint', () => {
  const f = fake();
  const view = f.window.BBClaims.render({...f.opts, claim:{...a, checkpoint:null, resume_from:cp}});
  assert.equal(f.button(view,'Передать другому'), undefined);
  assert.ok([...f.walk(view)].some(n=>n.childNodes.some(c=>/^На чём остановился прежний исполнитель/.test(c))));
});


test('recovery requires explicit confirmation and exact displayed version', async () => {
  const f = fake();
  const view = f.window.BBClaims.render({...f.opts, claim:{status:'conflict', version:'v3', holder:'agent:alpha',
    conflicting_actors:['agent:alpha','agent:beta']}});
  f.button(view,'Решить, кто делает').attrs.on.click();
  const controls = [...f.walk(view)].filter(n=>n.tag === 'input' || n.tag === 'textarea');
  const [successor, reason, checkbox] = controls;
  successor.value='beta'; reason.value='checked';
  const confirm = f.button(view,'Записать решение');
  await confirm.listeners.click();
  assert.equal(f.calls.length, 0);
  checkbox.checked = true;
  await confirm.listeners.click();
  assert.deepEqual(f.calls, [{url:'/api/connected/p%2Fone/task-recover',
    body:{task:'T1', expected_version:'v3', reason:'checked', successor:'agent:beta', confirm_stopped:true}}]);
});


test('damaged-journal view never offers claim transitions', () => {
  const f = fake();
  const view = f.window.BBClaims.render({...f.opts, claim:a, allowActions:false});
  assert.equal(f.button(view,'Передать другому'), undefined);
  assert.equal(f.button(view,'Решить, кто делает'), undefined);
});


test('the page with its own release button gets no second one, and an agent at work needs no panel', () => {
  const f = fake();
  const works = {status:'active', holder:'agent:alpha', claim_id:'c1', version:'v1', checkpoint:null};
  assert.equal(f.window.BBClaims.render({...f.opts, claim:works, canFree:true}), null);
  assert.ok(f.button(f.window.BBClaims.render({...f.opts, claim:works}), 'Решить, кто делает'));
  const own = f.window.BBClaims.render({...f.opts, claim:{...a, holder:'owner'}, canFree:true});
  assert.equal(f.button(own, 'Не делаю'), undefined);
  assert.ok(f.button(f.window.BBClaims.render({...f.opts, claim:{...a, holder:'owner'}}), 'Не делаю'));
});

test('the owner names himself in his own words', async () => {
  const f = fake();
  const view = f.window.BBClaims.render({...f.opts, claim:a});
  f.button(view, 'Передать другому').attrs.on.click();
  const [name, reason] = [...f.walk(view)].filter(n => n.tag === 'input' || n.tag === 'textarea');
  name.value = 'я'; reason.value = 'сам доделаю';
  await f.button(view, 'Передать').listeners.click();
  assert.equal(f.calls[0].body.successor, 'owner');
});

test('a finished or free task without a note shows nothing', () => {
  const f = fake();
  for (const status of ['free', 'accepted', 'cancelled', 'awaiting_review'])
    assert.equal(f.window.BBClaims.render({...f.opts, claim:{status, holder:null, checkpoint:null, resume_from:null}}), null);
});
test('two who took one task: from outside the owner is told where it is decided', () => {
  const claim = {status:'conflict', version:'e1', conflicting_actors:['agent:alpha','agent:beta']};
  const said = f => [...f.walk(f.window.BBClaims.render({...f.opts, claim}))].flatMap(n => n.childNodes).filter(c => typeof c === 'string').join(' ');
  const here = fake(), away = fake({remote:true});
  assert.ok(here.button(here.window.BBClaims.render({...here.opts, claim}), 'Решить, кто делает'));
  assert.ok(!/только на компьютере/.test(said(here)));
  assert.ok(!away.button(away.window.BBClaims.render({...away.opts, claim}), 'Решить, кто делает'));
  assert.match(said(away), /только на компьютере, где работает Студия/);
});
