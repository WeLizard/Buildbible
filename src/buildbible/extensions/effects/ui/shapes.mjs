// The bodies of particles: flat drawn shapes (flat-shapes.mjs), a soft round spot and small solid pieces. An engine draws the same ones,
// so the numbers here are a part of the format: changed here alone, an effect would look one way in the Studio and another in a game.
import { FLAT } from './flat-shapes.mjs';

// a six-sided plate: twelve points of its rim, front then back, and a middle point of each side
const PLATE = [12, 0, 1, 12, 1, 2, 12, 2, 3, 12, 3, 4, 12, 4, 5, 12, 5, 0, 13, 7, 6, 13, 8, 7, 13, 9, 8, 13, 10, 9, 13, 11, 10, 13, 6, 11,
  0, 6, 7, 0, 7, 1, 1, 7, 8, 1, 8, 2, 2, 8, 9, 2, 9, 3, 3, 9, 10, 3, 10, 4, 4, 10, 11, 4, 11, 5, 5, 11, 6, 5, 6, 0];
const plate = (rim, half, front, back) => ({ points: [...rim.flatMap(([x, y]) => [x, y, half]), ...rim.flatMap(([x, y]) => [x, y, -half]), ...front, ...back], faces: [...PLATE] });
const COLOURS = { rind: [0.22, 0.58, 0.12], flesh: [0.94, 0.78, 0.48], leaf: [0.30, 0.70, 0.20], fiber: [0.76, 0.64, 0.42] };

/** A piece of a round rind: two bent walls of different colours and four edges. */
function rind() {
  const n = 6, row = n + 1, points = [], colours = [], faces = [];
  for (const [radius, colour] of [[0.5, COLOURS.rind], [0.34, COLOURS.flesh]]) for (const y of [-0.42, 0.42]) for (let i = 0; i <= n; i += 1) {
    const angle = -Math.PI / 3 + (2 * Math.PI / 3) * i / n;
    points.push(Math.sin(angle) * radius, y, Math.cos(angle) * radius);
    colours.push(...colour);
  }
  const outer = (y, i) => y * row + i, inner = (y, i) => 2 * row + y * row + i, four = (a, b, c, d) => faces.push(a, b, c, a, c, d);
  for (let i = 0; i < n; i += 1) {
    four(outer(0, i), outer(0, i + 1), outer(1, i + 1), outer(1, i));
    four(inner(0, i), inner(1, i), inner(1, i + 1), inner(0, i + 1));
    four(outer(0, i), inner(0, i), inner(0, i + 1), outer(0, i + 1));
    four(outer(1, i), outer(1, i + 1), inner(1, i + 1), inner(1, i));
  }
  four(outer(0, 0), outer(1, 0), inner(1, 0), inner(0, 0));
  four(outer(0, n), inner(0, n), inner(1, n), outer(1, n));
  return { points, colours, faces };
}

/** A thin bent leaf: two shells and the rim between them. */
function leaf() {
  const points = [], colours = [], faces = [], along = 5, across = 3, four = (a, b, c, d) => faces.push(a, b, c, a, c, d);
  for (let shell = 0; shell < 2; shell += 1) for (let i = 0; i < along; i += 1) {
    const u = -1 + 2 * i / (along - 1), width = 0.22 * (0.06 + 0.94 * Math.sin(Math.PI * i / (along - 1)));
    for (let j = 0; j < across; j += 1) {
      const v = -1 + j;
      points.push(0.5 * u, width * v, 0.08 * (1 - u * u) + 0.035 * (1 - v * v) - (shell ? 0.035 : 0));
      colours.push(...COLOURS.leaf);
    }
  }
  const at = (shell, i, j) => shell * along * across + i * across + j, last = across - 1, end = along - 1;
  for (let i = 0; i < end; i += 1) for (let j = 0; j < last; j += 1) {
    four(at(0, i, j), at(0, i + 1, j), at(0, i + 1, j + 1), at(0, i, j + 1));
    four(at(1, i, j), at(1, i, j + 1), at(1, i + 1, j + 1), at(1, i + 1, j));
  }
  for (let i = 0; i < end; i += 1) {
    four(at(1, i, 0), at(1, i + 1, 0), at(0, i + 1, 0), at(0, i, 0));
    four(at(1, i, last), at(0, i, last), at(0, i + 1, last), at(1, i + 1, last));
  }
  for (let j = 0; j < last; j += 1) {
    four(at(1, 0, j), at(0, 0, j), at(0, 0, j + 1), at(1, 0, j + 1));
    four(at(1, end, j), at(1, end, j + 1), at(0, end, j + 1), at(0, end, j));
  }
  return outward({ points, colours, faces });
}

