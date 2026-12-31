// What is counted on the mesh of a model that is looked at: which lines only cut a quad in two, which faces look inwards, what colour a
// seam has. The mesh itself — vertices joined, edges, their bends — is made by uv/seams.js. No screen here (tests/test_mesh_look.mjs).
import { chains, islands } from './uv/seams.js';
import { coverage, skew } from './uv/uv-measure.js';

/** The seams of the file take these colours in turn, so that both sides of one on the unfolding are found at a glance. */
export const SEAMS = [[1, .31, .72], [.71, .55, 1], [1, .54, .36], [.56, .84, .42], [.93, .86, .36]];
/** A seam drawn by the person, a seam proposed, a seam of the file that he has taken away. */
export const OWN = [.21, .84, 1], ASKED = [1, .71, .28], GONE = [.45, .53, .58];

const corner = (G, f, v) => (G.F[f * 3] === v ? 0 : G.F[f * 3 + 1] === v ? 1 : G.F[f * 3 + 2] === v ? 2 : -1);
const point = (G, v) => [G.P[v * 3], G.P[v * 3 + 1], G.P[v * 3 + 2]];
const less = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const long = a => Math.hypot(a[0], a[1], a[2]);

/**
 * A file keeps triangles where the author has drawn quads. An edge is taken for the line inside a quad when both its triangles stand one after
 * the other in the file and make an even four-sided face. ``share`` — how much of the mesh is quads when somebody has counted it, else null: without
 * it the mesh is believed to be of quads only when most of its triangles pair up. An array by edge, 1 — such a line.
 */
export function diagonals(G, share = null) {
  const out = new Uint8Array(G.ne);
  if (share !== null && share < .3) return out;
  let paired = 0;
  for (let f = 0; f + 1 < G.nf; f += 1) {
    let e = -1;
    for (let k = 0; k < 3; k += 1) { const one = G.fe[f * 3 + k]; if (!G.hard[one] && (G.ef[one * 2] === f + 1 || G.ef[one * 2 + 1] === f + 1)) e = one; }
    if (e < 0 || !even(G, f, f + 1, e)) continue;
    out[e] = 1; paired += 2; f += 1;
  }
  return paired / Math.max(G.nf, 1) >= (share === null ? .7 : share * .5) ? out : new Uint8Array(G.ne);
}
/** Do two triangles make a four-sided face without a sharp or an open corner? */
function even(G, f, g, e) {
  if (G.flat[f] || G.flat[g] || Math.abs(G.bend[e]) > Math.PI / 4) return false;
  const [a, b] = [G.ev[e * 2], G.ev[e * 2 + 1]], c = [0, 1, 2].map(k => G.F[f * 3 + k]).find(v => v !== a && v !== b), d = [0, 1, 2].map(k => G.F[g * 3 + k]).find(v => v !== a && v !== b);
  if (c === undefined || d === undefined || c === d) return false;
  const ring = [a, c, b, d].map(v => point(G, v));
  return ring.every((p, i) => {
    const x = less(ring[(i + 3) % 4], p), y = less(ring[(i + 1) % 4], p), cos = dot(x, y) / (long(x) * long(y) || 1);
    return cos < .87 && cos > -.985;   // from 30° to 170°
  });
}
export const facesCount = (G, lines) => G.nf - lines.reduce((n, v) => n + v, 0);
/** The other half of the quad a triangle belongs to, or -1. */
export function mateOf({ G, inner }, f) {
  for (let k = 0; k < 3; k += 1) { const e = G.fe[f * 3 + k]; if (inner[e]) return G.ef[e * 2] === f ? G.ef[e * 2 + 1] : G.ef[e * 2]; }
  return -1;
}
/** Triangles as the person sees them: a quad is one face. ``faces`` — a set, it is completed in place. */
export function whole(part, faces) { for (const f of [...faces]) { const other = mateOf(part, f); if (other >= 0) faces.add(other); } return faces; }
/** How many faces a person would count in a set of triangles. */
export function polygons(part, faces) { let n = 0; for (const f of faces) { const other = mateOf(part, f); n += other >= 0 && faces.has(other) ? .5 : 1; } return Math.round(n); }

/**
 * Faces that look the other way than their neighbours, and closed pieces turned inside out: in an engine they are holes. A piece with an open edge has no
 * inner side of its own, there only the smaller part that disagrees with the larger one is named. ``{turned: by face, count}``.
 */
