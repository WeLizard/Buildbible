// The face of a person before the camera, moment by moment, as the common shapes of a face. The reader (MediaPipe Face
// Landmarker, in the page) gives 478 points, 52 scores and the turn of the head; what is made of them here is the same as
// `media_workbench/face_track.py` makes of a video — a test runs both on the same numbers — so what the character does
// while a person plays is what stays in the take. The take itself is put together by the server, without the haste.
// Plain sums: no page and no scene here; `openReader` alone asks for the reader.

export const READER = '/api/workbench/ui/face-capture/';
// Points of the face mesh of the model. The subject's left eye is on the right of the picture.
const EYE_L = { lids: [[386, 374], [385, 380], [387, 373]], corners: [362, 263] }, EYE_R = { lids: [[159, 145], [158, 153], [160, 144]], corners: [33, 133] };
const MOUTH = [61, 291], LIPS = [13, 14], CHEEK = [[58, 288], [172, 397]], IOD = [33, 263], IRIS = [473, 468], HOLD = 4.2;
const POINTS = { brow_in_l: [285, 336, 295], brow_in_r: [55, 107, 65], brow_out_l: [276, 300, 283], brow_out_r: [46, 70, 53], eye_l: EYE_L.corners, eye_r: EYE_R.corners, nose: [2], lip_top: [LIPS[0]], lip_low: [LIPS[1]], corner_l: [MOUTH[1]], corner_r: [MOUTH[0]], chin: [152] };
export const KEYS = Object.keys(POINTS);
const FIRST = ['lid_l', 'lid_r', 'mouth_w', 'lip_gap', 'cheek_w', 'corner'], REST = ['brow_in_l', 'brow_in_r', 'brow_out_l', 'brow_out_r', 'brow_gap', 'lip_up', 'lip_low', 'corner_l', 'corner_r', 'chin', 'look_x_l', 'look_x_r', 'look_y_l', 'look_y_r', 'curve'];
export const MOVES = ['brow_in_l', 'brow_in_r', 'brow_out_l', 'brow_out_r', 'lip_up', 'corner_l', 'corner_r', 'chin', 'curve', 'gap', 'wide'];
const DEAD = 0.03, TILT_FAR = 50, DEG = 180 / Math.PI, SIDES = [['Left', 'l'], ['Right', 'r']];

