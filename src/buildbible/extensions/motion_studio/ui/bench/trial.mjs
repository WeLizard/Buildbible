// The animator of a game played through on its figure: every case (`cases.mjs`) goes through the machine (`graph.mjs`), its
// poses are mixed as in the engine (`blend.mjs`), and what comes out is a clip like any other. It is looked over by the same
// eyes as a clip on the bench (`inspect`, `Deform`), and what the clips had already by themselves is told apart from what
// came of the passage. No screen here: the command of an agent (animator_cli.mjs) and node tests run this code.
import { newDoc } from './doc.mjs';
import { speedInside } from './match.mjs';
import { Machine, voices } from './graph.mjs';
import { GraphPose } from './blend.mjs';
import { bound, hastes } from './cases.mjs';
import { guessRate, inspect, sourceOf } from './take.mjs';
import { LIMITS } from './deform.mjs';
import { spoken } from './rig.mjs';

const FPS = 30, ROUND = 2.5;             // a blend is looked at for one round, but no longer than this many seconds
const DRAWN = 1.1, AWAY = 0.15;          // a mixed step so many times longer than the steps in it; a body so far from its place, shares of the height
const STANDS = 0.4, OUT_OF_STEP = 0.08;  // metres a second a standing figure may be carried at; shares of a round two steps may differ by
const LONGER = 0.08;                     // shares of a round one foot may stand longer than in the other clip
const APART = 150;                       // degrees: two clips so far apart in one joint may go to each other either way round
export const SEEN = new Set(['jump', 'slide', 'sink', 'through', 'limit']);  // what a passage may break; the bearing and the weight are judged clip by clip
const DEG = 180 / Math.PI, says = v => String(Math.round(v));

/** Whether two findings are about one thing: the same trouble of the same place of the body. */
const same = (a, b) => a.kind === b.kind && (a.limb || a.bone || a.part) === (b.limb || b.bone || b.part);
/** How many times a finding is over its limit. What is squashed can lose no more than all of itself. */
export const grave = m => (m.kind === 'squash' ? (1 - m.value) / (1 - LIMITS.squash) : m.limit || LIMITS[m.kind] ? Math.abs(m.value) / Math.abs(m.limit || LIMITS[m.kind]) : 1);
const FLOOR = new Set(['slide', 'sink']), ASLANT = /slope|incline|stair/i, GROUND = /^(is_?)?(on_?)?ground(ed)?$/i, AIR = /^(is_?)?(in_?)?air(borne)?$/i;
/** Is there an even floor under the figure? Not on a slope or on stairs, and not in the air, where the code of the game takes it. */
const levelled = params => { const has = (re, bad) => Object.entries(params).some(([k, v]) => re.test(k) && bad(v)); return has(GROUND, v => !v) || has(AIR, Boolean) ? 'air' : has(ASLANT, v => Math.abs(v) > 0.05) ? 'slope' : ''; };

/** The way of a clip told in a file beside the character: { fps, forward, left, yaw } → at(t) → [x, z, turn]. */
export function wayFrom(T, perf, told) {
  const n = told.forward.length, side = new T.Vector3(0, 1, 0).cross(perf.front), of = (list, x) => { if (!list?.length) return 0; const a = Math.min(n - 1, Math.max(0, Math.floor(x))), b = Math.min(n - 1, a + 1); return list[a] + (list[b] - list[a]) * Math.min(1, Math.max(0, x - a)); };
  return { at(t) { const x = t * told.fps, f = of(told.forward, x), l = of(told.left, x); return [perf.front.x * f + side.x * l, perf.front.z * f + side.z * l, of(told.yaw, x)]; } };
}

/** A clip the bench cannot play sounds here: what comes of the place without it is not what the game shows. */
export class Unheard extends Error { constructor(clip, why) { super(`звучит клип «${clip}», которого стенд сыграть не может${why ? `: ${why}` : ''}`); this.clip = clip; } }

