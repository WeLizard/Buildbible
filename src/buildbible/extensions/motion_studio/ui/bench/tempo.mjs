// How fast the movement goes: `doc.tempo` — [{ from, to, rate }], seconds of the base clip and how many times as fast as it
// was made it goes there. The assembly keeps the time of the base clip, so keys, holds and the video stay where they are;
// the new time is only in the file that goes out and in what the screen plays (no DOM, no three.js).

export const SLOWEST = 0.25, FASTEST = 4;
const EDGE = 0.2;         // seconds of the movement a change of its pace takes: a body gathers speed, it does not click into it
const STEP = 1 / 240;

/** How much of its own pace a stretch has at `t`: 1 inside, 0 outside, a smooth way between; none at the ends of the clip. */
function share({ from, to }, t, [start, end]) {
  if (t < from || t > to) return 0;
  const edge = Math.min(EDGE, (to - from) / 3), smooth = x => { const k = Math.min(1, Math.max(0, x)); return k * k * (3 - 2 * k); };
  return Math.min(from <= start + 1e-3 ? 1 : smooth((t - from) / edge), to >= end - 1e-3 ? 1 : smooth((to - t) / edge));
}

/** How many times as fast as it was made the movement goes at `t`; `clip` — where what goes out begins and ends. */
export const paceAt = (doc, t, clip) => (doc.tempo || []).reduce((v, s) => v * s.rate ** share(s, t, clip), 1);

/** The time of the clip that goes out: `long` — seconds it lasts, `at(u)` — the second of the movement shown at its second `u`. */
export function outTime(doc, from, to) {
  if (!doc.tempo?.length) return { long: to - from, at: u => Math.min(to, from + u) };
  const n = Math.max(1, Math.ceil((to - from) / STEP)), step = (to - from) / n, gone = new Float64Array(n + 1);
  for (let k = 0; k < n; k += 1) gone[k + 1] = gone[k] + step / paceAt(doc, from + (k + 0.5) * step, [from, to]);
  return { long: gone[n], at: u => {
    if (u <= 0) return from;
    if (u >= gone[n]) return to;
    let a = 0, b = n;
    while (b - a > 1) { const m = (a + b) >> 1; if (gone[m] <= u) a = m; else b = m; }
    return from + (a + (u - gone[a]) / (gone[b] - gone[a])) * step;
  } };
}

/** The second of the video at second `t` of a clip, by `times` — [[second of the clip, second of its video], …]. Past the
 *  ends both go on together; without times they are one. */
export function onVideo(times, t) {
  if (!times?.length) return t;
  const [first, last] = [times[0], times.at(-1)], k = times.findIndex(p => p[0] > t);
  if (k < 1) { const [a, x] = k < 0 ? last : first; return x + t - a; }
  const [a, x] = times[k - 1], [b, y] = times[k];
  return x + (y - x) * (t - a) / (b - a);
}

/** Those times the other way: the second of the clip that shows a second of the video. */
export const offVideo = times => times?.map(([t, v]) => [v, t]);

/** Such times of the clip that goes out: cut and with another pace it no longer goes with its video by itself. `of(t)` — the
 *  second of the video at second `t` of the movement. Only the moments where the line bends are kept. */
export function videoTimes(doc, from, to, of) {
  const { long, at } = outTime(doc, from, to), n = Math.max(1, Math.ceil(long * 30)), all = Array.from({ length: n + 1 }, (_, k) => [long * k / n, of(at(long * k / n))]);
  const bend = (a, b) => {
    let far = 2e-3, most = -1;
    for (let k = a + 1; k < b; k += 1) { const off = Math.abs(all[k][1] - onVideo([all[a], all[b]], all[k][0])); if (off > far) { far = off; most = k; } }
    return most < 0 ? [all[b]] : [...bend(a, most), ...bend(most, b)];
  };
  return [all[0], ...bend(0, n)].map(p => p.map(v => Math.round(v * 1e4) / 1e4));
}

/** The stretch goes `rate` times as fast from now on, whatever was said of it before; 1 — as it was made. The pace of the
 *  whole clip (`setWhole`) stays under it. */
export function setPace(doc, from, to, rate) {
  const left = (doc.tempo || []).flatMap(s => (s.whole || s.to <= from + 1e-3 || s.from >= to - 1e-3 ? [s] : [{ ...s, to: from }, { ...s, from: to }].filter(x => x.to - x.from > 0.05)));
  doc.tempo = (Math.abs(rate - 1) < 1e-3 ? left : [...left, { from, to, rate }]).sort((a, b) => a.from - b.from);
}

/** The whole clip, `long` seconds of the movement, goes `rate` times as fast; the pace of its stretches is counted from there. */
export function setWhole(doc, long, rate) {
  const left = (doc.tempo || []).filter(s => !s.whole);
  doc.tempo = Math.abs(rate - 1) < 1e-3 ? left : [{ from: 0, to: long, rate, whole: true }, ...left];
}

/** What is wrong with a tempo written by hand, or ''. */
export function badTempo(tempo, long) {
  if (!Array.isArray(tempo)) return 'tempo в сборке — список отрезков: [{"from": секунда, "to": секунда, "rate": во сколько раз быстрее}]';
  for (const { from, to, rate } of tempo) {
    if (!(from >= 0 && to > from && from < long)) return `tempo: отрезок ${from}–${to} с не лежит в движении: оно длится ${Math.round(long * 100) / 100} с`;
    if (!(rate >= SLOWEST && rate <= FASTEST)) return `tempo: rate ${rate} — от ${SLOWEST} (вчетверо медленнее) до ${FASTEST} (вчетверо быстрее)`;
  }
  return '';
}
