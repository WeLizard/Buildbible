// What the figure of a video does, on the character at once: a draft in the page while the capture proper takes its
// minutes, and the look into a camera that tells whether the whole body is in the picture. The reader (MediaPipe Pose
// Landmarker, in the page) gives 33 points of a body in metres and in the picture; here they become turns of the bones.
// In one view what is nearer and what is farther is a guess of the reader: it sees a man who stands straight as stooping
// by 25° with bent knees. A video that shows its figure from the side too tells the depth itself (`Depth`). A draft is
// looked at and never kept.
//
// The way the points become turns (a limb is aimed by its direction, its twist comes from the plane it bends in and fades
// out as it straightens, the hips go by the picture) is taken from prompt2rig, Copyright 2026 blendi-remade, Apache-2.0
// (`draft.LICENSE.txt`), `public/retarget.js`; made anew for any skeleton the workshop reads, its own hinges and its own hand.
import { hingeOf, isHuman } from './anatomy.mjs';
import { joints } from './carry.mjs';
import { Calmer, READER } from './facelive.mjs';
import { standOf } from './stand.mjs';
import { lengthOf, readVideo } from './views.mjs';

const NOSE = 0, EYE = [2, 5], EAR = [7, 8], SHOULDER = [11, 12], ELBOW = [13, 14], WRIST = [15, 16], LITTLE = [17, 18], INDEX = [19, 20], THUMB = [21, 22],
  HIP = [23, 24], KNEE = [25, 26], ANKLE = [27, 28], HEEL = [29, 30], TOE = [31, 32];
const SURE = 0.35, GAP = 0.4;                      // a point less sure than this is not believed; a leap in time begins anew
const EASE = 24;                                   // degrees the middle joint of a finger is bent in a hand at ease
const LARGE = 640;                                 // pixels of the part of a picture that is given to the reader
const PLACES = [0.02, 0.18, 0.34, 0.5, 0.66, 0.82, 0.97];  // of a video, to know where its figure ever is
const SMALL = 0.35, RIM = 0.004;                   // of the height of the picture: a figure too small to read; the very edge
const BURSTS = [0.12, 0.45, 0.78], RUN = 10, BEAT = 1 / 12;  // where a video is tried before its draft is shown, looks at each place, seconds between them
const WOBBLE = 0.13, SPIN = 4, FLIP = 45;          // limbs that change their length, degrees the hips turn between two looks as a rule, and what is a leap
const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const mean = (p, [a, b]) => p[a].map((v, i) => (v + p[b][i]) / 2);

/** What is drawn over the picture: the left limbs one colour, the right ones another, so a mix-up of them is seen. */
export const LINES = [
  ['mid', [[11, 12], [23, 24], [11, 23], [12, 24], [7, 8], [0, 7], [0, 8]]],
  ['left', [[11, 13], [13, 15], [15, 19], [15, 17], [23, 25], [25, 27], [27, 29], [29, 31], [27, 31]]],
  ['right', [[12, 14], [14, 16], [16, 20], [16, 18], [24, 26], [26, 28], [28, 30], [30, 32], [28, 32]]],
];
const INK = { mid: '#e8f4f8', left: '#2fd4e6', right: '#ffb23e' };

/** The bones of the figure over the picture it was read from. `g` — a canvas of the size of the picture. */
export function drawBones(g, seen) {
  const { width, height } = g.canvas;
  g.clearRect(0, 0, width, height);
  if (!seen) return;
  const thick = Math.max(2, height / 220);
  g.lineCap = 'round';
  for (const [side, pairs] of LINES) {
    g.strokeStyle = g.fillStyle = INK[side];
    for (const [a, b] of pairs) {
      const sure = Math.min(seen.sure[a], seen.sure[b]);
      if (sure < 0.15) continue;
      g.globalAlpha = 0.25 + 0.7 * smooth(0.15, 0.7, sure); g.lineWidth = thick;
      g.beginPath(); g.moveTo(...seen.flat[a]); g.lineTo(...seen.flat[b]); g.stroke();
      for (const p of [a, b]) { g.beginPath(); g.arc(...seen.flat[p], thick * 1.15, 0, 7); g.fill(); }
    }
  }
  g.globalAlpha = 1;
}

