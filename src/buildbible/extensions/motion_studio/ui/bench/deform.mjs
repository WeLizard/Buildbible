// What the movement does to the surface: where the skin of the model is stretched, squashed, creased or twisted, and
// how fast each place moves. The skin is computed here the way the video card does it, so every number is about the
// picture the owner sees. Two uses: a map of the present frame on the model, and a look over the whole clip that
// names the part, the frames, the size of the trouble and the bone that causes it.
import { twistOf } from './anatomy.mjs';
import { spoken } from './rig.mjs';
import { baseGeometry } from './volume.mjs';
import { boneRows, goWith, skinBase } from './skin.mjs';

export const MAPS = [
  { id: '', title: 'Как есть' },
  { id: 'clay', title: 'Глина', hint: 'Одноцветная модель: видна форма, текстура не отвлекает' },
  { id: 'strain', title: 'Растяжение и сжатие', hint: 'Синее сжато, рыжее растянуто', scale: ['сжато вдвое', 'как в покое', 'растянуто вдвое'], colours: ['#2a6fd6', '#c9ccce', '#e0621f'] },
  { id: 'fold', title: 'Заломы', hint: 'Где поверхность сложилась или вывернулась наизнанку', scale: ['гладко', 'залом 90° и больше'], colours: ['#c9ccce', '#d21f5b'] },
  { id: 'twist', title: 'Скручивание', hint: 'На сколько кость повёрнута вокруг себя относительно покоя', scale: ['0°', '90° и больше'], colours: ['#c9ccce', '#7a35c9'] },
  { id: 'speed', title: 'Что движется', hint: 'Скорость каждого места относительно таза', scale: ['стоит', 'быстрее всего'], colours: ['#c9ccce', '#0b8f7a'] },
];
export const LIMITS = { stretch: 1.75, squash: 0.42, fold: 80, share: 0.05 };
const DEG = 180 / Math.PI;
const rgb = hex => { const n = parseInt(hex.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255].map(v => (v / 255) ** 2.2); };
const pct = v => `${Math.round(v * 100)}%`;

