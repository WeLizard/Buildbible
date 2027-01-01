// Borrow the timed rotations of selected parts from a second clip, as a layer over the edited clip.
import { gripping, newLayer, pinned } from './doc.mjs';
import { nearest, soft } from './overlay.mjs';

const DEG = 180 / Math.PI;
const EPS = 1e-6;
const MAX_FRAMES = 900;

/** Time read from the donor for one instant of the base. Both anchor triples use seconds. */
export function blendDonorTime(base, donor, t) {
  const [from, peak, to] = base;
  if (t <= from) return donor[0];
  if (t >= to) return donor[2];
  if (t === peak) return donor[1];
  return t <= peak ? donor[0] + (donor[1] - donor[0]) * (t - from) / (peak - from)
    : donor[1] + (donor[2] - donor[1]) * (t - peak) / (to - peak);
}

function validRange(range, duration) {
  return Array.isArray(range) && range.length === 3 && range.every(Number.isFinite) &&
    range[0] >= 0 && range[0] < range[1] && range[1] < range[2] && range[2] <= duration;
}

function stanceOf(perf, doc, sources, duration, fps) {
  const transforms = perf.bones.map(b => [b.position.clone(), b.quaternion.clone(), b.scale.clone()]);
  const faces = new Map([...perf.shapes.values()].flat().map(({ mesh }) => [mesh, mesh.morphTargetInfluences.slice()]));
  try {
    return perf.check(doc, sources, duration, fps, true).grounds;
  } finally {
    perf.bones.forEach((b, i) => {
      const [p, q, s] = transforms[i];
      b.position.copy(p);
      b.quaternion.copy(q);
      b.scale.copy(s);
    });
    faces.forEach((values, mesh) => values.forEach((v, i) => { mesh.morphTargetInfluences[i] = v; }));
    perf.root.updateMatrixWorld(true);
  }
}

function touches(perf, i, limb) {
  const l = perf.rig.limbs[limb], part = perf.rig.partOf[i];
  if (part === 'fingers' + l.side && l.kind === 'arm') return true;
  for (let j = l.toe >= 0 ? l.toe : l.end; j >= 0; j = perf.parentOf[j]) if (i === j) return true;
  return false;
}

function keepStance(perf, limits, grounds, limb, peak, duration) {
  const shifts = perf.cyclic ? [-duration, 0, duration] : [0];
  for (const g of grounds.filter(g => g.limb === limb)) for (const shift of shifts) {
    const start = g.from + shift, end = g.to + shift;
    if (peak >= start - EPS && peak <= end + EPS) throw new Error('В момент пика выбранная стопа опирается на пол. Выбери пик в махе');
    if (end < peak) limits.from = Math.max(limits.from, end);
    if (start > peak) limits.to = Math.min(limits.to, start);
  }
}

const intervals = (a, b, fps) => {
  const n = Math.max(1, Math.ceil((b - a) * fps));
  return Array.from({ length: n + 1 }, (_, i) => i === n ? b : a + (b - a) * i / n);
};

function rotationCurve(perf, doc, sources, donorSource, i, mapTime, limits, peak, fps, weight) {
  const T = perf.T, turn = new T.Quaternion(), p = new T.Vector3(), own = new T.Quaternion(), euler = new T.Euler();
  const after = intervals(peak, limits.to, fps);
  const times = [...intervals(limits.from, peak, fps).slice(0, -1), ...after];
  let changed = false, previous = null;
  const r = times.map((t, k) => {
    if (!k || k === times.length - 1) {
      previous = new T.Quaternion();
      return { t, v: [0, 0, 0] };
    }
    perf.local(i, t, doc, sources, null, own, p);
    perf._read(donorSource, i, mapTime(t), turn, p);
    const sane = q => [q.x, q.y, q.z, q.w].every(Number.isFinite) && q.lengthSq() > 1e-8;
    if (!sane(own) || !sane(turn)) throw new Error('В одном из клипов есть некорректный поворот кости');
    own.normalize();
    turn.normalize();
    const x = t <= peak ? (t - limits.from) / (peak - limits.from) : (limits.to - t) / (limits.to - peak);
    const goal = own.clone().slerp(turn, weight * soft(x));
    const delta = own.invert().multiply(goal).normalize();
    if (delta.angleTo(previous) > Math.max(8, 80 * fps * (t - times[k - 1])) / DEG) {
      throw new Error('Смешивание создаёт скачок поворота. Расширь отрезок или уменьши долю донора');
    }
    previous = delta;
    changed ||= delta.angleTo(new T.Quaternion()) > 1e-5;
    euler.setFromQuaternion(delta);
    return { t, v: [euler.x * DEG, euler.y * DEG, euler.z * DEG] };
  });
  // Keep the continuous Euler branch and reject a near-equivalent full turn winding back to the zero boundary.
  for (let k = 1; k < r.length - 1; k += 1) r[k].v = nearest(r[k].v, r[k - 1].v);
  for (let k = 1; k < r.length; k += 1) {
    if (Math.hypot(...r[k].v.map((v, j) => v - r[k - 1].v[j])) > 180) {
      throw new Error('Смешивание проходит через резкий разворот. Уменьши долю донора');
    }
  }
  return changed ? r : null;
}

