// What a skeleton is made of, read from its bone names and parents (no DOM, no three.js).
// The bench works with parts of a body — a left hand, a tail, a face — not with a flat list of bones: every
// part is a row of the timeline and has one owner of its movement. The names follow the usual rigs: exchange
// skeletons (LeftUpLeg), side suffixes (thigh.L, DEF-f_index.01.L, c_index1.l) and engine ones (upperarm_l).

export const PARTS = [
  { id: 'root', title: 'Таз и корень', group: 'body' },
  { id: 'torso', title: 'Корпус', group: 'body' },
  { id: 'head', title: 'Голова и шея', group: 'body' },
  { id: 'armL', title: 'Левая рука', group: 'body' },
  { id: 'armR', title: 'Правая рука', group: 'body' },
  { id: 'legL', title: 'Левая нога', group: 'body' },
  { id: 'legR', title: 'Правая нога', group: 'body' },
  { id: 'wingL', title: 'Левое крыло', group: 'body' },
  { id: 'wingR', title: 'Правое крыло', group: 'body' },
  { id: 'fingersL', title: 'Левая кисть, пальцы', group: 'hands' },
  { id: 'fingersR', title: 'Правая кисть, пальцы', group: 'hands' },
  { id: 'toesL', title: 'Левая стопа, носок', group: 'feet' },
  { id: 'toesR', title: 'Правая стопа, носок', group: 'feet' },
  { id: 'face', title: 'Лицо', group: 'face' },
  { id: 'eyes', title: 'Глаза и взгляд', group: 'face' },
  { id: 'ears', title: 'Уши', group: 'extra' },
  { id: 'tail', title: 'Хвост', group: 'extra' },
  { id: 'whiskers', title: 'Усы', group: 'extra' },
  { id: 'hair', title: 'Волосы', group: 'extra' },
  { id: 'cloth', title: 'Одежда', group: 'extra' },
  { id: 'props', title: 'Крепления предметов', group: 'extra' },
  { id: 'other', title: 'Остальные кости', group: 'extra' },
];

/** The name of a bone in a sentence for a person: without the label its program puts before it. */
export const spoken = name => String(name || '').replace(/^.*[:|]/, '');
export const GROUPS = { body: 'Тело', hands: 'Кисти', feet: 'Стопы', face: 'Лицо', extra: 'Дополнительные кости' };

/** "DEF-f_index.01.L" → { words: "def f index 01", side: "L" } */
export function readName(name) {
  const words = String(name || '')
    .replace(/^.*[:|]/, '')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/([A-Za-z])(\d)/g, '$1 $2')
    .replace(/(\d)([A-Za-z])/g, '$1 $2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
  let side = '';
  const rest = words.filter(w => {
    if (w === 'l' || w === 'left' || w === 'lft') { side = side || 'L'; return false; }
    if (w === 'r' || w === 'right' || w === 'rgt') { side = side || 'R'; return false; }
    return true;
  });
  return { words: rest.join(' '), side };
}

const RULES = [
  ['props', /\b(grip|prop|props|weapon|socket|attach|holder)\b/],
  ['wing', /\bwings?\b/],          // its feathers and long fingers are the wing's, not a hand's
  // CamelCase splits CoatTail and PonyTail into two words. Neither is an anatomical tail.
  ['cloth', /\bcoat ?tail\b/],
  ['hair', /\bpony ?tail\b/],
  ['tail', /\btail\b/],
  ['whiskers', /\b(whiskers?|vibrissa)\b/],
  ['ears', /\bears?\b/],
  ['hair', /\b(hair|bangs?|braid|pony(tail)?|fringe|strand)\b/],
  ['cloth', /\b(skirt|crin(oline)?|petticoat|hem|cloth(es)?|dress|sleeve|cape|coat|scarf|hood|ribbon|belt|jacket|robe|tie)\b/],
  ['face', /\b(brows?|eyebrows?|lids?|eyelids?|lash(es)?|jaw|cheeks?|lips?|tongue|teeth|tooth|nose|nostril|fangs?|mouth|chin|temple|forehead|forhead|muzzle)\b/],
  ['eyes', /\b(eyes?|eyeball|pupil|gaze)\b/],
  ['toes', /\b(toes?|ball|claws?)\b/],
  ['fingers', /\b(thumb|index|middle|ring|pinky|little|fingers?|palm|metacarpal)\b/],
  ['face', /\bface\b/],
  ['leg', /\b(thigh|up leg|upper leg|upleg|shin|calf|lower leg|lowerleg|leg|knee|foot|ankle|heel)\b/],
  ['arm', /\b(shoulder|clavicle|collar|arm|upper arm|upperarm|fore arm|forearm|lower arm|lowerarm|elbow|hand|wrist)\b/],
  ['head', /\b(neck|head)\b/],
  ['root', /\b(hips?|pelvis|root)\b/],
  ['torso', /\b(spine|chest|torso|breast|belly|waist|abdomen)\b/],
];
const SIDED = { toes: 1, fingers: 1, leg: 1, arm: 1, wing: 1 };
const NUMBERED_LEG = /^(?:\w+ )?leg 0?(\d)\b/;

