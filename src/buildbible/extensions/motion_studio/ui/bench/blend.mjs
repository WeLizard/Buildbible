// Poses mixed the way an engine mixes them. A turn is a weighted sum of the turns of the clips, taken to one length again;
// a place and a shape of the face are plain weighted sums. What follows from a pose — helper bones, corrective shapes —
// is not mixed: it is counted from the mixture (`perf.settle`). three.js comes from the caller.
//   Page       — a pose apart from the figure, to mix two states of the game set (`animator.mjs`);
//   GraphPose  — the figure under the animator of a game (`graph.mjs`): clips, blend trees, masked layers, the way it goes.

/** Add `q` with the strength `w` to a sum of turns, on the side of the sum it is nearer to. */
function pour(sum, q, w) {
  const k = sum.dot(q) < 0 ? -w : w;
  sum.set(sum.x + q.x * k, sum.y + q.y * k, sum.z + q.z * k, sum.w + q.w * k);
}
/** `a` gives way to `b` by `w`. */
function toward(a, b, w) {
  const k = a.dot(b) < 0 ? -w : w;
  a.set(a.x * (1 - w) + b.x * k, a.y * (1 - w) + b.y * k, a.z * (1 - w) + b.z * k, a.w * (1 - w) + b.w * k).normalize();
}
const facesOf = perf => [...new Set([...perf.shapes.values()].flat().map(s => s.mesh))];

export class Page {
  constructor(T, perf) {
    this.perf = perf;
    this.bones = perf.bones.map(() => ({ q: new T.Quaternion(), p: new T.Vector3() }));
    this.faces = facesOf(perf).map(mesh => ({ mesh, v: new Float32Array(mesh.morphTargetInfluences.length) }));
  }
  /** Take the pose the figure is in. */
  read() {
    this.perf.bones.forEach((b, i) => { this.bones[i].q.copy(b.quaternion); this.bones[i].p.copy(b.position); });
    this.faces.forEach(({ mesh, v }) => v.set(mesh.morphTargetInfluences));
  }
  /** Another pose comes over this one with the strength `w`. */
  under(other, w) {
    this.bones.forEach((s, i) => { toward(s.q, other.bones[i].q, w); s.p.lerp(other.bones[i].p, w); });
    this.faces.forEach(({ v }, k) => { const to = other.faces[k].v; for (let i = 0; i < v.length; i += 1) v[i] += (to[i] - v[i]) * w; });
  }
  /** Put the pose on the figure. */
  wear() {
    this.perf.bones.forEach((b, i) => { b.quaternion.copy(this.bones[i].q).normalize(); b.position.copy(this.bones[i].p); });
    this.faces.forEach(({ mesh, v }) => { for (let i = 0; i < v.length; i += 1) mesh.morphTargetInfluences[i] = v[i]; });
  }
}

/** The figure under the animator of a game. `clips`: key → { src: what `perf.source` has read, way: { at(t) → [x, z, turn] } |
 *  null, drift: [x, z] } — where the clip carries the figure by itself and how the floor goes back under it, metres. */
export class GraphPose {
  constructor(T, perf, clips) {
    Object.assign(this, { T, perf, clips, place: { x: 0, z: 0, turn: 0 }, masks: new Map() });
    this.sum = perf.bones.map(() => ({ q: new T.Quaternion(), p: new T.Vector3() }));
    this.own = perf.bones.map(() => ({ q: new T.Quaternion(0, 0, 0, 0), p: new T.Vector3(), kq: 0, kp: 0 }));
    this.faces = facesOf(perf).map(mesh => ({ mesh, sum: new Float32Array(mesh.morphTargetInfluences.length), own: new Float32Array(mesh.morphTargetInfluences.length), k: 0 }));
    this.q = new T.Quaternion(); this.p = new T.Vector3(); this.q0 = new T.Quaternion(); this.p0 = new T.Vector3();
    const { hips } = perf.rig, above = new Set();
    for (let i = hips; i >= 0 && perf.parentOf[i] >= 0;) { i = perf.parentOf[i]; above.add(i); }
    this.free = hips < 0 ? [] : perf.bones.map((_, i) => i).filter(i => !above.has(i) && (perf.parentOf[i] < 0 || above.has(perf.parentOf[i])));  // what stands on the floor itself
  }

  _allowed(mask) {
    if (!mask) return null;
    if (!this.masks.has(mask)) { const names = new Set(mask); this.masks.set(mask, this.perf.bones.map((b, i) => names.has(this.perf.names[i]) || names.has(b.name))); }
    return this.masks.get(mask);
  }

