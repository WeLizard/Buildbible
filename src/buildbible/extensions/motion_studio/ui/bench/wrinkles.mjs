// The folds of the skin a face makes as it moves (wrinkle maps). A shape moves the points of a mesh, and between the
// points the skin stays smooth: a furious face without the lines between its brows looks like a mask. The folds are drawn
// here for the very figure: where its brows, eyes, nose and mouth are is known from its shapes (`facefit.mjs`), so eight
// places get their lines, each half of the face has its own strength, and the strength follows the shapes.
//
// `folds` and `drive` are plain sums (tests run them); `Wrinkles` puts them on the materials of a figure with three.js.

const both = (x, y) => [[x, y], [-x, y]];
/** The eight places. `by`: which shapes fold it and how much, the names without a side are for both halves. */
export const ZONES = [
  { id: 'forehead', title: 'Лоб', by: { browInnerUp: 0.55, browOuterUp: 0.65 } },
  { id: 'frown', title: 'Между бровей', by: { browDown: 0.9, noseSneer: 0.25 } },
  { id: 'nose', title: 'Спинка носа', by: { noseSneer: 1 } },
  { id: 'eyes', title: 'Углы глаз', by: { cheekSquint: 0.6, eyeSquint: 0.5, mouthSmile: 0.35 } },
  { id: 'cheeks', title: 'Складка щеки', by: { mouthSmile: 0.85, mouthUpperUp: 0.4, noseSneer: 0.35, mouthDimple: 0.3 } },
  { id: 'lips', title: 'Вокруг губ', by: { mouthPucker: 0.9, mouthFunnel: 0.25, mouthPress: 0.35 } },
  { id: 'chin', title: 'Подбородок', by: { mouthShrugLower: 0.9, mouthFrown: 0.35 } },
  { id: 'corners', title: 'Под углами рта', by: { mouthFrown: 0.8, mouthStretch: 0.6 } },
];

/** How deep every place is folded now, [left, right] for each. `at(name)`: the strength of a common shape. */
export function drive(at) {
  return ZONES.map(({ by }) => ['Left', 'Right'].map(side => {
    let v = 0;
    for (const [name, k] of Object.entries(by)) v += k * Math.max(0, at(name) ?? at(name + side) ?? 0);
    const x = Math.min(1, Math.max(0, v - 0.08) / 0.92);  // a face that hardly stirs has no folds yet
    return x * x * (3 - 2 * x);
  }));
}

const mix = (a, b, k) => a + (b - a) * k;
/** A line of the skin: points in the face's own measure, how wide and how deep. `ends`: it is gone at both ends, or at the far one only. */
const line = (points, wide = 0.018, deep = 1, ends = 'both') => ({ points, wide, deep, ends });
const bow = (a, b, c, n = 10) => Array.from({ length: n + 1 }, (_, i) => { const t = i / n, u = 1 - t; return [u * u * a[0] + 2 * u * t * b[0] + t * t * c[0], u * u * a[1] + 2 * u * t * b[1] + t * t * c[1]]; });

/**
 * The lines of every place on this face, in shares of the distance between the outer corners of the eyes: x to the left
 * hand of the figure, y up, zero between the eyes.
 */
