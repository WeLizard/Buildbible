import test from 'node:test';
import assert from 'node:assert/strict';
import { characterLink, linkOf, movementCharacter, reviewOptions } from '../src/buildbible/extensions/motion_studio/ui/bench/character-resources.mjs';
import { characterFor } from '../src/buildbible/extensions/motion_studio/ui/bench/moves.mjs';
import { rigCatalog } from '../src/buildbible/extensions/motion_studio/ui/bench/rig-models.mjs';

const file = (version, role = 'rig') => ({ path: 'companion:packages/t-a/v' + version + '/actor.glb',
  version, role, sha: String(version).repeat(64), file: 'actor.glb' });
const hero = { thing: 't-a', kind: 'character', name: 'Actor', roles: { rig: { approved: [file(1)], waiting: [file(2)] } } };
const group = { title: 'Actor', track: 'actor', thing: 't-a', names: ['actor'] };
const data = { groups: [group], movements: [{ ...group, code: 'actor01', steps: [] }] };
const named = { name: 'actor.glb', source: 'product', path: 'characters/actor/actor.glb' };
const index = { resources: [hero], models: [named, ...[1, 2].map(n => ({ source: 'companion',
  path: file(n).path.slice(10), pack: { ...file(n), state: n === 1 ? 'approved' : 'waiting', thing_kind: 'character', name: 'Actor' } }))] };

test('same card and role in the bench and relay, no selection of a newer preview', () => {
  const cat = rigCatalog(index.models, data, null, index);
  assert.deepEqual(cat.main.map(i => i.files.map(f => f.key)), [[file(1).path]]);
  assert.equal(cat.links.get(file(2).path).card.thing, 't-a');
  assert.equal(cat.others.length, 0);
  assert.deepEqual(movementCharacter(index, data, group, characterFor), { root: 'companion',
    path: file(1).path.slice(10), expectedSha: file(1).sha });
  assert.deepEqual(reviewOptions(index, data, { resource: { thing: hero.thing } }, [{ sha256: file(1).sha }]).map(f => f.path), [file(2).path]);
  assert.deepEqual(reviewOptions(index, data, { resource: { thing: 'other' } }, []), []);
});

test('owner pin, separate projects and changed packages do not silently swap a rig', () => {
  const manual = { ...data, ways: { actor: { character: 'product:' + named.path, character_sha256: file(3).sha } } };
  assert.equal(movementCharacter(index, manual, group, characterFor).expectedSha, file(3).sha);
  assert.equal(movementCharacter({ ...index, resources: [] }, data, group, characterFor), null);
  const two = { ...index, resources: [hero, { ...hero, thing: 't-b' }] };
  assert.equal(characterLink(two, data, { title: 'Actor', track: 'old' }).conflict, true);
  assert.equal(characterLink(two, data, group).card.thing, 't-a');
  const next = { ...index, resources: [{ ...hero, roles: { rig: { approved: [file(2)], outdated: [file(1)] } } }] };
  assert.equal(movementCharacter(next, data, group, characterFor).expectedSha, file(2).sha);
  assert.deepEqual(reviewOptions(next, data, { resource: { thing: hero.thing } }, [{ sha256: file(2).sha }]), []);
});

test('empty templates survive without any folder, a candidate alone is never the working model', () => {
  const blank = { resources: [{ ...hero, roles: {} }], models: [] };
  assert.equal(rigCatalog([], data, null, blank).main[0].empty, true);
  const inbox = { resources: [{ ...hero, roles: { rig: { candidate: [file(2)] } } }], models: [index.models[2]] };
  assert.equal(movementCharacter(inbox, data, group, characterFor), null);
  assert.equal(rigCatalog(inbox.models, data, null, inbox).main[0].alternatives[0].key, file(2).path);
  for (const i of [inbox, blank]) {
    assert.equal(movementCharacter({ ...i, models: [named] }, data, group, characterFor), null);
  }
  const old = { ...group, thing: undefined };
  assert.equal(movementCharacter({ ...inbox, models: [named] }, { groups: [old] }, old, characterFor), null);
  const source = { groups: [], ways: { all: { character: 'product:other.glb' } } };
  const detached = linkOf(inbox, source, '', hero.thing);
  assert.equal(detached.effective, '');
  assert.equal(detached.incoming[0].path, file(2).path);
  assert.equal(rigCatalog(inbox.models, source, null, inbox).main[0].alternatives[0].key, file(2).path);
});
