// What lies over the picture itself: where it is looked at from, what is round it, and whether its end meets its beginning.
import { button, el } from '/static/kit/kit.mjs';
import { menu } from './menu.mjs';

const line = (words, ...nodes) => el('div', { class: 'ef-menu-row' }, el('span', { class: 'k-label' }, words), nodes);

/** ``node`` is the scene, ``stage`` the picture in it; the rest are controls of the scene and of the line of time that stand here; ``strip`` says whose effect is looked at. */
export function sceneTools(app, node, stage, { look, back, stand, more, guides, camera, round, strip }) {
  const flag = (key, set) => { let on = app.kept[key] !== false; const put = v => { on = v; set(on); }; put(on); return { get on() { return on; }, turn() { put(!on); app.keep(key, on); app.show(); } }; };
  const grid = button('Сетка', { class: 'is-small', title: 'Сетка позади эффекта', on: () => net.turn() }, 'grid');
  const net = flag('effectGrid', on => { node.classList.toggle('has-effect-grid', on); grid.setAttribute('aria-pressed', String(on)); });
  const held = el.check({ on: { change: () => hands.turn() } }), handles = el.toggle({ title: 'Путь и ручки выбранного слоя' }, held, 'Ручки слоя');
  const hands = flag('effectHandles', on => { node.classList.toggle('without-guides', !on); held.checked = on; });
  const from = menu('Камера', [line('Ракурс', look), camera], { sign: 'camera', look: 'is-small', title: 'Откуда смотреть на эффект' });
  const around = menu('Вид', [line('Фон', back), line('Стенд', el('span', { class: 'ef-menu-pair' }, stand, more)), handles, guides], { sign: 'eye', look: 'is-small', stays: true, title: 'Фон, стенд и подсказки на сцене' });
  stage.append(el('div', { class: 'ef-scene-tools' }, from, around, grid, round, strip));
  const names = { space: 'в пространстве', side: 'сбоку', camera: 'из кадра', free: 'свой ракурс' };
  return { paint(seen) { from.say(names[seen] ? `Камера: ${names[seen]}` : 'Камера'); } };
}