/** What of the body the picture lacks, in words for the one who films; an empty list — all of it is there. */
export function lacking(seen) {
  if (!seen) return ['Тела не видно: встаньте в кадр целиком.'];
  const { flat, sure, w, h } = seen, out = [], gone = list => list.every(i => sure[i] < SURE || flat[i][0] < w * RIM || flat[i][0] > w * (1 - RIM) || flat[i][1] < h * RIM || flat[i][1] > h * (1 - RIM));
  if (gone([NOSE, ...EYE])) out.push('Не видно головы.');
  const feet = [0, 1].filter(s => gone([TOE[s], HEEL[s]])), hands = [0, 1].filter(s => gone([WRIST[s], INDEX[s]]));
  if (feet.length) out.push(feet.length > 1 ? 'Не видно стоп: отойдите дальше.' : 'Одной стопы не видно.');
  if (hands.length) out.push(hands.length > 1 ? 'Не видно рук.' : 'Одной руки не видно.');
  const ys = flat.filter((_, i) => sure[i] > SURE).map(p => p[1]);
  if (!out.length && ys.length && Math.max(...ys) - Math.min(...ys) < h * SMALL) out.push('Вы далеко: подойдите ближе.');
  return out;
}

const LIMBS = [[23, 25], [24, 26], [25, 27], [26, 28], [11, 13], [12, 14]];
const middle = list => [...list].sort((a, b) => a - b)[list.length >> 1];
/** Whether the reader knows this figure: a drawn animal it takes for a human whose limbs grow and shrink and who faces now
 *  here, now there. `runs` — looks taken one after another at several places of a video, null where nobody was found.
 *  Measured on 15 videos of a human and of two drawn animals: a human's hips turn by 2° between two looks at most as a rule. */
export function known(runs) {
  const all = runs.flat(), seen = all.filter(Boolean);
  if (seen.length < all.length * 0.6 || seen.length < 4) return false;
  const spread = LIMBS.map(([a, b]) => { const l = seen.map(s => Math.hypot(...s.world[a].map((v, i) => v - s.world[b][i]))), m = l.reduce((x, y) => x + y, 0) / l.length; return Math.sqrt(l.reduce((x, y) => x + (y - m) ** 2, 0) / l.length) / m; });
  const way = s => Math.atan2(s.world[HIP[0]][2] - s.world[HIP[1]][2], s.world[HIP[0]][0] - s.world[HIP[1]][0]) * 180 / Math.PI;
  const turns = runs.flatMap(run => run.slice(1).map((s, i) => (s && run[i] ? Math.abs((way(s) - way(run[i]) + 540) % 360 - 180) : null)).filter(v => v !== null));
  return middle(spread) < WOBBLE || !(middle(turns) > SPIN || turns.filter(v => v > FLIP).length > 1);
}

/** Looks at a video at several places without showing it. */
async function tryOn(body, url, room) {
  const v = document.createElement('video'), { frameAt } = await import('/static/kit/frame-at.mjs'), lost = () => new Error('ролик не читается');
  v.muted = true; v.preload = 'auto';
  try {
    await new Promise((done, fail) => { v.onloadeddata = done; v.onerror = () => fail(lost()); v.src = url; });
    const runs = [], whole = await lengthOf(v);
    for (const place of BURSTS) {
      const run = [], from = Math.max(0, Math.min(whole * place, whole - RUN * BEAT));
      for (let k = 0; k < RUN; k += 1) { if (!await frameAt(v, from + k * BEAT + 0.001, { longest: 20000 })) throw lost(); run.push(body.look(v, performance.now(), room)); }
      runs.push(run);
    }
    return runs;
  } finally { v.onerror = null; v.removeAttribute('src'); v.load(); }
}

const trunkOf = f => Math.hypot(...mean(f, SHOULDER).slice(0, 2).map((v, i) => v - mean(f, HIP)[i])) || 1;

/** The depth of the points of the front view, read from the view beside it. The width of one picture is the depth of the
 *  other; which way it goes and which limb is which is settled over the video and not anew in every picture. */
export class Depth {
  constructor() { Object.assign(this, { way: 0, size: null, own: { arm: 0, leg: 0 } }); }

