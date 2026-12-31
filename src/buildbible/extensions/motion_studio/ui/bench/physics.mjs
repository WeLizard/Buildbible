// «Физика»: what of the figure moves by itself and what it hits. Chains and capsules belong to the character and
// serve all its clips; small movements (a blink, a breath) belong to the clip. Nothing has to be set up by hand to
// begin: turning a tail on puts capsules along the body and picks numbers from its length and thickness.
import { CHAIN, LIMITS, RATE, Rope, TEMPERS, livelyParts, newPhysics, physicsOn, swingAt, usualAngle, usualChain, wornCloth } from './springs.mjs';
import { AUTOS, autosFor, usualAuto } from './autos.mjs';
import { FITS, GROUPS, refit, thicken } from './bodyfit.mjs';
import { forEngine, putSprings } from './physout.mjs';
import { CLOTH_CODE, CLOTH_FILE, UNITY_CODE, UNITY_FILE } from './unity.mjs';
import { newId } from './doc.mjs';
import { frozenParts, livelyDoc } from './take.mjs';

const cm = v => Math.round(v * 1000) / 10;

export function mountPhysics(ctx) {
  const { env, el, press, section, toast, bench: B, three: THREE, stage, changed, relive, repaint, duration } = ctx;
  const P = { pick: null, shown: null, live: null, knob: new THREE.Object3D(), end: 'all', rope: null };
  const open = () => B.ws === 'edit' && B.side.edit === 'physics' && B.cardOpen() && Boolean(B.perf);
  const doc = () => B.doc.physics;
  /** The clothes of this clip are counted as cloth and shown so: no spring moves them. */
  const wears = part => wornCloth(B.doc).has(part);

  // ---- settings of the character ---------------------------------------------------------------------------
  const storeKey = () => `bb-physics:${env.pid()}:${B.file?.key}`;
  const stem = () => (B.file?.name || 'character').replace(/\.[^.]+$/, '');
  /** What this character's chains were last left at: in this browser, or in the project's saved file. */
  function own() {
    try { const kept = JSON.parse(localStorage.getItem(storeKey()) || 'null'); if (kept) return kept; } catch (e) { /* no storage */ }
    return null;
  }
  async function ownFromProject() {
    const file = env.files().assets.find(a => a.file.split('/').pop().toLowerCase() === `${env.stem(stem())}.physics.json`.toLowerCase());
    if (!file || B.doc.physics) return;
    const mine = B.file;
    try {
      const kept = (await (await fetch(env.fileUrl('companion', file.file))).json()).bench;
      if (kept && B.file === mine && !B.doc.physics) { B.doc.physics = kept; B.history.reset(B.doc); ctx.settle({ physics: kept }); remember(); changed(false); }
    } catch (e) { /* a file of another kind */ }
  }
  function remember() { try { if (doc()) localStorage.setItem(storeKey(), JSON.stringify(doc())); else localStorage.removeItem(storeKey()); } catch (e) { /* no storage */ } }

  function ready() {
    if (!B.doc.physics) B.doc.physics = newPhysics();
    if (!B.doc.physics.colliders) refit(THREE, B.perf, B.doc.physics);
    return B.doc.physics;
  }
  function done() { remember(); P.rope = null; changed(); }

  function toggle(part) {
    const set = ready();
    const chain = set.chains[part.id];
    set.chains[part.id] = chain ? { ...chain, on: chain.on === false } : usualChain(B.perf, part);
    P.pick = { chain: part.id };
    done();
  }

  /** Everything that stands frozen begins to move: it lags behind the body, the tail and the ears stir a little as well. */
  function revive() {
    const set = ready(), can = autosFor(B.perf);
    for (const part of frozenParts(B)) {
      set.chains[part.id] = usualChain(B.perf, part);
      for (const a of can.filter(x => x.part === part.id && ['tail', 'ears'].includes(x.part))) (B.doc.autos = B.doc.autos || {})[a.id] = usualAuto(a.kind);
    }
    done(); repaint();
  }

  /** Said where a movement lies on the figure and its tail or hair stands still in it. */
  function frozenBox() {
    const list = B.perf && !B.watch ? frozenParts(B) : [];
    if (!list.length) return null;
    return section('', el('p', {}, `Без движения: ${list.map(p => p.title.toLowerCase()).join(', ')}.`),
      press('Оживить', revive, { hint: 'Начнут отставать от тела и покачиваться. Настройка останется за персонажем: следующие движения оживут сразу. Подправить — в «Физике»' }));
  }

  // ---- the left panel ----------------------------------------------------------------------------------------
  const rowOf = (title, on, chosen, pick, flip, sub) => el('div', { class: `bn-layer is-row${chosen ? ' is-now' : ''}` },
    el('button', { type: 'button', class: 'bn-layer-name', on: { click: pick } }, title, sub ? el('small', {}, ` ${sub}`) : null),
    flip ? press(on ? 'Вкл' : 'Выкл', flip, { active: on }) : null);

  function left() {
    if (!B.perf) return el('p', { class: 'bn-muted' }, 'Сначала откройте персонажа в «Файлах».');
    const set = doc(), parts = livelyParts(B.perf.rig), own = Object.entries(set?.chains || {}).filter(([id]) => !parts.some(p => p.id === id));
    const picked = k => id => P.pick?.[k] === id;
    const solidRow = c => rowOf(c.name, c.on !== false, picked('collider')(c.id), () => choose({ collider: c.id }), () => { c.on = c.on === false; done(); }, SHAPES[c.shape].toLowerCase());
    const chainRow = (id, title, flip) => { const c = set?.chains[id], n = c && c.on !== false ? ropeNow()?.joints.filter(j => j.chain === id).length || 0 : 0; return rowOf(title, Boolean(c && c.on !== false), picked('chain')(id), () => choose({ chain: id }), flip, wears(id) ? 'ткань' : n ? `суставов: ${n}` : ''); };
    return el('div', { class: 'bn-physics' },
      el('h3', {}, 'Качается само'),
      parts.length || own.length ? null : el('p', { class: 'bn-muted' }, 'Хвоста, ушей, волос и одежды с костями у этого персонажа нет. Любую кость можно сделать упругой: выберите её в сцене.'),
      ...parts.map(p => chainRow(p.id, p.title, () => toggle(p))),
      ...own.map(([id, c]) => chainRow(id, c.title, () => { c.on = c.on === false; done(); })),
      press('Цепочка от выбранной кости', addChain, { disabled: B.sel < 0, hint: B.sel < 0 ? 'Сначала выберите кость в сцене' : `Кость ${B.perf.names[B.sel]} и всё, что на ней` }),
      el('h3', {}, 'О что ударяется'),
      ...(set?.colliders ? bodyRows(set) : [el('p', { class: 'bn-muted' }, 'Капсулы по форме тела встанут сами, когда включите первую цепочку.')]),
      ...(set?.colliders || []).filter(c => !c.auto).map(solidRow),
      el('div', { class: 'bn-acts' }, press('Добавить свою', addCollider, { hint: 'Шар на выбранной кости' })),
      el('h3', {}, 'Живёт само'),
      ...autosFor(B.perf).map(a => { const s = B.doc.autos?.[a.id]; return rowOf(a.title, Boolean(s && s.on !== false), picked('auto')(a.id), () => choose({ auto: a.id }), () => flipAuto(a), ''); }),
      el('h3', {}, 'Куда уходит'),
      el('div', { class: 'bn-switch is-small' }, [['clip', 'Запечь в клип'], ['engine', 'Считает игра']].map(([id, t]) => el('button', { type: 'button', 'aria-pressed': String((set?.out || 'clip') === id), disabled: !physicsOn(set), on: { click: () => { set.out = id; done(); } } }, t))),
      el('p', { class: 'bn-muted' }, (set?.out || 'clip') === 'clip' ? 'Качание войдёт в файл клипа. Работает в любой игре, но не отвечает на то, что в ней случится.' : 'Клип уйдёт без качания: его посчитает игра по этим же настройкам и ответит на бег, прыжки и удары.'),
      el('div', { class: 'bn-acts' }, press('Сохранить физику', save, { disabled: !physicsOn(set), cls: 'is-main', hint: 'Файл настроек персонажа в рабочих файлах проекта: его прочитают станок, агент и компонент Unity' }),
        press('Скачать для Unity', () => forUnity(), { disabled: !physicsOn(set), hint: `Настройки и компонент ${UNITY_FILE}` }),
        press('Для ткани Unity', () => forUnity(true), { disabled: !set?.colliders, hint: `То же и ${CLOTH_FILE}: ладони, таз и ноги мнут готовую ткань Unity (Cloth)` }),
        press('Скачать GLB с физикой', forStandard, { disabled: !physicsOn(set) || !/\.glb$/i.test(B.file.path), hint: /\.glb$/i.test(B.file.path) ? 'Открытый стандарт VRMC_springBone: его читают three-vrm и программы, которые понимают VRM' : 'Только для персонажа в формате GLB' })));
  }

  // ---- capsules along the body -------------------------------------------------------------------------------
  const inGroup = (set, id) => (set?.colliders || []).filter(c => c.auto && (id === 'all' || c.group === id));
  const flipGroup = id => { const mine = inGroup(doc(), id), on = mine.some(c => c.on !== false); mine.forEach(c => { c.on = !on; }); done(); };
  function bodyRows(set) {
    const row = (id, title) => { const mine = inGroup(set, id), on = mine.filter(c => c.on !== false).length; return mine.length ? rowOf(title, on > 0, P.pick?.group === id, () => choose({ group: id }), () => flipGroup(id), on === mine.length ? `капсул: ${on}` : `капсул: ${on} из ${mine.length}`) : null; };
    return [el('div', { class: 'bn-switch is-small', role: 'group', 'aria-label': 'Сколько капсул по телу' }, FITS.map(f => el('button', { type: 'button', title: f.hint, 'aria-pressed': String(set.fit?.detail === f.id), on: { click: () => { refit(THREE, B.perf, set, f.id); if (!P.pick?.group) P.pick = { group: 'all' }; done(); } } }, f.title))),
      set.fit ? null : el('p', { class: 'bn-muted' }, inGroup(set, 'all').length ? 'Сейчас стоят прежние капсулы, по одной на кость: ладоней, стоп и хвоста у них нет. Выберите выше, сколько поставить по форме тела.' : 'Капсул по телу нет. Выберите выше, сколько поставить.'),
      ...(set.fit ? [row('all', 'Всё тело'), ...GROUPS.map(g => row(g.id, g.title))] : [row('all', 'Прежние капсулы')])].filter(Boolean);
  }

  function groupBox(id) {
    const set = doc(), mine = inGroup(set, id), title = GROUPS.find(g => g.id === id)?.title || (set.fit ? 'Всё тело' : 'Прежние капсулы'), H = B.perf.height;
    const now = () => { const g = set.fit.grow; return id === 'all' ? Math.max(0, ...Object.values(g)) || Math.min(0, ...Object.values(g)) : g[id] || 0; };
    return section(title, el('p', { class: 'bn-muted' }, 'О них ударяются волосы, одежда, уши и хвост.'),
      set.fit ? slider('Толще', 'Сколько воздуха оставить между кожей и тем, что её касается', now, v => thicken(set, id, v), { min: -Math.ceil(10 * H) / 1000, max: Math.ceil(30 * H) / 1000, step: 0.001, say: v => `${v > 0 ? '+' : ''}${String(cm(v)).replace('.', ',')} см` }) : null,
      el('details', { open: P.unfolded || null, on: { toggle: ev => { P.unfolded = ev.target.open; } } }, el('summary', {}, `По одной: ${mine.length}`),
        el('div', { class: 'bn-physics-list' }, mine.map(c => rowOf(c.name, c.on !== false, false, () => choose({ collider: c.id }), () => { c.on = c.on === false; done(); })))));
  }

  /** A capsule changed by hand is no longer put by the body. */
  function ownNow(c) {
    if (!c.auto) return;
    Object.assign(c, { was: c.id, fit: doc().fit?.detail, id: newId('col'), auto: false });
    if (P.pick?.collider === c.was) P.pick = { collider: c.id };
  }

  function choose(pick) {
    P.pick = pick; P.end = 'all';
    drop();
    repaint();
  }

  /** A bone touched in the scene: its chain or its capsule becomes the chosen one. */
  function touched(i) {
    if (!open() || i < 0) return;
    const j = P.rope?.joints.find(x => x.i === i), part = livelyParts(B.perf.rig).find(p => p.id === B.perf.rig.partOf[i]);
    const c = doc()?.colliders?.find(x => x.bone === B.perf.names[i]);
    if (j) P.pick = { chain: j.chain }; else if (part) P.pick = { chain: part.id }; else if (c) P.pick = c.group && c.auto ? { group: c.group } : { collider: c.id }; else P.pick = null;
    P.end = 'all'; drop();
  }

  function addChain() {
    const name = B.perf.names[B.sel], set = ready(), id = `chain-${name}`;
    set.chains[id] = { ...CHAIN, ...TEMPERS.find(t => t.id === 'flesh').set, temper: 'flesh', title: name, part: '', roots: [name] };
    P.pick = { chain: id };
    done();
  }

  function addCollider() {
    const set = ready(), i = B.sel >= 0 ? B.sel : B.perf.rig.hips, at = B.perf.restWorld[i], c = { id: newId('col'), name: `Шар на ${B.perf.names[i]}`, bone: B.perf.names[i], shape: 'sphere',
      from: at.toArray(), to: at.toArray(), radius: Math.round(0.05 * B.perf.height * 1e3) / 1e3, on: true };
    set.colliders.push(c);
    P.pick = { collider: c.id };
    done();
  }

  function flipAuto(a) {
    B.doc.autos = B.doc.autos || {};
    const s = B.doc.autos[a.id];
    B.doc.autos[a.id] = s ? { ...s, on: s.on === false } : usualAuto(a.kind);
    P.pick = { auto: a.id };
    changed();
  }

  // ---- the right panel ---------------------------------------------------------------------------------------
  const SHAPES = { sphere: 'Шар', capsule: 'Капсула', plane: 'Плоскость' };
  const slider = (title, hint, get, set, { min = 0, max = 1, step = 0.01, say = v => `${Math.round(v * 100)}%`, after = done } = {}) => {
    const out = el('output', {}, say(get()));
    return el('label', { class: 'bn-weight', title: hint }, el('span', {}, title), el('input', { type: 'range', min, max, step, value: get(), 'aria-label': title,
      on: { input: ev => { set(Number(ev.target.value)); out.textContent = say(get()); clearTimeout(P.soon); P.soon = setTimeout(() => { P.rope = null; if (P.live) restart(); else relive(); }, 60); }, change: ev => {
        const here = document.activeElement === ev.target;
        after();  // the panel is written anew: the arrow keys go on with the same slider
        if (here) [...document.querySelectorAll('.bn-right input[type=range]')].find(i => i.ariaLabel === title)?.focus();
      } } }), out);
  };
  const deg = v => `${Math.round(v)}°`;

  function right() {
    const set = doc(), box = [tryBox(), ...ctx.cloth.news()];
    const chain = P.pick?.chain && set?.chains[P.pick.chain], c = P.pick?.collider && set?.colliders?.find(x => x.id === P.pick.collider), auto = P.pick?.auto && autosFor(B.perf).find(a => a.id === P.pick.auto);
    if (P.pick?.chain === 'cloth') box.push(ctx.cloth.box());
    if (wears(P.pick?.chain)) box.push(section('Пружины', el('p', { class: 'bn-muted' }, chain ? 'В этом клипе одежду ведёт посчитанная ткань. Пружины остаются для других движений.' : 'Не нужны: одежду ведёт посчитанная ткань.')));
    else if (chain) box.push(...chainBox(P.pick.chain, chain));
    else if (c) box.push(colliderBox(c));
    else if (P.pick?.group && inGroup(set, P.pick.group).length) box.push(groupBox(P.pick.group));
    else if (auto) box.push(autoBox(auto));
    else if (P.pick?.chain) { const part = livelyParts(B.perf.rig).find(p => p.id === P.pick.chain); box.push(section(part?.id === 'cloth' ? 'Пружины' : part?.title || 'Цепочка', el('p', { class: 'bn-muted' }, part?.id === 'cloth' ? 'Второй способ: одежда сразу отстаёт от тела и качается, во всех клипах персонажа. Складок не делает.' : 'Пока движется так, как в клипе.'), press('Включить физику', () => toggle(part), { cls: part?.id === 'cloth' ? '' : 'is-main' }))); }
    else box.push(section('', el('p', { class: 'bn-muted' }, 'Включите хвост, уши или волосы слева. Настройки появятся здесь, капсулы и пределы углов — на персонаже.')));
    return box;
  }

  function chainBox(id, c) {
    const joints = ropeNow()?.joints.filter(j => j.chain === id) || [], of = Math.max(1, ...joints.map(j => j.of)), usual = usualAngle(c.soft, of);
    const auto = joints.length ? Math.max(...joints.map(j => B.perf.girth(j.i))) : 0;
    const past = [...new Set((P.rope?.colliders || []).filter(k => joints.length && joints.every(j => !j.hits.some(h => h.c === k))).map(k => k.c.bone || k.c.name))];
    return [section(c.title, joints.length ? null : el('p', { class: 'bn-muted' }, c.on === false ? 'Выключена.' : 'Её кости уже держит другая цепочка.'),
      el('div', { class: 'bn-chips' }, TEMPERS.map(t => press(t.title, () => { Object.assign(c, t.set, { temper: t.id }); done(); }, { active: c.temper === t.id }))),
      slider('Мягкость', 'Слева почти не отстаёт от тела, справа болтается', () => c.soft, v => { c.soft = v; c.temper = ''; }),
      slider('Успокаивается', 'Слева долго качается, справа замирает сразу', () => c.damp, v => { c.damp = v; c.temper = ''; }),
      slider('Тяжесть', 'Как сильно свисает вниз', () => c.heavy, v => { c.heavy = v; c.temper = ''; }),
      slider('Кончик мягче', 'Насколько конец цепочки послушнее её начала', () => c.taper, v => { c.taper = v; c.temper = ''; }),
      slider('Не сдувает на бегу', 'Слева ровный бег откидывает назад, справа — только рывки и повороты', () => c.still, v => { c.still = v; c.temper = ''; })),
    section('Предел угла', el('select', { 'aria-label': 'Вид предела', on: { change: ev => { c.limit = ev.target.value; done(); } } }, Object.entries(LIMITS).map(([v, t]) => el('option', { value: v, selected: c.limit === v }, t))),
      c.limit === 'none' ? null : slider(c.limit === 'polar' ? 'Вверх и вниз' : 'Каждый сустав', 'Дальше этого угла от своей позы сустав не уходит', () => c.up ?? usual, v => { c.up = v; }, { max: 120, step: 1, say: deg }),
      c.limit === 'polar' ? slider('Вбок', 'Предел в стороны', () => c.side ?? usual, v => { c.side = v; }, { max: 90, step: 1, say: deg }) : null,
      ['hinge', 'polar'].includes(c.limit) ? slider('Повернуть оси', 'Вокруг самой цепочки: 90° меняет «вверх» и «вбок» местами', () => c.roll || 0, v => { c.roll = v; }, { min: -90, max: 90, step: 5, say: deg }) : null,
      c.up !== null && c.up !== undefined ? press('Вернуть обычный предел', () => { c.up = null; c.side = null; done(); }) : null),
    section('Касание', press(c.touch === false ? 'Проходит сквозь тело' : 'Ударяется о тело и пол', () => { c.touch = c.touch === false; done(); }, { active: c.touch !== false }),
      c.touch === false ? null : slider('Толщина', 'Радиус вокруг костей; обычно снят с модели', () => c.radius ?? auto, v => { c.radius = v; }, { max: Math.max(0.02, 0.12 * B.perf.height), step: 0.001, say: v => `${String(cm(v)).replace('.', ',')} см` }),
      c.touch === false || c.radius === null || c.radius === undefined ? null : press('Снять с модели', () => { c.radius = null; done(); }),
      c.touch !== false && past.length ? el('p', { class: 'bn-muted' }, `Растёт изнутри и потому не касается: ${past.slice(0, 5).join(', ')}${past.length > 5 ? ` и ещё ${past.length - 5}` : ''}.`) : null),
    c.part ? null : press('Удалить цепочку', () => { delete doc().chains[id]; P.pick = null; done(); })].filter(Boolean);
  }

  function colliderBox(c) {
    const num = (title, get, set, min) => el('label', {}, title, el('input', { type: 'number', step: 0.5, min, value: cm(get()), on: { change: ev => { set((Number(ev.target.value) || 0) / 100); ownNow(c); done(); } } }));
    const row = key => el('div', { class: 'bn-xyz' }, ['Вбок', 'Вверх', 'Вперёд'].map((t, k) => num(`${t}, см`, () => c[key][k], v => { c[key][k] = v; if (c.shape === 'sphere') c.to = c.from.slice(); })));
    if (c.shape === 'plane') return section(c.name, el('p', { class: 'bn-muted' }, 'Ничто не проваливается ниже этой плоскости.'), num('Высота, см', () => c.from[1], v => { c.to[1] = v + 1; c.from[1] = v; }));
    return section(c.name, el('p', { class: 'bn-muted' }, `Держится за кость ${c.bone}. Двигайте стрелками в сцене или числами.`),
      el('div', { class: 'bn-acts' }, ['sphere', 'capsule'].map(s => press(SHAPES[s], () => { if (s === 'capsule' && c.shape === 'sphere') c.to = [c.from[0], c.from[1] - 2 * c.radius, c.from[2]]; if (s === 'sphere') c.to = c.from.slice(); c.shape = s; ownNow(c); done(); }, { active: c.shape === s }))),
      el('div', { class: 'bn-xyz' }, num('Радиус, см', () => c.radius, v => { c.radius = Math.max(0.001, v); }, 0.1)),
      c.shape === 'capsule' ? el('div', { class: 'bn-acts' }, [['all', 'Вся'], ['from', 'Начало'], ['to', 'Конец']].map(([id, t]) => press(t, () => { P.end = id; repaint(); }, { active: P.end === id, hint: 'Что двигают стрелки в сцене' }))) : null,
      row('from'), c.shape === 'capsule' ? row('to') : null,
      el('div', { class: 'bn-acts' }, press(c.inside ? 'Держит внутри' : 'Не пускает внутрь', () => { c.inside = !c.inside; ownNow(c); done(); }, { active: Boolean(c.inside), hint: 'Внутри держат то, что не должно выйти наружу: юбку на обруче, язык во рту' }),
        press('Удалить', () => { doc().colliders = doc().colliders.filter(x => x !== c); P.pick = null; done(); })));
  }

  function autoBox(a) {
    const s = B.doc.autos?.[a.id], k = AUTOS[a.kind];
    if (!s) return section(a.title, press('Включить', () => flipAuto(a), { cls: 'is-main' }));
    return section(a.title, el('p', { class: 'bn-muted' }, 'Ложится поверх клипа и попадает в готовый файл.'),
      a.kind === 'blink' ? null : slider('Сила', 'Насколько большое движение', () => s.amount, v => { s.amount = v; }, { max: k.most, step: k.most / 60, say: v => `${v.toFixed(1).replace('.', ',')}${k.unit}`, after: changed }),
      slider('Как часто', 'Раз в секунду', () => s.rate, v => { s.rate = v; }, { min: 0.1, max: k.fast, step: 0.05, say: v => (v < 1 ? `раз в ${(1 / v).toFixed(1).replace('.', ',')} с` : `${v.toFixed(1).replace('.', ',')} в секунду`), after: changed }),
      ['twitch', 'blink', 'gaze', 'sway'].includes(a.kind) ? press('Другой рисунок', () => { s.seed = (s.seed || 1) + 1; changed(); }, { hint: 'Те же настройки, другие моменты' }) : null);
  }

  // ---- trying by hand ----------------------------------------------------------------------------------------
  function tryBox() {
    const can = physicsOn(doc());
    return el('section', { class: 'bn-box' }, press(P.live ? 'Закончить пробу' : 'Проба рукой', () => { if (P.live) stopTrying(); else startTrying(); repaint(); }, { cls: 'is-main', active: Boolean(P.live), disabled: !can }),
      el('p', { class: 'bn-muted' }, P.live ? 'Тяните в сцене самого персонажа или его хвост и уши. Клип в это время можно играть.' : can ? 'Потаскать персонажа мышью и увидеть, как всё качается.' : 'Сначала включите хвост, уши или волосы.'));
  }

  function startTrying() { P.live = { sway: new THREE.Vector3(), speed: new THREE.Vector3(), goal: new THREE.Vector3(), home: B.file.root.position.clone(), rest: 0, held: null }; restart(); }
  function restart() { P.live.rope = new Rope(B.perf, doc()); }
  function stopTrying() {
    if (!P.live) return;
    B.file?.root.position.copy(P.live.home);
    P.live = null; B.main.orbit.enabled = true;
    if (B.perf) { B.file.root.updateMatrixWorld(true); B.perf.pose(B.t, B.doc, B.sources); }
  }

  /** The press on the scene while trying: a joint close to the pointer is held, else the whole figure. */
  function grab(ev, view) {
    if (!P.live || !view?.main) return false;
    const r = view.el.getBoundingClientRect(), at = e => new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2);
    let near = null, best = 18;
    for (const j of P.live.rope.joints) { const s = j.at.clone().project(view.camera), n = Math.hypot((s.x - at(ev).x) * r.width / 2, (s.y - at(ev).y) * r.height / 2); if (n < best) { best = n; near = j; } }
    const L = P.live, start = near ? near.at.clone() : B.perf.bones[B.perf.rig.hips]?.getWorldPosition(new THREE.Vector3()) || new THREE.Vector3();
    const plane = new THREE.Plane().setFromNormalAndCoplanarPoint(view.camera.getWorldDirection(new THREE.Vector3()).negate(), start), ray = new THREE.Raycaster();
    const point = e => { ray.setFromCamera(at(e), view.camera); return ray.ray.intersectPlane(plane, new THREE.Vector3()); };
    const first = point(ev), from = L.goal.clone();
    if (!first) return false;
    view.orbit.enabled = false;
    const move = e => { const p = point(e); if (!p) return; if (near) L.held = { joint: near, point: start.clone().add(p.sub(first)) }; else L.goal.copy(from).add(p.sub(first)).clampLength(0, 2 * B.perf.height); };
    const stop = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', stop); if (P.live) { L.held = null; L.goal.set(0, 0, 0); } view.orbit.enabled = true; };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', stop);
    ev.stopPropagation(); ev.preventDefault();
    return true;
  }

  /** The pose of the moment while trying: the clip, the hand and the physics in real time. Returns false when off. */
  function pose(delta) {
    const L = P.live;
    if (!L) return false;
    B.perf.pose(B.t, B.doc, B.sources, false);
    L.rest = Math.min(6 / RATE, L.rest + delta);
    const root = B.file.root;
    let first = true;
    while (L.rest >= 1 / RATE || first) {
      if (L.rest >= 1 / RATE) {
        L.rest -= 1 / RATE;
        // the figure comes after the hand on a stiff spring of its own, so it can be shaken but not torn away
        L.speed.addScaledVector(L.goal.clone().sub(L.sway), 260 / RATE).multiplyScalar(0.74);
        L.sway.addScaledVector(L.speed, 1 / RATE);
      }
      root.position.copy(L.home).add(root.parent ? L.sway.clone().applyQuaternion(root.parent.getWorldQuaternion(new THREE.Quaternion()).invert()) : L.sway);
      if (!first) L.rope.joints.forEach(j => j.bone.quaternion.copy(j.own));
      root.updateMatrixWorld(true);
      L.rope.begin();
      L.rope.pull(L.held?.joint || null, L.held?.point);
      L.rope.step();
      first = false;
      if (L.rest < 1 / RATE) break;
    }
    root.updateMatrixWorld(true);
    return true;
  }

  // ---- what is drawn over the figure -----------------------------------------------------------------------------
  const paint = { blue: 0x6fb7e8, chosen: 0xf2a93b, chain: 0x7ad0a0 };
  const lineMat = (color, opacity = 0.7) => new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthTest: false });

  /** A hundred capsules read as one shell: only the nearest surface is drawn, lighter at its edges. [depth only, chosen, the rest] */
  function shellMats() {
    const skin = (color, face, edge) => new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, uniforms: { color: { value: new THREE.Color(color) }, face: { value: face }, edge: { value: edge } },
      vertexShader: 'varying vec3 n, eye; void main() { vec4 p = modelViewMatrix * vec4(position, 1.0); n = normalMatrix * normal; eye = -p.xyz; gl_Position = projectionMatrix * p; }',
      fragmentShader: 'uniform vec3 color; uniform float face, edge; varying vec3 n, eye; void main() { float r = 1.0 - abs(dot(normalize(n), normalize(eye))); gl_FragColor = vec4(color * (0.75 + 0.6 * r), mix(face, edge, r * r));\n#include <colorspace_fragment>\n}',
    });
    const hollow = skin(0, 0, 0);
    return [Object.assign(hollow, { colorWrite: false, depthWrite: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }), skin(paint.chosen, 0.38, 0.95), skin(paint.blue, 0.1, 0.5)];
  }

  /** The chains as they are set now: a card is written right after a change, before the scene is drawn again. */
  function ropeNow() {
    if (open() && !P.rope && doc()) rebuild();
    return P.rope;
  }

  function rebuild() {
    drop();
    if (!open()) return;
    const set = doc(), group = new THREE.Group();
    group.renderOrder = 7;
    P.rope = set && (physicsOn(set) || set.colliders) ? new Rope(B.perf, { ...set, colliders: (set.colliders || []).filter(c => c.on !== false) }) : null;
    P.shown = { group, solids: [], links: [], key: '' };
    if (P.rope) {
      const [hollow, lit, faint] = shellMats(), first = new THREE.Mesh(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()]), hollow);
      first.renderOrder = 6; first.frustumCulled = false;
      first.onBeforeRender = renderer => { renderer.state.buffers.depth.setMask(true); renderer.clearDepth(); };  // the capsules are seen through the figure, but not through each other
      group.add(first);
      for (const c of P.rope.colliders) {
        if (c.c.shape === 'plane') continue;
        const chosen = P.pick?.collider === c.c.id || c.c.auto && (P.pick?.group === 'all' || P.pick?.group && P.pick.group === c.c.group), len = c.from.distanceTo(c.to), geo = new THREE.CapsuleGeometry(c.c.radius, len, 5, 14);
        const mesh = new THREE.Mesh(geo, hollow), skin = new THREE.Mesh(geo, chosen ? lit : faint);
        mesh.renderOrder = 7; skin.renderOrder = 8;
        mesh.add(skin);
        if (P.pick?.collider === c.c.id) { const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 12), lineMat(paint.chosen)); edges.renderOrder = 8.5; mesh.add(edges); }
        group.add(mesh); P.shown.solids.push({ c, mesh });
      }
      const edges = oneOf(P.rope.joints.filter(j => j.chain === P.pick?.chain));
      for (const j of P.rope.joints) {
        const chosen = P.pick?.chain === j.chain, line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, j.length, 0)]), lineMat(chosen ? paint.chosen : paint.chain, 0.95));
        const tip = new THREE.Mesh(new THREE.SphereGeometry(Math.max(j.radius, 0.004 * B.perf.height), 12, 8), new THREE.MeshBasicMaterial({ color: chosen ? paint.chosen : paint.chain, transparent: true, opacity: 0.35, depthTest: false }));
        line.renderOrder = tip.renderOrder = 9; line.frustumCulled = false;
        const fan = edges.has(j) && j.limit !== 'none' ? limitLines(j) : null;
        group.add(line, tip); if (fan) group.add(fan);
        P.shown.links.push({ j, line, tip, fan });
      }
    }
    stage().slots[0].helpers.add(group);
  }

  /** The joints whose limits are drawn: all of a tail or of two ears, but of a skirt or hair one strand, the longest — the
   *  limit is the same for all of them, and forty fans hide the figure. */
  function oneOf(joints) {
    const heads = joints.filter(j => !j.depth);
    if (heads.length <= 2) return new Set(joints);
    const out = new Set();
    for (let j = heads.reduce((a, b) => (b.of > a.of ? b : a)); j; j = joints.find(k => B.perf.parentOf[k.i] === j.i)) out.add(j);
    return out;
  }

  /** The edge a joint cannot pass, as lines from the joint. */
  function limitLines(j) {
    const size = j.length * 1.15, pts = [], edge = [], at = (a, b) => new THREE.Vector3(Math.sin(b), Math.cos(b) * Math.cos(a), Math.cos(b) * Math.sin(a)).multiplyScalar(size), N = 24;
    if (j.limit === 'cone') for (let k = 0; k <= N; k += 1) { const f = k / N * 2 * Math.PI; edge.push(new THREE.Vector3(Math.cos(f) * Math.sin(j.pitch), Math.cos(j.pitch), Math.sin(f) * Math.sin(j.pitch)).multiplyScalar(size)); }
    else if (j.limit === 'hinge') for (let k = 0; k <= N; k += 1) edge.push(at(-j.pitch + 2 * j.pitch * k / N, 0));
    else for (const [a0, b0, a1, b1] of [[-1, -1, 1, -1], [1, -1, 1, 1], [1, 1, -1, 1], [-1, 1, -1, -1]]) for (let k = 0; k <= 8; k += 1) edge.push(at(j.pitch * (a0 + (a1 - a0) * k / 8), j.yaw * (b0 + (b1 - b0) * k / 8)));
    edge.forEach((p, k) => { if (k) pts.push(edge[k - 1], p); if (k % 4 === 0) pts.push(new THREE.Vector3(), p); });
    const lines = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts), lineMat(paint.chosen, 0.55));
    lines.renderOrder = 8; lines.frustumCulled = false;
    return lines;
  }

  function drop() {
    if (!P.shown) return;
    P.shown.group.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); });
    P.shown.group.removeFromParent();
    P.shown = null;
  }

  const Y = new THREE.Vector3(0, 1, 0);
  function draw() {
    if (!open()) { if (P.shown) drop(); return; }
    if (!P.shown || !P.rope && doc()) rebuild();
    if (!P.shown || !P.rope) return;
    P.shown.group.visible = !B.playing || Boolean(P.live);
    if (!P.shown.group.visible) return;
    const q = new THREE.Quaternion(), v = new THREE.Vector3(), w = new THREE.Quaternion();
    P.shown.solids.forEach(({ c, mesh }) => {
      const at = p => (c.i < 0 ? p.clone() : p.clone().applyQuaternion(B.perf.bones[c.i].getWorldQuaternion(q)).add(B.perf.bones[c.i].getWorldPosition(v)));
      const a = at(c.from), b = at(c.to);
      mesh.position.copy(a).add(b).multiplyScalar(0.5);
      if (a.distanceTo(b) > 1e-6) mesh.quaternion.setFromUnitVectors(Y, b.sub(a).normalize());
    });
    P.shown.links.forEach(({ j, line, tip, fan }) => {
      const bone = B.perf.bones[j.i], turn = bone.getWorldQuaternion(new THREE.Quaternion());
      bone.getWorldPosition(line.position);
      line.quaternion.setFromUnitVectors(Y, v.copy(j.axis).applyQuaternion(turn).normalize());
      tip.position.copy(v).multiplyScalar(j.length).add(line.position);
      if (!fan) return;
      const swing = P.live ? P.live.rope.joints.find(x => x.i === j.i)?.turn : swingAt(B.perf.springs, j.i, B.t, q, w);
      const own = bone.quaternion.clone();
      if (swing) own.multiply(swing.clone().invert());
      fan.position.copy(line.position);
      fan.quaternion.copy(bone.parent.getWorldQuaternion(q)).multiply(own).multiply(j.frame);
    });
    if (P.pick?.collider && !P.dragging) placeKnob();
  }

  // ---- moving a capsule by its arrows ------------------------------------------------------------------------------
  const held = () => (open() && P.pick?.collider ? P.shown?.solids.find(s => s.c.c.id === P.pick.collider)?.c || null : null);
  function placeKnob() {
    const c = held();
    if (!c) return;
    const at = p => (c.i < 0 ? p.clone() : p.clone().applyQuaternion(B.perf.bones[c.i].getWorldQuaternion(new THREE.Quaternion())).add(B.perf.bones[c.i].getWorldPosition(new THREE.Vector3())));
    P.knob.position.copy(P.end === 'from' ? at(c.from) : P.end === 'to' ? at(c.to) : at(c.from).add(at(c.to)).multiplyScalar(0.5));
    P.knob.quaternion.identity(); P.knob.updateMatrixWorld(true);
  }
  function dragStart() { const c = held(); if (c) P.dragging = { c, at: P.knob.position.clone(), from: c.c.from.slice(), to: (c.c.to || c.c.from).slice(), a: c.from.clone(), b: c.to.clone() }; }
  function drag() {
    const d = P.dragging;
    if (!d) return;
    const way = P.knob.position.clone().sub(d.at);
    if (d.c.i >= 0) way.applyQuaternion(B.perf.bones[d.c.i].getWorldQuaternion(new THREE.Quaternion()).invert());
    const inRest = d.c.i >= 0 ? way.clone().applyQuaternion(B.perf.restTurn[d.c.i]) : way, add = (p, k) => Math.round((p[k] + inRest.getComponent(k)) * 1e4) / 1e4;
    if (P.end !== 'to' || d.c.c.shape === 'sphere') { d.c.c.from = [0, 1, 2].map(k => add(d.from, k)); d.c.from.copy(d.a).add(way); }
    if (P.end !== 'from' || d.c.c.shape === 'sphere') { d.c.c.to = [0, 1, 2].map(k => add(d.to, k)); d.c.to.copy(d.b).add(way); }
  }
  function dragEnd() { if (!P.dragging) return; ownNow(P.dragging.c.c); P.dragging = null; P.shown && drop(); done(); }

  // ---- handing over ------------------------------------------------------------------------------------------------
  const settings = () => ({ ...forEngine(B.perf, doc(), stem()), bench: doc() });
  async function save() {
    try { await env.saveJson(`physics-${stem()}`, `${env.stem(stem())}.physics.json`, settings()); toast('Физика персонажа сохранена в рабочих файлах проекта.'); } catch (e) { toast(`Физика не сохранена: ${e.message}`, 'bad'); }
  }
  function give(name, body, type) { const url = URL.createObjectURL(new Blob([body], { type })), a = el('a', { href: url, download: name }); a.click(); setTimeout(() => URL.revokeObjectURL(url), 5000); }
  function forUnity(cloth = false) {
    try {
      give(`${env.stem(stem())}.physics.json`, JSON.stringify(settings()), 'application/json');
      [[UNITY_FILE, UNITY_CODE], ...(cloth ? [[CLOTH_FILE, CLOTH_CODE]] : [])].forEach(([name, code], k) => setTimeout(() => give(name, code, 'text/plain'), 300 * (k + 1)));
      toast(cloth ? `Три файла. В Unity повесьте ${UNITY_FILE} и ${CLOTH_FILE} на корень персонажа и дайте первому файл настроек: капсулы сами дойдут до ткани.` : `Два файла. В Unity повесьте ${UNITY_FILE} на корень персонажа и дайте ему файл настроек.`);
    } catch (e) { toast(`Не вышло: ${e.message}`, 'bad'); }
  }
  async function forStandard() {
    try {
      const res = await fetch(env.fileUrl(B.file.place, B.file.path));
      if (!res.ok) throw new Error(`файл персонажа не прочитан (${res.status})`);
      give(`${env.stem(stem())}-physics.glb`, putSprings(await res.arrayBuffer(), B.perf, doc()), 'model/gltf-binary');
    } catch (e) { toast(`Не вышло: ${e.message}`, 'bad'); }
  }

  return {
    left, right, frozenBox, draw, pose, grab, touched, own, ownFromProject, remember,
    /** The chains that swing, for notes beside the body: the chosen one or the first few. */
    notes() {
      const set = doc();
      if (!physicsOn(set)) return [];
      const mine = P.pick?.chain, seen = new Set(), list = (P.rope?.joints || []).filter(j => (!mine || j.chain === mine) && !seen.has(j.chain) && seen.add(j.chain));
      return list.slice(0, 4).map(j => { const c = set.chains[j.chain]; const title = c.title || j.chain, says = TEMPERS.find(t => t.id === c.temper)?.title || 'свои настройки'; return { id: `chain:${j.chain}`, bone: j.i, title, sub: says === title ? '' : says }; });
    },
    get on() { return livelyDoc(B.doc); },
    get open() { return open(); },
    get trying() { return Boolean(P.live); },
    get knob() {
      if (open() && P.pick?.collider && !P.shown) rebuild();
      if (P.live || !held()) return null;
      placeKnob();
      return P.knob;
    },
    dragStart, drag, dragEnd, stop: stopTrying,
    changed() { P.rope = null; drop(); if (P.live) { if (physicsOn(doc())) restart(); else stopTrying(); } },
    forget() { stopTrying(); drop(); P.pick = null; P.rope = null; },
  };
}
