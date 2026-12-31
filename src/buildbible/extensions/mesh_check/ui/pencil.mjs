// The pencil for seams: a line drawn by hand becomes an even seam along the edges beside it. No screen here (tests/test_mesh_pencil.mjs).
//
// A line is ``{verts, loop}`` — vertices of the joined mesh one after the other; a loop does not repeat its first one at the end. What the person has
// drawn is kept by edges: ``part.own`` — his seams, ``part.gone`` — seams of the file he has sewn up, ``part.seam`` — how the mesh is cut now.
import { chains, seamPath } from './uv/seams.js';

const at = (G, v) => [G.P[v * 3], G.P[v * 3 + 1], G.P[v * 3 + 2]];
const far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const other = (G, e, v) => (G.ev[e * 2] === v ? G.ev[e * 2 + 1] : G.ev[e * 2]);
/** The edge between two vertices, or -1. */
export function edgeOf(G, a, b) { for (let i = G.at[a]; i < G.at[a + 1]; i += 1) if (other(G, G.ve[i], a) === b) return G.ve[i]; return -1; }
export function edgesOf(G, { verts, loop }) {
  const out = [];
  for (let i = 0; i + (loop ? 0 : 1) < verts.length; i += 1) { const e = edgeOf(G, verts[i], verts[(i + 1) % verts.length]); if (e >= 0) out.push(e); }
  return out;
}
/** The way there and back over the same edge is no cut. */
function plain(verts) {
  const out = [];
  for (const v of verts) if (out.at(-1) !== v) { if (out.at(-2) === v) out.pop(); else out.push(v); }
  return out;
}
/** A path that has come back to its beginning is a loop. */
function lineOf(path) {
  const verts = plain(path);
  while (verts.length > 3 && verts[0] === verts.at(-1) && verts[1] === verts.at(-2)) { verts.pop(); verts.shift(); }
  const loop = verts.length > 3 && verts[0] === verts.at(-1);
  if (loop) verts.pop();
  return verts.length > (loop ? 2 : 1) ? { verts, loop } : null;
}
/** The corner of a face nearest to a point. */
function corner(G, f, p) { let best = -1, d = Infinity; for (let k = 0; k < 3; k += 1) { const v = G.F[f * 3 + k], l = far(at(G, v), p); if (l < d) { d = l; best = v; } } return best; }

/** Squared distance from a point to a broken line. */
function away(p, line) {
  let best = Infinity;
  for (let i = 0; i + 1 < line.length || i < 1; i += 1) {
    const a = line[i], b = line[i + 1] || a, dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2], l = dx * dx + dy * dy + dz * dz;
    const t = l ? Math.min(1, Math.max(0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy + (p[2] - a[2]) * dz) / l)) : 0, x = p[0] - a[0] - dx * t, y = p[1] - a[1] - dy * t, z = p[2] - a[2] - dz * t, d = x * x + y * y + z * z;
    if (d < best) best = d;
  }
  return best;
}
/** The same line with fewer points: no point of it has moved farther than ``most``. */
function fewer(points, most) {
  const keep = new Uint8Array(points.length), stack = [[0, points.length - 1]];
  keep[0] = keep[points.length - 1] = 1;
  while (stack.length) {
    const [i, j] = stack.pop();
    let k = -1, d = most * most;
    for (let n = i + 1; n < j; n += 1) { const l = away(points[n], [points[i], points[j]]); if (l > d) { d = l; k = n; } }
    if (k >= 0) { keep[k] = 1; stack.push([i, k], [k, j]); }
  }
  return points.filter((p, i) => keep[i]);
}

/**
 * The longest piece of a stroke that lies on one mesh without a leap: a hand that slips from a sleeve to the coat behind it has drawn two lines.
 * A sample — ``{part, face, at, x, y, px}``: the place on the surface, the point of the window, how large a pixel is there.
 */
export function steady(samples) {
  const runs = [];
  let now = null, last = null;
  for (const s of samples) {
    const same = last?.part === s.part, step = same ? far(last.at, s.at) : 0;
    if (!same || step > 12 * s.px * Math.max(1, Math.hypot(s.x - last.x, s.y - last.y))) { now = { long: 0, list: [] }; runs.push(now); } else now.long += step;
    now.list.push(s); last = s;
  }
  return runs.sort((a, b) => b.long - a.long)[0]?.list || [];
}

