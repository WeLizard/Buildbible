// The 3D head (public/models/facecap.glb) comes with its texture in KTX2 (Basis Universal). Decoding KTX2 in
// the browser needs the Basis transcoder, which builds functions from strings (`new Function`) — the
// Studio's policy for tool pages forbids that. So the texture is decoded here once, at build time, and the
// head keeps it as PNG. Idempotent: a head without KTX2 is left as it is.
//   node scripts/head-png.mjs [path/to/facecap.glb]
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { deflateSync } from 'node:zlib';
import { runInThisContext } from 'node:vm';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);

function crc32(bytes) {
  let c, crc = 0xffffffff;
  for (let n = 0; n < bytes.length; n++) {
    c = (crc ^ bytes[n]) & 0xff;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    crc = (crc >>> 8) ^ c;
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function png(width, height, rgba) {
  const raw = Buffer.alloc((width * 4 + 1) * height);
  for (let y = 0; y < height; y++) {
    raw[y * (width * 4 + 1)] = 0; // filter: none
    Buffer.from(rgba.buffer, rgba.byteOffset + y * width * 4, width * 4).copy(raw, y * (width * 4 + 1) + 1);
  }
  const chunk = (type, data) => {
    const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
    const body = Buffer.concat([Buffer.from(type), data]);
    const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(body));
    return Buffer.concat([len, body, crc]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0); header.writeUInt32BE(height, 4);
  header[8] = 8; header[9] = 6; // 8 bit RGBA
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header), chunk('IDAT', deflateSync(raw, { level: 9 })), chunk('IEND', Buffer.alloc(0))]);
}

async function ktx2ToPng(bytes) {
  const libs = join(root, 'node_modules/three/examples/jsm/libs/basis');
  // a classic script (three ships it under a "type": "module" package), so it is run as CommonJS by hand
  const mod = { exports: {} };
  runInThisContext(`(function (module, exports, require, __filename, __dirname) {${readFileSync(join(libs, 'basis_transcoder.js'), 'utf8')}\n})`)(
    mod, mod.exports, require, join(libs, 'basis_transcoder.js'), libs);
  const BASIS = mod.exports;
  const basis = await BASIS({ wasmBinary: readFileSync(join(libs, 'basis_transcoder.wasm')) });
  basis.initializeBasis();
  const file = new basis.KTX2File(new Uint8Array(bytes));
  try {
    if (!file.isValid() || !file.startTranscoding()) throw new Error('KTX2 не читается');
    const info = file.getImageLevelInfo(0, 0, 0);
    const RGBA32 = 13; // basis transcoder_texture_format cTFRGBA32
    const out = new Uint8Array(file.getImageTranscodedSizeInBytes(0, 0, 0, RGBA32));
    if (!file.transcodeImage(out, 0, 0, 0, RGBA32, 0, -1, -1)) throw new Error('KTX2 не распакован');
    return png(info.origWidth, info.origHeight, out);
  } finally {
    file.close(); file.delete();
  }
}

export async function headToPng(path) {
  const glb = readFileSync(path);
  if (glb.readUInt32LE(0) !== 0x46546c67) throw new Error(`${path}: не GLB`);
  const jsonLen = glb.readUInt32LE(12);
  const json = JSON.parse(glb.subarray(20, 20 + jsonLen).toString('utf8'));
  const binStart = 20 + jsonLen + 8;
  const bin = glb.subarray(binStart, binStart + glb.readUInt32LE(20 + jsonLen));
  const ktx = (json.images || []).map((img, i) => [img, i]).filter(([img]) => img.mimeType === 'image/ktx2');
  if (ktx.length === 0) return false;

  // Images become PNG appended to the end of buffer 0; the KTX2 bytes stay unused (no view points at them).
  let tail = Buffer.from(bin);
  for (const [img] of ktx) {
    const view = json.bufferViews[img.bufferView];
    if ((view.buffer ?? 0) !== 0) throw new Error('KTX2 не в первом буфере');
    const start = view.byteOffset || 0;
    const data = await ktx2ToPng(bin.subarray(start, start + view.byteLength));
    const pad = (4 - (tail.length % 4)) % 4;
    tail = Buffer.concat([tail, Buffer.alloc(pad)]);
    json.bufferViews.push({ buffer: 0, byteOffset: tail.length, byteLength: data.length });
    tail = Buffer.concat([tail, data]);
    img.bufferView = json.bufferViews.length - 1;
    img.mimeType = 'image/png';
  }
  for (const tex of json.textures || []) {
    const basisu = tex.extensions && tex.extensions.KHR_texture_basisu;
    if (!basisu) continue;
    tex.source = basisu.source;
    delete tex.extensions.KHR_texture_basisu;
    if (Object.keys(tex.extensions).length === 0) delete tex.extensions;
  }
  for (const key of ['extensionsUsed', 'extensionsRequired']) {
    if (json[key]) json[key] = json[key].filter((e) => e !== 'KHR_texture_basisu');
  }
  const pad4 = (buf, fill) => Buffer.concat([buf, Buffer.alloc((4 - (buf.length % 4)) % 4, fill)]);
  json.buffers[0].byteLength = tail.length;
  const jsonBuf = pad4(Buffer.from(JSON.stringify(json)), 0x20);
  const binBuf = pad4(tail, 0);
  const header = Buffer.alloc(12);
  header.writeUInt32LE(0x46546c67, 0); header.writeUInt32LE(2, 4);
  header.writeUInt32LE(12 + 8 + jsonBuf.length + 8 + binBuf.length, 8);
  const chunkHead = (len, type) => { const b = Buffer.alloc(8); b.writeUInt32LE(len, 0); b.writeUInt32LE(type, 4); return b; };
  writeFileSync(path, Buffer.concat([header, chunkHead(jsonBuf.length, 0x4e4f534a), jsonBuf, chunkHead(binBuf.length, 0x004e4942), binBuf]));
  return true;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const path = process.argv[2] || join(root, 'public/models/facecap.glb');
  if (!existsSync(path)) { console.log(`${path}: нет файла головы, пропускаю`); process.exit(0); }
  console.log((await headToPng(path)) ? `${path}: текстура KTX2 → PNG` : `${path}: KTX2 нет, без изменений`);
}