/** Blend the donor's rotations at its anchor times into the current pose. All times are pre-tempo seconds. */
export function blendMotion({ perf, doc, sources }, options) {
  const { source, base, donor, parts, weight, fps, duration, prop = null } = options || {};
  if (!perf || !sources?.base || !source || !(source.tracks instanceof Map) || !(source.over instanceof Map) ||
      !Number.isFinite(source.duration) || source.duration <= 0) throw new Error('Открой исходный клип и выбери движение-донор');
  if (doc.layers.some(l => l.solo && l.on)) throw new Error('Выключи соло слоя перед смешиванием движений');
  if (!Number.isFinite(duration) || !validRange(base, duration) || !validRange(donor, source.duration)) {
    throw new Error('Проверь отрезки: начало, пик и конец должны идти по порядку внутри каждого клипа');
  }
  if (!Number.isFinite(fps) || fps < 1 || fps > 240) throw new Error('Укажи частоту кадров от 1 до 240');
  if (!Number.isFinite(weight) || weight <= 0 || weight > 1) throw new Error('Укажи долю донора больше нуля и не больше 100 %');
  const [from, peak, to] = base;
  if ((to - from) * fps > MAX_FRAMES) throw new Error('Для смешивания нужен отрезок до 900 кадров');
  if (Math.min(peak - from, to - peak) < 1 / fps - EPS) throw new Error('Оставь хотя бы один кадр от пика до каждой границы');
  if (doc.seam && doc.range?.some(edge => edge > from + EPS && edge < to - EPS)) {
    throw new Error('Отрезок пересекает стык цикла. Поставь границу смешивания на стыке');
  }

  const allowed = new Map(perf.rig.parts.map(p => [p.id, p]));
  if (!Array.isArray(parts) || !parts.length || parts.some(p => p === 'root' || !allowed.has(p))) {
    throw new Error('Выбери части тела для смешивания. Движение корня остаётся исходным');
  }
  const asked = [...new Set(parts)].flatMap(part => {
    const indices = allowed.get(part).bones.filter(i => i !== perf.rig.hips && perf.parentOf[i] >= 0 && source.tracks.get(i)?.quaternion);
    if (!indices.length) throw new Error(`У донора нет вращений для части «${allowed.get(part).title}»`);
    return indices;
  });
  const led = new Set(sources.helpers?.of(asked, true)), bones = asked.filter(i => !led.has(i));  // the helper bones come after their joints by themselves
  const limbs = Object.keys(perf.rig.limbs);
  const affected = new Map(limbs.map(key => [key, bones.filter(i => touches(perf, i, key))]).filter(([, list]) => list.length));
  for (const key of affected.keys()) {
    if (pinned(doc, key, from, to)) throw new Error(`На отрезке закреплена конечность: ${allowed.get(key)?.title ?? key}`);
    const l = perf.rig.limbs[key];
    if (gripping(doc, key, from, to) || (l.kind === 'arm' && (prop?.both || prop?.side === l.side))) {
      throw new Error(`На отрезке кисть держит предмет: ${allowed.get(key)?.title ?? key}`);
    }
  }
  const limits = new Map(bones.map(i => [i, { from, to }]));
  const legs = [...affected.keys()].filter(key => perf.rig.limbs[key].stands);
  if (legs.length) {
    const grounds = stanceOf(perf, doc, sources, duration, fps);
    for (const key of legs) for (const i of affected.get(key)) keepStance(perf, limits.get(i), grounds, key, peak, duration);
  }
  if ([...limits.values()].some(l => Math.min(peak - l.from, l.to - peak) < 1 / fps - EPS)) {
    throw new Error('До опоры слишком близко, чтобы плавно смешать движения');
  }

  const mapTime = t => blendDonorTime(base, donor, t);
  const layer = newLayer('Смешивание движений');
  for (const i of bones) {
    const r = rotationCurve(perf, doc, sources, source, i, mapTime, limits.get(i), peak, fps, weight);
    if (r) layer.bones[perf.names[i]] = { r };
  }
  if (!Object.keys(layer.bones).length) throw new Error('В выбранных частях движения совпадают');
  doc.layers.push(layer);
  return { layer };
}
