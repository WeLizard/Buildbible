import { bar, inside } from '/static/kit/kit.mjs';
import { MAX_SHEETS, MAX_TOTAL_PIXELS, change, combine, pixelHit, resetHistory, segment,
  separate, split, timeTravel } from './objects-engine.mjs';
import { loadProject, makeRaster, projectJSON, vectorFiles, zipFiles } from './objects-files.mjs';

const $ = id => document.getElementById(id);
const panel = $('panelObjects'), viewer = $('panelViewer'), editor = $('fo-inspector');
const stage = $('fo-viewport'), canvas = $('fo-canvas'), ctx = canvas.getContext('2d');
const importDialog = $('fo-import'), status = $('fo-status');
const tabs = [$('tabViewer'), $('tabObjects')];
const tools = [...panel.querySelectorAll('[data-fo-tool]')];
const actions = [...panel.querySelectorAll('[data-fo-action]')];

let sheets = [], current = -1, selected = new Set(), tool = 'select';
let zoom = 1, keepFit = true, polygon = [], drag = null, pendingFiles = [];
let frame = 0, busy = false, dirty = false, exports = [], renderLimit = 200;
document.documentElement.dataset.unsaved = 'false';
let background = null, previousObjects = null, previousView = null;
const sheet = () => sheets[current];

function setStatus(message, error = false) {
  status.textContent = message;
  status.dataset.error = String(error);
}

function showTab(objects, remember = true) {
  tabs[0].setAttribute('aria-selected', String(!objects));
  tabs[1].setAttribute('aria-selected', String(objects));
  tabs[0].tabIndex = objects ? -1 : 0;
  tabs[1].tabIndex = objects ? 0 : -1;
  panel.hidden = !objects;
  viewer.hidden = objects;
  if (remember) history.replaceState(null, '', objects ? '#objects' : '#viewer');
  if (objects && sheet() && keepFit) fit();
}

tabs.forEach((tab, index) => {
  tab.addEventListener('click', () => showTab(index === 1));
  tab.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - index;
    showTab(next === 1);
    tabs[next].focus();
  });
});
const first = location.hash === '#objects' ? 'objects' : 'viewer';
showTab(first === 'objects', false);
if (inside()) {
  bar({ modes: [['viewer', tabs[0].textContent], ['objects', tabs[1].textContent]], active: first,
    pick: id => showTab(id === 'objects') });
}

function makeButton(title, extra, callback, active = false) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'fo-item';
  button.setAttribute('aria-pressed', String(active));
  const label = document.createElement('span');
  label.textContent = title;
  button.append(label);
  if (extra) {
    const meta = document.createElement('small');
    meta.textContent = extra;
    button.append(meta);
  }
  button.addEventListener('click', callback);
  return button;
}

function cleanExports() {
  exports.forEach(url => URL.revokeObjectURL(url));
  exports = [];
  $('fo-links').replaceChildren();
}

function setDirty() {
  dirty = true;
  document.documentElement.dataset.unsaved = 'true';
  cleanExports();
}

function switching(index) {
  current = index;
  selected = new Set();
  polygon = [];
  drag = null;
  renderLimit = 200;
  previousObjects = null;
  keepFit = true;
  $('fo-filter').value = 'all';
  const page = sheet();
  canvas.width = page.width;
  canvas.height = page.height;
  refresh();
  fit();
}

function group(kind) {
  const objects = sheet()?.objects || [];
  const chosen = objects.filter(item => selected.has(item.id));
  const active = chosen.filter(item => !item.excluded);
  return kind === 'active' ? active : chosen;
}

