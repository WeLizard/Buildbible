// How far every shape of this very character moves its face, and which strength of the shapes gives its face the same
// change as the face of the video.
//
// The channels of a face track say «the brow is lowered by 0.9 of a shape», but what a shape does at full differs from
// one character to another: the lowered brows of a soft face go a third of the way the brows of the video went, and the
// character looks calm. So the track also carries how far the brows, the lips and the corners of the mouth went
// (`moves`, shares of the distance between the outer corners of the eyes), the same is measured here on the surface of
// the character for every shape, and the strengths are found from the two.
//
// Better still is what the reader of the video itself sees on the character (`facecards.mjs`); the surface is for a face
// it does not see.
//
// Where a brow, a lip or a corner of the mouth is, the shapes tell themselves: it is what they move. No page, no scene.

const SIDES = ['Left', 'Right'];
/** What is compared, by the names of `moves` of a track (`face_track.py`), and how much each counts. */
const COUNT = { brow_in_l: 1, brow_in_r: 1, brow_out_l: 0.6, brow_out_r: 0.6, lip_up: 0.6, corner_l: 0.4, corner_r: 0.4, chin: 0.5, curve: 1, gap: 1, wide: 0.5 };
/** What makes a brow angry or sad is not how low it is but its tilt, and a shape lowers one end more than the other. */
const TILTS = { l: 1.4, r: 1.4 };
const pairs = names => names.flatMap(n => SIDES.map(s => n + s));
/** The shapes whose strength is found by it. */
export const FREE = ['browInnerUp', 'jawOpen', 'mouthPucker', 'mouthFunnel', 'mouthShrugUpper', ...pairs(['browDown', 'browOuterUp', 'noseSneer', 'mouthSmile', 'mouthFrown', 'mouthUpperUp', 'mouthLowerDown', 'mouthStretch'])];
/** The rest of the shapes that move the same places: they stay as they are and are taken into account. */
export const GIVEN = ['mouthClose', 'mouthRollLower', 'mouthRollUpper', 'mouthShrugLower', 'cheekPuff', ...pairs(['eyeBlink', 'mouthPress', 'mouthDimple'])];
/** A shape may go so far beyond its full strength: a soft face has to be pushed to look as furious as the video. */
export const TOP = 2;
/** But a jaw turns and lips slide over the teeth: a shape goes there in a straight line, and far beyond its full strength
 *  the teeth come out through the cheek. */
export const topOf = c => (c === 'jawOpen' ? 1.2 : /^mouth/.test(c) ? 1.5 : TOP);
/** No shape lowers the outer end of a brow, and without it a sad face looks stern: the shape that raises it goes back. */
const BACK = { browOuterUpLeft: -1.5, browOuterUpRight: -1.5 };
/** A mouth does not smile and frown at once: of the two the one the reader sees less stays as it saw it. Left free, they
 *  pull against each other and a small error of the measure turns a grim mouth into a grin. */
const AGAINST = Object.fromEntries(SIDES.flatMap(s => [[`mouthSmile${s}`, `mouthFrown${s}`], [`mouthFrown${s}`, `mouthSmile${s}`]]));
const ROLL = 0.5;
/** How much farther than its full strength a blink may go to shut an eye the brow holds open. */
const LID_TOP = 1.15;
/** What parts the lips over a shut jaw, and how wide a mouth reads that is still shut and that is surely open: a shut
 *  one that smiles or bends down reads up to 0.045, one with a slit to be seen 0.05 and more. */
const PARTS = ['mouthFunnel', 'mouthShrugUpper', ...pairs(['mouthUpperUp', 'mouthLowerDown'])], SHUT_AT = 0.045, OPEN_AT = 0.07;
const NEED = ['jawOpen', ...pairs(['eyeBlink', 'browDown', 'browOuterUp', 'mouthSmile', 'mouthFrown', 'mouthUpperUp', 'mouthLowerDown'])];
export const FACE_SHAPES = [...FREE, ...GIVEN];

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], less = (a, b) => a.map((v, i) => v - b[i]);
const unit = a => { const k = Math.hypot(...a) || 1; return a.map(v => v / k); };
const half = (a, b) => a.map((v, i) => (v + b[i]) / 2);

