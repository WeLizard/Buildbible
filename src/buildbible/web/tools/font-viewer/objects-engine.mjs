export const MAX_PIXELS = 8_500_000;
export const MAX_SHEETS = 16;
export const MAX_TOTAL_PIXELS = 32_000_000;
const LIMIT_OBJECTS = 20_000;

function luminance(data, i, light) {
  const relative = (data[i] * 0.2126 + data[i + 1] * 0.7152 + data[i + 2] * 0.0722) / 255;
  const ink = (light ? relative : 1 - relative) * data[i + 3];
  return Math.round(ink);
}

function automatic(histogram, size) {
  let total = 0;
  let lower = 0;
  let weight = 0;
  let greatest = 0;
  let threshold = 127;
  histogram.forEach((n, i) => { total += n * i; });
  for (let i = 0; i < 255; i++) {
    lower += histogram[i];
    weight += histogram[i] * i;
    if (!lower || lower === size) continue;
    const spread = weight / lower - (total - weight) / (size - lower);
    const score = lower * (size - lower) * spread ** 2;
    if (score > greatest) { greatest = score; threshold = i; }
  }
  return threshold;
}

function object(id, parts, width, excluded = false, reviewed = false) {
  let x0 = width, y0 = Infinity, x1 = 0, y1 = 0, pixels = 0;
  for (const runs of parts) {
    for (let i = 0; i < runs.length; i += 2) {
      const row = Math.floor(runs[i] / width), col = runs[i] % width, len = runs[i + 1];
      x0 = Math.min(x0, col);
      x1 = Math.max(x1, col + len);
      y0 = Math.min(y0, row);
      y1 = Math.max(y1, row + 1);
      pixels += len;
    }
  }
  return { id, parts, bbox: [x0, y0, x1 - x0, y1 - y0], pixels, excluded, reviewed };
}

export function segment({ data, width, height }, { threshold, light, grouping }) {
  const size = width * height;
  const ink = new Uint8Array(size);
  const histogram = new Uint32Array(256);
  for (let i = 0; i < size; i++) {
    ink[i] = luminance(data, i * 4, light);
    histogram[ink[i]]++;
  }
  const cutoff = threshold ? 255 - threshold : automatic(histogram, size);
  const labels = new Uint32Array(size), queue = new Uint32Array(size);
  let count = 0;
  for (let i = 0; i < size; i++) {
    if (ink[i] <= cutoff || labels[i]) continue;
    count++;
    if (count > LIMIT_OBJECTS) throw new Error('Слишком много объектов. Измени порог выделения.');
    let length = 0;
    const visit = next => {
      if (ink[next] > cutoff && !labels[next]) {
        labels[next] = count;
        queue[length++] = next;
      }
    };
    visit(i);
    for (let cursor = 0; cursor < length; cursor++) {
      const point = queue[cursor], col = point % width;
      if (col) visit(point - 1);
      if (col < width - 1) visit(point + 1);
      if (point >= width) visit(point - width);
      if (point + width < size) visit(point + width);
    }
  }
  const runs = Array.from({ length: count }, () => []);
  for (let i = 0; i < size;) {
    const id = labels[i], start = i++, right = start - start % width + width;
    while (i < right && labels[i] === id) i++;
    if (id) runs[id - 1].push(start, i - start);
  }
  const objects = runs.map((part, i) => object(i + 1, [part], width));
  const result = grouping && objects.length <= 1000 ? stacked(objects, width) : objects;
  return { objects: result, nextId: count + 1 };
}

function stacked(objects, width) {
  const candidatesFor = new Map();
  for (const mark of objects) {
    const [x, y, w, h] = mark.bbox;
    const candidates = objects.filter(body => {
      const [bx, by, bw, bh] = body.bbox;
      return bh >= h * 2.5 && body.pixels >= mark.pixels * 5 &&
        x + w / 2 >= bx && x + w / 2 <= bx + bw && by >= y + h && by - y - h <= bh * 0.35;
    });
    if (candidates.length === 1) candidatesFor.set(mark.id, candidates[0].id);
  }
  const additions = new Map(), attached = new Set();
  for (const mark of objects) {
    const body = candidatesFor.get(mark.id);
    if (!body || candidatesFor.has(body)) continue;
    additions.set(body, [...(additions.get(body) || []), ...mark.parts]);
    attached.add(mark.id);
  }
  return objects.filter(item => !attached.has(item.id)).map(item =>
    additions.has(item.id) ? object(item.id, [...item.parts, ...additions.get(item.id)], width) : item);
}

export function combine(sheet, selected) {
  const group = sheet.objects.filter(item => selected.has(item.id) && !item.excluded);
  if (group.length < 2) return [];
  const merged = object(sheet.nextId++, group.flatMap(item => item.parts), sheet.width);
  sheet.objects = [...sheet.objects.filter(item => !group.includes(item)), merged];
  return [merged.id];
}

export function separate(sheet, selected) {
  const ids = [], result = [];
  for (const item of sheet.objects) {
    if (!selected.has(item.id) || item.excluded || item.parts.length < 2) {
      result.push(item);
      continue;
    }
    for (const part of item.parts) {
      const created = object(sheet.nextId++, [part], sheet.width);
      result.push(created);
      ids.push(created.id);
    }
  }
  if (ids.length) sheet.objects = result;
  return ids;
}