export function inwards(G) {
  const turned = new Uint8Array(G.nf), side = new Int8Array(G.nf).fill(-1);
  // does the face go along the edge the way the edge itself is written?
  const along = (f, e) => { const k = corner(G, f, G.ev[e * 2]); return G.F[f * 3 + (k + 1) % 3] === G.ev[e * 2 + 1]; };
  let count = 0;
  for (let start = 0; start < G.nf; start += 1) {
    if (side[start] >= 0) continue;
    const piece = [start], area = [0, 0];
    let open = false, volume = 0;
    side[start] = 0;
    for (let i = 0; i < piece.length; i += 1) {
      const f = piece[i];
      area[side[f]] += G.area[f];
      const [a, b, c] = [0, 1, 2].map(k => point(G, G.F[f * 3 + k]));
      volume += (side[f] ? -1 : 1) * (a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6;
      for (let k = 0; k < 3; k += 1) {
        const e = G.fe[f * 3 + k];
        if (G.hard[e]) { if (!G.flat[f]) open = true; continue; }
        const g = G.ef[e * 2] === f ? G.ef[e * 2 + 1] : G.ef[e * 2];
        if (side[g] < 0) { side[g] = along(f, e) === along(g, e) ? 1 - side[f] : side[f]; piece.push(g); }
      }
    }
    let wrong = area[1] <= area[0] ? 1 : 0;
    const whole = area[0] + area[1];
    if (!open && Math.abs(volume) > 1e-3 * whole ** 1.5) wrong = volume > 0 ? 1 : 0;   // a closed piece: its outer side is known
    for (const f of piece) if (side[f] === wrong && !G.flat[f]) { turned[f] = 1; count += 1; }
  }
  return { turned, count };
}

/** Every line of seams has a colour: ``by edge`` its number in ``SEAMS``, -1 where there is no seam, -2 — the open edge of the mesh. Lines that meet get different ones. */
export function seamColours(G, seam) {
  const out = new Int16Array(G.ne).fill(-1), at = new Map();
  for (let e = 0; e < G.ne; e += 1) if (G.hard[e]) out[e] = -2;
  const inner = Uint8Array.from(seam, (v, e) => (v && !G.hard[e] ? 1 : 0));
  chains(G, inner).forEach((line, i) => {
    const ends = [line.verts[0], line.verts.at(-1)], busy = new Set(ends.flatMap(v => at.get(v) || []));
    let colour = i % SEAMS.length;
    for (let k = 0; k < SEAMS.length && busy.has(colour); k += 1) colour = (colour + 1) % SEAMS.length;
    for (const v of ends) at.set(v, [...(at.get(v) || []), colour]);
    for (const e of line.edges) out[e] = colour;
  });
  return out;
}

/** The faces of one texture, as uv/uv-measure.js reads them: by part ``{index, uv, faces}``, the number of each face in its part beside it. Parts without any are left out. */
export function onSheet(parts, sheet) {
  return parts.flatMap(part => {
    if (!part.uv) return [];
    const faces = [...Array(part.G.nf).keys()].filter(f => part.sheet[f] === sheet), index = new Uint32Array(faces.length * 3);
    faces.forEach((f, i) => { for (let k = 0; k < 3; k += 1) index[i * 3 + k] = part.index[f * 3 + k]; });
    return faces.length ? [{ part, faces, index, uv: part.uv }] : [];
  });
}
/** Where the unfolding lies: ``{x, y, size}`` — the texture itself, or the square that also holds what goes beyond it. ``repeats`` — a good part of it lies outside, so the picture repeats. */
export function frameOf(pieces) {
  let [x0, y0, x1, y1] = [0, 0, 1, 1], out = 0, all = 0;
  for (const { index, uv } of pieces) for (const i of index) {
    const u = uv[i * 2], v = uv[i * 2 + 1];
    all += 1; if (u < -.002 || v < -.002 || u > 1.002 || v > 1.002) out += 1;
    x0 = Math.min(x0, u); y0 = Math.min(y0, v); x1 = Math.max(x1, u); y1 = Math.max(y1, v);
  }
  const size = Math.max(x1 - x0, y1 - y0);
  return size > 1.01 ? { x: x0, y: y0, size, repeats: out / all > .02 } : { x: 0, y: 0, size: 1, repeats: false };
}
/** How it lies in numbers: islands, how much of the texture is taken and lies upon itself, how far the faces are drawn out (the middle one and the worst of 95 % of the area), the share of the texture in points of a metre. */
export function unfolding(pieces) {
  if (!pieces.length) return null;
  const rows = [];
  let count = 0, flat = 0, whole = 0;
  for (const { part, faces, index, uv } of pieces) {
    part.islands ||= islands(part.G, part.found);
    count += new Set(faces.map(f => part.islands.id[f])).size;
    faces.forEach((f, i) => {
      const [a, b, c] = [0, 1, 2].map(k => index[i * 3 + k] * 2), area = part.G.area[f];
      flat += Math.abs((uv[b] - uv[a]) * (uv[c + 1] - uv[a + 1]) - (uv[b + 1] - uv[a + 1]) * (uv[c] - uv[a])) / 2; whole += area;
      if (area > 0) rows.push([skew(part.G, f, part.index, uv), area]);
    });
  }
  rows.sort((a, b) => a[0] - b[0]);
  const all = rows.reduce((n, r) => n + r[1], 0), at = share => { let sum = 0; for (const [value, area] of rows) { sum += area; if (sum >= all * share) return value; } return rows.at(-1)?.[0] ?? 1; };
  return { islands: count, ...coverage(pieces), stretch: at(.5), worst: at(.95), scale: Math.sqrt(flat / (whole || 1)) };
}
/** How long the seams are, in metres: only those inside the mesh, its open edge is no seam. */
export const seamLength = parts => parts.reduce((n, { G, found, uv }) => { if (uv) for (let e = 0; e < G.ne; e += 1) if (found[e] && !G.hard[e]) n += G.len[e]; return n; }, 0);

/** The edge as it lies on the unfolding: one pair of points for each of its faces. */
export function laid(part, e) {
  const { G, index, uv } = part, out = [];
  if (!uv) return out;
  for (const f of [G.ef[e * 2], G.ef[e * 2 + 1]]) {
    if (f < 0) continue;
    const a = corner(G, f, G.ev[e * 2]), b = corner(G, f, G.ev[e * 2 + 1]);
    if (a < 0 || b < 0) continue;
    const p = index[f * 3 + a] * 2, q = index[f * 3 + b] * 2;
    out.push([uv[p], uv[p + 1], uv[q], uv[q + 1]]);
  }
  return out;
}

/** Where a point of a face lies on the unfolding. */
export function placeOn(part, f, p) {
  if (!part.uv) return null;
  const { G, index, uv } = part, [a, b, c] = [0, 1, 2].map(k => point(G, G.F[f * 3 + k])), w = shares(a, b, c, p), at = [0, 0];
  for (let k = 0; k < 3; k += 1) { const i = index[f * 3 + k] * 2; at[0] += w[k] * uv[i]; at[1] += w[k] * uv[i + 1]; }
  return at;
}
/** …and the other way: the face under a point of the unfolding with the place on it, among the faces of one texture when ``sheet`` is named. Null on an empty place. */
export function faceAt(parts, u, v, sheet = null) {
  for (const part of parts) {
    if (!part.uv) continue;
    const { G, index, uv } = part;
    for (let f = 0; f < G.nf; f += 1) {
      if (sheet !== null && part.sheet[f] !== sheet) continue;
      const [p, q, r] = [0, 1, 2].map(k => index[f * 3 + k] * 2), x0 = uv[p], y0 = uv[p + 1], x1 = uv[q], y1 = uv[q + 1], x2 = uv[r], y2 = uv[r + 1], d = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0);
      if (Math.abs(d) < 1e-14) continue;
      const s = ((u - x0) * (y2 - y0) - (v - y0) * (x2 - x0)) / d, t = ((x1 - x0) * (v - y0) - (y1 - y0) * (u - x0)) / d;
      if (s < 0 || t < 0 || s + t > 1) continue;
      const [a, b, c] = [0, 1, 2].map(k => point(G, G.F[f * 3 + k]));
      return { part, face: f, at: [0, 1, 2].map(k => a[k] * (1 - s - t) + b[k] * s + c[k] * t) };
    }
  }
  return null;
}
/** The shares of the three corners in a point of a triangle. */
export function shares(a, b, c, p) {
  const x = less(b, a), y = less(c, a), z = less(p, a), xx = dot(x, x), xy = dot(x, y), yy = dot(y, y), zx = dot(z, x), zy = dot(z, y), d = xx * yy - xy * xy || 1e-30, s = (yy * zx - xy * zy) / d, t = (xx * zy - xy * zx) / d;
  return [1 - s - t, s, t];
}

/** Faces as «12–40, 57»: what an agent reads. */
export function ranges(faces) {
  const all = [...faces].sort((a, b) => a - b), out = [];
  for (const f of all) { const last = out.at(-1); if (last && f === last[1] + 1) last[1] = f; else if (!last || f !== last[1]) out.push([f, f]); }
  return out;
}
export const unranged = list => list.flatMap(([a, b]) => Array.from({ length: b - a + 1 }, (_, i) => a + i));
