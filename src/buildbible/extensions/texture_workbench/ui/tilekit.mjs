// A seamless tile as the page shows it: the same steps, names of settings and formulas as ../tile.py, which makes the file.
// ``seams`` and ``periodOf`` work on bytes alone (node tests run them); the rest needs a canvas.
export const LIMIT = 16_777_216, MAX_SIDE = 8192;
export const PLAIN = { x: 0, y: 0, crop_width: 0, crop_height: 0, width: 512, height: 512, rotation: 0, flip_x: false, flip_y: false, brightness: 100, contrast: 100, saturation: 100,
  seam_x: false, seam_y: false, blend: 15, nearest: false, columns: 1, rows: 1 };

export function canvas(width, height) { const c = document.createElement('canvas'); c.width = width; c.height = height; return c; }

/** Why such a result cannot be made; empty when it can. */
export function tooBig(s) {
  const w = s.width * s.columns, h = s.height * s.rows;
  if (!(s.width >= 1 && s.height >= 1)) return 'Задайте ширину и высоту';
  if (s.width > 4096 || s.height > 4096) return 'Плитка — до 4096 пикселей по стороне';
  return w > MAX_SIDE || h > MAX_SIDE || w * h > LIMIT ? 'Результат больше 16 Мп: уменьшите размер или число повторов' : '';
}

/** Pairs of pixels at the same distance from opposite borders meet at their average on the border, in premultiplied colour. */
export function joinEdges(image, axis, percent) {
  const { data, width, height } = image, across = axis === 'x', length = across ? width : height, lines = across ? height : width;
  const band = Math.max(2, Math.min(Math.floor(length / 2), Math.round(length * percent / 100)));
  for (let line = 0; line < lines; line += 1) for (let i = 0; i < band; i += 1) {
    const t = i / (band - 1), weight = (1 - t * t * (3 - 2 * t)) * 0.5;
    const a = 4 * (across ? line * width + i : i * width + line), b = 4 * (across ? line * width + length - 1 - i : (length - 1 - i) * width + line);
    const aa = data[a + 3] / 255, ab = data[b + 3] / 255, na = aa * (1 - weight) + ab * weight, nb = ab * (1 - weight) + aa * weight;
    for (let c = 0; c < 3; c += 1) {
      const va = data[a + c] * aa, vb = data[b + c] * ab;
      data[a + c] = na ? (va * (1 - weight) + vb * weight) / na : 0;
      data[b + c] = nb ? (vb * (1 - weight) + va * weight) / nb : 0;
    }
    data[a + 3] = na * 255; data[b + 3] = nb * 255;
  }
}

/** The tile of these settings as a canvas; ``scale`` below one draws the same tile smaller, for the eyes. */
export function renderTile(source, s, scale = 1) {
  const width = Math.max(1, Math.round(s.width * scale)), height = Math.max(1, Math.round(s.height * scale)), out = canvas(width, height), ctx = out.getContext('2d', { willReadFrequently: true });
  ctx.imageSmoothingEnabled = !s.nearest; ctx.imageSmoothingQuality = 'high';
  ctx.translate(width / 2, height / 2); ctx.rotate(s.rotation * Math.PI / 2); ctx.scale(s.flip_x ? -1 : 1, s.flip_y ? -1 : 1);
  const odd = s.rotation % 2, w = odd ? height : width, h = odd ? width : height;
  ctx.drawImage(source, s.x, s.y, s.crop_width || source.width - s.x, s.crop_height || source.height - s.y, -w / 2, -h / 2, w, h);
  ctx.resetTransform();
  const same = s.brightness === 100 && s.contrast === 100 && s.saturation === 100;
  if (same && !s.seam_x && !s.seam_y) return out;
  const image = ctx.getImageData(0, 0, width, height), d = image.data, light = s.brightness / 100, contrast = s.contrast / 100, colour = s.saturation / 100;
  if (!same) for (let i = 0; i < d.length; i += 4) {
    const gray = 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2];
    for (let c = 0; c < 3; c += 1) d[i + c] = ((gray + (d[i + c] - gray) * colour) * light - 127.5) * contrast + 127.5;
  }
  if (s.seam_x) joinEdges(image, 'x', s.blend);
  if (s.seam_y) joinEdges(image, 'y', s.blend);
  ctx.putImageData(image, 0, 0);
  return out;
}

/** The tile laid ``columns`` × ``rows`` times. */
export function compose(tile, columns, rows) {
  const out = canvas(tile.width * columns, tile.height * rows), ctx = out.getContext('2d');
  for (let y = 0; y < rows; y += 1) for (let x = 0; x < columns; x += 1) ctx.drawImage(tile, x * tile.width, y * tile.height);
  return out;
}

// ---- does the seam show -------------------------------------------------------------------------------------------------------