  next(front, side) {
    if (!front || !side) return front;
    const { world, flat } = front, both = (f, i) => i.every(k => f.sure[k] > SURE);
    if (!both(front, HIP) || !both(side, HIP) || !both(side, SHOULDER)) return front;
    const metres = Math.hypot(...mean(world, SHOULDER).slice(0, 2).map((v, i) => v - mean(world, HIP)[i])) / trunkOf(flat);
    // the side view may be drawn larger or smaller: told by the height of the whole figure, and slowly
    const tall = f => Math.max(...[...ANKLE, ...HIP].map(i => f.flat[i][1])) - Math.min(...[...SHOULDER, ...EAR].map(i => f.flat[i][1])), size = tall(front) / Math.max(1, tall(side));
    if (size > 0.4 && size < 2.5) this.size = this.size === null ? size : this.size + (size - this.size) * 0.05;
    const unit = metres * (this.size ?? 1), seat = mean(side.flat, HIP), x = i => (side.flat[i][0] - seat[0]) * unit;
    const faces = Math.sign(world[HIP[0]][0] - world[HIP[1]][0]) * -(side.flat[NOSE][0] - mean(side.flat, EAR)[0]) * unit;
    this.way = this.way * 0.98 + faces;
    const s = this.way < 0 ? -1 : 1, deep = i => s * x(i), out = world.map(p => [...p]), hip = mean(world, HIP);
    // the reader mixes up left and right from the side: they are told by how high they are and by the guess of the front view
    const swap = (name, joints) => {
      const agree = joints.reduce((sum, [l, r]) => sum + (world[l][2] - world[r][2]) * (deep(l) - deep(r)) + 3 * (world[l][1] - world[r][1]) * (side.flat[l][1] - side.flat[r][1]) * unit, 0);
      this.own[name] = this.own[name] * 0.8 + agree;
      return this.own[name] < 0;
    };
    const turned = { arm: swap('arm', [ELBOW, WRIST]), leg: swap('leg', [KNEE, ANKLE]) };
    const middle = pair => (deep(pair[0]) + deep(pair[1])) / 2, z = i => world[i][2];
    for (const pair of [SHOULDER, HIP]) for (const i of pair) out[i][2] = hip[2] + (pair === HIP ? 0 : middle(pair)) + z(i) - mean(world, pair)[2];
    const chain = (name, pairs) => { for (const k of [0, 1]) for (let n = 1; n < pairs.length; n += 1) {
      const i = pairs[n][k], from = pairs[n - 1][k], seen = pairs[n][turned[name] ? 1 - k : k], base = pairs[n - 1][turned[name] ? 1 - k : k];
      const step = side.sure[seen] > SURE && side.sure[base] > SURE ? deep(seen) - deep(base) : z(i) - z(from);
      out[i][2] = out[from][2] + step;
    } };
    chain('arm', [SHOULDER, ELBOW, WRIST]); chain('leg', [HIP, KNEE, ANKLE]);
    for (const k of [0, 1]) {
      for (const i of [LITTLE[k], INDEX[k], THUMB[k]]) out[i][2] = out[WRIST[k]][2] + z(i) - z(WRIST[k]);
      const o = turned.leg ? 1 - k : k, sees = side.sure[HEEL[o]] > SURE && side.sure[TOE[o]] > SURE;
      for (const [i, j] of [[HEEL[k], HEEL[o]], [TOE[k], TOE[o]]]) out[i][2] = out[ANKLE[k]][2] + (sees ? deep(j) - deep(ANKLE[o]) : z(i) - z(ANKLE[k]));
    }
    const skull = side.sure[EAR[0]] > SURE && side.sure[EAR[1]] > SURE ? hip[2] + middle(EAR) : mean(out, SHOULDER)[2] + mean(world, EAR)[2] - mean(world, SHOULDER)[2];
    for (let i = 0; i <= 10; i += 1) out[i][2] = skull + z(i) - mean(world, EAR)[2];
    return { ...front, world: out };
  }
}

