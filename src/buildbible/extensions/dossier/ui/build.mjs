// The build of a thing on one page (V-143, BB-54): the stages in a row, the parts of the open one, what was made of each and the word of the
// person on it. Everything here is the board of dossier/build.py: the page keeps only what is being looked at and typed.
import { backButton, button, el, icon, inside, link, number, openFile, redraw, relabel, segmented, setChildren, slider, slides, toast, when } from '/static/kit/kit.mjs';
import { agreed, enginesOf, filePicker, fileRow, takesDrop, whoseFiles } from '/static/kit/work.mjs';
import { faceDesk } from './build-face.mjs';
import { joinSliders, joinView } from './build-join.mjs';
import * as R from './build-rules.mjs';
import { buildScene } from './build-scene.mjs';
import { showDesk } from './build-show.mjs';
import { testDesk } from './build-test.mjs';
import { coloursOf } from './colours.mjs';
import { extOf, fileName, hex, pathOf, rootOf } from './rules.mjs';

const FAST = 1500, CALM = 20000, FEW = 3;   // the findings told at once, the worst
const TAKES = { image: { accept: 'image/*', exts: ['.png', '.jpg', '.jpeg', '.webp'], none: 'В карточке картинок нет: возьмите с компьютера.' }, model: { accept: '.glb', exts: ['.glb'], none: 'В карточке нет моделей GLB: возьмите с компьютера.' } };
const COLUMN = { front: 'front', side: 'left', left: 'right', back: 'back' };   // the side of the window → the column of the drawings
const SOLID = new Set(['rig', 'face', 'test', 'pack']);   // here the model has bones