export class Trial {
  /** `files`: key of a clip → { file: { root, … }, clip }; `ways`: name of a clip → its way; `speeds`: key of a clip → { name of a clip
   *  in a file of many, '' in a file of one: metres a second the owner has set by eye, 0 — as its feet tell }; `deform` — looks at the surface, may be null. */
  constructor(T, it, graph, files, { ways = {}, ties = {}, speeds = {}, deform = null } = {}) {
    Object.assign(this, { T, it, perf: it.perf, graph, files, ways, ties, speeds, deform, clips: new Map(), lengths: {}, own: new Map(), haste: null });
    for (const [key, told] of Object.entries(graph.clips)) { const f = files.get(key); this.lengths[key] = { length: f ? Math.max(1e-3, f.clip.duration) : 1, loop: told.loop !== false }; }
  }

  _look(sources, fps, cyclic, speed = 0) {
    const { perf } = this, one = { file: this.it.file, perf, sources, doc: { ...newDoc({ fps }), speed } };
    Object.assign(perf, { springs: null, autos: null, cyclic, gap: cyclic ? perf.gap : null });
    const found = inspect(one).filter(m => SEEN.has(m.kind));
    return { one, found };
  }

  /** What a clip is and how fast its own feet carry it: { src, length, round, pace, drift, … }. */
  _read(key) {
    if (this.own.has(key)) return this.own.get(key);
    const { perf, T } = this, { file, clip } = this.files.get(key), src = sourceOf(T, this.it, file, clip), told = this.ways[key] || this.ways[clip.name];
    const said = src.carried ? 0 : this.speeds[key]?.[file.clips?.length > 1 ? clip.name : ''] ?? (file.clips?.length === 1 ? speedInside(file.root) : 0);  // on other legs it is another speed
    Object.assign(perf, { springs: null, autos: null });
    const round = perf.repeats({ base: src }, src.duration), { one, found } = this._look({ base: src, strips: new Map(), face: null }, guessRate(clip), round, said), [x, , z] = one.floor;
    const known = { key, src, length: src.duration, loop: this.lengths[key].loop, round, way: told ? wayFrom(T, perf, told) : null, drift: !told && one.pace > 0 ? [-x, -z] : null, pace: one.pace, steps: one.grounds, lost: src.lost, carried: Boolean(src.carried), found };
    this.own.set(key, known);
    return known;
  }

  /** Does the code of the game carry the figure? It does when the points of a tree of walks stand at the speeds the feet of its clips
   *  have by themselves: then the parameters are metres a second. */
  gauge() {
    for (const h of hastes(this.graph)) {
      const all = h.at.filter(p => Math.hypot(...p.v) > 0.05 && this.files.has(p.clip)).map(p => ({ ...p, pace: this._read(p.clip).pace * p.rate })).filter(p => p.pace > 0);
      const near = all.filter(p => { const k = Math.hypot(...p.v) / p.pace; return k > 0.75 && k < 1.33; });
      if (near.length > 1 && near.length > all.length / 2) { this.haste = { ...h, of: new Map(h.at.map(p => [p.clip, p.v])) }; break; }
    }
    return this.haste;
  }
  /** Metres a second over the floor in the axes of the figure: the first number of a pair is to its right, the second ahead. */
  _over([right, ahead]) { const side = this.side ||= new this.T.Vector3(0, 1, 0).cross(this.perf.front), { front } = this.perf; return [front.x * ahead - side.x * right, front.z * ahead - side.z * right]; }

  /** The surface at `count` moments between two seconds. */
  async _skin(one, from, to, count) {
    if (!this.deform) return [];
    const fps = 30, long = (count - 1) / fps, at = u => from + u / long * (to - from);  // the look over the surface counts its moments by the frame
    const marks = await this.deform.scan(u => this.perf.pose(at(u), one.doc, one.sources, false), long, fps, async () => true);
    return (marks || []).map(m => ({ ...m, from: at(m.from), to: at(m.to), when: at(m.when ?? m.from) }));
  }

  /** Look a clip over by itself, on the floor it goes over in the game: what is wrong with it there is not the fault of a passage. */
  async learn(key) {
    if (this.clips.has(key)) return this.clips.get(key);
    const known = { ...this._read(key) }, own = this.haste?.of.get(key), by = own && !known.way ? this._over(own) : null;
    this.clips.set(key, known);
    let { found } = known;
    if (by || known.way) found = this._look({ base: this.perf.source(this._film(known, by)), strips: new Map(), face: null }, FPS, false).found;
    known.found = [...found, ...await this._skin({ doc: newDoc({ fps: FPS }), sources: { base: known.src, strips: new Map(), face: null } }, 0, known.length, 9)];
    return known;
  }

