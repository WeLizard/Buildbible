// The languages a face is spoken of in, and how each is said in another. A character has one set of sculpted shapes; the
// 52 common ones (ARKit) are what everything here meets in:
//   ARKit      — the shapes themselves: what captures write and engines play;
//   visemes    — how the mouth stands on a sound, the 15 of the engines (Oculus, VRChat) with their Russian letters;
//   FACS       — the muscles, Action Units with letters of strength A…E: how animators and researchers write a face down;
//   feelings   — ready faces, each written as its Action Units, so it can be read, changed and argued about.
// Plain data and sums: no page and no scene here.

const SIDES = ['Left', 'Right'];
const both = (...names) => names.flatMap(n => SIDES.map(s => n + s));

export const ARKIT = [...both('eyeBlink', 'eyeLookDown', 'eyeLookIn', 'eyeLookOut', 'eyeLookUp', 'eyeSquint', 'eyeWide'), 'jawForward', 'jawLeft', 'jawRight', 'jawOpen',
  'mouthClose', 'mouthFunnel', 'mouthPucker', 'mouthLeft', 'mouthRight', ...both('mouthSmile', 'mouthFrown', 'mouthDimple', 'mouthStretch'), 'mouthRollLower', 'mouthRollUpper',
  'mouthShrugLower', 'mouthShrugUpper', ...both('mouthPress', 'mouthLowerDown', 'mouthUpperUp', 'browDown'), 'browInnerUp', ...both('browOuterUp'), 'cheekPuff', ...both('cheekSquint', 'noseSneer'), 'tongueOut'];

// ---- one name for the many ways a shape is called ------------------------------------------------------------------

const bare = s => String(s).toLowerCase().replace(/[^a-z]/g, '');
// other sets of shapes for whole faces: Character Creator and Unified Expressions (VRCFaceTracking) → the common name
const OTHER = {
  eyeBlink: 'eyeBlink eyeClose eyeClosed blink wink', eyeLookDown: 'eyeLookDown', eyeLookUp: 'eyeLookUp', eyeSquint: 'eyeSquint', eyeWide: 'eyeWide', browDown: 'browDrop browDown browLowerer', browOuterUp: 'browRaiseOuter browOuterUp',
  noseSneer: 'noseSneer', cheekSquint: 'cheekRaise cheekSquint', mouthSmile: 'mouthSmile mouthCornerPull', mouthFrown: 'mouthFrown', mouthDimple: 'mouthDimple', mouthStretch: 'mouthStretch', mouthPress: 'mouthPress',
  mouthLowerDown: 'mouthDownLower mouthLowerDown', mouthUpperUp: 'mouthUpUpper mouthUpperUp',
};
const ONE = {
  jawOpen: 'jawOpen mouthOpen', jawForward: 'jawForward', jawLeft: 'jawL jawLeft', jawRight: 'jawR jawRight', mouthClose: 'mouthClose mouthClosed', mouthFunnel: 'mouthFunnel lipFunnel', mouthPucker: 'mouthPucker lipPucker',
  mouthLeft: 'mouthL mouthLeft', mouthRight: 'mouthR mouthRight', mouthRollLower: 'mouthRollInLower mouthRollLower lipSuckLower', mouthRollUpper: 'mouthRollInUpper mouthRollUpper lipSuckUpper',
  mouthShrugLower: 'mouthShrugLower mouthRaiserLower', mouthShrugUpper: 'mouthShrugUpper mouthRaiserUpper', browInnerUp: 'browInnerUp browRaiseInner', cheekPuff: 'cheekPuff', tongueOut: 'tongueOut',
};
const KNOWN = new Map();
for (const [name, list] of Object.entries(ONE)) for (const n of list.split(' ')) KNOWN.set(bare(n), bare(name));
for (const [stem, list] of Object.entries(OTHER)) for (const n of list.split(' ')) for (const [i, side] of SIDES.entries()) for (const s of [side, side[0]]) KNOWN.set(bare(n + s), bare(stem + SIDES[i]));
for (const [i, side] of SIDES.entries()) {  // where the eye looks: «to the nose» and «away» are the same as left and right of that eye
  KNOWN.set(bare(`eyeLIn${side}`), bare(`eyeLookIn${side}`));
  KNOWN.set(bare(`eye${side[0]}LookR`), bare(`eyeLook${i ? 'Out' : 'In'}${side}`)); KNOWN.set(bare(`eye${side[0]}LookL`), bare(`eyeLook${i ? 'In' : 'Out'}${side}`));
  for (const way of ['Up', 'Down']) KNOWN.set(bare(`eye${side[0]}Look${way}`), bare(`eyeLook${way}${side}`));
}
for (const n of ARKIT) KNOWN.set(bare(n), bare(n));
// shapes other sets have in pieces where the common one is whole: all of its pieces go together
const PIECES = new Map(Object.entries({ browInnerUp: 'browRaiseInner', mouthPucker: 'mouthPuckerUp mouthPuckerDown lipPuckerUpper lipPuckerLower', mouthFunnel: 'mouthFunnelUp mouthFunnelDown lipFunnelUpper lipFunnelLower',
  mouthRollLower: 'mouthRollInLower lipSuckLower', mouthRollUpper: 'mouthRollInUpper lipSuckUpper', cheekPuff: 'cheekPuff' })
  .flatMap(([name, list]) => list.split(' ').flatMap(n => ['L', 'R', 'Left', 'Right'].map(s => [bare(n + s), bare(name)]))));
