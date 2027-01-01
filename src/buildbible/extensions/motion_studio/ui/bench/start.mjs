// Where a movement begins: who moves, his model, and what the movement is taken from. A project without movements shows
// this in its empty scene; everywhere else it opens as a window, from «Новое движение» or the round menu.
import { emblem } from './emblem.mjs';
import { MAKERS, forRecipes, makerOff } from './recipes.mjs';
import { bodyOf, bodyPicture, bodyTiles, isCreature, readsBody, unasked } from './who.mjs';
import { openWindow } from './windows.mjs';

const MODEL = '.glb,.gltf,.fbx';

/** The ways to get a movement for this body. `now` — what the workshop knows of itself (see below in cards()). */
export function waysFor(kind, now) {
  const beast = isCreature(kind), furry = kind === 'upright', way = (id, picture, title, about, off = '') => ({ id, picture, title, about, off });
  return [
    way('film', beast ? 'creature' : 'two-view', 'С ролика', beast && now.film ? 'Закажите ролик или положите свой: программа снимет шаг, бег и стойку на четырёх лапах' : beast ? 'Закажите ролик или положите свой. Читает его отдельная программа: на нового персонажа ей нужно около 40 минут, подготовку ведёт агент' : furry ? 'Снимите человека: программа возьмёт тело, кисти и лицо и положит на зверя. Хвост и уши потом оживут одной кнопкой' : 'Закажите ролик или положите свой: программа снимет с него тело, кисти и лицо', !beast && !now.film ? 'Программы захвата не подключены' : ''),
    beast ? null : way('camera', 'camera', 'Записать себя', furry ? 'Сыграйте за него перед веб-камерой: запись сразу станет роликом' : 'Сыграйте движение перед веб-камерой: запись сразу станет роликом', now.camera ? '' : 'Этот браузер не умеет записывать камеру'),
    way('words', beast ? 'unimate' : 'kimodo', 'По описанию', beast ? 'Одна фраза. Движется скелет самого персонажа, с хвостом и ушами' : furry ? 'Одна фраза. Тело двигается как у человека, хвост и уши оживут одной кнопкой' : 'Одна фраза, около минуты счёта', now.words ? '' : 'Движки по описанию не подключены'),
    ...(forRecipes(kind) ? MAKERS.map(x => way(x.way, x.id, x.title, x.about, now.recipesOff?.[x.way] ?? `Движок «${x.title}» не подключён`)) : []),
    way('atlas', 'atlas', 'Из атласа', now.atlas ? `Выбрать по картинке, что нужно: ${now.atlas} движений с пояснениями` : 'Справочник движений с картинками. Его папка ещё не указана'),
    way('ready', 'file', 'Готовый клип', now.library ? `Свой файл или библиотека этого компьютера: ${now.library}` : 'Свой файл GLB, FBX или BVH'),
    way('hands', 'correct', 'Руками', 'Начать с исходной позы и поставить ключи самому'),
  ].filter(Boolean);
}