  /** One round of a clip as it goes over the floor. */
  _film({ key, length }, by) {
    const pose = new GraphPose(this.T, this.perf, this.clips), n = Math.max(2, Math.round(length * FPS) + 1), rows = this._rows(n, pose);
    for (let f = 0; f < n; f += 1) { const now = [{ weight: 1, voices: [{ clip: key, w: 1, at: Math.min(length, f / FPS), goes: 1 }] }]; pose.pose(now, false); rows.write(f); pose.go(now, 1 / FPS, by); }
    return rows.clip(key);
  }

  /** What the figure did, frame by frame, as a clip: write(frame) keeps the pose it is in, clip(name) gives it all. */
  _rows(n, pose) {
    const { T, perf } = this, bones = perf.bones.map(() => ({ q: new Float32Array(4 * n), p: new Float32Array(3 * n) })), faces = pose.faces.map(f => ({ mesh: f.mesh, v: new Float32Array(n * f.sum.length) })), counted = perf.laws?.names;
    const write = f => {
      perf.bones.forEach((b, i) => {
        const { q, p } = bones[i], a = 4 * f, turned = f && b.quaternion.x * q[a - 4] + b.quaternion.y * q[a - 3] + b.quaternion.z * q[a - 2] + b.quaternion.w * q[a - 1] < 0 ? -1 : 1;
        q[a] = b.quaternion.x * turned; q[a + 1] = b.quaternion.y * turned; q[a + 2] = b.quaternion.z * turned; q[a + 3] = b.quaternion.w * turned;
        b.position.toArray(p, 3 * f);
      });
      faces.forEach((s, k) => s.v.set(pose.faces[k].sum, f * pose.faces[k].sum.length));
    };
    const clip = name => {
      const times = Float32Array.from({ length: n }, (_, f) => f / FPS), moves = (v, k, rest) => v.some((x, i) => Math.abs(x - rest[i % k]) > 1e-6), tracks = [];
      perf.bones.forEach((b, i) => {
        if (counted?.has(perf.names[i])) return;  // the game counts these bones itself
        const { p, q } = perf.rest[i];
        if (moves(bones[i].q, 4, q.toArray())) tracks.push(new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, bones[i].q));
        if (moves(bones[i].p, 3, p.toArray())) tracks.push(new T.VectorKeyframeTrack(`${b.name}.position`, times, bones[i].p));
      });
      faces.forEach(({ mesh, v }) => { if (mesh.name && v.some(x => x)) tracks.push(new T.NumberKeyframeTrack(`${mesh.name}.morphTargetInfluences`, times, v)); });
      return new T.AnimationClip(name, (n - 1) / FPS, tracks);
    };
    return { write, clip };
  }

  machine(params = {}) {
    const m = new Machine(this.graph, this.lengths);
    for (const [k, v] of Object.entries(bound({ ...params }, this.ties))) if (k in m.params) m.params[k] = this.graph.parameters[k].type === 'float' || this.graph.parameters[k].type === 'int' ? v : Boolean(v);
    return m;
  }
  roundOf(state, params) { return this.machine(params).roundOf(state); }

  /** Clips a case plays: they have to be read before it. */
  async _ready(layers) {
    for (const l of layers) for (const v of l.voices) {
      if (!this.files.has(v.clip)) throw new Unheard(v.clip, this.graph.clips[v.clip]?.gone);
      await this.learn(v.clip);
    }
  }

  /** Play a case and write down what the figure did: { clip, seconds, apart: [joints two clips hold too far from each other], heard: Set of clips }. */
  async play(c) {
    const { T, perf } = this, m = this.machine(c.params), pose = new GraphPose(T, perf, this.clips), dt = 1 / FPS, heard = new Set(), apart = new Map();
    m.auto = Boolean(c.auto);
    for (const b of c.begins) m.enter(b.layer, b.state, b.at);
    for (const [name, w] of Object.entries(c.weights)) m._layer(name).weight = w;
    const own = c.begins.at(-1) || { layer: 0 }, state = m.layers[own.layer].now?.state, round = state ? m.roundOf(state) : 1,
      // a blow of an upper layer is played to its last frame, not over its end: the game leaves it by then
      long = c.long ?? Math.min(ROUND, Math.max(0.5, c.layer && state?.motion?.clip ? round - 1.5 * dt : round)), n = Math.max(2, Math.round(long * FPS) + 1);
    const steps = [...(c.steps || c.calls)], rows = this._rows(n, pose), { haste } = this;
    for (let f = 0; f < n; f += 1) {
      while (steps.length && steps[0].at <= f * dt + 1e-6) {
        const s = steps.shift();
        for (const [k, v] of Object.entries(s.set || {})) m.set(k, v);
        if (s.weight !== undefined) m.layers[s.layer].weight = s.weight;
        if (s.state !== undefined) m.pass(s.layer, s.state, s.how);
      }
      const now = m.now().map((l, n) => (!n || l.weight > 0 ? l : { ...l, voices: [] }));
      await this._ready(now);
      now.forEach(l => l.weight > 0 && l.voices.forEach(v => v.w > 0.02 && heard.add(v.clip)));
      this._apart(now, f * dt, apart);
      pose.pose(now, false);
      rows.write(f);
      pose.go(now, dt, haste && this._over(haste.y ? [m.params[haste.x], m.params[haste.y]] : [0, m.params[haste.x]]));
      m.tick(dt);
    }
    return { clip: rows.clip(c.title), seconds: (n - 1) * dt, apart, heard, off: levelled({ ...(c.steps ? m.params : c.params) }) };
  }

  /** Joints that two loud clips hold nearly half a turn apart: which way round they go to each other is chance. */
  _apart(layers, t, out) {
    const { perf, T } = this, a = this._a ||= new T.Quaternion(), b = this._b ||= new T.Quaternion(), p = this._p ||= new T.Vector3();
    for (const l of layers) {
      const loud = l.weight > 0.1 ? l.voices.filter(v => v.w > 0.15).sort((x, y) => y.w - x.w).slice(0, 2) : [];
      if (loud.length < 2 || loud[0].clip === loud[1].clip) continue;
      const [A, B] = loud.map(v => this.clips.get(v.clip).src);
      for (const i of A.tracks.keys()) {
        if (!perf.rig.partOf[i] || !A.tracks.get(i).quaternion || !B.tracks.get(i)?.quaternion) continue;
        perf._read(A, i, loud[0].at, a, p); perf._read(B, i, loud[1].at, b, p);
        const angle = a.angleTo(b) * DEG;
        if (angle < APART || angle <= (out.get(i)?.value || 0)) continue;
        out.set(i, { kind: 'flip', part: perf.rig.partOf[i], bone: perf.names[i], from: t, to: t, when: t, value: angle, limit: APART, unit: '°',
          text: `${spoken(perf.names[i])}: в двух клипах повёрнута на ${says(angle)}° по-разному, на переходе может крутануться не в ту сторону` });
      }
    }
  }

  /** Why the feet do not keep up in a blend: a long clip that stands is mixed into the steps, and the engine takes the mean of their lengths. */
  _drawn(c) {
    const m = this.machine(c.params);
    for (const b of c.begins) m.enter(b.layer, b.state, b.at);
    const { state } = m.layers[c.layer].now, long = v => this.lengths[v.clip].length / Math.abs(v.rate || 1), all = voices(state.motion, m.params).filter(v => v.w > 0.03);
    const steps = all.filter(v => this.clips.get(v.clip)?.pace > 0), rest = all.filter(v => !steps.includes(v)).sort((a, b) => b.w * long(b) - a.w * long(a)), sum = steps.reduce((s, v) => s + v.w, 0);
    if (!steps.length || !rest.length) return null;
    const own = steps.reduce((s, v) => s + v.w * long(v), 0) / sum, now = m.lengthOf(state), s1 = v => v.toFixed(1).replace('.', ',');
    return now < DRAWN * own ? null : { root: `${state.id}|${rest[0].clip}`,
      why: `такт смеси ${s1(now)} с, а у самих шагов ${s1(own)} с: их растягивает стоящий клип «${rest[0].clip}» длиной ${s1(long(rest[0]))} с, поэтому стопы отстают от тела` };
  }

  /** When in its round a foot of a clip stands and how long: { limb: { at, stands } }, shares; for a clip in which every foot steps once a round. */
  _beat(key) {
    const { steps, length, pace } = this.clips.get(key) || {}, out = {};
    if (!(pace > 0)) return null;
    for (const limb of new Set(steps.map(g => g.limb))) {
      const own = steps.filter(g => g.limb === limb), sum = [0, 0];
      // one step may be told as two pieces, at the end of the round and at its beginning: the middle is taken on a circle
      for (const g of own) for (let k = 0; k <= 8; k += 1) { const a = 2 * Math.PI * (g.from + (g.to - g.from) * k / 8) / length, w = g.to - g.from; sum[0] += Math.cos(a) * w; sum[1] += Math.sin(a) * w; }
      const long = own.reduce((s, g) => s + g.to - g.from, 0);
      if (Math.hypot(...sum) < 0.35 * 9 * long) return null;  // two steps a round, or it hardly leaves the floor
      out[limb] = { at: (Math.atan2(sum[1], sum[0]) / (2 * Math.PI) + 1) % 1, stands: long / length };
    }
    return Object.keys(out).length > 1 ? out : null;
  }

  /** Why the feet slide where two walks meet: they step at different moments of the round, or stand for different shares of it. */
  _unstep(c) {
    const m = this.machine(c.params);
    for (const b of c.begins) m.enter(b.layer, b.state, b.at);
    const [a, b] = voices(m.layers[c.layer].now.state.motion, m.params).filter(v => v.w > 0.15 && (v.rate ?? 1) > 0).sort((x, y) => y.w - x.w), A = a && this._beat(a.clip), B = b && this._beat(b.clip);
    if (!A || !B) return null;
    const around = v => ((v % 1) + 1.5) % 1 - 0.5, both = Object.keys(A).filter(k => k in B), by = both.map(k => (B[k].at - (b.offset || 0)) - (A[k].at - (a.offset || 0)));
    // the mean on a circle: half a round later and half a round earlier are one thing
    const mean = Math.atan2(by.reduce((s, v) => s + Math.sin(2 * Math.PI * v), 0), by.reduce((s, v) => s + Math.cos(2 * Math.PI * v), 0)) / (2 * Math.PI);
    // the feet have to agree on it: otherwise the walks differ in more than their beat
    if (by.length < 2 || by.some(v => Math.abs(around(v - mean)) > 0.1)) return null;
    if (Math.abs(mean) < OUT_OF_STEP) {
      const [p, q] = [A, B].map(x => both.reduce((s, k) => s + x[k].stands, 0) / both.length);
      return Math.abs(p - q) < LONGER ? null : { why: `шаги идут в такт, но опора разная: в «${a.clip}» стопа стоит ${says(p * 100)} % круга, в «${b.clip}» — ${says(q * 100)} %, и между ними она проскальзывает; помогает клип с промежуточной скоростью или дотягивание стоп в игре` };
    }
    if (Math.abs(mean) > 0.5 - OUT_OF_STEP) return { why: `«${a.clip}» и «${b.clip}» начинают шаг с разных ног: одна стопа встаёт, когда в другом клипе встаёт другая; сдвинь начало одного из них на половину круга` };
    return { why: `шаги идут не в такт: в «${b.clip}» стопы встают на ${says(Math.abs(mean) * 100)} % круга ${mean > 0 ? 'позже' : 'раньше'}, чем в «${a.clip}»; сдвинь начало одного из клипов на столько же` };
  }

  /** Why the feet are dragged on a passage: the clip stands, and the code of the game is already carrying the figure. */
  _carried(c) {
    const { haste } = this, v = haste && Math.hypot(...(haste.y ? [c.params[haste.x] || 0, c.params[haste.y] || 0] : [c.params[haste.x] || 0]));
    if (!(v > STANDS)) return null;
    const m = this.machine(c.params);
    for (const b of c.begins) m.enter(b.layer, b.state, b.at);
    const [still] = m.now()[c.layer].voices.slice().sort((a, b) => b.w - a.w);
    if (!still || this.clips.get(still.clip).pace > 0) return null;
    return { why: `клип «${still.clip}» стоит на месте, а фигуру уже везёт со скоростью ${v.toFixed(1).replace('.', ',')} м/с; если в игре она в этот миг ещё стоит, места нет` };
  }

  /** Why the figure is pulled aside on a passage: one of its clips has walked away from its place and the other has not. */
  _pulled(c) {
    const { T, perf } = this, [call] = c.calls, m = this.machine(c.params), pose = new GraphPose(T, perf, this.clips);
    for (const b of c.begins) m.enter(b.layer, b.state, b.at);
    m.tick(call.at);
    const loud = () => m.now()[c.layer].voices.slice().sort((a, b) => b.w - a.w)[0], at = v => { pose.pose([{ weight: 1, voices: [{ ...v, w: 1, goes: 0 }] }], false); return perf.bones[perf.rig.hips].getWorldPosition(new T.Vector3()).setY(0); };
    const from = loud();
    m.enter(call.layer, call.state, call.how?.offset || 0);
    const to = loud();
    if (!from || !to || perf.rig.hips < 0) return null;
    const [a, b] = [at(from), at(to)], way = a.distanceTo(b), home = perf.restWorld[perf.rig.hips].clone().setY(0), gone = a.distanceTo(home) > b.distanceTo(home) ? from : to, still = gone === from ? to : from;
    return way < AWAY * perf.height ? null : { why: `в клипе «${gone.clip}» тело уходит на ${way.toFixed(1).replace('.', ',')} м от того места, где оно в клипе «${still.clip}»: за переход фигуру протягивает на это расстояние` };
  }

  /** A case played and looked over: { …the case, clip, seconds, found: what came of the passage, had: how many findings the clips had by themselves,
   *  why: what makes it so, when it can be told, root: the name of a reason many cases may share }. */
  async run(c) {
    const { clip, seconds, apart, heard, off } = await this.play(c), { one, found } = this._look({ base: this.perf.source(clip), strips: new Map(), face: null }, FPS, false);
    const [from, to] = c.watch || [0, seconds], all = [...found.filter(m => m.to >= from && m.from <= to && !(off && FLOOR.has(m.kind))), ...apart.values(), ...await this._skin(one, from, to, 5)];
    const before = [...heard].flatMap(k => this.clips.get(k).found);
    // one that the clip has too but far worse here is news as well
    const news = all.filter(m => !before.some(b => same(b, m) && grave(m) < 1.5 * grave(b)));
    news.sort((a, b) => grave(b) - grave(a));
    return { ...c, clip, seconds, off, heard: [...heard], found: news, had: all.length - news.length, ...(news.length ? this._why(c, news[0].kind) : null) };
  }
  _why(c, kind) {
    if (c.kind === 'blend') return (kind === 'slide' && this._drawn(c)) || (FLOOR.has(kind) ? this._unstep(c) : null);  // legs out of step hang straight in the middle: the foot goes under the floor too
    if (!c.calls.length || !['slide', 'jump'].includes(kind)) return null;
    return this._pulled(c) || (kind === 'slide' ? this._carried(c) : null);
  }
}

/** Clips of one figure one after another, each cut to the next within a frame: { clip, from: [where each begins] }. */
export function oneAfterAnother(T, perf, clips) {
  const from = [], rest = new Map(perf.bones.flatMap((b, i) => [[`${b.name}.quaternion`, perf.rest[i].q.toArray()], [`${b.name}.position`, perf.rest[i].p.toArray()]]));
  let end = 0;
  for (const c of clips) { from.push(end); end += c.duration + 1 / FPS; }
  const made = new Map(clips.flatMap(c => c.tracks.map(t => [t.name, t]))), tracks = [...made].map(([name, like]) => {
    const size = like.getValueSize(), times = [], values = [], still = rest.get(name) || new Array(size).fill(0);
    clips.forEach((c, n) => { const own = c.tracks.find(t => t.name === name); if (own) { own.times.forEach(t => times.push(from[n] + t)); values.push(...own.values); } else { times.push(from[n], from[n] + c.duration); values.push(...still, ...still); } });
    return new like.constructor(name, times, values);
  });
  return { clip: new T.AnimationClip('places', end - 1 / FPS, tracks), from };
}
export { FPS };
