// A GIF read in the browser: GIF87a / GIF89a, local palettes, interlace, every way a frame is replaced. A player of the browser cannot
// be stopped on a frame of a GIF; these are its frames as a viewer would show them. No page is needed: tested without a browser.
const MAX_PIXELS = 4194304;        // one frame: 4 megapixels
const MAX_FRAMES = 600;
const MAX_TOTAL_PIXELS = 90000000; // all decoded frames together

export function parseGIF(buffer) {
  const b = new Uint8Array(buffer);
  let p = 0;
  const need = n => { if (p + n > b.length) throw Error('GIF обрезан или повреждён.'); };
  const u8 = () => { need(1); return b[p++]; };
  const u16 = () => { const a = u8(); return a | (u8() << 8); };
  const take = n => { need(n); const v = b.slice(p, p + n); p += n; return v; };
  const text = n => String.fromCharCode(...take(n));
  const blocks = () => {
    const parts = [];
    let size = 0, n;
    while ((n = u8()) !== 0) { const z = take(n); parts.push(z); size += n; }
    const out = new Uint8Array(size);
    let k = 0;
    for (const z of parts) { out.set(z, k); k += z.length; }
    return out;
  };
  const head = text(6);
  if (head !== 'GIF87a' && head !== 'GIF89a') throw Error('Это не GIF: у файла другой формат, хотя расширение может быть .gif.');
  const width = u16(), height = u16(), packed = u8(), bgIndex = u8(), aspect = u8();
  if (!width || !height || width * height > MAX_PIXELS) throw Error('Недопустимый размер GIF (не более 4 мегапикселей).');
  const globalPalette = packed & 128 ? take(3 * (1 << ((packed & 7) + 1))) : null;
  let gce = { delay: 0, disposal: 0, transparent: null };
  const frames = [];
  let loop = null, trailer = false;
  while (p < b.length) {
    const marker = u8();
    if (marker === 0x3b) { trailer = true; break; }
    if (marker === 0x21) {
      const label = u8();
      if (label === 0xf9) {
        if (u8() !== 4) throw Error('Некорректный блок управления кадром.');
        const flags = u8(), delay = u16() * 10, trans = u8();
        if (u8() !== 0) throw Error('Повреждён блок управления кадром.');
        gce = { delay, disposal: (flags >> 2) & 7, transparent: (flags & 1) ? trans : null };
        if (gce.disposal > 3) throw Error('GIF использует неопределённый способ смены кадра.');
      } else if (label === 0xff) {
        const id = text(u8()), data = blocks();
        if ((id === 'NETSCAPE2.0' || id === 'ANIMEXTS1.0') && data.length >= 3 && data[0] === 1) loop = data[1] | (data[2] << 8);
      } else if (label === 0x01) {
        throw Error('GIF с текстовыми блоками не поддерживается: разбор остановлен, чтобы не потерять содержимое.');
      } else blocks();
    } else if (marker === 0x2c) {
      const x = u16(), y = u16(), w = u16(), h = u16(), ip = u8();
      if (!w || !h || w * h > MAX_PIXELS || x + w > width || y + h > height) throw Error('Некорректные границы кадра.');
      const palette = (ip & 128) ? take(3 * (1 << ((ip & 7) + 1))) : globalPalette;
      if (!palette) throw Error('У кадра нет палитры.');
      const minCode = u8(), data = blocks();
      frames.push({ x, y, w, h, palette, interlace: !!(ip & 64), minCode, data, ...gce });
      gce = { delay: 0, disposal: 0, transparent: null };
      if (frames.length > MAX_FRAMES || width * height * frames.length > MAX_TOTAL_PIXELS)
        throw Error('GIF слишком велик для разбора в браузере: не более 600 кадров и 90 млн пикселей в сумме.');
    } else if (marker !== 0) throw Error('Неизвестный блок GIF: ' + marker.toString(16));
  }
  if (!trailer || !frames.length) throw Error('В файле нет завершённой последовательности кадров.');
  return { width, height, bgIndex, aspect, globalPalette, loop, frames };
}

