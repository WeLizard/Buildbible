// Does the character do what the figure in the video does? A capture that read a video carries the points of the video
// as they were seen (`extras.filmed`), and every part of the character is compared with them at every frame, in both
// views. So nobody has to look for the places where the movement went wrong: the worst ones are listed.
//
// Two figures are never built alike, so places are not compared but ways: from the shoulder to the hand in shares of the
// arm, from the hip to the foot in shares of the leg, how the trunk leans, where the head and the feet point. What only
// one of the views sees counts by that view; where the two views of a drawn video contradict each other, everything
// between them is right. No page and no scene here.
import { joints } from './carry.mjs';

const DEG = 180 / Math.PI;
const SURE = 0.2;        // a point the video shows worse than this tells nothing
const CALM = 2;          // frames to each side: a point of the video trembles, its middle does not
const HIDDEN = 8;        // frames: a hand that is not seen for longer is told, its pose is a guess
const LEAST = 3;         // so many frames in a row are a trouble, fewer are a tremble of the points
/** How far a part may be from the video before it is told: shares of the limb, degrees for a direction. */
export const LIMITS = { hand: 0.14, elbow: 0.24, foot: 0.1, knee: 0.18, trunk: 14, head: 18, sole: 20 };
const TURN = new Set(['trunk', 'head', 'sole']);
const NAMES = { handL: 'Левая кисть', handR: 'Правая кисть', elbowL: 'Левый локоть', elbowR: 'Правый локоть', footL: 'Левая стопа', footR: 'Правая стопа',
  kneeL: 'Левое колено', kneeR: 'Правое колено', soleL: 'Левая стопа', soleR: 'Правая стопа', trunk: 'Корпус', head: 'Голова' };
const TURNED = { trunk: 'Корпус наклонён', head: 'Голова повёрнута', soleL: 'Левая стопа повёрнута', soleR: 'Правая стопа повёрнута' };