const clip01 = v => Math.min(1, Math.max(0, v)), ramp = (v, a, b) => clip01((v - a) / (b - a));
const far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]), median = list => { const s = [...list].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

/** The square of the face by its eyes and mouth, [x, y, side]: its outline grows with an open mouth and jumps with a cap. */
export function held(points) {
  const mid = (a, b) => [(points[a][0] + points[b][0]) / 2, (points[a][1] + points[b][1]) / 2], eyes = [EYE_L, EYE_R].map(e => mid(...e.corners));
  const high = [(eyes[0][0] + eyes[1][0]) / 2, (eyes[0][1] + eyes[1][1]) / 2], low = mid(...MOUTH);
  return [(high[0] + low[0]) / 2, (high[1] + low[1]) / 2, HOLD * Math.hypot(far(...eyes), far(high, low))];
}

/** One look of the reader → one row of measurements (`face_worker.py` writes the same): { ok, s, h, g, p, at }.
 *  `points` are pixels [x, y, depth], `m` the turn of the head, rows of a 3×3; `scores` in the order of the channels. */
export function measure(points, m, scores, width) {
  const iod = Math.max(1e-6, far(points[IOD[0]], points[IOD[1]])), lid = eye => eye.lids.reduce((s, [u, d]) => s + far(points[u], points[d]), 0) / eye.lids.length / Math.max(1e-6, far(points[eye.corners[0]], points[eye.corners[1]]));
  const ux = (points[IOD[1]][0] - points[IOD[0]][0]) / iod, uy = (points[IOD[1]][1] - points[IOD[0]][1]) / iod, mid = (a, b) => [(points[a][0] + points[b][0]) / 2, (points[a][1] + points[b][1]) / 2], lips = mid(...LIPS), ends = mid(...MOUTH);
  const g = [lid(EYE_L), lid(EYE_R), far(points[MOUTH[0]], points[MOUTH[1]]) / iod, far(points[LIPS[0]], points[LIPS[1]]) / iod, CHEEK.reduce((s, [a, b]) => s + far(points[a], points[b]), 0) / CHEEK.length / iod, ((lips[0] - ends[0]) * -uy + (lips[1] - ends[1]) * ux) / iod];
  // the points in the space of the head: a bowed head is not lowered brows
  const axes = [0, 1, 2].map(c => { const v = m.map(r => r[c]), k = Math.hypot(...v) || 1; return v.map(x => x / k); });
  const at = list => { const q = [0, 1, 2].map(c => list.reduce((s, i) => s + points[i][c], 0) / list.length), w = [q[0], -q[1], -q[2]]; return axes.map(a => a[0] * w[0] + a[1] * w[1] + a[2] * w[2]); };
  const apart = (a, b) => Math.max(1e-6, Math.hypot(...a.map((v, i) => v - b[i]))), size = apart(at([IOD[0]]), at([IOD[1]])), left = at(EYE_L.corners), right = at(EYE_R.corners), middle = left.map((v, i) => (v + right[i]) / 2);
  const p = KEYS.flatMap(k => at(POINTS[k]).map((v, i) => (v - middle[i]) / size));
  const looks = [[IRIS[0], EYE_L, left], [IRIS[1], EYE_R, right]].map(([iris, eye, corner]) => (points.length > iris ? at([iris]).map((v, i) => (v - corner[i]) / apart(at([eye.corners[0]]), at([eye.corners[1]]))) : [0, 0]));
  return { ok: 1, s: scores, g, p: [...p, looks[0][0], looks[1][0], looks[0][1], looks[1][1]],
    h: [Math.atan2(m[0][2], m[2][2]) * DEG, Math.asin(Math.max(-1, Math.min(1, -m[1][2]))) * DEG, Math.atan2(m[1][0], m[1][1]) * DEG],
    at: held(points).map(v => v / width) };
}

/** What follows from the points: heights of the brows over the eyes, of the lips, where the eyes look. `bow`: the pitch the
 *  reader gives to the calm face that looks straight ahead. */
function shape(p, bow) {
  const c = Math.cos(bow / DEG), s = Math.sin(bow / DEG), x = Object.fromEntries(KEYS.map((k, i) => [k, p[i * 3]])), y = Object.fromEntries(KEYS.map((k, i) => [k, c * p[i * 3 + 1] - s * p[i * 3 + 2]]));
  return [y.brow_in_l - y.eye_l, y.brow_in_r - y.eye_r, y.brow_out_l - y.eye_l, y.brow_out_r - y.eye_r, x.brow_in_l - x.brow_in_r, y.nose - y.lip_top, y.lip_low - y.chin, y.corner_l, y.corner_r, y.chin, ...p.slice(KEYS.length * 3), (y.corner_l + y.corner_r - y.lip_top - y.lip_low) / 2];
}
const named = (g, p, bow) => { const all = [...g, ...shape(p, bow)]; return Object.fromEntries([...FIRST, ...REST].map((n, i) => [n, all[i]])); };

/** The calm face, from a few moments of it: everything is told as the way from there. */
export function calmOf(rows) {
  const seen = rows.filter(r => r.ok), of = key => seen[0][key].map((_, i) => median(seen.map(r => r[key][i])));
  return seen.length ? { s: of('s'), h: of('h'), g: of('g'), p: of('p') } : null;
}

/** Whether this is a calm face: it stood still over these moments, looks at the camera and does not hold the mouth open.
 *  Only from such a one may everything else be told. A blink does not count, a word or a turn of the head does. */
export function stands(rows) {
  const seen = rows.filter(r => r.ok), sway = (key, i) => { const list = seen.map(r => r[key][i]); return Math.max(...list) - Math.min(...list); };
  const { h, g } = calmOf(rows) || { h: [90], g: [] };
  return Math.abs(h[0]) < 18 && g[3] < 0.12 && seen.length > 5 && seen.length > rows.length * 0.8 && [0, 1, 2].every(i => sway('h', i) < 6) && sway('g', 2) < 0.08 && sway('g', 3) < 0.05;
}

/** How much lower an open eye is in the picture of a head that is bowed or thrown back by `pitch` degrees: a look at the
 *  floor is not shut eyes. The same as `tilted` of the server's reader. */
const tilted = pitch => Math.cos(Math.min(TILT_FAR, Math.abs(pitch)) / DEG);

/** A row of measurements → the face: { at: {shape: 0..1}, head: [yaw, pitch, roll], moves: { names, data, rest } }. */
export function readFace(row, calm, channels) {
  const bow = calm.h[1], now = named(row.g, row.p, bow), rest = named(calm.g, calm.p, bow), y = {}, g = {};
  channels.forEach((c, i) => { y[c] = c.startsWith('eyeLook') ? row.s[i] : clip01((row.s[i] - calm.s[i] - DEAD) / Math.max(1 / 3, 1 - calm.s[i] - DEAD)); });
  for (const n of FIRST) g[n] = n === 'corner' ? now[n] - rest[n] : now[n] / Math.max(rest[n], 1e-6);
  for (const n of ['lid_l', 'lid_r']) g[n] /= tilted(row.h[1] - bow);
  for (const n of REST) g[n] = now[n] - rest[n];
  const k = ramp(Math.abs(row.h[0]), 20, 38);  // a head turned aside hides one half of the face: it does what the other one does
  if (k) { const [hidden, seen] = row.h[0] < 0 ? ['r', 'l'] : ['l', 'r']; for (const n of ['brow_in_', 'brow_out_', 'corner_']) g[n + hidden] += (g[n + seen] - g[n + hidden]) * k; }
  // from aside the reader takes an open eye of a drawn face for a shut one: the lids go together, as the more open eye says
  const aim = ramp(Math.abs(row.h[0]), 12, 26), meet = (o, a, b, best) => { const to = best(o[a], o[b]); for (const n of [a, b]) o[n] += (to - o[n]) * aim; };
  if (aim) { meet(g, 'lid_l', 'lid_r', Math.max); for (const n of ['eyeBlink', 'eyeSquint']) if (`${n}Left` in y && `${n}Right` in y) meet(y, `${n}Left`, `${n}Right`, Math.min); }
  const put = (name, value, least = 0) => { y[name] = Math.max((y[name] || 0) * least, clip01(value)); };
  const aside = (g.look_x_l + g.look_x_r) / 2, high = (g.look_y_l + g.look_y_r) / 2, up = g.curve, smiles = ramp(up, -0.015, 0.015);
  for (const [side, e] of SIDES) {
    const inner = g[`brow_in_${e}`], outer = g[`brow_out_${e}`], lid = g[`lid_${e}`], down = ramp(-(0.75 * inner + 0.25 * outer), 0.015, 0.105);
    put(`browDown${side}`, down, 1); put(`browOuterUp${side}`, ramp(outer, 0.015, 0.09));
    put(`eyeBlink${side}`, ramp(1 - lid, 0.45, 0.8), 1); put(`eyeSquint${side}`, ramp(1 - lid, 0.1, 0.45) * (1 - y[`eyeBlink${side}`]), 1); put(`eyeWide${side}`, ramp(lid, 1.06, 1.4), 1 - down);
    put(`mouthSmile${side}`, ramp(up, 0.015, 0.1), smiles); put(`mouthFrown${side}`, ramp(-up, 0.015, 0.1), 1 - smiles);
    put(`mouthUpperUp${side}`, ramp(-g.lip_up, 0.02, 0.1), 1); put(`mouthLowerDown${side}`, ramp(-g.lip_low, 0.02, 0.1), 1); put(`mouthStretch${side}`, ramp(g.mouth_w, 1.05, 1.3) * (1 - smiles), 1);
    put(`noseSneer${side}`, 0.6 * y[`mouthUpperUp${side}`] * down, 1);
    const out = side === 'Left' ? aside : -aside;
    for (const [way, v] of [['Out', out / 0.28], ['In', -out / 0.28], ['Up', high / 0.22], ['Down', -high / 0.22]]) put(`eyeLook${way}${side}`, v * (1 - y[`eyeBlink${side}`]));
  }
  put('browInnerUp', ramp((g.brow_in_l + g.brow_in_r) / 2, 0.015, 0.1)); put('mouthPucker', ramp(1 - g.mouth_w, 0.15, 0.55), 1);
  const apart = now.lip_gap - rest.lip_gap;
  put('jawOpen', Math.max(Math.min(ramp(apart, 0.05, 0.5), ramp(-g.chin, 0.02, 0.22)), ramp(apart, 0.24, 0.5)), 1);
  return { at: y, head: row.h.map((v, i) => v - calm.h[i]), moves: { names: MOVES, data: [...MOVES.slice(0, -2).map(n => g[n]), apart, (g.mouth_w - 1) * rest.mouth_w], rest: [...MOVES.slice(0, -2).map(n => rest[n]), rest.lip_gap, rest.mouth_w] } };
}

const other = n => (/Left$/.test(n) ? n.replace(/Left$/, 'Right') : /Right$/.test(n) ? n.replace(/Right$/, 'Left') : /_l$/.test(n) ? n.replace(/_l$/, '_r') : n.replace(/_r$/, '_l'));
/** The face as a mirror shows it: left is right. */
export function mirrored({ at, head, moves }) {
  const side = n => (at[other(n)] === undefined ? at[n] : at[other(n)]), of = list => MOVES.map(n => list[MOVES.indexOf(other(n))]);
  return { at: Object.fromEntries(Object.keys(at).map(n => [n, side(n)])), head: [-head[0], head[1], -head[2]], moves: { names: MOVES, data: of(moves.data), rest: of(moves.rest) } };
}

/** A face as a track of one frame, for the player of the character (`Performer.live`). */
export const asTrack = ({ at, moves }) => { const channels = Object.keys(at); return { source: 'live', fps: 30, n: 1, channels, data: channels.map(c => at[c]), moves }; };

/** Quiet while a thing stands and quick when it moves (the One Euro filter), for a row of numbers. */
export class Calmer {
  constructor(slow = 1.4, quick = 0.04, unit = 1) { Object.assign(this, { slow, quick, unit, was: null, pace: null, t: 0 }); }
  next(row, t) {
    const dt = this.was ? Math.min(0.2, Math.max(1e-3, t - this.t)) : 0, a = hz => { const k = 2 * Math.PI * hz * dt; return k / (1 + k); };
    this.t = t;
    if (!this.was) { this.was = [...row]; this.pace = row.map(() => 0); return [...row]; }
    return row.map((v, i) => {
      this.pace[i] += ((v - this.was[i]) / dt - this.pace[i]) * a(1);
      return (this.was[i] += (v - this.was[i]) * a(this.slow + this.quick * Math.abs(this.pace[i]) / this.unit));
    });
  }
}

/** The rows of a take at even moments: a camera gives them when it can. `rows`: [{ t, ok, … }], seconds from its start. */
export function evenly(rows, fps, length = rows.at(-1).t) {
  const n = Math.max(1, Math.round(length * fps)), blank = { ok: 0, s: null, h: null, g: null, p: null, at: null };
  let k = 0;
  return Array.from({ length: n }, (_, f) => {
    const t = f / fps;
    while (k + 1 < rows.length && rows[k + 1].t <= t) k += 1;
    const a = rows[k], b = rows[Math.min(rows.length - 1, k + 1)], near = Math.abs(a.t - t) <= Math.abs(b.t - t) ? a : b;
    if (Math.abs(near.t - t) > 0.25 || !near.ok) return blank;
    const x = a.ok && b.ok && b.t > a.t ? clip01((t - a.t) / (b.t - a.t)) : near === a ? 0 : 1, from = a.ok ? a : near, to = b.ok ? b : near, mix = key => from[key].map((v, i) => Math.round((v + (to[key][i] - v) * x) * 1e5) / 1e5);
    return { ok: 1, s: mix('s'), h: mix('h'), g: mix('g'), p: mix('p'), at: mix('at') };
  });
}

/** Which of those even moments a row of the take stands at: the others are drawn between them. */
export const readAt = (rows, fps, n) => [...new Set(rows.filter(r => r.ok).map(r => Math.round(r.t * fps)))].filter(i => i < n);

/** The reader, once for the page. `look(video, t)` → { channels, row } or null when it sees no face. */
let reader = null;
export function openReader() {
  reader ??= (async () => {
    const { FilesetResolver, FaceLandmarker } = await import(`${READER}wasm/vision_bundle.mjs`).catch(() => { throw new Error('на этой Студии нет файлов, которые узнают лицо'); }), files = await FilesetResolver.forVisionTasks(`${READER}wasm`);
    const make = delegate => FaceLandmarker.createFromOptions(files, { baseOptions: { modelAssetPath: `${READER}models/face_landmarker.task`, delegate }, outputFaceBlendshapes: true, outputFacialTransformationMatrixes: true, runningMode: 'VIDEO', numFaces: 1 });
    const mesh = await make('GPU').catch(() => make('CPU'));
    let last = 0;
    return { look(video, ms) {
      if (!video.videoWidth) return null;
      last = Math.max(last + 1, Math.round(ms));  // its clock only goes forward
      const r = mesh.detectForVideo(video, last), w = video.videoWidth, h = video.videoHeight;
      if (!r.faceBlendshapes?.length) return null;
      const list = r.faceBlendshapes[0].categories.filter(c => c.categoryName !== '_neutral'), d = r.facialTransformationMatrixes[0].data;
      return { channels: list.map(c => c.categoryName), row: measure(r.faceLandmarks[0].map(q => [q.x * w, q.y * h, q.z * w]), [0, 1, 2].map(i => [d[i], d[4 + i], d[8 + i]]), list.map(c => c.score), w) };
    } };
  })();
  reader.catch(() => { reader = null; });
  return reader;
}