/** A vertex of a seam or of an open edge not farther than ``reach`` from the vertex: a line that ends beside a seam ends on it. */
function snapped(part, v, p, reach) {
  const { G, seam } = part, on = w => { for (let i = G.at[w]; i < G.at[w + 1]; i += 1) if (seam[G.ve[i]]) return true; return false; };
  if (!reach) return v;
  const seen = new Set([v]), queue = [v];
  let best = -1, d = Infinity;
  for (let i = 0; i < queue.length; i += 1) {
    const w = queue[i], l = far(at(G, w), p);
    if (l < d && on(w)) { d = l; best = w; }
    for (let k = G.at[w]; k < G.at[w + 1]; k += 1) { const n = other(G, G.ve[k], w); if (!seen.has(n) && far(at(G, n), p) <= reach) { seen.add(n); queue.push(n); } }
  }
  return best >= 0 ? best : v;
}

/**
 * The seam for a stroke. It keeps to a strip along the stroke, so it does not run off to a cheaper way; where the strip holds a crease it takes the crease;
 * a turn costs, so it does not step like a stair. Diagonals of quads are not lines for a person: they are taken only when there is no other way.
 * ``snap`` — how many pixels from a seam an end may be to be put on it. Null — the stroke is shorter than an edge.
 */
export function pencil(part, stroke, { snap = 14, close = 16 } = {}) {
  const samples = steady(stroke).filter(s => s.part === part), { G, hand, inner } = part;
  if (samples.length < 2) return null;
  const faces = [...new Set(samples.map(s => s.face))], lens = faces.flatMap(f => [0, 1, 2].map(k => G.fe[f * 3 + k])).filter(e => !inner[e]).map(e => G.len[e]);
  const edge = lens.reduce((n, v) => n + v, 0) / (lens.length || 1) || G.mean, spots = samples.map(s => s.at), long = spots.reduce((n, p, i) => n + (i ? far(p, spots[i - 1]) : 0), 0), first = samples[0], last = samples.at(-1);
  const width = Math.max(1.6 * edge, .03 * long, 8 * first.px), cost = hand.slice(), only = new Uint8Array(G.ne);

  /** The cheapest way in the strip along the samples from ``i`` to ``j``; a strip without a way is widened. */
  function between(i, j, a, b) {
    const line = fewer(spots.slice(i, j + 1), .15 * edge);
    for (let wide = width, k = 0; k < 3; k += 1, wide *= 2) {
      const d = new Map(), queue = [], touched = [], step = v => { if (!d.has(v)) { const l = away(at(G, v), line); d.set(v, l); if (l <= wide * wide || v === a || v === b) queue.push(v); } };
      step(a); step(b);
      for (let n = i; n <= j; n += 1) for (let c = 0; c < 3; c += 1) step(G.F[samples[n].face * 3 + c]);
      for (let n = 0; n < queue.length; n += 1) for (let c = G.at[queue[n]]; c < G.at[queue[n] + 1]; c += 1) {
        const e = G.ve[c];
        step(other(G, e, queue[n]));
        if (only[e] || inner[e] || G.hard[e] && G.ef[e * 2] < 0) continue;
        const l = Math.min(1, (d.get(G.ev[e * 2]) + d.get(G.ev[e * 2 + 1])) / 2 / (wide * wide));
        only[e] = 1; touched.push(e); cost[e] = hand[e] * (1 + 5 * l);
      }
      const path = seamPath(G, cost, a, b, { only });
      for (const e of touched) { only[e] = 0; cost[e] = hand[e]; }
      if (path) return path.verts;
    }
    return seamPath(G, hand, a, b)?.verts || null;
  }
  /** Where the way leaves the stroke, it is led through the place it has left. */
  function lead(i, j, a, b, deep = 0) {
    const verts = a === b ? [a] : between(i, j, a, b);
    if (!verts || j - i < 3 || deep > 7) return verts;
    const way = verts.map(v => at(G, v));
    let k = -1, d = Math.max(.9 * edge, .6 * width) ** 2;
    for (let n = i + 1; n < j; n += 1) { const l = away(spots[n], way); if (l > d) { d = l; k = n; } }
    const via = k < 0 ? a : corner(G, samples[k].face, spots[k]);
    if (via === a || via === b) return verts;
    const one = lead(i, k, a, via, deep + 1), two = lead(k, j, via, b, deep + 1);
    return one && two ? [...one, ...two] : verts;
  }

  const n = samples.length - 1, start = snapped(part, corner(G, first.face, first.at), first.at, snap * first.px);
  const round = Math.hypot(first.x - last.x, first.y - last.y) <= close && far(first.at, last.at) < 2 * edge + close * first.px && long > 4 * edge;
  if (!round) { const verts = lead(0, n, start, snapped(part, corner(G, last.face, last.at), last.at, snap * last.px)); return verts && lineOf(verts); }
  let k = 0;
  spots.forEach((p, i) => { if (far(p, spots[0]) > far(spots[k], spots[0])) k = i; });
  const via = corner(G, samples[k].face, spots[k]), there = via === start ? null : lead(0, k, start, via), back = there && lead(k, n, via, start);
  return back && lineOf([...there, ...back]);
}