/** The points of a body → the pose of a character, one moment after another. */
export class Draft {
  constructor(perf) {
    const T = perf.T, { limbs } = perf.rig, at = i => perf.restWorld[i], mid = (a, b) => at(a).clone().add(at(b)).multiplyScalar(0.5);
    Object.assign(this, { T, perf, able: isHuman(perf) && Boolean(limbs.armR && limbs.legR) && perf.rig.hips >= 0 });
    if (!this.able) return;
    const { armL, armR, legL, legR } = limbs, chest = mid(armL.upper, armR.upper), seat = mid(legL.upper, legR.upper), up = chest.clone().sub(seat);
    this.j = joints(perf);
    this.turn = new T.Quaternion().setFromUnitVectors(new T.Vector3(0, 0, 1), perf.front.clone().setY(0).normalize());  // the video looks along −Z
    this.left = new T.Vector3(0, 1, 0).cross(perf.front).normalize();
    this.trunk = up.length();
    this.hips0 = this.frame(at(legL.upper).clone().sub(at(legR.upper)), up).invert();
    this.chest0 = this.frame(at(armL.upper).clone().sub(at(armR.upper)), up).invert();
    this.rest();
    this.hinges = new Map(Object.values(limbs).map(l => [l, hingeOf(T, perf, l)]));
    // what may touch the floor and how thick it is there: a foot as it stands, the rest by the size of the body
    const thick = k => perf.height * k, { world } = standOf(perf), floor = Math.min(...world.map(p => p.y), 0);
    this.low = [...[legL, legR].flatMap(l => [l.end, l.toe].filter(i => i >= 0).map(i => [i, world[i].y - floor])),
      ...[armL, armR].flatMap(l => [[l.upper, thick(0.05)], [l.lower, thick(0.025)], [l.end, thick(0.02)]]), [legL.lower, thick(0.03)], [legR.lower, thick(0.03)], [perf.rig.hips, thick(0.07)], ...(this.j.head >= 0 ? [[this.j.head, thick(0.04)]] : [])];
    this.floor = floor;
    this.ease = Object.fromEntries(['L', 'R'].map(S => [S, Math.max(0, EASE - this.curl(S))]));
    this.again();
  }

  /** Forget what was before: another video, another place in it. */
  again() { Object.assign(this, { calm: new Calmer(1.7, 4), flatCalm: new Calmer(2, 0.02), t: null, ground: null, size: 0, kept: {} }); }
  /** Where the figure stands is told from here on. */
  anew() { this.again(); this.from = null; }

