// The game set played the way a game plays it: one state passes into another over a short crossfade, the figure really
// goes over the floor and turns, what is made once leads on by itself. Every state is posed by the same performer as
// everything else on the bench, so its face, pins and corrections stay. No screen here: node tests run the same code.
// three.js comes from the caller.
import { goesRound, isPause, passage } from './states.mjs';
import { inStep, lengthOf } from './take.mjs';
import { volumeOf } from './volume.mjs';
import { Page } from './blend.mjs';
import { Rope, RATE } from './springs.mjs';

const ease = x => { const k = Math.min(1, Math.max(0, x)); return k * k * (3 - 2 * k); };
const TURNS = 20 * Math.PI / 180, ASKEW = 30 * Math.PI / 180;  // less than this is a sway of the pelvis, not a way it goes
const REST = [3.5, 6.5];  // seconds a figure stands before it does something by itself

/** Values smoothed over `half` seconds on each side: what is left is the way, what is taken off is the sway. */
function smooth(list, half) {
  return list.map((v, f) => {
    const k = Math.min(half, f, list.length - 1 - f);  // the ends stay where they are
    let sum = 0;
    for (let i = f - k; i <= f + k; i += 1) sum += list[i];
    return sum / (2 * k + 1);
  });
}

/** The way a clip carries the figure over the floor, apart from its pose: { at(t) → [x, z, turn], drift, moves, speed }.
 *  `it`: { sources, doc } as `lay` leaves them; the performer stands at the origin. */
export function wayOf(T, perf, it, round) {
  const length = lengthOf(it), n = Math.max(2, Math.round(length * 30) + 1), hips = perf.bones[perf.rig.hips], p = new T.Vector3();
  if (!hips) return { at: () => [0, 0, 0], drift: [0, 0], moves: false, speed: 0, end: [0, 0, 0] };
  const kept = { cyclic: perf.cyclic, gap: perf.gap, wave: perf.wave }, front = Math.atan2(perf.front.x, perf.front.z), x = [], z = [], turn = [];
  perf.cyclic = perf.repeats(it.sources, length);
  const { pace, floor } = perf.check(it.doc, it.sources, length, it.doc.fps || 30);
  Object.assign(perf, kept);
  for (let f = 0; f < n; f += 1) {
    perf.pose(length * f / (n - 1), it.doc, it.sources, false);
    hips.getWorldPosition(p);
    const v = perf.facing();
    let a = Math.atan2(v.x, v.z) - front;
    if (f) a += Math.round((turn[f - 1] - a) / (2 * Math.PI)) * 2 * Math.PI; else a -= Math.round(a / (2 * Math.PI)) * 2 * Math.PI;
    x.push(p.x); z.push(p.z); turn.push(a);
  }
  const line = list => list.map((v, f) => list[0] + (list[n - 1] - list[0]) * f / (n - 1)), half = 6;
  const turns = Math.abs(turn[n - 1] - turn[0]) >= TURNS, begins = Math.abs(turn[0]) >= ASKEW ? turn[0] : 0;
  const goes = Math.hypot(x[n - 1] - x[0], z[n - 1] - z[0]), straight = round && !turns;
  // a straight walk goes where it goes, whichever way the pelvis is turned on its first frame
  const aim = Math.atan2(x[n - 1] - x[0], z[n - 1] - z[0]) - front, off = a => Math.atan2(Math.sin(a), Math.cos(a));
  const heads = straight && goes > 0.3 * perf.height * length && Math.abs(off(aim - turn[0])) < Math.PI / 3 ? off(aim) : begins;
  const way = [straight ? line(x) : smooth(x, half), straight ? line(z) : smooth(z, half),
    turns ? smooth(turn, half).map(v => v - turn[0] + begins) : turn.map(() => heads)];
  const drift = pace > 0 ? [-floor[0], -floor[2]] : [0, 0];
  return {
    at(t) { const f = Math.min(1, Math.max(0, t / length)) * (n - 1), a = Math.floor(f), b = Math.min(n - 1, a + 1), k = f - a; return way.map(l => l[a] + (l[b] - l[a]) * k); },
    drift, moves: pace > 0 || goes > 0.15 * perf.height, speed: Math.max(pace, goes / Math.max(length, 1e-3)), end: way.map(l => l[n - 1] - l[0]),
  };
}

