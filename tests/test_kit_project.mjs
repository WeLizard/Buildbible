// The project as the pages of the tools see it (web/kit): what a job is given for a file, without a browser.
import assert from 'node:assert/strict';
import test from 'node:test';

import { projectOf } from '../src/buildbible/web/kit/kit.mjs';

const SHA = 'a'.repeat(64);
/** A Studio that answers from a table and remembers what it was asked. */
function studio(t, answers) {
  const asked = [], real = globalThis.fetch;
  t.after(() => { globalThis.fetch = real; });
  globalThis.fetch = async (url, options = {}) => {
    const what = `${options.method || 'GET'} ${String(url).split('?')[0].replace('/api/connected/p', '')}`;
    asked.push([what, options.body ? JSON.parse(options.body) : null]);
    return new Response(JSON.stringify(answers[what] ?? {}), { status: what in answers ? 200 : 404, headers: { 'Content-Type': 'application/json' } });
  };
  return asked;
}
const job = { id: 'j-1', status: 'preview', outputs: { tile: { file: 'out/tile.png', sha: SHA }, repeat: { file: 'out/repeat.png', sha: 'b'.repeat(64) } } };

test('an unstarted card follows a new job only in its own project', async t => {
  const thing = 'd-' + 'b'.repeat(24);
  const query = new URLSearchParams({ project: 'p', card: thing, resource_kind: 'sound' });
  const calls = studio(t, { 'POST /jobs': job });
  await projectOf('p', query).start({ operation: 'generate' });
  assert.deepEqual(calls.pop(), ['POST /jobs', { operation: 'generate', thing }]);
  assert.equal(projectOf('p2', query).thing, '');
});

test('a file BuildBible keeps already is not copied: its own reference is given', async t => {
  const asked = studio(t, { 'GET /jobs/j-1': job }), project = projectOf('p');
  assert.equal(await project.ref({ root: 'companion', path: `assets/wall/revs/${SHA}/wall.png` }), `wall@${SHA}`);
  assert.equal(await project.ref({ root: 'companion', path: 'jobs/j-1/out/tile.png' }), `job:j-1/tile@${SHA}`);
  assert.deepEqual(asked.map(a => a[0]), ['GET /jobs/j-1']);
});

test('a file of the project is taken into work once', async t => {
  const asked = studio(t, { 'GET /workbench': { assets: [] }, 'POST /assets': { asset: 'wall', sha: SHA } }), source = { root: 'product', path: 'art/wall.png' };
  assert.equal(await projectOf('p').ref(source), `wall@${SHA}`);
  assert.equal(await projectOf('p').ref(source), `wall@${SHA}`);
  assert.deepEqual(asked.filter(a => a[0].startsWith('POST')), [['POST /assets', { asset: 'wall', source: 'product', path: 'art/wall.png', reuse: true }]]);
});

test('a window that takes only files in work gets one: a result of a job stays, a file of a card is taken', async t => {
  const asked = studio(t, { 'GET /workbench': { assets: [{ asset: 'plitka' }] }, 'GET /jobs/j-1': job, 'POST /jobs/j-1/keep': {}, 'POST /assets': { asset: 'colour', sha: SHA } }), project = projectOf('p');
  assert.equal(await project.asset({ title: 'мой', ref: `wall@${SHA}` }), 'wall');
  const kept = await project.asset({ title: 'Плитка', root: 'companion', path: 'jobs/j-1/out/tile.png' });
  assert.notEqual(kept, 'plitka', 'a name that is taken is not used again');
  assert.deepEqual(asked.at(-1), ['POST /jobs/j-1/keep', { output: 'tile', asset: kept }]);
  assert.equal(await project.asset({ title: 'Цвет', root: 'companion', path: 'packages/t-1/v1/colour.png', ref: 'pack:t-1@1/colour.png' }), 'colour');
});

test('one project card keeps the accepted reference and the job context, even with identical names', async t => {
  const thing = 't-1100bbcc', resourceId = 'r-' + 'c'.repeat(32), path = `companion:packages/${thing}/v2/a.wav`, ref = `pack:${thing}@2/a.wav`;
  const query = new URLSearchParams({ project: 'p', card: thing, resource_kind: 'sound', resource_id: resourceId, open: path, role: 'sound', sha256: SHA });
  const file = { path, role: 'sound', sha256: SHA, ref, file: 'a.wav', kind: 'audio' };
  const data = { thing, resource_id: resourceId, current: 2, template: { kind: 'sound', inputs: { editor: ['sound'] } },
    versions: [{ state: 'acc', version: 2, kept: true, files: [file] }] };
  const asked = studio(t, { [`GET /conveyor/things/${thing}/packages`]: data, 'POST /jobs': job });
  const project = projectOf('p', query);
  assert.equal(project.resourceId, resourceId);
  assert.equal(project.scope, 'p:' + thing);
  assert.equal(projectOf('p2', query).thing, '');
  assert.equal(await project.ref(await project.resourceInput('editor')), ref);
  assert.equal(asked.length, 1);
  const legacyQuery = new URLSearchParams(query);
  legacyQuery.delete('resource_id');
  assert.equal(await projectOf('p', legacyQuery).resourceInput('editor').then(input => input.ref), ref);
  const same = { type: 'resource', thing }, other = { ...same, thing: 't-eeeeeeee' };
  assert.deepEqual(project.jobs([{ id: 1 }, { id: 2, origin: { thing } },
    { id: 3, resource_bindings: { tile: same } }, { id: 4, resource_bindings: { tile: same, b: other } },
    { id: 5, origin: { thing: other.thing }, resource_bindings: { tile: same } },
    { id: 6, binding: same }, { id: 7, origin: { thing: other.thing }, binding: same },
    { id: 8, binding: other }, { id: 9, binding: { type: 'movement', thing } }
  ]).map(j => j.id), [2, 3, 6, 7]);
  await project.start({ operation: 'edit' });
  assert.deepEqual(asked.pop(), ['POST /jobs', { operation: 'edit', thing, resource_id: resourceId }]);
  assert.equal(projectOf('p2', query).resourceId, '');
  assert.deepEqual(project.jobs([
    { id: 1, origin: { thing: 'd-' + 'e'.repeat(24), resource_id: resourceId } },
    { id: 2, origin: { thing, resource_id: 'r-' + 'd'.repeat(32) } }
  ]).map(j => j.id), [1]);
  await assert.rejects(project.resourceInput('another'), /карточке/);
  data.resource_id = 'r-' + 'd'.repeat(32);
  await assert.rejects(project.resourceInput('editor'), /Идентификатор ресурса не совпал/);
  data.resource_id = resourceId;
  for (const [obj, key, wrong] of [[data, 'current', 3], [data, 'missing', true], [data, 'temporary', true],
    [data.versions[0], 'state', 'cur'], [file, 'temporary', true], [file, 'sha256', 'd'.repeat(64)], [file, 'role', 'video']]) {
    const saved = obj[key]; obj[key] = wrong;
    await assert.rejects(project.resourceInput('editor'), /карточке/);
    obj[key] = saved;
  }
});