export function decodeLZW(min, data, count) {
  if (min < 2 || min > 8) throw Error('Некорректный размер кода LZW.');
  const clear = 1 << min, end = clear + 1;
  const prefix = new Int32Array(4096), suffix = new Uint8Array(4096), stack = new Uint8Array(4097), out = new Uint8Array(count);
  for (let i = 0; i < clear; i++) suffix[i] = i;
  let size = min + 1, next = clear + 2, old = -1, first = 0, pos = 0, datum = 0, bits = 0, at = 0;
  for (;;) {
    while (bits < size) {
      if (at >= data.length) { if (pos === count) return out; throw Error('Данные кадра обрезаны.'); }
      datum |= data[at++] << bits;
      bits += 8;
    }
    let code = datum & ((1 << size) - 1);
    datum >>>= size;
    bits -= size;
    if (code === clear) { size = min + 1; next = clear + 2; old = -1; continue; }
    if (code === end) break;
    if (old < 0) {
      if (code >= clear) throw Error('Повреждён первый код кадра.');
      if (pos >= count) throw Error('В кадре лишние пиксели.');
      out[pos++] = suffix[code];
      first = suffix[code];
      old = code;
      continue;
    }
    const inCode = code;
    let top = 0;
    if (code === next) { stack[top++] = first; code = old; } else if (code > next) throw Error('Повреждён словарь кадра.');
    let guard = 0;
    while (code >= clear) {
      if (code >= next || ++guard > 4096) throw Error('Словарь кадра зациклен.');
      stack[top++] = suffix[code];
      code = prefix[code];
    }
    first = suffix[code];
    stack[top++] = first;
    if (pos + top > count) throw Error('В кадре лишние пиксели.');
    while (top) out[pos++] = stack[--top];
    if (next < 4096) {
      prefix[next] = old;
      suffix[next] = first;
      next++;
      if (next === (1 << size) && size < 12) size++;
    }
    old = inCode;
  }
  if (pos !== count) throw Error('В GIF неполный кадр.');
  return out;
}

/** Yields every frame as the full canvas a viewer would show: { rgba, index, start_ms, duration_ms, disposal }. */
export function* renderGIF(gif) {
  const { width, height, frames, globalPalette, bgIndex } = gif;
  const canvas = new Uint8ClampedArray(width * height * 4);
  const firstTransparent = frames[0].transparent !== null;
  const background = firstTransparent || !globalPalette ? [0, 0, 0, 0]
    : [globalPalette[bgIndex * 3] || 0, globalPalette[bgIndex * 3 + 1] || 0, globalPalette[bgIndex * 3 + 2] || 0, 255];
  const fill = (r, color) => {
    for (let y = r.y; y < r.y + r.h; y++) for (let x = r.x; x < r.x + r.w; x++) canvas.set(color, (y * width + x) * 4);
  };
  fill({ x: 0, y: 0, w: width, h: height }, background);
  let previous = null, restore = null, start = 0;
  for (let i = 0; i < frames.length; i++) {
    const f = frames[i];
    if (previous) {
      if (previous.disposal === 2) fill(previous, previous.transparent !== null ? [0, 0, 0, 0] : background);
      else if (previous.disposal === 3 && restore) canvas.set(restore);
    }
    // There is no earlier opaque image for the first frame; this matches common GIF decoders.
    restore = f.disposal === 3 && (i > 0 || f.transparent !== null) ? canvas.slice() : null;
    const indices = decodeLZW(f.minCode, f.data, f.w * f.h);
    const rows = [];
    if (f.interlace) { for (const [st, step] of [[0, 8], [4, 8], [2, 4], [1, 2]]) for (let y = st; y < f.h; y += step) rows.push(y); }
    else for (let y = 0; y < f.h; y++) rows.push(y);
    let k = 0;
    for (const y of rows) for (let x = 0; x < f.w; x++) {
      const v = indices[k++];
      if (v === f.transparent) continue;
      if (v * 3 + 2 >= f.palette.length) throw Error('Номер цвета вне палитры.');
      const o = ((f.y + y) * width + f.x + x) * 4;
      canvas[o] = f.palette[v * 3];
      canvas[o + 1] = f.palette[v * 3 + 1];
      canvas[o + 2] = f.palette[v * 3 + 2];
      canvas[o + 3] = 255;
    }
    yield { rgba: canvas.slice(), index: i + 1, start_ms: start, duration_ms: f.delay, disposal: f.disposal };
    start += f.delay;
    previous = f;
  }
}

const SEEN = 40e6;   // points of all the frames kept for the screen: a larger GIF is kept smaller, the file itself stays as it is

/** The frames of a GIF for the screen: [{picture, ms}], ``ms`` as a browser shows them (a delay under 20 ms stands 100). */
export async function framesOf(buffer) {
  const gif = parseGIF(buffer), { width, height } = gif, scale = Math.min(1, Math.sqrt(SEEN / (width * height * gif.frames.length))), out = [];
  for (const f of renderGIF(gif)) {
    const data = new ImageData(f.rgba, width, height);
    out.push({ picture: await (scale < 1 ? createImageBitmap(data, { resizeWidth: Math.max(1, Math.round(width * scale)), resizeHeight: Math.max(1, Math.round(height * scale)) }) : createImageBitmap(data)), ms: f.duration_ms < 20 ? 100 : f.duration_ms });
  }
  return out;
}
