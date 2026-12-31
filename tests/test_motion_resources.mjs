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

test('a copy given to movements goes on with its model, a version fixed by its content stays and tells of the newer one', () => {
  const at = sha => 'assets/fox/revs/' + sha + '/actor.glb', plain = { groups: [{ title: 'Actor', track: 'actor' }], movements: [] };
  const copy = sha => ({ source: 'companion', path: at(sha), name: 'actor.glb' }), given = way => ({ ...plain, ways: { actor: { character: 'companion:' + at('aaa'), ...way } } });
  const [move] = plain.groups, none = { resources: [] }, who = (i, d) => movementCharacter(i, d, move, characterFor), shown = (i, d) => rigCatalog(i.models, d, null, i).main.map(x => x.files.map(f => f.key));
  const same = { ...none, models: [copy('aaa')], assets: [{ asset: 'fox', file: at('aaa') }] };
  const old = { ...none, models: [named], assets: [{ asset: 'fox', file: at('aaa'), behind: { source: 'product', path: named.path } }] };
  const renewed = { ...none, models: [named, copy('bbb')], assets: [{ asset: 'fox', file: at('bbb') }] };
  assert.deepEqual(who(same, given()), { root: 'companion', path: at('aaa') });
  assert.deepEqual(who(old, given()), { root: 'product', path: named.path });
  assert.deepEqual(who(renewed, given()), { root: 'companion', path: at('bbb') });
  assert.deepEqual([same, old, renewed].map(i => shown(i, given())), [[['companion:' + at('aaa')]], [['product:' + named.path]], [['companion:' + at('bbb')]]]);
  const fixed = given({ character_sha256: 'a'.repeat(64) });
  assert.deepEqual(who(same, fixed), { root: 'companion', path: at('aaa'), expectedSha: 'a'.repeat(64) });
  assert.deepEqual(who(renewed, fixed), { root: 'companion', path: at('aaa'), expectedSha: 'a'.repeat(64), newer: 'companion:' + at('bbb') });
  assert.deepEqual(shown(renewed, fixed), [['companion:' + at('aaa'), 'companion:' + at('bbb')]], 'both stand there to choose from');
  const back = { ...renewed, assets: [{ ...renewed.assets[0], log: [{ action: 'import' }, { action: 'undo' }, { action: 'binned' }] }] };
  assert.equal(who(back, fixed).newer, undefined, 'the copy was put back: what it stands on now is not newer');
  assert.deepEqual(who(back, given()), { root: 'companion', path: at('bbb') });
  assert.equal(linkOf(renewed, fixed, 'companion:' + at('bbb')).track, 'actor');
  const review = { ...none, models: [], assets: [{ asset: 'review-1', file: 'assets/review-1/revs/bbb/actor.glb' }] }, candidate = 'assets/review-1/revs/aaa/actor.glb';
  assert.equal(who(review, given({ character: 'companion:' + candidate })).path, candidate, 'a model under review is not taken by itself');
});

test('without a choice in a card a movement is put on the very model the stand of the rig offers', () => {
  const cast = { groups: [{ title: 'Лис', track: 'f' }], movements: [{ track: 'f', names: ['heroes', 'fox'], steps: [] }] }, [move] = cast.movements;
  const at = (path, size, modified) => ({ source: 'product', path, name: path.split('/').pop(), size, modified });
  const own = at('art/heroes/fox/models/fox.glb', 900, 5), copies = [at('art/heroes/fox/models/fox.fbx', 300, 4), at('Game/Assets/Heroes/fox.fbx', 300, 6)];
  const who = models => movementCharacter({ models }, cast, move, characterFor)?.path, stand = models => rigCatalog(models, cast, null).main.flatMap(x => x.files.map(f => f.path));
  const shelf = [...copies, at('effects/references/fox.glb', 500, 9), at('scraps/fox.glb', 500, 9), own];
  assert.equal(who(shelf), own.path, 'the copy in the engine and a picture of him elsewhere are not a second character');
  assert.deepEqual(stand(shelf), [own.path]);
  assert.equal(who(copies), copies[1].path, 'the same file kept twice is one model');
  assert.equal(who([copies[0], { ...copies[1], size: 301 }]), undefined, 'two different ones are for a person to choose from');
  const saved = at('art/heroes/fox/fox.glb', 900, 8), older = at('Game/Assets/Heroes/fox.glb', 900, 5);
  assert.equal(who([older, saved]), saved.path, 'a model saved anew may keep its size: of two alike the newest goes');
  assert.equal(who([at('ui/icons/fox.glb', 90, 9), ...copies]), copies[1].path, 'a file in the folder of characters comes before any other, whatever its format');
  const two = [own, at('art/heroes/fox/second/fox.glb', 800, 7)];
  assert.equal(who(two), undefined);
  assert.equal(stand(two).length, 2);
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