export function folds(face) {
  const { scale, centre } = { scale: face.scale, centre: face.marks.centre };
  const at = p => { const d = p.map((v, i) => v - centre[i]); return [d.reduce((s, v, i) => s + v * face.right[i], 0) / scale, d.reduce((s, v, i) => s + v * face.up[i], 0) / scale]; };
  const P = Object.fromEntries(Object.entries({ ...face.places, ...face.marks }).map(([k, p]) => [k, at(p)])), mid = (a, b) => (P[a][1] + P[b][1]) / 2, wide = (a, b) => Math.abs(P[a][0] - P[b][0]) / 2;
  const browIn = mid('brow_in_l', 'brow_in_r'), browTop = Math.max(browIn, mid('brow_out_l', 'brow_out_r')), out = [wide('out_l', 'out_r'), mid('out_l', 'out_r')], mouth = [wide('corner_l', 'corner_r'), mid('corner_l', 'corner_r')];
  // the lips are told by where they meet: a shape of a lip moves it together with the chin, and its middle is far from the edge
  // and everything below the nose goes by the room there is: from the nose to the lips, from the lips to the end of the chin
  const seam = P.seam[1], wing = P.nose_l ? [Math.min(0.3, Math.max(0.06, wide('nose_l', 'nose_r'))), Math.min(seam * 0.45, Math.max(seam * 0.8, mid('nose_l', 'nose_r')))] : [0.13, seam * 0.62];
  const over = wing[1] - seam, under = seam - P.tip[1], small = Math.min(1, Math.max(0.55, under / 0.42)), z = Object.fromEntries(ZONES.map(({ id }) => [id, []]));
  const two = (id, make) => { for (const s of [1, -1]) z[id].push(...make((x, y) => [s * x, y])); };

  const gap = 0.115;
  [[0.44, 0.8], [0.4, 1], [0.33, 0.75]].forEach(([half, deep], k) => {
    const y = browTop + 0.13 + gap * k, dip = 0.05 - 0.012 * k;
    z.forehead.push(line(Array.from({ length: 21 }, (_, i) => { const x = mix(-half, half, i / 20); return [x, y + dip * Math.cos(x / half * Math.PI * 0.5) * -0.6 + 0.007 * Math.sin(x * 21 + k * 2)]; }), 0.021, deep));
  });
  two('frown', at => [line(bow(at(0.07, browIn - 0.06), at(0.045, browIn + 0.04), at(0.062, browIn + 0.14)), 0.019, 1), line(bow(at(0.115, browIn - 0.02), at(0.1, browIn + 0.05), at(0.125, browIn + 0.1)), 0.014, 0.45)]);
  z.frown.push(line(bow([-0.06, mix(0, browIn, 0.25)], [0, mix(0, browIn, 0.25) - 0.02], [0.06, mix(0, browIn, 0.25)]), 0.014, 0.6));
  two('nose', at => [0.12, 0.3, 0.48].map((k, i) => line(bow(at(0.02, mix(0, wing[1], k) + 0.01), at(0.06, mix(0, wing[1], k) + 0.018), at(0.1 + 0.012 * i, mix(0, wing[1], k) - 0.028)), 0.013, 0.9 - 0.15 * i)));
  two('eyes', at => [...[32, 8, -18].map((deg, i) => { const a = deg * Math.PI / 180, c = Math.cos(a), s = Math.sin(a); return line(bow(at(out[0] + 0.025, out[1] + 0.02 * (1 - i)), at(out[0] + 0.025 + 0.08 * c, out[1] + 0.02 * (1 - i) + 0.08 * s + 0.006), at(out[0] + 0.025 + (0.16 - 0.02 * Math.abs(i - 1)) * c, out[1] + 0.16 * s)), 0.013, 0.9); }),
    line(bow(at(out[0] * 0.42, out[1] - 0.2), at(out[0] * 0.72, out[1] - 0.24), at(out[0] * 0.98, out[1] - 0.13)), 0.018, 0.55)]);
  two('cheeks', at => [line(bow(at(wing[0] + 0.035, wing[1] + 0.035), at(Math.max(wing[0] + 0.08, mouth[0] + 0.02), mix(wing[1], mouth[1], 0.3)), at(mouth[0] + 0.055, mouth[1] - 0.05 * small)), 0.025 * small, 1)]);
  for (let i = -3; i <= 3; i += 1) {  // short lines that come to the lips from all around
    const x = i / 3 * Math.min(mouth[0] * 0.62, over), k = i / 3, y = seam + over * 0.3, y1 = seam - under * 0.24;
    z.lips.push(line([[x, y], [x * 1.12, y + over * 0.17], [x * 1.22, y + over * (0.33 - 0.08 * k * k)]], 0.012 * small, 0.6), line([[x, y1], [x * 1.12, y1 - under * 0.07], [x * 1.2, y1 - under * (0.13 - 0.04 * k * k)]], 0.012 * small, 0.45));
  }
  const crease = seam - under * 0.4, pits = seam - under * 0.7, room = Math.min(mouth[0] * 0.75, under * 0.75);
  z.chin.push(line(bow([-room, crease - 0.03 * small], [0, crease + 0.03 * small], [room, crease - 0.03 * small]), 0.022 * small, 0.9));
  for (let i = 0; i < 16; i += 1) { const a = i * 2.39996, r = under * 0.052 * Math.sqrt(i + 0.6), x = r * Math.cos(a) * 1.35, y = pits + r * Math.sin(a) * 0.9; z.chin.push(line([[x - 0.004, y], [x + 0.004, y + 0.003]], 0.013 * small, 0.45, 'none')); }
  two('corners', at => [line(bow(at(mouth[0] + 0.015, mouth[1] - 0.015), at(mouth[0] + 0.05 * small, mouth[1] - under * 0.2), at(mouth[0] + 0.03 * small, mouth[1] - under * 0.52)), 0.018 * small, 0.9), line(bow(at(mouth[0] + 0.08 * small, mouth[1] + 0.02), at(mouth[0] + 0.12 * small, mouth[1] - under * 0.12), at(mouth[0] + 0.1 * small, mouth[1] - under * 0.3)), 0.015 * small, 0.4)]);
  return ZONES.map(({ id }) => z[id]);
}