/** The straightest way between two places of one mesh. */
export function straight(part, a, b) { return a === b ? null : seamPath(part.G, part.hand, a, b)?.verts || null; }

/** Lines drawn one after another: ``more`` goes on from the end of ``line``. */
export const joined = (line, more) => lineOf([...line.verts, ...more]);

/** A line taken by the vertex number ``i`` and put through ``v``. The farther it is moved, the longer the piece that follows; the rest stays as it was. */
export function shifted(part, line, i, v) {
  const { G } = part, n = line.verts.length, verts = line.loop ? [...Array(n + 1).keys()].map(k => line.verts[(i + k + (n >> 1)) % n]) : line.verts, grab = line.loop ? n - (n >> 1) : i;
  if (verts[grab] === v) return line;
  const sum = [0];
  for (let k = 1; k < verts.length; k += 1) sum.push(sum[k - 1] + far(at(G, verts[k]), at(G, verts[k - 1])));
  const edge = sum.at(-1) / (verts.length - 1), reach = Math.max(1.5 * far(at(G, verts[grab]), at(G, v)), 2.5 * edge), end = !line.loop && (grab === 0 ? -1 : grab === n - 1 ? 1 : 0);
  let from = grab, to = grab;
  while (from > 0 && sum[grab] - sum[from] < reach) from -= 1;
  while (to < verts.length - 1 && sum[to] - sum[grab] < reach) to += 1;
  const one = end === -1 ? [] : straight(part, verts[from], v) || (verts[from] === v ? [v] : null), two = end === 1 ? [] : straight(part, v, verts[to]) || (verts[to] === v ? [v] : null);
  if (!one || !two) return line;
  return lineOf([...(end === -1 ? [] : verts.slice(0, from)), ...one, ...two, ...(end === 1 ? [] : verts.slice(to + 1))]) || line;
}