export function buildPage(app) {
  const S = { at: null, name: '', title: '', b: null, trouble: '', tied: {}, media: [], turn: 0, timer: 0, stage: '', cell: '', take: '', words: {}, wrong: {}, form: {}, busy: '', pose: '', force: 1, moves: '', draw: '', film: false, beside: '', closes: new Map(), shots: new Map(), hidden: new Set(), layers: [] };
  const scene = buildScene({ url: path => app.url(path), drawing: side => (stage().look === 'model' ? drawingOf(side, cell().row) : ''), shown: () => { seat(); setTimeout(shoot, 80); }, stood: f => { S.layers = f ? f.layers : []; if (f) dressed(); paintLeft(); paintRight(); } });
  const join = joinView({ scene, drawing: side => { const own = drawingOf(side, 'body'); return own || side !== 'side' ? { src: own } : { src: drawingOf('left', 'body'), flip: true }; }, moved: form => set(cell(), form) }), face = faceDesk({ scene, said: () => { heading.textContent = headOf(stage(), cell()); paintLeft(); paintTape(); paintRight(); }, changed: ({ points, alone, mirror }) => { const c = cell(), was = take()?.params?.points; if (points) set(c, { points: alone ? points : { ...was, ...points } }); else unset(c, 'points'); if (mirror === null) unset(c, 'mirror'); else set(c, { mirror }); S.fresh?.(); } });
  const test = testDesk({ scene, said: whole => { heading.textContent = headOf(stage(), cell()); if (whole) paintLeft(); paintTape(); paintRight(); } });
  const show = showDesk({ said: () => { heading.textContent = headOf(stage(), cell()); } });
  const drawn = new Map(), once = (host, stamp, draw) => { if (stamp && drawn.get(host) === stamp) return; drawn.set(host, stamp); redraw(host, draw); };      // what is drawn of a film stays while it is the same film: an open list and a hand on the line of time are not torn off when the board is read again
  const quiet = () => { join.leave(); face.leave(); test.leave(); show.leave(); drawn.clear(); };

  // ---- what stands still ----
  const back = backButton('', { on: () => app.closeBuild() }), title = el('h1', {}), under = el('p', { class: 'bd-under' }), ends = el('div', { class: 'bd-ends' });
  const go = button('', { class: 'bd-go', on: () => start() }), save = button('Положить в карточку', { title: 'Принятые части станут файлами вещи и закроют шаги её пути', on: () => keep() }, 'save');
  ends.append(go, save);
  const strip = el('ol', { class: 'bd-steps' }), row = slides(strip, 'Этапы'), left = el('aside', { class: 'k-panel bd-left' }), right = el('aside', { class: 'k-panel bd-right' }), grid = el('div', { class: 'bd-grid' });
  const heading = el('h2', {}), headed = el('span', { class: 'bd-headed' }), main = el('div', { class: 'bd-main' }), tape = el('section', { class: 'k-panel bd-tape' }), foot = el('p', { class: 'bd-foot' });
  const body = el('div', { class: 'bd-body' }, left, el('div', { class: 'bd-mid' }, el('section', { class: 'k-panel bd-stage' }, el.panelHead(heading, headed), main), tape), right), none = el('div', { class: 'ds-none' });
  const node = el('article', { class: 'bd-page' }, el('header', { class: 'bd-head' }, el('div', { class: 'bd-title' }, el('div', {}, back, title), under), ends), row, none, body, foot);

  new ResizeObserver(() => { if (S.b) row.reveal(strip.children[S.b.stages.indexOf(stage())]); }).observe(strip);

  const stage = () => R.stageOf(S.b, S.stage), cell = () => R.cellFor(S.b, stage(), S.cell), take = () => R.takeFor(cell(), S.take);
  /** The model he has brought, that passes the open stage; null when he makes one here all the same. */
  const brought = () => (S.draw === stage().id ? null : R.broughtTo(S.b, stage()));
  const small = (path, px = 320) => app.url(path, px);
  const picture = (file, px, alt = '') => el('img', { src: small(file.path, px), alt, loading: 'lazy' });
  const badge = (words, mood, sign) => el('span', { class: `bd-badge ${mood}` }, sign ? icon(sign, 13) : null, words);
  const open = path => (inside() ? openFile(app.project.id, path) : globalThis.open(app.url(path), '_blank', 'noopener'));

  // ---- reading and doing ----
  function took(b) {
    const same = S.b && JSON.stringify(b) === JSON.stringify(S.b);
    S.b = b;
    loosen(b);
    if (!same) paint();
    clearTimeout(S.timer);
    S.timer = setTimeout(read, R.busy(b) ? FAST : CALM);
  }
  async function read() {
    const mine = S.turn += 1;
    clearTimeout(S.timer);
    if (!node.isConnected || !S.name) return;
    if (document.hidden && S.b) { S.timer = setTimeout(read, CALM); return; }
    try {
      const { build } = await app.act('build', { name: S.name });
      if (mine === S.turn) took(build);
    } catch (e) {
      if (mine !== S.turn) return;
      if (S.b) { S.timer = setTimeout(read, CALM); return; }
      body.hidden = true; none.hidden = false;
      setChildren(none, el('p', { class: 'k-bad' }, `Сборка не открылась: ${e.message}`), button('Прочитать ещё раз', { on: read }));
    }
  }
  /** Places he has set by hand on a model are let go when the part is made from another one by now. */
  function loosen(b) {
    for (const c of Object.values(b.cells)) for (const [field, source] of Object.entries(c.tied || {})) {
      const key = `${c.id}/${source}`, sha = c.sources[source]?.file.sha || '', was = S.tied[key];
      S.tied[key] = sha;
      if (was === undefined || was === sha) continue;
      if (field in (S.form[c.id] || {})) unset(c, field);
      if (field === 'points' && face.dots) face.points(false);
    }
  }
  /** Something is done on the board; the answer is the board after it. ``mine`` — the character it was begun for: when he has opened another one
   *  meanwhile, it is done where it belongs and this page stays as it is. */
  async function act(action, payload = {}, then = null, mine = S.at) {
    if (mine !== S.at) {
      try { return await app.act(action, { name: mine.name, ...payload }); } catch (e) { toast([mine.title, e.message].filter(Boolean).join(': '), true); return null; }
    }
    if (S.busy) return null;
    S.busy = action; S.trouble = ''; S.turn += 1; paint();
    try {
      await tell();
      const got = await app.act(action, { name: mine.name, ...payload });
      if (mine !== S.at) return got;
      S.busy = ''; S.b = null; S.turn += 1;
      then?.(got); took(got.build);
      return got;
    } catch (e) {
      toast(e.message, true);
      if (mine === S.at) { S.busy = ''; paint(); S.timer = setTimeout(read, FAST); }
      return null;
    }
  }
  let telling = Promise.resolve();
  /** The words about the character go to the board by themselves, and before anything he presses next: the drawings are made from them. What he has
   *  typed stays in the field until the board has it. */
  function tell() {
    const mine = S.at, text = S.about;
    telling = telling.catch(() => {}).then(async () => {
      if (text === undefined || (mine === S.at && S.about !== text)) return;   // the board has it already, or newer words are on their way
      if (mine !== S.at || text.trim() !== S.b?.about) {
        const { build } = await app.act('build_about', { name: mine.name, text });
        if (mine !== S.at) return;
        S.turn += 1;
        if (S.about === text) S.about = undefined;
        took(build);
      } else S.about = undefined;
    });
    return telling;
  }
  /** He has set something for the next take: it is kept until the take is made. */
  function set(c, values) {
    S.form[c.id] = { ...S.form[c.id], ...values };
    if (join.on) { const form = R.formOf(S.b, c, S.form[c.id], take()); join.set(form); S.sliders?.set(form); }
    S.fresh?.();
  }
  const unset = (c, ...fields) => { const kept = { ...S.form[c.id] }; for (const f of fields.length ? fields : Object.keys(kept)) delete kept[f]; S.form[c.id] = kept; };
  const stand = to => { Object.assign(S, { stage: to.stage ?? S.stage, cell: to.cell ?? '', take: to.take ?? '' }); app.keep('build', { name: S.name, stage: S.stage, cell: S.cell }); paint(); };

  /** One more take: what he has set goes with it, and the variant is another, or the same numbers would make the same thing. */
  async function make(c) {
    const mine = S.at, form = R.formOf(S.b, c, S.form[c.id], take()), price = R.priceOf(S.b, c, form), was = Math.max(0, ...c.takes.map(t => t.params?.seed || 0));
    if (price && !await agreed(price, form.engine)) return;
    act('build_run', { cell: c.id, params: { ...form, ...(was ? { seed: was + 1 } : {}) } }, () => { S.take = ''; unset(c); }, mine);
  }
  async function judge(c, t, value) {
    const mine = S.at, words = R.remark(S.wrong[t.id] || [], S.words[t.id] || ''), again = value === 'rejected', form = again ? R.formOf(S.b, c, S.form[c.id], t) : {}, price = again ? R.priceOf(S.b, c, form) : '';
    if (price && !await agreed(price, form.engine)) return;
    act('build_verdict', { cell: c.id, take: t.id, value, comment: words, ...(again ? { again: true, params: form } : {}) }, () => { delete S.words[t.id]; delete S.wrong[t.id]; S.take = again ? '' : t.id; if (again) unset(c); }, mine);
  }
  /** What he has approved goes into the card. Whose a file from outside is he is asked once; what the card has not accepted is said until he does something about it. */
  async function keep(whose = null, mine = S.at) {
    const got = await act('build_save', whose ? { whose } : {}, null, mine);
    if (!got) return;
    if (got.asks?.length) { const said = await whoseFiles(got.asks); if (said) await keep(said, mine); return; }
    const names = list => list.map(s => s.files.map(f => f.toLowerCase()).join(', ')).join('; '), bad = got.saved.filter(s => s.problem), good = got.saved.filter(s => !s.problem);
    if (good.length) toast(`В карточке: ${names(good)}`);
    if (bad.length && mine === S.at) { S.trouble = `Файлы в карточке, но она их не приняла: ${names(bad)}. ${bad.map(s => s.problem).join('. ')}`; paintGo(); }
  }

  // ---- files of the person ----
  const fits = kind => f => TAKES[kind].exts.includes(extOf(f.name));
  /** A file is taken into work and put where he has pointed. It may be long on its way: it goes to the character it was brought for. */
  async function bring(kind, source, put, mine = S.at) {
    const here = () => mine === S.at;
    if (here() && S.busy) return;
    if (here()) { S.busy = 'file'; paint(); }
    let ref = '';
    try { ref = source.file ? await app.project.upload(source.file) : await app.project.take(rootOf(source.path), pathOf(source.path)); } catch (e) { toast(e.message, true); }
    if (here()) { S.busy = ''; if (!ref) paint(); }
    if (ref) await put(ref, mine);
  }
  /** The window that chooses a file: what the card of the thing has, or a file of this computer. */
  function pick(kind, label, put) {
    const all = S.media.filter(m => TAKES[kind].exts.includes(extOf(m.path)));
    filePicker({ label, accept: TAKES[kind].accept, empty: TAKES[kind].none, own: file => bring(kind, { file }, put), class: 'bd-pick',
      parts: q => [['В карточке', all.filter(m => m.path.toLowerCase().includes(q)).map(m => fileRow(fileName(m.path), [m.title, pathOf(m.path)].filter(Boolean).join(', '), ev => { ev.currentTarget.closest('dialog').close(); bring(kind, { path: m.path }, put); },
        kind === 'image' ? el('img', { class: 'bd-pick-pic', src: small(m.path, 96), alt: '', loading: 'lazy' }) : icon('cube', 22)))]] });
  }
  const giveCell = id => (ref, mine) => act('build_give', { cell: id, file: ref }, () => { S.take = ''; }, mine);
  const giveInput = name => (ref, mine) => act('build_input', { input: name, file: ref }, null, mine);
  const own = () => R.ownStart(S.b, S.media, S.parts);
  async function takeOwn(o, then = null) {
    const mine = S.at;
    let done = true;
    for (const v of o.views || [o]) if (done) { done = false; await bring(v.cell ? 'image' : 'model', { path: v.path }, async ref => { done = Boolean(await (v.cell ? giveCell(v.cell) : giveInput(o.input))(ref, mine)); }, mine); }
    if (done) then?.(mine);
  }
  /** The green button: a character that has a model or drawings already is built from them, not begun anew. */
  function start() {
    const g = R.goOf(S.b, own());
    if (g.own) takeOwn(g.own, mine => act('build_go', { on: true }, null, mine)); else act('build_go', { on: !g.stop });
  }

  // ---- the drawing of the whole page ----
  function paint() {
    const { b } = S;
    if (!b) return;
    none.hidden = true; body.hidden = ends.hidden = false;
    const st = stage(), c = cell(), i = b.stages.indexOf(st);
    title.textContent = `${b.title}: ${b.name}`;
    under.textContent = `Шаг ${i + 1} из ${b.stages.length}. ${st.about}`;
    paintGo();
    redraw(strip, () => setChildren(strip, b.stages.map((s, n) => { const [words, mood] = R.stageWords(s); return el('li', { class: mood }, el.action({ class: 'bd-step', 'aria-current': s === st ? 'step' : null, title: s.about, on: () => stand({ stage: s.id }) },
      el('span', { class: 'bd-dot', 'aria-hidden': 'true' }, mood === 'is-done' ? icon('done', 13) : null), el('b', {}, `${n + 1}. ${s.title}`), el('small', {}, words))); })));
    row.reveal(strip.children[i]);
    const whole = st.look === 'grid' && !brought();
    body.dataset.look = whole ? 'grid' : st.look === 'grid' ? 'model' : st.look;
    if (st.look !== 'join') join.leave();
    if (st.look !== 'face') face.leave();
    if (st.look !== 'test') test.leave();
    const filming = st.look === 'test' && S.film && !brought() && shows(c);
    if (!filming) show.leave();
    if (whole) { scene.empty('grid', ''); paintGrid(st, c); if (grid.parentNode !== main) setChildren(main, grid); } else {
      if (scene.node.parentNode !== main) setChildren(main, scene.node, show.node);
      scene.node.hidden = filming; show.node.hidden = !filming;
      if (filming) show.show(films(c, take())); else paintScene(st, c);
    }
    heading.textContent = whole ? 'Персонаж со всех сторон' : brought() ? 'Готовая модель' : headOf(st, c);      // after what stands in the window: it names it
    paintLeft(); paintTape(); paintRight();
    setChildren(foot, R.footOf(b, st).map(words => el('span', {}, words)));
  }
  function headOf(st, c) { const t = take(); return [c.title, t && t.files[c.output] ? `дубль ${R.nthOf(c, t)}` : '', S.pose && S.pose !== 'rest' && st.look === 'rig' ? S.posed : '', st.look === 'face' && face.on ? face.title : '', st.look === 'test' ? (show.on ? show.title : test.on ? test.title : '') : ''].filter(Boolean).join('\u00a0· '); }      // the dot stays at the end of its line
  function paintGo() {
    const g = R.goOf(S.b, own());
    relabel(go, g.words, g.sign); go.disabled = Boolean(g.idle || S.busy); go.classList.toggle('is-stop', Boolean(g.stop));
    go.title = g.stop ? 'То, что делается сейчас, доделается' : `Сделать всё, чего ещё нет, часть за частью до файла для игры.${g.own ? ` Начало — из карточки: ${g.own.name}.` : ''} Каждый дубль ждёт вашей оценки`;
    save.hidden = !S.b.save.length; save.disabled = Boolean(S.busy);
    let note = ends.querySelector('.bd-note');
    if (!note) ends.prepend(note = el('p', { class: 'bd-note', role: 'status' }));
    note.textContent = S.trouble || g.note; note.hidden = !note.textContent; note.classList.toggle('is-wait', Boolean(S.trouble) || (!g.stop && !g.own));
  }

  // ---- the drawings ----
  function paintGrid(st, chosen) {
    redraw(grid, () => {
      grid.style.setProperty('--columns', st.columns.length);
      setChildren(grid, el('span', {}), st.columns.map(([, words]) => el('span', { class: 'bd-column' }, words)), st.rows.filter(([r]) => !R.cellsOf(S.b, st).filter(x => x.row === r).every(x => x.skip)).map(([r, words]) => [el('span', { class: 'bd-row' }, words), st.columns.map(([k]) => {
        const c = R.cellsOf(S.b, st).find(x => x.row === r && x.column === k);
        return c ? tile(c, c === chosen) : el('span', {});
      })]));
    });
  }
  function tile(c, chosen) {
    const shown = R.seenOf(c, chosen ? S.take : ''), live = c.takes.findLast(t => R.LIVE.has(t.status)), part = live?.progress?.fraction || 0, [words, mood, sign] = R.tileWords(c, chosen ? S.take : '');
    return takesDrop(el.action({ class: `bd-tile ${mood}`, 'data-id': c.id, 'data-side': stage().columns.find(k => k[0] === c.column)?.[1], 'aria-pressed': String(chosen), 'aria-label': `${c.title}: ${words}`, on: () => stand({ cell: c.id }) },
      shown ? picture(shown.files[c.output], 420) : el('span', { class: 'bd-blank' }, icon(c.state === 'off' ? 'minus' : 'plus', 22), el('small', {}, c.state === 'off' ? 'не нужен' : c.lacks.length ? 'ждёт первый вид' : 'нарисовать')),
      c.state !== 'empty' && (c.state !== 'off' || shown) ? badge(words, mood, sign) : null,
      live ? el('span', { class: 'bd-live' }, el('i', { class: 'bd-spin' }), el('span', {}, live.progress?.text || 'Жду очереди'), el('b', {}, part ? `${Math.round(part * 100)} %` : '')) : null), fits('image'), file => bring('image', { file }, giveCell(c.id)));
  }

  // ---- the window with a model ----
  /** What stands in the window: the take, else what it will be made from, so that he sees what he starts. */
  function fileFor(st, c) {
    const t = take(), own = t?.files[c.output], ready = brought();
    if (ready) return { file: ready.file, own: false };
    if (own) return { file: own, own: true };
    const from = Object.values(c.sources).map(s => s.file).find(f => /\.glb$/i.test(f.path)) || (c.state === 'off' && (S.b.inputs.rigged.file || S.b.inputs.model.file));
    return from ? { file: from, own: false } : null;
  }
  function drawingOf(side, row) {
    const from = S.b?.cells[`${row}-${COLUMN[side]}`], shown = from && R.shownOf(from), first = S.b && side === 'front' && row === 'body' ? S.b.inputs.picture.file : null;
    return shown ? app.url(shown.files[from.output].path, 1024) : first ? app.url(first.path, 1024) : '';
  }
  function paintScene(st, c) {
    const f = fileFor(st, c), live = c.takes.findLast(t => R.LIVE.has(t.status));
    if (!f) {
      const from = Object.values(c.sources)[0]?.file;
      join.leave(); face.leave(); test.leave();
      scene.empty(`${c.id}:${from?.sha || ''}:${live ? 'live' : ''}`, el('span', { class: 'bd-wait' }, from ? picture(from, 420) : icon('cube', 40), el('span', {}, live ? 'Делается: модель встанет сюда сама' : c.lacks.length ? `Сначала нужно: ${c.lacks.join(', ')}` : 'Модели ещё нет. По этому рисунку её и сделаем')));
      return;
    }
    const rigged = SOLID.has(st.look) && (f.own || st.look !== 'rig');
    scene.show(f.file, { rigged, plain: st.look === 'face', lit: st.look !== 'test', side: S.looked === st.look ? '' : 'front' }); scene.curtain();
    S.looked = st.look;
    scene.point(st.look === 'model' && f.own ? R.meshPins(R.checkOf(take(), 'character-mesh')?.report) : []);
    if (rigged) dressed();
    seat();
  }
  const stands = f => Boolean(f && scene.view.scene && scene.file.split(':')[0] === (f.file.sha || f.file.path));
  /** A figure with bones stands: on the stage of the skeleton it takes the poses, on the stage of the face its face is played. */
  function dressed() {
    const st = stage(), c = cell(), f = fileFor(st, c), t = take();
    if (!scene.figure || !stands(f)) return;
    if (st.look === 'rig') { proof(); return; }
    if (st.look === 'test') { const own = f.own ? t : null, sheet = own?.files.sheet; test.show(f.file.sha, own?.report || null, sheet ? app.url(sheet.path) : '').catch(e => toast(`Движения не открылись: ${e.message}`, true)); return; }
    scene.pose('rest', 1);
    if (st.look !== 'face') return;
    if (!scene.figure.faces.size) { face.leave(); return; }
    const first = !face.on;
    const made = R.madeWith(S.b, c, t).mirror !== false;
    face.show(f.file.sha, f.own ? t?.report || null : null, S.form[c.id]?.points, { made, now: S.form[c.id]?.mirror ?? made }).then(() => { if (first && face.on) face.near(1.7); }, e => toast(`Лицо не открылось: ${e.message}`, true));
  }
  /** A head stands on its body: it may be moved. */
  function seat() {
    const st = S.b && stage();
    if (st?.look !== 'join') return;
    const c = cell(), f = fileFor(st, c), t = take();
    if (!f?.own || !stands(f)) { join.leave(); return; }
    const report = t.report || null, tall = R.tallOf(S.b);
    join.show({ report, base: R.madeWith(S.b, c, t), form: { ...R.madeWith(S.b, c, t), ...R.formOf(S.b, c, S.form[c.id], t) }, metres: tall && report ? tall / report.height : 1 });
    paintLeft(); paintRight();
  }
  function shoot() {
    const st = S.b && stage(), f = st && fileFor(st, cell());
    if (!f?.own || S.shots.has(f.file.sha) || scene.file.split(':')[0] !== f.file.sha) return;
    const made = scene.shot();
    if (made) { S.shots.set(f.file.sha, made); paintTape(); paintLeft(); }
  }

  // ---- the film of a take beside the film of another one ----
  const filmer = () => S.b.operations[R.SHOW]?.title || '';
  const shows = c => c.takes.some(t => R.checkOf(t, R.SHOW));
  function films(c, t) {
    const { one } = R.besideOf(c, t, S.beside), words = x => `Дубль ${R.nthOf(c, x)}`;
    const film = x => { const { files, report } = R.checkOf(x, R.SHOW); return { src: app.url(files.film.path), sheet: app.url(files.sheet.path), report, words: words(x) }; };
    const mine = R.filmed(t) ? film(t) : { words: t ? words(t) : c.title, wait: R.unfilmed(c, t, filmer()) };
    return [mine, ...(one ? [film(one)] : [])];
  }
  /** Over the window: the figure, its face, or its film. */
  function looks(c) {
    const ways = [['', 'Тело'], ...(test.hasFace ? [['face', 'Лицо']] : []), ...(shows(c) ? [['show', 'Смотр', null, 'Ролик, который программа снимает у каждого дубля одинаково: рядом с прошлым']] : [])];
    return ways.length < 2 ? null : segmented('Что видно', ways, show.on ? 'show' : test.near ? 'face' : '', id => {
      const was = S.film;
      S.film = id === 'show';
      if (S.film !== was) paint();
      if (!S.film && test.on && test.near !== (id === 'face')) test.closer(id === 'face');
    });
  }
  /** Which take stands beside: the one before it, another one, or none. */
  function besides(c, t) {
    const { all, one } = R.besideOf(c, t, S.beside);
    return all.length ? el('label', { class: 'bd-beside' }, 'Рядом', el.dropdown({ on: { change: ev => { S.beside = ev.target.value; paint(); } } }, [...all.map(x => [x.id, `дубль ${R.nthOf(c, x)}`]), ['none', 'ничего']].map(([id, words]) => el.option({ value: id, selected: id === (one?.id || 'none') }, words)))) : null;
  }

  // ---- the proof of a skeleton in poses ----
  const proofOf = () => (stage().look === 'rig' ? R.checkOf(take(), 'character-poses') : null);
  async function proof() {
    const check = proofOf(), file = check?.files?.poses;
    if (!file || S.moves === file.path || !scene.figure) { if (scene.figure && S.moves) turn(S.pose, S.force); return; }
    S.moves = file.path;
    try {
      const moves = await (await fetch(app.url(file.path))).json();
      if (S.moves !== file.path) return;
      scene.moves(moves);
      const worst = R.findings(check.report)[0];
      if (!check.report.poses.some(p => p.id === S.pose)) S.pose = worst?.pose || 'rest';
      turn(S.pose, S.force);
      closeUps(check);
    } catch (e) { S.moves = ''; toast(`Позы не прочитались: ${e.message}`, true); }
  }
  /** The places that were found, photographed close, once the figure stands. */
  function closeUps(check) {
    const list = R.findings(check.report).filter(f => f.at).slice(0, 8);
    if (!list.length || S.closes.has(check.job)) return;
    setTimeout(() => { if (!scene.figure || proofOf()?.job !== check.job) return; const made = scene.close(list); S.closes.set(check.job, Object.fromEntries(list.map((f, i) => [f.part, made[i]]))); paintRight(); }, 120);
  }
  function turn(id, force = S.force) {
    const report = proofOf()?.report, pose = report?.poses.find(p => p.id === id);
    Object.assign(S, { pose: id, force, posed: pose?.title.toLowerCase() || '' });
    scene.pose(id, force);
    scene.point(!pose || force < .99 ? [] : pose.marks.map(m => { const [f] = R.findings({ poses: [{ ...pose, marks: [m] }] }); return { at: m.at, words: f.title, mood: f.mood }; }).slice(0, 5));
    heading.textContent = headOf(stage(), cell());
  }

  // ---- the panel to the left ----
  const part = (words, ...items) => el('section', { class: 'bd-part' }, el('h3', {}, words), items);
  function inputRow(name) {
    const one = S.b.inputs[name], put = giveInput(name), mine = own();
    return takesDrop(el('div', { class: `bd-input is-${one.kind}` }, one.lost ? el('p', { class: 'bd-warn is-bad' }, 'Этого файла больше нет в папке BuildBible: возьмите его снова.') : null,
      one.file ? [one.kind === 'image' ? el.action({ class: 'bd-input-pic', title: 'Открыть картинку целиком', on: () => open(one.file.path) }, picture(one.file, 420, one.title)) : el('span', { class: 'bd-input-file' }, icon('cube', 18), el('span', {}, one.file.name)),
        el('div', { class: 'bd-links' }, link('Заменить', () => pick(one.kind, one.title, put)), link('Убрать', () => act('build_input', { input: name, file: null })))]
        : button(one.kind === 'image' ? 'Выбрать картинку' : one.title, { class: 'is-small', title: one.kind === 'image' ? 'Концепт или любая картинка персонажа. Можно перетащить сюда' : 'Тогда рисунки и сетка не нужны: работа начнётся со следующего шага. Можно перетащить сюда', on: () => pick(one.kind, one.title, put) }, 'plus'), !one.file && mine?.input === name ? link(`Взять ${mine.name} из карточки`, () => takeOwn(mine)) : null), fits(one.kind), file => bring(one.kind, { file }, put));
  }
  function paintLeft() {
    if (!S.b) return;
    const st = stage(), c = cell(), { b } = S;
    once(left, show.ready ? show.stamp : '', () => setChildren(left, brought() && st.look !== 'grid' ? part('Готовая модель', inputRow('model'), inputRow('rigged')) : st.look === 'grid' ? passport() : st.look === 'test' && show.on ? (show.ready ? part('Что показано', show.chapters()) : null) : st.look === 'test' && test.on ? [part('Движения', test.moves(another(c))), ...test.cards().map(([words, node]) => part(words, node))] : st.look === 'rig' ? layers() : st.look === 'face' && face.on ? (face.dots ? face.guide() : face.cards()).map(([words, node]) => part(words, node)) : [parts(st, c), st.look === 'join' ? seated() : null, st.look === 'model' ? part('Уже есть модель', el('p', { class: 'k-note' }, 'Готовую сетку или персонажа со скелетом можно взять сразу.'), inputRow('model'), inputRow('rigged')) : null, wholes(st)], st.look === 'grid' || brought() || (st.look === 'face' && face.dots) ? null : settings(b, c)));
  }
  /** What a character may be made without: one press for all the parts of it. */
  const wholes = st => S.b.parts.filter(p => p.cells.some(id => st.cells.includes(id))).map(p => { const box = el.check({ checked: p.on, disabled: Boolean(S.busy), 'data-part': p.id, on: { change: () => act('build_skip', { cell: p.id, on: !box.checked }) } }); return part('Из чего собирать', el.toggle({}, box, p.title), el('p', { class: 'k-note' }, p.about)); });
  /** One more movement from a file: it is carried onto this skeleton at once. */
  function another(c) {
    const own = S.b.inputs.motion?.file, no = R.refusal(S.b, c), put = async (ref, mine = S.at) => { if (await act('build_input', { input: 'motion', file: ref }, null, mine) && mine === S.at) make(cell()); };
    return takesDrop(el('div', { class: 'bd-input' }, own ? el('p', { class: 'bd-from' }, icon('cube', 16), el('span', {}, own.name), link('Убрать', () => put(null))) : null,
      button(own ? 'Взять другое' : 'Добавить движение', { class: 'is-small bd-add', disabled: Boolean(no || S.busy), title: no || 'Файл GLB с движением другого персонажа: оно переложится на этот скелет. Можно перетащить сюда', on: () => pick('model', 'Движение из файла', put) }, 'plus')), fits('model'), file => bring('model', { file }, put));
  }
  function passport() {
    const { b } = S, about = el.textArea({ rows: 4, maxlength: 400, value: S.about ?? b.about, 'aria-label': 'Как выглядит', placeholder: 'Рост, сложение, цвета, одежда, приметы' }), colours = el('div', { class: 'bd-colours' });
    about.addEventListener('input', () => { S.about = about.value; });
    about.addEventListener('change', () => { S.about = about.value; tell().catch(e => toast(`Описание не записалось: ${e.message}`, true)); });
    const source = b.inputs.picture.file;
    if (source) coloursOf(small(source.path)).then(found => setChildren(colours, found.slice(0, 6).map(c => el('span', {}, el('i', { style: `background:${hex(c)}` }), hex(c)))));
    return [part('Исходник', inputRow('picture')), brought() ? null : wholes(stage()),
      part('Паспорт', b.height ? el('p', { class: 'bd-fact' }, el('span', {}, 'Рост'), typeof b.height === 'number' ? `${number(b.height, 2)} м` : String(b.height)) : null, el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Как выглядит'), about), el('p', { class: 'k-note' }, b.own_about ? 'Эти слова уходят в рисунки тела. Голова рисуется по готовому рисунку.' : source ? 'Рисунки повторяют исходник. Слова из карточки в них не идут, пока вы их не поправите.' : 'Слова из карточки. По ним рисуется первый вид.', b.own_about ? [' ', link('Взять из карточки', () => act('build_about', { text: null }))] : null)),
      source ? part('Палитра', colours) : null, part('Уже есть модель', el('p', { class: 'k-note' }, 'Тогда рисовать не нужно.'), inputRow('model'), inputRow('rigged')), brought() ? null : settings(b, cell())];
  }
  function parts(st, now) {
    const list = R.cellsOf(S.b, st), rows = list.length > 1 || st.look === 'pack' ? list : [], form = R.formOf(S.b, now, S.form[now.id], now === cell() ? take() : null), from = R.sourcesOf(S.b, now, form), left = R.leftOut(S.b, now, form);
    return [rows.length > 1 ? part('Части', rows.map(c => {
      const [words, mood, sign] = R.cellWords(c), t = R.seenOf(c, c === now ? S.take : ''), source = Object.values(c.sources)[0]?.file, report = R.checkOf(t, 'character-mesh')?.report, shot = t && S.shots.get(t.files[c.output].sha);
      return el.action({ class: 'bd-item', 'data-id': c.id, 'aria-pressed': String(c === now), on: () => stand({ cell: c.id }) }, el('span', { class: 'bd-item-pic' }, shot ? el('img', { src: shot, alt: '' }) : source && /\.(png|jpe?g|webp)$/i.test(source.path) ? picture(source, 128) : icon('cube', 22)),
        el('span', { class: 'bd-item-words' }, el('b', {}, c.title), badge(words, mood, sign), report ? el('small', {}, `${number(report.triangles, 0)} треуг.`) : null));
    })) : null, from.length ? part('Из чего', from.map(s => el('p', { class: 'bd-from' }, icon(/\.glb$/i.test(s.file.path) ? 'cube' : 'review', 16), el('span', {}, s.title), s.draft ? el('small', { class: 'is-wait' }, 'ещё не принято') : icon('done', 14))), left ? el('p', { class: 'k-note' }, left) : null) : null];
  }
  function layers() {
    const total = S.layers.reduce((n, l) => n + l.bones.length, 0), all = !S.hidden.size;
    if (!total) return [part('Слои скелета', el('p', { class: 'k-note' }, 'Появятся, когда у персонажа будут кости.')), parts(stage(), cell())];
    return part('Слои скелета', S.layers.map((l, i) => { const on = !l.bones.every(b => S.hidden.has(b)); return el.action({ class: 'bd-layer', 'data-id': l.id, 'aria-pressed': String(on), title: on ? 'Погасить эти кости' : 'Показать эти кости', on: () => { l.bones.forEach(b => (on ? S.hidden.add(b) : S.hidden.delete(b))); scene.light(l.bones, !on); paintLeft(); } },
      icon(on ? 'eye' : 'unseen', 17), el('i', { style: `background:${R.layerColour(i)}` }), el('b', {}, l.title), el('small', {}, String(l.bones.length))); }),
    el('p', { class: 'bd-fact' }, el('span', {}, 'Всего костей'), String(total)), button(all ? 'Погасить все' : 'Показать все', { class: 'is-small', on: () => { const ids = S.layers.flatMap(l => l.bones); ids.forEach(b => (all ? S.hidden.add(b) : S.hidden.delete(b))); scene.light(ids, !all); paintLeft(); } }, all ? 'unseen' : 'eye'));
  }
  /** The pieces of the seated head, each may be put out to see the seam. */
  function seated() {
    const list = join.parts();
    return list ? part('Что видно', el('div', { class: 'bd-layers', on: { 'bd-parts': () => paintLeft() } }, list)) : null;
  }
  /** What the next take is made with. The sliders of a head stand to the right, by its picture. */
  function settings(b, c) {
    const op = b.operations[c.operation], fields = op.fields || {}, form = R.formOf(b, c, S.form[c.id], take()), look = stage().look;
    if (!c.choose.some(f => fields[f]) || op.problem || look === 'join') return null;
    const engines = c.choose.includes('engine') && fields.engine ? enginesOf({ params: { properties: fields } }) : [];
    return part(look === 'grid' ? 'Чем рисовать' : engines.length ? 'Чем делать' : 'Настройки', engines.map(e => el.action({ class: 'bd-engine', 'data-id': e.id, 'aria-pressed': String(e.id === form.engine), title: [e.about, e.price].filter(Boolean).join('\n\n'), on: () => { set(c, { engine: e.id }); paintLeft(); } }, el('b', {}, e.name), el('small', { class: e.price ? 'is-wait' : null }, e.price ? `платно, ${e.price}` : e.where === 'ПК' ? 'на этом ПК' : e.where))),
      c.choose.filter(f => f !== 'engine' && fields[f] && !fields[f].beside && !R.idleField(b, c, form, f)).map(f => asked(c, f, fields[f], form[f])));
  }
  /** One field of the operation in the way that suits it. */
  function asked(c, f, x, value) {
    const way = R.askOf(x), { min, max, whole } = R.limitsOf(x), put = v => set(c, { [f]: v });
    if (way === 'choice') return el('label', { class: 'k-field', title: x.description }, el('span', { class: 'k-label' }, x.title), el.dropdown({ on: { change: ev => put(ev.target.value) } }, x.enum.map(v => el.option({ value: v, selected: v === value }, x.enum_titles?.[v] || v))));
    if (way === 'switch') { const box = el.check({ checked: Boolean(value), on: { change: () => put(box.checked) } }); return el.toggle({ title: x.description }, box, x.title); }
    if (way === 'slide') return slider(x.title, { min, max, step: .05, value: value ?? x.default, zero: x.default, title: x.description, say: v => `${Math.round(v * 100)} %`, change: put });
    if (way !== 'number') return null;
    return el('label', { class: 'k-field', title: x.description }, el('span', { class: 'k-label' }, x.title), el('input', { class: 'k-input', type: 'number', min, max, step: whole ? Math.max(1, 10 ** Math.floor(Math.log10(max || 100) - 2)) : 'any', value: value ?? '', placeholder: 'как в файле',
      on: { change: ev => { const v = Number(String(ev.target.value).replace(',', '.')); if (!ev.target.value || !Number.isFinite(v)) unset(c, f); else put(Math.min(max ?? v, Math.max(min ?? v, whole ? Math.round(v) : v))); paintLeft(); S.fresh?.(); } } }));
  }

  // ---- the row under the window ----
  function paintTape() {
    const st = stage(), c = cell(), now = take(), check = proofOf(), poses = st.look === 'rig' && take()?.files[c.output] ? check?.report?.poses || [] : [], takes = c.takes.length > 1 || (st.look !== 'rig' && c.takes.length);
    const line = st.look === 'face' && face.on && !face.dots ? ['Шкала проверки', () => face.line()] : st.look === 'test' && show.on ? (show.ready ? ['Смотр', () => show.line(besides(c, now))] : null) : st.look === 'test' && test.on ? ['Движение', () => test.line()] : null;
    redraw(headed, () => setChildren(headed, st.look === 'test' && (test.on || show.on) ? looks(c) : null));
    tape.hidden = !poses.length && !takes && !line; body.classList.toggle('is-marking', st.look === 'face' && face.dots);
    if (tape.hidden) return;
    const beside = show.ready ? R.besideOf(c, now, S.beside) : null;
    once(tape, beside ? JSON.stringify([show.stamp, now?.id, beside.one?.id, beside.all.map(x => x.id), c.takes.map(t => [t.id, R.takeWords(t), t.comment, S.shots.has(t.files[c.output]?.sha)])]) : '', () => {
      const at = [...tape.querySelectorAll('.k-slide-row')].map(x => x.scrollLeft);
      setChildren(tape, line ? [el('h3', {}, line[0]), line[1]()] : null, poses.length ? [el('h3', {}, 'Лента поз'), slides(el('div', { class: 'bd-poses' }, poses.map((p, i) => el.action({ class: `bd-pose ${R.poseMood(p)}`, 'data-id': p.id, 'aria-pressed': String(p.id === S.pose), on: () => { turn(p.id, 1); paintTape(); paintRight(); } },
        el('span', { class: 'bd-pose-pic', style: check.files.sheet ? `background-image:url("${app.url(check.files.sheet.path)}");background-size:${poses.length * 100}% 200%;background-position:${poses.length > 1 ? i / (poses.length - 1) * 100 : 0}% 0` : null }), badge('', R.poseMood(p), p.state === 'ok' ? 'done' : 'warn'), el('span', {}, p.title)))), 'Позы')] : null,
      takes ? [el('h3', {}, `Дубли: ${c.title.toLowerCase()}`), slides(el('div', { class: 'bd-takes' }, c.takes.map((t, i) => {
        const file = t.files[c.output], [words, mood, sign] = R.takeWords(t), shot = file && S.shots.get(file.sha);
        return el.action({ class: `bd-take ${mood}`, 'data-id': t.id, 'aria-pressed': String(t.id === now?.id), title: [words, t.comment || t.note].filter(Boolean).join('. '), on: () => stand({ cell: c.id, take: t.id }) },
          el('span', { class: 'bd-take-pic' }, file && c.kind === 'image' ? picture(file, 256) : shot ? el('img', { src: shot, alt: '' }) : icon(t.status === 'failed' ? 'warn' : 'cube', 26)), badge('', mood, sign), el('span', {}, `Дубль ${i + 1}`), el('small', {}, t.given ? 'свой файл' : when(t.at)));
      })), 'Дубли')] : null);
      tape.querySelectorAll('.k-slide-row').forEach((x, i) => { x.scrollLeft = at[i] || 0; });
    });
  }

  // ---- the panel to the right ----
  function paintRight() {
    if (!S.b) return;
    const st = stage(), c = cell(), t = take(), ready = brought();
    if (ready) { redraw(right, () => setChildren(right, passed(st, ready))); return; }
    const [words, mood, sign] = t && (c.state !== 'off' || R.LIVE.has(t.status)) ? R.takeWords(t) : R.cellWords(c);
    redraw(right, () => setChildren(right, el('div', { class: 'bd-right-head' }, el('h2', {}, c.title), badge(words, mood, sign)), facts(st, c, t), R.warnings(S.b, c, t, R.formOf(S.b, c, S.form[c.id], t)).map(([text, look]) => el('p', { class: `bd-warn ${look}` }, text)), t && R.JUDGED.has(t.status) ? verdict(st, c, t) : making(st, c, t)));
  }
  /** The stage is passed by a model he has brought: there is nothing to make or to judge here. */
  function passed(st, file) {
    const next = R.nextStage(S.b, st);
    return [el('div', { class: 'bd-right-head' }, el('h2', {}, st.title), badge('Взято готовое', 'is-done', 'done')), el('p', { class: 'k-note' }, `Этот шаг уже пройден: персонаж собирается из готовой модели «${file.file.name}».`),
      el('div', { class: 'bd-act' }, next ? button(`Дальше: ${next.title}`, { class: 'bd-yes', 'data-id': 'next', on: () => stand({ stage: next.id }) }, 'next') : null, button(st.look === 'grid' ? 'Нарисовать и свои виды' : 'Сделать и здесь', { on: () => { S.draw = st.id; paint(); } }, 'pencil'))];
  }
  function facts(st, c, t) {
    if (st.look === 'grid') {
      const file = t?.files[c.output], source = Object.values(c.sources)[0]?.file || S.b.inputs.picture.file;
      return file || source ? el('div', { class: 'bd-pair' }, source ? el('figure', { class: 'is-small' }, picture(source, 256), el('figcaption', {}, 'Исходник')) : null, file ? el('figure', {}, el.action({ title: 'Открыть картинку целиком', on: () => open(file.path) }, picture(file, 640, c.title)), el('figcaption', {}, `Дубль ${R.nthOf(c, t)}`)) : null) : null;
    }
    if (st.look === 'rig') return found(t);
    if (st.look === 'join') return [seatFacts(c, t), meshFacts(t)];
    if (st.look === 'face') return faceFacts(c, t);
    if (st.look === 'test') return testFacts(c, t);
    if (st.look === 'pack') return packFacts(t);
    const by = R.madeBy(c, t);
    return [by ? el('p', { class: 'k-note' }, by) : null, meshFacts(t)];
  }
  const rows = list => el('dl', {}, list.map(([k, v, look, note]) => [el('dt', {}, k), el('dd', { class: look }, v), note ? el('dd', { class: 'bd-row-note' }, note) : null]));
  const notes = list => (list || []).map(w => el('p', { class: 'bd-warn is-wait' }, w));
  /** How the head sits: the sliders, what was measured, the neck close up. */
  function seatFacts(c, t) {
    const fields = S.b.operations[c.operation].fields || {}, report = t?.report;
    S.sliders = null;
    if (!t?.files[c.output]) return null;
    if (!join.movable) return join.on ? el('p', { class: 'k-note' }, report ? 'В этом файле голова и тело уже одно целое: двигать нечего.' : 'Это свой файл: где в нём кончается голова, программа не знает. Подвинуть можно только голову, которую посадила она сама.') : null;
    const form = { ...R.madeWith(S.b, c, t), ...R.formOf(S.b, c, S.form[c.id], t) };
    S.sliders = joinSliders({ form, fields, cm: report.head_height / (t.params?.size || 1) * join.metres * 100, change: v => set(c, v), reset: () => set(c, Object.fromEntries(R.JOIN.map(([f]) => [f, fields[f].default]))) });
    const sheet = t.files.sheet, close = i => el('span', { class: 'bd-close', style: `background-image:url("${app.url(sheet.path)}");background-position:50% ${i * 100}%` });
    return [el('div', { class: 'bd-seat' }, el('h3', {}, 'Подвинуть голову'), el('p', { class: 'k-note' }, 'Тяните её прямо в окне или ползунками.'), S.sliders),
      el('div', { class: 'bd-facts' }, el('h3', {}, 'Как села'), rows(R.joinRows(report, join.metres)), notes(report.notes), (report.done || []).map(w => el('p', { class: 'k-note' }, w)), sheet ? el.action({ class: 'bd-closes', title: 'Шея вблизи: спереди и сбоку. Открыть весь лист', on: () => open(sheet.path) }, close(0), close(1)) : null)];
  }
  /** What the program has understood of the face, and the face taken to pieces. */
  function faceFacts(c, t) {
    if (!face.on) { const own = t?.files[c.output]; return own && scene.figure ? el('p', { class: 'bd-warn is-wait' }, 'У этой модели нет форм лица: показать мимику нечем.') : null; }
    const r = t?.files[c.output] ? t.report : null, bad = (r?.shapes || []).filter(x => x.state !== 'ok'), moved = Object.keys(S.form[c.id]?.points || {}).length, sure = r && (r.by === 'person' ? ['по вашим точкам', 'is-done'] : r.sure < .5 ? ['неуверенно', 'is-wait'] : ['уверенно', 'is-done']);
    return [r ? el('div', { class: 'bd-facts' }, el('h3', {}, 'Разметка лица'), rows([['Лицо найдено', ...sure], ['Рот', r.open ? 'был открыт' : 'прорезан', ''], ['Форм лица', number(r.shapes.length, 0), ''], ...(bad.length ? [['Стоит проверить', number(bad.length, 0), 'is-wait']] : [])]), notes(r.notes),
      bad.length ? el('div', { class: 'bd-odd' }, bad.slice(0, FEW + 1).map(x => el.action({ class: 'bd-find is-wait', on: () => face.try(x.id) }, icon('warn', 16), el('span', {}, el('b', {}, x.title || R.shapeWords(face.lang, x.id)), el('small', {}, x.note))))) : null,
      t.loose?.includes('points') ? el('p', { class: 'k-note' }, 'Персонаж с тех пор другой, эти точки к нему не подойдут. Сделайте лицо заново, потом поправьте разметку.') : face.canPoint ? button(face.dots ? 'Закончить разметку' : 'Поправить разметку', { class: 'is-small', 'aria-pressed': String(face.dots), title: 'Где программа видит глаза, брови, нос, рот и подбородок. Часть лица можно обвести карандашом, точку — подвинуть', on: () => face.points(!face.dots) }, face.dots ? 'tick' : 'pencil') : null) : null,
    face.dots ? el('p', { class: 'k-note' }, moved ? `Своих точек: ${moved}. Чтобы лицо изменилось, его надо сделать заново.` : 'Точки стоят мимо? Обведите часть лица карандашом или подвиньте точки, потом сделайте лицо заново.') : face.knobs()];
  }
  /** How it moves: what the program has seen, and the moments to look at. */
  function testFacts(c, t) {
    if (show.on) return showFacts(c, t);
    const r = t?.files[c.output] ? t.report : null, all = R.moveFindings(r), told = new Set(['feet', 'skin', 'joints']), strong = test.on ? test.strength() : null;
    return [strong ? el('div', { class: 'bd-knobs' }, el('h3', {}, 'Сила выражения'), strong) : null,
      r ? el('div', { class: 'bd-facts' }, el('h3', {}, 'Как двигается'), rows(R.packRows({ rows: r.rows.map(x => (told.has(x.id) ? { ...x, note: '' } : x)) })), notes(r.notes)) : null,
      finds(all, f => test.visit(f.clip, f.mark)), filmFacts(c, t),
      test.on && !test.hasFace ? el('p', { class: 'bd-warn is-wait' }, 'У этой модели нет форм лица: выражения показать нечем. ', link('К шагу «Лицо»', () => stand({ stage: 'face' }))) : null];
  }
  /** What was found, the worst first; a press shows the moment. */
  const finds = (all, visit) => (all.length ? el('div', { class: 'bd-odd' }, (S.every ? all : all.slice(0, FEW)).map(f => el.action({ class: `bd-find ${f.mood}`, title: 'Показать этот миг', on: () => visit(f) }, icon('warn', 16), el('span', {}, el('b', {}, f.title), el('small', {}, f.note)))), all.length > FEW ? link(S.every ? 'Только главное' : `Ещё ${all.length - FEW}`, () => { S.every = !S.every; paintRight(); }) : null) : null);
  /** The film is there, on its way, or it did not come out. */
  function filmFacts(c, t) {
    const check = R.checkOf(t, R.SHOW);
    return !check ? null : check.report ? button(R.besideOf(c, t, S.beside).one ? 'Сравнить с другим дублем' : 'Посмотреть ролик смотра', { class: 'is-small', 'data-id': 'show', title: 'Оборот, позы, шаг и бег, лицо, звуки речи и предмет в руке одним роликом', on: () => { S.film = true; paint(); } }, 'play') : unseen(t, R.SHOW, check, filmer(), 'Снимаю смотр…');
  }
  /** The film: what is clean, what is not, and what has become worse since the other take. */
  function showFacts(c, t) {
    const check = R.checkOf(t, R.SHOW), { one } = R.besideOf(c, t, S.beside);
    if (!check?.report) return check ? unseen(t, R.SHOW, check, filmer(), 'Снимаю смотр…') : null;
    return [el('div', { class: 'bd-facts' }, el('h3', {}, 'Что видно в ролике'), rows(R.showRows(check.report, one && R.checkOf(one, R.SHOW).report, one ? `дубле ${R.nthOf(c, one)}` : '')), notes(check.report.notes)), finds(R.showFindings(check.report), f => show.go(f.mark.at, true))];
  }
  function packFacts(t) {
    const r = t?.report;
    if (!r) return null;
    return el('div', { class: 'bd-facts' }, el('div', { class: 'bd-away' }, R.away(S.b.name, t.files).map(f => el('a', { class: 'k-btn is-small', href: app.project.url(rootOf(f.path), pathOf(f.path), `&save=${encodeURIComponent(f.name)}`), download: f.name, title: f.about }, icon('down'), f.words))),
      el('h3', {}, 'Файл открыт заново и сверен'), rows(R.packRows(r)), r.done?.length ? [el('h3', {}, 'Что сделано'), el('ul', { class: 'bd-done' }, r.done.map(w => el('li', {}, w)))] : null);
  }
  /** A look of the program without a report: it is under way, or it has ended with nothing and may be asked for again. */
  function unseen(t, id, check, what, live) {
    const { words, bad } = R.lookWords(check, what, live), c = cell();
    return el('p', { class: bad ? 'bd-warn is-bad' : 'k-note', role: 'status' }, words, bad ? [' ', link('Осмотреть ещё раз', () => act('build_check', { cell: c.id, take: t.id, check: id }))] : null);
  }
  function meshFacts(t) {
    const check = R.checkOf(t, 'character-mesh');
    if (!check) return null;
    if (!check.report) return unseen(t, 'character-mesh', check, 'Осмотр сетки', 'Осматриваю сетку…');
    const pins = R.meshPins(check.report);
    return el('div', { class: 'bd-facts' }, el('h3', {}, 'Осмотр сетки'), rows(R.meshRows(check.report)), check.report.wrong.map(w => el('p', { class: 'k-note' }, w)),
      pins.length ? button('Показать самое крупное', { class: 'is-small', on: () => scene.near(pins[0].at) }, 'eye') : null);
  }
  function found(t) {
    const check = R.checkOf(t, 'character-poses');
    if (!t?.files.rigged_glb) return null;
    if (!check) return el('p', { class: 'k-note' }, 'В позах программа пробует последние дубли и тот, что идёт дальше. Этот не пробовала.');
    if (!check.report) return unseen(t, 'character-poses', check, 'Проба в позах', 'Ставлю в позы…');
    const all = R.findings(check.report), list = S.every ? all : all.slice(0, FEW), closes = S.closes.get(check.job) || {}, good = check.report.poses.filter(p => p.state === 'ok').length, said = el('span', { class: 'k-said' }, `${Math.round(S.force * 100)} %`);
    const force = el.range({ min: 0, max: 100, value: S.force * 100, 'aria-label': 'Сила позы' });
    force.style.setProperty('--b', `${S.force * 100}%`);
    force.addEventListener('input', () => { said.textContent = `${force.value} %`; force.style.setProperty('--b', `${force.value}%`); turn(S.pose, force.value / 100); });
    return el('div', { class: 'bd-found' }, el('h3', {}, 'Что нашлось'), check.report.skeleton.wrong.map(w => el('p', { class: 'bd-warn is-bad' }, w)), list.map(f => el.action({ class: `bd-find ${f.mood}`, 'data-id': f.part, title: f.poses.length > 1 ? `Позы: ${f.poses.join(', ').toLowerCase()}` : null, on: () => { turn(f.pose, 1); scene.near(f.at); paintTape(); } },
      closes[f.part] ? el('img', { src: closes[f.part], alt: '' }) : el('span', { class: 'bd-find-none' }, icon('warn', 20)), el('span', {}, el('b', {}, f.title), el('small', {}, `${f.posed}: ${f.note}`)))),
    all.length > FEW ? link(S.every ? 'Только главное' : `Ещё ${all.length - FEW}, слабее`, () => { S.every = !S.every; paintRight(); }) : null,
    good ? el('p', { class: 'bd-find is-done' }, icon('done', 18), el('span', {}, el('b', {}, `Чисто: ${good} из ${check.report.poses.length}`), el('small', {}, check.report.poses.filter(p => p.state === 'ok').map(p => p.title.toLowerCase()).join(', ')))) : null,
    el('label', { class: 'k-field k-slider' }, el('span', { class: 'k-label' }, 'Сила позы', said), force));
  }
  /** The word of the person: what to look at, his remark, «Принять» and «Переделать». */
  function verdict(st, c, t) {
    const wrong = S.wrong[t.id] || [], text = el.textArea({ rows: 3, maxlength: 2000, value: S.words[t.id] || '', placeholder: c.remark ? 'Что исправить: эти слова уйдут в новый рисунок' : 'Что не так', 'aria-label': 'Замечание' }), next = R.nextStage(S.b, st);
    const yes = t.status === 'approved' ? null : button(R.say(st.look, 'yes'), { class: 'bd-yes', 'data-id': 'yes', disabled: Boolean(S.busy), on: () => judge(c, t, 'approved') }, 'tick');
    text.addEventListener('input', () => { S.words[t.id] = text.value; });
    return [needless(c), el('div', { class: 'bd-judge' }, c.look.length ? [el('h3', {}, 'Что проверить'), el('ul', { class: 'bd-looks' }, c.look.map(w => el('li', {}, el.action({ 'data-id': w, 'aria-pressed': String(wrong.includes(w)), title: 'Не так? Нажмите: уйдёт в замечание', on: () => { S.wrong[t.id] = wrong.includes(w) ? wrong.filter(x => x !== w) : [...wrong, w]; paintRight(); } }, icon(wrong.includes(w) ? 'close' : 'tick', 15), w))))] : null,
      t.comment ? el('p', { class: 'bd-said' }, `Ваше замечание: ${t.comment}`) : null, t.note ? el('p', { class: 'k-note' }, t.note) : null,
      el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Замечание'), text),
      other(c)), el('div', { class: 'bd-act' }, ...anew(st, c, t), yes, t.status === 'approved' && next ? button(`Дальше: ${next.title}`, { class: 'bd-yes', 'data-id': 'next', on: () => stand({ stage: next.id }) }, 'next') : null,
        button(R.say(st.look, 'again'), { class: 'bd-again', disabled: Boolean(S.busy || R.refusal(S.b, c)), title: R.refusal(S.b, c) || 'Этот дубль останется в ленте, рядом встанет новый', on: () => judge(c, t, 'rejected') }, 'refresh'))];
  }
  /** Why a part with takes in it gives nothing to the next ones. */
  function needless(c) {
    if (c.state !== 'off') return null;
    const { model, rigged } = S.b.inputs;
    return el('p', { class: 'bd-warn' }, c.skip ? 'Вы отметили, что эта часть не нужна: дальше она не идёт.' : model.file || rigged.file ? 'Дальше идёт готовая модель, вы дали её позже. Примите этот дубль, и пойдёт он.' : 'Не нужно: персонаж делается одной сеткой.');
  }
  /** He has set the next take otherwise: it is made at a press, and there is nothing to accept until then. */
  function anew(st, c, t) {
    const go = button('', { class: 'bd-yes', on: () => make(c) }, 'bolt'), back = link('Вернуть, как было', () => { unset(c); seat(); dressed(); paintLeft(); paintRight(); });
    S.fresh = () => {
      const now = R.asked(S.b, c, t, S.form[c.id]), others = right.querySelectorAll('.bd-act > :is([data-id="yes"], [data-id="next"], .bd-again)');
      go.hidden = back.hidden = !now.length; go.disabled = Boolean(S.busy || R.refusal(S.b, c)); relabel(go, R.sayAnew(st.look, now, S.form[c.id]), 'bolt');
      others.forEach(b => { b.hidden = now.length > 0; });
      right.classList.toggle('is-moved', now.length > 0);
    };
    queueMicrotask(() => S.fresh?.());
    return [go, back];
  }
  const other = c => el('div', { class: 'bd-links' }, link('Дать свой файл', () => pick(c.kind, c.title, giveCell(c.id))), c.skip || (!c.takes.length && (!c.must || stage().look === 'grid')) ? link(c.skip ? 'Всё-таки нужно' : 'Эта часть не нужна', () => act('build_skip', { cell: c.id, on: !c.skip })) : null);
  /** No take to judge: it is made, or it may be. */
  function making(st, c, t) {
    if (t && R.LIVE.has(t.status)) {
      const p = t.progress || {};
      return el('div', { class: 'bd-judge' }, el('p', { class: 'k-note', role: 'status' }, p.text || 'Жду очереди'), el('span', { class: 'k-job-line' }, el('i', { style: `width:${(p.fraction || 0) * 100}%` })), button('Остановить', { disabled: Boolean(S.busy), on: () => act('build_stop', { cell: c.id }) }, 'close'));
    }
    const no = R.refusal(S.b, c), off = c.state === 'off' && !c.skip;
    return [el('div', { class: 'bd-judge' }, off ? el('p', { class: 'k-note' }, S.b.inputs.model.file || S.b.inputs.rigged.file ? 'Не нужно: готовая модель уже взята. Можно сделать и свою.' : 'Не нужно: персонаж делается одной сеткой.') : null, no ? el('p', { class: 'k-note' }, no) : null, other(c)),
      el('div', { class: 'bd-act' }, button(t?.status === 'failed' ? 'Попробовать ещё раз' : R.say(st.look, 'make'), { class: off ? '' : 'bd-yes', disabled: Boolean(no || S.busy), on: () => make(c) }, 'bolt'))];
  }

  return {
    node, read,
    async open(name, at = {}) {
      clearTimeout(S.timer); quiet(); scene.clear();
      Object.assign(S, { at: { name, title: at.title || '' }, trouble: '', tied: {}, name, title: at.title || '', b: null, media: [], parts: [], stage: at.stage || '', cell: at.cell || '', take: '', words: {}, wrong: {}, form: {}, busy: '', pose: '', force: 1, moves: '', draw: '', film: false, beside: '', layers: [], about: undefined });
      S.hidden.clear();
      relabel(back, at.title || 'Досье', 'back');
      body.hidden = ends.hidden = true; none.hidden = false; title.textContent = 'Сборка'; under.textContent = ''; setChildren(none, 'Открываю сборку…'); setChildren(strip); setChildren(foot);
      app.keep('build', { name, stage: S.stage, cell: S.cell });
      const mine = S.at;
      app.act('open', { name }).then(got => { if (S.at === mine) { mine.title = got.card.name; S.media = got.card.media; S.parts = got.kit.parts; relabel(back, got.card.name, 'back'); paint(); } }, () => { /* the window that chooses a file then has only this computer */ });
      await read();
    },
    clear() { S.turn += 1; clearTimeout(S.timer); quiet(); Object.assign(S, { at: null, name: '', b: null }); scene.clear(); app.keep('build', null); },
  };
}
