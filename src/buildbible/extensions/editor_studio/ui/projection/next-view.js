// «Куда смотреть дальше»: по местам без цвета выбирается камера, которая закроет их больше всего.
// Чистые расчёты, без THREE и без экрана: их проверяет test_next_view.mjs.

const halton = (i, b) => { let f = 1, r = 0; for (; i > 0; i = Math.floor(i / b)) { f /= b; r += f * (i % b); } return r; };
const sstep = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const dot = (a, i, v) => a[i] * v[0] + a[i + 1] * v[1] + a[i + 2] * v[2];

// точки поровну по площади поверхности. tri: {pos, nrm: по 9 чисел на треугольник, uv: по 6}
export function sampleSurface({ pos, nrm, uv }, count) {
  const T = pos.length / 9, sum = new Float64Array(T);
  let total = 0;
  for (let t = 0; t < T; t++) {
    const o = t * 9, ax = pos[o + 3] - pos[o], ay = pos[o + 4] - pos[o + 1], az = pos[o + 5] - pos[o + 2];
    const bx = pos[o + 6] - pos[o], by = pos[o + 7] - pos[o + 1], bz = pos[o + 8] - pos[o + 2];
    total += Math.hypot(ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx) / 2; sum[t] = total;
  }
  const out = { n: 0, p: new Float32Array(count * 3), nrm: new Float32Array(count * 3), uv: new Float32Array(count * 2), area: total };
  if (!(total > 0)) return out;
  for (let i = 0, t = 0; i < count; i++) {
    const at = (i + 0.5) / count * total; while (t < T - 1 && sum[t] < at) t++;
    let a = halton(i + 1, 2), b = halton(i + 1, 3); if (a + b > 1) { a = 1 - a; b = 1 - b; } const c = 1 - a - b, o = t * 9;
    let len = 0;
    for (let k = 0; k < 3; k++) {
      out.p[i * 3 + k] = pos[o + k] * c + pos[o + 3 + k] * a + pos[o + 6 + k] * b;
      const v = nrm[o + k] * c + nrm[o + 3 + k] * a + nrm[o + 6 + k] * b; out.nrm[i * 3 + k] = v; len += v * v;
    }
    len = Math.sqrt(len) || 1; for (let k = 0; k < 3; k++) out.nrm[i * 3 + k] /= len;
    for (let k = 0; k < 2; k++) out.uv[i * 2 + k] = uv[t * 6 + k] * c + uv[t * 6 + 2 + k] * a + uv[t * 6 + 4 + k] * b;
  }
  out.n = count; return out;
}

// n направлений поровну по сфере; первые шесть — прямые виды: при равной пользе берётся понятный человеку ракурс
export function directions(n = 48) {
  const out = [[0, 0, 1], [0, 0, -1], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0]];
  for (let i = 0; i < n; i++) { const y = 1 - 2 * (i + 0.5) / n, r = Math.sqrt(1 - y * y), a = i * 2.399963229728653; out.push([r * Math.cos(a), y, r * Math.sin(a)]); }
  return out;
}

// оси камеры, глядящей из направления dir на центр
export function axes(dir) {
  const l = Math.hypot(...dir), z = dir.map((v) => v / l), up = Math.abs(z[1]) > 0.95 ? [0, 0, z[1] > 0 ? -1 : 1] : [0, 1, 0];
  let x = [up[1] * z[2] - up[2] * z[1], up[2] * z[0] - up[0] * z[2], up[0] * z[1] - up[1] * z[0]]; const m = Math.hypot(...x); x = x.map((v) => v / m);
  return { x, y: [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]], z };
}