  frame(x, near) {
    const { T } = this, X = x.clone().normalize(), Z = new T.Vector3().crossVectors(X, near).normalize();
    return new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(X, new T.Vector3().crossVectors(Z, X), Z));
  }

  /** How much the fingers of this hand are bent in the file already. */
  curl(S) {
    const { perf } = this, bends = [];
    for (const [name, c] of Object.entries(perf.rig.fingers[S])) if (name !== 'thumb' && c.length > 2) {
      const [a, b, d] = c.map(i => perf.restWorld[i]);
      bends.push(b.clone().sub(a).angleTo(d.clone().sub(b)) * 180 / Math.PI);
    }
    return bends.length ? bends.reduce((s, v) => s + v, 0) / bends.length : 0;
  }

  rest() {
    const { perf } = this;
    perf.bones.forEach((b, i) => { b.position.copy(perf.rest[i].p); b.quaternion.copy(standOf(perf).toes.get(i) || perf.rest[i].q); });
    perf.root.updateMatrixWorld(true);
  }

  /** The turn of a bone in the world, told from its rest. */
  set(i, turn) {
    if (!(i >= 0)) return;
    const { perf, T } = this, b = perf.bones[i];
    b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(turn).multiply(perf.restTurn[i])).normalize();
    b.updateMatrixWorld(true);
  }
  now(i) { return this.perf.turnOf(i); }
  at(i) { return this.perf.bones[i].getWorldPosition(new this.T.Vector3()); }

  /** Swing the bone so that `to`, the next joint, lies the way `way` from it; the twist it has stays. */
  aim(i, to, way, share = 1) {
    const { T } = this, turn = new T.Quaternion().setFromUnitVectors(this.at(to).sub(this.at(i)).normalize(), way.clone().normalize());
    if (share < 1) turn.slerp(new T.Quaternion(), 1 - share);
    this.set(i, turn.multiply(this.now(i)));
  }

  limb(limb, upper, lower) {
    const { T, perf } = this, u = upper.clone().normalize(), l = lower.clone().normalize(), across = u.clone().cross(l), much = across.length();
    this.aim(limb.upper, limb.lower, u);
    const axis = perf.restWorld[limb.lower].clone().sub(perf.restWorld[limb.upper]), hinge = this.hinges.get(limb), plain = this.now(limb.upper), w = smooth(0.15, 0.45, much);
    // a knee seen as bent forward is the guess of the depth and not a knee: then it only swings
    if (w > 0 && across.normalize().angleTo(hinge.clone().applyQuaternion(plain)) < (limb.kind === 'leg' ? 1.3 : 2.6)) {
      const bent = this.frame(u, across).multiply(this.frame(axis, hinge).invert());
      this.set(limb.upper, plain.slerp(bent, w));
    }
    this.aim(limb.lower, limb.end, l);
  }

  hand(S, along, across) {
    const { perf, T } = this, f = perf.rig.fingers[S], limb = perf.rig.limbs[`arm${S}`], first = f.index || f.middle, last = f.pinky || f.ring;
    if (!first || !last || first === last) return;
    const at = i => perf.restWorld[i], a = at(first[0]).clone().add(at(last[0])).multiplyScalar(0.5).sub(at(limb.end)), c = at(first[0]).clone().sub(at(last[0]));
    const want = this.frame(along, across).multiply(this.frame(a, c).invert());
    this.set(limb.end, this.now(limb.end).slerp(want, 0.7));  // three points of a hand do not tell more
  }

  /**
   * One look of the reader on the character. `seen`: { world: 33 × [x, y, z] metres, flat: 33 × [x, y] pixels, sure: 33 },
   * `t` — seconds of the video. x of the reader goes to the right of the picture, y down, z away from the camera.
   */
  put(seen, t) {
    if (!this.able || !seen) return;
    const { T, perf, j } = this, { armL, armR, legL, legR } = perf.rig.limbs;
    if (this.t !== null && (t < this.t || t - this.t > GAP)) this.again();
    const flat = this.flatCalm.next(seen.flat.flat(), t), points = this.calm.next(seen.world.flat(), t);
    this.t = t;
    const p = Array.from({ length: 33 }, (_, i) => new T.Vector3(points[i * 3], -points[i * 3 + 1], -points[i * 3 + 2]).applyQuaternion(this.turn));
    const ok = (...ids) => ids.every(i => seen.sure[i] > SURE), way = (a, b) => p[b].clone().sub(p[a]), mid = ([a, b]) => p[a].clone().add(p[b]).multiplyScalar(0.5);
    // a limb that is not seen stays as it was seen last, one never seen hangs
    const known = (key, sure, make, plain) => (sure ? (this.kept[key] = make()) : this.kept[key] || plain());
    this.rest();

    const up = mid(SHOULDER).sub(mid(HIP)), seat = known('hips', ok(...HIP), () => this.frame(way(HIP[1], HIP[0]), up).multiply(this.hips0), () => new T.Quaternion());
    const chest = known('chest', ok(...SHOULDER), () => this.frame(way(SHOULDER[1], SHOULDER[0]), up).multiply(this.chest0), () => seat.clone());
    this.set(perf.rig.hips, seat);
    const spine = j.spine || [];
    spine.forEach((i, k) => this.set(i, seat.clone().slerp(chest, (k + 1) / spine.length)));
    if (j.head >= 0) {
      const head = known('head', ok(...EAR), () => { const across = way(EAR[1], EAR[0]); return this.frame(across, mid(EYE).sub(mid(EAR)).cross(across)).multiply(this.chest0); }, () => chest.clone());
      const neck = j.neck || [];
      neck.forEach((i, k) => this.set(i, chest.clone().slerp(head, 0.8 * (k + 1) / (neck.length + 1))));
      this.set(j.head, head);
    }
    const down = new T.Vector3(0, -1, 0);
    [['L', armL, legL], ['R', armR, legR]].forEach(([S, arm, leg], s) => {
      const out = this.left.clone().multiplyScalar(s ? -0.14 : 0.14), hang = () => [down.clone().add(out), down.clone().addScaledVector(perf.front, 0.25)], stand = () => [down.clone(), down.clone()];
      this.limb(arm, ...known(`arm${S}`, ok(SHOULDER[s], ELBOW[s], WRIST[s]), () => [way(SHOULDER[s], ELBOW[s]), way(ELBOW[s], WRIST[s])], hang));
      if (ok(WRIST[s], INDEX[s], LITTLE[s])) this.hand(S, mid([INDEX[s], LITTLE[s]]).sub(p[WRIST[s]]), way(LITTLE[s], INDEX[s]));
      if (this.ease[S]) perf.bendFingers(S, this.ease[S], 0);
      this.limb(leg, ...known(`leg${S}`, ok(HIP[s], KNEE[s], ANKLE[s]), () => [way(HIP[s], KNEE[s]), way(KNEE[s], ANKLE[s])], stand));
      if (leg.toe >= 0) {
        const sole = perf.restWorld[leg.toe].clone().sub(perf.restWorld[leg.end]).setY(0).normalize(), own = sole.clone().applyQuaternion(this.now(leg.end).multiply(perf.restTurn[leg.end]).multiply(standOf(perf).turn[leg.end].clone().invert()));
        const to = known(`foot${S}`, ok(HEEL[s], TOE[s]), () => way(HEEL[s], TOE[s]).normalize(), () => sole.clone().applyQuaternion(seat).setY(0).normalize());
        this.set(leg.end, new T.Quaternion().setFromUnitVectors(own, to).multiply(this.now(leg.end)));
      }
    });
    this.stand(flat, seen, t);
    return p;
  }

  /** Where the hips are: aside by the picture, over the floor by whatever of the body is the lowest, and higher in a leap. */
  stand(flat, seen) {
    const { perf, T } = this, pix = Array.from({ length: 33 }, (_, i) => [flat[i * 2], flat[i * 2 + 1]]), h = perf.rig.hips, hips = perf.bones[h];
    this.size = Math.max(trunkOf(pix), this.size * 0.995);  // a trunk that bends to the camera is shorter in the picture
    const metres = this.trunk / this.size, x = mean(pix, HIP)[0];
    this.from ??= x;
    const feet = [...HEEL, ...TOE].filter(i => seen.sure[i] > SURE).map(i => pix[i][1]);
    let leap = 0;
    if (feet.length) {
      const lowest = Math.max(...feet);
      this.ground = this.ground === null || lowest > this.ground ? lowest : this.ground + (lowest - this.ground) * 0.02;
      leap = Math.max(0, (this.ground - lowest) * metres - 0.12 * this.trunk);
    }
    const deep = Math.min(...this.low.map(([i, thick]) => this.at(i).y - thick - this.floor));
    const to = this.at(h).addScaledVector(this.left, (x - this.from) * metres);
    to.y += leap - deep;
    hips.position.copy(hips.parent.worldToLocal(to));
    hips.updateMatrixWorld(true);
  }
}