for (const [n, key] of PIECES) KNOWN.set(n, key);

const known = own => KNOWN.get(bare(own)) || (/[_.\- ][LR]$/i.test(own) ? KNOWN.get(bare(own) + (/l$/i.test(own) ? 'eft' : 'ight')) : null);
/** The key a shape is looked up by: `mouthSmile_L`, `Mouth_Smile_L`, `blendShape1.mouthSmileLeft` are one shape. */
export function shapeKey(name) {
  const own = String(name), at = /[_.\-\s](\d{2,3})(?=$|[_.\-\s])/.exec(own);
  if (at) return `${bare(own)}#${at[1]}`;  // «Blink_L_50» is no blink: it is a shape for the way there (`correctives.mjs`)
  const tail = own.replace(/^.*[.:](?=[A-Za-z])/, ''), plain = tail.replace(/^(arkit|blendshape\d*|bs|facs|fcl)[_.:-]?(?=[A-Za-z])/i, '');
  return known(own) || known(tail) || known(plain) || bare(own.replace(/^(arkit|blendshape\d*|bs)[_.:-]?/i, ''));
}
const COMMON = new Map(ARKIT.map(n => [bare(n), n]));
/** The common name of a shape called in any of the known ways, or undefined. */
export const common = name => COMMON.get(shapeKey(name));
/** Shapes of a model by their keys: key → [names]. One name for a key, the one called by it first of all; several only
 *  where the model has a shape in pieces. */
export function byKeys(names) {
  const out = new Map();
  for (const n of names) {
    const key = shapeKey(n), had = out.get(key), piece = PIECES.has(bare(n));
    if (!had || bare(n) === key) out.set(key, [n]); else if (piece && had.every(h => PIECES.has(bare(h)))) had.push(n);
  }
  return out;
}

// ---- sounds ------------------------------------------------------------------------------------------------------