/** A twisted thread, thinner to its ends. */
function fiber() {
  const points = [], faces = [], rings = 8, sides = 6;
  for (let i = 0; i < rings; i += 1) {
    const u = i / (rings - 1), radius = 0.04 * (0.2 + 0.8 * Math.sin(Math.PI * u)), y = 0.10 * Math.sin(Math.PI * u), z = 0.08 * Math.sin(2 * Math.PI * u);
    for (let j = 0; j < sides; j += 1) { const a = j / sides * 2 * Math.PI; points.push(-0.5 + u, y + Math.cos(a) * radius, z + Math.sin(a) * radius); }
  }
  const from = points.length / 3, to = from + 1;
  points.push(-0.5, 0, 0, 0.5, 0, 0);
  for (let i = 0; i < rings - 1; i += 1) for (let j = 0; j < sides; j += 1) {
    const a = i * sides + j, b = i * sides + (j + 1) % sides;
    faces.push(a, b, b + sides, a, b + sides, a + sides);
  }
  for (let j = 0; j < sides; j += 1) faces.push(from, (j + 1) % sides, j, to, (rings - 1) * sides + j, (rings - 1) * sides + (j + 1) % sides);
  return outward({ points, colours: Array.from({ length: points.length / 3 }, () => COLOURS.fiber).flat(), faces });
}

/** Turns the faces out of the body when they look into it: the volume counted by them comes out negative then. */
function outward(shape) {
  const { points: p, faces: f } = shape;
  let volume = 0;
  for (let i = 0; i < f.length; i += 3) {
    const [a, b, c] = [f[i] * 3, f[i + 1] * 3, f[i + 2] * 3];
    volume += p[a] * (p[b + 1] * p[c + 2] - p[b + 2] * p[c + 1]) + p[a + 1] * (p[b + 2] * p[c] - p[b] * p[c + 2]) + p[a + 2] * (p[b] * p[c + 1] - p[b + 1] * p[c]);
  }
  if (volume < 0) for (let i = 0; i < f.length; i += 3) [f[i + 1], f[i + 2]] = [f[i + 2], f[i + 1]];
  return shape;
}

