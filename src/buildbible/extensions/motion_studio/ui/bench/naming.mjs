// What a bone is, said by a person when the skeleton has not told it: a choice in the card of the bone and a word over the list of
// parts. The answer is kept by the Studio for every file of the skeleton, the model itself is not changed (`character_rules.name_bones`).
import { collarOf, headOf, neckChain } from './anatomy.mjs';
import { LIMB_SLOTS, bonesOf, twinOf } from './build.mjs';

const FINGERS = [['Thumb', 'Большой'], ['Index', 'Указательный'], ['Middle', 'Средний'], ['Ring', 'Безымянный'], ['Little', 'Мизинец']], JOINTS = ['Proximal', 'Intermediate', 'Distal'];
const ARM = [['Shoulder', 'Ключица'], ['UpperArm', 'Плечо'], ['LowerArm', 'Предплечье'], ['Hand', 'Кисть']], LEG = [['UpperLeg', 'Бедро'], ['LowerLeg', 'Голень'], ['Foot', 'Стопа'], ['Toes', 'Носок']];
const sided = (side, rows) => rows.map(([slot, title]) => [side + slot, title]);

/** What a bone may be, in groups: [title, [[name in the standard VRM, title], …]]. */
export const slotGroups = (beast = false) => [
  ['Тело', [['hips', 'Таз'], ['spine', 'Поясница'], ['chest', 'Грудь'], ['neck', 'Шея'], ['head', 'Голова']]],
  ...[['left', 'левая'], ['right', 'правая']].flatMap(([side, word]) => [
    [beast ? `Передняя ${word} лапа` : `${word[0].toUpperCase()}${word.slice(1)} рука`, sided(side, ARM)],
    [beast ? `Задняя ${word} лапа` : `${word[0].toUpperCase()}${word.slice(1)} нога`, sided(side, LEG)]]),
  ...[['left', 'левой'], ['right', 'правой']].map(([side, word]) => [`Пальцы ${word} ${beast ? 'передней лапы' : 'руки'}`, FINGERS.flatMap(([f, title]) => JOINTS.map((j, n) => [side + f + j, `${title}, сустав ${n + 1}`]))]),
];

/** What the bench takes a bone for now: its name in the standard, '' when it is no joint of the body. */
export function slotOf(perf, i) {
  const { rig } = perf, limb = Object.entries(LIMB_SLOTS).find(([, [id, part]]) => rig.limbs[id]?.[part] === i);
  if (limb) return limb[0];
  if (i === rig.hips) return 'hips';
  if (i === headOf(perf)) return 'head';
  for (const [side, S] of [['left', 'L'], ['right', 'R']]) {
    if (rig.limbs[`arm${S}`] && collarOf(perf, rig.limbs[`arm${S}`]) === i) return `${side}Shoulder`;
    for (const [f] of FINGERS) { const n = (rig.fingers[S][f === 'Little' ? 'pinky' : f.toLowerCase()] || []).indexOf(i); if (n >= 0 && n < 3) return side + f + JOINTS[n]; }
  }
  const neck = neckChain(perf), back = [];
  for (let k = neck.length ? perf.parentOf[neck[0]] : -1; k >= 0 && k !== rig.hips; k = perf.parentOf[k]) back.unshift(k);
  return i === neck[0] ? 'neck' : i === back[0] ? 'spine' : i === back.at(-1) ? 'chest' : '';
}

const other = slot => slot.replace(/^left|^right/, side => (side === 'left' ? 'right' : 'left'));

/** What is named when a person calls the bone `i` a `slot` ('' — takes his word back): { slot: name of the bone }. The twin on the
 *  other side is called alike, unless he has named something there himself. */
export function sayBone(perf, mine, i, slot) {
  const bones = { ...mine }, name = perf.names[i], twin = perf.names[twinOf(bonesOf(perf), i)], over = slot && other(slot);
  for (const was of Object.keys(mine).filter(s => mine[s] === name)) { delete bones[was]; if (twin && mine[other(was)] === twin) delete bones[other(was)]; }
  if (slot) bones[slot] = name;
  if (twin && over !== slot && !bones[over] && !Object.values(bones).includes(twin)) bones[over] = twin;
  return bones;
}