const V = (id, letters, says, shapes, names) => ({ id, letters, says, shapes, names: [id, ...names].flatMap(n => [`viseme${n}`, `vrcv${n}`, `v${n}`, n]).map(n => n.toLowerCase()) });
const pair = (o = {}) => Object.fromEntries(Object.entries(o).flatMap(([n, v]) => (ARKIT.includes(n) ? [[n, v]] : SIDES.map(s => [n + s, v]))));
/** The 15 visemes: `letters` are the sounds, `shapes` how they are made of the common shapes, `names` how models call them. */
export const VISEMES = [
  V('sil', '—', 'Молчит', {}, []),
  V('PP', 'п б м', 'Губы сомкнуты', pair({ mouthPress: 0.45, mouthRollLower: 0.25, mouthRollUpper: 0.2 }), ['vexplosive']),
  V('FF', 'ф в', 'Нижняя губа под зубами', pair({ jawOpen: 0.06, mouthRollLower: 0.5, mouthUpperUp: 0.28 }), ['vdentallip']),
  V('TH', 'межзубный', 'Язык между зубами', pair({ jawOpen: 0.16, tongueOut: 0.25, mouthLowerDown: 0.15, mouthUpperUp: 0.1 }), []),
  V('DD', 'т д', 'Язык за зубами', pair({ jawOpen: 0.14, mouthLowerDown: 0.25, mouthUpperUp: 0.12, mouthStretch: 0.1 }), []),
  V('kk', 'к г х', 'Рот приоткрыт', pair({ jawOpen: 0.2, mouthLowerDown: 0.2, mouthUpperUp: 0.1 }), []),
  V('CH', 'ч ш щ ж', 'Губы раструбом, зубы вместе', pair({ jawOpen: 0.08, mouthFunnel: 0.55, mouthPucker: 0.12, mouthLowerDown: 0.12, mouthUpperUp: 0.12 }), ['vaffricate']),
  V('SS', 'с з ц', 'Зубы вместе', pair({ jawOpen: 0.04, mouthStretch: 0.3, mouthSmile: 0.15, mouthLowerDown: 0.3, mouthUpperUp: 0.16 }), []),
  V('nn', 'н л', 'Язык у нёба', pair({ jawOpen: 0.13, mouthLowerDown: 0.18, mouthUpperUp: 0.1 }), []),
  V('RR', 'р', 'Язык поднят', pair({ jawOpen: 0.18, mouthFunnel: 0.2, mouthLowerDown: 0.2 }), []),
  V('aa', 'а я', 'Рот открыт', pair({ jawOpen: 0.55, mouthLowerDown: 0.25, mouthUpperUp: 0.12 }), ['a', 'aa', 'ah', 'vopen', 'あ']),
  V('E', 'э е', 'Рот широкий', pair({ jawOpen: 0.32, mouthStretch: 0.3, mouthSmile: 0.12, mouthLowerDown: 0.25, mouthUpperUp: 0.12 }), ['e', 'ee', 'え']),
  V('I', 'и ы й', 'Рот узкой щелью', pair({ jawOpen: 0.13, mouthStretch: 0.35, mouthSmile: 0.25, mouthLowerDown: 0.2, mouthUpperUp: 0.12 }), ['i', 'ih', 'vwide', 'い']),
  V('O', 'о ё', 'Губы круглые', pair({ jawOpen: 0.38, mouthFunnel: 0.6, mouthPucker: 0.2 }), ['o', 'oh', 'vtighto', 'お']),
  V('U', 'у ю', 'Губы трубочкой', pair({ jawOpen: 0.14, mouthPucker: 0.65, mouthFunnel: 0.35 }), ['u', 'ou', 'vtight', 'う']),
];
const visemeKey = name => String(name).replace(/^.*[.:](?=v_)/i, 'vrc').replace(/^.*[._]mth[._](?=[a-z]$)/i, '').replace(/[\s_.:-]/g, '').toLowerCase();
/** Shapes of a model that are visemes: id → the name in the file. One letter alone is a viseme only among others of its kind. */
export function visemesIn(names) {
  const found = new Map();
  for (const v of VISEMES) { const name = [...names].find(n => v.names.includes(visemeKey(n))); if (name) found.set(v.id, name); }
  return found.size >= 4 ? found : new Map();
}

const MOUTH = ARKIT.filter(n => /^(mouth|jaw|tongue)/.test(n));
/**
 * A track of the common shapes as a track of visemes, for a model or an engine that knows only them: what mixture of the
 * visemes stands nearest to the mouth of each frame. What is not of the mouth — the eyes, the brows — stays as it was.
 */
export function asVisemes(track) {
  const width = track.channels.length, rest = track.channels.map((n, i) => [n, i]).filter(([n]) => !MOUTH.includes(n)), wide = VISEMES.length + rest.length, list = VISEMES.slice(1), at = MOUTH.map(n => track.channels.indexOf(n)), rows = list.map(v => MOUTH.map(n => v.shapes[n] || 0));
  const cross = rows.map(a => rows.map(b => a.reduce((s, x, i) => s + x * b[i], 0))), data = new Float32Array(track.n * wide), w = new Float64Array(list.length);
  for (let f = 0; f < track.n; f += 1) {
    const now = at.map(i => (i < 0 ? 0 : track.data[f * width + i])), pull = rows.map(r => r.reduce((s, x, i) => s + x * now[i], 0) - 0.01);
    for (let turn = 0; turn < 40; turn += 1) {
      let most = 0;
      for (let j = 0; j < list.length; j += 1) {
        let v = pull[j];
        for (let k = 0; k < list.length; k += 1) if (k !== j) v -= cross[j][k] * w[k];
        v = Math.min(1, Math.max(0, v / cross[j][j]));
        most = Math.max(most, Math.abs(v - w[j])); w[j] = v;
      }
      if (most < 1e-3) break;
    }
    const all = w.reduce((s, v) => s + v, 0), k = all > 1 ? 1 / all : 1;
    data[f * wide] = Math.max(0, 1 - all);
    w.forEach((v, j) => { data[f * wide + 1 + j] = v * k; });
    rest.forEach(([, i], j) => { data[f * wide + VISEMES.length + j] = track.data[f * width + i]; });
  }
  return { ...track, channels: [...VISEMES.map(v => `viseme_${v.id}`), ...rest.map(([n]) => n)], data, moves: undefined };
}

// ---- muscles -----------------------------------------------------------------------------------------------------