/** How deep the skin goes at a point of the face, −1 the bottom of a fold; along a fold the skin rises a little. */
export function depth(lines, x, y) {
  let h = 0;
  for (const { points, wide, deep, ends } of lines) {
    let best = Infinity, where = 0;
    const last = points.length - 1;
    for (let i = 0; i < last; i += 1) {
      const [ax, ay] = points[i], dx = points[i + 1][0] - ax, dy = points[i + 1][1] - ay, t = Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1))), d = Math.hypot(x - ax - t * dx, y - ay - t * dy);
      if (d < best) { best = d; where = (i + t) / last; }
    }
    if (best > wide * 4) continue;
    const thin = ends === 'none' ? 1 : Math.sin(Math.PI * Math.min(1, Math.max(0, ends === 'both' ? where : 0.5 + where / 2))) ** 0.7, u = best / (wide * (0.55 + 0.45 * thin));
    h += deep * thin * (-Math.exp(-u * u * 2.2) + 0.42 * Math.exp(-(u - 1.55) * (u - 1.55) * 2.4));
  }
  return Math.max(-1, Math.min(0.6, h));
}
/**
 * What of these triangles is the skin of the face: it goes on from where the face stirs until a sharp edge — that of a hat,
 * a collar, a helmet, though they be one mesh with the head. `tris`: [[a, b, c, …]], `at(i)`: a point, `stirs(i)`: it moves.
 */
export function skinOf(tris, at, stirs, sharp = 45) {
  const least = Math.cos(sharp * Math.PI / 180), up = tris.map((_, i) => i), find = i => { while (up[i] !== i) i = up[i] = up[up[i]]; return i; }, edges = new Map(), names = new Map();
  const name = i => { if (!names.has(i)) names.set(i, at(i).map(v => Math.round(v * 2e4)).join()); return names.get(i); };  // a seam of the texture is not an edge of the skin
  const ways = tris.map(([a, b, c]) => { const [p, q, r] = [at(a), at(b), at(c)], e = q.map((v, k) => v - p[k]), f = r.map((v, k) => v - p[k]), n = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]], l = Math.hypot(...n) || 1; return n.map(v => v / l); });
  tris.forEach(([a, b, c], i) => { for (const [p, q] of [[a, b], [b, c], [c, a]]) {
    const key = [name(p), name(q)].sort().join('|'), j = edges.get(key);
    if (j === undefined) edges.set(key, i); else if (ways[i][0] * ways[j][0] + ways[i][1] * ways[j][1] + ways[i][2] * ways[j][2] >= least) up[find(i)] = find(j);
  } });
  const alive = new Set(tris.flatMap(([a, b, c], i) => (stirs(a) || stirs(b) || stirs(c) ? [find(i)] : [])));
  return tris.filter((_, i) => alive.has(find(i)));
}
/** The box of the face the lines lie in: [x0, y0, x1, y1]. */
export function reachOf(all) {
  const b = [Infinity, Infinity, -Infinity, -Infinity];
  for (const { points, wide } of all.flat()) for (const [x, y] of points) { b[0] = Math.min(b[0], x - wide * 4); b[1] = Math.min(b[1], y - wide * 4); b[2] = Math.max(b[2], x + wide * 4); b[3] = Math.max(b[3], y + wide * 4); }
  return b;
}

