// Картинки без потерь: точные байты картинки и запись в PNG. Холст (canvas) хранит цвет умноженным на прозрачность,
// поэтому у полупрозрачных точек он портит цвет, а у прозрачных стирает совсем.
const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
export function crc32(u8) { let c = 0xFFFFFFFF; for (let i = 0; i < u8.length; i++) c = CRC[(c ^ u8[i]) & 255] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
function chunk(type, data) {
  const out = new Uint8Array(12 + data.length), dv = new DataView(out.buffer);
  dv.setUint32(0, data.length); for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
  out.set(data, 8); dv.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length))); return out;
}
async function deflate(u8) {
  const cs = new CompressionStream('deflate'), w = cs.writable.getWriter(); w.write(u8); w.close();
  return new Uint8Array(await new Response(cs.readable).arrayBuffer());
}
async function png(w, h, depth, color, rows) {
  const head = new Uint8Array(13), dv = new DataView(head.buffer); dv.setUint32(0, w); dv.setUint32(4, h); head[8] = depth; head[9] = color;
  return new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', head), chunk('IDAT', await deflate(rows)), chunk('IEND', new Uint8Array(0))], { type: 'image/png' });
}
export function png16(w, h, u16) {      // серый 16 бит, строка 0 = верх
  const row = w * 2 + 1, raw = new Uint8Array(row * h);
  for (let y = 0; y < h; y++) { let o = y * row; raw[o++] = 0; for (let x = 0; x < w; x++) { const v = u16[y * w + x]; raw[o++] = v >> 8; raw[o++] = v & 255; } }
  return png(w, h, 16, 0, raw);
}
export function pngRgba({ data, width: w, height: h }) {      // строки записаны разностью с предыдущей: так они сжимаются лучше
  const row = w * 4, raw = new Uint8Array((row + 1) * h);
  for (let y = 0; y < h; y++) { const o = y * (row + 1) + 1, at = y * row; raw[o - 1] = 2; for (let i = 0; i < row; i++) raw[o + i] = data[at + i] - (y ? data[at - row + i] : 0); }
  return png(w, h, 8, 6, raw);
}
// {data, width, height} → файл. Непрозрачную картинку быстрее и плотнее пишет браузер.
export async function writeImage(image, mime = 'image/png') {
  const { data, width, height } = image, jpeg = mime === 'image/jpeg';
  if (!jpeg) for (let i = 3; i < data.length; i += 4) if (data[i] < 255) return pngRgba(image);
  const c = document.createElement('canvas'); c.width = width; c.height = height;
  c.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(data.buffer, data.byteOffset, data.length), width, height), 0, 0);
  return new Promise((ok, no) => c.toBlob((b) => (b ? ok(b) : no(Error('картинка не записалась'))), jpeg ? mime : 'image/png', 0.95));
}
let gl = null;
// Байты картинки как в файле, строка 0 = верх
export function bytesOf(image) {
  if (!gl || gl.isContextLost()) { gl = new OffscreenCanvas(1, 1).getContext('webgl2'); if (!gl) throw Error('видеокарта не дала прочитать картинку'); }
  const { width, height } = image, data = new Uint8Array(width * height * 4), t = gl.createTexture(), f = gl.createFramebuffer();
  try {
    gl.bindTexture(gl.TEXTURE_2D, t); gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, image); gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw Error(`картинка ${width}×${height} не поместилась в видеопамять`);
    gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, data);
  } finally { gl.deleteFramebuffer(f); gl.deleteTexture(t); }
  return { data, width, height };
}
