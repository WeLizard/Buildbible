// Helper bones of a skeleton: pieces that share out a twist, volumes at a joint, toes that follow one bone. No clip moves
// them. A game counts them every frame from the bones the clips do move, so without them the surface of the same clip
// looks another way. Here they are counted by the same rules, from the file that lies beside the character.
//
//   D(x)      how far the bone x is turned in the world from the pose the skin was bound in
//   swing     D(P) turned the shortest way so that its line at rest goes from A to B
//   twist     slerp(swing, D(D), f) · rest
//   helper    base = slerp(D(X), D(Y), w); head(pivot) + base · Σt(s); base · exp(Σr(s)) · rest
//   toes      rest · slerp(1, turn of `src` against its own rest, share); `follow` — the same turn told in the bone's own axes
//
// Vectors in the file are in the axes of Blender (Z up), the scene has Y up. three.js comes from the caller.
const RAD = 180 / Math.PI;

/** A table of points → the value at `x`, straight between them and the same past the ends. `at(i)` reads a point. */
function between(xs, x, at, mix) {
  const last = xs.length - 1;
  if (x <= xs[0]) return at(0);
  if (x >= xs[last]) return at(last);
  let a = 0, b = last;
  while (b - a > 1) { const m = (a + b) >> 1; if (xs[m] <= x) a = m; else b = m; }
  return mix(at(a), at(b), (x - xs[a]) / (xs[b] - xs[a]));
}

/** How every bone stood when the skin was bound to it: turns in the world. The pose of the file may be another one. */
export function boundTurns(T, perf) {
  const own = new Map(), of = new Map(perf.bones.map((b, i) => [b, i])), m = new T.Matrix4(), p = new T.Vector3(), s = new T.Vector3();
  perf.root.traverse(o => {
    if (!o.isSkinnedMesh) return;
    o.skeleton.bones.forEach((b, k) => {
      const i = of.get(b), q = new T.Quaternion();
      if (i === undefined || own.has(i) || !o.skeleton.boneInverses[k]) return;
      m.copy(o.skeleton.boneInverses[k]).invert().decompose(p, q, s);
      own.set(i, q);
    });
  });
  if (!own.size) return perf.restTurn.map(q => q.clone());
  // the skin was bound in the space of its file: the topmost bone, which no pose of a file turns, says how that one lies in the scene
  const top = Math.min(...own.keys()), home = perf.restTurn[top].clone().multiply(own.get(top).clone().invert());
  return perf.restTurn.map((q, i) => (own.has(i) ? home.clone().multiply(own.get(i)) : q.clone()));
}