export function insidePolygon(x, y, points) {
  let inside = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const a = points[i], b = points[j];
    if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) inside = !inside;
  }
  return inside;
}

export function split(sheet, selected, points, polygon) {
  const created = [];
  const replacements = new Map();
  const [a, b] = points;
  if (!a || !b || (polygon && points.length < 3) || (!polygon && Math.hypot(b[0] - a[0], b[1] - a[1]) < 3)) return created;
  const choose = polygon
    ? (x, y) => insidePolygon(x, y, points)
    : (x, y) => (b[0] - a[0]) * (y - a[1]) > (b[1] - a[1]) * (x - a[0]);
  for (const item of sheet.objects) {
    if (!selected.has(item.id) || item.excluded) continue;
    const sides = [[], []];
    for (const runs of item.parts) {
      const divided = [[], []];
      for (let i = 0; i < runs.length; i += 2) {
        const start = runs[i], end = start + runs[i + 1], y = Math.floor(start / sheet.width) + 0.5;
        let s = start;
        while (s < end) {
          const side = Number(choose(s % sheet.width + 0.5, y));
          let e = s + 1;
          while (e < end && Number(choose(e % sheet.width + 0.5, y)) === side) e++;
          divided[side].push(s, e - s);
          s = e;
        }
      }
      for (let i = 0; i < 2; i++) if (divided[i].length) sides[i].push(divided[i]);
    }
    if (sides.some(parts => parts.length === 0)) continue;
    const pieces = sides.map(parts => object(sheet.nextId++, parts, sheet.width));
    replacements.set(item.id, pieces);
    created.push(...pieces.map(piece => piece.id));
  }
  if (created.length) sheet.objects = sheet.objects.flatMap(item => replacements.get(item.id) || [item]);
  return created;
}

export function resetHistory(sheet) {
  sheet.undo = [];
  sheet.redo = [];
}

export function change(sheet, edit) {
  const before = { objects: sheet.objects, nextId: sheet.nextId };
  const selection = edit();
  if (before.objects !== sheet.objects) {
    sheet.undo.push(before);
    if (sheet.undo.length > 40) sheet.undo.shift();
    sheet.redo.length = 0;
  }
  return selection;
}

export function timeTravel(sheet, redo) {
  const [from, to] = redo ? [sheet.redo, sheet.undo] : [sheet.undo, sheet.redo];
  if (!from.length) return;
  to.push({ objects: sheet.objects, nextId: sheet.nextId });
  Object.assign(sheet, from.pop());
}

export function pixelHit(item, pixel) {
  return item.parts.some(runs => {
    let a = 0, b = runs.length / 2;
    while (a < b) {
      const m = (a + b) >>> 1, start = runs[m * 2];
      if (pixel < start) b = m;
      else if (pixel >= start + runs[m * 2 + 1]) a = m + 1;
      else return true;
    }
    return false;
  });
}

// Walk exposed edges with ink on the right. Right turns at diagonal contacts
// keep two touching corners independent. Collinear edges become one SVG segment.
export function outline(item, width) {
  const [originX, originY, w, h] = item.bbox;
  const ink = new Uint8Array(w * h);
  const localStart = p => (Math.floor(p / width) - originY) * w + p % width - originX;
  for (const runs of item.parts) for (let i = 0; i < runs.length; i += 2) {
    const start = localStart(runs[i]);
    ink.fill(1, start, start + runs[i + 1]);
  }
  const stride = w + 1;
  const edges = new Map();
  const add = (point, d) => edges.set(point, (edges.get(point) || 0) | 1 << d);
  for (const runs of item.parts) for (let i = 0; i < runs.length; i += 2) {
    const first = localStart(runs[i]);
    for (let p = first; p < first + runs[i + 1]; p++) {
      const x = p % w, y = Math.floor(p / w), start = y * stride + x;
      if (!ink[p - w]) add(start, 0);
      if (x === w - 1 || !ink[p + 1]) add(start + 1, 1);
      if (!ink[p + w]) add(start + stride + 1, 2);
      if (x === 0 || !ink[p - 1]) add(start + stride, 3);
    }
  }
  const step = [1, stride, -1, -stride];
  const pointText = p => [p % stride + originX, Math.floor(p / stride) + originY].join(' ');
  const paths = [];
  while (edges.size) {
    const [start, bits] = edges.entries().next().value;
    let point = start, d = Math.log2(bits & -bits);
    const commands = ['M' + pointText(start)];
    do {
      const rest = edges.get(point) & ~(1 << d);
      if (rest) edges.set(point, rest);
      else edges.delete(point);
      point += step[d];
      if (point === start) break;
      const next = edges.get(point);
      const dir = [(d + 1) % 4, d, (d + 3) % 4, (d + 2) % 4].find(n => next & 1 << n);
      if (dir === undefined) throw new Error('Контур не замкнулся.');
      if (dir !== d) commands.push('L' + pointText(point));
      d = dir;
    } while (point !== start);
    paths.push(commands.join('') + 'Z');
  }
  return paths.join('');
}