/** One skinned mesh with everything that does not change from frame to frame. */
class Surface {
  constructor(T, mesh, bones) {
    const g = baseGeometry(mesh), pos = g.attributes.position, n = pos.count;
    this.T = T;
    this.posed = { base: new Float32Array(n * 3) };
    this.mesh = mesh; this.n = n;
    this.skin = g.attributes.skinIndex; this.weight = g.attributes.skinWeight;
    this.boneOf = mesh.skeleton.bones.map(b => bones.indexOf(b));
    this.base = new Float32Array(n * 3);
    const v = new T.Vector3();
    for (let i = 0; i < n; i += 1) { v.fromBufferAttribute(pos, i).applyMatrix4(mesh.bindMatrix); v.toArray(this.base, i * 3); }
    this.now = new Float32Array(n * 3); this.was = new Float32Array(n * 3);
    // vertices split along texture seams are one place of the surface
    const box = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity];
    for (let i = 0; i < n * 3; i += 1) { const k = i % 3; box[k] = Math.min(box[k], this.base[i]); box[k + 3] = Math.max(box[k + 3], this.base[i]); }
    const cell = Math.max(box[3] - box[0], box[4] - box[1], box[5] - box[2]) * 1e-5 || 1e-6, seen = new Map();
    this.place = new Uint32Array(n);
    for (let i = 0; i < n; i += 1) {
      const key = `${Math.round(this.base[i * 3] / cell)},${Math.round(this.base[i * 3 + 1] / cell)},${Math.round(this.base[i * 3 + 2] / cell)}`;
      if (!seen.has(key)) seen.set(key, seen.size);
      this.place[i] = seen.get(key);
    }
    this.places = seen.size;
    const at = g.index ? k => g.index.getX(k) : k => k, total = (g.index ? g.index.count : n) / 3;
    const tris = [];
    for (let f = 0; f < total; f += 1) {
      const a = at(f * 3), b = at(f * 3 + 1), c = at(f * 3 + 2);
      if (this.place[a] !== this.place[b] && this.place[b] !== this.place[c] && this.place[a] !== this.place[c]) tris.push(a, b, c);
    }
    this.tri = Uint32Array.from(tris); this.m = tris.length / 3;
    // the flat shape of every triangle at rest, turned inside out: with it stretching is two multiplications a side
    this.inv = new Float32Array(this.m * 3); this.area = new Float32Array(this.m); this.owner = new Int16Array(this.m);
    const p = i => [this.base[i * 3], this.base[i * 3 + 1], this.base[i * 3 + 2]];
    const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const sums = new Map();
    for (let f = 0; f < this.m; f += 1) {
      const [a, b, c] = [this.tri[f * 3], this.tri[f * 3 + 1], this.tri[f * 3 + 2]], e1 = sub(p(b), p(a)), e2 = sub(p(c), p(a));
      const l = Math.sqrt(dot(e1, e1)), x = dot(e1, e2) / l, y = Math.sqrt(Math.max(1e-20, dot(e2, e2) - x * x));
      this.inv.set([1 / l, -x / (l * y), 1 / y], f * 3);
      this.area[f] = l * y / 2;
      sums.clear();
      for (const i of [a, b, c]) for (let k = 0; k < 4; k += 1) { const j = this.skin.getComponent(i, k), w = this.weight.getComponent(i, k); if (w) sums.set(j, (sums.get(j) || 0) + w); }
      let best = -1, most = 0;
      sums.forEach((w, j) => { if (w > most) { most = w; best = j; } });
      this.owner[f] = best < 0 ? -1 : this.boneOf[best];
    }
    // needles and slivers have no shape to speak of: they are left out of the judgement
    const mid = Float32Array.from(this.area).sort()[this.m >> 1] || 0;
    this.thin = Uint8Array.from({ length: this.m }, (_, f) => (this.area[f] < mid * 0.02 ? 1 : 0));
    const edges = new Map(), pairs = [];
    for (let f = 0; f < this.m; f += 1) for (let k = 0; k < 3; k += 1) {
      const a = this.place[this.tri[f * 3 + k]], b = this.place[this.tri[f * 3 + (k + 1) % 3]], key = a < b ? a * this.places + b : b * this.places + a;
      const other = edges.get(key);
      if (other === undefined) edges.set(key, f); else if (other !== f) pairs.push(other, f);
    }
    this.pairs = Uint32Array.from(pairs);
    this.s1 = new Float32Array(this.m); this.s2 = new Float32Array(this.m); this.normal = new Float32Array(this.m * 3); this.bent = new Float32Array(this.m);
    this.matrices = new Float32Array(mesh.skeleton.bones.length * 12);
    this.M = new T.Matrix4();
    this.scale = 1;
    this.restAngle = null;
  }

  /** Where every vertex is now, in metres of the scene; returns the sum array it filled. */
  move(out = this.now) {
    const { matrices } = this;
    goWith(boneRows(this.mesh, this.M, matrices), skinBase(this.T, this.mesh, this.posed), this.skin, this.weight, out);
    // the file may keep the figure in centimetres: its rest shape is brought to the same measure
    const k = 0, len = Math.hypot(matrices[k], matrices[k + 4], matrices[k + 8]);
    this.scale = len || 1;
    return out;
  }

  /** Stretching of every triangle: the longest and the shortest side of a circle drawn on it at rest. */
  measure(folds = true) {
    const { tri, inv, now, s1, s2, normal, scale } = this;
    for (let f = 0; f < this.m; f += 1) {
      const a = tri[f * 3] * 3, b = tri[f * 3 + 1] * 3, c = tri[f * 3 + 2] * 3;
      const ax = now[b] - now[a], ay = now[b + 1] - now[a + 1], az = now[b + 2] - now[a + 2];
      const bx = now[c] - now[a], by = now[c + 1] - now[a + 1], bz = now[c + 2] - now[a + 2];
      const i0 = inv[f * 3] / scale, i1 = inv[f * 3 + 1] / scale, i2 = inv[f * 3 + 2] / scale;
      const ux = ax * i0, uy = ay * i0, uz = az * i0, vx = ax * i1 + bx * i2, vy = ay * i1 + by * i2, vz = az * i1 + bz * i2;
      const p = ux * ux + uy * uy + uz * uz, q = ux * vx + uy * vy + uz * vz, r = vx * vx + vy * vy + vz * vz;
      const half = (p + r) / 2, d = Math.sqrt(Math.max(0, (p - r) * (p - r) / 4 + q * q));
      s1[f] = Math.sqrt(half + d); s2[f] = Math.sqrt(Math.max(0, half - d));
      const nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx, l = Math.hypot(nx, ny, nz) || 1;
      normal[f * 3] = nx / l; normal[f * 3 + 1] = ny / l; normal[f * 3 + 2] = nz / l;
    }
    if (!folds) return;
    const { pairs, bent, thin } = this;
    bent.fill(0);
    for (let e = 0; e < pairs.length; e += 2) {
      const a = pairs[e], b = pairs[e + 1];
      if (thin[a] || thin[b]) continue;
      const cos = normal[a * 3] * normal[b * 3] + normal[a * 3 + 1] * normal[b * 3 + 1] + normal[a * 3 + 2] * normal[b * 3 + 2];
      const v = Math.acos(Math.min(1, Math.max(-1, cos))) * DEG - (this.restAngle ? this.restAngle[e >> 1] : 0);
      if (v > bent[a]) bent[a] = v;
      if (v > bent[b]) bent[b] = v;
    }
  }

  keepRest() {
    const { pairs, normal } = this;
    this.restAngle = Float32Array.from({ length: pairs.length / 2 }, (_, i) => {
      const a = pairs[i * 2], b = pairs[i * 2 + 1];
      return Math.acos(Math.min(1, Math.max(-1, normal[a * 3] * normal[b * 3] + normal[a * 3 + 1] * normal[b * 3 + 1] + normal[a * 3 + 2] * normal[b * 3 + 2]))) * DEG;
    });
  }

  /** A value of triangles → an even value of places, so that a map has no patchwork. */
  spread(value, out) {
    const sum = this._sum || (this._sum = new Float32Array(this.places)), area = this._area || (this._area = new Float32Array(this.places));
    sum.fill(0); area.fill(0);
    for (let f = 0; f < this.m; f += 1) {
      const w = this.area[f], v = value(f) * w;
      for (let k = 0; k < 3; k += 1) { const p = this.place[this.tri[f * 3 + k]]; sum[p] += v; area[p] += w; }
    }
    for (let i = 0; i < this.n; i += 1) { const p = this.place[i]; out[i] = area[p] ? sum[p] / area[p] : 0; }
    return out;
  }
}