function jumps({ data, width, height }, axis) {
  const across = axis === 'x', n = across ? width : height, lines = across ? height : width, at = (i, l) => 4 * (across ? l * width + i : i * width + l), step = new Float64Array(Math.max(1, n - 1));
  let border = 0;
  const gap = (a, b) => Math.abs(data[a] - data[b]) + Math.abs(data[a + 1] - data[b + 1]) + Math.abs(data[a + 2] - data[b + 2]);
  for (let l = 0; l < lines; l += 1) { for (let i = 0; i + 1 < n; i += 1) step[i] += gap(at(i, l), at(i + 1, l)); border += gap(at(0, l), at(n - 1, l)); }
  for (let i = 0; i < step.length; i += 1) step[i] /= lines * 3;
  const sorted = Float64Array.from(step).sort(), p = (sorted.length - 1) * 0.99, low = Math.floor(p);
  return { border: border / (lines * 3), inside: step.reduce((a, b) => a + b, 0) / step.length, usual: sorted[low] + (sorted[Math.min(low + 1, sorted.length - 1)] - sorted[low]) * (p - low) };
}
/** The same judge as in ../tile.py: the border jumps more than the picture's own lines. ``small`` — a copy of 256 pixels: what a photo hides in its grain shows there. */
export const seamSeen = (image, small = null) => [image, small].filter(Boolean).some(one => ['x', 'y'].some(axis => { const j = jumps(one, axis); return j.border > Math.max(1.5 * j.inside, j.usual, 0.5); }));

// ---- the repeat of a regular pattern --------------------------------------------------------------------------------------------

function comparer({ data, width: w, height: h }, axis) {
  const across = axis === 'x', length = across ? w : h, cross = across ? h : w, step = Math.max(1, Math.floor(cross / 64)), margin = Math.max(1, Math.floor(length * 0.02));
  const stride = Math.max(1, Math.floor(length / 4096));  // dense along the axis: a sparse grid misses thin joints and reports a match anywhere
  const score = lag => {
    let error = 0, n = 0;
    for (let b = 1; b < cross - 1; b += step) for (let a = margin + (b * 17) % stride; a < length - lag - margin; a += stride) {
      const i = 4 * (across ? b * w + a : a * w + b), j = i + 4 * (across ? lag : lag * w);
      for (let c = 0; c < 3; c += 1) error += (data[i + c] - data[j + c]) ** 2;
      n += 3;
    }
    return n ? error / n : Infinity;
  };
  return { length, score };
}

/** The shortest shift at which the picture meets itself, in pixels of ``full``; null when nothing repeats for sure. ``small`` is a
 *  copy of at most 512 pixels: the shift is looked for there and made exact on the full one. */
export function periodOf(full, small, axis) {
  const { length, score } = comparer(small, axis), most = Math.floor(length * 0.48), scale = small[axis === 'x' ? 'width' : 'height'] / full[axis === 'x' ? 'width' : 'height'];
  if (most < 9) return null;
  const at = [], found = [];
  let sum = 0;
  for (let lag = 1; lag <= most; lag += 1) { at[lag] = score(lag); sum += at[lag]; }
  const usual = sum / most;
  if (usual < 4) return null;  // one colour: nothing to repeat
  for (let lag = 8; lag < most; lag += 1) if (at[lag] <= at[lag - 1] && at[lag] <= at[lag + 1]) found.push(lag);
  const best = Math.min(...found.map(lag => at[lag]));
  if (!found.length || best / usual > 0.32) return null;
  const rough = found.find(lag => at[lag] <= best * 1.5 + usual * 0.025);  // the first of nearly equal matches, not a multiple of it
  const exact = comparer(full, axis), middle = Math.round(rough / scale), near = Math.ceil(2 / scale);
  let chosen = middle, least = Infinity;
  for (let lag = Math.max(8, middle - near); lag <= Math.min(Math.floor(exact.length * 0.49), middle + near); lag += 1) { const e = exact.score(lag); if (e < least) { least = e; chosen = lag; } }
  // a small copy may prefer a multiple whose phase falls on whole pixels: its parts are tried on the full picture
  for (let part = 2, whole = chosen; part <= 8; part += 1) for (let lag = Math.round(whole / part) - 1; lag <= Math.round(whole / part) + 1; lag += 1)
    if (lag >= 8 && lag < chosen && exact.score(lag) <= least * 1.5 + usual * 0.02) chosen = lag;
  return chosen;
}

export function pixels(source, width = source.width, height = source.height) {
  const c = canvas(width, height), ctx = c.getContext('2d', { willReadFrequently: true });
  ctx.imageSmoothingQuality = 'high'; ctx.drawImage(source, 0, 0, width, height);
  return ctx.getImageData(0, 0, width, height);
}
/** A frame of whole repeats in the middle of the picture. */
export function suggestCrop(source) {
  const scale = Math.min(1, 512 / source.width, 512 / source.height), full = pixels(source), small = scale < 1 ? pixels(source, Math.round(source.width * scale), Math.round(source.height * scale)) : full;
  const px = periodOf(full, small, 'x'), py = periodOf(full, small, 'y');
  if (!px || !py) throw new Error('Уверенный повтор по обеим осям не нашёлся. Выделите кусок мышью: края должны проходить через одинаковые места узора.');
  const w = px * Math.max(1, Math.floor(source.width * 0.96 / px)), h = py * Math.max(1, Math.floor(source.height * 0.96 / py));
  return { x: Math.floor((source.width - w) / 2), y: Math.floor((source.height - h) / 2), crop_width: w, crop_height: h };
}
