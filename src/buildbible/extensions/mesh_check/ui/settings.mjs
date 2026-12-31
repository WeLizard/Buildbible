// «Правила и папки»: which file keeps the budgets, where the models lie and which tier each kind of object takes. The choice is kept
// in the companion of the project. An empty field — «найти автоматически», with what was found written in it in grey.
import { button, el, setChildren, windowOf } from '/static/kit/kit.mjs';
import { settingsOf, unitOf } from './rules.mjs';

const num = n => Number(n).toLocaleString('ru-RU');

/** ``save(payload)`` answers when the choice is kept, or throws with the reason. */
export function settingsWindow(d, save) {
  const r = d.rules, tiers = r.tiers || [], found = (words, none) => (words ? `${words} — найдено автоматически` : none);
  const field = (label, hint, input) => el.field(label, input, hint ? el('span', { class: 'k-note' }, hint) : null);
  const rules = el('input', { type: 'text', class: 'k-input', spellcheck: 'false', value: r.chosen ? r.path : '', placeholder: found(r.path, 'config/poly_budget.json') });
  const roots = el.textArea({ rows: 3, spellcheck: 'false', placeholder: found(d.roots.map(x => (x === '.' ? 'весь проект' : x)).join('\n'), 'art/props') }, d.roots_chosen ? d.roots.join('\n') : '');
  const card = el('input', { type: 'text', class: 'k-input', maxlength: 64, spellcheck: 'false', value: d.card_name_chosen ? d.card_name : '', placeholder: d.card_name_chosen ? 'card.json' : d.card_name });
  const kinds = d.kinds_seen.map(({ key, count }) => {
    const now = d.kinds[key] || '', known = !now || now === 'size' || tiers.some(t => t.tier === now);
    const pick = el.dropdown({ 'data-kind': key, 'aria-label': `Уровень для вида ${key === '-' ? 'без карточки' : key}` },
      [['', key === '-' ? 'не сравнивать' : 'уровень с таким же именем, иначе по габариту'], ['size', 'по габариту'], ...tiers.map(t => [t.tier, t.label]), ...(known ? [] : [[now, `«${now}» — такого уровня в правилах нет`]])]
        .map(([value, words]) => el.option({ value, selected: value === now }, words)));
    return { key, pick, row: el('tr', {}, el('th', { scope: 'row' }, key === '-' ? 'без карточки' : key), el('td', { class: 'is-number' }, num(count)), el('td', {}, pick)) };
  });
  const form = () => ({ rules: rules.value, roots: roots.value, card_name: card.value, kinds: Object.fromEntries(kinds.map(k => [k.key, k.pick.value])) }), was = form();
  const bad = el('p', { class: 'k-bad', role: 'alert', hidden: true });
  let saving = false;
  const go = button('Сохранить', { class: 'is-yes', on: async () => {
    if (saving) return;
    const changed = settingsOf(form(), was, d.kinds);
    saving = true; go.setAttribute('aria-disabled', 'true'); bad.hidden = true;
    try {
      if (Object.keys(changed).length) await save(changed);
      dialog.close();
    } catch (e) { setChildren(bad, e.message); bad.hidden = false; saving = false; go.removeAttribute('aria-disabled'); bad.scrollIntoView({ block: 'nearest' }); }
  } }, 'save');
  const dialog = windowOf('Правила и папки', el('div', { class: 'mc-settings' },
    el.note({}, 'Сам проект не меняется: выбор хранится рядом с ним. Пустое поле — найти автоматически.'),
    field('Файл бюджетов', 'Путь от корня проекта', rules),
    tiers.length ? el('table', {}, el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, 'Уровень'), el('th', { scope: 'col', class: 'is-number' }, `Бюджет, ${unitOf(d)}`), el('th', { scope: 'col', class: 'is-number' }, 'Сторона предмета'))),
      el('tbody', {}, tiers.map(t => el('tr', {}, el('th', { scope: 'row' }, t.label), el('td', { class: 'is-number' }, `${num(t.min)}–${num(t.max)}`), el('td', { class: 'is-number' }, t.min_size_m === undefined ? '—' : `от ${num(t.min_size_m)} м`))))) : null,
    r.note ? el.note({}, r.note) : null,
    kinds.length && tiers.length ? [el('h3', {}, 'С каким уровнем сравнивать'), el.note({}, 'Вид берётся из карточки объекта (поле kind, после двоеточия — роль).'),
      el('table', {}, el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, 'Вид'), el('th', { scope: 'col', class: 'is-number' }, 'Объектов'), el('th', { scope: 'col' }, 'Уровень'))), el('tbody', {}, kinds.map(k => k.row)))] : null,
    field('Папки с моделями', 'По одной в строке. Без выбора берутся папки, где лежат карточки', roots), field('Имя файла карточки', '', card), bad,
    el.actions(button('Отмена', { on: () => dialog.close() }), go)), { class: 'mc-window-settings' });
}