const SIZE = 1024;
const VERTEX = `varying vec2 vFoldUv; varying float vFoldSide; uniform vec3 foldAside; uniform float foldMid;\n`;
const FRAGMENT = `varying vec2 vFoldUv; varying float vFoldSide;
uniform sampler2D foldA; uniform sampler2D foldB; uniform vec4 foldBox; uniform vec4 foldL[2]; uniform vec4 foldR[2]; uniform float foldDeep; uniform float foldDark;
float foldAt(vec2 uv) {
  vec2 at = (uv - foldBox.xy) * foldBox.zw;
  if (at.x < 0. || at.y < 0. || at.x > 1. || at.y > 1.) return 0.;
  float k = smoothstep(-1., 1., vFoldSide);
  return dot(texture2D(foldA, at), mix(foldR[0], foldL[0], k)) + dot(texture2D(foldB, at), mix(foldR[1], foldL[1], k));
}\n`;
const BUMP = `
  { vec3 fp = -vViewPosition, fx = dFdx(fp), fy = dFdy(fp); float fh = foldAt(vFoldUv);
    vec2 fd = vec2(foldAt(vFoldUv + dFdx(vFoldUv)) - fh, foldAt(vFoldUv + dFdy(vFoldUv)) - fh) * foldDeep;
    vec3 fa = cross(fy, normal), fb = cross(normal, fx); float ft = dot(fx, fa);
    if (abs(ft) > 1e-14) normal = normalize(abs(ft) * normal - sign(ft) * (fd.x * fa + fd.y * fb)); }`;

/** The folds on the materials of a figure. Null-like (`ok` is false) for a figure whose face the shapes do not show. */
export class Wrinkles {
  constructor(T, perf) {
    this.T = T;
    this.perf = perf;
    this.amount = 1;
    this.only = null;  // the strengths of the places given by hand, for looking at one of them: [[l, r] × 8]
    this.patched = [];
    const face = perf._faceShapes();
    this.ok = Boolean(face?.marks) && this._draw(face);
  }

  /** The skin of the face: the pieces of the figure that its brows, lids and mouth move together. */
  _skins() {
    const by = c => new Set(this.perf.shapesOf(c).filter(({ mesh, index }) => {
      const a = mesh.geometry.morphAttributes.position?.[index], b = mesh.geometry.attributes.position;
      if (!a) return false;
      let most = 0;
      for (let i = 0; i < a.count; i += 7) most = Math.max(most, Math.abs(a.getX(i) - (mesh.geometry.morphTargetsRelative ? 0 : b.getX(i))) + Math.abs(a.getY(i) - (mesh.geometry.morphTargetsRelative ? 0 : b.getY(i))));
      return most > 1e-5;
    }).map(s => s.mesh));
    const [smile, brow, chin] = [by('mouthSmileLeft'), by('browDownLeft'), by('jawOpen')];
    return [...smile].filter(m => brow.has(m) && chin.has(m) && m.geometry.attributes.uv);
  }

  /** How far the shapes that fold the skin move every point of this mesh, at the most. */
  _stir(mesh) {
    const { morphAttributes: { position: moves = [] }, attributes: { position: rest }, morphTargetsRelative: apart } = mesh.geometry, far = new Float32Array(rest.count);
    const names = new Set(ZONES.flatMap(z => Object.keys(z.by)).flatMap(n => [n, `${n}Left`, `${n}Right`]));
    for (const a of new Set([...names].flatMap(n => this.perf.shapesOf(n)).filter(s => s.mesh === mesh).map(s => moves[s.index]))) for (let i = 0; a && i < rest.count; i += 1) {
      far[i] = Math.max(far[i], apart ? Math.hypot(a.getX(i), a.getY(i), a.getZ(i)) : Math.hypot(a.getX(i) - rest.getX(i), a.getY(i) - rest.getY(i), a.getZ(i) - rest.getZ(i)));
    }
    return far;
  }