/**
 * @param position the points of the head at rest, xyz one after another
 * @param moved    Map(channel -> shifts of those points at full strength)
 * @returns {scale, width, ajar, places, change: Map(channel -> {name of a move: number})}, or null: too few shapes for a face
 */
export function measureShapes(position, moved) {
  if (NEED.some(c => !moved.has(c))) return null;
  const n = position.length / 3;
  /** How much a point belongs to what the shapes move, 0..1: the product, for shapes that meet in one place. */
  const reach = (...names) => {
    let out = null;
    for (const c of names) {
      if (!moved.has(c)) continue;
      const d = moved.get(c), far = new Float32Array(n);
      let most = 0;
      for (let i = 0; i < n; i += 1) most = Math.max(most, far[i] = Math.hypot(d[i * 3], d[i * 3 + 1], d[i * 3 + 2]));
      if (most) out = out ? out.map((v, i) => v * far[i] / most) : far.map(v => v / most);
    }
    return out || new Float32Array(n);
  };
  const tops = (a, share, fits = () => true) => {  // the points that belong there most
    let most = 0;
    for (let i = 0; i < n; i += 1) if (fits(i)) most = Math.max(most, a[i]);
    const list = [];
    if (most) for (let i = 0; i < n; i += 1) if (fits(i) && a[i] > most * share) list.push([i, a[i] / most - share]);
    return list;
  };
  const mean = (list, from) => { const p = [0, 0, 0]; let s = 0; for (const [i, w] of list) { s += w; for (let c = 0; c < 3; c += 1) p[c] += w * from[i * 3 + c]; } return p.map(v => v / (s || 1)); };

  const lids = SIDES.map(s => tops(reach(`eyeBlink${s}`), 0.3)), ends = SIDES.map(s => tops(reach(`mouthSmile${s}`, `mouthFrown${s}`, `mouthStretch${s}`), 0.7));
  const eye = lids.map(l => mean(l, position)), corner = ends.map(l => mean(l, position));
  const right = unit(less(eye[0], eye[1])), centre = half(...eye);  // `right`: to the left hand of the character
  let up = less(centre, half(...corner));
  up = unit(less(up, right.map(v => v * dot(up, right))));
  const aside = i => dot(less([position[i * 3], position[i * 3 + 1], position[i * 3 + 2]], centre), right);
  const scale = Math.max(...lids[0].map(([i]) => aside(i))) - Math.min(...lids[1].map(([i]) => aside(i)));
  const width = dot(less(...corner), right);
  if (!(scale > 0) || !(width > 0)) return null;

  const inner = reach(moved.has('browInnerUp') ? 'browInnerUp' : 'browDownLeft'), both = c => { const [a, b] = SIDES.map(s => reach(c + s)); return a.map((v, i) => v + b[i]); };
  const near = i => Math.abs(aside(i)) < scale * 0.12;
  const places = {
    brow_in_l: tops(inner, 0.6, i => aside(i) > scale * 0.05), brow_in_r: tops(inner, 0.6, i => aside(i) < -scale * 0.05),
    brow_out_l: tops(reach('browOuterUpLeft'), 0.6), brow_out_r: tops(reach('browOuterUpRight'), 0.6),
    upper: tops(both('mouthUpperUp'), 0.7, near), lower: tops(both('mouthLowerDown'), 0.7, near), chin: tops(reach('jawOpen'), 0.85, near), corner_l: ends[0], corner_r: ends[1],
  };
  // how far the lips stand apart at rest: a mouth drawn a little open is not shut by going back to its rest
  const lift = both('mouthUpperUp'), drop = both('mouthLowerDown'), tall = i => position[i * 3] * up[0] + position[i * 3 + 1] * up[1] + position[i * 3 + 2] * up[2];
  const lip = (a, b) => tops(a, 0.6, i => near(i) && a[i] > b[i] * 2), edgeOf = (l, side) => l.reduce((m, [i]) => Math.max(m, side * tall(i)), -Infinity);
  const lips = [lip(lift, drop), lip(drop, lift)], over = -edgeOf(lips[0], -1), under = edgeOf(lips[1], 1), apart = (over - under) / scale, ajar = Number.isFinite(apart) ? Math.min(0.08, Math.max(0, apart)) : 0;
  // the edges of the lips themselves, where they meet: a lip that rolls in goes away as a whole, its edge may not
  const rims = lips.map((l, k) => l.filter(([i]) => Math.abs(tall(i) - (k ? under : over)) < scale * 0.01));
  // an eye is shut when the edge of the upper lid has come down on the lower one; a lowered brow brings it a part of the way
  const lid = SIDES.map(s => {
    const d = moved.get(`eyeBlink${s}`), most = Math.max(...lids[SIDES.indexOf(s)].map(([i]) => Math.hypot(d[i * 3], d[i * 3 + 1], d[i * 3 + 2])));
    return tops(reach(`eyeBlink${s}`), 0.8).map(([i]) => {
      let under = -1, near_ = scale * 0.1;
      for (let k = 0; k < n; k += 1) {
        if (Math.hypot(d[k * 3], d[k * 3 + 1], d[k * 3 + 2]) > most * 0.25) continue;
        const far = Math.hypot(...[0, 1, 2].map(c => position[i * 3 + c] + d[i * 3 + c] - position[k * 3 + c]));
        if (far < near_) { near_ = far; under = k; }
      }
      return [i, under];
    });
  });
  const narrows = (l, d) => { const high = i => (i < 0 ? 0 : d[i * 3] * up[0] + d[i * 3 + 1] * up[1] + d[i * 3 + 2] * up[2]); return l.reduce((s, [i, k]) => s + high(k) - high(i), 0) / (l.length || 1); };
  const opening = lid.map((l, k) => narrows(l, moved.get(`eyeBlink${SIDES[k]}`))), shuts = (k, d) => (opening[k] > scale * 0.02 ? narrows(lid[k], d) / opening[k] : 0);
  const change = new Map();
  for (const [channel, d] of moved) {
    const go = Object.fromEntries(Object.entries({ ...places, rim_up: rims[0], rim_low: rims[1] }).map(([k, l]) => [k, mean(l, d)])), high = k => dot(go[k], up) / scale;
    change.set(channel, {
      brow_in_l: high('brow_in_l'), brow_in_r: high('brow_in_r'), brow_out_l: high('brow_out_l'), brow_out_r: high('brow_out_r'),
      lip_up: -high('upper'), chin: high('chin'), corner_l: high('corner_l'), corner_r: high('corner_r'),
      curve: (high('corner_l') + high('corner_r') - high('upper') - high('lower')) / 2, gap: high('upper') - high('lower'), slit: high('rim_up') - high('rim_low'),
      wide: dot(less(go.corner_l, go.corner_r), right) / scale, lid_l: shuts(0, d), lid_r: shuts(1, d),
    });
  }
  // for the folds of the skin (`wrinkles.mjs`): the eyes, their outer corners, the wings of the nose
  const far = (l, side) => { let best = -1, most = -Infinity; for (const [i] of l) if (side * aside(i) > most) { most = side * aside(i); best = i; } return Array.from(position.slice(best * 3, best * 3 + 3)); };
  const wing = SIDES.map((s, k) => mean(tops(reach(`noseSneer${s}`, `mouthUpperUp${s}`), 0.5, i => (k ? -1 : 1) * aside(i) > 0), position));
  const tallOf = p => p.reduce((s, v, c) => s + v * up[c], 0), seam = [over, under].every(Number.isFinite) && apart > -0.05 ? (over + under) / 2 : tallOf(half(...corner));
  const out = [right[1] * up[2] - right[2] * up[1], right[2] * up[0] - right[0] * up[2], right[0] * up[1] - right[1] * up[0]], jaw = reach('jawOpen');
  let edge = -Infinity, tip = Infinity;  // the bottom of the chin: the lowest place of the jaw that still looks forward
  const ahead = i => position[i * 3] * out[0] + position[i * 3 + 1] * out[1] + position[i * 3 + 2] * out[2], front = i => jaw[i] > 0.5 && near(i);
  for (let i = 0; i < n; i += 1) if (front(i)) edge = Math.max(edge, ahead(i));
  for (let i = 0; i < n; i += 1) if (front(i) && ahead(i) > edge - scale * 0.22) tip = Math.min(tip, tall(i));
  const marks = { centre, tip: centre.map((v, c) => v + up[c] * (Math.min(tip, seam - scale * 0.15) - tallOf(centre))), seam: centre.map((v, c) => v + up[c] * (seam - tallOf(centre))), eye_l: eye[0], eye_r: eye[1], out_l: far(lids[0], 1), out_r: far(lids[1], -1), ...(moved.has('noseSneerLeft') ? { nose_l: wing[0], nose_r: wing[1] } : {}) };
  return { scale, width, up, right, ajar, marks, places: Object.fromEntries(Object.entries(places).map(([k, l]) => [k, mean(l, position)])), change };
}

