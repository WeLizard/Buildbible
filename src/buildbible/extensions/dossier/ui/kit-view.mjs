// «Комплект»: every part a finished thing is made of, with the files that speak for it.
import { el, icon, inside, link } from '/static/kit/kit.mjs';
import * as R from './rules.mjs';

const SHOWN = 4, WORD = { model: '3D', audio: 'звук', video: 'видео', text: 'текст', other: 'файл' };

export function kitView(app, { card, thing, kit }, { open, step }) {
  if (!kit) return [];
  const groups = [...new Set(kit.parts.map(p => p.group))];
  const picture = f => el.action({ class: 'ds-file', title: `${R.fileName(f.path)}${f.inside ? ', внутри модели' : ''}`, 'aria-label': `Открыть ${R.fileName(f.path)}`, on: () => open(f.path) },
    f.kind === 'image' ? el('img', { src: app.url(f.path, 128), alt: '', loading: 'lazy', decoding: 'async' }) : el('span', {}, WORD[f.kind] || WORD.other));
  const part = p => {
    const own = p.files.filter(f => !f.inside), files = own.length ? own : p.files, there = p.state !== 'none';
    const said = p.state === 'file' ? (own.length ? '' : 'внутри модели') : p.state === 'step' ? 'шаг пройден, файл в карточке не назван' : p.state === 'skip' ? 'шаг отмечен ненужным' : p.must ? 'не хватает' : 'нет, можно без этого';
    return el('li', { class: `ds-part${there ? ' is-done' : p.must ? ' is-wait' : ''}`, 'data-id': p.id },
      el('span', { class: 'ds-sign' }, icon(there ? 'done' : 'minus', 16)), el('span', { class: 'ds-part-name' }, p.title, said ? el('small', {}, said) : null),
      files.length ? el('span', { class: 'ds-files' }, files.slice(0, SHOWN).map(picture), files.length > SHOWN ? el('small', {}, `ещё ${files.length - SHOWN}`) : null)
        : !there && p.step && thing && inside() ? link('К шагу', () => step(p.step), { title: 'Страница вещи на этом шаге: чем его сделать и куда сдать файл' }) : null);
  };
  return el('div', { class: 'ds-groups' }, groups.map(g => el('section', { class: 'k-panel', 'aria-label': g }, el.panelHead(el('h2', {}, g)), el('ul', {}, kit.parts.filter(p => p.group === g).map(part)))));
}
