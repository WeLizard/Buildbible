// The points of a face as a person sets them: what parts they make, how they lie down on a line he has drawn with a pencil, what goes along
// with a moved one. Nothing of the page is here. A point is [x, y] as in character/marks.py: x to the character's own left, y up.

const RING = ['in', 'top_in', 'top', 'top_out', 'out', 'low_out', 'low', 'low_in'], OVER = RING.slice(0, 5), SIDES = ['l', 'r'];
const sides = make => SIDES.map(make), over = part => (part.lines || []).flatMap(l => l.ids);
/** The parts in the order they are set. ``lines`` — how the points are joined; ``more`` — points that belong here and no line gives them;
 *  ``path`` — the stroke the hint shows, on a face whose eyes stand at ±35; ``sided`` — a part that is on both sides, and one of them is drawn. */
export const PARTS = [
  { id: 'eye', title: 'Глаза', colour: '#5fdbe8', sided: true, closed: true, lines: sides(s => ({ ids: RING.map(k => `eye_${s}_${k}`), closed: true })), path: [[16, 6], [22, 16], [35, 22], [48, 17], [55, 8], [48, -2], [35, -6], [22, -2]],
    how: 'Обведите глаз по самому краю век. Начните в уголке у носа и ведите поверху, по кругу.' },
  { id: 'fold', title: 'Складки век', colour: '#8db3ff', sided: true, lines: sides(s => ({ ids: OVER.map(k => `fold_${s}_${k}`) })), path: [[15, 15], [24, 27], [36, 32], [49, 27], [58, 17]],
    how: 'Проведите дугу над глазом там, где веко складывается, когда глаз открыт. Ведите от носа к виску.' },
  { id: 'brow', title: 'Брови', colour: '#ffbf4d', sided: true, lines: sides(s => ({ ids: ['in', 'mid', 'out'].map(k => `brow_${s}_${k}`) })), path: [[14, 38], [24, 45], [36, 47], [48, 45], [59, 38]],
    how: 'Проведите линию по середине брови от носа к виску. Нет брови — проведите там, где она была бы.' },
  { id: 'nose', title: 'Нос', colour: '#c0a5ff', closed: true, lines: [{ ids: ['nose_top', 'nose_l_side', 'nose_l', 'nose_low', 'nose_r', 'nose_r_side'], closed: true }], more: ['nose'], path: [[1, 6], [6, -8], [13, -21], [11, -29], [0, -32]],
    how: 'Обведите половину носа: от переносицы вниз по боку, вокруг ноздри и под нос.' },
  { id: 'mouth', title: 'Линия рта', colour: '#ff6d5a', lines: [{ ids: ['mouth_r', 'mouth_r_half', 'mouth_mid', 'mouth_l_half', 'mouth_l'] }], path: [[-27, -46], [-14, -51], [0, -53], [14, -51], [27, -46]],
    how: 'Проведите линию там, где губы смыкаются, от одного угла рта до другого. По ней рот и раскроется.' },
  { id: 'lips', title: 'Губы', colour: '#ff9dbb', closed: true, lines: [{ ids: ['mouth_r', 'lip_top_r', 'lip_top', 'lip_top_l', 'mouth_l', 'lip_low_l', 'lip_low', 'lip_low_r'], closed: true }], path: [[-27, -46], [-13, -42], [0, -43], [13, -42], [27, -46], [14, -60], [0, -63], [-14, -60]],
    how: 'Обведите обе губы по наружному краю. Начните в углу рта. У зверя без губ обведите полоску вокруг рта.' },
  { id: 'jaw', title: 'Челюсть', colour: '#86e08c', lines: [{ ids: ['jaw_r_ear', 'jaw_r', 'jaw_r_low', 'chin', 'jaw_l_low', 'jaw_l', 'jaw_l_ear'] }, { ids: ['chin_top', 'chin_front', 'chin', 'neck'] }], path: [[-68, -6], [-58, -42], [-32, -71], [0, -82], [32, -71], [58, -42], [68, -6]],
    how: 'Проведите по нижнему краю лица: от уха через подбородок к другому уху. Эта часть опускается, когда рот открыт.' },
  { id: 'cheek', title: 'Щёки', colour: '#ff9fe0', sided: true, closed: true, lines: sides(s => ({ ids: [`cheek_${s}`, `cheek_${s}_out`, `cheek_${s}_top`], closed: true })), path: [[48, -11], [59, -16], [62, -27], [55, -38], [44, -38], [36, -28], [38, -16]],
    how: 'Обведите щёку кружком: самое выпуклое место, которое поднимается при улыбке.' },
  { id: 'front', title: 'Лоб', colour: '#e9e27a', lines: [{ ids: ['temple_r', 'front_r_out', 'front_r_mid', 'front_r_in', 'front', 'front_l_in', 'front_l_mid', 'front_l_out', 'temple_l'] }], path: [[-65, 40], [-46, 61], [-22, 70], [0, 72], [22, 70], [46, 61], [65, 40]],
    how: 'Проведите дугу над бровями от виска до виска. До неё кожа тянется, когда брови поднимаются.' },
];
const HOME = new Map(PARTS.flatMap(p => [...over(p), ...(p.more || [])].map(id => [id, p.id])).reverse());
for (const id of over(PARTS.find(p => p.id === 'mouth'))) HOME.set(id, 'mouth');       // the corners are on the lips too, and belong to the line
export const partOf = id => HOME.get(id) || '';
export const pointsOf = id => [...HOME].filter(([, part]) => !id || part === id).map(([name]) => name);
/** The point that stands on the other side of the face; a point of the middle is its own twin. */
export const twin = id => id.split('_').map(k => ({ l: 'r', r: 'l' })[k] || k).join('_');