export class Deform {
  constructor(T, perf) {
    this.T = T; this.perf = perf; this.surfaces = [];
    perf.root.traverse(o => { if (o.isSkinnedMesh && o.geometry.attributes.skinIndex && !o.isInstancedMesh) this.surfaces.push(new Surface(T, o, perf.bones)); });
    this.surfaces = this.surfaces.filter(s => s.m);
    this.kept = null; this.mode = ''; this.top = 1;
    // the creases the model has at rest are its own
    this.surfaces.forEach(s => { s.now.set(s.base); s.scale = 1; s.measure(false); s.keepRest(); });
  }

  // ---- the map of the present frame ------------------------------------------------------------------------
  /** Dress the model in a map or give its own materials back. */
  show(mode) {
    this.mode = mode;
    if (!mode) { this.undress(); return; }
    if (!this.kept) this.kept = this.surfaces.map(s => ({ material: s.mesh.material, colour: s.mesh.geometry.attributes.color }));
    const T = this.T;
    this.surfaces.forEach(s => {
      if (mode !== 'clay' && !s.colour) s.colour = new T.BufferAttribute(new Float32Array(s.n * 3), 3).setUsage(T.DynamicDrawUsage);
      const own = [].concat(this.kept.find((k, i) => this.surfaces[i] === s).material)[0];
      const key = mode === 'clay' ? 'clay' : 'map';
      this.materials = this.materials || {};
      const side = own?.side ?? T.FrontSide, id = `${key}${side}`;
      this.materials[id] = this.materials[id] || (key === 'clay' ? new T.MeshStandardMaterial({ color: 0xb9b4ab, roughness: 0.7, side }) : new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.85, side }));
      s.mesh.material = this.materials[id];
      if (key === 'map') s.mesh.geometry.setAttribute('color', s.colour);
    });
  }

  undress() {
    if (!this.kept) return;
    this.surfaces.forEach((s, i) => {
      s.mesh.material = this.kept[i].material;
      if (this.kept[i].colour) s.mesh.geometry.setAttribute('color', this.kept[i].colour); else s.mesh.geometry.deleteAttribute('color');
    });
    this.kept = null;
  }

  dispose() { this.undress(); Object.values(this.materials || {}).forEach(m => m.dispose()); }

  /** Colours for the pose the skeleton is in. `before(dt)` puts it in the pose a moment ago, for speeds. */
  paint(before = null, selectedBone = -1) {
    const { mode } = this;
    if (!mode || mode === 'clay') return;
    const map = mode === 'weights' ? { colours: ['#182c49', '#f3bd51'] } : MAPS.find(m => m.id === mode), colours = map.colours.map(rgb), T = this.T;
    const values = this.surfaces.map(s => s.value || (s.value = new Float32Array(s.n)));
    if (mode === 'weights') {
      this.surfaces.forEach((s, k) => {
        values[k].fill(0);
        for (let i = 0; i < s.n; i++) for (let j = 0; j < s.skin.itemSize; j++) {
          if (s.boneOf[s.skin.getComponent(i, j)] === selectedBone) values[k][i] += s.weight.getComponent(i, j);
        }
      });
    } else if (mode === 'speed') {
      const hips = this.perf.bones[this.perf.rig.hips], at = new T.Vector3(), a = new T.Vector3(), dt = 1 / 30;
      this.surfaces.forEach(s => s.move(s.now)); if (hips) hips.getWorldPosition(at);
      before?.(dt);
      this.surfaces.forEach(s => s.move(s.was)); if (hips) hips.getWorldPosition(a); a.sub(at);
      this.surfaces.forEach((s, k) => { for (let i = 0; i < s.n; i += 1) values[k][i] = Math.hypot(s.now[i * 3] - s.was[i * 3] + a.x, s.now[i * 3 + 1] - s.was[i * 3 + 1] + a.y, s.now[i * 3 + 2] - s.was[i * 3 + 2] + a.z) / dt; });
      const now = Math.max(0.05 * this.perf.height, ...values.map(v => quantile(v, 0.98)));
      this.top = Math.max(now, this.top * 0.97);  // the scale does not jump from frame to frame
      values.forEach(v => { for (let i = 0; i < v.length; i += 1) v[i] = Math.min(1, v[i] / this.top); });
    } else if (mode === 'twist') {
      const own = this.perf.bones.map((_, i) => Math.min(1, Math.abs(twistOf(T, this.perf, i)) / 90));
      this.surfaces.forEach((s, k) => { for (let i = 0; i < s.n; i += 1) { let v = 0; for (let j = 0; j < 4; j += 1) { const w = s.weight.getComponent(i, j); if (w) v += w * (own[s.boneOf[s.skin.getComponent(i, j)]] || 0); } values[k][i] = v; } });
    } else this.surfaces.forEach((s, k) => {
      s.move(); s.measure(mode === 'fold');
      if (mode === 'fold') s.spread(f => Math.min(1, Math.max(0, s.bent[f] - 20) / 70), values[k]);
      else s.spread(f => { const a = Math.log2(Math.max(1e-3, s.s1[f])), b = Math.log2(Math.max(1e-3, s.s2[f])); return Math.max(-1, Math.min(1, a > -b ? a : b)); }, values[k]);
    });
    this.surfaces.forEach((s, k) => {
      const out = s.colour.array, v = values[k], both = colours.length === 3;
      for (let i = 0; i < s.n; i += 1) {
        const x = v[i], from = both ? colours[1] : colours[0], to = both ? (x < 0 ? colours[0] : colours[2]) : colours[1], t = Math.min(1, Math.abs(x));
        out[i * 3] = from[0] + (to[0] - from[0]) * t; out[i * 3 + 1] = from[1] + (to[1] - from[1]) * t; out[i * 3 + 2] = from[2] + (to[2] - from[2]) * t;
      }
      s.colour.needsUpdate = true;
    });
  }

  // ---- the look over the whole clip ------------------------------------------------------------------------
  /** Numbers of one pose by the bone that leads each piece of the surface: { stretch, squash, fold, turned } … */
  read(out) {
    out.forEach(r => { if (r) r.area = r.long = r.short = r.bent = 0; if (r) { r.most.fill(0); r.least.fill(0); r.folds.fill(0); } });
    for (const s of this.surfaces) {
      s.move(); s.measure(true);
      for (let f = 0; f < s.m; f += 1) {
        const i = s.owner[f];
        if (i < 0 || s.thin[f]) continue;
        const r = out[i] || (out[i] = { area: 0, long: 0, short: 0, bent: 0, most: new Float32Array(32), least: new Float32Array(32), folds: new Float32Array(32) }), a = s.area[f];
        r.area += a;
        if (s.s1[f] > LIMITS.stretch) r.long += a;
        if (s.s2[f] < LIMITS.squash) r.short += a;
        if (s.bent[f] > LIMITS.fold) r.bent += a;
        r.most[Math.min(31, Math.max(0, Math.floor((s.s1[f] - 1) * 8)))] += a;
        r.least[Math.min(31, Math.max(0, Math.floor((1 - s.s2[f]) * 31.99)))] += a;
        r.folds[Math.min(31, Math.max(0, Math.floor(s.bent[f] / 180 * 31.99)))] += a;
      }
    }
    return out;
  }

  /**
   * Go over the clip and tell where the surface suffers. `pose(t)` sets the figure; `rest()` lets the page breathe and
   * says whether to go on. A place counts when a twentieth of its surface is over the limit.
   */
  async scan(pose, duration, fps, rest) {
    const n = Math.max(2, Math.min(150, Math.round(duration * fps) + 1)), step = duration / (n - 1), rows = new Map(), buffer = [];
    let started = Date.now();
    for (let f = 0; f < n; f += 1) {
      const t = f * step;
      pose(t);
      this.read(buffer);
      buffer.forEach((r, i) => {
        if (!r?.area) return;
        const add = (kind, share, value) => { if (share < LIMITS.share) return; const key = `${kind}:${i}`; if (!rows.has(key)) rows.set(key, { kind, i, at: new Map() }); rows.get(key).at.set(f, value); };
        add('stretch', r.long / r.area, 1 + top(r.most, r.area) / 8);
        add('squash', r.short / r.area, 1 - top(r.least, r.area) / 32);
        add('fold', r.bent / r.area, top(r.folds, r.area) * 180 / 32);
      });
      if (Date.now() - started > 24) { if (await rest() === false) return null; started = Date.now(); }
    }
    const marks = [];
    for (const { kind, i, at } of rows.values()) {
      const frames = [...at.keys()].sort((a, b) => a - b);
      let run = [];
      const close = () => {
        if (!run.length) return;
        const worst = run.reduce((a, b) => ((kind === 'squash' ? at.get(b) < at.get(a) : at.get(b) > at.get(a)) ? b : a));
        marks.push({ kind, bone: this.perf.names[i], i, part: this.perf.rig.partOf[i], from: run[0] * step, to: run[run.length - 1] * step, when: worst * step, value: at.get(worst) });
      };
      for (const f of frames) { if (run.length && f - run[run.length - 1] > 3) { close(); run = []; } run.push(f); }
      close();
    }
    // the bone to blame: of the place itself, its parent and its children the one furthest from its rest at that moment
    const T = this.T, q = new T.Quaternion();
    for (const m of marks) {
      pose(m.when);
      const near = [m.i, this.perf.parentOf[m.i], ...this.perf.parentOf.map((p, k) => (p === m.i ? k : -1))].filter(k => k >= 0);
      const off = near.map(k => ({ k, a: this.perf.bones[k].quaternion.angleTo(q.copy(this.perf.rest[k].q)) * DEG })).sort((a, b) => b.a - a.a)[0];
      m.cause = off ? { bone: this.perf.names[off.k], angle: off.a } : null;
    }
    return join(marks).map(m => ({ ...m, text: textOf(m, this.perf) }));
  }
}