// ---- shells: surfaces along which a picture flows. u goes round or along, v — from the foot to the far end ----
const TURN = 2 * Math.PI;
const SHELL = {
  tube: (u, v) => [Math.cos(u * TURN) * 0.5, v, Math.sin(u * TURN) * 0.5],
  funnel: (u, v) => { const r = 0.06 + 0.38 * v ** 1.8 + 0.018 * Math.sin(v * 17), w = Math.min(1, v * 2); return [Math.cos(u * TURN) * r + 0.06 * w * Math.sin(v * 6.4), v, Math.sin(u * TURN) * r + 0.055 * w * Math.cos(v * 5.1)]; },   // its trunk is bent: as it turns, it sways
  dome: (u, v) => { const a = v * Math.PI / 2; return [Math.cos(u * TURN) * Math.cos(a) * 0.5, Math.sin(a) * 0.5, Math.sin(u * TURN) * Math.cos(a) * 0.5]; },
  globe: (u, v) => { const a = (v - 0.5) * Math.PI; return [Math.cos(u * TURN) * Math.cos(a) * 0.5, Math.sin(a) * 0.5, Math.sin(u * TURN) * Math.cos(a) * 0.5]; },
  ground: (u, v) => { const r = 0.06 + 0.44 * v; return [Math.cos(u * TURN) * r, 0.05 * v * v, Math.sin(u * TURN) * r]; },
  hoop: (u, v) => { const a = (v + 0.5) * TURN, r = 0.47 + 0.03 * Math.cos(a); return [Math.cos(u * TURN) * r, 0.03 * Math.sin(a), Math.sin(u * TURN) * r]; },
  // a sweep of a blade: widest past the middle, sharp at both ends, its edge lifted
  crescent: (u, v) => { const a = (u - 0.5) * 3.7, w = 0.3 * Math.sin(Math.PI * u ** 0.75) ** 0.8, r = 0.5 - w * (1 - v); return [Math.sin(a) * r, 0.5 * (v - 0.5) * w, Math.cos(a) * r]; },
  helix: (u, v) => { const a = u * TURN * 2.5, w = 0.13 * Math.sin(Math.PI * u) ** 0.6, r = 0.3 + 0.2 * u; return [Math.cos(a) * r, u + (v - 0.5) * w * 2, Math.sin(a) * r]; },
  // a breaking wave that runs along x: the trough before it, a hollow face, a lip thrown forward over it; its crest is uneven, its ends lag behind
  surge: (u, v) => { const s = Math.abs(2 * u - 1), k = (1 - s ** 2.4) ** 0.75 * (0.91 + 0.09 * Math.sin(u * 9 + 0.6) + 0.05 * Math.sin(u * 23)), a = Math.min(1, v / 0.42), b = Math.max(0, v - 0.42) / 0.58, w = b * 4.1, lip = Math.sin(w), x = b > 0 ? -0.06 - lip * (lip > 0 ? 0.26 : 0.5) : 0.6 * (1 - a) ** 1.4 - 0.06, y = b > 0 ? 0.32 + (1 - Math.cos(w)) * 0.25 * (1 - 0.22 * b) : 0.32 * a ** 1.5; return [x * k - 0.2 * s ** 2, y * k, (u - 0.5) * 1.7]; },
};
export const SHELLS = new Set(Object.keys(SHELL));
/** A shell as geometry: its points, where on the picture they are and where each looks. */
export function shellBody(THREE, name, across = 64, along = 20) {
  const at = SHELL[name], points = [], uv = [], normals = [], faces = [], e = 0.002, row = across + 1;
  for (let j = 0; j <= along; j += 1) for (let i = 0; i <= across; i += 1) {
    const u = i / across, v = j / along, p = at(u, v), [a, b, c, d] = [at(Math.max(0, u - e), v), at(Math.min(1, u + e), v), at(u, Math.max(0, v - e)), at(u, Math.min(1, v + e))], s = [0, 1, 2].map(k => b[k] - a[k]), t = [0, 1, 2].map(k => d[k] - c[k]);
    const n = [t[1] * s[2] - t[2] * s[1], t[2] * s[0] - t[0] * s[2], t[0] * s[1] - t[1] * s[0]], far = Math.hypot(...n);
    points.push(...p); uv.push(u, v); normals.push(...(far > 1e-9 ? n.map(k => k / far) : [0, 1, 0]));
    if (i && j) { const k = j * row + i; faces.push(k - row - 1, k - 1, k, k - row - 1, k, k - row); }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(points, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(faces); g.computeBoundingSphere();
  return g;
}

const SOLID = {
  shard: () => plate([[-0.50, -0.12], [-0.31, -0.43], [0.22, -0.50], [0.50, -0.19], [0.34, 0.39], [-0.22, 0.50]], 0.055, [0, 0, 0.055], [0, 0, -0.055]),
  splinter: () => plate([[-0.50, 0], [-0.29, -0.095], [0.33, -0.075], [0.50, 0], [0.26, 0.09], [-0.30, 0.07]], 0.055, [0, 0, 0.055], [0, 0, -0.055]),
  crumb: () => plate([[-0.22, -0.06], [-0.16, -0.18], [0.12, -0.20], [0.22, -0.02], [0.14, 0.16], [-0.12, 0.18]], 0.04, [0, -0.01, 0.13], [0.01, 0, -0.13]),
  rind, leaf, fiber,
};
/** A solid piece as points and faces; null for the two that three.js has itself: a chip (four faces) and a drop (a ball). */
export const solid = name => SOLID[name]?.() || null;

/** A flat body as geometry with colours; ``soft`` — a round spot that fades to its edge. */
export function flatBody(THREE, name) {
  const g = new THREE.BufferGeometry();
  if (name === 'soft') {
    const points = [0, 0, 0], colours = [1, 1, 1, 1], faces = [], n = 32;
    for (let i = 0; i < n; i += 1) { const a = i / n * 2 * Math.PI; points.push(Math.cos(a) * 0.5, Math.sin(a) * 0.5, 0); colours.push(1, 1, 1, 0); faces.push(0, i + 1, (i + 1) % n + 1); }
    fill(THREE, g, points, colours, 4, faces);
  } else {
    const shape = FLAT[name];
    if (!shape) throw new Error(`Незнакомая форма: ${name}`);
    fill(THREE, g, shape.points, shape.colours.flatMap(([n, ...c]) => Array.from({ length: n }, () => c).flat()), 4, shape.faces);
  }
  g.computeBoundingSphere();
  return g;
}

/** A solid body as geometry; light from above is put into its colours, so it reads without lamps. */
export function solidBody(THREE, name) {
  const shape = solid(name);
  let g;
  if (shape) { g = new THREE.BufferGeometry(); fill(THREE, g, shape.points, null, 3, shape.faces); g.computeVertexNormals(); } else g = (name === 'droplet' || name === 'mist') ? new THREE.SphereGeometry(0.5, 12, 8) : new THREE.TetrahedronGeometry(0.65);
  const normals = g.getAttribute('normal'), colours = [];
  for (let i = 0; i < normals.count; i += 1) {
    const light = 0.65 + 0.35 * Math.max(0, normals.getY(i) * 0.8 + normals.getX(i) * 0.2 + normals.getZ(i) * 0.3);
    for (let k = 0; k < 3; k += 1) colours.push((shape?.colours?.[i * 3 + k] ?? 1) * light);
  }
  g.setAttribute('color', new THREE.Float32BufferAttribute(colours, 3));
  g.computeBoundingSphere();
  return g;
}

function fill(THREE, g, points, colours, size, faces) {
  g.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  if (colours) g.setAttribute('color', new THREE.Float32BufferAttribute(colours, size));
  g.setIndex(faces);
}