/** ctx: { host, env, el, press, setChildren, toast, moves, relay, canRecord(), run(way, code, idea) } */
export function mountStart(ctx) {
  const { env, el, press, toast, moves, relay } = ctx;
  const fresh = () => ({ track: null, anew: false, kind: '', title: '', character: '', own: null, idea: null, busy: '' });
  let S = fresh(), place = null, win = null;

  const chosen = () => (S.anew ? null : relay.groups().find(g => g.track === S.track) || null);
  const kindNow = () => (S.anew ? S.kind : chosen() ? relay.wayOf(chosen()).kind : '');

  /** Whose movement is meant first: of the one that is open, or the only one there is. */
  function guess() {
    const list = relay.groups(), now = moves.current();
    if (!list.length) S.anew = true;
    else if (S.track === null && !S.anew) S.track = list.find(g => g.track === now?.track)?.track ?? (list.length === 1 ? list[0].track : null);
  }

  /** What the way is about to be begun for: a new character is written down here, a known one gets what was changed. */
  async function settle() {
    const pid = env.pid(), own = S.own ? `companion:${await env.keepFile(S.own, 'hero')}` : '';
    relay.still(pid);
    if (!S.anew) {
      const g = chosen();
      if (own) await relay.setWay(g, { character: own });
      return g.track;
    }
    const taken = relay.groups().map(g => g.title.toLowerCase()), base = S.title.trim() || bodyOf(S.kind).name;
    let title = base;
    for (let n = 2; !S.title.trim() && taken.includes(title.toLowerCase()); n += 1) title = `${base} ${n}`;
    const { group } = await env.board('add_movement_group', { project_id: pid, title, kind: S.kind, character: own || S.character, auto: true });
    relay.still(pid);
    relay.addGroup(group);
    return group.track;
  }

  async function go(way) {
    if (S.busy) return;
    if (way.id === 'atlas' && !S.idea) { const back = { ...S }; ctx.atlas(card => { S = { ...back, busy: '', idea: card }; if (win || place?.isConnected) paint(); else open(S); }); return; }
    S.busy = way.id; paint();
    try {
      const track = await settle(), idea = S.idea;
      const code = relay.nextCode(track);
      win?.close();
      S = fresh();
      await ctx.run(way.id, code, idea);
      paint();
    } catch (e) { S.busy = ''; paint(); toast(`Не начато: ${e.message}`, 'bad'); }
  }

  const step = (n, title, ...body) => el('section', { class: 'bn-start-step' }, el('h3', {}, el('b', {}, String(n)), title), body);

  function whoStep() {
    const list = relay.groups(), g = chosen(), older = g && unasked(relay.wayOf(g).kind);
    return step(1, 'Кто двигается',
      list.length ? el('div', { class: 'bn-people', role: 'radiogroup', 'aria-label': 'Персонаж' },
        list.map(x => { const kind = relay.wayOf(x).kind; return el('button', { type: 'button', role: 'radio', class: 'bn-person', 'aria-checked': String(!S.anew && x.track === S.track), on: { click: () => { Object.assign(S, { track: x.track, anew: false, own: null }); paint(); } } }, bodyPicture(el, kind, 40), el('span', {}, el('b', {}, x.title), el('small', {}, bodyOf(kind)?.word || 'тело не указано'))); }),
        el('button', { type: 'button', role: 'radio', class: 'bn-person is-new', 'aria-checked': String(S.anew), on: { click: () => { Object.assign(S, { anew: true, own: null }); paint(); } } }, el('span', { class: 'bn-body is-plus', style: '--size:40px' }, '+'), el('span', {}, el('b', {}, 'Новый персонаж'))))
        : el('p', { class: 'bn-muted' }, 'От тела зависит, чем делать движение: человека и зверя на четырёх лапах снимают с ролика, птицу и любое существо двигают на их собственном скелете.'),
      S.anew ? [
        bodyTiles(el, S.kind, kind => { const was = bodyOf(S.kind)?.figure, own = S.character && S.character !== `figures:${was}.glb`; Object.assign(S, { kind, character: own ? S.character : bodyOf(kind).figure ? `figures:${bodyOf(kind).figure}.glb` : '' }); paint(); }),
        S.kind ? el('label', { class: 'bn-stack' }, 'Как его зовут', el('input', { type: 'text', maxlength: 60, value: S.title, 'data-focus': 'start-name', placeholder: 'Имя, под которым он будет в списке', on: { input: ev => { S.title = ev.target.value; } } })) : null]
        : older ? [el('p', {}, 'Какое у него тело? Спрошу один раз.'), bodyTiles(el, relay.wayOf(g).kind, async kind => { await relay.setWay(g, { kind }); paint(); })] : null);
  }

  function modelStep(kind) {
    const g = chosen(), own = el('label', { class: 'bn-stack' }, 'Или свой файл', el('input', { type: 'file', accept: MODEL, on: { change: ev => { S.own = ev.target.files[0] || null; paint(); } } }), S.own ? el('small', {}, S.own.name) : null);
    if (!kind) return step(2, 'Его модель', el('p', { class: 'bn-muted' }, 'Модель из проекта, готовая фигура или свой файл.'));
    const select = S.anew ? relay.modelSelect({ names: S.title.trim() ? [S.title.trim(), env.stem(S.title)] : [], chosen: S.character, none: 'Выберите модель', on: v => { S.character = v; paint(); } }) : relay.characterSelect(g, null, paint);
    return step(2, 'Его модель', el('div', { class: 'bn-start-row' }, select, own), S.anew && S.character.startsWith('figures:') ? el('p', { class: 'bn-muted' }, 'Пока своей модели нет, движение видно на готовой фигуре. Сменить можно в любой момент.') : null);
  }

  function waysStep(kind) {
    const count = op => env.engines(op).filter(x => !x.off || x.waits), list = waysFor(kind, { film: count('video-to-motion').filter(x => readsBody(x, kind)).length, words: count('text-to-motion').filter(x => !isCreature(kind) || x.needs.includes('character')).length, camera: ctx.canRecord(), recipesOff: Object.fromEntries(MAKERS.map(x => [x.way, makerOff(env, x)])),
      atlas: (env.status()?.atlas?.books || []).reduce((n, b) => n + b.count, 0), library: (env.status()?.clip_library?.files || []).length });
    return step(3, 'Откуда взять движение',
      S.idea ? el('div', { class: 'bn-idea' }, S.idea.picture ? el('img', { src: S.idea.picture, alt: '' }) : null, el('span', {}, el('b', {}, S.idea.title), el('small', {}, S.idea.about)), press('Другое', () => { S.idea = null; paint(); }, { cls: 'is-low' })) : null,
      el('div', { class: 'bn-cards' }, list.filter(w => !(S.idea && w.id === 'atlas')).map(w => el('button', { type: 'button', class: 'bn-way', disabled: !kind || Boolean(w.off) || Boolean(S.busy), title: w.off || (kind ? null : 'Сначала выберите, кто двигается'), on: { click: () => go(w) } }, emblem(w.picture, 52), el('span', {}, el('b', {}, S.busy === w.id ? 'Готовлю…' : w.title), el('small', {}, w.off || w.about))))),
      el('div', { class: 'bn-acts' }, press('Все инструменты', () => ctx.toolbox(), { icon: 'tools', cls: 'is-low', hint: 'Каждый способ сделать и поправить движение и что из этого готово на этом компьютере' })));
  }

  function view() { guess(); const kind = kindNow(); return el('div', { class: `bn-start${kind ? ' is-known' : ''}` }, whoStep(), modelStep(kind), waysStep(kind)); }
  function paint() { if (win) win.draw(view()); else if (place?.isConnected) ctx.keep(place, () => ctx.setChildren(place, el('h2', {}, 'Новое движение'), view())); }

  function open(from = {}) {
    if (!env.pid() || !moves.state.data) return;
    win?.close();
    S = { ...fresh(), ...from };
    const mine = win = openWindow(ctx, { title: 'Новое движение', cls: 'is-start', onClose: () => { if (win === mine) win = null; } });
    paint();
  }

  return {
    open, paint,
    /** In the middle of an empty scene; null — the place is given to something else. */
    into(node) { place = node; if (node) paint(); },
    forget() { win?.close(); S = fresh(); },
  };
}
