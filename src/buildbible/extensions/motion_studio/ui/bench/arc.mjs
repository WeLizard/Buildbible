// Move the hand or foot through a smoother world-space path. The correction goes into an ordinary layer.
import { gripping, pinned, putKey } from './doc.mjs';
import { overlay, soft } from './overlay.mjs';

const NAMES = { armL: 'левой кисти', armR: 'правой кисти', legL: 'левой стопы', legR: 'правой стопы' };
const WINDOW = 0.1;      // seconds on either side of the current frame
const VISIBLE = 0.0002;  // metres: an adjustment below this is smaller than the precision of the layer
const MAX_TURN = 35 * Math.PI / 180;
const KEEP_TURN = 2 * Math.PI / 180;

/** Centre of a local least-squares cubic (the odd terms cancel in a symmetric window). */
function fitted(row, i, radius) {
  const result = row[i].clone().set(0, 0, 0);
  let squares = 0, fourths = 0;
  for (let j = -radius; j <= radius; j += 1) {
    squares += j ** 2;
    fourths += j ** 4;
  }
  const divisor = (2 * radius + 1) * fourths - squares ** 2;
  for (let j = -radius; j <= radius; j += 1) {
    result.addScaledVector(row[i + j], (fourths - squares * j ** 2) / divisor);
  }
  return result;
}

/** Add a correction for the selected limb and return its greatest playback error in metres. Times are assembly seconds. */
export function smoothArc({ perf, doc, sources }, limbKey, from, to, fps, strength = 0.65) {
  const limb = perf.rig.limbs[limbKey], name = NAMES[limbKey];
  if (!name || !limb) throw new Error('Для этой кисти или стопы нет цепочки костей');
  if (doc.layers.some(l => l.solo && l.on)) throw new Error('Выключи соло слоя перед сглаживанием дуги');
  if (![from, to, fps].every(Number.isFinite) || from < 0 || to <= from || fps <= 0) throw new Error('Укажи начало, конец и частоту кадров отрезка');
  if (!Number.isFinite(strength) || strength <= 0 || strength > 1) throw new Error('Сила сглаживания должна быть больше нуля и не больше 100 %');
  const n = Math.round((to - from) * fps), step = (to - from) / n;
  if (n < 4) throw new Error('Выбери отрезок не меньше пяти кадров');
  if (n > 300 || step < 1e-4) throw new Error('Для сглаживания нужен отрезок до 301 кадра с различимыми моментами');
  if (gripping(doc, limbKey, from, to)) {
    throw new Error('В этом отрезке кисть держит предмет. Выбери участок вне хвата');
  }
  if (pinned(doc, limbKey, from, to)) throw new Error(`На отрезке действует удержание ${name}. Выбери свободный отрезок`);

  const { T } = perf, list = [limb.upper, limb.lower, limb.end], end = perf.bones[limb.end];
  const base = { ...doc, layers: [...doc.layers] };
  const time = i => i === n ? to : from + step * i;
  const times = Array.from({ length: n + 1 }, (_, i) => time(i));
  const read = t => {
    perf.pose(t, base, sources);
    return { point: end.getWorldPosition(new T.Vector3()), turn: end.getWorldQuaternion(new T.Quaternion()),
      own: list.map(i => perf.bones[i].quaternion.clone()) };
  };
  const rows = times.map(read), points = rows.map(r => r.point);
  const window = Math.max(2, Math.round(WINDOW / step));
  const ease = Math.min(Math.max(2, window), n / 2);
  const moves = points.map((p, i) => {
    const room = Math.min(i, n - i), radius = Math.min(room, window);
    return radius < 2 ? new T.Vector3() : fitted(points, i, radius).sub(p).multiplyScalar(strength * soft(room / ease));
  });
  const targets = points.map((p, i) => p.clone().add(moves[i]));
  if (!moves.some(p => p.length() > VISIBLE)) throw new Error('На этом отрезке дуга уже ровная');

  const layer = overlay({ perf, doc, sources }, `Дуга ${name}`, list, times, (i, t) => {
    // When the bench adds spring motion, solve the same pose that playback displayed.
    if (perf.springs) perf.pose(t, base, sources);
    if (moves[i].length() > VISIBLE) perf.solveLimb(limb, targets[i], rows[i].turn);
  });
  try {
    if (!Object.keys(layer.bones).length) throw new Error('На этом отрезке дуга уже ровная');
    for (const { r } of Object.values(layer.bones)) {
      // The layer holds its first and last values outside its keys.
      r[0].v.fill(0);
      r.at(-1).v.fill(0);
      // Keep the zero correction on the next frame even if the overlay discarded that key.
      putKey(r, times[1], [0, 0, 0], 'line');
      putKey(r, times[n - 1], [0, 0, 0], 'line');
    }
    const checks = rows.flatMap((row, i) => {
      const at = { ...row, t: times[i], goal: targets[i], sample: true };
      if (i === n) return [at];
      const t = time(i + 0.5), mid = read(t);
      return [at, { ...mid, t, goal: mid.point.clone().add(moves[i].clone().lerp(moves[i + 1], 0.5)) }];
    });
    let miss = 0, residue = 0, wanted = 0;
    for (const { t, goal, turn, own, point, sample } of checks) {
      perf.pose(t, doc, sources);
      const error = end.getWorldPosition(new T.Vector3()).distanceTo(goal);
      const turnError = end.getWorldQuaternion(new T.Quaternion()).angleTo(turn);
      if (!Number.isFinite(error) || !Number.isFinite(turnError) || turnError > KEEP_TURN ||
          list.some((i, k) => perf.bones[i].quaternion.angleTo(own[k]) > MAX_TURN)) {
        throw new Error(`Сглаживание резко меняет позу ${name}. Уменьши силу или выбери другой отрезок`);
      }
      miss = Math.max(miss, error);
      if (sample) {
        residue += error ** 2;
        wanted += point.distanceToSquared(goal);
      }
    }
    const limit = Math.min(0.01, Math.max(0.001, perf.height * 0.005));
    if (miss > limit) throw new Error(`После сглаживания цель для ${name} не достигается с точностью до ${Math.round(limit * 1000)} мм`);
    if (residue >= 0.9 * wanted) throw new Error('На этом отрезке сглаживание почти не меняет дугу');
    return { layer, miss };
  } catch (error) {
    doc.layers.splice(doc.layers.indexOf(layer), 1);
    throw error;
  }
}