// ---- the face and the room it stands in ----

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], mean = list => list.reduce((s, x) => s + x, 0) / list.length;
/** ``frame`` — three rows: to the left of the character, up and forward. */
export const flat = (p, frame) => frame.map(row => dot(row, p));
export const solid = (q, frame) => [0, 1, 2].map(j => q[0] * frame[0][j] + q[1] * frame[1][j] + q[2] * frame[2][j]);
/** The line down the middle: ``to`` takes a point to [how far from it to the left, how high along it], ``back`` returns it. */
export function axisOf({ x = 0, y = 0, slope = 0 } = {}) {
  const k = Math.hypot(slope, 1), d = [slope / k, 1 / k], n = [1 / k, -slope / k];
  const to = p => [(p[0] - x) * n[0] + (p[1] - y) * n[1], (p[0] - x) * d[0] + (p[1] - y) * d[1]], back = ([u, v]) => [x + u * n[0] + v * d[0], y + u * n[1] + v * d[1]];
  return { to, back, other: p => { const [u, v] = to(p); return back([-u, v]); }, onto: p => back([0, to(p)[1]]) };
}
/** The nearest place where a ray meets the skin, null where it goes past. ``skin`` — nine numbers for every triangle. */
export function hitOf(skin, o, d) {
  let best = Infinity;
  for (let i = 0; i < skin.length; i += 9) {
    const ax = skin[i], ay = skin[i + 1], az = skin[i + 2], bx = skin[i + 3] - ax, by = skin[i + 4] - ay, bz = skin[i + 5] - az, cx = skin[i + 6] - ax, cy = skin[i + 7] - ay, cz = skin[i + 8] - az;
    const px = d[1] * cz - d[2] * cy, py = d[2] * cx - d[0] * cz, pz = d[0] * cy - d[1] * cx, det = bx * px + by * py + bz * pz;
    if (Math.abs(det) < 1e-18) continue;
    const tx = o[0] - ax, ty = o[1] - ay, tz = o[2] - az, u = (tx * px + ty * py + tz * pz) / det;
    if (u < 0 || u > 1) continue;
    const qx = ty * bz - tz * by, qy = tz * bx - tx * bz, qz = tx * by - ty * bx, v = (d[0] * qx + d[1] * qy + d[2] * qz) / det;
    if (v < 0 || u + v > 1) continue;
    const t = (cx * qx + cy * qy + cz * qz) / det;
    if (t > 1e-9 && t < best) best = t;
  }
  return best === Infinity ? null : o.map((v, k) => v + d[k] * best);
}