/** The mouth is where the reader goes wrong on a drawn face, a brow it sees. */
const OF_MOUTH = ['jawOpen', 'mouthPucker', 'mouthFunnel', ...pairs(['mouthSmile', 'mouthFrown', 'mouthStretch', 'mouthUpperUp', 'mouthLowerDown'])], MOUTH_GOES = ['curve', 'gap', 'wide', 'lip_up', 'chin', 'corner_l', 'corner_r'], LIKE = 0.6;
/** Whether what the reader sees of the shapes on this face can be true. It sees less than there is, but the same way: a jaw
 *  that opens parts the lips, a smile lifts the corners. On some faces it takes the shade under the nose for the mouth, and
 *  then a laugh would be fitted by nonsense; the surface knows what every shape does.
 *  @param seen of `seenShapes` @param surface of `measureShapes` */
export function believable(seen, surface) {
  let both = 0, one = 0, other = 0;
  for (const c of OF_MOUTH) for (const m of MOUTH_GOES) {
    const a = (seen.change.get(c)?.[m] || 0) * COUNT[m], b = (surface.change.get(c)?.[m] || 0) * COUNT[m];
    both += a * b; one += a * a; other += b * b;
  }
  return both > LIKE * Math.sqrt(one * other);
}

/** Lips that touch in the video touch here. The reader sees no slit of a millimetre, so to it a raised upper lip moves
 *  nothing, and a grim shut mouth used to bare its teeth; the surface of the face knows. What parts the lips goes back
 *  until they meet, and when that is not enough, the jaw after it; a mouth that is open in the video stays as open.
 *  @param now [{c, by, v}]: a shape, what it does to the slit at full strength and how strong it is
 *  @returns c -> the share of its strength it keeps */
