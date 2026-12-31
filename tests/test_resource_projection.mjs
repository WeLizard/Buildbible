import assert from 'node:assert/strict';
import { createHash, webcrypto } from 'node:crypto';
import test from 'node:test';
import { checkedResourceBytes, readProjectionResource } from '../src/buildbible/web/kit/resource-input.mjs';

const bytes = new TextEncoder().encode('single accepted GLB payload').buffer;
const sha = createHash('sha256').update(Buffer.from(bytes)).digest('hex');
const entry = (overrides = {}) => ({
  root: 'companion', path: 'packages/t-abcdef01/v3/prop.glb', title: 'prop.glb',
  sha, ref: 't-abcdef01@3/prop.glb', url: '/api/connected/p-demo/file?root=companion&path=packages%2Fprop.glb',
  ...overrides,
});

test('textures, sound and effects use the verified response even when the path stays the same', async () => {
  const options = { subtle: webcrypto.subtle, fetcher: async () => ({
    ok: true, arrayBuffer: async () => bytes, headers: new Headers({ 'Content-Type': 'image/png' }),
  }) };
  const actual = await checkedResourceBytes(entry(), options);
  assert.equal(actual.buffer, bytes);
  assert.equal(actual.type, 'image/png');
  await assert.rejects(checkedResourceBytes(entry({ sha: '0'.repeat(64) }), options), /измениться/);
});

test('reads only the exact GLB returned by the card resource validator', async () => {
  let named = '';
  const got = await readProjectionResource({ async resourceInput(tool) { named = tool; return entry(); } }, {
    fetcher: async (url, options) => {
      assert.equal(url, entry().url);
      assert.deepEqual(options, { cache: 'no-store' });
      return { ok: true, arrayBuffer: async () => bytes };
    },
    subtle: webcrypto.subtle,
  });
  assert.equal(named, 'projection');
  assert.equal(got.name, 'prop.glb');
  assert.equal(got.path, 'packages/t-abcdef01/v3/prop.glb');
  assert.equal(got.sha, sha);
  assert.deepEqual(new Uint8Array(got.buffer), new Uint8Array(bytes));
});

test('keeps the normal empty workspace when no accepted resource is supplied', async () => {
  let fetched = false;
  const got = await readProjectionResource({ async resourceInput() { return null; } }, {
    fetcher: async () => { fetched = true; }, subtle: webcrypto.subtle,
  });
  assert.equal(got, null);
  assert.equal(fetched, false);
});

test('rejects non-GLB or paths outside the companion packages before fetching', async () => {
  for (const resource of [entry({ path: '../secret.glb' }), entry({ path: 'product/prop.glb' }), entry({ path: 'packages/t-abcdef01/v3/prop.gltf' })]) {
    let fetched = false;
    await assert.rejects(() => readProjectionResource({ async resourceInput() { return resource; } }, {
      fetcher: async () => { fetched = true; return { ok: true, arrayBuffer: async () => bytes }; },
      subtle: webcrypto.subtle,
    }), /GLB/);
    assert.equal(fetched, false);
  }
});

test('rejects a changed file digest and an unavailable file', async () => {
  await assert.rejects(() => readProjectionResource({ async resourceInput() { return entry({ sha: '0'.repeat(64) }); } }, {
    fetcher: async () => ({ ok: true, arrayBuffer: async () => bytes }), subtle: webcrypto.subtle,
  }), /измениться/);
  await assert.rejects(() => readProjectionResource({ async resourceInput() { return entry(); } }, {
    fetcher: async () => ({ ok: false, status: 404 }), subtle: webcrypto.subtle,
  }), /не прочитался/);
});


test('loads a card-bound source GLB without implying acceptance', async () => {
  const source = entry({ root: 'product', path: 'props/source.glb', title: 'source.glb', state: 'source',
    role: 'mesh', ref: `card:t-abcdef01/${sha}/0123456789abcdef`, url: '/api/connected/p-demo/file?root=product&path=props%2Fsource.glb' });
  const got = await readProjectionResource({ async resourceInput(tool) { assert.equal(tool, 'projection'); return source; } }, {
    fetcher: async () => ({ ok: true, arrayBuffer: async () => bytes }), subtle: webcrypto.subtle,
  });
  assert.equal(got.root, 'product');
  assert.equal(got.path, 'props/source.glb');
  assert.equal(got.ref, `card:t-abcdef01/${sha}/0123456789abcdef`);
  assert.equal(got.role, 'mesh');
});

test('refuses product paths without source state or a valid dossier card reference', async () => {
  for (const resource of [
    entry({ root: 'product', path: 'props/source.glb', title: 'source.glb', state: 'source', ref: `card:t-abcdef01/${'0'.repeat(64)}/0123456789abcdef` }),
    entry({ root: 'product', path: 'props/../source.glb', title: 'source.glb', state: 'source', ref: `card:t-abcdef01/${sha}/0123456789abcdef` }),
    entry({ root: 'product', path: '../source.glb', title: 'source.glb', state: 'source', ref: `card:t-abcdef01/${sha}/0123456789abcdef` }),
    entry({ root: 'product', path: 'props/source.glb', title: 'source.glb', state: 'accepted', ref: `card:t-abcdef01/${sha}/0123456789abcdef` }),
    entry({ root: 'product', path: 'props/source.glb', title: 'source.glb', state: 'source', ref: 'card:invalid' }),
  ]) {
    let fetched = false;
    await assert.rejects(() => readProjectionResource({ async resourceInput() { return resource; } }, {
      fetcher: async () => { fetched = true; return { ok: true, arrayBuffer: async () => bytes }; }, subtle: webcrypto.subtle,
    }), /GLB/);
    assert.equal(fetched, false);
  }
});