// ---- lines ----

const far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const longOf = (q, closed) => q.reduce((s, p, i) => s + (i || closed ? far(p, q[(i || q.length) - 1]) : 0), 0);
/** The same line by ``n`` points that stand equally far from one another. */
export function even(q, n, closed = false) {
  const line = closed ? [...q, q[0]] : q, long = longOf(line), out = [], step = long / (closed ? n : n - 1);
  if (!(long > 0)) return Array.from({ length: n }, () => [...q[0]]);
  for (let i = 1, gone = 0; i < line.length; i += 1) {
    const piece = far(line[i - 1], line[i]);
    while (out.length < n && out.length * step <= gone + piece + 1e-9 * long) { const k = piece ? Math.min(1, (out.length * step - gone) / piece) : 0; out.push(line[i - 1].map((v, j) => v + (line[i][j] - v) * k)); }
    gone += piece;
  }
  while (out.length < n) out.push([...line.at(-1)]);
  return out;
}
/** The trembling of the hand is taken out of an open line; its ends stay. */
const calmed = q => { let out = q; for (let k = 0; k < 3; k += 1) out = out.map((p, i) => { const r = Math.min(3, i, q.length - 1 - i), own = out.slice(i - r, i + r + 1); return [0, 1].map(j => mean(own.map(v => v[j]))); }); return out; };
/** A smooth line through all of the points, as the address of an SVG path. */
export function curve(p, closed = false) {
  if (p.length < 2) return '';
  const n = p.length, at = i => (closed ? p[(i + n) % n] : p[Math.min(n - 1, Math.max(0, i))]), say = v => v.toFixed(1);
  let out = `M${say(p[0][0])} ${say(p[0][1])}`;
  for (let i = 0; i < (closed ? n : n - 1); i += 1) {
    const [a, b, c, d] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    out += `C${[0, 1].map(k => say(b[k] + (c[k] - a[k]) / 6)).join(' ')} ${[0, 1].map(k => say(c[k] - (d[k] - b[k]) / 6)).join(' ')} ${say(c[0])} ${say(c[1])}`;
  }
  return closed ? `${out}Z` : out;
}
/** How high the line passes at this distance from the middle: from every place where it does, or from its nearest point. */
function levels(q, a, closed) {
  const out = [];
  for (let i = 0; i < q.length - (closed ? 0 : 1); i += 1) { const p = q[i], r = q[(i + 1) % q.length]; if ((p[0] - a) * (r[0] - a) <= 0 && p[0] !== r[0]) out.push(p[1] + (r[1] - p[1]) * (a - p[0]) / (r[0] - p[0])); }
  return out.length ? out : [q.reduce((m, p) => (Math.abs(p[0] - a) < Math.abs(m[0] - a) ? p : m))[1]];
}
const most = (q, of) => q.reduce((m, p) => (of(p) > of(m) ? p : m)), share = (q, k) => q[Math.round(k * (q.length - 1))];
/** The middle of what lies farthest: a circle drawn by hand is flat there, and one farthest point stands anywhere on it. */
const crest = (q, of) => { const all = q.map(of), high = Math.max(...all), own = q.filter((_, i) => all[i] > high - .06 * (high - Math.min(...all))); return [0, 1].map(k => mean(own.map(p => p[k]))); };
/** The eight points of a rim, as ``ring`` of marks.py has them: the corners, the middles of the lids, and where the line bulges most between. */
function rim(q) {
  const n = q.length, first = q.indexOf(most(q, p => -p[0])), last = q.indexOf(most(q, p => p[0])), turn = i => ((i % n) + n) % n;
  const halves = [1, -1].map(step => Array.from({ length: turn((last - first) * step) + 1 }, (_, i) => q[turn(first + i * step)])).sort((a, b) => mean(b.map(p => p[1])) - mean(a.map(p => p[1])));
  const out = { in: q[first], out: q[last] };
  ['top', 'low'].forEach((lid, h) => {
    const line = halves[h], mid = (q[first][0] + q[last][0]) / 2, half = line.indexOf(most(line, p => -Math.abs(p[0] - mid)));
    out[lid] = line[half];
    for (const [k, a, b] of [['in', 0, half], ['out', half, line.length - 1]]) {
      const piece = line.slice(a, b + 1), c = [piece.at(-1)[0] - piece[0][0], piece.at(-1)[1] - piece[0][1]], inner = piece.filter((_, i) => i > .15 * (piece.length - 1) && i < .85 * (piece.length - 1));
      out[`${lid}_${k}`] = most(inner.length ? inner : piece, p => Math.abs(c[0] * (p[1] - piece[0][1]) - c[1] * (p[0] - piece[0][0])));
    }
  });
  return out;
}
/** A line along a thing he has run round and not along: half-way between its upper and its lower edge. */
function spine(q) {
  const low = Math.min(...q.map(p => p[0])), wide = Math.max(...q.map(p => p[0])) - low;
  return Array.from({ length: 33 }, (_, i) => { const a = low + wide * (.04 + .92 * i / 32), at = levels(q, a, true); return [a, (Math.max(...at) + Math.min(...at)) / 2]; });
}