// Что закроет камера: для каждой точки 0…1 — насколько прямо она видна (0 — отвёрнута, загорожена, за кадром).
// cam: {x, y, z: оси, center, scale: сторона кадра, dist: от камеры до центра}, depth — глубина N×N вдоль оси, строка 0 = низ.
export function seen(S, weight, cam, depth, N, { limit = 80, core = 35 } = {}) {
  const lo = Math.cos(limit * Math.PI / 180), hi = Math.cos(core * Math.PI / 180), out = new Float32Array(S.n), c = cam.center, texel = cam.scale / N;
  for (let i = 0; i < S.n; i++) {
    if (!(weight[i] > 0)) continue;
    const o = i * 3, cos = Math.abs(dot(S.nrm, o, cam.z)), fit = sstep(lo, hi, cos); if (!fit) continue;
    const d = [S.p[o] - c[0], S.p[o + 1] - c[1], S.p[o + 2] - c[2]], u = dot(d, 0, cam.x) / cam.scale + 0.5, v = dot(d, 0, cam.y) / cam.scale + 0.5;
    if (u < 0.02 || v < 0.02 || u > 0.98 || v > 0.98) continue;
    const far = cam.dist - dot(d, 0, cam.z), px = Math.floor(v * N) * N + Math.floor(u * N);
    const slope = texel * Math.sqrt(1 - cos * cos) / Math.max(cos, 0.1);
    if (far <= depth[px] + texel * 1.5 + slope * 1.5) out[i] = fit;
  }
  return out;
}

export const gain = (weight, see) => { let s = 0; for (let i = 0; i < see.length; i++) s += weight[i] * see[i]; return s; };

// кадр вокруг того, что камера закроет: дыры лежат кучно — крупный план, разбросаны — всё закрываемое. Возвращает {center, scale}
export function tighten(S, weight, see, cam, { min = 0.08, pad = 1.15 } = {}) {
  const G = 48, cell = new Float64Array(G * G), at = [];
  let total = 0;
  for (let i = 0; i < S.n; i++) {
    const w = weight[i] * see[i]; if (!w) continue; const o = i * 3, d = [S.p[o] - cam.center[0], S.p[o + 1] - cam.center[1], S.p[o + 2] - cam.center[2]];
    const u = dot(d, 0, cam.x) / cam.scale + 0.5, v = dot(d, 0, cam.y) / cam.scale + 0.5; at.push([u, v, dot(d, 0, cam.z), w]);
    cell[Math.min(G - 1, Math.floor(v * G)) * G + Math.min(G - 1, Math.floor(u * G))] += w; total += w;
  }
  if (!total) return { center: cam.center, scale: cam.scale };
  const sat = new Float64Array((G + 1) * (G + 1));
  for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) sat[(y + 1) * (G + 1) + x + 1] = cell[y * G + x] + sat[y * (G + 1) + x + 1] + sat[(y + 1) * (G + 1) + x] - sat[y * (G + 1) + x];
  let box = [0, 0, G], keep = 0.75;
  for (let s = 1; s <= G; s++) {      // самое маленькое окно, где лежит доля keep всей пользы
    if (s > G * 0.4) keep = 0.985;
    let best = -1;
    for (let y = 0; y + s <= G; y++) for (let x = 0; x + s <= G; x++) {
      const v = sat[(y + s) * (G + 1) + x + s] - sat[y * (G + 1) + x + s] - sat[(y + s) * (G + 1) + x] + sat[y * (G + 1) + x]; if (v > best) { best = v; box = [x, y, s]; }
    }
    if (best >= keep * total) break;
  }
  const u0 = box[0] / G, v0 = box[1] / G, s = box[2] / G, inside = at.filter((a) => a[0] >= u0 && a[1] >= v0 && a[0] <= u0 + s && a[1] <= v0 + s).sort((a, b) => a[2] - b[2]);
  const du = (u0 + s / 2 - 0.5) * cam.scale, dv = (v0 + s / 2 - 0.5) * cam.scale, dz = inside[inside.length >> 1][2];
  return { center: cam.center.map((c, k) => c + cam.x[k] * du + cam.y[k] * dv + cam.z[k] * dz), scale: Math.max(min, s * pad) * cam.scale };
}
