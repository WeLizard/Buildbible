// Correct one pose from marks in the plane of the reference video. The remaining depth comes from the current clip.
import { bendOf, HUMAN, posture } from './anatomy.mjs';
import { gripping, pinned, putKey } from './doc.mjs';
import { nearest, overlay, soft } from './overlay.mjs';
import { projectPoint } from './point-camera.mjs';

const RAD = Math.PI / 180;
const MAX_ERROR = 0.035;  // fraction of image height, across both axes
const EPS = 1e-4;        // minimum spacing of layer keys in doc.mjs
const LIMBS = { armL: 'левая рука', armR: 'правая рука', legL: 'левая нога', legR: 'правая нога' };
const position = (perf, i) => perf.bones[i].getWorldPosition(new perf.T.Vector3());
const orientation = (perf, i) => perf.bones[i].getWorldQuaternion(new perf.T.Quaternion());

function cameraFrame(T, camera) {
  const validAxis = v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
  if (!camera || !validAxis(camera.right) || !validAxis(camera.up) ||
      ![camera.cx, camera.cy, camera.aspect, camera.scale].every(Number.isFinite) || !(camera.scale > 0 && camera.aspect > 0)) {
    throw new Error('Для меток нужна настроенная проекция видео');
  }
  const right = new T.Vector3(...camera.right), up = new T.Vector3(...camera.up);
  if (Math.abs(right.lengthSq() - 1) > 1e-3 || Math.abs(up.lengthSq() - 1) > 1e-3 || Math.abs(right.dot(up)) > 1e-3) {
    throw new Error('Оси проекции видео должны быть единичными и перпендикулярными');
  }
  const depth = right.clone().cross(up).normalize();
  return {
    depth,
    planar(mark, p) {
      const was = projectPoint(camera, p);
      return right.clone().multiplyScalar((mark.x - was.x) * camera.aspect / camera.scale)
        .addScaledVector(up, -(mark.y - was.y) / camera.scale);
    },
  };
}

function targetError(camera, mark, p) {
  const actual = projectPoint(camera, p);
  return Math.hypot((actual.x - mark.x) * camera.aspect, actual.y - mark.y);
}

function onlyPlane(v, normal) { return v.clone().addScaledVector(normal, -v.dot(normal)); }

// Two intersections with the viewing ray, keeping the distance from the parent joint fixed.
function onSphere(origin, target, normal, radius) {
  const flat = onlyPlane(target.clone().sub(origin), normal).clampLength(0, radius);
  const height = Math.sqrt(Math.max(0, radius ** 2 - flat.lengthSq()));
  const p = origin.clone().add(flat);
  return height < 1e-7 ? [p] : [p.clone().addScaledVector(normal, height), p.addScaledVector(normal, -height)];
}

function legWindow(perf, key, grounds, t, a, b, duration) {
  const shifts = perf.cyclic ? [-duration, 0, duration] : [0];
  for (const stand of grounds.filter(g => g.limb === key)) for (const shift of shifts) {
    const start = stand.from + shift, end = stand.to + shift;
    if (t >= start - EPS && t <= end + EPS) throw new Error(`На этом кадре ${LIMBS[key]} опирается на пол`);
    if (end < t) a = Math.max(a, end);
    if (start > t) b = Math.min(b, start);
  }
  return { a, b };
}

function drive(perf, index, before, after) {
  if (before.lengthSq() < 1e-12 || after.lengthSq() < 1e-12) throw new Error('Не удалось определить направление кости по метке');
  perf._spin(perf.bones[index], new perf.T.Quaternion().setFromUnitVectors(before.normalize(), after.normalize()));
}

function admissible(perf, limb) {
  const { angle, back } = bendOf(perf.T, perf, limb), leg = limb.kind === 'leg';
  const backwards = back > (leg ? 100 : 125) && -angle * Math.cos(back * RAD) > HUMAN.back;
  return Number.isFinite(angle) && Number.isFinite(back) && !backwards && angle <= (leg ? HUMAN.knee : HUMAN.elbow);
}

function keepEnd(perf, limb, q) {
  if (limb.kind === 'leg') perf.bones[limb.end].quaternion.copy(q);
  else perf.bones[limb.end].quaternion.copy(perf.bones[limb.end].parent.getWorldQuaternion(new perf.T.Quaternion()).invert().multiply(q)).normalize();
  perf.bones[limb.end].updateMatrixWorld(true);
}

