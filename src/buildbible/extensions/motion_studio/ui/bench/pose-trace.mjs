// SceneFilm stores positions relative to CharacterMotor, not to the parent bone.
// Consequently only samples with the world root can tell how far a boot moved on the floor.
const object = v => v && typeof v === 'object' && !Array.isArray(v);
const point = v => Array.isArray(v) && v.length === 7 && v.every(Number.isFinite) &&
  v.slice(0, 3).every(n => Math.abs(n) < 1e6) && Math.abs(Math.hypot(...v.slice(3)) - 1) < .02;
const bad = why => { throw new Error(why); };
export const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
export const angle = (a, b) => 2 * Math.acos(Math.min(1, Math.abs(a.slice(3).reduce((s, v, i) =>
  s + v * b[i + 3], 0)) / (Math.hypot(...a.slice(3)) * Math.hypot(...b.slice(3))))) * 180 / Math.PI;

export function transform(t, p, inverse = false) {
  const x = t[3], y = t[4], z = t[5], w = inverse ? -t[6] : t[6];
  const a = inverse ? p[0] - t[0] : p[0], b = inverse ? p[1] - t[1] : p[1], c = inverse ? p[2] - t[2] : p[2];
  const i = 2 * (y * c - z * b), j = 2 * (z * a - x * c), k = 2 * (x * b - y * a);
  return [a + w * i + y * k - z * j, b + w * j + z * i - x * k, c + w * k + x * j - y * i].map((v, n) => inverse ? v : v + t[n]);
}

function bonesOf(dict, frame) {
  if (!object(dict)) bad('Нет позы в кадре ' + frame);
  const keys = Object.keys(dict);
  if (!keys.length || keys.length > 512 || keys.some(k => !k || k.length > 260 || !point(dict[k]))) bad('Неверные координаты костей в кадре ' + frame);
  return keys;
}

export function readTrace(log) {
  if (log?.unity !== true || !object(log.frames) || !Number.isFinite(log.fps) || log.fps <= 0 || log.fps > 1000)
    bad('Выбери запись поз Unity с частотой кадров и костями.');
  const measured = log.schema === 'unity-poses/2';
  if (log.schema && !measured) bad('Неизвестная версия записи поз.');
  const ids = Object.keys(log.frames);
  if (!ids.length || ids.length > 36000 || ids.some(id => !/^(0|[1-9]\d{0,8})$/.test(id))) bad('Проверь номера и количество кадров записи.');
  const names = new Set(), rows = [];
  let previous = -1;
  for (const id of ids) {
    const after = log.frames[id], keys = bonesOf(after, id);
    for (const k of keys) names.add(k);
    if (names.size > 512) bad('Слишком много разных костей в одной записи.');
    const s = measured && Object.hasOwn(log.samples || {}, id) ? log.samples[id] : null;
    if (s && (!object(s) || !point(s.root) || !Number.isFinite(s.time) || s.time < 0 || s.time < previous))
      bad('Неверное время или положение персонажа в кадре ' + id);
    const time = s ? s.time : Number(id) / log.fps, before = s?.before;
    if (s?.supports != null) {
      if (!object(s.supports) || Object.keys(s.supports).length > 128 ||
          Object.entries(s.supports).some(([k,v]) => !k || k.length > 512 || !point(v)))
        bad('Неверные данные опоры в кадре ' + id);
    }
    if (s) previous = time;
    if (before) bonesOf(before, id);
    if (s?.beforeRoot != null && !point(s.beforeRoot)) bad('Неверное начало координат в кадре ' + id);
    const clips = Array.isArray(s?.clips) ? s.clips.filter(c => typeof c?.name === 'string' && Number.isFinite(c.weight)).slice(0, 40) : [];
    rows.push({ id: Number(id), time, after, before, root: s?.root, beforeRoot: s?.beforeRoot, clips, sample: s });
  }
  const parents = new Map(Object.entries(object(log.parents) ? log.parents : {}).filter(([k, v]) => names.has(k) && names.has(v) && k !== v));
  return { rows, names: [...names], parents, fps: log.fps, actor: typeof log.actor === 'string' ? log.actor : '', measured };
}

export function boneStats(trace, name) {
  const series = trace.rows.map((r, i) => {
    const at = r.after[name], before = r.before?.[name], prev = trace.rows[i - 1];
    if (!Array.isArray(at)) return null;
    const pos = r.root ? transform(r.root, at) : null;
    const del = Array.isArray(before) ? dist(at, before) : null;
    const deltaAngle = del === null ? null : angle(at, before);
    const change = pos && prev?.root && Array.isArray(prev.after[name]) && prev.id + 1 === r.id ?
      dist(pos, transform(prev.root, prev.after[name])) : null;
    return { pos, del, deltaAngle, change };
  });
  const peak = key => series.reduce((best, v, i) => v?.[key] != null && (best < 0 || v[key] > series[best][key]) ? i : best, -1);
  return { series, correction: peak('del'), turn: peak('deltaAngle'), move: peak('change') };
}
export function mostChanged(trace, limit = 6) {
  const peaks = new Map();
  trace.rows.forEach(({ before, after }, i) => {
    if (!before) return;
    for (const [k, v] of Object.entries(before)) {
      if (!Array.isArray(after[k])) continue;
      const diff = dist(v, after[k]);
      if (diff > .0001 && diff > (peaks.get(k)?.diff ?? 0)) peaks.set(k, { name: k, diff, i });
    }
  });
  return [...peaks.values()].sort((a, b) => b.diff - a.diff).slice(0, limit);
}
