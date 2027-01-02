// How the drawing of one frame goes over into the next one. A sheet of frames has eight drawings where sixty are wanted: for every pair it is
// found where each spot of the drawing has gone to, and the frames between are drawn from both, moved towards each other.
// Counted once for a picture; the same picture gives the same way on any machine.
const SIDE = 64, LEVELS = 4;

/** The frames as small grey pictures, one after another: how bright and how dense a spot is. */
export function framesOf(image, { columns, rows, count }, side = SIDE) {
  const w = columns * side, h = rows * side, sheet = typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(w, h) : Object.assign(document.createElement('canvas'), { width: w, height: h });
  const c = sheet.getContext('2d', { willReadFrequently: true }); c.imageSmoothingQuality = 'high'; c.drawImage(image, 0, 0, w, h);
  const { data } = c.getImageData(0, 0, w, h), all = [];
  for (let i = 0; i < count; i += 1) {
    const one = new Float32Array(side * side), ox = (i % columns) * side, oy = Math.floor(i / columns) * side;
    for (let y = 0; y < side; y += 1) for (let x = 0; x < side; x += 1) { const p = ((oy + y) * w + ox + x) * 4, a = data[p + 3] / 255; one[y * side + x] = ((data[p] + data[p + 1] + data[p + 2]) / 765) * a * 0.7 + a * 0.3; }
    all.push(one);
  }
  return all;
}
const half = (from, n) => { const m = n >> 1, to = new Float32Array(m * m); for (let y = 0; y < m; y += 1) for (let x = 0; x < m; x += 1) { const p = y * 2 * n + x * 2; to[y * m + x] = (from[p] + from[p + 1] + from[p + n] + from[p + n + 1]) / 4; } return to; };
/** An even blur: three runs of a box, which is near enough to a round one. */
function blur(a, n, r, runs = 2) {
  if (r < 1) return a;
  let from = a, to = new Float32Array(a.length);
  for (let k = 0; k < runs * 2; k += 1) {
    const across = k % 2 === 0;
    for (let i = 0; i < n; i += 1) {
      const at = across ? j => i * n + j : j => j * n + i;
      let sum = 0;
      for (let j = -r; j <= r; j += 1) sum += from[at(Math.max(0, Math.min(n - 1, j)))];
      for (let j = 0; j < n; j += 1) { to[at(j)] = sum / (r * 2 + 1); sum += from[at(Math.min(n - 1, j + r + 1))] - from[at(Math.max(0, j - r))]; }
    }
    [from, to] = [to, from === a ? new Float32Array(a.length) : from];
  }
  return from;
}
const spot = (a, n, x, y) => {
  x = x < 0 ? 0 : x > n - 1.001 ? n - 1.001 : x; y = y < 0 ? 0 : y > n - 1.001 ? n - 1.001 : y;
  const i = x | 0, j = y | 0, u = x - i, v = y - j, p = j * n + i;
  return (a[p] * (1 - u) + a[p + 1] * u) * (1 - v) + (a[p + n] * (1 - u) + a[p + n + 1] * u) * v;
};
/** Where the spots of ``one`` are in ``two``: [dx, dy] of every point in points. From the large to the small: each time the best of the near steps. */
export function wayOf(one, two, n = SIDE) {
  const a = [one], b = [two], sizes = [n];
  for (let i = 1; i < LEVELS; i += 1) { a.push(half(a[i - 1], sizes[i - 1])); b.push(half(b[i - 1], sizes[i - 1])); sizes.push(sizes[i - 1] >> 1); }
  let fx = new Float32Array(sizes[LEVELS - 1] ** 2), fy = new Float32Array(fx.length);
  for (let level = LEVELS - 1; level >= 0; level -= 1) {
    const m = sizes[level], from = a[level], to = b[level];
    if (fx.length !== m * m) { const ux = new Float32Array(m * m), uy = new Float32Array(m * m), q = m >> 1; for (let y = 0; y < m; y += 1) for (let x = 0; x < m; x += 1) { ux[y * m + x] = spot(fx, q, (x - 0.5) / 2, (y - 0.5) / 2) * 2; uy[y * m + x] = spot(fy, q, (x - 0.5) / 2, (y - 0.5) / 2) * 2; } fx = ux; fy = uy; }
    for (const step of level ? [2, 1, 1] : [1, 0.5, 0.25]) {
      const sx = blur(fx, m, 2), sy = blur(fy, m, 2), best = new Float32Array(m * m).fill(Infinity), nx = new Float32Array(m * m), ny = new Float32Array(m * m);
      for (let dy = -1; dy < 2; dy += 1) for (let dx = -1; dx < 2; dx += 1) {
        const cost = new Float32Array(m * m);
        for (let y = 0, p = 0; y < m; y += 1) for (let x = 0; x < m; x += 1, p += 1) { const d = spot(to, m, x + fx[p] + dx * step, y + fy[p] + dy * step) - from[p]; cost[p] = d * d; }
        const even = blur(cost, m, 2, 1);
        for (let p = 0; p < m * m; p += 1) { const x = fx[p] + dx * step, y = fy[p] + dy * step, c = even[p] + 0.00035 * ((x - sx[p]) ** 2 + (y - sy[p]) ** 2) + 0.00001 * (dx * dx + dy * dy); if (c < best[p]) { best[p] = c; nx[p] = x; ny[p] = y; } }
      }
      fx = nx; fy = ny;
    }
    fx = blur(fx, m, 1); fy = blur(fy, m, 1);
  }
  return [fx, fy];
}
/** Where the way there and the way back do not meet, nothing has been found: such spots stand still and only melt one into another. */
function trusted([fx, fy], [bx, by], n = SIDE) {
  const sure = new Float32Array(n * n);
  for (let y = 0, p = 0; y < n; y += 1) for (let x = 0; x < n; x += 1, p += 1) { const u = x + fx[p], v = y + fy[p], off = Math.hypot(fx[p] + spot(bx, n, u, v), fy[p] + spot(by, n, u, v)); sure[p] = 1 / (1 + (off / 3.5) ** 4); }
  const even = blur(sure, n, 3);
  return [fx.map((v, p) => v * even[p]), fy.map((v, p) => v * even[p])];
}
/** The ways of a whole sheet, a stop after every frame of it: half-floats, as the card keeps them. */
function* ways(THREE, image, how) {
  const { columns, rows, count } = how, all = framesOf(image, how), data = new Float32Array(columns * rows * SIDE * SIDE * 4), wide = columns * SIDE;
  for (let i = 0; i < count; i += 1) {
    const one = all[i], two = all[(i + 1) % count], there = wayOf(one, two); yield;
    const back = wayOf(two, one), [fx, fy] = trusted(there, back), [bx, by] = trusted(back, there), ox = (i % columns) * SIDE, oy = (rows - 1 - Math.floor(i / columns)) * SIDE;
    for (let y = 0; y < SIDE; y += 1) for (let x = 0; x < SIDE; x += 1) { const p = (SIDE - 1 - y) * SIDE + x, q = ((oy + y) * wide + ox + x) * 4; data[q] = fx[p] / SIDE; data[q + 1] = -fy[p] / SIDE; data[q + 2] = bx[p] / SIDE; data[q + 3] = -by[p] / SIDE; }
    yield;
  }
  return Uint16Array.from(data, THREE.DataUtils.toHalfFloat);
}
function pictureOf(THREE, data, { columns, rows }) {
  const texture = new THREE.DataTexture(data, columns * SIDE, rows * SIDE, THREE.RGBAFormat, THREE.HalfFloatType);
  Object.assign(texture, { minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter }); texture.needsUpdate = true;
  return texture;
}
/** They as a picture of the same build: red and green — from a frame to the next, blue and alpha — back. Parts of a frame, up is up. */
export function motionOf(THREE, image, how) { const all = ways(THREE, image, how); let one = all.next(); while (!one.done) one = all.next(); return pictureOf(THREE, one.value, how); }