/** Left and right of everything the build has named, the other way round. */
export const swapSides = perf => Object.fromEntries(perf.called.map((slot, i) => [slot, perf.names[i]]).filter(([slot, name]) => /^(left|right)[A-Z]/.test(slot) && slot !== name).map(([slot, name]) => [other(slot), name]));

export function mountNaming({ env, el, press, toast, bench: B, renamed }) {
  const canSay = () => Boolean(B.file?.skinned && B.file.place !== 'figures' && B.perf);
  const mine = () => B.file?.rules?.named || {};

  async function keep(bones) {
    const { file, perf } = B;
    try {
      const { rules } = await env.studio('name_bones', { project: env.pid(), character: file.key, bones });
      file.rules = rules || null;
    } catch (e) { toast(`Названия костей не сохранены: ${e.message || e}`, 'bad'); }
    perf.setJoints(file.rules);
    if (perf === B.perf) renamed();
  }

  /** «Это …» in the card of the chosen bone. */
  function row(i) {
    if (!canSay() || i < 0) return null;
    const own = Object.keys(mine()).find(slot => mine()[slot] === B.perf.names[i]), now = slotOf(B.perf, i), [id, part] = LIMB_SLOTS[own] || [], limb = id && B.perf.rig.limbs[id];
    const pick = el('select', { 'aria-label': 'Что это за кость', 'data-focus': 'bone-is', on: { change: ev => keep(sayBone(B.perf, mine(), i, ev.target.value)) } },
      el('option', { value: '' }, own ? 'Как узнала программа' : 'Другая кость'),
      slotGroups(B.perf.onFour).map(([title, rows]) => el('optgroup', { label: title }, rows.map(([slot, name]) => el('option', { value: slot, selected: slot === (own || now) ? true : null }, name)))));
    const apart = own && id && limb?.[part] !== i;
    return el('div', { class: 'bn-said-bone' }, el('label', { class: 'bn-field is-wide' }, 'Это', pick),
      apart ? el('p', { class: 'bn-muted' }, `Одной кости мало: ${id.startsWith('arm') ? 'рука сложится, когда названы плечо, предплечье и кисть' : 'нога сложится, когда названы бедро, голень и стопа'}. В скелете они должны идти друг за другом.`)
        : own ? el('p', { class: 'bn-muted' }, 'Названо вами.') : null);
  }

  /** What a bone is, for the list: only where its own name does not tell it. */
  const titles = new Map(slotGroups().flatMap(([, rows]) => rows));
  const title = i => (canSay() && (B.perf.known.by === 'build' || Object.values(mine()).includes(B.perf.names[i])) ? titles.get(slotOf(B.perf, i)) || '' : '');

  /** Over the list of parts: how the bones were known, and what to do when it is wrong. */
  function word() {
    const { perf } = B;
    if (!canSay()) return null;
    const count = Object.keys(mine()).length, blind = !Object.keys(perf.rig.limbs).length, built = perf.known.by === 'build', fix = 'Нажмите кость и в её свойствах выберите, что это.';
    const said = blind ? 'Рук и ног в этом скелете не видно. Если они есть, назовите их.' : count ? `Часть костей названа вами${built ? ', остальные узнаны по строению' : ''}.` : 'По именам костей не понять, где что. Части тела узнаны по строению, ошибку можно поправить.';
    if (!count && !built && !blind) return null;
    return el('div', { class: 'bn-known' },
      el('p', { class: 'bn-muted' }, `${said} ${fix}`),
      perf.known.guessed ? el('p', { class: 'bn-muted' }, 'По скелету не видно, куда смотрит персонаж. Левая и правая сторона могут быть перепутаны.') : null,
      count || perf.known.guessed ? el('div', { class: 'bn-acts' }, perf.known.guessed ? press('Поменять стороны', () => keep(count ? Object.fromEntries(Object.entries(mine()).map(([slot, name]) => [other(slot), name])) : swapSides(perf))) : null,
        count ? press('Забыть мои названия', () => keep({})) : null) : null);
  }

  return { row, title, word };
}
