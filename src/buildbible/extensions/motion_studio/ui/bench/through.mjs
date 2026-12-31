// Whether a part of a figure goes through another one: a hand sunk into the belly, a shin in the other shin. The body is
// known by its own skin at rest: around every bone, how far the outermost skin is on each side of it. The outermost one,
// because a jacket has a lining and often nothing under it. What is asked of the surface is the middle of a hand, a wrist,
// a shin: while only their skin touches the other part, that is a touch, and a touch is what hands are for.
import { capsuleOf, lineOf } from './girth.mjs';

const SIDES = 16, FLOORS = 8;
const DEEP = 0.012;      // the middle of a hand may be so far under the surface, shares of the height: cloth gives way
const LONG = 0.07;       // seconds: a frame or two of a quick swing nobody sees
const FEW = 40;          // points of skin that are enough to tell the shape around a bone

const at = (list, k) => list[Math.min(list.length - 1, Math.max(0, Math.round(k * (list.length - 1))))];

/** The shape around one bone: { i, part, o, dir, a, b, low, high, floors, far: how far the skin is by floor and side }, in the bone's own space at rest. */
function shapeOf(T, perf, i, points) {
  const n = points.length / 3, p = new T.Vector3(), [o, dir] = lineOf(T, perf, i);
  const a = (Math.abs(dir.y) < 0.9 ? new T.Vector3(0, 1, 0) : new T.Vector3(1, 0, 0)).cross(dir).normalize(), b = dir.clone().cross(a), rows = [];
  for (let k = 0; k < n; k += 1) { p.set(points[3 * k], points[3 * k + 1], points[3 * k + 2]).sub(o); rows.push([p.dot(dir), p.dot(a), p.dot(b)]); }
  const [l, x, y] = [0, 1, 2].map(c => rows.map(r => r[c]).sort((u, v) => u - v)), low = at(l, 0.02), high = at(l, 0.98);
  const cx = (at(x, 0.03) + at(x, 0.97)) / 2, cy = (at(y, 0.03) + at(y, 0.97)) / 2;
  const floors = Math.max(1, Math.min(FLOORS, Math.round((high - low) / (0.03 * perf.height)))), seen = Array.from({ length: floors * SIDES }, () => []);
  rows.forEach(([v, u, w]) => {
    if (v < low || v > high) return;
    const floor = Math.min(floors - 1, Math.floor((v - low) / Math.max(1e-6, high - low) * floors)), side = Math.floor((Math.atan2(w - cy, u - cx) / (2 * Math.PI) + 1) * SIDES) % SIDES;
    seen[floor * SIDES + side].push(Math.hypot(u - cx, w - cy));
  });
  const own = seen.map(list => (list.length ? at(list.sort((u, v) => u - v), 0.9) : null));
  // a side with no skin of its own is where another bone goes on: between two sides that have it, it is as they are
  const far = own.map((v, k) => {
    if (v !== null) return v;
    const floor = Math.floor(k / SIDES) * SIDES, next = s => { for (let d = 1; d <= 3; d += 1) { const u = own[floor + (((k % SIDES) + s * d + SIDES) % SIDES)]; if (u !== null) return u; } return null; }, l0 = next(-1), l1 = next(1);
    return l0 !== null && l1 !== null ? Math.min(l0, l1) : 0;
  });
  const home = perf.restTurn[i].clone().invert(), turn = v => v.clone().applyQuaternion(home);
  return { i, part: perf.rig.partOf[i], o: o.clone().addScaledVector(a, cx).addScaledVector(b, cy).sub(perf.restWorld[i]).applyQuaternion(home), dir: turn(dir), a: turn(a), b: turn(b), low, high, floors, far,
    wide: Math.hypot(Math.max(...far), Math.max(Math.abs(low), Math.abs(high))) };
}

/** How deep a point is under the skin of a shape, `v` in the bone's own space; nothing outside of it. */
function depth(shape, v) {
  const l = v.dot(shape.dir);
  if (l < shape.low || l > shape.high) return 0;
  const x = v.dot(shape.a), y = v.dot(shape.b), side = (Math.atan2(y, x) / (2 * Math.PI) + 1) * SIDES - 0.5, s = Math.floor(side), k = side - s;
  const floor = Math.min(shape.floors - 1, Math.floor((l - shape.low) / Math.max(1e-6, shape.high - shape.low) * shape.floors)) * SIDES;
  const wide = shape.far[floor + ((s + SIDES) % SIDES)] * (1 - k) + shape.far[floor + ((s + 1 + SIDES) % SIDES)] * k;
  return Math.max(0, wide - Math.hypot(x, y));
}