// One side of a part by its line. Here a point is [how far from the middle, how high]; what stands on the middle has no «S» in its name.
const LAID = {
  eye: q => Object.fromEntries(Object.entries(rim(q)).map(([k, p]) => [`eye_S_${k}`, p])),
  fold: q => Object.fromEntries(OVER.map((k, i) => [`fold_S_${k}`, share(q, i / 4)])),
  brow: q => ({ brow_S_in: share(q, 0), brow_S_mid: share(q, .5), brow_S_out: share(q, 1) }),
  cheek: q => ({ cheek_S: crest(q, p => -p[1]), cheek_S_top: crest(q, p => p[1]), cheek_S_out: crest(q, p => p[0]) }),
  nose(q, { tip }) {
    const wing = most(q, p => p[0]), top = most(q, p => p[1])[1], low = Math.min(...q.filter(p => p[0] < .5 * wing[0]).map(p => p[1])), v = (wing[1] + top) / 2;
    const beside = most(q.filter(p => p[1] >= wing[1]), p => -Math.abs(p[1] - v));
    return { nose_top: [0, top], nose_S_side: beside, nose_S: wing, nose_low: [0, low], nose: [0, low + tip * (top - low)] };
  },
  mouth(q) { const end = most(q, p => p[0]), a = end[0] / 2; return { mouth_S: end, mouth_S_half: [a, mean(levels(q, a))], mouth_mid: [0, mean(levels(q, 0))] }; },
  lips(q) {
    const wide = Math.max(...q.map(p => p[0])), near = Math.max(0, Math.min(...q.map(p => p[0]))) + .02 * wide, mid = levels(q, near, true), half = levels(q, wide / 2, true);
    return { lip_top: [0, Math.max(...mid)], lip_low: [0, Math.min(...mid)], lip_top_S: [wide / 2, Math.max(...half)], lip_low_S: [wide / 2, Math.min(...half)] };
  },
  jaw: q => ({ chin: [0, q[0][1]], jaw_S_low: share(q, .33), jaw_S: share(q, .66), jaw_S_ear: share(q, 1) }),
  front: q => ({ front: [0, q[0][1]], front_S_in: share(q, .24), front_S_mid: share(q, .5), front_S_out: share(q, .76), temple_S: share(q, 1) }),
};
const MANY = 120, TOGETHER = .3;    // points a stroke is read by; how near its ends come, to its length, when it goes round a thing
/** Where the points of a part lie on the stroke: ``{points: {id: [x, y]}}`` or ``{say}`` — why it will not do.
 *  ``size`` — how far apart the eyes are, ``pairs`` — one side also sets the other, ``tip`` — how high the tip of the nose is between its ends. */