const A = (au, title, group, shapes, more = {}) => ({ au, title, group, shapes, ...more });
/** Action Units: `shapes` at the full strength; `near` — the common shapes have none of its own, this is the nearest;
 *  `sides` — the two halves of the face do it apart (AU 12 of the left side is «L12»). */
export const UNITS = [
  A(1, 'Внутренний край бровей вверх', 'Брови', { browInnerUp: 1 }), A(2, 'Внешний край бровей вверх', 'Брови', pair({ browOuterUp: 1 }), { sides: true }), A(4, 'Брови сдвинуты и опущены', 'Брови', pair({ browDown: 1 }), { sides: true }),
  A(5, 'Верхние веки подняты', 'Глаза', pair({ eyeWide: 1 }), { sides: true }), A(6, 'Щёки подняты', 'Глаза', pair({ cheekSquint: 1 }), { sides: true }), A(7, 'Веки напряжены', 'Глаза', pair({ eyeSquint: 1 }), { sides: true }), A(43, 'Глаза закрыты', 'Глаза', pair({ eyeBlink: 1 }), { sides: true }),
  A(61, 'Взгляд влево', 'Взгляд', { eyeLookOutLeft: 1, eyeLookInRight: 1 }), A(62, 'Взгляд вправо', 'Взгляд', { eyeLookInLeft: 1, eyeLookOutRight: 1 }), A(63, 'Взгляд вверх', 'Взгляд', pair({ eyeLookUp: 1 })), A(64, 'Взгляд вниз', 'Взгляд', pair({ eyeLookDown: 1 })),
  A(9, 'Нос сморщен', 'Нос и щёки', pair({ noseSneer: 1 }), { sides: true }), A(34, 'Щёки надуты', 'Нос и щёки', { cheekPuff: 1 }),
  A(10, 'Верхняя губа вверх', 'Губы', pair({ mouthUpperUp: 1 }), { sides: true }), A(12, 'Уголки губ вверх', 'Губы', pair({ mouthSmile: 1 }), { sides: true }), A(14, 'Ямочки', 'Губы', pair({ mouthDimple: 1 }), { sides: true }), A(15, 'Уголки губ вниз', 'Губы', pair({ mouthFrown: 1 }), { sides: true }),
  A(16, 'Нижняя губа вниз', 'Губы', pair({ mouthLowerDown: 1 }), { sides: true }), A(17, 'Подбородок вверх', 'Губы', { mouthShrugLower: 1, mouthShrugUpper: 0.4 }), A(18, 'Губы трубочкой', 'Губы', { mouthPucker: 1 }), A(20, 'Губы растянуты', 'Губы', pair({ mouthStretch: 1 }), { sides: true }),
  A(22, 'Губы раструбом', 'Губы', { mouthFunnel: 1 }), A(23, 'Губы напряжены', 'Губы', { ...pair({ mouthPress: 0.5 }), mouthRollLower: 0.3, mouthRollUpper: 0.3 }, { near: true }), A(24, 'Губы сжаты', 'Губы', pair({ mouthPress: 1 }), { sides: true }), A(28, 'Губы втянуты', 'Губы', { mouthRollLower: 1, mouthRollUpper: 1 }),
  A(25, 'Губы разомкнуты', 'Челюсть и язык', { ...pair({ mouthLowerDown: 0.3, mouthUpperUp: 0.15 }), jawOpen: 0.05 }, { near: true }), A(26, 'Челюсть опущена', 'Челюсть и язык', { jawOpen: 0.4 }), A(27, 'Рот распахнут', 'Челюсть и язык', { jawOpen: 1 }), A(29, 'Челюсть вперёд', 'Челюсть и язык', { jawForward: 1 }),
  A('30L', 'Челюсть влево', 'Челюсть и язык', { jawLeft: 1 }), A('30R', 'Челюсть вправо', 'Челюсть и язык', { jawRight: 1 }), A(19, 'Язык показан', 'Челюсть и язык', { tongueOut: 1 }),
];
const unitOf = new Map(UNITS.map(u => [String(u.au), u]));
export const unit = au => unitOf.get(String(au));
/** Letters of strength: a trace, slight, marked, strong, the most there is. */
export const LETTERS = [['A', 0.12], ['B', 0.3], ['C', 0.5], ['D', 0.75], ['E', 1]];
export const letterOf = v => (v < 0.05 ? '' : LETTERS.find(([, top], i) => v <= (top + (LETTERS[i + 1]?.[1] ?? 2)) / 2)[0]);