function renderInspector() {
  const page = sheet();
  const objects = page.objects;
  const chosen = group();
  const active = group('active');
  $('fo-selection').textContent = selected.size ? `Выбрано: ${selected.size}` : 'Выбери объекты на листе или в списке.';
  $('fo-count').textContent = objects.length ? String(objects.length) : '';
  const available = {
    merge: active.length > 1, explode: active.some(item => item.parts.length > 1), exclude: active.length > 0,
    restore: chosen.some(item => item.excluded), review: active.some(item => !item.reviewed)
  };
  actions.forEach(button => { button.disabled = !available[button.dataset.foAction]; });
  $('fo-undo').disabled = page.undo.length === 0;
  $('fo-redo').disabled = page.redo.length === 0;
  $('fo-clear').disabled = !selected.size;
  $('fo-review-sheet').disabled = !objects.some(item => !item.excluded && !item.reviewed);
  $('fo-export').disabled = !sheets.some(s => s.objects.some(item => !item.excluded));
  $('fo-polygon-apply').hidden = tool !== 'polygon';
  $('fo-polygon-apply').disabled = polygon.length < 3 || !active.length;
  $('fo-polygon-cancel').hidden = tool !== 'polygon';
  $('fo-polygon-cancel').disabled = !polygon.length;
  const filter = $('fo-filter').value;
  const visible = objects.filter(item => filter === 'all' ||
    (filter === 'excluded' ? item.excluded : !item.excluded && !item.reviewed));
  const list = $('fo-object-list');
  const focus = list.contains(document.activeElement) ? document.activeElement.dataset.objectId : '';
  list.replaceChildren(...visible.slice(0, renderLimit).map(item => {
    const extra = item.excluded ? 'Исключён' : item.reviewed ? 'Принят' : `${item.bbox[2]}×${item.bbox[3]}`;
    const button = makeButton(`Объект ${item.id}`, extra, event => {
      pick([item.id], addMode(event));
      stage.scrollLeft = Math.max(0, (item.bbox[0] + item.bbox[2] / 2) * zoom - stage.clientWidth / 2);
      stage.scrollTop = Math.max(0, (item.bbox[1] + item.bbox[3] / 2) * zoom - stage.clientHeight / 2);
    }, selected.has(item.id));
    button.dataset.objectId = item.id;
    return button;
  }));
  if (!visible.length) {
    const empty = document.createElement('p');
    empty.className = 'fo-note';
    empty.textContent = 'В этом списке нет объектов.';
    list.append(empty);
  } else if (visible.length > renderLimit) {
    const next = makeButton('Показать ещё', `${renderLimit} из ${visible.length}`, () => {
      renderLimit += 200;
      renderInspector();
    });
    list.append(next);
  }
  if (focus) list.querySelector(`[data-object-id="${focus}"]`)?.focus({ preventScroll: true });
}

function refresh() {
  const page = sheet();
  $('fo-sheet-list').replaceChildren(...sheets.map((item, index) => {
    const button = makeButton(item.name, String(item.objects.length), () => switching(index), index === current);
    button.title = item.name;
    return button;
  }));
  const sheetSelect = $('fo-sheet-select');
  sheetSelect.replaceChildren(...sheets.map((item, index) => new Option(item.name, index)));
  sheetSelect.value = String(current);
  sheetSelect.hidden = !sheets.length;
  $('fo-no-sheets').hidden = Boolean(sheets.length);
  $('fo-sheets-count').textContent = sheets.length || '';
  $('fo-empty').hidden = Boolean(page);
  $('fo-save').disabled = !page;
  $('fo-edit-tools').hidden = !page;
  $('fo-drawing').hidden = !page;
  $('fo-no-objects').hidden = Boolean(page);
  canvas.hidden = !page;
  editor.hidden = !page;
  if (!page) return;
  $('fo-dimensions').textContent = `${page.width} × ${page.height} px`;
  renderInspector();
  queueDraw();
}

function setZoom(value, fitted = false) {
  const page = sheet();
  if (!page || stage.clientWidth === 0) return;
  zoom = Math.max(0.01, Math.min(6, value));
  keepFit = fitted;
  canvas.style.width = `${page.width * zoom}px`;
  canvas.style.height = `${page.height * zoom}px`;
  $('fo-zoom').value = `${Math.round(zoom * 100)}%`;
  queueDraw();
}

function fit() {
  const page = sheet();
  if (page) setZoom(Math.min((stage.clientWidth - 8) / page.width, (stage.clientHeight - 8) / page.height), true);
}

new ResizeObserver(() => { if (keepFit) fit(); }).observe(stage);
const compact = matchMedia('(max-width: 660px)');
const showViewOptions = () => { $('fo-display').open = !compact.matches; };
compact.addEventListener('change', showViewOptions);
showViewOptions();
$('fo-sheet-select').addEventListener('change', event => switching(Number(event.target.value)));

function makeBackground(page, mode) {
  background ??= document.createElement('canvas');
  background.width = page.width;
  background.height = page.height;
  const ink = background.getContext('2d');
  ink.fillStyle = mode === 'source' && page.light ? '#141923' : '#fff';
  ink.fillRect(0, 0, page.width, page.height);
  if (mode === 'source') ink.drawImage(page.image, 0, 0);
  else {
    for (const item of page.objects) {
      if (mode === 'result' && item.excluded) continue;
      ink.fillStyle = item.excluded ? '#9da2aa' : '#171c26';
      for (const runs of item.parts) for (let i = 0; i < runs.length; i += 2) {
        ink.fillRect(runs[i] % page.width, Math.floor(runs[i] / page.width), runs[i + 1], 1);
      }
    }
  }
  previousView = mode;
  previousObjects = page.objects;
}

