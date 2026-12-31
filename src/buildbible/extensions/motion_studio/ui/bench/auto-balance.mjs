// A correction for the complete performance. Keep the angles BETWEEN the bones:
// pivot the entire figure about the loaded sole, without solving the hands or knees again.
import { newLayer, pinned } from './doc.mjs';
import { lengthOf, rateOf } from './take.mjs';
import { calm, SITS, TOUCH } from './weight.mjs';

const size = row => Math.hypot(...row.out);
const MAX_TILT = 8.5 * Math.PI / 180;
const smooth = x => Math.sin(Math.min(1, x) * Math.PI / 2) ** 2;
const balance = pass => pass.weight?.marks.filter(m => m.kind === 'balance') || [];
const peak = (rows, active) => rows.reduce((v, r, i) => active[i] ? Math.max(v, size(r)) : v, 0) * 100;
const sum = rows => rows.reduce((v, r) => v + size(r) ** 2, 0);

// Solve for a smooth horizontal displacement of the centre of mass. Pressure moves
// by dx - (height / vertical load) * d²x/dt². Directly following the pressure error
// with the pelvis would amplify the fast changes. Use overlapping cosine windows
// and a damped least-squares fit, then measure the result on the actual character.
function fit(rows, active, free, fps) {
  const n = rows.length, radius = Math.max(3, Math.round(0.24 * fps)), hop = Math.max(1, Math.round(radius / 3));
  const pad = Math.ceil(0.18 * fps) + 1, ease = Math.max(2, Math.ceil(0.18 * fps));
  const edge = free.map(v => v ? ease : 0);
  for (let i = 1; i < n; i++) edge[i] = Math.min(edge[i], edge[i - 1] + 1);
  for (let i = n - 2; i >= 0; i--) edge[i] = Math.min(edge[i], edge[i + 1] + 1);
  const windows = [], request = rows.map((r, i) => r.out.map(v => (active[i] ? -1 : -.85) * v));
  const reach = 2 * radius;
  for (let c = 0; c < n; c += hop) {
    if (!free[c] || !active.slice(Math.max(0, c - reach), c + reach + 1).some(Boolean)) continue;
    const start = Math.max(0, c - radius - pad), end = Math.min(n, c + radius + pad + 1);
    const profile = rows.slice(start, end).map((_, j) => {
      const i = start + j, d = Math.min(1, Math.abs(i - c) / radius);
      return Math.cos(d * Math.PI / 2) ** 4 * smooth(edge[i] / ease);
    });
    const h = calm(profile, .07 * fps);
    const response = h.map((v, j) => {
      const k = rows[start + j].pressureFactor;
      if (!k || !j || j === h.length - 1) return v;
      return v - k * (h[j-1] - 2 * v + h[j+1]) * fps * fps;
    });
    const weights = response.map((_, j) => active[start + j] ? 1 : 0.8);
    const norm = response.reduce((s, v, j) => s + v * v * weights[j], 0);
    const damping = .45 * radius;
    windows.push({ start, profile, response, weights, norm, damping, amount: [0, 0] });
  }
  const drift = rows.map(() => [0, 0]);
  // Two coordinates, bounded sweeps. No matrix proportional to the square of clip length.
  for (let sweep = 0; sweep < 24; sweep++) {
    for (const w of windows) for (let k = 0; k < 2; k++) {
      const dot = w.response.reduce((s, v, j) => s + v * request[w.start + j][k] * w.weights[j], 0);
      const delta = (dot - w.damping * w.amount[k]) / (w.norm + w.damping);
      w.amount[k] += delta;
      w.response.forEach((v, j) => {
        request[w.start + j][k] -= v * delta;
        drift[w.start + j][k] += w.profile[j] * delta;
      });
    }
    windows.reverse();
  }
  return drift;
}