const PIECE = 6, FOUND = new Map(), MANY = 24, KNOWN = new WeakMap();   // FOUND: the address of a picture and the build of its sheet -> its ways; KNOWN: a picture of the card -> those it is drawn with
const rest = () => new Promise(done => { const { port1, port2 } = new MessageChannel(); port1.onmessage = () => { port1.close(); done(); }; port2.postMessage(0); });
/** A sheet takes more than half a second: it is counted by pieces, and the page goes on between them. */
async function slowly(all) {
  await rest();
  for (let from = performance.now(); ;) { const one = all.next(); if (one.done) return one.value; if (performance.now() - from > PIECE) { await rest(); from = performance.now(); } }
}
function known(THREE, map, how) {
  const build = `${how.columns}|${how.rows}|${how.count}`, address = map.image.src ? `${map.image.src}|${build}` : '';
  if (!KNOWN.has(map)) { KNOWN.set(map, new Map()); map.addEventListener('dispose', () => { for (const one of KNOWN.get(map)?.values() || []) one.texture?.dispose(); KNOWN.delete(map); }); }
  const mine = KNOWN.get(map);
  if (!mine.has(build)) {
    const come = FOUND.get(address) || slowly(ways(THREE, map.image, how)), one = { texture: null, come: null };
    if (address) { FOUND.delete(address); FOUND.set(address, come); if (FOUND.size > MANY) FOUND.delete(FOUND.keys().next().value); }
    one.come = come.then(data => { if (KNOWN.get(map) === mine) one.texture = pictureOf(THREE, data, how); });
    mine.set(build, one);
  }
  return mine.get(build);
}
/** What the frames between are drawn with; null — it is still being counted, and the frames melt one into another meanwhile. */
export const motionFor = (THREE, map, how) => known(THREE, map, how).texture;
/** The answer comes when it is there. */
export const motionCome = (THREE, map, how) => known(THREE, map, how).come;
/** The sheet as whole numbers; no more frames than it has places. */
export const sheetOf = ({ columns, rows, count }) => { const c = Math.round(columns), r = Math.round(rows); return { columns: c, rows: r, count: Math.max(1, Math.min(c * r, Math.round(count))) }; };

/** How many drawings a file says it has: «petals 4x4.png», «smoke_8x8». Null when it is one picture. */
export function sheetNamed(name) {
  const said = /(?:^|[\s_-])(\d{1,2})[xх×](\d{1,2})(?:\.[a-z]+)?$/i.exec(name || ''), columns = Number(said?.[1]), rows = Number(said?.[2]);
  return said && columns > 0 && rows > 0 && columns <= 16 && rows <= 16 && columns * rows > 1 ? { columns, rows, count: columns * rows } : null;
}
/** Whether the drawings are frames of one movement: then neighbours are far more alike than drawings taken at random. */
export function isRun(all) {
  const far = (a, b) => { let sum = 0; for (let i = 0; i < a.length; i += 1) sum += Math.abs(a[i] - b[i]); return sum; };
  let near = 0, any = 0, pairs = 0;
  for (let i = 0; i < all.length; i += 1) for (let j = i + 1; j < all.length; j += 1) { const d = far(all[i], all[j]); any += d; pairs += 1; if (j === i + 1) near += d; }
  return all.length > 2 && any > 0 && near / (all.length - 1) < any / pairs * 0.72;
}