export function pencil(id, stroke, { line = {}, size = 70, pairs = true, tip = .3 } = {}) {
  const part = PARTS.find(p => p.id === id), axis = axisOf(line), raw = stroke.map(p => axis.to(p)), calm = raw.length > 2 ? calmed(even(raw, MANY)) : raw, long = raw.length > 2 ? longOf(calm) : 0;
  if (long < .15 * size) return { say: 'Линия слишком короткая. Ведите по всей части лица, не отпуская.' };
  const round = far(raw[0], raw.at(-1)) < TOGETHER * long, q = part.closed ? even(raw, MANY, round) : even(calm, MANY), reach = w => Math.max(0, ...q.map(p => p[0] * w));
  const [left, right] = [reach(1), reach(-1)], main = left >= right ? 1 : -1, both = Math.min(left, right) > .3 * Math.max(left, right);
  if (part.sided && both) return { say: 'Линия перешла на другую сторону лица. Обводите одну сторону.' };
  const got = {};
  for (const w of !part.sided && both ? [1, -1] : [main]) {
    let own = q.map(([u, v]) => [u * w, v]);
    if (!part.closed) {
      if (part.sided) own = round ? spine(own) : own;
      else if (both) { const i = own.indexOf(most(own, p => -Math.abs(p[0]))), piece = [own.slice(0, i + 1), own.slice(i)].sort((a, b) => mean(b.map(p => p[0])) - mean(a.map(p => p[0])))[0]; own = piece.length > 1 ? even(piece, MANY) : own; }
      if (own[0][0] > own.at(-1)[0]) own.reverse();
    }
    const high = Math.max(...own.map(p => p[1])) - Math.min(...own.map(p => p[1]));
    if (part.closed && (!round && id !== 'nose' && !(id === 'lips' && !both) || high < .04 * size)) return { say: id === 'lips' ? 'Губы надо обвести целиком, с двух сторон, и вернуться туда, откуда начали.' : 'Линия не замкнулась. Обведите по кругу и вернитесь туда, откуда начали.' };
    const s = w > 0 ? 'l' : 'r';
    for (const [name, p] of Object.entries(LAID[id](own, { tip }))) (got[name.replace('S', s)] ||= []).push(p);
  }
  if (pairs) for (const name of Object.keys(got)) { const t = twin(name); if (t !== name) got[t] = got[name] = got[t] && got[t] !== got[name] ? [[(got[name][0][0] + got[t][0][0]) / 2, (got[name][0][1] + got[t][0][1]) / 2]] : got[name]; }
  return { points: Object.fromEntries(Object.entries(got).map(([name, list]) => [name, axis.back([mean(list.map(p => p[0])) * (name.split('_').includes('r') ? -1 : 1), mean(list.map(p => p[1]))])])) };
}

// ---- what goes along ----

/** A point nobody sees is reckoned from its neighbours: they are moved, and it goes with them until he sets it himself. */
const LEAN = { chin_top: ['lip_low', 'chin'], chin_front: ['chin'], neck: ['chin'], nose_top: ['eye_l_in', 'eye_r_in'], front: ['brow_l_in', 'brow_r_in'],
  ...Object.fromEntries(SIDES.flatMap(s => [...OVER.map(k => [`fold_${s}_${k}`, [`eye_${s}_${k}`]]), ...['in', 'mid', 'out'].map(k => [`front_${s}_${k}`, [`brow_${s}_${k}`]]), [`temple_${s}`, [`brow_${s}_out`]], [`nose_${s}_side`, [`nose_${s}`]],
    [`cheek_${s}`, [`mouth_${s}`]], [`cheek_${s}_top`, [`mouth_${s}`, `eye_${s}_low`]], [`cheek_${s}_out`, [`eye_${s}_out`]], [`jaw_${s}_low`, ['chin']]])) };
/** ``was`` — where all of the points stood, ``own`` — those he has set. Answers with the ones that go along. */
export function trail(was, own) {
  const out = {};
  for (const [id, from] of Object.entries(LEAN)) {
    if (own[id] || !was[id]) continue;
    const move = [0, 1].map(k => mean(from.map(a => (own[a] && was[a] ? own[a][k] - was[a][k] : 0))));
    if (Math.hypot(...move) > 0) out[id] = [was[id][0] + move[0], was[id][1] + move[1]];
  }
  return out;
}