function draw() {
  const page = sheet();
  if (!page) return;
  const mode = $('fo-view').value;
  if (previousObjects !== page.objects || previousView !== mode) makeBackground(page, mode);
  ctx.drawImage(background, 0, 0);
  const borders = $('fo-boxes').checked, ids = $('fo-ids').checked;
  ctx.font = `${12/zoom}px system-ui`;
  ctx.textBaseline = 'top';
  for (const item of page.objects) {
    const active = selected.has(item.id);
    if ((!active && !borders && !ids) || (mode === 'result' && item.excluded)) continue;
    const [x,y,w,h] = item.bbox;
    const color = active ? '#0878a4' : item.excluded ? '#a14754' : item.reviewed ? '#177252' : '#46667b';
    if (borders || active) {
      ctx.lineWidth = (active ? 2 : 1) / zoom;
      ctx.strokeStyle = color;
      ctx.setLineDash(item.excluded ? [5 / zoom, 3 / zoom] : []);
      ctx.strokeRect(x, y, w, h);
    }
    if (ids) {
      ctx.fillStyle = color;
      const label = String(item.id);
      ctx.fillRect(x, y, ctx.measureText(label).width + 4/zoom, 15/zoom);
      ctx.fillStyle = '#fff';
      ctx.fillText(label, x + 2/zoom, y);
    }
  }
  ctx.strokeStyle = '#007db6';
  ctx.lineWidth = 2/zoom;
  ctx.setLineDash([6/zoom, 4/zoom]);
  ctx.beginPath();
  if (drag && tool !== 'pan') {
    const [x,y] = drag.start, [a,b] = drag.end;
    if (tool === 'select') ctx.rect(x,y,a-x,b-y);
    else { ctx.moveTo(x,y); ctx.lineTo(a,b); }
  }
  if (polygon.length) {
    ctx.moveTo(...polygon[0]);
    for (const p of polygon.slice(1)) ctx.lineTo(...p);
  }
  ctx.stroke();
  ctx.setLineDash([]);
}

function queueDraw() {
  if (frame) return;
  frame = requestAnimationFrame(() => { frame = 0; draw(); });
}

function addMode(event) { return event.shiftKey || $('fo-add-selection').checked; }

function pick(ids, add = false) {
  const result = add ? new Set(selected) : new Set();
  for (const id of ids) {
    if (result.has(id)) result.delete(id);
    else result.add(id);
  }
  selected = result;
  renderInspector();
  queueDraw();
}

function revise(edit, message) {
  const page = sheet();
  if (!page || busy) return;
  const before = page.objects;
  const next = change(page, edit);
  if (before === page.objects) {
    if (message) setStatus(message, true);
    return;
  }
  if (next) selected = new Set(next);
  setDirty();
  setStatus('Разметка изменена.');
  refresh();
}

function mark(ids, values) {
  const page = sheet();
  page.objects = page.objects.map(item => ids.has(item.id) ? { ...item, ...values } : item);
}

function apply(kind) {
  const page = sheet();
  if (!page) return;
  if (kind === 'merge') revise(() => combine(page, selected), 'Выбери два или больше объектов.');
  if (kind === 'explode') revise(() => separate(page, selected), 'У выбранных объектов нет отдельных частей.');
  if (kind === 'exclude') revise(() => mark(selected, { excluded: true, reviewed: false }));
  if (kind === 'restore') revise(() => mark(selected, { excluded: false }));
  if (kind === 'review') {
    const ids = new Set(group('active').map(item => item.id));
    revise(() => mark(ids, { reviewed: true }));
  }
}

function travel(redo) {
  const page = sheet();
  if (!page || busy || !(redo ? page.redo : page.undo).length) return;
  timeTravel(page, redo);
  selected = new Set();
  polygon = [];
  setDirty();
  setStatus(redo ? 'Действие повторено.' : 'Действие отменено.');
  refresh();
}

function cut(points, isPolygon) {
  const page = sheet();
  if (!group('active').length) {
    setStatus('Сначала выдели объект для разреза.', true);
    return;
  }
  const before = page.objects;
  revise(() => split(page, selected, points, isPolygon), 'Линия или контур не разделили ни одного выбранного объекта.');
  if (before !== page.objects) {
    polygon = [];
    renderInspector();
    queueDraw();
  }
}

const hints = {
  select: 'Щелчок или рамка выделяют объекты. Shift добавляет к выбору. Alt + рамка учитывает пересечение.',
  line: 'Проведи линию через выбранный объект.',
  polygon: 'Поставь точки вокруг отделяемой части выбранного объекта и нажми «Разрезать».',
  pan: 'Перетаскивай лист, чтобы осмотреть увеличенное изображение.'
};