export class Animator {
  constructor(T, perf) {
    Object.assign(this, { T, perf, states: [], clips: new Map(), layers: [], next: '', says: '', fade: 0.2, chain: true, pauses: true, lastPause: '', waits: null, meet: new Map(), rope: null, owed: 0, speed: 0 });
    this.place = { x: 0, z: 0, turn: 0 };
    this.root = { p: perf.root.position.clone(), q: perf.root.quaternion.clone() };
    const { hips } = perf.rig, above = new Set();
    for (let i = hips; i >= 0 && perf.parentOf[i] >= 0;) { i = perf.parentOf[i]; above.add(i); }
    // Everything that hangs on the floor itself, not on another moving bone: it goes with the figure as a whole.
    this.above = [...above];
    this.free = hips < 0 ? [] : perf.bones.map((_, i) => i).filter(i => !above.has(i) && (perf.parentOf[i] < 0 || above.has(perf.parentOf[i])));
    this.above.forEach(i => { perf.bones[i].position.copy(perf.rest[i].p); perf.bones[i].quaternion.copy(perf.rest[i].q); });
    perf.root.updateMatrixWorld(true);
    this.under = new Map(this.free.map(i => { const p = perf.bones[i].parent; return [i, { m: p.matrixWorld.clone().invert(), q: p.getWorldQuaternion(new T.Quaternion()).invert() }]; }));
    this.pages = [new Page(T, perf), new Page(T, perf)];
    this.v = new T.Vector3(); this.q = new T.Quaternion(); this.Y = new T.Vector3(0, 1, 0);
  }

  get ready() { return new Set(this.clips.keys()); }
  get now() { const l = this.layers.at(-1); return l && !this.held ? l.id : ''; }
  get time() { return this.layers.at(-1)?.t || 0; }
  get length() { return this.layers.at(-1)?.clip.length || 0; }

  /** The clip of a state, laid on this figure by `lay` (take.mjs): { sources, doc }. */
  learn(state, it) {
    this._home();
    const round = goesRound(state), kept = { springs: this.perf.springs, autos: this.perf.autos };
    Object.assign(this.perf, { springs: null, autos: null });
    const clip = { id: state.id, it, round, length: lengthOf(it), way: wayOf(this.T, this.perf, it, round) };
    this.clips.set(state.id, clip);
    this.layers.filter(l => l.id === state.id).forEach(l => { l.clip = clip; l.t = Math.min(l.t, clip.length); });
    Object.assign(this.perf, kept);
    this.meet.clear();
    if (this.layers.length) this.pose();
  }
  forget(id) { this.clips.delete(id); this.layers = this.layers.filter(l => l.id !== id); if (this.layers[0]) this.layers[0].w = 1; if (this.next === id) this.next = ''; this.held = this.held && this.layers.length === 2; }

  /** The physics of the character in real time, for clips that go to the game without the swing. */
  setPhysics(physics) { const rope = physics ? new Rope(this.perf, physics) : null; this.rope = rope?.empty ? null : rope; }

  /** What the player, a key or a press on the scheme asks for: through a start or a stop when the set has them. */
  ask(id, chain = this.chain) {
    if (!this.clips.has(id)) return false;
    const { play, next, says } = passage(this.states, id, this.now, this.ready, chain);
    this.go(play);
    Object.assign(this, { next, says });
    return true;
  }

  /** Pass into a state at once. */
  go(id) {
    const clip = this.clips.get(id), last = this.layers.at(-1);
    if (!clip) return;
    this.waits = null; this.next = ''; this.says = '';
    if (isPause(id)) this.lastPause = id;
    if (this.held) { this.layers = [this.layers[this.layers[1].w > 0.5 ? 1 : 0]]; this.layers[0].w = 1; this.held = false; }
    if (last?.id === id && clip.round) return;
    const soft = isPause(id) || isPause(last?.id) ? Math.max(this.fade, 0.32) : this.fade, fade = Math.min(soft, clip.length * 0.45);
    // from a walk into a run the legs go on from where they are, not from the first frame
    const step = last && last.clip.round && clip.round && last.clip.way.moves && clip.way.moves ? this._step(last.clip, clip) : null;
    // starts and stops made on the spot take their speed from the state beside them
    const near = !clip.way.moves && /_start$/i.test(id) ? ['walk', 'jog', 'run', 'sprint'].map(k => this.clips.get(k)).find(c => c && id.startsWith(c.id)) : null;
    const push = near ? [0, near.way.speed] : !clip.way.moves && /_stop$/i.test(id) ? [last?.clip.way.speed || 0, 0] : null;
    this.layers.push({ id, clip, t: step ? (step.from + last.t * step.rate) % clip.length : 0, rate: 1, fade, w: this.layers.length ? 0 : 1, push });
    if (this.layers.length > 4) this.layers.splice(0, this.layers.length - 4);
  }