function savedEnd(perf, limb) {
  return limb.kind === 'leg' ? perf.bones[limb.end].quaternion.clone() : orientation(perf, limb.end).normalize();
}

function warnings(perf, plan, marks) {
  return marks.filter(m => m.part === plan.key && plan.ids.some(i => perf.names[i] === m.bone));
}

function noNewLimit(perf, plan, old, found) {
  return warnings(perf, plan, found).every(m => old.some(p =>
    p.bone === m.bone && p.limit === m.limit && m.value <= p.value + 0.75));
}

function centre(perf, plan, frame, camera, before) {
  const { limb: l, ids, marks } = plan, { T, bones } = perf;
  const [a, b, c] = ids.map(i => position(perf, i)), [upper, lower, end] = ids.map(i => bones[i]);
  const start = ids.map(i => bones[i].quaternion.clone()), endTurn = savedEnd(perf, l);
  const [one, two] = [a.distanceTo(b), b.distanceTo(c)];
  if (Math.min(one, two) < 1e-5) throw new Error('Цепочка кости слишком короткая для правки по метке');
  const lowerMark = marks.find(m => m.joint === 'lower'), endMark = marks.find(m => m.joint === 'end');
  const wantB = lowerMark ? b.clone().add(frame.planar(lowerMark, b)) : null;
  const wantC = endMark ? c.clone().add(frame.planar(endMark, c)) : null;
  let best = null;
  const reset = () => {
    ids.forEach((i, k) => bones[i].quaternion.copy(start[k]));
    upper.updateMatrixWorld(true);
  };
  const measure = () => {
    if (!admissible(perf, l)) return;
    keepEnd(perf, l, endTurn);
    if (!noNewLimit(perf, plan, before, posture(T, perf))) return;
    const edits = [upper, lower].map((bone, k) => start[k].clone().invert().multiply(bone.quaternion).normalize());
    if (edits.some(q => q.angleTo(new T.Quaternion()) > 120 * RAD)) return;
    const errors = marks.map(m => targetError(camera, m, position(perf, l[m.joint])));
    const score = Math.max(...errors) +
      (position(perf, l.lower).distanceTo(b) + position(perf, l.end).distanceTo(c)) * camera.scale * 0.002;
    if (Number.isFinite(score) && (!best || score < best.score)) best = { score, errors, edits };
  };

  if (wantB) {
    for (const p of onSphere(a, wantB, frame.depth, one)) {
      const ends = wantC ? onSphere(p, wantC, frame.depth, two) : [null];
      for (const q of ends) {
        reset();
        drive(perf, l.upper, b.clone().sub(a), p.clone().sub(a));
        if (q) drive(perf, l.lower, position(perf, l.end).sub(p), q.clone().sub(p));
        measure();
      }
    }
  } else {
    // Stay at the captured depth if possible. Pick the closest reachable point within the limb's annulus.
    const flat = onlyPlane(wantC.sub(a), frame.depth).clampLength(0, (one + two) * 0.998);
    const near = Math.abs(one - two) * 1.002 + 1e-5, far = (one + two) * 0.998;
    const inner = Math.sqrt(Math.max(0, near ** 2 - flat.lengthSq()));
    const outer = Math.sqrt(Math.max(0, far ** 2 - flat.lengthSq()));
    const was = c.clone().sub(a).dot(frame.depth), depth = Math.max(inner, Math.min(outer, Math.abs(was)));
    perf.solveLimb(l, a.clone().add(flat).addScaledVector(frame.depth, Math.sign(was || 1) * depth));
    measure();
  }
  reset();
  if (!best || best.errors.some(e => e > MAX_ERROR)) {
    throw new Error(`Метки недостижимы без нарушения сгиба: ${LIMBS[plan.key]}`);
  }
  return best.edits;
}

function amount({ a, b }, centreTime, sampleTime) {
  if (sampleTime === centreTime) return 1;
  if (sampleTime <= a || sampleTime >= b) return 0;
  return sampleTime < centreTime
    ? soft((sampleTime - a) / (centreTime - a))
    : soft((b - sampleTime) / (b - centreTime));
}

