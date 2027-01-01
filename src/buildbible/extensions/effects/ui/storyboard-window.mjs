// «Из раскадровки»: a picture with effects drawn frame by frame is chosen, its rows come alive in a list, and the wanted ones become effects.
// A sheet on nothing keeps its frames as they are drawn; everything else gets rid of its ground first.
import { button, count, el, setChildren, slider, toast, windowOf } from '/static/kit/kit.mjs';
import { readEffect } from './effect.mjs';
import { FORMAT } from './format.mjs';
import { buildOf, cutClear, cutRow, effectFrom, evenFrames, fileOf, framesIn, gridOn, isClear, LIVE, sheetFrom, storyOf } from './storyboard.mjs';
import { sheetNamed } from './motion.mjs';

const SMALL = 112, SIDE = 512, FITS = /\.(png|webp|jpe?g)$/i, MOST = FORMAT.flow.params.sheet.count[1];   // frames in one effect
const later = () => new Promise(done => { setTimeout(done, 0); });

export function storyboardWindow(app, given = null) {
  const state = { image: null, url: '', places: null, rows: [], turn: 0, busy: false, title: '', clear: false };
  const file = el.file({ accept: '.png,.webp,.jpg,.jpeg,image/png,image/webp,image/jpeg', hidden: true }); file.addEventListener('change', () => { if (file.files[0]) take(file.files[0]); file.value = ''; });
  const pick = button('Выбрать картинку', { on: () => file.click() }, 'folder'), said = el('p', { class: 'ef-story-said', role: 'status' });
  const number = (words, value, most) => { const box = el.textBox({ class: 'ef-num', type: 'number', min: 1, max: most, step: 1, value, 'aria-label': words, on: { change: () => { box.value = Math.max(1, Math.min(most, Math.round(Number(box.value)) || 1)); byHand(); } } }); return box; };
  const columns = number('Кадров в ряду', 8, 32), rows = number('Рядов', 1, 32);
  const how = el.dropdown({ 'aria-label': 'Что на листе', on: { change: () => list() } }, [['whole', 'Весь лист — один эффект'], ['frames', 'Каждый ряд — свой эффект'], ['apart', 'Отдельные картинки']].map(([id, words]) => el.option({ value: id }, words)));
  const play = el.dropdown({ on: { change: () => { played(); lasts(); } } }, [['drawn', 'Рисованный: кадр за кадром'], ['flow', 'Живой: кадры перетекают']].map(([id, words]) => el.option({ value: id }, words)));
  const live = el.dropdown({ 'aria-label': 'Живые частицы сверху' }, LIVE.map(([id, words]) => el.option({ value: id }, words))); live.value = 'auto';
  let seconds = 1.6, dense = 0.9, own = false;   // ``own`` — the length was set by hand
  const long = slider('Длится', { min: 0.3, max: 5, step: 0.1, value: seconds, say: v => `${v.toLocaleString('ru-RU')} с`, change: v => { seconds = v; own = true; } });
  const solid = slider('Плотность тел', { min: 0, max: 1, step: 0.05, value: dense, say: v => `${Math.round(v * 100)} %`, title: 'Больше — дым и камни непрозрачны, меньше — всё просвечивает', change: v => { dense = v; } }); solid.addEventListener('change', () => list());
  const plan = el('canvas', { class: 'ef-story-plan', 'aria-label': 'Найденные кадры' }), found = el('ul', { class: 'ef-story-rows', 'aria-label': 'Ряды' });
  const make = button('Сделать эффекты', { class: 'is-yes', disabled: true, on: () => create() }, 'spark'), all = button('Снять все', { class: 'is-small', on: () => { const on = state.rows.some(r => r.on); for (const r of state.rows) { r.on = !on; r.check.checked = r.on; } tell(); } });
  const grid = el('div', { class: 'ef-story-grid' }, el('label', {}, 'Кадров в ряду', columns), el('label', {}, 'Рядов', rows), how);
  const options = el('div', { class: 'ef-story-options' }, el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Как играет'), play), long, solid, el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Живые частицы сверху'), live)), work = el('div', { class: 'ef-story-work', hidden: true }, el('div', { class: 'ef-story-left' }, plan, grid, options), el('div', { class: 'ef-story-right' }, found));
  const dialog = windowOf('Эффекты из раскадровки', [el('div', { class: 'ef-story-head' }, el.note({}, 'Нужна картинка, где эффект нарисован по кадрам: кадры в ряд, эффекты друг под другом. Фон уберётся. Лист на прозрачном фоне берётся как есть, кадры могут быть широкими и высокими.'), pick, file), work, el('div', { class: 'ef-story-foot' }, all, said, make)],
    { class: 'ef-story', shut: () => { state.turn += 1; cancelAnimationFrame(playing); if (state.url) URL.revokeObjectURL(state.url); } });
  dialog.addEventListener('dragover', ev => { if (ev.dataTransfer.types.includes('Files')) ev.preventDefault(); });
  dialog.addEventListener('drop', ev => { const f = [...ev.dataTransfer.files].find(one => FITS.test(one.name)); if (f) { ev.preventDefault(); take(f); } });
  all.hidden = true;

  function tell(words = '') {
    const n = state.rows.filter(r => r.on).length, apart = how.value === 'apart', all_ = how.value === 'whole' && state.places ? state.places.columns.length * state.places.rows.length : 0;
    said.textContent = words || (all_ > MOST ? `На листе ${count(all_, 'кадр', 'кадра', 'кадров')}, а в одном эффекте помещается ${MOST}. Поправь сетку или сделай каждый ряд своим эффектом` : state.rows.length ? `Выбрано: ${apart ? count(n, 'ряд картинок', 'ряда картинок', 'рядов картинок') : count(n, 'эффект', 'эффекта', 'эффектов')}` : '');
    make.disabled = state.busy || !n || all_ > MOST; make.lastChild.textContent = apart ? 'Взять картинки' : n > 1 ? 'Сделать эффекты' : 'Сделать эффект'; all.textContent = state.rows.some(r => r.on) ? 'Снять все' : 'Выбрать все'; all.hidden = state.rows.length < 2;
  }
  async function take(f) {
    if (state.busy) return;
    const mine = state.turn += 1, image = new Image(), url = URL.createObjectURL(f);
    setChildren(found); state.rows = []; tell('Читаю картинку…');
    try { image.src = url; await image.decode(); } catch { URL.revokeObjectURL(url); tell(`«${f.name}» не открылась: нужна картинка PNG, WebP или JPG`); return; }
    if (mine !== state.turn) { URL.revokeObjectURL(url); return; }
    if (state.url) URL.revokeObjectURL(state.url);
    Object.assign(state, { image, url, title: f.name.replace(FITS, '') }); work.hidden = false; pick.lastChild.textContent = 'Другая картинка';
    tell('Ищу кадры…'); await later();
    state.clear = isClear(image); solid.hidden = state.clear; own = false;
    const said_ = state.clear ? sheetNamed(f.name) || gridOn(image) : null;
    play.value = state.clear ? 'drawn' : 'flow'; how.value = state.clear && said_.rows > 1 ? 'whole' : 'frames'; state.places = state.clear ? evenFrames(said_.columns, said_.rows) : framesIn(image); played();
    if (state.places) { columns.value = state.places.columns.length; rows.value = state.places.rows.length; list(); } else { byHand(); tell('Рамок вокруг кадров нет: укажи, сколько кадров в ряду и сколько рядов'); }
  }
  /** A cartoon lives by its drawings alone, twelve of them in a second; flowing frames take living particles over them. */
  const played = () => { live.value = play.value === 'drawn' ? 'none' : 'auto'; };
  function lasts() {
    if (own || !state.places) return;
    const { columns: across, rows: down } = state.places, many = across.length * (how.value === 'whole' ? down.length : 1);
    seconds = play.value === 'drawn' ? Math.min(5, Math.max(0.3, Math.round(many / 1.2) / 10)) : 1.6; long.set(seconds);
  }
  function byHand() { if (!state.image) return; state.places = evenFrames(Number(columns.value), Number(rows.value)); list(); }
  function drawPlan() {
    const { image, places } = state, w = plan.width = 520, h = plan.height = Math.round(w * image.height / image.width), c = plan.getContext('2d');
    c.drawImage(image, 0, 0, w, h); c.lineWidth = 2;
    places.rows.forEach(([a, b], i) => { c.strokeStyle = state.rows[how.value === 'whole' ? 0 : i]?.on ? '#7ee0a8' : 'rgba(255,255,255,.35)'; for (const [l, r] of places.columns) c.strokeRect(l * w, a * h, (r - l) * w, (b - a) * h); });
  }
  plan.addEventListener('click', ev => { const box = plan.getBoundingClientRect(), y = (ev.clientY - box.top) / box.height, at = state.places?.rows.findIndex(([a, b]) => y >= a && y <= b), r = state.rows[how.value === 'whole' && at >= 0 ? 0 : at]; if (r) { r.on = !r.on; r.check.checked = r.on; drawPlan(); tell(); } });

  async function list() {
    if (!state.image || !state.places) return;
    const mine = state.turn += 1, was = state.rows, whole = how.value === 'whole', many = whole ? 1 : state.places.rows.length; lasts();
    state.rows = Array.from({ length: many }, (_, i) => {
      const r = { on: was[i]?.on ?? true, row: whole ? null : i, sheet: null }; r.name = el.textBox({ class: 'k-input', value: was[i]?.name.value || `${many > 1 ? 'Эффект' : state.title || 'Эффект'}${many > 1 ? ` ${i + 1}` : ''}`, 'aria-label': `Название ряда ${i + 1}`, maxlength: 80 });
      r.check = el.check({ checked: r.on, 'aria-label': `Взять ряд ${i + 1}`, on: { change: () => { r.on = r.check.checked; drawPlan(); tell(); } } }); r.canvas = el('canvas', { class: 'ef-story-live', width: SMALL, height: SMALL, 'aria-hidden': 'true' }); return r;
    });
    setChildren(found, state.rows.map(r => el('li', {}, r.check, r.canvas, r.name))); drawPlan(); tell();
    if (whole && state.places.columns.length * state.places.rows.length > MOST) return;
    for (const r of state.rows) { await later(); if (mine !== state.turn) return; const frames = framesOf(r.row, SMALL); r.sheet = sheetFrom(frames); r.build = { ...buildOf(frames.length), w: frames[0].width, h: frames[0].height }; }
  }
  /** The frames of a row, or of every row when the whole sheet is one effect. */
  function framesOf(row, side) {
    if (state.clear) return cutClear(state.image, state.places, row, { side });
    return (row === null ? state.places.rows.map((_, i) => i) : [row]).flatMap(i => cutRow(state.image, state.places, i, { side, dense }));
  }
  let playing = requestAnimationFrame(function live_(now) {
    playing = requestAnimationFrame(live_);
    for (const r of state.rows) if (r.sheet) { const { columns: n, count: many, w, h } = r.build, i = Math.floor(now / 1000 / seconds * many) % many, c = r.canvas.getContext('2d'); if (r.shown === i) continue; r.shown = i; c.clearRect(0, 0, SMALL, SMALL); c.drawImage(r.sheet, (i % n) * w, Math.floor(i / n) * h, w, h, (SMALL - w) / 2, (SMALL - h) / 2, w, h); }
  });

  const keep = async (sheet, name, build = null) => app.act('add_picture', { asset: (await app.project.upload(new File([await fileOf(sheet)], `${name.replace(/[\\/:*?"<>|]/g, ' ').trim() || 'effect'}${build ? ` ${build.columns}x${build.rows}` : ''}.webp`, { type: 'image/webp' }))).split('@')[0], title: name });
  async function create() {
    const wanted = state.rows.filter(r => r.on), apart = how.value === 'apart', mine = state.turn, gone = () => mine !== state.turn; let last = '', done = 0;   // ``gone`` — the window was closed in the middle
    state.busy = true; pick.disabled = true; work.inert = true;
    try {
      for (const r of wanted) {
        if (gone()) break;
        const name = r.name.value.trim() || `Эффект ${(r.row ?? 0) + 1}`; tell(`Делаю «${name}», ${done + 1} из ${wanted.length}…`); await later();
        const frames = framesOf(r.row, state.clear ? 1024 : SIDE);
        if (apart) for (r.kept ??= 0; r.kept < frames.length && !gone(); r.kept += 1) await keep(sheetFrom([frames[r.kept]]), `${name}, ${r.kept + 1}`);
        else {
          const story = storyOf(frames), picture = await keep(sheetFrom(frames), name, buildOf(frames.length)), effect = readEffect(effectFrom({ asset: picture.path, title: name, story, seconds, drawn: play.value === 'drawn', live: live.value }));
          last = (await app.act('save', { title: name, effect, name: '', home: '' })).key;
        }
        done += 1; r.on = r.check.checked = false;   // what is made is not made again after a failure
      }
      const left = gone(); state.busy = false; if (!left) dialog.close();
      await app.load(); if (!done) return;
      toast(apart ? 'Картинки добавлены' : `В библиотеке: ${count(done, 'новый эффект', 'новых эффекта', 'новых эффектов')}`);
      if (last && !left) await app.openAside(last);
    } catch (e) { if (gone()) toast(e.message, true); state.busy = false; pick.disabled = false; work.inert = false; tell(`${done ? `Готово: ${done} из ${wanted.length}. ` : ''}${e.message}`); if (done) app.load(); }
  }
  if (given) take(given);
  return dialog;
}
