import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { buildCompressedZipArchive, buildZipArchive, crc32, encodeBMP, encodeTGA } from './exporters';
import {
  canRedo,
  canUndo,
  createHistory,
  pushHistory,
  redoHistory,
  undoHistory,
} from './history';

describe('Undo/Redo History & Binary Graphics Exporters', () => {
  it('supports undo, redo, branch truncation, and maxDepth enforcement', () => {
    let h = createHistory('v0', 3);
    assert.equal(canUndo(h), false);
    assert.equal(canRedo(h), false);

    h = pushHistory(h, 'v1');
    h = pushHistory(h, 'v2');
    h = pushHistory(h, 'v3');
    h = pushHistory(h, 'v4');
    assert.equal(h.present, 'v4');
    assert.equal(h.past.length, 3, 'Expected maxDepth=3 to trim oldest entry');
    assert.deepEqual(h.past, ['v1', 'v2', 'v3']);

    h = undoHistory(h);
    assert.equal(h.present, 'v3');
    assert.equal(canRedo(h), true);

    h = undoHistory(h);
    assert.equal(h.present, 'v2');

    h = redoHistory(h);
    assert.equal(h.present, 'v3');

    // Pushing after undo discards redo branch
    h = pushHistory(h, 'v3-branch');
    assert.equal(canRedo(h), false);
    assert.equal(h.present, 'v3-branch');
  });

  it('encodes authentic 32-bit BGRA TGA binary headers and pixels', () => {
    const rgba = new Uint8ClampedArray([
      255, 10, 20, 255, // pixel 0: R=255, G=10, B=20, A=255
      0, 128, 64, 200,  // pixel 1
      10, 20, 30, 255,  // pixel 2
      90, 80, 70, 128,  // pixel 3
    ]);
    const tga = encodeTGA(rgba, 2, 2);
    assert.equal(tga.length, 18 + 16);
    assert.equal(tga[2], 2);     // Uncompressed true-color
    assert.equal(tga[12], 2);    // Width = 2
    assert.equal(tga[14], 2);    // Height = 2
    assert.equal(tga[16], 32);   // 32bpp
    assert.equal(tga[17], 0x28); // Top-left origin + 8 alpha bits
    // Verify BGRA ordering for pixel 0
    assert.equal(tga[18], 20);   // B
    assert.equal(tga[19], 10);   // G
    assert.equal(tga[20], 255);  // R
    assert.equal(tga[21], 255);  // A
  });

  it('encodes compliant 24-bit Windows BMP with row alignment and bottom-up rows', () => {
    const rgba = new Uint8ClampedArray([
      200, 100, 50, 255, // top-left (y=0, x=0)
      10, 20, 30, 255,   // top-right (y=0, x=1)
      40, 50, 60, 255,   // bottom-left (y=1, x=0)
      70, 80, 90, 255,   // bottom-right (y=1, x=1)
    ]);
    const bmp = encodeBMP(rgba, 2, 2);
    // 2px * 3 bytes = 6 -> padded to 8 bytes per row * 2 rows = 16 bytes + 54 header = 70
    assert.equal(bmp.length, 70);
    assert.equal(bmp[0], 0x42); // 'B'
    assert.equal(bmp[1], 0x4d); // 'M'
    const dv = new DataView(bmp.buffer);
    assert.equal(dv.getUint32(2, true), 70);
    assert.equal(dv.getInt32(18, true), 2);
    assert.equal(dv.getInt32(22, true), 2);
    // First stored row in BMP is bottom row (y=1): pixel (40,50,60) -> BGR (60,50,40)
    assert.equal(bmp[54], 60);
    assert.equal(bmp[55], 50);
    assert.equal(bmp[56], 40);
  });

  it('builds a valid PKZIP archive with IEEE CRC32 checksums and EOCD record', () => {
    const hello = new TextEncoder().encode('PBR Forge Studio Test');
    assert.equal(crc32(new TextEncoder().encode('123456789')), 0xcbf43926);

    const zip = buildZipArchive([
      { name: 'manifest.json', data: hello },
      { name: 'normal.tga', data: encodeTGA(new Uint8ClampedArray([128, 128, 255, 255]), 1, 1) },
    ]);
    const dv = new DataView(zip.buffer);
    // Local file header signature PK\x03\x04
    assert.equal(dv.getUint32(0, true), 0x04034b50);
    // EOCD signature PK\x05\x06 at end - 22
    const eocdOffset = zip.length - 22;
    assert.equal(dv.getUint32(eocdOffset, true), 0x06054b50);
    assert.equal(dv.getUint16(eocdOffset + 8, true), 2);
    assert.equal(dv.getUint16(eocdOffset + 10, true), 2);
    // Non-zero DOS date written into Local File Header (offset 12)
    assert.ok(dv.getUint16(12, true) > 0, 'Expected real DOS date in ZIP header');
  });

  it('compresses compressible PBR payloads via DEFLATE (method 8) in buildCompressedZipArchive', async () => {
    const repeated = new TextEncoder().encode('{"pbr":"forge","channel":"albedo"}\n'.repeat(200));
    const storeZip = buildZipArchive([{ name: 'manifest.json', data: repeated }]);
    const compressedZip = await buildCompressedZipArchive([{ name: 'manifest.json', data: repeated }]);

    const dv = new DataView(compressedZip.buffer, compressedZip.byteOffset, compressedZip.byteLength);
    assert.equal(dv.getUint32(0, true), 0x04034b50); // PK\x03\x04
    assert.equal(dv.getUint16(8, true), 8, 'Expected DEFLATE compression method 8');
    assert.ok(
      compressedZip.length < storeZip.length * 0.25,
      `Expected DEFLATE ZIP (${compressedZip.length}B) to be much smaller than Store ZIP (${storeZip.length}B)`,
    );
    const eocdOffset = compressedZip.length - 22;
    assert.equal(dv.getUint32(eocdOffset, true), 0x06054b50);
  });
});