const median = list => { const s = [...list].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

const inside = (root, key) => { let f = root?.userData?.[key]; if (f === undefined) root?.traverse?.(o => { f ??= o.userData?.[key]; }); return f; };

/** The second of the video a capture begins at; null for a clip that does not come from one. */
export const videoStart = root => { const s = inside(root, 'video_start_s'); return Number.isFinite(s) && s >= 0 ? s : null; };

/** Where in its video every moment of a finished clip is (`tempo.mjs`, `videoTimes`), or null. */
export const timesInside = root => { const t = inside(root, 'video_times'); return Array.isArray(t) && t.length > 1 && t.every((p, k) => p?.length === 2 && p.every(Number.isFinite) && (!k || p[0] > t[k - 1][0])) ? t : null; };

/** How fast the clip of the file goes, said by a person who looked at its floor (floor.mjs), metres a second, or 0. */
export const speedInside = root => { const v = inside(root, 'speed_m_s'); return Number.isFinite(v) && v > 0 ? v : 0; };

/** The points of the video a clip carries, or null. */
export function filmedInside(root) {
  const f = inside(root, 'filmed');
  return f && Array.isArray(f.names) && f.fps > 0 && f.at?.length === f.n * f.names.length * 4 && f.sure?.length === f.n * f.names.length * 2 && f.reach?.arm > 0 && f.reach?.leg > 0 ? f : null;
}

/** What the video shows at a frame: the way from one place to another as [left, up by the front view, up by the side
 *  view, ahead], and which of the views is to be believed. */
export function reader(film) {
  const index = new Map(film.names.map((n, i) => [n, i])), J = film.names.length;
  const middle = (f, names) => {
    const at = [0, 0, 0, 0], sure = [1, 1];
    for (const n of names) {
      const k = f * J + index.get(n);
      for (let c = 0; c < 4; c += 1) at[c] += film.at[k * 4 + c] / names.length;
      for (let c = 0; c < 2; c += 1) sure[c] = Math.min(sure[c], film.sure[k * 2 + c]);
    }
    return { at, sure };
  };
  return (f, from, to) => {
    const rows = [], front = [], side = [];
    for (let k = Math.max(0, f - CALM); k <= Math.min(film.n - 1, f + CALM); k += 1) {
      const a = middle(k, from), b = middle(k, to);
      rows.push(b.at.map((v, c) => v - a.at[c]));
      front.push(Math.min(a.sure[0], b.sure[0])); side.push(Math.min(a.sure[1], b.sure[1]));
    }
    return { v: [0, 1, 2, 3].map(c => median(rows.map(r => r[c]))), front: median(front) >= SURE, side: median(side) >= SURE };
  };
}

/** What is missing from `has` to be where the video has it, by [left, up, ahead]; 0 where the video does not tell. */
export function lack(want, has) {
  const to = (list, v) => { if (!list.length) return 0; const low = Math.min(...list), high = Math.max(...list); return v < low ? low - v : v > high ? high - v : 0; };
  return [to(want.front ? [want.v[0]] : [], has[0]), to([...(want.front ? [want.v[1]] : []), ...(want.side ? [want.v[2]] : [])], has[1]), to(want.side ? [want.v[3]] : [], has[2])];
}

/**
 * @param perf the character, a Performer
 * @param pose (t) => puts it into the pose of the moment, corrections and all
 * @param film `filmedInside` of the capture
 * @param moved what the carry moved the hands by on purpose to lay them on this body, `userData.moved` of its clip
 * @returns {n, fps, rows: [{name, part, bone, far: how many times over its limit by frame, lacks: [left, up, ahead] in metres, or degrees}],
 *  hidden: the hands nobody sees, guessed: the head or the legs nobody sees, argue: where the two views cannot be one figure}
 */
export function compare(perf, pose, film, moved = null) {
  const T = perf.T, way = reader(film), up = new T.Vector3(0, 1, 0), ahead = perf.front.clone().setY(0).normalize(), left = up.clone().cross(ahead);
  const { limbs } = perf.rig, at = i => perf.bones[i].getWorldPosition(new T.Vector3()), seen = v => [v.dot(left), v.dot(up), v.dot(ahead)];
  const long = (...chain) => chain.slice(1).reduce((s, i, k) => s + perf.restWorld[i].distanceTo(perf.restWorld[chain[k]]), 0);
  const rows = [], turns = [], row = (name, part, bone) => { const r = { name, kind: name.replace(/[LR]$/, ''), part, bone: perf.names[bone], far: new Float32Array(film.n), lacks: [] }; rows.push(r); return r; };
  const ends = [];
  const shift = (S, f) => { const by = moved?.[S], k = Math.min((by?.length || 0) / 3 - 1, Math.round(f / film.fps * (moved?.fps || film.fps))); return new T.Vector3(...(by ? by.slice(k * 3, k * 3 + 3) : [0, 0, 0])); };
  // the hand is compared where the movement had it; its elbow may go as far as the hand was moved
  const limb = (name, part, from, to, a, b, own, theirs) => { const arm = part.startsWith('arm'), hand = arm && to === limbs[part].end;
    ends.push({ r: row(name, part, to), from: [a], to: [b], now: f => (hand ? at(to).sub(at(from)).sub(shift(part.at(-1), f)) : at(to).sub(at(from))), free: f => (arm && !hand ? shift(part.at(-1), f).length() / own : 0), own, theirs }); };
  const point = (name, part, bone, a, b) => { if (bone >= 0) turns.push({ r: row(name, part, bone), bone, a, b, want: [], turn: [] }); };
  for (const [S, s] of [['L', 'l'], ['R', 'r']]) {
    const arm = limbs[`arm${S}`], leg = limbs[`leg${S}`];
    if (arm) {
      limb(`hand${S}`, `arm${S}`, arm.upper, arm.end, `shoulder_${s}`, `wrist_${s}`, long(arm.upper, arm.lower, arm.end), film.reach.arm);
      limb(`elbow${S}`, `arm${S}`, arm.upper, arm.lower, `shoulder_${s}`, `elbow_${s}`, long(arm.upper, arm.lower), film.reach.upper);
    }
    if (leg) {
      limb(`foot${S}`, `leg${S}`, leg.upper, leg.end, `hip_${s}`, `ankle_${s}`, long(leg.upper, leg.lower, leg.end), film.reach.leg);
      limb(`knee${S}`, `leg${S}`, leg.upper, leg.lower, `hip_${s}`, `knee_${s}`, long(leg.upper, leg.lower), film.reach.thigh);
      point(`sole${S}`, `leg${S}`, leg.end, [`heel_${s}`], [`toe_${s}`]);
    }
  }
  const { armL, armR, legL, legR } = limbs, head = joints(perf).head ?? -1;
  point('head', 'head', head, ['ear_l', 'ear_r'], ['nose']);
  if (armL && armR && legL && legR) {
    const mid = (a, b, of) => of(a).clone().add(of(b)).multiplyScalar(0.5), own = i => perf.restWorld[i], bone = joints(perf).spine?.at(-1) ?? armL.upper;
    ends.push({ r: row('trunk', 'torso', bone), from: ['hip_l', 'hip_r'], to: ['shoulder_l', 'shoulder_r'], now: () => mid(armL.upper, armR.upper, at).sub(mid(legL.upper, legR.upper, at)),
      own: mid(armL.upper, armR.upper, own).distanceTo(mid(legL.upper, legR.upper, own)), theirs: film.reach.trunk });
  }
  for (let f = 0; f < film.n; f += 1) {
    pose(f / film.fps);
    for (const { r, from, to, now, free, own, theirs } of ends) {
      const want = way(f, from, to), d = lack({ ...want, v: want.v.map(v => v / theirs) }, seen(now(f)).map(v => v / own));
      const off = Math.max(0, Math.hypot(...d) - (free?.(f) || 0)), turned = TURN.has(r.kind);
      r.far[f] = off / (turned ? LIMITS[r.kind] / DEG : LIMITS[r.kind]);
      r.lacks.push(turned ? off * DEG : d.map(v => v * own));
    }
    for (const t of turns) {
      const w = way(f, t.a, t.b);
      t.want.push(w.front && w.side ? left.clone().multiplyScalar(w.v[0]).addScaledVector(up, (w.v[1] + w.v[2]) / 2).addScaledVector(ahead, w.v[3]).normalize() : null);
      t.turn.push(perf.bones[t.bone].getWorldQuaternion(new T.Quaternion()).multiply(perf.restTurn[t.bone].clone().invert()));
    }
  }
  // Where a nose is against the ears and a toe against the heel each figure has its own: the usual of the clip is taken
  // for right, and what goes away from it is told.
  for (const { r, want, turn } of turns) {
    const own = want.map((w, f) => w && w.clone().applyQuaternion(turn[f].clone().invert())), known = own.filter(Boolean);
    const usual = known.length > 12 ? new T.Vector3(...['x', 'y', 'z'].map(c => median(known.map(v => v[c])))).normalize() : null;
    own.forEach((v, f) => { const off = v && usual ? v.angleTo(usual) * DEG : 0; r.far[f] = off / LIMITS[r.kind]; r.lacks.push(off); });
  }
  const hidden = [];
  for (const S of ['L', 'R']) {
    const seen = film.hands?.[S], hand = limbs[`arm${S}`]?.end;
    if (!seen || hand === undefined) continue;
    for (let from = 0; from < film.n; from += 1) {
      let to = from; while (to < film.n && seen[to] < SURE) to += 1;
      if (to - from >= HIDDEN) hidden.push({ name: `hand${S}`, part: `fingers${S}`, bone: perf.names[hand], from, to: to - 1 });
      from = to;
    }
  }
  const trunk = perf.names[joints(perf).spine?.at(-1) ?? 0];
  const bones = { head: ['head', head], legs: ['legL', legL?.end ?? -1] };
  const guessed = Object.entries(film.guessed || {}).filter(([what]) => bones[what]?.[1] >= 0).flatMap(([what, list]) => list.filter(([from, to]) => to - from + 1 >= HIDDEN).map(([from, to]) => ({ name: what, part: bones[what][0], bone: perf.names[bones[what][1]], from, to })));
  return { n: film.n, fps: film.fps, rows, hidden, guessed, argue: (film.argue || []).map(([from, to]) => ({ name: 'argue', part: 'torso', bone: trunk, from, to })) };
}

/** A part that was given the movement of another clip is not compared while it plays: it is to differ. */
export function leaveOut({ rows, fps }, strips) {
  for (const s of strips) for (const r of rows) if (s.on !== false && r.part === s.part) r.far.fill(NaN, Math.max(0, Math.round(s.at * fps)), Math.round((s.at + s.len) * fps) + 1);
}

/** How much of the movement is like the video, 0..1: the frames of every part that are inside their limits. */
export const likeness = ({ rows }) => { let good = 0, all = 0; for (const r of rows) for (const v of r.far) if (!Number.isNaN(v)) { all += 1; good += v <= 1; } return all ? good / all : 1; };

/** Where the part is instead, in words: `lacks` is the way it has to go. */
function where([left, up, ahead], side) {
  const out = (side === 'L' ? 1 : -1) * left;
  const ways = [[Math.abs(up), up < 0 ? 'выше' : 'ниже'], [Math.abs(ahead), ahead < 0 ? 'дальше вперёд' : 'дальше назад'], [Math.abs(out), out < 0 ? 'дальше в сторону' : 'ближе к телу']].sort((a, b) => b[0] - a[0]);
  return (ways[1][0] > ways[0][0] * 0.6 ? ways.slice(0, 2) : ways.slice(0, 1)).map(w => w[1]).join(' и ');
}

/** The places that are not like the video, the worst first, then the places where there was nothing to compare: {kind, part, bone, from, to, when, value, limit, unit, text}. */
export function differences({ rows, fps, hidden = [], guessed = [], argue = [] }) {
  const found = [];
  for (const r of rows) {
    let from = -1, last = -1;
    const close = () => {
      if (from >= 0 && last - from + 1 >= LEAST) {
        let worst = from; for (let f = from; f <= last; f += 1) if (r.far[f] > r.far[worst]) worst = f;
        const d = r.lacks[worst], turned = TURN.has(r.kind), value = turned ? d : Math.hypot(...d) * 100;
        found.push({ kind: 'video', part: r.part, bone: r.bone, name: r.name, from: from / fps, to: last / fps, when: worst / fps, value, limit: value / r.far[worst], unit: turned ? '°' : 'см', far: r.far[worst],
          text: turned ? `${TURNED[r.name]} не так, как в ролике: разница ${Math.round(d)}°` : `${NAMES[r.name]} на ${Math.round(value)} см ${where(d, r.name.at(-1))}, чем в ролике` });
      }
      from = -1;
    };
    r.far.forEach((v, f) => { if (v > 1) { if (from >= 0 && f - last > 3) close(); if (from < 0) from = f; last = f; } });
    close();
  }
  // an elbow goes with its hand and a knee with its foot: one trouble is told once, by what is farther away
  const with_ = { hand: 'elbow', elbow: 'hand', foot: 'knee', knee: 'foot' }, twin = m => with_[m.name.slice(0, -1)] && with_[m.name.slice(0, -1)] + m.name.at(-1);
  found.sort((a, b) => b.far - a.far);
  const guess = (h, text) => ({ kind: 'video', ...h, from: h.from / fps, to: h.to / fps, when: (h.from + h.to) / 2 / fps, far: 0, guess: true, text });
  const unseen = { head: 'Головы в ролике не видно, её что-то закрывает: здесь она просто держится над плечами', legs: 'Ног в ролике толком не видно: их движение здесь додумано' };
  const guesses = [...guessed.map(h => guess(h, unseen[h.name])), ...hidden.map(h => guess(h, `${h.name.endsWith('L') ? 'Левой' : 'Правой'} кисти в ролике не видно: пальцы здесь додуманы`))];
  return [...argue.map(h => guess(h, 'Виды в ролике спорят: спереди он тоже повернулся боком. Движение взято по виду сбоку, лица здесь нет')), ...found.filter((m, i) => !found.slice(0, i).some(o => o.name === twin(m) && Math.min(o.to, m.to) - Math.max(o.from, m.from) >= (m.to - m.from) / 2)), ...guesses];
}