const quantile = (v, k) => { const step = Math.max(1, Math.floor(v.length / 2000)), list = []; for (let i = 0; i < v.length; i += step) list.push(v[i]); list.sort((a, b) => a - b); return list[Math.floor((list.length - 1) * k)] || 0; };
/** The bin a twentieth of the surface reaches. */
function top(bins, area) { let sum = 0; for (let b = bins.length - 1; b >= 0; b -= 1) { sum += bins[b]; if (sum >= area * LIMITS.share) return b + 1; } return 0; }

/** How many times a place is over its limit: tells which of its troubles to show first. */
const over = (kind, value) => (kind === 'squash' ? LIMITS.squash / Math.max(0.02, value) : value / LIMITS[kind]);

/** Troubles of a body part at one time are one mark, whatever they are and however many bones the part has. */
export function join(marks) {
  const out = [];
  for (const m of [...marks].sort((a, b) => a.from - b.from)) {
    const own = { value: m.value, bone: m.bone, when: m.when, cause: m.cause, over: over(m.kind, m.value) };
    const same = out.find(o => o.part === m.part && m.from <= o.to + 0.1 && m.to >= o.from - 0.1);
    if (!same) { out.push({ ...m, surface: true, over: own.over, all: { [m.kind]: own } }); continue; }
    if (!(same.all[m.kind]?.over >= own.over)) same.all[m.kind] = own;
    const from = Math.min(same.from, m.from), to = Math.max(same.to, m.to);
    if (own.over > same.over) Object.assign(same, { kind: m.kind, i: m.i, ...own });
    Object.assign(same, { from, to });
  }
  return out.sort((a, b) => b.over - a.over);
}

function textOf(m, perf) {
  const title = perf.rig.parts.find(p => p.id === m.part)?.title || m.part;
  const say = { stretch: v => `растянуто в ${v.toFixed(1).replace('.', ',')} раза`, squash: v => `сжато до ${pct(v)}`, fold: v => `залом ${Math.round(v)}°` };
  const what = Object.entries(m.all).sort((a, b) => b[1].over - a[1].over).map(([kind, r]) => say[kind](r.value)).join(', ');
  const why = m.cause && m.cause.angle > 25 ? `; ${m.cause.bone === m.bone ? 'она' : spoken(m.cause.bone)} повёрнута на ${Math.round(m.cause.angle)}° от покоя` : '';
  return `${title}, у кости ${spoken(m.bone)}: ${what}${why}`;
}
