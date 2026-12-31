// «Инструменты»: everything a movement is made and corrected with, in one window, with an honest state of each. The list
// and the states come from the server (toolbox.py); what «Открыть» does is told by the bench.
import { emblem } from './emblem.mjs';
import { BODIES, bodyPicture } from './who.mjs';
import { openWindow } from './windows.mjs';

const STATES = { ready: ['is-ready', 'Готов'], off: ['is-warn', 'Нужна настройка'], absent: ['is-warn', 'Не подключён'], wait: ['is-info', 'Ждёт вашего слова'], later: ['', 'Позже'], no: ['', 'Не берём'] };

/** What is shown for a body: a tool that says nothing of bodies serves everyone. What was looked at and not taken goes apart. */
export function shelves(groups, body) {
  const fits = t => !body || !t.bodies || t.bodies.includes(body), all = groups.flatMap(g => g.tools).filter(fits);
  return { groups: groups.map(g => ({ ...g, tools: g.tools.filter(t => t.state !== 'no' && fits(t)) })).filter(g => g.tools.length), left: all.filter(t => t.state === 'no'), ready: all.filter(t => t.state === 'ready').length, all: all.filter(t => t.state !== 'no').length };
}

/** ctx: { host, env, el, press, setChildren, why(tool), run(tool) } — why() says what a tool lacks here, '' when nothing. */
export function mountToolbox(ctx) {
  const { env, el, press } = ctx;
  let body = '', win = null;

  function card(t) {
    const [cls, word] = t.state === 'ready' && t.runtime_key ? ['is-ready', 'Установлен'] : STATES[t.state], why = t.state === 'ready' && t.open ? ctx.why(t) : '';
    return el('article', { class: `bn-tool is-${t.state}` }, emblem(t.picture || t.id, 48), el('div', {},
      el('header', {}, el('b', {}, t.title), el('span', { class: `ms-pill ${cls}` }, word)),
      el('p', {}, t.gives || t.says), t.gives && t.says ? el('p', { class: 'bn-muted' }, t.says) : null,
      el('div', { class: 'bn-acts' },
        t.state === 'ready' && t.open ? press(t.open === 'agent' ? 'Поручить агенту' : 'Открыть', () => { win.close(); ctx.run(t); }, { disabled: Boolean(why), hint: why }) : null,
        ['off', 'absent'].includes(t.state) ? press('Подключить', () => { win.close(); env.openConnections(t.runtime_key || t.id); }) : null,
        t.link ? el('a', { class: 'bn-href', href: t.link, target: '_blank', rel: 'noopener noreferrer' }, 'Страница программы') : null,
        why ? el('small', { class: 'bn-muted' }, why) : null)));
  }

  function view() {
    const s = shelves(env.status()?.toolbox || [], body);
    if (!s.all) return el('p', { class: 'bn-muted' }, 'Студия запущена до обновления и ещё не знает списка инструментов. Он появится после её перезапуска.');
    const chip = (id, title) => el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(body === id), on: { click: () => { body = id; paint(); } } }, id ? bodyPicture(el, id, 22) : null, title);
    return [el('div', { class: 'bn-tool-bar' }, el('div', { class: 'bn-chips', role: 'group', 'aria-label': 'Для кого' }, chip('', 'Для всех'), BODIES.map(b => chip(b.id, b.title))), el('p', { class: 'bn-muted' }, `Готово ${s.ready} из ${s.all}`)),
      s.groups.map(g => el('section', { class: 'bn-shelf' }, el('h3', {}, g.title), el('p', { class: 'bn-muted' }, g.about), el('div', { class: 'bn-shelf-row' }, g.tools.map(card)))),
      s.left.length ? el('details', { class: 'bn-more' }, el('summary', {}, `Посмотрели и не берём: ${s.left.length}`), el('ul', { class: 'bn-left-out' }, s.left.map(t => el('li', {}, el('b', {}, t.title), ` ${t.says}`)))) : null];
  }
  const paint = () => win?.draw(view());

  return { open(kind = '') { win?.close(); body = BODIES.some(b => b.id === kind) ? kind : ''; const mine = win = openWindow(ctx, { title: 'Инструменты', cls: 'is-wide', onClose: () => { if (win === mine) win = null; } }); paint(); }, forget() { win?.close(); } };
}