function setTool(value) {
  tool = value;
  polygon = [];
  drag = null;
  tools.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.foTool === value)));
  $('fo-hint').textContent = hints[value];
  canvas.classList.toggle('is-pan', value === 'pan');
  if (sheet()) renderInspector();
  queueDraw();
}
setTool('select');

function coordinates(event) {
  const {left, top} = canvas.getBoundingClientRect();
  return [(event.clientX - left) / zoom, (event.clientY - top) / zoom];
}

function pointObject([x,y]) {
  const page = sheet();
  const a = Math.floor(x), b = Math.floor(y);
  if (a < 0 || b < 0 || a >= page.width || b >= page.height) return;
  const matches = page.objects.filter(({bbox:[px,py,w,h]}) => a >= px && b >= py && a < px+w && b < py+h);
  return matches.find(item => pixelHit(item, b*page.width+a)) || matches.sort((p,q) => p.pixels-q.pixels)[0];
}

function inBox([x,y], [a,b], overlap) {
  const [l,r] = [Math.min(x,a), Math.max(x,a)], [t,bottom] = [Math.min(y,b), Math.max(y,b)];
  return sheet().objects.filter(({bbox:[px,py,w,h]}) => overlap
    ? px+w > l && px < r && py+h > t && py < bottom
    : px >= l && px+w <= r && py >= t && py+h <= bottom).map(item => item.id);
}

canvas.addEventListener('pointerdown', event => {
  if (busy || !sheet() || event.button !== 0 || drag) return;
  if (tool === 'polygon') {
    if (polygon.length >= 128) return;
    polygon.push(coordinates(event));
    renderInspector();
    queueDraw();
    return;
  }
  const point = coordinates(event);
  drag = { start: point, end: point, client: [event.clientX, event.clientY], scroll: [stage.scrollLeft,stage.scrollTop] };
  canvas.setPointerCapture(event.pointerId);
});

canvas.addEventListener('pointermove', event => {
  if (!drag) return;
  if (tool === 'pan') {
    stage.scrollLeft = drag.scroll[0] - (event.clientX - drag.client[0]);
    stage.scrollTop = drag.scroll[1] - (event.clientY - drag.client[1]);
  } else {
    drag.end = coordinates(event);
    queueDraw();
  }
});

canvas.addEventListener('pointerup', event => {
  if (!drag) return;
  const {start, client} = drag, end = coordinates(event);
  drag = null;
  if (tool === 'line') cut([start,end],false);
  if (tool === 'select') {
    const small = Math.hypot(event.clientX-client[0],event.clientY-client[1]) < 4;
    if (small) {
      const match = pointObject(end);
      pick(match ? [match.id] : [], addMode(event));
    } else pick(inBox(start,end,event.altKey), addMode(event));
  }
  queueDraw();
});
canvas.addEventListener('pointercancel', () => { drag = null; queueDraw(); });

tools.forEach(button => button.addEventListener('click', () => setTool(button.dataset.foTool)));
actions.forEach(button => button.addEventListener('click', () => apply(button.dataset.foAction)));
$('fo-clear').addEventListener('click', () => pick([]));
$('fo-undo').addEventListener('click', () => travel(false));
$('fo-redo').addEventListener('click', () => travel(true));
$('fo-polygon-apply').addEventListener('click', () => cut(polygon,true));
$('fo-polygon-cancel').addEventListener('click', () => setTool('polygon'));
$('fo-more').addEventListener('click', () => setZoom(zoom * 1.25));
$('fo-less').addEventListener('click', () => setZoom(zoom / 1.25));
$('fo-fit').addEventListener('click', fit);
$('fo-filter').addEventListener('change', () => { renderLimit = 200; renderInspector(); });
for (const id of ['fo-view','fo-boxes','fo-ids']) $(id).addEventListener('change', queueDraw);
$('fo-review-sheet').addEventListener('click', () => {
  if (sheet() && confirm('Подтвердить все неисключённые объекты на этом листе?')) {
    const ids = new Set(sheet().objects.filter(item => !item.excluded).map(item => item.id));
    revise(() => mark(ids, { reviewed: true }));
  }
});

panel.addEventListener('keydown', event => {
  if (importDialog.open || !sheet() || event.target.matches('input, select, textarea, button')) return;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
    event.preventDefault();
    travel(event.shiftKey);
  }
  if (event.key === 'Escape') {
    polygon = [];
    pick([]);
  }
});

