import test from 'node:test';
import assert from 'node:assert/strict';
import { blankPlan, readPlan, importLibrary, addActions, saveAction, makePlanStore } from '../src/buildbible/extensions/motion_studio/ui/action-plan.mjs';

const sha = 'a'.repeat(64);
const fixture = { sections: [{ id: 'core', short: 'Core', nodes: [
  { id: 'idle', name: 'Idle', next: ['take'], subnodes: [{ id: 'idle2', name: 'Second idle', next: ['idle', 'take'] }] },
  { id: 'take', name: 'Take', next: ['hold'], crossNext: ['idle2'] },
  { id: 'hold', name: 'Hold' },
] }] };

test('only selected nested library actions and edges are added without mutating their source', () => {
  const before = JSON.stringify(fixture);
  const library = importLibrary(fixture, { id: 'pilot', sha });
  const result = addActions(blankPlan(), library, ['idle2', 'take']);
  assert.deepEqual(result.actions.map(a => a.source.node), ['idle2', 'take']);
  assert.deepEqual(result.edges, [{ from: result.actions[0].id, to: result.actions[1].id }, { from: result.actions[1].id, to: result.actions[0].id }]);
  assert.equal(result.actions[0].source.sha, sha);
  assert.equal(result.actions[0].binding, null);
  assert.equal(JSON.stringify(fixture), before);
  assert.deepEqual(addActions(result, library, ['take']), result);
});

test('plan supports explicit poses, branches, channel and slot with no controller', () => {
  const initial = addActions(blankPlan(), importLibrary(fixture, { id: 'library', sha }), ['take']);
  const edited = saveAction(initial, initial.actions[0].id, {
    title: 'Pick up', start: 'Stand', keys: ['Reach', 'Contact'], exits: ['Hold', 'Cancel'],
    refs: ['right 3/4', 'hand top'], channels: ['body','hands','face','object'], slot: 'pickup-slot',
  });
  assert.deepEqual(readPlan(JSON.parse(JSON.stringify(edited))), edited);
  assert.equal(edited.actions[0].binding, null);
  assert.equal(initial.actions[0].start, '');
});

test('invalid inputs do not silently become empty or copy unselected siblings', () => {
  assert.throws(() => readPlan({ schema: 'unknown', actions: [] }));
  assert.throws(() => importLibrary({ sections: [fixture.sections[0], fixture.sections[0]] }, { id: 'library', sha }));
  assert.throws(() => addActions(blankPlan(), importLibrary(fixture, { id: 'library', sha }), ['absent']));
});

test('existing owner asset CAS uses revision held by draft: conflict is not retried', async () => {
  const requests = [];
  const store = makePlanStore('test-proj', async (url, opts) => {
    requests.push({url, opts});
    if (url.endsWith('/workbench')) return { assets: [{ asset: 'motion-action-plan', file: 'path', sha, generation: 7 }] };
    if (url === '/file/path') return blankPlan();
    throw Object.assign(new Error('conflict'), {status:409});
  }, (_, path) => '/file/' + path);
  const loaded = await store.load();
  assert.equal(loaded.base.sha, sha);
  await assert.rejects(() => store.save(loaded.plan, loaded.base), /conflict/);
  assert.equal(requests.filter(r => r.url.endsWith('/assets/upload')).length, 1);
  const body = JSON.parse(requests.at(-1).opts.body);
  assert.equal(body.expected, sha);
  assert.equal(body.generation, 7);
  assert.equal(JSON.parse(Buffer.from(body.data_base64, 'base64')).schema, 'motion-action-plan/v1');
});