  _step(a, b) {
    const key = `${a.id}>${b.id}`;
    if (!this.meet.has(key)) {
      const { perf } = this, kept = { cyclic: perf.cyclic, gap: perf.gap };
      perf.cyclic = true;
      this.meet.set(key, inStep({ perf, sources: a.it.sources, doc: a.it.doc }, b.it.sources.base));
      Object.assign(perf, kept);
    }
    return this.meet.get(key);
  }

  /** Two states at once, `w` of the second: how a half of a walk and a half of a run look together. Their steps are kept
   *  together when both go round. */
  mix(a, b, w) {
    const A = this.clips.get(a), B = this.clips.get(b);
    if (!A || !B) return;
    const same = this.held && this.layers[0].id === a && this.layers[1].id === b, step = A.round && B.round && A !== B ? this._step(A, B) : null;
    if (!same) this.layers = [{ id: a, clip: A, t: 0, rate: 1, fade: 0, w: 1 }, { id: b, clip: B, t: step ? step.from : 0, rate: 1, fade: 0, w }];
    Object.assign(this, { held: true, next: '', says: '', waits: null });
    this.layers[1].w = w;
    if (step) { const pace = 1 + (1 / step.rate - 1) * w; this.layers[0].rate = pace; this.layers[1].rate = pace * step.rate; }
  }

  /** The figure is put back where it began. */
  back() { this.place = { x: 0, z: 0, turn: 0 }; this.rope?.reset(); }
  stop() { this.layers = []; this.held = false; this.next = ''; this.says = ''; this.back(); this._home(); }

  /** Move on by `dt` seconds. */
  step(dt) {
    if (!this.layers.length) return;
    let way = null, once = false;
    for (const l of this.layers) {
      const { clip } = l, from = l.t, d = dt * l.rate, now = clip.way.at(from);
      l.t += d;
      let laps = 0;
      if (clip.round) while (l.t >= clip.length) { l.t -= clip.length; laps += 1; } else l.t = Math.min(l.t, clip.length);
      const to = clip.way.at(l.t), gone = clip.round ? d : l.t - from;
      const x = to[0] - now[0] + laps * clip.way.end[0] + clip.way.drift[0] * gone, z = to[1] - now[1] + laps * clip.way.end[1] + clip.way.drift[1] * gone;
      const c = Math.cos(now[2]), s = Math.sin(now[2]), own = [x * c - z * s, x * s + z * c, to[2] - now[2] + laps * clip.way.end[2]];  // in the figure's own bearing
      if (l.push) { const v = (l.push[0] + (l.push[1] - l.push[0]) * ease(l.t / clip.length)) * dt; own[0] += this.perf.front.x * v; own[1] += this.perf.front.z * v; }
      if (l.fade) { l.w = Math.min(1, l.w + dt / l.fade); if (l.w >= 1) l.fade = 0; }
      const w = this._share(l);
      // a turn made once counts whole while it comes in and fades: a quarter of a circle stays a quarter
      way = way ? [way[0] + (own[0] - way[0]) * w, way[1] + (own[1] - way[1]) * w, way[2] * (once ? 1 : 1 - w) + own[2] * (clip.round ? w : 1)] : own;
      once = !clip.round;
    }
    const full = this.held ? -1 : this.layers.findLastIndex(l => l.w >= 1);
    if (full > 0) this.layers.splice(0, full);
    const { place } = this, c = Math.cos(place.turn), s = Math.sin(place.turn);
    place.x += way[0] * c + way[1] * s; place.z += way[1] * c - way[0] * s; place.turn += way[2];
    if (dt > 0) this.speed += (Math.hypot(way[0], way[1]) / dt - this.speed) * Math.min(1, dt * 8);
    this.owed += dt;
    this._lead(dt);
  }
  _share(l) { return this.held || !l.fade ? l.w : ease(l.w); }