/** The rules on this figure: { apply(), bones: how many it moves, lost: [names it does not have] }, or null without rules. */
export function boneLaws(T, perf, file) {
  if (!file) return null;
  const V = (list, k = 0) => new T.Vector3(list[k], list[k + 2], -list[k + 1]), rest = boundTurns(T, perf), lost = new Set();
  const bone = n => { const i = perf.byName.get(n); if (i === undefined) lost.add(n); return i ?? -1; };
  const has = (...list) => list.every(i => i >= 0), inverse = q => q.clone().invert();
  const own = i => { const up = perf.parentOf[i]; return up < 0 ? rest[i].clone() : inverse(rest[up]).multiply(rest[i]); };

  const segments = new Map();
  for (const g of file.segments || []) {
    const [a, b, p, d] = [g.A, g.B, g.P, g.D].map(bone);
    if (has(a, b, p, d)) segments.set(g.name, { a, b, p, d, line: V(g.a_rest).normalize(), swing: new T.Quaternion(), own: new T.Quaternion(), turn: new T.Vector3() });
  }
  const inputs = new Map((file.inputs || []).filter(i => segments.has(i.segment)).map(i => [i.name, { of: segments.get(i.segment), axis: V(i.k).normalize(), value: 0 }]));
  const twists = (file.twist || []).map(t => ({ i: bone(t.bone), of: segments.get(t.segment), f: t.f })).filter(t => has(t.i) && t.of);
  const source = n => (n.startsWith('@swing_') ? segments.get(n.slice(7)) : { i: bone(n) });
  const helpers = (file.helpers || []).map(h => ({
    i: bone(h.bone), x: source(h.X), y: source(h.Y), pivot: bone(h.pivot), w: h.w,
    tables: (h.loc || []).filter(t => t.x?.length && inputs.has(t.input)).map(t => ({ by: inputs.get(t.input), x: t.x, t: t.x.map((_, k) => V(t.t, 3 * k)), r: t.x.map((_, k) => (t.r?.length >= 3 * k + 3 ? V(t.r, 3 * k) : new T.Vector3())) })),
  })).filter(h => has(h.i, h.pivot) && h.x && h.y && (h.x.swing || has(h.x.i)) && (h.y.swing || has(h.y.i)));
  const follows = [...(file.toes || []), ...(file.follow || [])].map(f => ({ i: bone(f.bone), src: bone(f.src), share: f.share, owner: f.orient === 'owner' })).filter(f => has(f.i, f.src))
    .map(f => ({ ...f, rest: own(f.i), back: inverse(own(f.src)), into: f.owner ? inverse(rest[f.i]).multiply(rest[f.src]) : null }));

  const q = new T.Quaternion(), r = new T.Quaternion(), u = new T.Quaternion(), v = new T.Vector3(), w = new T.Vector3(), t = new T.Vector3(), e = new T.Vector3(), one = new T.Quaternion();
  const head = (i, to) => perf.bones[i].getWorldPosition(to), back = rest.map(inverse);
  const D = (i, to) => perf.bones[i].getWorldQuaternion(to).multiply(back[i]);
  const put = (i, turn, at = null) => {
    const b = perf.bones[i];
    if (at) b.position.copy(b.parent.worldToLocal(at));
    b.quaternion.copy(b.parent.getWorldQuaternion(u).invert()).multiply(turn).normalize();
    b.updateMatrixWorld(true);
  };
  const lerp = (a, b, k) => w.copy(a).lerp(b, k);

  return {
    bones: twists.length + helpers.length + follows.length, lost: [...lost], names: new Set([...twists, ...helpers, ...follows].map(x => perf.names[x.i])),
    /** The bones whose own roll the pieces share out. */
    leads: new Set(twists.map(x => perf.names[x.of.d])),
    /** Set the helper bones by the pose the skeleton is in. */
    apply() {
      for (const g of segments.values()) {
        D(g.p, g.own);
        q.setFromUnitVectors(v.copy(g.line).applyQuaternion(g.own).normalize(), head(g.b, w).sub(head(g.a, t)).normalize());
        g.turn.set(q.x, q.y, q.z);
        g.swing.copy(q).multiply(g.own);
      }
      for (const i of inputs.values()) i.value = 2 * RAD * Math.asin(Math.min(1, Math.max(-1, v.copy(i.of.turn).applyQuaternion(r.copy(i.of.own).invert()).dot(i.axis))));
      for (const x of twists) put(x.i, q.copy(x.of.swing).slerp(D(x.of.d, r), x.f).multiply(rest[x.i]));
      for (const h of helpers) {
        q.copy(h.x.swing || D(h.x.i, r)).slerp(h.y.swing || D(h.y.i, r), h.w);
        t.set(0, 0, 0); e.set(0, 0, 0);
        for (const table of h.tables) { t.add(between(table.x, table.by.value, k => table.t[k], lerp)); e.add(between(table.x, table.by.value, k => table.r[k], lerp)); }
        const at = t.applyQuaternion(q).add(head(h.pivot, v)).clone(), angle = e.length();
        if (angle > 1e-9) q.multiply(r.setFromAxisAngle(e.divideScalar(angle), angle));
        put(h.i, q.multiply(rest[h.i]), at);
      }
      for (const f of follows) {
        q.copy(f.back).multiply(perf.bones[f.src].quaternion);
        if (f.into) q.premultiply(f.into).multiply(r.copy(f.into).invert());
        perf.bones[f.i].quaternion.copy(f.rest).multiply(r.copy(one).slerp(q, f.share)).normalize();
        perf.bones[f.i].updateMatrixWorld(true);
      }
    },
    /** What every input is now, degrees: to compare with the game. */
    values: () => Object.fromEntries([...inputs].map(([name, i]) => [name, i.value])),
  };
}
