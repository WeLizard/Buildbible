// «Генератор карт»: a place by rules, in nine plans at once. What the person likes is locked, whole or in parts; the rest is made anew round it.
// The chosen one becomes a map of the project and opens in the editor like any other.
import { button, count, el, icon, slider, toast, windowOf } from '/static/kit/kit.mjs';
import { pictureOf } from './gen-draw.mjs';
import { choice, facts, tick } from './parts.mjs';

const AT_ONCE = 2, KEEP_AFTER = 500, STEPS_BACK = 5;
const BY_DRAWING = 'Нарисуй карту: высоты цветом, воду, дороги, лес и дома. Или загрузи снимок. Программа построит по ней девять вариантов.';
const seedOf = () => Math.floor(Math.random() * 2 ** 31);

export function gen(app) {
  const kept = app.kept.gen || {}, pictures = new Map(), back = new Map(), chosen = {}, halted = new Set();
  let kinds = [], settings = [], kind = kept.kind || '', rules = kept.rules || {}, text = kept.text || {}, drawing = kept.drawing || '', told = {}, cards = [], sha = '', asked = null, wrong = '', turn = 0, making = null, reading = null, saving = 0, big = null, starting = null, drawings = [];

  const of = () => kinds.find(k => k.id === kind), mine = () => cards.filter(c => c.kind === kind), nameOf = c => `Вариант ${c.n} · ${c.title}`;
  const open = c => of().parts.filter(([id]) => !c.locks[id]).map(([id]) => id), whole = c => c.pinned && !open(c).length, stale = () => mine().filter(c => !whole(c));
  const remember = () => app.keep('gen', { kind, rules, text, drawing });
  const usual = k => ({ ...Object.fromEntries(k.numbers.map(n => [n.id, n.value])), needs: [...k.usual], setting: settings[0]?.[0] });
  const mineRules = () => (rules[kind] ||= usual(of()));

  // ---- the drawing a place is made by ----
  const pages = () => app.modes.get('sketch'), drawn = () => drawings.find(r => r.id === drawing);
  const byOld = c => (!of().drawing || !c.drawing ? '' : c.drawing.id !== drawing ? 'По другому рисунку' : drawn() && c.drawing.sha !== drawn().drawn ? 'Рисунок с тех пор изменён' : '');
  async function look() {
    try { await pages().saved; drawings = await pages().load(); } catch (e) { toast(e.message, true); }
    if (!drawn()) drawing = drawings[0]?.id || '';
    app.show();
  }

  // ---- what lies in the project ----
  function start() { return starting = begin(); }
  async function begin() {
    asked = app.project.id; wrong = '';
    try {
      const [what, was] = await Promise.all([app.act('make_kinds'), app.act('make_kept')]);
      ({ kinds, settings } = what); cards = was.cards; sha = was.sha256;
      if (!of()) kind = kinds[0].id;
      await look();
      for (const k of kinds) { rules[k.id] = { ...usual(k), ...rules[k.id] }; chosen[k.id] = cards.find(c => c.kind === k.id && c.chosen)?.id || ''; }
    } catch (e) { wrong = e.message; asked = null; }
    app.show(); fill();
  }
  let writing = Promise.resolve();
  function store() {
    clearTimeout(saving);
    saving = setTimeout(() => { writing = writing.then(write); }, KEEP_AFTER);      // one after another: each names what the one before it has left
  }
  async function write() {
    try { sha = (await app.act('make_keep', { cards: cards.map(c => ({ ...c, chosen: chosen[c.kind] === c.id })), base: sha })).sha256; } catch (e) {
      toast(e.status === 409 ? 'Варианты изменили в другом окне: показываю их.' : e.message, true);
      if (e.status === 409) { pictures.clear(); await start(); }
    }
  }

  // ---- making ----
  /** The words of the person as rules: what was understood stands under them and in the controls. */
  function read() {
    const words = (text[kind] || '').trim(), k = kind;
    if (told[k]?.of === words) return reading;
    told[k] = { of: words, told: [] };
    if (!words) { app.show(); return null; }
    reading = app.act('make_words', { kind: k, text: words }).then(got => { told[k] = { of: words, told: got.told }; Object.assign(rules[k], got.rules); remember(); }, e => toast(e.message, true)).finally(() => { reading = null; app.show(); });
    return reading;
  }
  /** Every card has a layout of its own; one that is locked as a whole is left alone, of one locked in parts the locked parts stay. */
  async function make({ missing = false } = {}) {
    if (!missing) halted.delete(kind);
    await read(); if (of().drawing) await look();
    if (of().drawing && !drawn()) return;
    const k = of(), here = mine(), mark = turn += 1;
    const jobs = k.layouts.map(([layout], i) => ({ n: i + 1, layout, was: here.find(c => c.n === i + 1) })).filter(j => !(j.was && (missing || whole(j.was))))
      .map(j => (j.was?.pinned ? { ...j, hold: k.parts.map(([id]) => id).filter(id => j.was.locks[id]) } : j));
    if (!jobs.length) return;
    if (here.length && !missing) { const steps = back.get(kind) || []; back.set(kind, [...steps, here.map(c => ({ ...c, locks: { ...c.locks } }))].slice(-STEPS_BACK)); }
    making = { kind, missing, all: jobs.length, done: 0, at: new Set(jobs.map(j => j.n)) }; app.show();
    const about = { kind, rules: { ...mineRules() }, ...(k.drawing ? { drawing } : {}) };
    const one = async () => {
      for (let j = jobs.shift(); j && mark === turn; j = jobs.shift()) {
        try {
          const got = await app.act('make', { ...about, layout: j.layout, seed: seedOf(), ...(j.hold ? { plan: j.was.plan, hold: j.hold } : {}) });
          if (mark !== turn) return;
          const card = { ...got, n: j.n, id: j.was?.id || `${about.kind}-${j.n}`, pinned: Boolean(j.was?.pinned), locks: j.was?.pinned ? j.was.locks : {} };
          cards = [...cards.filter(c => !(c.kind === about.kind && c.n === j.n)), card].sort((a, b) => a.n - b.n);
          making.done += 1; making.at.delete(j.n); app.show();
        } catch (e) { if (mark === turn) { halt(); toast(e.message, true); } return; }
      }
    };
    await Promise.all(Array.from({ length: AT_ONCE }, one));
    if (mark === turn) { making = null; store(); app.show(); fill(); }
  }
  /** Places are seen at once, without a button: what is missing of the kind in view is made by itself. Not after the person has stopped it, and not after a failure. */
  function fill() {
    if (app.mode !== mode || !kinds.length || halted.has(kind) || of().drawing && !drawn() || mine().length === of().layouts.length) return;
    if (making && !(making.missing && making.kind !== kind)) return;      // what was asked for by hand is finished first
    if (making) stop();
    make({ missing: true });
  }
  function stop() { turn += 1; making = null; store(); app.show(); }
  function halt() { halted.add(making?.kind || kind); stop(); }
  function before() {
    const steps = back.get(kind), was = steps?.pop();
    if (!was) return;
    stop(); cards = [...cards.filter(c => c.kind !== kind), ...was]; store(); app.show();
  }

  // ---- the choice ----
  function pin(c, on = !c.pinned) { c.pinned = on; c.locks = on ? Object.fromEntries(of().parts.map(([id]) => [id, true])) : {}; store(); app.show(); }
  /** A part is locked together with what it stands on, and set free together with what stands on it. */
  function lock(c, id) {
    const on = !c.locks[id], needs = of().with; c.locks = { ...c.locks, [id]: on };
    for (const [part] of of().parts) if (on ? needs[id]?.includes(part) : needs[part]?.includes(id)) c.locks[part] = on;
    if (!Object.values(c.locks).some(Boolean)) c.pinned = false; store(); app.show();
  }
  function pick(c) { chosen[kind] = chosen[kind] === c.id ? '' : c.id; store(); app.show(); }

  async function apply() {
    const c = cards.find(x => x.id === chosen[kind]);
    if (!c || !await app.mayLeave()) return;
    let n = 1; while (app.maps.some(m => app.mapName(m) === `${of().title} ${n}`)) n += 1;
    const field = el('input', { class: 'k-input', type: 'text', maxlength: 60, value: `${of().title} ${n}`, 'aria-label': 'Имя карты' }), said = el('p', { class: 'k-bad', role: 'alert', hidden: true });
    let rooms = true;
    const go = button('Создать карту', { class: 'is-yes', on: async () => {
      if (!field.value.trim()) { field.focus(); return; }
      go.disabled = true; said.hidden = true;
      try { const got = await app.act('make_apply', { variant: { kind: c.kind, layout: c.layout, seed: c.seed, rules: c.rules, plan: c.plan }, title: field.value, inside: rooms }); box.close(); const opens = of().opens; app.go(opens); await app.loadMaps(got.map); } catch (e) { said.textContent = e.message; said.hidden = false; go.disabled = false; }
    } }, 'plus');
    field.addEventListener('keydown', ev => { if (ev.key === 'Enter') go.click(); });
    const box = windowOf('Новая карта проекта', [el('p', { class: 'k-note' }, `${nameOf(c)} станет отдельной картой. Прежние карты не изменятся.`), el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Имя карты'), field), of().inside ? tick(of().inside, rooms, on => { rooms = on; }) : null, said, el('div', { class: 'k-ends' }, button('Отмена', { on: () => box.close() }), go)], { class: 'wp-new' });
    field.select();
  }

  // ---- the page ----
  const picture = c => { const has = pictures.get(c.id); if (has?.plan === c.plan) return has.node; const node = pictureOf(c, 340); pictures.set(c.id, { plan: c.plan, node }); return node; };
  const locksOf = c => el('div', { class: 'wp-locks' }, of().parts.map(([id, words]) => el.action({ class: 'wp-lock', 'aria-pressed': String(Boolean(c.locks[id])), title: c.locks[id] ? 'Закреплено: останется как есть. Нажми, чтобы сделать заново' : 'Будет сделано заново. Нажми, чтобы закрепить', on: () => lock(c, id) }, icon(c.locks[id] ? 'lock' : 'unlock', 14), words)));
  const pinButton = c => button(c.pinned ? 'Закреплено' : 'Закрепить', { class: `is-small wp-pin${c.pinned ? ' wp-gold' : ''}`, 'aria-pressed': String(c.pinned), title: c.pinned ? 'Снять закрепление' : 'Оставить этот вариант, когда остальные делаются заново', on: () => pin(c) }, c.pinned ? 'lock' : 'unlock');
  const pickButton = c => { const on = chosen[kind] === c.id; return button(on ? 'Выбран для проекта' : 'Выбрать для проекта', { class: `is-small wp-pick${on ? ' is-yes' : ''}`, 'aria-pressed': String(on), on: () => pick(c) }, on ? 'done' : ''); };
  const trouble = c => (c.lost.length ? el('p', { class: 'wp-lost' }, icon('warn', 15), `Не дойти: ${count(c.lost.length, 'место', 'места', 'мест')}`) : null);

  function card(n) {
    const c = mine().find(x => x.n === n), busy = making?.kind === kind && making.at.has(n);
    if (!c) return el('li', { class: `wp-card is-none${busy ? ' is-busy' : ''}` }, el('div', { class: 'wp-card-head' }, el('h3', {}, el('small', {}, `Вариант ${n}`), of().layouts[n - 1][1])), el('div', { class: 'wp-card-pic' }, busy ? el('span', { class: 'wp-note' }, 'Делаю…') : icon(of().sign, 34)));
    return el('li', { class: `wp-card${c.pinned ? ' is-pinned' : ''}${chosen[kind] === c.id ? ' is-chosen' : ''}${busy ? ' is-busy' : ''}`, role: 'group', 'aria-label': nameOf(c) },
      el('div', { class: 'wp-card-head' }, el('h3', {}, el('small', {}, `Вариант ${c.n}`), c.title), pinButton(c)), c.pinned ? locksOf(c) : null,
      el.action({ class: 'wp-card-pic', 'aria-label': `Крупно: ${nameOf(c)}`, title: 'Показать крупно', disabled: busy, on: () => show(c) }, picture(c)),
      el('div', { class: 'wp-card-foot' }, trouble(c) || el('span', { class: 'wp-note' }, byOld(c) || `${c.facts[0][0]}: ${c.facts[0][1]}`), pickButton(c)));
  }
  function show(c) {
    const side = el('div', { class: 'wp-big-side' }), paint = () => {
      const now = cards.find(x => x.id === c.id); if (!now) return;
      side.replaceChildren(...[facts(now.facts), now.lost.length ? trouble(now) : el('p', { class: 'wp-ok' }, icon('done', 15), ' Дойти можно до всего'), ...now.said.map(w => el('p', { class: 'wp-about' }, w)), now.pinned ? el('p', { class: 'wp-about' }, 'Открытый замок: эта часть будет сделана заново.') : null, now.pinned ? locksOf(now) : null, el('div', { class: 'wp-does' }, pinButton(now), pickButton(now))].filter(Boolean));
    };
    big = { paint }; paint();
    windowOf(nameOf(c), el('div', { class: 'wp-big' }, el('div', { class: 'wp-big-pic' }, pictureOf(c, 900)), side), { class: 'wp-big-box', shut: () => { big = null; } });
  }

  function controls() {
    const k = of(), r = mineRules(), set = (id, v) => { r[id] = v; remember(); };
    const words = el('textarea', { class: 'k-input wp-words', maxlength: 600, 'aria-label': 'Описание', placeholder: k.example, value: text[kind] || '', on: { input: () => { text[kind] = words.value; remember(); }, change: read } });
    const understood = told[kind]?.of ? (told[kind].told.length ? `Понято: ${told[kind].told.join(', ')}.` : 'Из описания ничего не понято: выбери всё нужное выше.') : '';
    return el('aside', { class: 'k-panel wp-gen-left', 'aria-label': 'Правила места' },
      el('h2', {}, 'Тип локации'), el('div', { class: 'wp-kinds', role: 'group', 'aria-label': 'Тип локации' }, kinds.map(x => el.action({ class: 'wp-kind-of', 'aria-pressed': String(x.id === kind), on: () => { kind = x.id; remember(); app.show(); fill(); } }, icon(x.sign, 19), x.title))),
      k.drawing ? el('div', { class: 'wp-by' }, el('h2', {}, 'Рисунок'), drawings.length ? el('div', { class: 'wp-by-row' }, choice('Рисунок', drawings.map(d => [d.id, d.title]), drawing, v => { drawing = v; remember(); app.show(); fill(); }), button('Открыть', { class: 'is-small', title: 'Открыть рисунок и поправить', on: () => { app.go('sketch'); pages().open(drawing); } }, 'pencil')) : el('p', { class: 'wp-about' }, 'Рисунков пока нет.')) : null,
      el('h2', {}, 'Параметры генерации'), k.numbers.map(n => slider(n.title, { ...n, value: r[n.id], say: v => `${v}${n.unit === '%' ? '' : '\u00a0'}${n.unit}`.trim(), change: v => set(n.id, v) })),
      el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Обстановка'), choice('Обстановка', settings, r.setting, v => set('setting', v))),
      el('fieldset', { class: 'wp-needs' }, el('legend', { class: 'k-label' }, 'Обязательные элементы'), k.needs.map(([id, title]) => tick(title, r.needs.includes(id), on => set('needs', on ? [...r.needs, id] : r.needs.filter(x => x !== id))))),
      el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Описание'), words), understood ? el('p', { class: 'wp-about', role: 'status' }, understood) : null,
      el('div', { class: 'wp-gen-go' }, making?.kind === kind ? button('Остановить', { on: halt }, 'pause') : button('Предложить варианты', { class: 'is-go', disabled: Boolean(making) || (mine().length === k.layouts.length && !stale().length) || k.drawing && !drawn(), on: make }, 'spark')));
  }
  function foot() {
    const here = mine(), pinned = here.filter(c => c.pinned), rest = stale().length, steps = back.get(kind)?.length;
    if (!here.length) return null;
    const words = making?.kind === kind ? `Готово ${making.done} из ${making.all}` : pinned.length ? `${count(pinned.length, 'вариант закреплён', 'варианта закреплено', 'вариантов закреплено')}: ${pinned.map(c => c.n).join(', ')}` : 'Ничего не закреплено';
    return el('div', { class: `wp-gen-foot is-short${making?.kind === kind ? ' is-making' : ''}` }, el('span', { class: 'wp-pinned', role: 'status' }, icon(pinned.length ? 'lock' : 'unlock', 16), words),
      steps ? button('Вернуть прежние', { class: 'wp-before', disabled: Boolean(making), title: 'Варианты до последней генерации', on: before }, 'undo') : null,
      button(rest ? [el('i', {}, 'Перегенерировать остальные '), el('b', { class: 'wp-narrow' }, 'Другие '), rest] : 'Закреплено всё', { class: 'wp-gold', title: rest ? 'Сделать новые варианты вместо незакреплённых' : '', disabled: Boolean(making) || !rest || of().drawing && !drawn(), on: make }, 'refresh'),
      button(['Применить', el('i', {}, ' выбранный в проект')], { class: 'is-yes', disabled: Boolean(making) || !chosen[kind], title: chosen[kind] ? '' : 'Сначала выбери вариант', on: apply }, 'done'));
  }

  const mode = {
    id: 'gen', title: 'Генератор карт', alone: true, quiet: true, rail: [], tool: '', step: 1, paint: () => {}, head: () => null, strip: () => [], left: () => [], right: () => [],
    in() { if (asked !== app.project.id) start(); else look().then(fill); },
    fit() {},
    /** Places by a drawing the person has just made. */
    async byDrawing(id) {
      kind = 'drawn'; drawing = id; remember(); halted.add(kind); app.go('gen'); await starting;      // made below, all nine anew
      if (making) stop();
      drawing = id; await make();
    },
    page(host) {
      const setPage = rows => host.replaceChildren(...rows);
      big?.paint();
      if (!kinds.length) { setPage(wrong ? [el('p', { class: 'k-bad' }, wrong), button('Прочитать ещё раз', { on: start }, 'refresh')] : [el('p', { class: 'wp-note' }, 'Открываю генератор…')]); return; }
      const bare = of().drawing && !drawings.length && !mine().length;
      const size = mine()[0]?.size ? `, ${mine()[0].size.replaceAll(' ', '\u00a0')}` : '';
      setPage([el('div', { class: 'wp-gen' }, controls(), el('section', { class: 'k-panel wp-gen-right', 'aria-label': 'Варианты' },
        el('header', { class: 'wp-head' }, el('h2', {}, bare ? 'Место по рисунку' : `${count(of().layouts.length, 'вариант', 'варианта', 'вариантов')} планировки (${of().title}${size})`), el('p', { class: 'wp-note' }, bare ? 'Здесь появятся девять мест, построенных по твоему рисунку.' : making?.kind === kind ? 'Делаю варианты по правилам слева…' : mine().length ? 'Закрепи понравившийся вариант целиком или по частям, остальное сделай заново.' : 'Задай правила слева и нажми «Предложить варианты».')),
        bare ? el('div', { class: 'wp-gen-bare' }, icon(of().sign, 44), el('h3', {}, 'Сначала нужен рисунок карты'), el('p', {}, BY_DRAWING), button('Нарисовать карту', { class: 'is-go', on: () => app.go('sketch') }, 'brush')) : el('ul', { class: 'wp-cards' }, of().layouts.map((_, i) => card(i + 1))), foot()))]);
    },
    get kind() { return kind; }, get cards() { return cards; }, get making() { return making; }, get rules() { return rules[kind]; }, make, chosenOf: () => chosen[kind],
  };
  return mode;
}
