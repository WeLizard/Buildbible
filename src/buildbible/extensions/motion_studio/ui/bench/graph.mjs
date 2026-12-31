// The animator of a game played without its engine: which clips sound at a moment, at what second and how strong. The
// graph comes from `engine_graph.py`; the laws are those of the engine: a state keeps its time in shares of its own
// length, clips of a blend tree share that time, a transition goes evenly from one state to the other, one broken off
// half-way goes on from the pose it was broken off in. No pictures and no bones here: `blend.mjs` makes a pose of it.

const EPS = 1e-6;
const clamp = v => Math.min(1, Math.max(0, v));
const angle = (a, b) => (Math.hypot(...a) < EPS || Math.hypot(...b) < EPS ? 0 : Math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]));

// ---- blend trees ---------------------------------------------------------------------------------------------------

function line(parts, x) {
  const w = parts.map(() => 0), last = parts.length - 1;
  if (x <= parts[0].at) w[0] = 1;
  else if (x >= parts[last].at) w[last] = 1;
  else {
    const b = parts.findIndex(p => p.at > x), a = b - 1, k = (x - parts[a].at) / (parts[b].at - parts[a].at);
    w[a] = 1 - k; w[b] = k;
  }
  return w;
}

/** Every point has a strength of its own that falls to nothing at each of its neighbours; `directional` measures the way to a
 *  neighbour by the turn and by the length apart, so a turn between two clips keeps the pace. */
function bands(parts, o, polar) {
  const w = parts.map((p, i) => parts.reduce((least, q, j) => {
    if (i === j) return least;
    let to = [q.at[0] - p.at[0], q.at[1] - p.at[1]], at = [o[0] - p.at[0], o[1] - p.at[1]];
    if (polar) {
      const li = Math.hypot(...p.at), lj = Math.hypot(...q.at), lo = Math.hypot(...o), mid = (li + lj) / 2 || 1;
      let side = angle(p.at, q.at), own = angle(p.at, o);
      if (li < EPS) { side = angle(o, q.at); own = 0; } else if (lj < EPS) { side = angle(p.at, o); own = side; } else if (lo < EPS) own = side;
      to = [side * 2, (lj - li) / mid]; at = [own * 2, (lo - li) / mid];
    }
    const far = to[0] * to[0] + to[1] * to[1];
    return far < EPS ? least : Math.min(least, clamp(1 - (to[0] * at[0] + to[1] * at[1]) / far));
  }, 1));
  return share(w, parts, o);
}

function share(w, parts, o) {
  const sum = w.reduce((a, b) => a + b, 0);
  if (sum > EPS) return w.map(v => v / sum);
  const far = parts.map(p => Math.hypot(p.at[0] - o[0], p.at[1] - o[1])), i = far.indexOf(Math.min(...far));
  return w.map((_, k) => (k === i ? 1 : 0));
}

/** One clip a direction: the nearest on either side of the point take it between them by where it stands in the triangle of the two and the
 *  middle. What is left is the clip of the middle, and without one every clip gets an even share of it: so the engine does. */
function simple(parts, o) {
  const w = parts.map(() => 0), mid = parts.findIndex(p => Math.hypot(...p.at) < EPS);
  let rest = 1;
  if (Math.hypot(...o) >= EPS) {
    const best = [null, null];
    parts.forEach((p, i) => {
      const far = Math.hypot(...p.at);
      if (far < EPS) return;
      const [x, y] = [p.at[0] / far, p.at[1] / far], near = x * o[0] + y * o[1], side = x * o[1] - y * o[0] > 0 ? 0 : 1;
      if (!best[side] || near > best[side].near) best[side] = { i, near };
    });
    if (best[0] && best[1]) {
      const [a, b] = best.map(s => parts[s.i].at), d = b[1] * a[0] - b[0] * a[1];
      let [p, q] = Math.abs(d) < EPS ? [0, 0] : [(b[1] * o[0] - b[0] * o[1]) / d, (a[0] * o[1] - a[1] * o[0]) / d];
      rest = 1 - p - q;
      if (rest < 0) { p /= p + q; q = 1 - p; rest = 0; } else if (rest > 1) { rest = 1; p = 0; q = 0; }
      w[best[0].i] = p; w[best[1].i] = q;
    }
  }
  if (mid >= 0) w[mid] = rest; else parts.forEach((_, i) => { w[i] += rest / parts.length; });
  return w;
}