const FINGER = /\b(thumb|index|middle|ring|pinky|little)\b/;
const TOE = /\b(big|thumb|index|middle|ring|pinky|little)\b/;
const METATARSAL = /\b(base|metatars\w*)\b/;  // the bone of one toe inside the foot: it bends where the next one begins. «ToeBase» is all the toes
const isTwist = words => /\b(twist|roll|bend|helper|aux|corrective|tweak|mch|org)\b/.test(words);
const SHIN = /\b(shin|calf|lower ?leg|knee)\b/;  // a leg above such a bone is the thigh, as the captured figures name it
const LIMB = {
  arm: {
    upper: w => /\b(upper ?arm|arm)\b/.test(w) && !/\b(fore|lower|shoulder|clavicle|collar)/.test(w),
    lower: w => /\b(fore ?arm|lower ?arm|elbow)\b/.test(w),
    end: w => /\b(hand|wrist)\b/.test(w) && !FINGER.test(w),
  },
  leg: {
    upper: w => /\b(thigh|up ?leg|upper ?leg)\b/.test(w),
    lower: w => SHIN.test(w) || /\bleg\b/.test(w) && !/\b(up|upper)\b/.test(w),
    end: w => /\b(foot|ankle)\b/.test(w),
  },
  wing: {
    upper: w => /\bwing (upper|arm|humerus)\b/.test(w),
    lower: w => /\bwing (fore|forearm|lower|ulna)\b/.test(w),
    end: w => /\bwing (hand|wrist|tip)\b/.test(w),
  },
  many: {  // one leg of a spider or an insect: joints between the two that bend keep their own turn
    upper: w => / (upper|femur|thigh)\b/.test(w),
    lower: w => / (lower|tibia|shin)\b/.test(w),
    end: w => / (foot|tarsus|tip|end)\b/.test(w),
  },
};

/** One that walks on two legs and has hands: what is known of people is true of it. */
export const isHuman = perf => Boolean(perf.rig.limbs.legL && perf.rig.limbs.armL && !perf.onFour);

const HIPS = /\b(hips?|pelvis)\b/, DEF = /^(.*[:|])?DEF-/;
/** A character saved with its whole control rig (Rigify: DEF-, ORG-, MCH- and the handles): the skin goes with the DEF bones and
 *  what they hang on, everything else has the same names and moves nothing. */
function mechanism(bones) {
  const skin = bones.map((b, i) => (DEF.test(b.name) ? i : -1)).filter(i => i >= 0), keep = new Set(), spare = new Set();
  if (skin.length < 12) return spare;
  for (const i of skin) for (let k = i; k >= 0 && !keep.has(k); k = bones[k].parent) keep.add(k);
  bones.forEach((_, i) => { if (!keep.has(i)) spare.add(i); });
  return spare;
}
/** A spine with numbers instead of names (Rigify: spine, spine.001 … spine.006): what is over the shoulders is the neck and the
 *  head, what the legs hang on is the hips. Told by what hangs where; a skeleton with the names keeps them. Returns the hips or −1. */
function nameless(info, partOf, spare) {
  const over = (i, part) => { for (let k = info[i].parent; k >= 0; k = info[k].parent) if (partOf[k] === part) return k; return -1; };
  const line = i => { const out = []; for (let k = i; k >= 0; k = info[k].parent) out.push(k); return out; };
  /** The lowest bone of the trunk both sides hang on. */
  const holds = limb => { const [l, r] = ['L', 'R'].map(s => { const i = partOf.indexOf(limb + s); return i < 0 ? -1 : over(i, 'torso'); }); return l < 0 || r < 0 ? -1 : line(l).find(k => line(r).includes(k)) ?? -1; };
  // in a whole control rig the arms hang on ORG-spine.003 and the skin goes with its twin, DEF-spine.003
  const twin = i => (i < 0 || !spare.size ? i : info.findIndex((b, k) => b.skin && b.words.replace(/^def /, '') === info[i].words.replace(/^org /, '') && b.side === info[i].side)), chest = twin(holds('arm')), trunk = partOf.map((p, i) => (p === 'torso' ? i : -1)).filter(i => i >= 0);
  if (chest >= 0 && !partOf.includes('head')) {
    const carries = new Set(partOf.flatMap((p, i) => (/^(arm|leg|wing)/.test(p) ? line(i) : [])));
    // the longest line of the trunk that goes on over the shoulders and carries no limb
    const up = trunk.filter(i => !carries.has(i) && !info[i].side && line(i).includes(chest)).map(i => line(i).slice(0, line(i).indexOf(chest))).sort((a, b) => b.length - a.length)[0] || [];
    for (const i of up) partOf[i] = 'head';
  }
  const low = holds('leg');
  if (low < 0 || low === chest || partOf[low] !== 'torso' || info.some((b, i) => HIPS.test(b.words) && !b.side && !spare.has(i))) return -1;
  partOf[low] = 'root';
  return low;
}