/** The returned errors are the image-height distances from the marks on the actual replayed pose. */
export function solvePoints(it, options) {
  const { perf, doc, sources } = it, { t, fps, duration, radius, targets, camera, prop = null } = options || {};
  if (!perf || !sources.base) throw new Error('Открой клип с персонажем, чтобы применить метки');
  if (doc.layers.some(l => l.on && l.solo)) throw new Error('Выключи соло слоя перед правкой по меткам');
  if (![t, fps, duration].every(Number.isFinite) || fps <= 0 || fps > 240 || duration <= 0 || t < 0 || t > duration ||
      !Number.isInteger(radius) || radius < 2 || radius > 30) throw new Error('Проверь кадр, частоту и радиус правки по меткам');
  if ((perf.cyclic || doc.seam) && (t < EPS || duration - t < EPS)) {
    throw new Error('В начале и конце цикла поза одна и та же. Выбери кадр внутри цикла');
  }
  if (!Array.isArray(targets) || !targets.length) throw new Error('Поставь хотя бы одну метку сустава');
  const { T } = perf, frame = cameraFrame(T, camera), byLimb = new Map(), wanted = new Set();
  for (const m of targets) {
    if (!m || !Object.hasOwn(LIMBS, m.limb) || !['lower', 'end'].includes(m.joint) ||
        ![m.x, m.y].every(x => Number.isFinite(x) && x >= 0 && x <= 1)) throw new Error('Метка должна указывать на сустав внутри кадра');
    const key = `${m.limb}:${m.joint}`, limb = perf.rig.limbs[m.limb];
    if (!limb || wanted.has(key)) throw new Error('Проверь, что у каждой метки есть своя кость');
    wanted.add(key);
    if (!byLimb.has(m.limb)) byLimb.set(m.limb, { key: m.limb, limb, marks: [], ids: [limb.upper, limb.lower, limb.end] });
    byLimb.get(m.limb).marks.push(m);
  }
  const a = Math.max(0, t - radius / fps), b = Math.min(duration, t + radius / fps);
  const plans = [...byLimb.values()];
  const { grounds } = plans.some(p => p.limb.stands) ? perf.check(doc, sources, duration, fps, true) : { grounds: [] };
  for (const p of plans) {
    Object.assign(p, p.limb.stands ? legWindow(perf, p.key, grounds, t, a, b, duration) : { a, b });
    if (pinned(doc, p.key, p.a, p.b)) throw new Error(`Конечность закреплена на отрезке: ${LIMBS[p.key]}`);
    if (gripping(doc, p.key, p.a, p.b) || (p.limb.kind === 'arm' && (prop?.both || prop?.side === p.limb.side))) {
      throw new Error(`Кисть держит предмет на отрезке: ${LIMBS[p.key]}`);
    }
  }
  perf.pose(t, doc, sources);
  const baseline = posture(T, perf);
  const initialErrors = targets.map(m => targetError(camera, m, position(perf, byLimb.get(m.limb).limb[m.joint])));
  const neutral = new T.Quaternion();
  for (const p of plans) p.moves = centre(perf, p, frame, camera, warnings(perf, p, baseline));

  const keyOf = new Map(plans.flatMap(p => p.ids.map(i => [perf.names[i], p])));
  const samples = new Set([t, ...plans.flatMap(p => [p.a, p.b])]);
  const sample = at => { if (![...samples].some(x => Math.abs(x - at) < EPS)) samples.add(at); };
  for (let k = -2 * radius; k <= 2 * radius; k += 1) {
    const time = t + k / (2 * fps);
    if (time > a && time < b) sample(time);
  }
  const times = [...samples].sort((x, y) => x - y);
  const list = [...new Set(plans.flatMap(p => p.limb.kind === 'leg' ? p.ids.slice(0, 2) : p.ids))];
  const base = { ...doc, layers: [...doc.layers] };
  const layer = overlay(it, 'Правка по меткам суставов', list, times, (_, at) => {
    if (perf.springs) perf.pose(at, base, sources);
    for (const p of plans) {
      const weight = amount(p, t, at);
      if (!weight) continue;
      const end = savedEnd(perf, p.limb);
      p.ids.slice(0, 2).forEach((i, k) => perf.bones[i].quaternion.multiply(neutral.clone().slerp(p.moves[k], weight)).normalize());
      perf.bones[p.limb.upper].updateMatrixWorld(true);
      keepEnd(perf, p.limb, end);
    }
  });

  try {
    if (!Object.keys(layer.bones).length) throw new Error('Метки уже совпадают с позой');
    for (const [name, { r }] of Object.entries(layer.bones)) {
      const p = keyOf.get(name), zero = [0, 0, 0];
      const { a: low, b: high } = p;
      for (const k of r) {
        if (k.t < low || k.t > high) k.v.fill(0);
        // Monotone smooth keys also make the derivative vanish at either edge.
        delete k.e;
      }
      if (low !== t) putKey(r, low, zero);
      if (high !== t) putKey(r, high, zero);
    }
    const checks = times.flatMap((time, i) => i ? [(times[i - 1] + time) / 2, time] : [time]);
    // The parent curves have already been simplified by overlay. Compensate the wrist
    // against those actual curves so that independent interpolation cannot turn the hand.
    const arms = plans.filter(p => p.limb.kind === 'arm' && p.ids.slice(0, 2).some(i => layer.bones[perf.names[i]]));
    const wrists = arms.map(p => ({ p, r: [] }));
    for (const { p, r } of wrists) layer.bones[perf.names[p.limb.end]] = { r };
    if (wrists.length) for (const time of checks) {
      perf.pose(time, base, sources);
      const ends = wrists.map(({ p }) => savedEnd(perf, p.limb));
      perf.pose(time, doc, sources);
      wrists.forEach(({ p, r }, i) => {
        if (time < p.a || time > p.b) return;
        const bone = p.limb.end;
        if (!amount(p, t, time)) {
          putKey(r, time, [0, 0, 0], 'line');
          return;
        }
        keepEnd(perf, p.limb, ends[i]);
        const values = perf.offsetNow(bone, time, doc, sources, layer);
        putKey(r, time, nearest(values, r.at(-1)?.v), 'line');
      });
    }
    const playback = checks.flatMap((time, i) => i ? [(checks[i - 1] + time) / 2, time] : [time]);
    let previous = null;
    for (const time of playback) {
      perf.pose(time, base, sources);
      const old = posture(T, perf), ends = plans.map(p => savedEnd(perf, p.limb));
      const original = list.map(i => perf.bones[i].quaternion.clone());
      perf.pose(time, doc, sources);
      const turns = original.map((q, k) => q.invert().multiply(perf.bones[list[k]].quaternion));
      if (previous && turns.some((q, k) => q.angleTo(previous.turns[k]) > Math.max(2, 55 * fps * (time - previous.time)) * RAD)) {
        throw new Error('Правка вызывает скачок между кадрами. Увеличь радиус или подвинь метку ближе к суставу');
      }
      previous = { time, turns };
      const found = posture(T, perf);
      for (const [i, p] of plans.entries()) {
        if (!noNewLimit(perf, p, warnings(perf, p, old), found)) {
          const notices = warnings(perf, p, found).map(m => m.text).join('. ');
          throw new Error(`Правка нарушает анатомию на кадре ${Math.round(time * fps)}: ${notices}`);
        }
        const drift = savedEnd(perf, p.limb).angleTo(ends[i]) / RAD;
        if (!Number.isFinite(drift) || drift > 2) {
          throw new Error(`Правка меняет ориентацию кисти или стопы на ${drift.toFixed(1)}°: ${LIMBS[p.key]}`);
        }
      }
    }
    perf.pose(t, doc, sources);
    const errors = targets.map(m => targetError(camera, m, position(perf, byLimb.get(m.limb).limb[m.joint])));
    if (errors.some(e => !Number.isFinite(e) || e > MAX_ERROR) ||
        errors.reduce((sum, e) => sum + e ** 2, 0) >= initialErrors.reduce((sum, e) => sum + e ** 2, 0) * 0.99) {
      throw new Error('Слой не приблизил суставы к меткам с достаточной точностью');
    }
    return { layer, errors };
  } catch (error) {
    doc.layers.splice(doc.layers.indexOf(layer), 1);
    perf.pose(t, doc, sources);
    throw error;
  }
}