  /** What comes by itself: the state after one made once, and a living pause of a figure that stands. */
  _lead(dt) {
    const top = this.layers.at(-1);
    if (this.held) { if (this.layers.some(l => !l.clip.round && l.t >= l.clip.length)) this.layers.forEach(l => { l.t = 0; }); return; }  // both from the start again
    if (!top.clip.round) {
      const early = Math.min(this.fade, top.clip.length * 0.3);
      if (top.t < top.clip.length - early || top.fade) return;
      if (this.next && this.clips.has(this.next)) this.ask(this.next, false);
      return;
    }
    if (top.id !== 'idle' || !this.pauses || top.fade) return;
    const list = [...this.clips.keys()].filter(isPause), other = list.length > 1 ? list.filter(id => id !== this.lastPause) : list;
    if (!list.length) return;
    if (this.waits === null) this.waits = REST[0] + Math.random() * (REST[1] - REST[0]);  // just come to rest
    this.waits -= dt;
    if (this.waits > 0) return;
    this.ask(other[Math.floor(Math.random() * other.length)], false);
    this.next = 'idle';
  }

  _home() {
    const { root } = this.perf;
    root.position.copy(this.root.p); root.quaternion.copy(this.root.q);
    root.updateMatrixWorld(true);
  }

  /** The pose of one state apart from its way over the floor, on a page. */
  _read(l, page) {
    const { perf, v } = this, { it, way } = l.clip, [x, z, turn] = way.at(l.t), back = this.q.setFromAxisAngle(this.Y, -turn);
    perf.pose(l.t, it.doc, it.sources, false, false);  // helper bones and corrective shapes are counted from the mixture, as in the game
    page.read();
    for (const i of this.free) {
      const to = page.bones[i];
      perf.bones[i].getWorldPosition(v); to.p.set(v.x - x, v.y, v.z - z).applyQuaternion(back);
      perf.bones[i].getWorldQuaternion(to.q).premultiply(back);
    }
  }

  /** Set the skeleton to the present moment. */
  pose() {
    const { perf, pages: [sum, one], layers } = this;
    if (!layers.length) return false;
    Object.assign(perf, { springs: null, autos: null });
    this._home();
    const volume = [];
    layers.forEach((l, k) => {
      const w = k ? this._share(l) : 1;
      if (k && w <= 0) return;
      this._read(l, k ? one : sum);
      if (k) sum.under(one, w);
      for (const s of volume) s.weight *= 1 - w;
      for (const s of volumeOf(l.clip.it.doc)) volume.push({ ...s, weight: s.weight * w });
    });
    for (const i of this.free) { const u = this.under.get(i), to = sum.bones[i]; to.p.applyMatrix4(u.m); to.q.premultiply(u.q); }
    for (const i of this.above) { sum.bones[i].p.copy(perf.rest[i].p); sum.bones[i].q.copy(perf.rest[i].q); }
    sum.wear();
    const { x, z, turn } = this.place, { root } = perf, round = this.q.setFromAxisAngle(this.Y, turn);
    root.position.copy(this.root.p).applyQuaternion(round); root.position.x += x; root.position.z += z;
    root.quaternion.copy(this.root.q).premultiply(round);
    root.updateMatrixWorld(true);
    this._swing();
    perf.settle(volume);
    return true;
  }

  _swing() {
    const { rope, perf } = this;
    if (!rope) { this.owed = 0; return; }
    const n = Math.min(6, Math.floor(this.owed * RATE));
    this.owed = n < 6 ? this.owed - n / RATE : 0;
    rope.begin();
    for (let k = 0; k < n; k += 1) rope.step();
    // between two steps of the physics the chains stay as the last step left them
    if (!n) rope.joints.forEach(j => { if (!j.fresh) j.bone.quaternion.multiply(j.turn).normalize(); });
    perf.root.updateMatrixWorld(true);
  }
}