/** A bone cut into pieces for a smooth twist (Rigify: forearm.L, forearm.L.001) bends where its first piece begins. */
function firstPiece(info, i) {
  const base = k => info[k].words.replace(/ \d+$/, '');
  let k = i;
  while (info[k].parent >= 0 && info[info[k].parent].side === info[i].side && base(info[k].parent) === base(i)) k = info[k].parent;
  return info[k].words === base(i) ? k : i;
}

/**
 * bones: [{ name, parent }] in any order, parent is an index or -1.
 * Returns the parts that exist, the part of every bone, the limbs that inverse kinematics can hold
 * ({ upper, lower, end, toe } — indices) and the finger chains of each hand.
 */
export function describeRig(bones) {
  const info = bones.map(b => ({ ...readName(b.name), parent: b.parent, skin: DEF.test(b.name) }));
  const partOf = new Array(bones.length).fill(''), spare = mechanism(bones);
  const legNo = info.map(b => Number(NUMBERED_LEG.exec(b.words)?.[1] || 0));
  const many = new Set(legNo.filter(Boolean)).size > 2;  // three pairs and more: every leg is a part of its own
  const sideOf = i => {
    for (let k = i, n = 0; k >= 0 && n < 64; k = info[k].parent, n += 1) if (info[k].side) return info[k].side;
    return '';
  };
  const resolve = i => {
    if (partOf[i]) return partOf[i];
    if (spare.has(i)) { partOf[i] = 'other'; return 'other'; }
    if (many && legNo[i] && sideOf(i)) { partOf[i] = `leg${legNo[i]}${sideOf(i)}`; return partOf[i]; }
    const hit = RULES.find(([, re]) => re.test(info[i].words));
    let part = '';
    if (hit) {
      part = hit[0];
      if (SIDED[part]) {
        const side = sideOf(i);
        part = side ? part + side : 'other';
      }
    } else {
      const up = info[i].parent >= 0 ? resolve(info[i].parent) : '';
      part = up && !['root', 'torso', 'other'].includes(up) ? up : 'other';
    }
    partOf[i] = part;
    return part;
  };
  bones.forEach((_, i) => resolve(i));
  const middle = nameless(info, partOf, spare);

  const depth = i => { let n = 0; for (let k = info[i].parent; k >= 0 && n < 256; k = info[k].parent) n += 1; return n; };
  const limbs = {};
  const kinds = many ? [['wing', 'wing'], ...[...new Set(legNo.filter(Boolean))].sort().map(n => [`leg${n}`, 'many'])] : [['arm', 'arm'], ['leg', 'leg'], ['wing', 'wing']];
  for (const [id, rule] of kinds) {
    for (const side of ['L', 'R']) {
      // a bone that only takes the twist hangs beside the limb; one that carries the next joint is the limb itself, whatever it
      // is called: the skeletons Auto-Rig Pro gives to games go «thigh_twist → leg_stretch → foot»
      const own = (i, test, carries = false) => !spare.has(i) && (info[i].side || sideOf(i)) === side && (carries || !isTwist(info[i].words)) && LIMB[rule][test](info[i].words) && (rule !== 'many' || partOf[i] === id + side);
      const kind = rule === 'many' ? 'leg' : rule;
      // helpers of the ankle and the wrist stand beside the foot and the hand, as deep as they are: the end is the one that carries toes or fingers
      const holds = i => Number(bones.some((_, k) => info[k].parent === i && (partOf[k] === `toes${side}` || partOf[k] === `fingers${side}`))), named = i => Number(/\b(foot|hand)\b/.test(info[i].words));
      const ends = bones.map((_, i) => i).filter(i => own(i, 'end')).sort((a, b) => depth(a) - depth(b) || holds(b) - holds(a) || named(b) - named(a));
      for (const end of ends) {
        let lower = -1, upper = -1;
        for (const carries of [false, true]) for (let k = info[lower < 0 ? end : lower].parent; k >= 0 && upper < 0; k = info[k].parent) {
          if (lower < 0) { if (own(k, 'lower', carries)) lower = k; } else if (own(k, 'upper', carries) || rule === 'leg' && SHIN.test(info[lower].words) && own(k, 'lower') && !SHIN.test(info[k].words)) { upper = k; break; }
        }
        if (upper < 0) continue;
        if (rule !== 'many') [upper, lower] = [firstPiece(info, upper), firstPiece(info, lower)];
        const toes = kind === 'leg' ? bones.map((_, i) => i).filter(i => info[i].parent === end && partOf[i] === `toes${side}`) : [];
        // what bends at the ball: one bone for all the toes, or every toe by itself; `toe` is where the ball is
        const bends = toes.flatMap(i => { const next = TOE.test(info[i].words) && METATARSAL.test(info[i].words) ? bones.map((_, k) => k).filter(k => info[k].parent === i && partOf[k] === partOf[i]) : []; return next.length ? next : [i]; });
        const plainName = i => info[i].words.replace(/\s*\d+/g, ''), numbered = bends.filter(i => !TOE.test(info[i].words) && bends.some(k => k !== i && plainName(k) === plainName(i)));  // Toe0 … Toe4
        const all = bends.find(i => !TOE.test(info[i].words) && !numbered.includes(i)), toe = all ?? bends.find(i => /\bmiddle\b/.test(info[i].words)) ?? numbered[numbered.length >> 1] ?? bends[0] ?? -1;
        const paw = kind === 'arm' ? bones.findIndex((_, i) => info[i].parent === end && partOf[i] === `fingers${side}`) : -1;
        limbs[id + side] = { kind, side, upper, lower, end, toe, toes: all === undefined ? bends : [all], stands: kind === 'leg', ...(paw >= 0 ? { paw } : {}) };
        break;
      }
    }
  }

  const fingers = { L: {}, R: {} };
  bones.forEach((_, i) => {
    const m = FINGER.exec(info[i].words);
    const side = partOf[i] === 'fingersL' ? 'L' : partOf[i] === 'fingersR' ? 'R' : '';
    if (!m || !side || isTwist(info[i].words)) return;
    const name = m[1] === 'little' ? 'pinky' : m[1];
    (fingers[side][name] = fingers[side][name] || []).push(i);
  });
  for (const side of ['L', 'R']) for (const list of Object.values(fingers[side])) list.sort((a, b) => depth(a) - depth(b));

  const legs = many ? [...new Set(legNo.filter(Boolean))].sort().flatMap(n => ['L', 'R'].map(s => ({ id: `leg${n}${s}`, title: `Лапа ${n}, ${s === 'L' ? 'левая' : 'правая'}`, group: 'body' }))) : [];
  const parts = [...PARTS.slice(0, 7), ...legs, ...PARTS.slice(7)].map(p => ({ ...p, bones: bones.map((_, i) => i).filter(i => partOf[i] === p.id) })).filter(p => p.bones.length);
  // The highest bone of the pelvis part that has a pelvis name; the plain "root" above it only carries travel.
  const hips = middle >= 0 ? middle : bones.findIndex((_, i) => HIPS.test(info[i].words) && !spare.has(i) && !info[i].side && !isTwist(info[i].words));
  return { parts, partOf, limbs, fingers, hips: hips >= 0 ? hips : bones.findIndex((_, i) => partOf[i] === 'root') };
}

