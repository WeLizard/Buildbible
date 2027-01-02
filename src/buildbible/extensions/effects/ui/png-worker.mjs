// A picture becomes PNG away from the page: several of these work at once, and the page goes on drawing. {id, width, height, points, over} → {id, text}:
// ``points`` — RGBA, ``over`` — its first line is the lowest one; ``text`` — the file in base64, as the Studio takes it. The buffer comes back to be used again.
import { crc32 } from '/static/kit/zip.mjs';

const part = (name, data) => {
  const out = new Uint8Array(12 + data.length), view = new DataView(out.buffer);
  view.setUint32(0, data.length); out.set([...name].map(c => c.charCodeAt(0)), 4); out.set(data, 8);
  view.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)));
  return out;
};
export async function png(width, height, points, over = false) {
  const row = width * 4, lines = new Uint8Array((row + 1) * height);
  for (let y = 0; y < height; y += 1) {
    // every line is kept as its difference from the one above: empty places and soft colours take almost nothing
    const from = (over ? height - 1 - y : y) * row, up = over ? from + row : from - row, to = y * (row + 1);
    lines[to] = 2;
    if (!y) lines.set(points.subarray(from, from + row), to + 1);
    else for (let x = 0; x < row; x += 1) lines[to + 1 + x] = points[from + x] - points[up + x];
  }
  const packed = new Uint8Array(await new Response(new Blob([lines]).stream().pipeThrough(new CompressionStream('deflate'))).arrayBuffer());
  const head = new Uint8Array(13), view = new DataView(head.buffer); view.setUint32(0, width); view.setUint32(4, height); head[8] = 8; head[9] = 6;
  return new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), part('IHDR', head), part('IDAT', packed), part('IEND', new Uint8Array(0))], { type: 'image/png' });
}

if (typeof FileReaderSync !== 'undefined') onmessage = async ({ data: { id, width, height, points, over } }) => {
  try {
    const said = new FileReaderSync().readAsDataURL(await png(width, height, points, over));
    postMessage({ id, text: said.slice(said.indexOf(',') + 1), points }, [points.buffer]);
  } catch (e) { postMessage({ id, error: e.message }); }
};
