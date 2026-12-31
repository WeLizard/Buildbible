// Files the page writes by itself: a PNG that keeps all four channels as they are (a canvas spoils the colour under a clear
// alpha) and a ZIP, so that a person takes one file and not seven. No DOM: tests read them back.

/** Which way the pictures of a model lie: in glTF (and VRM) the first row is v = 0, in FBX and the others it is v = 1. */
export const topDown = name => /\.(glb|gltf|vrm)$/i.test(name);

const TABLE = Uint32Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
export function crc32(...parts) {
  let c = 0xffffffff;
  for (const p of parts) for (let i = 0; i < p.length; i += 1) c = TABLE[(c ^ p[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
const text = s => new TextEncoder().encode(s);
const packed = async (bytes, way) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new CompressionStream(way))).arrayBuffer());

/** `rows`: width × height × channels bytes, the first row is the top one; channels: 3 or 4. */
export async function png(rows, width, height, channels) {
  const line = width * channels, raw = new Uint8Array((line + 1) * height);
  for (let y = 0; y < height; y += 1) {  // «Up»: what does not change from row to row costs nothing
    raw[y * (line + 1)] = y ? 2 : 0;
    for (let x = 0; x < line; x += 1) raw[y * (line + 1) + 1 + x] = rows[y * line + x] - (y ? rows[(y - 1) * line + x] : 0);
  }
  const chunk = (kind, body) => { const out = new Uint8Array(12 + body.length), v = new DataView(out.buffer), name = text(kind); v.setUint32(0, body.length); out.set(name, 4); out.set(body, 8); v.setUint32(8 + body.length, crc32(name, body)); return out; };
  const head = new Uint8Array(13), v = new DataView(head.buffer);
  v.setUint32(0, width); v.setUint32(4, height); head.set([8, channels === 4 ? 6 : 2, 0, 0, 0], 8);
  return new Uint8Array(await new Blob([Uint8Array.of(137, 80, 78, 71, 13, 10, 26, 10), chunk('IHDR', head), chunk('IDAT', await packed(raw, 'deflate')), chunk('IEND', new Uint8Array(0))]).arrayBuffer());
}

/** `list`: [{ name, body: bytes or a string }]. */
export async function zip(list) {
  const parts = [], index = [];
  let at = 0;
  for (const { name, body } of list) {
    const bytes = typeof body === 'string' ? text(body) : body, small = await packed(bytes, 'deflate-raw'), title = text(name), common = new Uint8Array(26), v = new DataView(common.buffer);
    // version, names in UTF-8, deflate, no date, sums
    v.setUint16(0, 20, true); v.setUint16(2, 0x0800, true); v.setUint16(4, 8, true); v.setUint16(8, 0x21, true); v.setUint32(10, crc32(bytes), true); v.setUint32(14, small.length, true); v.setUint32(18, bytes.length, true); v.setUint16(22, title.length, true);
    const place = new Uint8Array(16); new DataView(place.buffer).setUint32(12, at, true);
    index.push(Uint8Array.of(0x50, 0x4b, 1, 2, 20, 0), common, place.subarray(2), title);
    parts.push(Uint8Array.of(0x50, 0x4b, 3, 4), common, title, small);
    at += 30 + title.length + small.length;
  }
  const size = index.reduce((s, p) => s + p.length, 0), end = new Uint8Array(22), v = new DataView(end.buffer);
  v.setUint32(0, 0x06054b50, true); v.setUint16(8, list.length, true); v.setUint16(10, list.length, true); v.setUint32(12, size, true); v.setUint32(16, at, true);
  return new Uint8Array(await new Blob([...parts, ...index, end]).arrayBuffer());
}
