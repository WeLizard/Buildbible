import {test} from 'node:test';
import assert from 'node:assert/strict';
import {checkEmbedded} from './embedded';

test('rejects project, network and blob references before invoking the viewer', () => {
  for (const uri of ['/api/health', 'https://example.invalid/a', 'blob:null/123', '../a', ['data:image/png;base64,']]) {
    for (const key of ['images', 'buffers'])
      assert.throws(() => checkEmbedded(new TextEncoder().encode(JSON.stringify({[key]: [{uri}]})).buffer), /Внешние/);
  }
  checkEmbedded(new TextEncoder().encode('{"images":[{"bufferView":1}]}').buffer);
});
