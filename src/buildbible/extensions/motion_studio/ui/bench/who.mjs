// Who moves. What a movement can be made with depends on the body first of all: a human one is taken off a video by a
// capture engine, everybody else is moved on his own rig. A beast built like a human is moved like one, his tail and ears
// follow by physics. The kinds are those of review_movements.py.
export const BODIES = [
  { id: 'human', title: 'Человек', word: 'человек', about: 'Ходит прямо, есть кисти, пальцы и лицо', name: 'Человек', figure: 'man' },
  { id: 'upright', title: 'Зверь-гуманоид', word: 'зверь-гуманоид', about: 'Тело человека, а морда, уши и хвост звериные', name: 'Зверь', figure: 'fox' },
  { id: 'quad', title: 'На четырёх лапах', word: 'на четырёх лапах', about: 'Собака, кошка, лошадь', name: 'Зверь', figure: 'dog' },
  { id: 'bird', title: 'Птица', word: 'птица', about: 'Летает, ходит на двух лапах', name: 'Птица', figure: 'eagle' },
  { id: 'dragon', title: 'Дракон', word: 'дракон', about: 'Крылья, хвост и лапы сразу', name: 'Дракон', figure: 'wyvern' },
  { id: 'other', title: 'Другое тело', word: 'своё тело', about: 'Много ног, щупальца, механизм', name: 'Существо', figure: 'spider' },
];
/** «animal» is the older word for whoever is no human: what kind of body it has was not asked then. */
const OLDER = { id: 'animal', title: 'Существо', word: 'существо, вид тела не указан', about: '', figure: '' };

export const bodyOf = kind => BODIES.find(b => b.id === kind) || (kind === 'animal' ? OLDER : null);
/** Nobody has said yet what body this is: a human marked «существо» long ago would never be offered a capture. */
export const unasked = kind => !BODIES.some(b => b.id === kind);
export const isCreature = kind => Boolean(kind) && kind !== 'human' && kind !== 'upright';
/** Whether an engine reads this body off a video: one that says nothing of bodies knows the human one only. */
export const readsBody = (engine, kind) => (engine.bodies ? engine.bodies.includes(kind || 'human') : !isCreature(kind));
/** Surely not a body like a human one: the old «существо» says nothing of it. */
export const surelyCreature = kind => isCreature(kind) && !unasked(kind);

export function bodyPicture(el, kind, size = 44) {
  const known = !unasked(kind);
  return el('span', { class: `bn-body${known ? '' : ' is-unknown'}`, style: `--size:${size}px` }, known ? el('img', { src: `bodies/${kind}.webp`, alt: '', width: size, height: size }) : '?');
}

export function bodyTiles(el, chosen, on) {
  return el('div', { class: 'bn-bodies', role: 'radiogroup', 'aria-label': 'Какое тело' }, BODIES.map(b => el('button', { type: 'button', role: 'radio', class: 'bn-body-tile', 'aria-checked': String(b.id === chosen), on: { click: () => on(b.id) } },
    bodyPicture(el, b.id, 96), el('b', {}, b.title), el('small', {}, b.about))));
}