function lipsMeet(now, seen) {
  const firm = Math.max(0, Math.min(1, (OPEN_AT - seen) / (OPEN_AT - SHUT_AT))), sum = fits => now.reduce((s, p) => s + (fits(p) ? p.v * p.by : 0), 0);
  const parts = p => PARTS.includes(p.c) && p.v * p.by > 0, jaw = p => p.c === 'jawOpen';
  const over = sum(() => true) - Math.max(0, seen) * (1 - firm), own = sum(parts), its = sum(jaw), left = (much, all) => (all > 0 ? 1 - firm * Math.max(0, Math.min(1, much / all)) : 1);
  const lips = left(over, own), bite = left(over - own, its);
  return p => (parts(p) ? lips : jaw(p) ? bite : 1);
}

/** Puts what is put by hand onto the strengths of a track (`side` 1) or takes it off them (-1); null: nothing is. */
function byHand(track) {
  const names = track.hand?.names || [], own = names.length, width = track.channels.length, at = names.map(c => track.channels.indexOf(c));
  if (!own || track.hand.data.length < track.n * own) return null;
  return (data, side) => { for (let f = 0; f < track.n; f += 1) at.forEach((c, j) => { if (c >= 0) data[f * width + c] = Math.min(Math.max(1, topOf(names[j])), Math.max(0, data[f * width + c] + side * track.hand.data[f * own + j])); }); };
}

/** The share of its way a lid has to go itself: the brow pushed far down for a furious look has brought it a part of the
 *  way already, and a blink at full strength over it used to pull the lid past the lower one. A raised brow holds the lid
 *  up, and there the blink goes a little farther.
 *  @param at c -> how strong the shape is now
 *  @returns {eyeBlinkLeft, eyeBlinkRight}: by how much to multiply the blink */
export function lidsMeet(surface, at) {
  const rest = side => { let s = 1; for (const [c, m] of surface.change) if (!c.startsWith('eyeBlink')) s -= (m[side] || 0) * (at(c) || 0); return Math.max(0, Math.min(LID_TOP, s)); };
  return { eyeBlinkLeft: rest('lid_l'), eyeBlinkRight: rest('lid_r') };
}