function correction(it, rows, active, index, fps, duration, marks) {
  const { perf, doc, sources } = it, { T } = perf, n = rows.length, foot = [];
  const near = Math.ceil(.40 * fps);
  // Don't spread a correction into separate steps that were already sliding.
  const protectedStep = active.map(() => false);
  for (const mark of marks) {
    if (mark.kind !== 'slide') continue;
    const a = Math.round(mark.from * fps), b = Math.round(mark.to * fps);
    const margin = Math.ceil(.15 * fps);
    if (!active.slice(Math.max(0, a - margin), b + margin + 1).some(Boolean)) protectedStep.fill(true, Math.max(0, a - 1), b + 2);
  }
  const free = rows.map((r, i) => {
    if (protectedStep[i] || !i || i === n - 1 || !r.press || !r.feet.length || r.low <= SITS || r.flies || r.aloft) return false;
    if (!active.slice(Math.max(0,i-near), i+near+1).some(Boolean)) return false;
    return !doc.pins.some(pin => pin.on !== false && pinned(doc, pin.limb, (i-1)/fps, (i+1)/fps));
  });
  const drift = fit(rows, active, free, fps);
  for (let i = 0; i < n; i++) {
    const points = rows[i].feet;
    const pivot = new T.Vector3();
    for (const [x, z] of points) { pivot.x += x; pivot.z += z; }
    foot.push(pivot.divideScalar(points.length || 1));
  }
  const layer = newLayer('Автобаланс'), r = [], p = [];
  layer.autoBalance = { version: 1 };
  layer.bones[perf.names[index]] = { r, p };
  const ratios = drift.map(([x, z], i) => Math.hypot(x, z) / Math.max(.25 * perf.height, rows[i].mass[1]));
  const attenuation = ratios.map((_, i) => Math.min(.92, MAX_TILT / Math.max(...ratios.slice(Math.max(0,i-2*near), i+2*near+1))));
  // Filter in world space. Filtering local Euler angles on a spinning rig can reverse the tilt.
  const path = [0,1].map(k => calm(drift.map(v => v[k]), .035 * fps));
  const rotations = drift.map((_, i) => {
    const x = path[0][i], z = path[1][i];
    const len = Math.hypot(x, z);
    if (!free[i] || len < 1e-8) return null;
    const lift = Math.max(.25 * perf.height, rows[i].mass[1]);
    return new T.Quaternion().setFromAxisAngle(new T.Vector3(z, 0, -x).normalize(), Math.min(MAX_TILT, len / lift * attenuation[i]));
  });
  // Compensate for the lower edge of the shoe when the figure tips.
  const raise = calm(rotations.map((turn, i) => {
    if (!turn) return 0;
    let down = 0;
    for (const [x, z, y] of rows[i].feet) {
      const point = new T.Vector3(x, y, z).sub(foot[i]).applyQuaternion(turn);
      down = Math.max(down, rows[i].gap - point.y);
    }
    return down;
  }), .055 * fps);
  for (let i = 0; i < n; i++) {
    const turn = rotations[i], t = Math.min(duration, i / fps);
    if (!turn && !rotations[i-1] && !rotations[i+1]) continue;
    if (!turn) {
      r.push({t, v:[0,0,0], e:'line'}); p.push({t, v:[0,0,0], e:'line'}); continue;
    }
    perf.pose(t, doc, sources, false);
    const root = perf.bones[index], at = root.getWorldPosition(new T.Vector3()), q = root.getWorldQuaternion(new T.Quaternion());
    const local = q.clone().invert().multiply(turn).multiply(q);
    const euler = new T.Euler().setFromQuaternion(local);
    const off = at.clone().sub(foot[i]).applyQuaternion(turn).add(foot[i]).sub(at);
    off.y += raise[i];
    r.push({t, v:[euler.x, euler.y, euler.z].map(a => a * 180 / Math.PI), e:'line'});
    p.push({t, v:off.toArray(), e:'line'});
  }
  // A change from heel to toe can switch the pivot abruptly. Smooth the induced
  // translation (especially height), never the original animation or pinned frames.
  for (const axis of [0,1,2]) {
    const track = rows.map(() => 0);
    for (const key of p) track[Math.round(key.t * fps)] = key.v[axis];
    const smoothTrack = calm(track, fps * (axis === 1 ? .055 : .022));
    for (const key of p) {
      const i = Math.round(key.t * fps);
      if (rotations[i]) key.v[axis] = smoothTrack[i];
    }
  }
  // A hard change of support must not create a snap at a foot plant.
  for (let i = 1; i < rotations.length; i++) {
    if (!rotations[i] && !rotations[i - 1]) continue;
    if ((rotations[i] || new T.Quaternion()).angleTo(rotations[i - 1] || new T.Quaternion()) * fps > 2.5) return null;
  }
  return layer;
}