/** The reader of bodies, once for the page. `look(video, ms, room)` → { flat, world, sure, w, h } or null when nobody is there.
 *  `room` — the part of the picture to read, [x, y, wide, high] in shares: a figure that is small in the picture, an animal on
 *  two feet, is known when it is given large and alone. */
const readers = [];
export function openBody(which = 0) {  // each view has its own: a reader follows its figure from picture to picture
  readers[which] ??= (async () => {
    const { FilesetResolver, PoseLandmarker } = await import(`${READER}wasm/vision_bundle.mjs`).catch(() => { throw new Error('на этой Студии нет файлов, которые узнают тело'); });
    const files = await FilesetResolver.forVisionTasks(`${READER}wasm`);
    const make = delegate => PoseLandmarker.createFromOptions(files, { baseOptions: { modelAssetPath: `${READER}models/pose_landmarker.task`, delegate }, runningMode: 'VIDEO', numPoses: 1,
      minPoseDetectionConfidence: 0.2, minPosePresenceConfidence: 0.2, minTrackingConfidence: 0.2 });  // a drawn animal is a body it is little sure of
    const body = await make('GPU').catch(() => make('CPU')).catch(() => { throw new Error('на этой Студии нет модели, которая узнаёт тело'); });
    const part = document.createElement('canvas'), g = part.getContext('2d');
    let last = 0;
    return { look(video, ms, room = null) {
      if (!video.videoWidth) return null;
      last = Math.max(last + 1, Math.round(ms));  // its clock only goes forward
      const w = video.videoWidth, h = video.videoHeight, [x, y, wide, high] = room ? [room[0] * w, room[1] * h, room[2] * w, room[3] * h] : [0, 0, w, h];
      if (room) { const k = Math.min(1, LARGE / Math.max(wide, high)); part.width = Math.round(wide * k); part.height = Math.round(high * k); g.drawImage(video, x, y, wide, high, 0, 0, part.width, part.height); }
      const r = body.detectForVideo(room ? part : video, last), list = r.landmarks[0];
      if (!list || [...SHOULDER, ...HIP].reduce((s, i) => s + (list[i].visibility ?? 1), 0) / 4 < 0.3) return null;
      return { w, h, flat: list.map(q => [x + q.x * wide, y + q.y * high]), world: r.worldLandmarks[0].map(q => [q.x, q.y, q.z]), sure: list.map(q => q.visibility ?? 1) };
    } };
  })();
  readers[which].catch(() => { readers[which] = null; });
  return readers[which];
}