const FOUR = {
  armL: 'Передняя левая лапа', armR: 'Передняя правая лапа', legL: 'Задняя левая лапа', legR: 'Задняя правая лапа',
  fingersL: 'Передняя левая лапа, пальцы', fingersR: 'Передняя правая лапа, пальцы', toesL: 'Задняя левая лапа, пальцы', toesR: 'Задняя правая лапа, пальцы',
};

/** A figure whose hands stand on the floor at rest walks on four: its front paws are named and checked as paws. */
export function standOnFour(rig, heightOf, height) {
  const hands = ['armL', 'armR'].map(id => rig.limbs[id]).filter(Boolean), feet = ['legL', 'legR'].map(id => rig.limbs[id]).filter(Boolean);
  if (hands.length < 2 || !feet.length) return false;
  const floor = Math.min(...feet.map(l => heightOf(l.end)));
  if (hands.some(l => heightOf(l.end) - floor > 0.2 * height)) return false;
  hands.forEach(l => { l.stands = true; l.toe = l.paw ?? -1; l.toes = l.toe < 0 ? [] : [l.toe]; });  // a front paw stands on its toes as a hind one does
  rig.parts.forEach(p => { if (FOUR[p.id]) p.title = FOUR[p.id]; });
  return true;
}

/** What a loaded file is made of. A clip without a skin has plain nodes for bones: they are named bones here. */
export function asSkeleton(root) {
  let skinned = false, joints = 0;
  root.traverse(o => { if (o.isSkinnedMesh) skinned = true; if (o.isBone) joints += 1; });
  if (!skinned && !joints) root.traverse(o => { if (o !== root && o.type === 'Object3D') { o.isBone = true; o.type = 'Bone'; joints += 1; } });
  return { skinned, joints };
}