/** Everything drawn on a model, with the way back. */
export class Drawn {
  constructor(parts) {
    Object.assign(this, { parts, past: [], next: [] });
    for (const p of parts) { p.own = new Uint8Array(p.G.ne); p.gone = new Uint8Array(p.G.ne); this._cut(p); }
  }
  _cut(p) { const { G } = p; p.seam ||= new Uint8Array(G.ne); for (let e = 0; e < G.ne; e += 1) p.seam[e] = G.hard[e] || p.own[e] || p.found[e] && !p.gone[e] ? 1 : 0; }
  _set(p, e, own, gone, into) {
    if (p.own[e] === own && p.gone[e] === gone) return;
    into.push([p, e, p.own[e], p.gone[e], own, gone]); p.own[e] = own; p.gone[e] = gone;
    p.seam[e] = p.G.hard[e] || own || p.found[e] && !gone ? 1 : 0;
  }
  _step(go) { const step = []; go(step); if (!step.length) return false; this.past.push(step); this.next = []; return true; }
  /** The line becomes a seam. ``instead`` — the line it was before it was moved. False — it adds nothing. */
  add(p, line, instead = null) {
    return this._step(step => {
      const edges = edgesOf(p.G, line), stay = new Set(edges);
      for (const e of instead ? edgesOf(p.G, instead) : []) if (!stay.has(e)) this._set(p, e, 0, p.gone[e], step);
      for (const e of edges) this._set(p, e, p.found[e] || p.G.hard[e] ? 0 : 1, 0, step);
    });
  }
  /** Edges stop being seams: his own go away, those of the file are sewn up. ``more`` — go on with the last step: one movement of the eraser is one step back. */
  rub(p, edges, more = false) {
    const go = step => { for (const e of edges) if (p.seam[e] && !p.G.hard[e]) this._set(p, e, 0, p.found[e] ? 1 : 0, step); };
    if (!more || !this.past.length) return this._step(go);
    const step = this.past.at(-1), had = step.length;
    go(step);
    return step.length > had;
  }
  /** All the seams of the file are sewn up: from now on a seam is only where the person draws it. */
  sew() { return this._step(step => { for (const p of this.parts) for (let e = 0; e < p.G.ne; e += 1) if (p.found[e] && !p.G.hard[e]) this._set(p, e, p.own[e], 1, step); }); }
  /** Seams worked out by the computer, for each part, in the place of all there were. */
  put(seams) { return this._step(step => this.parts.forEach((p, i) => { for (let e = 0; e < p.G.ne; e += 1) if (!p.G.hard[e]) this._set(p, e, seams[i][e] && !p.found[e] ? 1 : 0, p.found[e] && !seams[i][e] ? 1 : 0, step); })); }
  /** The whole line an edge belongs to, from fork to fork. */
  lineAt(p, e, own = false) {
    const line = chains(p.G, own ? p.own : Uint8Array.from(p.seam, (v, k) => (v && !p.G.hard[k] ? 1 : 0))).find(c => c.edges.includes(e));
    return line ? { verts: line.loop ? line.verts.slice(0, -1) : line.verts, loop: line.loop } : null;
  }
  _go(from, to, back) {
    const step = from.pop();
    if (!step) return false;
    for (const [p, e, own, gone, own2, gone2] of back ? [...step].reverse() : step) this._set(p, e, back ? own : own2, back ? gone : gone2, []);
    to.push(step);
    return true;
  }
  undo() { return this._go(this.past, this.next, true); }
  redo() { return this._go(this.next, this.past, false); }
  lines(name) { return this.parts.flatMap(p => chains(p.G, name === 'left' ? Uint8Array.from(p.seam, (v, e) => (v && !p.G.hard[e] ? 1 : 0)) : p[name]).map(c => ({ part: p, edges: c.edges, verts: c.loop ? c.verts.slice(0, -1) : c.verts, loop: c.loop }))); }
  long(name) { return this.parts.reduce((n, p) => { for (let e = 0; e < p.G.ne; e += 1) if (p[name][e]) n += p.G.len[e]; return n; }, 0); }
  /** For the server: ``own`` and ``gone`` as ``[{points, loop?}]``. When most of the file's own seams are sewn up, it is told what is left of all, and not what
   *  is gone: ``bare`` — a seam is only where ``own`` goes. */
  record() {
    const gone = this.lines('gone').length, bare = gone > 200 && this.lines('left').length < gone;
    return { own: this.saved(bare ? 'left' : 'own'), gone: bare ? [] : this.saved('gone'), bare };
  }
  saved(name) { return this.lines(name).map(({ part, verts, loop }) => ({ points: verts.map(v => at(part.G, v)), ...(loop ? { loop: true } : {}) })); }
  /** What was saved comes back. A model written anew has other vertices: a line finds the nearest ones, and how many lines have not is told. */
  load({ own = [], gone = [], bare = false }) {
    if (bare) this.sew();
    const nets = new Map(this.parts.map(p => [p, null]));
    let lost = 0;
    for (const [name, lines] of [['own', own], ['gone', gone]]) for (const line of lines) {
      const found = this.parts.map(p => { if (!nets.get(p)) nets.set(p, net(p)); return [p, line.points.map(q => nets.get(p)(q))]; }).filter(([, verts]) => verts.every(v => v >= 0));
      let ok = false;
      for (const [p, verts] of found) {
        const path = [];
        for (let i = 0; i < verts.length - (line.loop ? 0 : 1); i += 1) {
          const a = verts[i], b = verts[(i + 1) % verts.length];
          if (a === b) continue;
          const e = edgeOf(p.G, a, b), way = e >= 0 ? [e] : seamPath(p.G, p.hand, a, b, { limit: 6 * far(at(p.G, a), at(p.G, b)) })?.edges;
          if (!way) { path.length = 0; break; }
          path.push(...way);
        }
        if (!path.length) continue;
        ok = true;
        for (const e of path) if (name === 'gone') { if (p.found[e]) this._set(p, e, 0, 1, []); } else if (p.found[e] ? bare : !p.G.hard[e]) this._set(p, e, p.found[e] ? 0 : 1, 0, []);
        break;
      }
      if (!ok) lost += 1;
    }
    this.past = []; this.next = [];
    return lost;
  }
}
/** The nearest vertex to a point, not farther than a third of an edge; -1 — there is none. */
function net({ G }) {
  const cell = Math.max(G.mean * .35, 1e-9), key = (x, y, z) => `${x},${y},${z}`, cells = new Map();
  for (let v = 0; v < G.nv; v += 1) { const k = key(...at(G, v).map(c => Math.floor(c / cell))); if (cells.has(k)) cells.get(k).push(v); else cells.set(k, [v]); }
  return p => {
    const [x, y, z] = p.map(c => Math.floor(c / cell));
    let best = -1, d = cell;
    for (let i = -1; i < 2; i += 1) for (let j = -1; j < 2; j += 1) for (let k = -1; k < 2; k += 1) for (const v of cells.get(key(x + i, y + j, z + k)) || []) { const l = far(at(G, v), p); if (l < d) { d = l; best = v; } }
    return best;
  };
}