  _draw(face) {
    const T = this.T, all = folds(face), box = reachOf(all), skins = this._skins(), { scale, right, up } = face, c = face.marks.centre;
    const out = [right[1] * up[2] - right[2] * up[1], right[2] * up[0] - right[0] * up[2], right[0] * up[1] - right[1] * up[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    this.lines = all;
    for (const mesh of skins) {
      const g = mesh.geometry, pos = g.attributes.position, uv = g.attributes.uv, index = g.index, n = (index ? index.count : pos.count) / 3, place = mesh.isSkinnedMesh ? mesh.bindMatrix : mesh.matrixWorld, p = new T.Vector3();
      const pts = new Float32Array(pos.count * 3);  // in the measure of the face: aside, up, out
      for (let i = 0; i < pos.count; i += 1) { p.fromBufferAttribute(pos, i).applyMatrix4(place); const d = [p.x - c[0], p.y - c[1], p.z - c[2]]; pts[i * 3] = dot(d, right) / scale; pts[i * 3 + 1] = dot(d, up) / scale; pts[i * 3 + 2] = dot(d, out) / scale; }
      // teeth, tongue and the inside of the lids lie behind the skin of the same place: only what is seen from the front is drawn on
      const G = 96, top = new Float32Array(G * G).fill(-Infinity), cell = (x, y) => { const a = Math.floor((x - box[0]) / (box[2] - box[0]) * G), b = Math.floor((y - box[1]) / (box[3] - box[1]) * G); return a >= 0 && b >= 0 && a < G && b < G ? b * G + a : -1; };
      const tris = [], bounds = [1, 1, 0, 0], v = k => (index ? index.getX(k) : k);
      for (let t = 0; t < n; t += 1) {
        const [a, b, d] = [v(t * 3), v(t * 3 + 1), v(t * 3 + 2)], X = i => pts[i * 3], Y = i => pts[i * 3 + 1], Z = i => pts[i * 3 + 2];
        const facing = (X(b) - X(a)) * (Y(d) - Y(a)) - (X(d) - X(a)) * (Y(b) - Y(a)), x = (X(a) + X(b) + X(d)) / 3, y = (Y(a) + Y(b) + Y(d)) / 3, zz = (Z(a) + Z(b) + Z(d)) / 3, k = cell(x, y);
        if (facing <= 0 || k < 0 || zz < -0.9) continue;
        top[k] = Math.max(top[k], zz);
        tris.push([a, b, d, x, y, zz]);
      }
      const front = tris.filter(([,, , x, y, zz]) => { let m = -Infinity; for (const [i, j] of [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1]]) { const k = cell(x + i * (box[2] - box[0]) / G, y + j * (box[3] - box[1]) / G); if (k >= 0) m = Math.max(m, top[k]); } return zz > m - 0.14; });
      const stir = this._stir(mesh), much = stir.reduce((m, v) => Math.max(m, v), 0) * 0.02, seen = skinOf(front, i => [pts[i * 3], pts[i * 3 + 1], pts[i * 3 + 2]], i => stir[i] > much);
      if (seen.length < 40) continue;
      for (const [a, b, d] of seen) for (const i of [a, b, d]) { bounds[0] = Math.min(bounds[0], uv.getX(i)); bounds[1] = Math.min(bounds[1], uv.getY(i)); bounds[2] = Math.max(bounds[2], uv.getX(i)); bounds[3] = Math.max(bounds[3], uv.getY(i)); }
      const data = [new Float32Array(SIZE * SIZE * 4), new Float32Array(SIZE * SIZE * 4)], full = new Uint8Array(SIZE * SIZE), w = bounds[2] - bounds[0], h = bounds[3] - bounds[1];
      const U = i => (uv.getX(i) - bounds[0]) / w * (SIZE - 9) + 4, V = i => (uv.getY(i) - bounds[1]) / h * (SIZE - 9) + 4;
      const boxes = all.map(l => reachOf([l])), side = new Int8Array(SIZE * SIZE), area3 = [0, 0];  // `side`: how far to the left the skin of this point is
      let twice = 0;
      for (const [a, b, d] of seen) {
        const ax = U(a), ay = V(a), bx = U(b), by = V(b), dx = U(d), dy = V(d), area = (bx - ax) * (dy - ay) - (dx - ax) * (by - ay);
        if (Math.abs(area) < 1e-9) continue;
        const e = [0, 1, 2].map(i => pts[b * 3 + i] - pts[a * 3 + i]), f = [0, 1, 2].map(i => pts[d * 3 + i] - pts[a * 3 + i]);
        area3[0] += Math.hypot(e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]); area3[1] += Math.abs(area) / (SIZE - 9) ** 2 * w * h;
        for (let y = Math.max(0, Math.floor(Math.min(ay, by, dy) - 1)); y <= Math.min(SIZE - 1, Math.ceil(Math.max(ay, by, dy) + 1)); y += 1) for (let x = Math.max(0, Math.floor(Math.min(ax, bx, dx) - 1)); x <= Math.min(SIZE - 1, Math.ceil(Math.max(ax, bx, dx) + 1)); x += 1) {
          const wb = ((x - ax) * (dy - ay) - (dx - ax) * (y - ay)) / area, wd = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / area, wa = 1 - wb - wd, least = Math.min(wa, wb, wd), k = y * SIZE + x;
          if (least < 0 && (full[k] === 2 || least < -1.6 / Math.sqrt(Math.abs(area)) - 0.02)) continue;  // a rim around an island, so that its edge does not show
          const px = wa * pts[a * 3] + wb * pts[b * 3] + wd * pts[d * 3];
          if (full[k] === 2 && least >= 0) { if (Math.abs(px) > 0.1 && px * side[k] < 0) twice += 1; continue; }
          full[k] = least >= 0 ? 2 : 1;
          side[k] = Math.max(-127, Math.min(127, Math.round(px / 0.1 * 127)));
          const py = wa * pts[a * 3 + 1] + wb * pts[b * 3 + 1] + wd * pts[d * 3 + 1];
          boxes.forEach((r, z) => { data[z >> 2][k * 4 + (z & 3)] = px > r[0] && px < r[2] && py > r[1] && py < r[3] ? depth(all[z], px, py) : 0; });
        }
      }
      const maps = data.map(d => { const t = new T.DataTexture(Uint16Array.from(d, v => (v ? T.DataUtils.toHalfFloat(v) : 0)), SIZE, SIZE, T.RGBAFormat, T.HalfFloatType); t.minFilter = t.magFilter = T.LinearFilter; t.needsUpdate = true; return t; });
      const inset = 4 / (SIZE - 9), at = new T.Vector4(bounds[0] - inset * w, bounds[1] - inset * h, (SIZE - 9) / SIZE / w, (SIZE - 9) / SIZE / h);
      this._wear(mesh, maps, at, { right, mid: dot(c, right), scale, place });
      // for the maps that go to an engine (`foldout.mjs`): `metric` — metres in the whole width of the texture
      const kept = { data, side, box: bounds, metric: Math.sqrt(area3[0] / area3[1]) * scale, deep: scale * 0.016, mirrored: twice > full.length * 0.01 };
      this.patched.filter(p => p.mesh === mesh).forEach(p => { p.out = kept; });
    }
    return this.patched.length > 0;
  }