function showImport(files = []) {
  pendingFiles = [...files];
  $('fo-form').reset();
  $('fo-import-state').textContent = files.length ? `Перетащено файлов: ${files.length}` : '';
  if (!importDialog.open) importDialog.showModal();
}
$('fo-add').addEventListener('click', () => showImport());
$('fo-pick').addEventListener('click', () => showImport());
$('fo-import-cancel').addEventListener('click', () => importDialog.close());
importDialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
stage.addEventListener('dragover', event => { event.preventDefault(); stage.classList.add('is-over'); });
stage.addEventListener('dragleave', () => stage.classList.remove('is-over'));
stage.addEventListener('drop', event => {
  event.preventDefault();
  stage.classList.remove('is-over');
  if (!busy && event.dataTransfer.files.length) showImport(event.dataTransfer.files);
});

function setBusy(next) {
  busy = next;
  for (const id of ['fo-add','fo-open','fo-import-submit','fo-import-cancel','fo-export']) $(id).disabled = next;
  $('fo-save').disabled = next || !sheet();
}

async function prepare(file) {
  const {pixels, source} = await makeRaster(file);
  const options = { threshold: Number($('fo-threshold').value),
    light: $('fo-input-polarity').value === 'light', grouping: $('fo-grouping').checked };
  const page = {name: file.name, width: pixels.width, height: pixels.height, source, light: options.light, ...segment(pixels, options)};
  const image = new Image();
  image.src = source;
  await image.decode();
  page.image = image;
  resetHistory(page);
  return page;
}

$('fo-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  const input = [...$('fo-files').files], files = input.length ? input : pendingFiles, note = $('fo-import-state');
  if (!files.length || sheets.length + files.length > MAX_SHEETS) {
    note.textContent = files.length ? `В работе может быть до ${MAX_SHEETS} листов.` : 'Выбери хотя бы один файл.';
    return;
  }
  setBusy(true);
  note.textContent = 'Разделяю изображения…';
  try {
    let area = sheets.reduce((sum,page) => sum + page.width*page.height,0);
    const prepared = [];
    for (const file of files) {
      const page = await prepare(file);
      area += page.width*page.height;
      if (area > MAX_TOTAL_PIXELS) throw new Error('В работе может быть до 32 Мп. Загрузи меньше листов.');
      prepared.push(page);
    }
    const start = sheets.length;
    sheets.push(...prepared);
    importDialog.close();
    setDirty();
    switching(start);
    setStatus(`Добавлено листов: ${prepared.length}.`);
  } catch (error) {
    note.textContent = error.message || 'Не удалось прочитать изображение.';
  } finally {
    setBusy(false);
    if (sheet()) renderInspector();
  }
});

$('fo-open').addEventListener('click', () => $('fo-project-input').click());
$('fo-project-input').addEventListener('change', async event => {
  const [file] = event.target.files;
  event.target.value = '';
  if (!file || busy || (dirty && !confirm('Открыть другой файл и заменить несохранённую разметку?'))) return;
  setBusy(true);
  try {
    const loaded = await loadProject(file);
    cleanExports();
    sheets = loaded;
    dirty = false;
    document.documentElement.dataset.unsaved = 'false';
    switching(0);
    setStatus('Разметка открыта.');
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
    if (sheet()) renderInspector();
  }
});

function download(blob, name) {
  const url = URL.createObjectURL(blob), a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

$('fo-save').addEventListener('click', () => {
  if (!sheet()) return;
  download(new Blob([projectJSON(sheets)],{type:'application/json'}), 'font-objects.json');
  dirty = false;
  document.documentElement.dataset.unsaved = 'false';
  setStatus('Разметка сохранена в файле font-objects.json.');
});

$('fo-export').addEventListener('click', async () => {
  if (busy || !sheet()) return;
  cleanExports();
  setBusy(true);
  setStatus('Строю SVG…');
  // Give the browser a chance to show status before tracing.
  await new Promise(resolve => setTimeout(resolve,0));
  try {
    const files = vectorFiles(sheets,$('fo-require').checked);
    download(zipFiles(files),'font-objects-svg.zip');
    for (const [file,title] of [['collection.svg','Исходная раскладка'],['separated.svg','Разделённая раскладка']]) {
      const link = document.createElement('a');
      link.download = file;
      link.textContent = title;
      link.href = URL.createObjectURL(new Blob([files.get(file)],{type:'image/svg+xml'}));
      exports.push(link.href);
      $('fo-links').append(link);
    }
    setStatus(`Экспортировано объектов: ${files.size-3}.`);
  } catch (error) {
    setStatus(error.message,true);
  } finally {
    setBusy(false);
    renderInspector();
  }
});

window.addEventListener('pagehide', cleanExports);
refresh();