  /** Go over the floor for `dt` seconds with what sounds in the lowest layer. `by` — [x, z] metres a second when the code of the game
   *  carries the figure and not its clips; a clip with a way of its own goes it all the same. */
  go(layers, dt, by = null) {
    const way = [0, 0, 0], { place, perf } = this;
    for (const v of layers[0]?.voices || []) {
      const { way: own, drift, src } = this.clips.get(v.clip), d = dt * v.goes;
      if (!d && !by) continue;
      if (own) {
        const a = own.at(v.at), end = v.at + d, over = end > src.duration ? own.at(src.duration) : null, b = over ? own.at(end - src.duration) : own.at(Math.max(0, end));
        const x = b[0] - a[0] + (over ? over[0] : 0), z = b[1] - a[1] + (over ? over[1] : 0), c = Math.cos(a[2]), s = Math.sin(a[2]);
        way[0] += v.w * (x * c - z * s); way[1] += v.w * (x * s + z * c); way[2] += v.w * (b[2] - a[2] + (over ? over[2] : 0));
      } else if (by) { way[0] += v.w * by[0] * dt; way[1] += v.w * by[1] * dt; } else if (drift) { way[0] += v.w * drift[0] * d; way[1] += v.w * drift[1] * d; }
    }
    const c = Math.cos(place.turn), s = Math.sin(place.turn);
    place.x += way[0] * c + way[1] * s; place.z += way[1] * c - way[0] * s; place.turn += way[2];
    return Math.hypot(way[0], way[1]) / Math.max(dt, 1e-6) / perf.height;
  }

  /** Set the figure to what sounds now (`Machine.now`). `whole` false — without helper bones and correctives. */
  pose(layers, whole = true) {
    const { perf, sum, own, q, p } = this;
    sum.forEach((s, i) => { s.q.copy(perf.rest[i].q); s.p.copy(perf.rest[i].p); });
    this.faces.forEach(f => f.sum.fill(0));
    layers.forEach((layer, n) => {
      const strength = n ? layer.weight : 1;
      if (strength <= 0 || !layer.voices.length) return;
      if (layer.adds) { this._add(layer, strength); return; }
      own.forEach(o => { o.q.set(0, 0, 0, 0); o.p.set(0, 0, 0); o.kq = 0; o.kp = 0; });
      this.faces.forEach(f => { f.own.fill(0); f.k = 0; });
      const may = this._allowed(layer.mask);
      for (const v of layer.voices) {
        const { src } = this.clips.get(v.clip);
        for (const [i, track] of src.tracks) {
          if (may && !may[i]) continue;
          perf._read(src, i, v.at, q, p);
          if (track.quaternion) { pour(own[i].q, q, v.w); own[i].kq += v.w; }
          if (track.position) { own[i].p.addScaledVector(p, v.w); own[i].kp += v.w; }
        }
        if (!may) for (const f of this.faces) for (const s of src.shapes) if (s.mesh === f.mesh) { const now = s.at.evaluate(v.at); f.k += v.w; for (let i = 0; i < now.length; i += 1) f.own[i] += now[i] * v.w; }
      }
      // what a clip does not move stands at rest in the lowest layer and shows the layer below in the others
      own.forEach((o, i) => {
        if (o.kq > 1e-6) { o.q.normalize(); toward(sum[i].q, o.q, strength * Math.min(1, o.kq)); }
        if (o.kp > 1e-6) sum[i].p.lerp(o.p.divideScalar(o.kp), strength * Math.min(1, o.kp));
      });
      this.faces.forEach(f => { if (f.k > 1e-6) { const w = strength * Math.min(1, f.k); for (let i = 0; i < f.sum.length; i += 1) f.sum[i] += (f.own[i] / f.k - f.sum[i]) * w; } });
    });
    perf.bones.forEach((b, i) => { b.quaternion.copy(sum[i].q); b.position.copy(sum[i].p); });
    this.faces.forEach(({ mesh, sum: v }) => { for (let i = 0; i < v.length; i += 1) mesh.morphTargetInfluences[i] = v[i]; });
    perf.root.updateMatrixWorld(true);
    this._carry();
    if (whole) perf.settle();
  }

  /** A layer that is added: how far its clip is from its own first frame goes over what is below. */
  _add(layer, strength) {
    const { perf, sum, q, p, q0, p0 } = this, may = this._allowed(layer.mask), none = new this.T.Quaternion();
    for (const v of layer.voices) {
      const { src } = this.clips.get(v.clip);
      for (const [i, track] of src.tracks) {
        if (may && !may[i]) continue;
        perf._read(src, i, 0, q0, p0); perf._read(src, i, v.at, q, p);
        if (track.quaternion) { q.premultiply(q0.invert()); sum[i].q.multiply(none.identity().slerp(q, strength * v.w)).normalize(); }
        if (track.position) sum[i].p.addScaledVector(p.sub(p0), strength * v.w);
      }
    }
  }

  /** Put the figure where it has come to. */
  _carry() {
    const { place, perf, T } = this;
    if (!place.x && !place.z && !place.turn) return;
    const round = new T.Quaternion().setFromAxisAngle(new T.Vector3(0, 1, 0), place.turn), at = new T.Vector3(), turn = new T.Quaternion(), up = new T.Quaternion();
    for (const i of this.free) {
      const b = perf.bones[i];
      b.getWorldPosition(at).applyQuaternion(round); at.x += place.x; at.z += place.z;
      b.getWorldQuaternion(turn).premultiply(round);
      b.position.copy(b.parent.worldToLocal(at));
      b.quaternion.copy(b.parent.getWorldQuaternion(up).invert().multiply(turn)).normalize();
      b.updateMatrixWorld(true);
    }
  }
}