/** How strong every part of a blend tree is at these values of the parameters. */
export function weights(tree, params) {
  const { parts } = tree, x = Number(params[tree.x] ?? 0), y = Number(params[tree.y] ?? 0);
  if (tree.blend === 'direct') return parts.map(p => Math.max(0, Number(params[p.by] ?? 0)));
  if (parts.length === 1) return [1];
  if (tree.blend === 'line') return line(parts, x);
  return tree.blend === 'simple' ? simple(parts, [x, y]) : bands(parts, [x, y], tree.blend === 'directional');
}

/** Every clip of a motion, sounding or not. */
export const clipsOf = motion => (motion?.clip ? [motion.clip] : (motion?.parts || []).flatMap(p => clipsOf(p.motion)));
/** The clips of a motion that sound: [{ clip, w, rate, offset }]. */
export function voices(motion, params, w = 1, rate = 1, offset = 0) {
  if (!motion || w <= EPS) return [];
  if (motion.clip) return [{ clip: motion.clip, w, rate, offset }];
  const own = weights(motion, params);
  return motion.parts.flatMap((p, i) => voices(p.motion, params, w * own[i], rate * (p.rate || 1), offset + (p.offset || 0)));
}

// ---- the machine ---------------------------------------------------------------------------------------------------

/** `clips`: key → { length: seconds, loop }. */
export class Machine {
  constructor(graph, clips) {
    Object.assign(this, { graph, clips, auto: true });
    this.params = Object.fromEntries(Object.entries(graph.parameters).map(([k, p]) => [k, p.value]));
    this.layers = graph.layers.map(l => ({ of: l, weight: l.weight, states: new Map(l.states.map(s => [s.id, s])), now: null, next: null }));
    this.layers.forEach(l => this.enter(l, l.of.first || l.of.states[0]?.id));
  }

  /** A state of a layer by its number or its name. */
  state(layer, id) { const l = this._layer(layer); return l.states.get(String(id)) || l.of.states.find(s => s.name === id) || null; }
  _layer(l) { return typeof l === 'object' ? l : typeof l === 'number' ? this.layers[l] : this.layers.find(x => x.of.name === l); }

  set(name, value) { if (!(name in this.params)) throw new Error(`в аниматоре нет параметра «${name}»; есть: ${Object.keys(this.params).join(', ') || 'ни одного'}`); this.params[name] = value; }

  /** Seconds one round of a state lasts at the present parameters, before its own speed. */
  lengthOf(state) {
    const all = voices(state?.motion, this.params), sum = all.reduce((s, v) => s + v.w, 0);
    return all.length ? Math.max(1e-3, all.reduce((s, v) => s + v.w * this.clips[v.clip].length / Math.abs(v.rate || 1), 0) / sum) : 1;
  }
  /** Shares of its length a state goes by in a second. */
  pace(state) { return (state.speed ?? 1) * (state.speedBy ? Number(this.params[state.speedBy] ?? 1) : 1) / this.lengthOf(state); }

  /** Seconds a whole round of a state takes at its own speed. One whose speed is nothing stands: it is counted at a twentieth. */
  roundOf(state) { const long = this.lengthOf(state); return Math.min(long / 0.05, 1 / Math.max(EPS, Math.abs(this.pace(state)))); }

  /** Stand in a state at once, `at` — the share of it already gone. Its cycle offset is not counted in it: it only says which moment of
   *  the clips sounds then, however the state was entered. */
  enter(layer, id, at = 0) {
    const l = this._layer(layer), state = this.state(l, id);
    l.next = null;
    l.now = state ? { state, at: at || 0 } : null;
  }

  /** Begin to pass: `how` — { seconds | share, offset } of an arrow or of a call from the code. */
  pass(layer, id, how = {}) {
    const l = this._layer(layer), state = this.state(l, id);
    if (!state) throw new Error(`в слое «${l.of.name}» нет состояния «${id}»`);
    const from = l.next ? { mix: [l.now, l.next.side], k: l.next.k } : l.now;  // broken off half-way it stands still as it was
    const long = how.seconds ?? (how.share ?? 0) * (l.now?.state ? this.roundOf(l.now.state) : 1);
    const side = { state, at: how.offset ?? 0 };
    if (long <= EPS || !from) { l.now = side; l.next = null; return; }
    l.now = from.mix ? freeze(this, from) : from;
    l.next = { side, k: 0, long, by: how };
  }