/** What of a figure may go into what: { now() → [depth of every probe, metres], probes: [{ title, part, bone, thick }] }, or null for a bare skeleton. */
export function solids(T, perf) {
  if (!perf.skinned) return null;
  const points = perf.skin, body = new Set(perf.rig.parts.filter(p => p.group === 'body' && !p.id.startsWith('wing')).map(p => p.id));
  const shapes = perf.bones.map((_, i) => (body.has(perf.rig.partOf[i]) && points.get(i)?.length >= 3 * FEW ? shapeOf(T, perf, i, points.get(i)) : null)).filter(Boolean);
  const under = (i, top) => { for (let k = i; k >= 0; k = perf.parentOf[k]) if (k === top) return true; return false; };
  const probes = [], v = new T.Vector3(), q = new T.Quaternion(), w = new T.Vector3();
  const add = (l, id, what, i, point, thick) => probes.push({ limb: id, what, i, thick, at: point.clone().sub(perf.restWorld[i]).applyQuaternion(perf.restTurn[i].clone().invert()),
    others: shapes.filter(s => !under(s.i, l.upper)) });
  for (const [id, l] of Object.entries(perf.rig.limbs)) {
    if (l.kind === 'wing') continue;
    const mid = perf.restWorld[l.lower].clone().add(perf.restWorld[l.end]).multiplyScalar(0.5);
    add(l, id, 'lower', l.lower, mid, perf.girth(l.lower));
    const own = perf.bones.flatMap((_, i) => (under(i, l.end) ? points.get(i) || [] : [])), cap = own.length ? capsuleOf(T, own, ...lineOf(T, perf, l.end)) : null;
    add(l, id, 'end', l.end, cap ? cap.from.clone().add(cap.to).multiplyScalar(0.5) : perf.restWorld[l.end], cap ? cap.radius * 0.6 : perf.girth(l.end));
  }
  const measure = (probe, place, turned) => {
    let most = 0, into = '';
    for (const s of probe.others) {
      v.copy(probe.now).sub(place(s.i, w)).applyQuaternion(turned(s.i, q).invert()).sub(s.o);
      if (v.length() > s.wide) continue;
      const d = depth(s, v);
      if (d > most) { most = d; into = s.part; }
    }
    return { deep: most, into };
  };
  const place = (i, out) => perf.bones[i].getWorldPosition(out), turned = (i, out) => perf.bones[i].getWorldQuaternion(out);
  // what is inside another part at rest already (a sleeve in a coat, a paw under the belly) is how the figure is made
  const live = probes.filter(p => { p.now = p.at.clone().applyQuaternion(perf.restTurn[p.i]).add(perf.restWorld[p.i]); return measure(p, i => perf.restWorld[i], (i, out) => out.copy(perf.restTurn[i])).deep < DEEP * perf.height; });
  return { probes: live, now: () => live.map(p => { p.now.copy(p.at).applyQuaternion(turned(p.i, q)).add(place(p.i, w)); return measure(p, place, turned); }),
    /** The same of points of something else, in the scene, in the pose the figure is in: the deepest of them; `but` — parts it may be in. */
    into(list, but) {
      let deep = 0, part = '';
      for (const s of shapes) {
        if (but?.has(s.part)) continue;
        place(s.i, w); turned(s.i, q).invert();
        for (const p of list) {
          v.copy(p).sub(w).applyQuaternion(q).sub(s.o);
          if (v.length() > s.wide) continue;
          const d = depth(s, v);
          if (d > deep) { deep = d; part = s.part; }
        }
      }
      return { deep, into: part };
    } };
}

// a part the way it is said after «входит»: «в туловище», «в левую ногу», «в лапу 2, правую»
const FORMS = { рука: 'руку', нога: 'ногу', лапа: 'лапу', левая: 'левую', правая: 'правую', передняя: 'переднюю', задняя: 'заднюю' };
const INTO = { root: 'в туловище', torso: 'в туловище', head: 'в голову' };
const into = (perf, id) => INTO[id] || `в ${(perf.rig.parts.find(p => p.id === id)?.title || id).toLowerCase().replace(/[а-яё]+/g, w => FORMS[w] || w)}`;

/** What goes through what, as the check of a movement tells it. `rows[f]` is what `now()` gave at frame `f`. */
export function readThrough(perf, solid, rows, fps) {
  const h = perf.height, marks = [];
  const own = p => (perf.onFour || !/^(arm|leg)[LR]$/.test(p.limb) ? perf.rig.parts.find(x => x.id === p.limb)?.title || p.limb
    : `${p.limb.endsWith('L') ? 'Лев' : 'Прав'}${{ arm: { end: 'ая кисть', lower: 'ое предплечье' }, leg: { end: 'ая стопа', lower: 'ая голень' } }[p.limb.slice(0, 3)][p.what]}`);
  solid.probes.forEach((p, k) => {
    let from = -1, worst = null;
    for (let f = 0; f <= rows.length; f += 1) {
      const d = rows[f]?.[k];
      if (d && d.deep > DEEP * h) { if (from < 0) { from = f; worst = d; } if (d.deep > worst.deep) worst = d; continue; }
      if (from >= 0 && (f - from) / fps >= LONG) {
        const deep = (worst.deep + p.thick) * 100;
        marks.push({ kind: 'through', part: perf.rig.partOf[p.i], limb: p.limb, bone: perf.names[p.i], into: worst.into, from: from / fps, to: (f - 1) / fps, value: deep, limit: (DEEP * h + p.thick) * 100, unit: 'см',
          text: `${own(p)} входит ${into(perf, worst.into)} на ${Math.round(deep)} см` });
      }
      from = -1; worst = null;
    }
  });
  // a hand that is in the belly takes its wrist along: one place, one word about it
  return marks.filter(m => !marks.some(o => o !== m && o.limb === m.limb && o.from <= m.to && o.to >= m.from && (o.value > m.value || (o.value === m.value && marks.indexOf(o) < marks.indexOf(m)))));
}
