// Output time (music and camera) and source time (pose incl. all morphs) are independent.
// A monotone Hermite curve hits each sync point exactly and cannot reverse a limb between anchors.
const mix = (a, b, t) => a + (b - a) * t;
const ease = t => t * t * (3 - 2 * t);
function segment(keys, t) {
  let i = 0;
  while (i + 1 < keys.length && keys[i + 1].at <= t) i++;
  return i;
}

function timing(keys) {
  const rates = keys.slice(1).map((b, i) => {
    const a = keys[i];
    if (b.at <= a.at || b.source <= a.source) throw Error('Точки синхронизации должны идти по порядку внутри отрезка движения и музыки.');
    return (b.source - a.source) / (b.at - a.at);
  });
  const slope = keys.map((_, i) => i === 0 ? rates[0] : i === rates.length ? rates[i - 1] : 2 / (1 / rates[i - 1] + 1 / rates[i]));
  return t => {
    const i = segment(keys, t), a = keys[i], b = keys[i + 1];
    if (!b) return a.source;
    const d = b.at - a.at, u = (t - a.at) / d;
    return mix(a.source, b.source, ease(u)) + d * u * (1 - u) * ((1 - u) * slope[i] - u * slope[i + 1]);
  };
}

export function timeline(p, length) {
  const available = (length - p.start_s) / p.speed;
  if (!(available > 0) || !Number.isFinite(available)) throw Error('Начало фрагмента выходит за пределы движения.');
  // A baked 550-sample take spans 549 intervals. Keep the final authored pose for one full frame.
  const count = p.duration_s ? Math.round(p.duration_s * p.fps) : Math.ceil(available * p.fps - 0.0001) + 1;
  const duration = count / p.fps, last = (count - 1) / p.fps;
  if (count < 2 || duration > 180) throw Error('Укажите отрезок от двух кадров до 180 секунд.');
  if (p.duration_s && last > available + .0001) throw Error('Выбранное движение короче отрезка. Уменьшите длительность или скорость.');
  if (p.fade_s > duration || p.audio_fade_s > duration) throw Error('Затухание длиннее клипа.');
  if (p.eyes && !p.fade_s) throw Error('Для свечения глаз укажите длительность затемнения.');
  if (p.accents.some(t => t >= duration)) throw Error('Световой акцент за пределами клипа.');
  const sync = [{ at: 0, source: p.start_s }, ...p.sync, { at: last, source: Math.min(length, p.start_s + last * p.speed) }];
  const warp = timing(sync);
  const shots = [...p.shots];
  if (!shots.length || shots[0].at !== 0) shots.unshift({ at: 0, camera: p.camera, yaw: p.yaw, elevation: p.elevation, framing: p.framing, cut: true });
  if (shots.some((s, i) => s.at > last + .0001 || (i && s.at <= shots[i - 1].at))) throw Error('Расположите планы камеры по порядку до последнего кадра.');
  const time = i => i / p.fps;
  // what lies between two hard cuts, in output frames: the first one of a take is the first that is seen after its cut
  const first = at => { let i = 0; while (i < count && time(i) < at) i++; return i; };
  const starts = [0, ...shots.slice(1).filter(s => s.cut).map(s => first(s.at)), count];
  const takes = starts.slice(1).map((next, k) => ({ from: starts[k], to: next - 1 })).filter(t => t.to >= t.from);
  function view(i) {
    const t = time(i), j = segment(shots, t), a = shots[j], b = shots[j + 1];
    if (!b || b.cut) return { ...a, next: a.camera, blend: 0 };
    const f = ease((t - a.at) / (b.at - a.at)), delta = ((b.yaw - a.yaw + 540) % 360) - 180;
    return { camera: a.camera, next: b.camera, blend: f, yaw: a.yaw + f * delta,
      elevation: mix(a.elevation, b.elevation, f), framing: mix(a.framing, b.framing, f) };
  }
  return { count, duration, shots, takes, sync, time, source: i => warp(time(i)), view };
}