/**
 * «Черновик на персонаже» beside a video that is watched by itself.
 * ctx: { el, toast, bench, player() — the video, box() — where it stands, note(text), hero() — a promise of whether the character of
 * this movement stands in the scene, url() — of the video, views() — lay the page out anew }
 */
export function mountDraft(ctx) {
  const { el, toast, bench: B } = ctx, over = el('canvas', { class: 'bn-video-bones', hidden: true, 'aria-hidden': 'true' });
  const S = { busy: false, draft: null, body: null, beside: null, depth: null, shown: -1, quiet: 0, views: null, view: 0, era: 0, strange: new Set() };
  const on = () => Boolean(B.watch?.fit);
  function off() {
    if (B.watch) B.watch.fit = false;
    Object.assign(S, { draft: null, shown: -1 });
    over.hidden = true;
  }
  /** The bodies are read for somebody else now: a draft that stands goes away, one that is being made does not come. */
  function quit() { S.era += 1; if (on()) { off(); ctx.views(); ctx.repaint(); } }
  async function start() {
    if (S.busy || !B.watch?.path) return;
    const era = S.era;
    S.busy = true; ctx.repaint();
    try {
      const url = ctx.url(), [body, film, ready] = await Promise.all([openBody(), readVideo(url, document, PLACES).catch(() => null), ctx.hero()]);
      const here = () => era === S.era && Boolean(B.watch?.path) && ctx.url() === url;  // he may go on to another video meanwhile
      if (!ready || !here()) return;
      const runs = await tryOn(body, url, film?.views?.[0]), beside = film?.views ? await openBody(1) : null;
      if (!known(runs)) S.strange.add(url);
      if (!here()) return;
      if (S.strange.has(url)) { ctx.note('Эту фигуру черновик путает: он узнаёт людей и тех, кто сложен как человек.'); return; }
      const draft = new Draft(B.perf);
      if (!draft.able) { toast('Черновик делается только для тех, кто ходит на двух ногах и с двумя руками.', 'bad'); return; }
      draft.anew();
      Object.assign(S, { body, draft, depth: new Depth(), beside, shown: -1, quiet: 0, views: film?.views || null, view: 0 });
      if (!over.isConnected) ctx.box().appendChild(over);  // the page is laid out after this is mounted
      B.watch.fit = true; over.hidden = false;
      draft.rest();
      ctx.views();
    } catch (e) { off(); toast(`Черновик не получился: ${e.message}`, 'bad'); }
    finally { S.busy = false; ctx.repaint(); }
  }

  /** Every picture of the video that was not read yet. */
  function draw() {
    const player = ctx.player();
    if (!on() || !S.draft || player.readyState < 2 || player.seeking || player.currentTime === S.shown) return;
    if (S.draft.perf !== B.perf) { off(); ctx.views(); return; }
    S.shown = player.currentTime;
    const seen = S.body.look(player, performance.now(), S.views?.[S.view]), beside = seen && S.beside?.look(player, performance.now(), S.views[1 - S.view]);
    if (over.width !== player.videoWidth || over.height !== player.videoHeight) { over.width = player.videoWidth; over.height = player.videoHeight; }
    drawBones(over.getContext('2d'), seen);
    S.quiet = seen ? 0 : S.quiet + 1;
    if (S.quiet === 12 && S.views && !S.view) { S.view = 1; S.quiet = 0; S.draft.anew(); S.depth = new Depth(); }  // the front view stands to the left as a rule, not always
    if (S.quiet === 12) ctx.note('Фигуру в этом ролике черновик не узнаёт. Захват читает ролик по-другому, его стоит запустить.'); else if (seen && S.told) ctx.note('');
    S.told = S.quiet >= 12;
    S.draft.put(S.depth.next(seen, beside), player.currentTime);
  }

  return { on, off, quit, start, draw, get busy() { return S.busy; }, strange: () => Boolean(B.watch?.path) && S.strange.has(ctx.url()), flip: () => { if (on()) quit(); else start(); }, get draft() { return S.draft; } };
}
