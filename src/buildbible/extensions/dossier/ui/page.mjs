// The dossier of one thing: its stages, the model with its sides, colours and traits, everything written about it, and its kit.
import { api, besideOf, backButton, button, el, fromStudio, icon, inside, link, number, openFile, openResource, openThing, redraw, relabel, saveToThing, segmented, setChildren, slides, toast } from '/static/kit/kit.mjs';
import { film } from '/static/kit/film.mjs';
import { modelView } from '/static/kit/model.mjs';
import { stopSound, strip } from '/static/kit/wave.mjs';
import { takesDrop } from '/static/kit/work.mjs';
import { coloursOf } from './colours.mjs';
import { kitView } from './kit-view.mjs';
import { looksView } from './looks.mjs';
import { materialsView } from './materials.mjs';
import * as R from './rules.mjs';
import { stampView } from './stamp.mjs';

const HERE = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname), HEAVY = (HERE ? 100 : 8) * 1048576;  // a heavier model waits for a press
const TABS = [['text', 'Досье'], ['mats', 'Материалы'], ['looks', 'Облики'], ['kit', 'Комплект']];

export function dossierPage(app) {
  const S = { name: '', got: null, turn: 0, tab: TABS.some(t => t[0] === app.kept.tab) ? app.kept.tab : 'text', model: '', side: '', shot: '' };
  const view = modelView({ empty: 'Модели пока нет', turned: () => press(''), channelled: id => mats.channelled(id) });
  const mats = materialsView(app, view, { open: path => open(path), hand: files => hand(files, S.got), model: () => S.model });
  const family = looksView(app, view, { open: path => open(path), hand, seat, address: addressOf, again: () => read(), go: name => app.open(name, { name: S.name, title: S.got.card.name }, 'text') });

  // ---- the parts that stand still while the thing is read anew ----
  const back = backButton('', { class: 'ds-back', on: app.back }), title = el('h1', {}), under = el('p', { class: 'ds-under' }), side = el('div', { class: 'ds-head-side' });
  const stamp = stampView({ put: async (what, name) => { const card = await app.project.post('/conveyor/card', { name, field: R.STAMP, ...what }); if (name === S.name) await rest(name, card); } });
  const head = el('header', { class: 'ds-head' }, el('div', { class: 'ds-head-main' }, el('div', { class: 'ds-title' }, back, title), under, stamp.told), el('div', { class: 'ds-head-end' }, stamp.node, side));
  const stages = el('section', { class: 'k-panel ds-stages', 'aria-label': 'Этапы' });
  const lookBar = el('div', { class: 'ds-family', role: 'group', 'aria-label': 'Облики', hidden: true });
  const tabs = segmented('Что показать', TABS, S.tab, id => { S.tab = id; app.keep('tab', id); turnTab(); }), sections = el('nav', { class: 'ds-sections', 'aria-label': 'Разделы досье' }), row = slides(sections, 'Разделы');
  const which = el.dropdown({ 'aria-label': 'Какая модель', on: { change: () => { S.model = which.value; look(true); } } });
  const scene = el('div', { class: 'ds-scene' }), sides = el('div', { class: 'ds-sides', role: 'group', 'aria-label': 'Виды' }), tracks = el('div', { class: 'ds-tracks' }), about = el('div', { class: 'ds-about' });
  const looks = el('section', { class: 'k-panel ds-look', 'aria-label': 'Как выглядит' }, scene, sides, tracks, about);
  view.extra.append(which);
  const words = el('h2', {}), text = el('div', { class: 'cv ds-text' });
  const said = el('section', { class: 'k-panel ds-said', 'aria-label': 'Что известно' }, el.panelHead(words), text);
  const both = el('div', { class: 'ds-both' }, looks, said), kit = el('div', { class: 'ds-kit' });
  const turn = el('div', { class: 'ds-turn' }, tabs, row), body = el('div', { class: 'ds-body' }, stages, lookBar, turn, both, mats.node, family.node, kit), none = el('div', { class: 'ds-none' });
  const node = el('article', { class: 'ds-page' }, head, none, body);

  const card = window.BBThingCard.create({
    projectId: app.project.id, bare: true, aside: [R.STAMP], say: toast, openFile: open, openCard: name => app.open(name, { name: S.name, title: S.got.card.name }), made: async thing => { app.open(thing, { name: S.name, title: S.got.card.name }); },
    find: async q => (await api(`${app.project.base}/conveyor/cards?free=false&limit=8&q=${encodeURIComponent(q)}`)).cards.map(c => ({ ...c, id: c.thing || c.source })),
    onRead: data => { if (data && S.got && data !== S.got.card) { S.got.card = data; paintHead(); paintText(); paintAbout(); shape(); turnTab(); } },
  });
  text.append(card.fields);
  /** The card, read already, goes to its words; the page around is drawn from ``onRead``. */
  const rest = (name, data) => card.open(name, data);

  function open(path) { if (inside()) openFile(app.project.id, path); else globalThis.open(app.url(path), '_blank', 'noopener'); }
  const step = id => { if (page.leave()) openThing(app.project.id, S.got.thing.id, id); };
  /** A level or a movement has no list of parts: it is all text; a sound has no maps and no sides. */
  const tab = () => (!S.got?.kit || S.tab === 'mats' && !R.hasMaterials(S.got.kit) || S.tab === 'looks' && !S.got.sheet ? 'text' : S.tab);

  /** Files of the computer go into the card of this thing, or of the look that is shown: what each of them is, the window of the Studio shows
   *  before anything is saved. */
  function hand(files, got) {
    const { card: c, thing } = got || {};
    if (!c || !page.leave()) return;
    saveToThing(app.project.id, [], '', { files, have: [...new Set([...R.rolesHeld(got.kit), ...R.rolesHeld(got.sheet)])], ...(thing ? { thing: thing.id } : { card: { name: R.nameOf(c), title: c.name, kind: c.kind } }) });
  }
  /** Files dropped anywhere on the page: under «Облики» they belong to the look that is shown there. */
  const take = files => (tab() === 'looks' ? family.give(files) : hand(files, S.got));
  if (inside()) {
    takesDrop(node, () => true, (file, all) => take(all.map(f => ({ file: f }))));
    fromStudio({ 'bb-saved-to-thing': ({ result }) => { if (result && S.got) read(); } });
  }

  // ---- reading ----
  async function read(first = false) {
    const mine = S.turn += 1, name = S.name;
    if (first) { body.hidden = true; none.hidden = false; setChildren(none, 'Открываю досье…'); setChildren(title); setChildren(under); setChildren(side); stamp.paint('', null); paintBack(); }
    try {
      const got = await app.act('open', { name });
      if (mine !== S.turn) return;
      S.got = got;
      if (first) app.at(got.card.kind);
      none.hidden = true; body.hidden = false;
      paintHead(); paintFamily(); paintStages(); paintText(); setChildren(kit, kitView(app, got, { open, step })); pick(); mats.took(got, first); if (got.sheet) family.took(got, first); turnTab();
      await card.open(name, got.card);
      if (mine === S.turn) { S.ready = true; look(first); }
    } catch (e) {
      if (mine !== S.turn) return;
      if (!first) { toast(`Досье не прочиталось: ${e.message}`, true); return; }
      body.hidden = true; none.hidden = false;
      setChildren(none, el('p', { class: 'k-bad' }, `Досье не открылось: ${e.message}`), button('Прочитать ещё раз', { on: () => read(true) }));
    }
  }

  // ---- the head and the stages ----
  function paintBack() {
    const to = page.trail.at(-1), words = to ? to.title : (S.got && S.got.shelf) || app.shelf(app.kept.kind)?.title || 'Все';
    relabel(back, words, 'back'); back.title = to ? `Вернуться к досье: ${to.title}` : 'Вернуться к полке';
  }
  function paintFamily() {
    const list = S.got?.family || [];
    lookBar.hidden = list.length < 2;
    if (lookBar.hidden) { setChildren(lookBar); return; }
    const base = list[0];
    setChildren(lookBar, el('span', { class: 'ds-family-label' }, 'Облики:'),
      list.map(f => button(f.label || f.title, {
        class: `ds-family-pill${f.current ? ' is-now' : ''}`, title: f.title, 'aria-pressed': String(Boolean(f.current)),
        on: () => { if (!f.current && page.leave()) page.open(f.name, false, S.tab); },
      })),
      S.got?.sheet ? button('+ облик', { class: 'ds-family-add', title: 'Создать новый облик на основе этой карточки', on: () => family.create(base) }) : null);
  }
  function paintHead() {
    const { card: c, thing, kit: k } = S.got, lacks = R.lacks(k);
    paintBack();
    title.textContent = c.name;
    const resourceId = typeof c.resource_id === 'string' && /^r-[0-9a-f]{32}$/.test(c.resource_id) ? c.resource_id : '';
    const copyId = async () => {
      try {
        if (!globalThis.navigator?.clipboard?.writeText) throw new Error('Буфер обмена недоступен');
        await globalThis.navigator.clipboard.writeText(resourceId);
        toast('Номер скопирован');
      } catch (e) { toast(`Не удалось скопировать номер: ${e.message}`, true); }
    };
    setChildren(under, c.base ? el('span', {}, 'Облик вещи ', link(c.base.name, () => app.open(R.nameOf(c.base), { name: S.name, title: c.name }))) : null, lacks ? el('span', { class: k.missing.length ? null : 'is-done' }, lacks) : null,
      c.files[0] || resourceId ? el('details', { class: 'ds-for-agent' }, el('summary', {}, 'Где лежит'), c.files[0] ? el('span', {}, c.files[0]) : null,
        resourceId ? el('span', { class: 'ds-resource-id', title: 'По этому номеру карточку находит агент' }, el('small', {}, 'Номер для агента'), el('code', {}, resourceId), button('', { class: 'is-bare is-small', title: 'Скопировать номер', 'aria-label': 'Скопировать номер для агента', on: copyId }, 'copy')) : null) : null,
      typeof c.identity_warning === 'string' && c.identity_warning.trim() ? el('span', { class: 'ds-identity-warning' }, c.identity_warning) : null);
    stamp.paint(S.name, R.stampOf(c));
    setChildren(side, inside() && c.resource ? button('Инструменты', { class: 'is-go is-small', title: 'Открыть ресурс из этой карточки',
      on: () => openResource(app.project.id, c.resource) }) : null,
      inside() ? button('Добавить файлы', { title: 'С компьютера: модели, карты, виды, звуки. Их можно и перетащить на эту страницу', on: () => (tab() === 'looks' ? family.ask() : mats.ask()) }, 'plus') : null,
      thing && inside() ? button('Карточка вещи', { title: 'Страница вещи на конвейере: сдать файл, принять или вернуть шаг', on: () => step('') }) : null);
  }
  function paintStages() {
    const { card: c, thing } = S.got, heading = R.titled('Сборка', c.kind);
    if (!thing) {
      const take = button('Взять в работу', { class: 'is-go is-small', on: async () => {
        const name = S.name;
        take.disabled = true;
        try {
          const { thing: made } = await app.project.post('/conveyor/card/take', { name });
          if (S.name !== name) return;   // he has gone on to another thing meanwhile
          S.name = made; app.renamed(made); await read();
        } catch (e) { take.disabled = false; toast(e.message, true); }
      } });
      setChildren(stages, el('div', { class: 'ds-stages-head' }, el('h2', {}, heading), el('span', { class: 'ds-soft' }, 'вещь ещё не на конвейере, шаги появятся, когда вы возьмёте её в работу'), take));
      return;
    }
    const next = R.nextStep(thing.steps), done = thing.steps.filter(s => R.passed(s.state)).length;
    const progress = thing.steps.length ? el('progress', { class: 'ds-progress', value: done, max: thing.steps.length, 'aria-label': heading }) : null;
    redraw(stages, () => setChildren(stages, el('div', { class: 'ds-stages-head' }, el('h2', {}, heading), el('span', { class: 'ds-soft' }, `готово ${done} из ${thing.steps.length}`), progress,
      next && inside() ? button(next.words, { class: 'is-go is-small', on: () => step(next.id) }) : null,
      S.got.build && inside() ? button(R.titled('Собрать', c.kind), { class: 'bd-go is-small', title: 'Одна доска от картинки до файла для игры: рисунки, модель, скелет, лицо', on: () => { if (page.leave()) app.build(S.got.thing.id, { title: c.name }); } }, 'stages') : null),
    el('ol', { class: 'ds-steps' }, thing.steps.map((s, i) => {
      const [now, mood] = R.STATE[s.state] || [s.state, ''];
      return el('li', {}, el(inside() ? 'button' : 'div', { ...(inside() ? { type: 'button', on: () => step(s.id) } : {}), class: `ds-step ${mood}`, 'data-id': s.id, title: s.implied ? 'Отдельно не сдавался: следующий шаг уже сделан' : s.look || null },
        el('b', {}, `${i + 1}. ${s.title}`), el('small', {}, now), mood === 'is-done' ? icon('done', 16) : null));
    }))));
  }

  // ---- how it looks ----
  function press(id) { S.side = id; for (const b of sides.children) b.setAttribute('aria-pressed', String(b.dataset.id === id)); }
  function tiles(list) {
    sides.hidden = !list.length;
    setChildren(sides, list.map(([id, words, src, go]) => el.action({ class: 'ds-side', 'data-id': id, 'aria-pressed': 'false', on: () => { go(); press(id); } },
      src ? el('img', { src, alt: '', loading: 'lazy' }) : el('span', { class: 'ds-side-none' }), el('span', {}, words))));
  }

  /** Which of its models is shown: the one he has chosen while there is such, else the first. */
  function pick() { const models = R.modelsOf(S.got.card.media); if (!models.some(m => m.path === S.model)) S.model = models[0]?.path || ''; return models; }
  function look(anew) {
    const c = S.got.card, models = pick();
    which.hidden = models.length < 2;
    setChildren(which, models.map(m => el.option({ value: m.path, selected: m.path === S.model }, m.role === 'model' ? R.fileName(m.path) : `${R.fileName(m.path)} (${m.title})`)));
    paintAbout();
    listen();
    S.drawn = false;
    stand(anew);
  }
  /** What there is to look at takes its place on the open part of the page; under «Облики» the window shows what is chosen there. */
  function stand(anew = false) {
    const c = S.got.card, m = pick().find(x => x.path === S.model);
    if (tab() === 'looks') return;
    if (!m) { if (!S.drawn || view.url) pictures(); S.drawn = true; return; }
    scene.hidden = false; shape();
    const url = addressOf(m).url;
    if (S.shot !== url) { S.shot = ''; tiles(sidesOf(c.kind).map(([id, words]) => [id, words, '', () => view.look(id)])); }
    seat(tab() === 'mats' ? mats.stand : scene, m, null, anew);
  }
  function addressOf(m) {
    return { url: app.url(m.path, 0, m.time), ext: R.extOf(m.path), resource: besideOf(m.path, path => app.url(path)) };
  }
  /** The one window with a model stands where it is looked at and shows this one, ``other`` beside it; heavy ones wait for a press. The answer
   *  is what ``view.show`` says, once the model stands. */
  function seat(at, m, other = null, anew = false) {
    if (view.node.parentNode !== at) setChildren(at, view.node);
    const mine = S.seated = (S.seated || 0) + 1, one = addressOf(m), two = other && addressOf(other), stands = !anew && view.url === one.url, heavy = [stands ? null : m, other].filter(x => x?.size > HEAVY);
    const go = async () => {
      if (stands && view.url === one.url) { view.beside(two); return view.ready; }
      S.unshot = false;
      const shown = await view.show(one);
      if (!shown || view.url !== one.url) return null;
      if (two && mine === S.seated) view.beside(two);   // another pair, or none, may be wanted by now
      if (m.path !== S.model) return shown;
      S.unshot = S.shot !== one.url; shoot();
      shown.dressed.then(maps => { if (maps && view.url === one.url) mats.came(); });
      return shown;
    };
    if (!heavy.length) return go();
    return new Promise(stood => { view.clear(button(`Показать ${two ? 'модели' : 'модель'}, ${number(heavy.reduce((n, x) => n + x.size, 0) / 1048576, 0)} МБ`, { on: () => stood(go()) })); });
  }
  const sidesOf = kind => [['front', 'Фас'], ['side', 'Профиль'], ['back', kind === 'character' ? 'Спина' : 'Сзади'], kind === 'character' ? ['head', 'Крупный план'] : ['top', 'Сверху']];

  /** The sides are photographed from the model itself, once it stands on the screen. */
  function shoot() {
    if (!S.unshot || !scene.clientHeight) return;
    const url = view.url;
    setTimeout(() => {
      if (!S.unshot || view.url !== url || view.node.parentNode !== scene) return;
      const list = sidesOf(S.got.card.kind), made = view.shots(list.map(s => s[0]));
      if (!made.length) return;
      S.unshot = false; S.shot = url;
      tiles(list.map(([id, words], i) => [id, words, made[i], () => view.look(id)]));
      if (S.side) press(S.side);
    }, 60);
  }

  /** Without a model the thing is shown by its pictures, without a picture by its film. */
  function pictures() {
    const { card: c, kit: k } = S.got, face = R.faceOf(c), clip = face ? null : c.media.find(m => m.kind === 'video'), big = el('img', { alt: c.name }), whole = el.action({ class: 'ds-picture', title: 'Открыть картинку целиком' }, big);
    view.clear();
    scene.hidden = !face && !clip;
    const show = path => { big.src = app.url(path, 1024); whole.onclick = () => open(path); };
    if (face) show(face);
    setChildren(scene, face ? whole : clip ? film(app.url(clip.path), { label: R.fileName(clip.path) }) : null, face && k?.parts.some(p => p.id === 'mesh') ? el('span', { class: 'k-tag ds-nomodel' }, 'Модели пока нет') : null);
    const given = ['concept', 'front', 'side', 'back', 'top'].map(id => k?.parts.find(p => p.id === id)).filter(p => p?.files.length).slice(0, 4);
    tiles(given.length < 2 ? [] : given.map(p => [p.id, p.title.replace(/^Вид /, '').replace(/^./, x => x.toUpperCase()), app.url(p.files[0].path, 256), () => show(p.files[0].path)]));
    shape();
  }

  /** Its recordings, to be heard on the spot; a heavy one is not read whole for the sake of its wave. */
  function listen() {
    const sounds = S.got.card.media.filter(m => m.kind === 'audio');
    stopSound();
    tracks.hidden = !sounds.length;
    setChildren(tracks, sounds.slice(0, 6).map(m => { const name = R.fileName(m.path); return el('div', { class: 'ds-track' }, el('span', {}, name), m.size > HEAVY ? film(app.url(m.path), { label: name, sound: true }) : strip(app.url(m.path), name)); }),
      sounds.length > 6 ? el('p', { class: 'ds-soft' }, `Ещё ${sounds.length - 6} в комплекте`) : null);
  }

  /** A thing with nothing to look at or listen to is read across the whole page. */
  function shape() { looks.hidden = scene.hidden && tracks.hidden && about.hidden; both.classList.toggle('is-alone', looks.hidden); }

  function paintAbout() {
    const c = S.got.card, traits = R.traitsOf(c), facts = R.factsOf(c), colours = el('div', { class: 'ds-colours' }), first = el('div', { hidden: true }, el('h3', {}, 'Палитра'), colours);
    setChildren(about, first, traits.length ? el('div', { class: 'ds-traits' }, el('h3', {}, 'Черты'), el('ul', {}, traits.map(t => el('li', {}, t)))) : null,
      facts.length ? el('div', {}, el('h3', {}, 'Коротко'), el('dl', {}, facts.map(([k, v]) => [el('dt', {}, k), el('dd', {}, v)]))) : null);
    about.hidden = !traits.length && !facts.length;
    const from = S.got.kit?.parts.find(p => p.id === 'front')?.files.find(f => f.kind === 'image')?.path || R.faceOf(c);
    if (from) coloursOf(app.url(from, 320)).then(found => {
      if (!found.length) return;
      setChildren(colours, found.map(rgb => el.action({ class: 'ds-colour', style: `--c:${R.hex(rgb)}`, title: `${R.hex(rgb)}, нажмите, чтобы скопировать`, 'aria-label': `Цвет ${R.hex(rgb)}, скопировать`,
        on: () => navigator.clipboard.writeText(R.hex(rgb)).then(() => toast(`Скопировано: ${R.hex(rgb)}`), () => toast('Браузер не дал скопировать', true)) })));
      first.hidden = false; about.hidden = false; shape();
    });
  }

  // ---- the text ----
  function paintText() {
    const c = S.got.card;
    words.textContent = R.titled('Досье', c.kind);
    const list = R.sectionsOf(c);
    setChildren(sections, list.map((s, i) => el.action({ class: 'ds-section', 'data-id': `${s.group}/${s.section}`, 'aria-current': String(i === 0), on: () => goTo(s) }, s.title)));
  }
  const place = id => { const cut = id.indexOf('/'), group = text.querySelector(`[data-group="${CSS.escape(id.slice(0, cut))}"]`), name = id.slice(cut + 1); return group && (name ? group.querySelector(`[data-section="${CSS.escape(name)}"]`) : group); };
  function goTo(s) {
    const at = place(`${s.group}/${s.section}`), group = at?.closest('details');
    if (!at) return;
    group.open = true;
    S.led = Date.now();
    at.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    mark(`${s.group}/${s.section}`);
  }
  function mark(id) {
    for (const b of sections.children) {
      const now = b.dataset.id === id;
      if (now && b.getAttribute('aria-current') !== 'true') row.reveal(b);   // the row goes along with what is read
      b.setAttribute('aria-current', String(now));
    }
  }
  // the heading he is reading under stands out in the row, unless he has just pressed one himself
  addEventListener('scroll', () => {
    if (!node.isConnected || tab() !== 'text' || Date.now() - (S.led || 0) < 900) return;
    // the last headings never come up to the top: at the very end of the page it is the last one that is read
    const end = scrollY > 0 && scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
    let now = '';
    for (const b of sections.children) { const at = place(b.dataset.id); if (at && at.getBoundingClientRect().top < (end ? innerHeight : 130)) now = b.dataset.id; }
    mark(now || sections.firstChild?.dataset.id);
  }, { passive: true });

  function turnTab() {
    const parts = S.got?.kit, now = tab(), words = now === 'text';
    both.hidden = !words; mats.node.hidden = now !== 'mats'; family.node.hidden = now !== 'looks'; kit.hidden = now !== 'kit'; row.hidden = !words || sections.childElementCount < 2; tabs.hidden = !parts; turn.hidden = tabs.hidden && row.hidden;
    const b = tabs.querySelector('[data-id="kit"]');
    setChildren(b, 'Комплект', parts && parts.total ? el('small', {}, ` ${parts.done} из ${parts.total}`) : null);
    tabs.querySelector('[data-id="mats"]').hidden = !R.hasMaterials(parts);
    const l = tabs.querySelector('[data-id="looks"]'), many = S.got?.card.base ? 0 : S.got?.card.looks.length;
    l.hidden = !S.got?.sheet;
    setChildren(l, 'Облики', many ? el('small', {}, ` ${many + 1}`) : null);
    tabs.set(now);
    if (now !== 'mats') mats.leave();
    if (now === 'looks') family.enter(); else { family.leave(); if (S.ready) stand(); }
    if (now === 'mats') mats.enter();
    if (words) shoot(); else stopSound();
  }

  const page = {
    node, trail: [],
    open(name, kept = false, at = '') {
      Object.assign(S, { name, got: null, model: '', side: '', shot: '', unshot: false, ready: false });
      if (at) { S.tab = at; app.keep('tab', at); }
      app.keep('name', name); view.clear();
      return read(true).then(() => { if (kept && !S.got && page.trail.length === 0) app.keep('name', ''); });
    },
    read: () => read(false), take,
    /** Another page stands in this one's place: the window with a model lets go of the memory of the video card. */
    pause() { S.turn += 1; S.ready = false; family.leave(); view.clear(); stopSound(); },
    /** What is typed in a field and not saved is not thrown away without a word. */
    leave: () => !S.got || !(card.editing || stamp.writing) || confirm('Написанное не сохранено. Уйти без него?'),
    clear() { S.turn += 1; S.got = null; S.name = ''; S.ready = false; family.leave(); view.clear(); stopSound(); setChildren(scene); card.close(); },
  };
  return page;
}