  _meets(t) {
    return t.when.every(({ param, is, value }) => {
      const v = this.params[param];
      return is === 'yes' ? Boolean(v) : is === 'no' ? !v : is === 'over' ? v > value : is === 'under' ? v < value : is === 'is' ? Number(v) === value : Number(v) !== value;
    });
  }
  /** Has the share `exit` of a state been passed between two moments? Less than a whole one it comes round every time. */
  static passed(exit, from, to) { return exit >= 1 ? to >= exit : Math.floor(to - exit) > Math.floor(from - exit) || (from <= EPS && exit <= EPS); }

  _choose(l, list, side, was) {
    return list.find(t => (t.itself || !side || t.to !== side.state?.id) && (t.exit !== null || t.when.length) && (t.exit === null || (was !== null && Machine.passed(t.exit, was, side.at))) && this._meets(t));
  }
  _take(l, t) {
    t.when.forEach(c => { if (this.graph.parameters[c.param]?.type === 'trigger') this.params[c.param] = false; });
    this.pass(l, t.to === 'exit' ? l.of.first : t.to, t);
  }

  /** Move on by `dt` seconds. */
  tick(dt) {
    for (const l of this.layers) {
      if (!l.now) continue;
      const was = l.now.at ?? null, on = side => { if (side.state) side.at += dt * this.pace(side.state); };
      on(l.now);
      if (l.next) {
        const began = l.next.side.at;
        on(l.next.side);
        l.next.k = Math.min(1, l.next.k + dt / l.next.long);
        if (l.next.k >= 1 - EPS) { l.now = l.next.side; l.next = null; if (this.auto) this._look(l, began); continue; }
        if (this.auto) this._breakOff(l, was, began);
      } else if (this.auto) this._look(l, was);
    }
  }
  _look(l, was) { const t = this._choose(l, l.of.any, l.now, was) || (l.now.state && this._choose(l, l.now.state.to, { ...l.now, state: null, at: l.now.at }, was)); if (t) this._take(l, t); }
  _breakOff(l, was, began) {
    const by = l.next.by, any = l.of.any.filter(t => t !== by && t.to !== l.next.side.state.id), sources = (by.breaks || '').split(',').filter(Boolean);
    let t = this._choose(l, any, l.now.state ? l.now : l.next.side, was);
    for (const s of sources) {
      if (t) break;
      const side = s === 'from' ? l.now : l.next.side;
      let list = side.state?.to || [];
      if (s === 'from') { list = list.filter(x => x !== by); if (by.ordered && side.state?.to.includes(by)) list = side.state.to.slice(0, side.state.to.indexOf(by)); }
      t = this._choose(l, list, { ...side, state: null }, s === 'from' ? was : began);
    }
    if (t) this._take(l, t);
  }

  /** What sounds in a side of a transition: [{ clip, w, at: seconds in the clip }]. */
  _side(side) {
    if (!side) return [];
    if (side.still) return side.still;
    if (side.mix) return [...this._side(side.mix[0]).map(v => ({ ...v, w: v.w * (1 - side.k) })), ...this._side(side.mix[1]).map(v => ({ ...v, w: v.w * side.k }))];
    return voices(side.state.motion, this.params).map(v => {
      const { length, loop } = this.clips[v.clip], far = side.at + (side.state.offset || 0) + v.offset, x = loop ? far - Math.floor(far) : clamp(far);
      return { clip: v.clip, w: v.w, at: (v.rate < 0 ? 1 - x : x) * length, goes: loop || far < 1 ? this.pace(side.state) * length * Math.sign(v.rate || 1) : 0 };
    });
  }

  /** What sounds now, layer by layer from below: [{ name, weight, adds, mask, voices, title }]. */
  now() {
    return this.layers.map(l => ({ name: l.of.name, weight: l.weight, adds: l.of.adds, mask: l.of.mask,
      voices: l.next ? this._side({ mix: [l.now, l.next.side], k: l.next.k }) : this._side(l.now), passes: l.next ? l.next.k : null }));
  }
}

/** The pose a broken transition is left in: the clips stand where they were. */
function freeze(machine, side) { return { still: machine._side(side).map(v => ({ ...v, goes: 0 })) }; }