/** «1C+L12B+26» → the strengths of the common shapes. A unit without a letter is marked (C). */
export function fromCode(code, times = 1) {
  const out = {};
  for (const word of String(code).toUpperCase().split(/[+\s,]+/).filter(Boolean)) {
    const [, side, au, letter] = /^(?:AU)?([LR]?)(\d+[LR]?)([A-E]?)$/.exec(word) || [], u = unit(au);
    if (!u) throw new Error(`нет такой единицы действия: ${word}`);
    const v = LETTERS.find(l => l[0] === (letter || 'C'))[1] * times;
    for (const [n, k] of Object.entries(u.shapes)) if (!side || !u.sides || n.endsWith(side === 'L' ? 'Left' : 'Right')) out[n] = Math.min(1, Math.max(out[n] || 0, k * v));
  }
  return out;
}

/** How strong every unit is on a face: au → {v, left, right}. `at(name)`: the strength of a common shape. */
export function unitsAt(at) {
  const out = new Map();
  for (const u of UNITS) {
    if (u.near) continue;  // it has no shape of its own to be told by
    const side = s => { const own = Object.entries(u.shapes).filter(([n]) => !s || n.endsWith(s)); return own.length ? Math.min(...own.map(([n, k]) => at(n) / k)) : 0; };
    const [left, right] = u.sides ? SIDES.map(side) : [side(''), side('')];
    out.set(u.au, { v: Math.max(left, right), left, right });
  }
  const open = at('jawOpen');  // one jaw is written once: dropped, or opened wide
  out.get(27).v = out.get(27).left = out.get(27).right = open > 0.6 ? open : 0;
  out.get(26).v = out.get(26).left = out.get(26).right = open > 0.6 ? 0 : Math.min(1, open / 0.4);
  return out;
}

/** The face written down: «1C+4B+L12A». */
export function codeOf(at, least = 0.1) {
  return [...unitsAt(at)].filter(([, s]) => s.v >= least).sort((a, b) => parseInt(a[0], 10) - parseInt(b[0], 10)).map(([au, { v, left, right }]) => {
    const one = unit(au).sides && Math.abs(left - right) > 0.35 * v ? (left > right ? 'L' : 'R') : '';
    return `${one}${au}${letterOf(v)}`;
  }).join('+');
}

// ---- feelings ----------------------------------------------------------------------------------------------------

/** Ready faces. `code` is the face in Action Units: the first seven are the ones people of all lands know (Ekman). */
export const FEELINGS = [
  { id: 'joy', title: 'Радость', code: '6D+12E+25C' }, { id: 'sadness', title: 'Грусть', code: '1D+4B+15D+17C+43A' }, { id: 'anger', title: 'Злость', code: '4E+5C+7D+9B+15B+17B+24C' },
  { id: 'surprise', title: 'Удивление', code: '1E+2E+5D+27C' }, { id: 'fear', title: 'Страх', code: '1E+2C+4C+5E+20D+25C+26B' }, { id: 'disgust', title: 'Отвращение', code: '4C+7C+9E+10D+15C+17C' }, { id: 'contempt', title: 'Презрение', code: 'L12C+L14D+R4A+7B' },
  { id: 'smile', title: 'Улыбка', code: '6B+12C' }, { id: 'smirk', title: 'Ухмылка', code: 'L12D+L14C+L2C+R4B+7B' }, { id: 'laugh', title: 'Смех', code: '6E+7C+12E+25D+27C+43C' }, { id: 'pain', title: 'Боль', code: '4E+6D+7D+9C+10C+20C+25C+43D' }, { id: 'crying', title: 'Плач', code: '1E+4C+6D+15E+17D+20B+25B+43C' },
  { id: 'shy', title: 'Смущение', code: '1B+12B+24B+64C+R14B' }, { id: 'sleepy', title: 'Сонливость', code: '1A+43D+26A' }, { id: 'thinking', title: 'Раздумье', code: 'L4C+R2C+18B+30LB+62C+63C' }, { id: 'doubt', title: 'Сомнение', code: 'L4D+R2D+7C+15B+17B' },
  { id: 'pout', title: 'Обида', code: '1C+4B+17D+18C+34A' }, { id: 'resolve', title: 'Решимость', code: '4C+7C+17B+24C' },
].map(f => ({ ...f, shapes: fromCode(f.code) }));

/** Which languages the shapes of a model speak: how many of each are found under any name. */
export function spoken(names) {
  const keys = new Set([...names].map(shapeKey)), own = ARKIT.filter(n => keys.has(shapeKey(n)));
  return { arkit: own.length, missing: ARKIT.filter(n => !keys.has(shapeKey(n))), visemes: visemesIn(names), units: UNITS.filter(u => Object.keys(u.shapes).every(n => keys.has(shapeKey(n)))).length };
}