  _wear(mesh, maps, box, { right, mid, scale, place }) {
    const T = this.T, turn = new T.Matrix3().setFromMatrix4(place), aside = new T.Vector3(...right), at = new T.Vector3().setFromMatrixPosition(place);
    const uniforms = { foldA: { value: maps[0] }, foldB: { value: maps[1] }, foldBox: { value: box }, foldL: { value: [new T.Vector4(), new T.Vector4()] }, foldR: { value: [new T.Vector4(), new T.Vector4()] }, foldDeep: { value: scale * 0.016 }, foldDark: { value: 0.5 },
      foldAside: { value: aside.clone().applyMatrix3(turn.clone().transpose()).multiplyScalar(1 / (0.1 * scale)) }, foldMid: { value: (mid - at.dot(aside)) / (0.1 * scale) } };
    const materials = [mesh.material].flat();
    for (const m of materials) {
      const before = m.onBeforeCompile, key = m.customProgramCacheKey;
      m.onBeforeCompile = (shader, renderer) => {
        before?.call(m, shader, renderer);
        Object.assign(shader.uniforms, uniforms);
        shader.vertexShader = VERTEX + shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\n  vFoldUv = uv; vFoldSide = dot(position, foldAside) - foldMid;');
        const f = shader.fragmentShader.replace('#include <map_fragment>', '#include <map_fragment>\n  { float fd = foldAt(vFoldUv); diffuseColor.rgb *= 1. - foldDark * clamp(-fd, 0., 1.) * vec3(.75, 1., 1.); }');
        shader.fragmentShader = FRAGMENT + (shader.fragmentShader.includes('vViewPosition') ? f.replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>${BUMP}`) : f);
      };
      m.customProgramCacheKey = () => `folds-${key?.call(m) || ''}`;
      m.needsUpdate = true;
      this.patched.push({ m, before, key, uniforms, maps, mesh });
    }
  }

  /** Sets the folds by the face as it is now. */
  apply() {
    if (!this.ok) return;
    const of = name => { const s = this.perf.shapesOf(name)[0]; return s ? s.asked ?? s.mesh.morphTargetInfluences[s.index] : undefined; }, now = this.only || drive(of);
    this.now = now;
    for (const { uniforms: u } of this.patched) now.forEach(([l, r], z) => { u.foldL.value[z >> 2].setComponent(z & 3, l * this.amount); u.foldR.value[z >> 2].setComponent(z & 3, r * this.amount); });
  }

  dispose() {
    for (const { m, before, key, maps } of this.patched) { m.onBeforeCompile = before; m.customProgramCacheKey = key; m.needsUpdate = true; maps.forEach(t => t.dispose()); }
    this.patched = [];
    this.ok = false;
  }
}