/**
 * The same track with the strengths this face needs. What a person has put by hand (`hand`) is no measurement: it is
 * taken off before the fit and put on after it, as strong as it was put. A track by a voice (`moves.by` is 'surface') was measured on the
 * surface of a head and is to be fitted to the surface of this one, not to what the reader of a video sees.
 * @param measured {change, rest}: of `measureShapes` or `seenShapes`; `rest` (the calm face of the character by the same
 *                 reader) makes a mouth that is turned down in the video turned down here too, however kind the character
 *                 looks at rest
 * @param surface  of `measureShapes`: whether the lips of this face really meet, and its lids
 * @returns {track, short: Map(move -> share of the way the shapes cannot go)}; the track itself when it has no `moves`
 */
export function fitFace(track, measured, surface = null) {
  const names = track.moves?.names, width = track.channels.length;
  if (!measured || !names || track.moves.data.length < track.n * names.length) return { track, short: new Map() };
  const seen = names.map(name => ({ name, count: COUNT[name], of: (m, from) => m[from(name)] })).filter(m => m.count);
  for (const [side, count] of Object.entries(TILTS)) if (names.includes(`brow_in_${side}`) && names.includes(`brow_out_${side}`)) seen.push({ name: `tilt_${side}`, count, of: (m, from) => m[from(`brow_in_${side}`)] - m[from(`brow_out_${side}`)] });
  const at = c => track.channels.indexOf(c), known = list => list.filter(c => measured.change.has(c) && at(c) >= 0);
  // a track by a voice: it was measured on a head, not seen in a picture, and says when the lips touch (`shut`)
  const shut = track.moves.shut, own_ = shut ? ['mouthClose'] : [];
  const free = known([...FREE, ...own_]), given = known(GIVEN.filter(c => !own_.includes(c))), F = free.length, hand = byHand(track), data = Float32Array.from(track.data);
  if (hand) { hand(data, -1); track = { ...track, data: Float32Array.from(data) }; }
  const does = c => seen.map(m => m.of(measured.change.get(c), name => name) * m.count), rows = free.map(does), others = given.map(does);
  // the lips of the measured head roll in on every «m»; the thin lips of a drawn face would be gone altogether
  if (shut) for (const c of ['mouthRollLower', 'mouthRollUpper']) if (at(c) >= 0) for (let f = 0; f < track.n; f += 1) data[f * width + at(c)] *= ROLL;
  const cross = rows.map(a => rows.map(b => a.reduce((s, v, i) => s + v * b[i], 0)));
  /** The mouth has a zero of its own, the straight line: the more it bends, the more it is its place that has to be the
   *  same as in the video, not the way it went. */
  const between = name => (measured.rest && track.moves.rest ? track.moves.rest[names.indexOf(name)] - (measured.rest[name] ?? 0) : 0), apart = between('curve');
  const nearer = (v, by) => v + by * Math.min(1, Math.abs(v) / Math.max(0.05, 2 * Math.abs(by)));
  /** A small mouth bared in a fury grows by as much as a wide one can never do: it is as wide as that one then, and not wider still. */
  const wider = Math.min(0, between('wide'));
  const toward = (m, v) => (m.name === 'curve' ? nearer(v, apart) : m.name === 'wide' && v > 0 ? nearer(v, wider) : v);
  // what the reader itself said holds a shape in its place; past the full strength it is held twice as hard. Whether the
  // jaw is open it sees well, how far it does not: lips apart over clenched teeth are not an open mouth, so a jaw it
  // calls shut is held firmly, and one that is open goes as far as the mouth of the video
  const gap = seen.findIndex(m => m.name === 'gap'), close = free.indexOf('mouthClose'), jaw = free.indexOf('jawOpen');
  // lips closed over an open jaw: the shape goes just as far as the jaw has to be made up for, farther they would cross
  const upTo = close < 0 || jaw < 0 ? 0 : Math.max(0, -rows[jaw][gap] / Math.min(-1e-6, rows[close][gap]));
  // lips are measured by the mouth they belong to: under the huge eyes of a drawn face a small mouth would gape
  const theirs = shut ? track.moves.mouth : track.moves.rest?.[names.indexOf('wide')], own = measured.rest?.wide || (measured.width || 0) / measured.scale, share = theirs && own ? own / theirs : 1;
  // seen in a video, only the opening goes by the mouth, and a large mouth is not opened wider for it
  const ofLips = names.map(n => (n.startsWith('brow') ? 1 : shut ? share : /^(gap|chin|lip_up)$/.test(n) ? Math.min(1, share) : 1));
  const least = free.map(c => BACK[c] || 0), tops_ = free.map(topOf), rival = free.map(c => at(AGAINST[c])), HELD = 4e-4, SHUT = 2e-2, short = new Map(), w = new Float64Array(F);
  const slit = surface && !shut && names.includes('gap') ? c => surface.change.get(c)?.slit || 0 : null;
  for (let f = 0; f < track.n; f += 1) {
    const own = free.map(c => track.data[f * width + at(c)]);
    const other = rival.map(i => (i < 0 ? 0 : track.data[f * width + i]));
    const hold = free.map((c, j) => (shut ? HELD : c === 'jawOpen' ? HELD + SHUT * Math.max(0, 1 - own[j] / 0.2) : HELD + SHUT * Math.min(1, Math.max(0, other[j] - own[j]) / 0.3)));
    const went = track.moves.data.slice(f * names.length, (f + 1) * names.length).map((v, i) => v * ofLips[i]);
    const goal = seen.map((m, i) => toward(m, m.of(went, name => names.indexOf(name))) * m.count - given.reduce((s, c, j) => s + others[j][i] * data[f * width + at(c)], 0));
    if (shut) {
      const others_ = given.reduce((s, c, j) => s + others[j][gap] * data[f * width + at(c)], 0), want = Math.max(0, went[names.indexOf('gap')]) - (measured.ajar || 0) * shut[f] - others_;
      // lips rolled in are not lips apart: the jaw is not opened to make up for them while the mouth is shut
      goal[gap] = want > 0 && others_ < 0 ? want + Math.max(others_, -want) * shut[f] : want;
    }
    // lips that touch have to touch here too, whatever else is given up for it: a «m» with an open mouth is not one
    const firm = shut ? (1 + 3 * shut[f]) ** 2 - 1 : 0;
    const pull = rows.map(r => r.reduce((s, v, i) => s + v * goal[i], firm * r[gap] * goal[gap]));
    for (let turn = 0; turn < 60; turn += 1) {
      let most = 0;
      for (let j = 0; j < F; j += 1) {
        let rest = pull[j] + hold[j] * own[j];
        for (let k = 0; k < F; k += 1) if (k !== j) rest -= (cross[j][k] + firm * rows[j][gap] * rows[k][gap]) * w[k];
        const all = cross[j][j] + firm * rows[j][gap] ** 2 + hold[j];
        let v = rest / all;
        if (v > 1) v = (rest + hold[j]) / (all + hold[j]);
        v = Math.min(j === close ? upTo * w[jaw] : tops_[j], Math.max(least[j], v));
        most = Math.max(most, Math.abs(v - w[j])); w[j] = v;
      }
      if (most < 1e-3) break;
    }
    if (slit) {
      const now = free.map((c, j) => ({ c, by: slit(c), v: w[j] })), others_ = given.map(c => ({ c, by: slit(c), v: data[f * width + at(c)] }));
      const keeps = lipsMeet([...now, ...others_], track.moves.data[f * names.length + names.indexOf('gap')]);
      now.forEach((p, j) => { w[j] *= keeps(p); });
    }
    free.forEach((c, j) => { data[f * width + at(c)] = w[j]; });
    if (surface) for (const [c, k] of Object.entries(lidsMeet(surface, c => (at(c) < 0 ? 0 : data[f * width + at(c)])))) if (at(c) >= 0) data[f * width + at(c)] *= k;
    seen.forEach((m, i) => {
      if (Math.abs(goal[i]) < 0.05 * m.count) return;
      const got = rows.reduce((s, r, j) => s + r[i] * w[j], 0);
      short.set(m.name, Math.max(short.get(m.name) || 0, 1 - got / goal[i]));
    });
  }
  if (hand) hand(data, 1);
  return { track: { ...track, data }, short };
}