export function autoBalance(it) {
  const { perf, doc, sources } = it;
  const stats = { changed:false, before:0, after:0, peakBefore:0, peakAfter:0 };
  const skip = reason => ({ ...stats, reason });
  if (!sources?.base || !perf?.scales) return skip('Нужно движение с опорой на стопы.');
  if (doc.fine?.includes('balance')) return skip('Отклонения равновесия отмечены как задуманные.');
  if (doc.layers.some(l => l.autoBalance)) return skip('Уже есть слой «Автобаланс». Включи его или удали перед новым расчётом.');
  if (doc.layers.some(l => l.on && l.solo)) return skip('Сначала выключи показ отдельного слоя.');
  if (doc.tempo?.length || doc.seam || doc.floor) return skip('Сначала запеки темп, зацикливание и выравнивание стоп в отдельный клип.');
  if (doc.layers.some(l => l.on && l.weight > 0 && l.way)) return skip('Сначала запеки изменение пути в клип.');
  const roots = perf.parentOf.flatMap((p, i) => p < 0 ? [i] : []), index = roots[0];
  if (roots.length !== 1 || !perf.toLocal[index]) return skip('У фигуры нет общего корня для наклона.');
  const fps = rateOf(it), duration = lengthOf(it);
  const check = d => perf.check(d, sources, duration, fps, true);
  const original = check(doc), marks = balance(original);
  if (!marks.length) return skip('Участков потери равновесия нет.');
  const rows = original.weight.rows, active = rows.map(() => false);
  for (const m of marks) active.fill(true, Math.round(m.from * fps), Math.round(m.to * fps) + 1);
  stats.before = stats.after = marks.length;
  stats.peakBefore = stats.peakAfter = peak(rows, active);
  const layer = correction(it, rows, active, index, fps, duration, original.marks);
  if (!layer || !layer.bones[perf.names[index]].r.length) return skip('На этих участках опора не определена или есть закрепления.');
  for (const weight of [1, .9, .7, .4]) {
    layer.weight = weight;
    const candidate = check({ ...doc, layers:[...doc.layers, layer] });
    const next = candidate.weight.rows, after = balance(candidate), worst = peak(next, active);
    if (after.length > marks.length || worst > stats.peakBefore || sum(next) >= sum(rows) * .99) continue;
    if (after.some(m => !marks.some(b => m.to >= b.from && m.from <= b.to))) continue;
    if (sum(next.filter((_,i) => active[i])) >= .98 * sum(rows.filter((_,i) => active[i]))) continue;
    if (next.some((row, i) => {
      const was = rows[i];
      if (!Number.isFinite(size(row)) || !row.gaps.every(Number.isFinite) || (active[i] && (!row.press || row.low <= SITS))) return true;
      if ((!was.flies && row.flies) || (!was.aloft && row.aloft)) return true;
      if (!active[i] && size(row) > Math.max(.11 * perf.height, size(was) + .05 * perf.height)) return true;
      return was.gaps.some((gap, j) => gap <= TOUCH * perf.height &&
        Math.abs(row.gaps[j] - gap) > .009 * perf.height);
    })) continue;
    const worse = candidate.marks.some(m => ['jump','sink','slide'].includes(m.kind) && !original.marks.some(b =>
      b.kind === m.kind && b.part === m.part && b.to >= m.from && b.from <= m.to && m.value <= b.value + .5));
    if (worse) continue;
    doc.layers.push(layer);
    return { ...stats, changed:true, after:after.length, peakAfter:worst, layer, reason:'' };
  }
  return skip('Не получилось улучшить равновесие без риска для опоры. Движение сохранено.');
}
