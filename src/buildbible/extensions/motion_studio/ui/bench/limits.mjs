// How far the joints of a figure go. A model may bring limits of its own, in a file beside it: those its rig was made for.
// What the file does not name is as of people: what about one healthy adult of twenty goes past, by what has been measured; where
// the sources part, a number between them. They are told of in docs/research/2027-01-01-joint-limits.md. No scene and no three.js here.

/** Degrees from a straight joint, by the ways it goes: a hand in line with its forearm, a foot flat on the floor under an upright shin.
 *  The elbow and the knee `bend` and go `back`, past straight; `turn` is round the length of the bone; the ways of the hand and of the
 *  foot are those of their own palm and sole. A hand turns in, its palm down when the elbow is bent, and out, its palm up: both from where
 *  its thumb looks the way the elbow bends. */
export const PEOPLE = {
  elbow: { bend: 160, back: 12 },
  knee: { bend: 162, back: 12 },
  // the hand turns together with the forearm
  wrist: { palm: 100, back: 95, thumb: 40, little: 50, turn_in: 105, turn_out: 120 },
  // up — with the weight of the body on it, lift — in the air; turn — with the shin, which turns in a bent knee: a guess, nobody has measured it
  ankle: { up: 55, lift: 35, down: 85, in: 50, out: 25, turn: 50 },
  collar: { any: 32 },
  neck: { forward: 85, back: 100, side: 65, turn: 95 },
};
const LEAST = 0.1;  // a joint that does not go a way at all: the round line between two ways needs a little of each
const STRAIGHT = new Set(['turn', 'turn_in', 'turn_out', 'bend']);  // no way aside: the one number of a joint is not about them
const TITLES = {
  elbow: ['Локоть', { bend: 'сгиб', back: 'назад' }], knee: ['Колено', { bend: 'сгиб', back: 'назад' }],
  wrist: ['Кисть', { palm: 'к ладони', back: 'к тылу', thumb: 'к большому пальцу', little: 'к мизинцу', turn_in: 'поворот внутрь', turn_out: 'поворот наружу' }],
  ankle: ['Стопа', { up: 'вверх под весом', lift: 'вверх в воздухе', down: 'вниз', in: 'подошвой внутрь', out: 'подошвой наружу', turn: 'поворот' }],
  collar: ['Ключица', { any: 'в любую сторону' }],
  neck: ['Голова', { forward: 'вперёд', back: 'назад', side: 'вбок', turn: 'поворот' }],
};

/** The limits of one figure: { elbow: { bend, back }, …, own: { elbow: { bend: true } } — which of them the model has brought }.
 *  `told`: { joint: { way: degrees } } of its file; `max` there is for every way of a joint at once and only draws in what people
 *  have, a way that is named is taken as it is. Nobody has measured how a cat or a spider bends: `human` false leaves a figure
 *  free in all but what it names, a limb bent back is wrong in every body. */
export function limitsFrom(told, human = true) {
  const out = { own: {} };
  for (const [joint, ways] of Object.entries(PEOPLE)) {
    const { max = Infinity, ...named } = told?.[joint] || {};
    out[joint] = {}; out.own[joint] = {};
    for (const [way, usual] of Object.entries(ways)) {
      const common = human || way === 'back' && ways.bend ? usual : Infinity, drawn = STRAIGHT.has(way) || ways.bend ? common : Math.min(common, max);
      const told = Number.isFinite(named[way]);
      out[joint][way] = Math.max(ways.bend ? 0 : LEAST, told ? named[way] : drawn);
      out.own[joint][way] = told || drawn < common;
    }
  }
  // with the weight on it a foot goes at least as far up as without: when a model names one of the two, the other keeps to it
  const { ankle } = out, [up, lift] = ['up', 'lift'].map(way => Number.isFinite(told?.ankle?.[way]));
  if (ankle.lift > ankle.up && !(up && lift)) { const [way, other] = lift ? ['up', 'lift'] : ['lift', 'up']; ankle[way] = ankle[other]; out.own.ankle[way] = out.own.ankle[other]; }
  return out;
}

/** How far a joint may go aside between two of its ways: `x` and `y` say which way, each pair of numbers — how far at its ends. */
export function between(x, y, [ahead, back], [near, far]) {
  const long = Math.hypot(x, y), [a, b] = [x < 0 ? back : ahead, y < 0 ? far : near];
  return long < 1e-9 ? Math.max(a, b) : 1 / Math.hypot(x / long / a, y / long / b);
}

/** Whose limit it is, for a sentence: «у людей до 160°», «у людей в воздухе до 35°». Between two ways a joint goes less far or further than just one of them: «у людей наискосок до 54°». */
export const upTo = (limits, joint, way, degrees = limits[joint][way]) =>
  `${limits.own[joint][way] ? 'у этой модели' : 'у людей'} ${way === 'lift' ? 'в воздухе ' : ''}${Math.abs(degrees - limits[joint][way]) > 1 ? 'наискосок ' : ''}до ${Math.round(degrees)}°`;

/** The limits in words: [{ joint, text, own }], what nobody has told of left out. */
export const saysLimits = limits => Object.entries(TITLES).map(([joint, [title, ways]]) => ({
  joint: title, own: Object.values(limits.own[joint]).some(Boolean),
  text: Object.entries(ways).filter(([way]) => Number.isFinite(limits[joint][way])).map(([way, name]) => `${name} ${Math.round(limits[joint][way])}°`).join(', '),
})).filter(row => row.text);
