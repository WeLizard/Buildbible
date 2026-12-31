import { el as controls } from '../dom.mjs';
// Lazy dialog for the Edit workspace. Every preview has its own layer array.
import { newDoc } from './doc.mjs';
import { guessRate, sourceOf } from './take.mjs';
import { blendDonorTime, blendMotion } from './motion-blend.mjs';
import { drawFigure, sampleFigure } from './motion-figure.mjs';
import { solvePoints } from './point-solve.mjs';

const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
const JOINTS = {
  armL: ['Левый локоть', 'Левая кисть'], armR: ['Правый локоть', 'Правая кисть'],
  legL: ['Левое колено', 'Левая стопа'], legR: ['Правое колено', 'Правая стопа'],
};
const jointKey = p => p.limb + ':' + p.joint;
const edges = ['Начало', 'Пик', 'Конец'];

export function openBlend({ bench: B, el, press, host, fps, duration, read, dispose, files, commit }) {
  const { perf, doc, sources } = B, rate = fps(), end = duration(), last = Math.round(end * rate);
  const items = new Map(), choices = new Map();
  const dialog = el('dialog', { class: 'bn-mix', 'aria-label': 'Смешать движения' });
  const button = (label, action) => press(label, action);
  const row = (...children) => el('div', { class: 'mix-row' }, ...children);
  const line = (label, control) => el('label', { class: 'mix-field' }, label, control);
  const message = el('p', { class: 'mix-note', role: 'status' });
  function note(text, error = false) { message.textContent = text; message.classList.toggle('bad', error); }
  const search = controls.search({ placeholder: 'Имя или папка', 'aria-label': 'Поиск движения' });
  const list = el('select', { 'aria-label': 'Файл движения' });
  const clips = el('select', { 'aria-label': 'Движение файла' });
  const inputs = name => edges.map(edge => el('input', { type: 'number', min: 0, step: 1, 'aria-label': name + ' · ' + edge }));
  const main = inputs('Основа'), other = inputs('Второй клип');
  const strength = el('input', { type: 'range', min: 1, max: 100, value: 60, 'aria-label': 'Доля второго клипа' });
  const ratio = el('output'), baseTitle = el('span'), donorTitle = el('span');
  const time = el('input', { type: 'range', min: 0, max: last, value: Math.round(B.t * rate), 'aria-label': 'Кадр смешивания' });
  const angle = el('input', { type: 'range', min: -180, max: 180, value: perf.front.z < 0 ? 180 : 0, 'aria-label': 'Ракурс схемы' });
  const viewLabel = el('span', {}, 'Ракурс ' + angle.value + '°');
  const run = button('Проиграть', play), peak = button('К пику', toPeak), point = el('select', { 'aria-label': 'Сустав для доводки' });
  const clear = button('Убрать доводку', clearMarks);
  const recalc = press('Предпросмотр', calculate), apply = press('Применить слоем', save, { cls: 'is-main' });
  const canvas = () => el('canvas', { width: 440, height: 520 });
  const left = canvas(), middle = canvas(), right = canvas();
  const stage = (heading, label, body) => el('figure', {}, el('figcaption', {}, el('b', {}, heading), label), body);
  const resultTitle = el('span');
  const parts = perf.rig.parts.filter(p => p.id !== 'root' && p.bones.length).map(p => {
    const box = el('input', { type: 'checkbox', value: p.id, checked: p.id === B.part });
    choices.set(p.id, box);
    return el('label', {}, box, p.title || p.id);
  });
  const second = newDoc(), targets = new Map();
  let file, clip, source, donorFps, sourceSet, generation = 0, trial, mixed, changes, alignment, drawing;
  let timer = 0, drag = null, markYaw = null, busy = false;
  const previous = JSON.stringify(doc);
  function fresh() { return B.doc === doc && B.perf === perf && B.sources === sources && previous === JSON.stringify(doc); }
  function showRatio() { ratio.value = strength.value + '% второго · ' + (100 - strength.value) + '% основы'; }
  function fields(row, frames, values) {
    row.forEach((field, i) => { field.max = frames; field.value = values[i]; });
  }
  function defaults(n, centre, hz) {
    const r = Math.min(Math.floor(n / 2), Math.max(2, Math.round(hz * 0.4)));
    const k = clamp(centre, 1, n - 1);
    return [Math.max(0, k - r), k, Math.min(n, k + r)];
  }
  const anchor = Math.round(B.t * rate);
  const range = B.range?.map(t => Math.round(t * rate));
  fields(main, last, range && range[1] - range[0] >= 2
    ? [range[0], anchor > range[0] && anchor < range[1] ? anchor : Math.round((range[0] + range[1]) / 2), range[1]]
    : defaults(last, anchor > 0 && anchor < last ? anchor : Math.round(last / 2), rate));
  const groups = el('div', { class: 'mix-grid' }, el('small', {}, 'Кадры с 0'), edges.map(k => el('small', {}, k)),
    el('b', {}, 'Основа'), main, el('b', {}, 'Второй'), other);
  const tools = el('aside', {}, el('h3', {}, 'Второе движение'), search, list,
    row(button('Загрузить клип', load), clips),
    el('h3', {}, 'Совмещение по времени'), groups,
    el('h3', {}, 'Части тела'), el('div', { class: 'mix-parts' }, parts),
    line(ratio, strength), message, row(recalc, apply));
  const body = el('section', {},
    el('div', { class: 'mix-views' }, stage('Основа', baseTitle, left), stage('Смесь', resultTitle, middle), stage('Второй клип', donorTitle, right)),
    row(run, time, peak), row(line(viewLabel, angle), point, clear),
    el('small', {}, 'На пике перетащи золотую точку в центре. Ручная доводка добавится ещё одним слоем.'));
  dialog.append(el('link', { rel: 'stylesheet', href: new URL('./motion-blend.css', import.meta.url).href }),
    el('header', {}, el('h2', {}, 'Смешать движения'), el('span', {}, B.baseFile.name + ' · ' + rate + ' кадр/с'), button('Закрыть', () => dialog.close())), body, tools);
  host.append(dialog);
  function release(f) {
    if (f && f !== B.file && f !== B.baseFile && B.files.get(f.key) !== f) dispose(f.root);
  }
  dialog.onclose = () => { ++generation; stop(); release(file); dialog.remove(); };
  dialog.showModal();
  function find() {
    const q = search.value.toLowerCase(), seen = list.value;
    items.clear();
    for (const f of files()) if (f.path.toLowerCase().includes(q)) items.set(f.source + ':' + f.path, f);
    list.replaceChildren(...Array.from(items, ([key, f]) => el('option', { value: key, title: f.path }, f.path)));
    if (items.has(seen)) list.value = seen;
    if (list.value) list.title = items.get(list.value).path;
  }
  function referencePoses() {
    if (!dialog.open || !fresh()) return;
    const view = { yaw: +angle.value, height: perf.height };
    try {
      if (main[1].value && main[1].checkValidity()) {
        drawFigure(left, sampleFigure(perf, doc, sources, Math.min(end, +main[1].value / rate)), { ...view, ink: '#77aedd' });
      }
      if (source && other[1].value && other[1].checkValidity()) {
        const t = Math.min(source.duration, +other[1].value / donorFps);
        drawFigure(right, sampleFigure(perf, second, sourceSet, t, true), { ...view, ink: '#eeba77' });
      }
    } catch (e) { note(e.message, true); }
    finally { perf.pose(B.t, doc, sources); }
  }
  function discard() {
    stop(); drag = null; targets.clear(); markYaw = null; trial = mixed = changes = alignment = drawing = null;
    apply.disabled = run.disabled = peak.disabled = time.disabled = clear.disabled = point.disabled = true;
    recalc.disabled = !source || busy;
    for (const c of [left, middle, right]) c.getContext('2d').clearRect(0, 0, c.width, c.height);
    resultTitle.textContent = '';
    middle.classList.remove('can-move');
    referencePoses();
    if (source) note('Проверь отрезки и выбери части тела. Доли относятся к вращению костей на пике.');
  }
  function chooseClip() {
    source = null; clip = file?.clips[+clips.value]; discard();
    if (!clip) { note('В файле нет движений.', true); return; }
    try {
      source = sourceOf(perf.T, B, file, clip);
      sourceSet = { base: source, strips: new Map(), face: null };
      donorFps = guessRate(clip);
      const n = Math.round(source.duration * donorFps);
      fields(other, n, defaults(n, Math.round(n / 2), donorFps));
      donorTitle.textContent = file.name + ' · ' + donorFps + ' кадр/с';
      donorTitle.title = file.path;
      discard();
    } catch (e) { note(e.message, true); }
  }
  function unselect() {
    generation++; busy = false; release(file); file = clip = source = sourceSet = null;
    clips.replaceChildren(); clips.disabled = true; donorTitle.textContent = '';
    other.forEach(f => { f.value = ''; f.disabled = true; });
    discard(); note(items.size ? 'Загрузи второе движение. Исходный клип останется в сцене.' : 'Файлов по запросу нет.');
  }
  async function load() {
    const f = items.get(list.value);
    if (!f || busy) return;
    unselect();
    const id = generation;
    busy = true; note('Читаю движение…');
    try {
      const loaded = await read(f.source, f.path);
      if (id !== generation || !dialog.open) { release(loaded); return; }
      busy = false; file = loaded;
      clips.replaceChildren(...file.clips.map((c, i) => el('option', { value: i }, c.name || 'Клип ' + (i + 1))));
      clips.disabled = !file.clips.length;
      other.forEach(f => { f.disabled = false; });
      chooseClip();
    } catch (e) {
      if (id === generation) { busy = false; note(e.message, true); }
    }
  }
  search.oninput = () => { find(); unselect(); };
  search.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); load(); } };
  list.onchange = unselect;
  clips.onchange = chooseClip;
  for (const field of [...main, ...other, ...choices.values(), strength]) {
    field.oninput = () => { showRatio(); discard(); };
  }
  baseTitle.textContent = B.baseFile.name; baseTitle.title = B.baseFile.path;
  showRatio(); find(); unselect();

  function seconds(row, hz, max) {
    return row.map(input => {
      const n = input.valueAsNumber;
      if (!Number.isInteger(n) || n < 0 || n > Math.round(max * hz)) throw new Error('Введи целые номера кадров в пределах клипа');
      return Math.min(max, n / hz);
    });
  }
  function calculate() {
    discard();
    if (!source || !fresh()) { note('Сцена изменилась. Открой окно заново.', true); return; }
    try {
      const base = seconds(main, rate, end), donor = seconds(other, donorFps, source.duration);
      const parts = [...choices].filter(([, box]) => box.checked).map(([id]) => id);
      const weight = +strength.value / 100;
      const copy = { ...doc, layers: [...doc.layers] };
      const { layer } = blendMotion({ perf, doc: copy, sources },
        { base, donor, weight, parts, source, fps: rate, duration: end, prop: B.prop });
      layer.motionBlend = { version: 1, file: { root: file.place, path: file.path, clip: clip.name },
        base, donor, weight, parts, donorFps };
      alignment = layer.motionBlend;
      changes = [layer]; trial = mixed = copy;
      time.min = main[0].value; time.max = main[2].value;
      apply.disabled = time.disabled = run.disabled = peak.disabled = false;
      toPeak();
      point.replaceChildren(el('option', { value: '' }, 'Выбрать точку на схеме'),
        ...drawing.joints.filter(j => JOINTS[j.limb]).map(j =>
          el('option', { value: jointKey(j) }, JOINTS[j.limb][j.joint === 'lower' ? 0 : 1])));
      note('Задана доля вращений на пике. Проверь переход, опору и вид сбоку.');
    } catch (e) { discard(); note(e.message, true); }
    finally { perf.pose(B.t, doc, sources); }
  }
  function atPeak() { return alignment && +time.value === +main[1].value; }
  function render() {
    if (!trial || !dialog.open) return;
    const t = Math.min(end, +time.value / rate), there = blendDonorTime(alignment.base, alignment.donor, t);
    const view = { yaw: +angle.value, height: perf.height };
    try {
      const a = sampleFigure(perf, doc, sources, t);
      const b = sampleFigure(perf, second, sourceSet, there, true);
      const c = sampleFigure(perf, trial, sources, t);
      const edit = atPeak() && !timer && (markYaw === null || markYaw === +angle.value);
      drawFigure(left, a, { ...view, ink: '#77aedd' });
      drawFigure(right, b, { ...view, ink: '#eeba77' });
      drawing = drawFigure(middle, c, { ...view, ink: '#60d7bb', editable: edit, marks: edit ? [...targets.values()] : [] });
      resultTitle.textContent = time.value + ' ↔ ' + Math.round(there * donorFps);
      point.disabled = !edit;
      middle.classList.toggle('can-move', !!edit);
    } finally { perf.pose(B.t, doc, sources); }
  }
  function stop() {
    if (timer) cancelAnimationFrame(timer);
    timer = 0; run.textContent = 'Проиграть';
  }
  function toPeak() { stop(); time.value = main[1].value; render(); }
  function play() {
    if (timer) { stop(); render(); return; }
    const start = performance.now();
    let seen = -1;
    const tick = now => {
      const frame = Math.min(+time.max, +time.min + Math.floor((now - start) * rate / 1000));
      if (frame !== seen) { seen = frame; time.value = frame; render(); }
      if (frame < +time.max) timer = requestAnimationFrame(tick);
      else stop();
    };
    timer = requestAnimationFrame(tick); run.textContent = 'Пауза';
  }
  time.oninput = () => { stop(); render(); };
  angle.oninput = () => {
    viewLabel.textContent = 'Ракурс ' + angle.value + '°';
    if (!trial) { referencePoses(); return; }
    if (targets.size) note('Для изменения меток верни ракурс ' + markYaw + '° или убери доводку.');
    render();
  };
  function clearMarks() {
    if (!mixed) return;
    targets.clear(); markYaw = null; trial = mixed; changes = [mixed.layers.at(-1)];
    clear.disabled = true; apply.disabled = false; angle.disabled = false;
    note('Ручные метки сняты. Осталось смешивание.');
    render();
  }
  function cursor(event) {
    const rect = middle.getBoundingClientRect();
    return { x: clamp((event.clientX - rect.left) / rect.width, 0, 1),
      y: clamp((event.clientY - rect.top) / rect.height, 0, 1) };
  }
  middle.onpointerdown = e => {
    if (point.disabled || !atPeak() || timer || drag || e.button !== 0) return;
    const p = cursor(e), rect = middle.getBoundingClientRect();
    const distance = j => Math.hypot((j.x - p.x) * rect.width, (j.y - p.y) * rect.height);
    const handles = drawing.joints.filter(j => JOINTS[j.limb]);
    const hit = point.value ? handles.find(j => jointKey(j) === point.value)
      : handles.filter(j => distance(j) < 14).sort((a, b) => distance(a) - distance(b))[0];
    if (!hit) { note('Выбери сустав в списке или потяни за золотую точку на пике.'); return; }
    drag = { id: e.pointerId, hit, marks: new Map(targets) };
    middle.setPointerCapture(e.pointerId);
  };
  middle.onpointermove = e => {
    if (drag?.id !== e.pointerId) return;
    targets.set(jointKey(drag.hit), { ...drag.hit, ...cursor(e) });
    render();
  };
  middle.onpointercancel = () => {
    if (!drag) return;
    targets.clear();
    for (const [k, p] of drag.marks) targets.set(k, p);
    drag = null; render();
  };
  middle.onpointerup = e => {
    if (drag?.id !== e.pointerId) return;
    const { hit } = drag;
    drag = null;
    targets.set(jointKey(hit), { ...hit, ...cursor(e) });
    point.value = '';
    markYaw = +angle.value; clear.disabled = false;
    const [from, t, to] = alignment.base;
    const radius = Math.min(8, Math.floor(Math.min(t - from, to - t) * rate + 1e-5));
    const camera = drawing.camera, marks = [...targets.values()];
    const copy = { ...mixed, layers: [...mixed.layers] };
    try {
      if (radius < 2) throw new Error('Для доводки оставь хотя бы два кадра с каждой стороны пика');
      const { layer, errors } = solvePoints({ perf, doc: copy, sources },
        { t, fps: rate, duration: end, radius, targets: marks, camera, prop: B.prop });
      layer.name = 'Доводка позы';
      layer.poseMarks = { version: 1, t, camera, marks, radius };
      trial = copy; changes = [mixed.layers.at(-1), layer]; apply.disabled = false;
      note('Для исходной позы выключи оба слоя. Отклонение от меток до ' + (Math.max(...errors) * middle.clientHeight).toFixed(1) + ' пкс.');
    } catch (err) {
      trial = mixed; apply.disabled = true; note(err.message, true);
    } finally { render(); }
  };
  function save() {
    if (!changes || apply.disabled) return;
    if (!fresh()) { discard(); note('Сцена изменилась. Открой окно заново.', true); return; }
    dialog.close();
    commit(changes, alignment.base[1]);
  }
}
