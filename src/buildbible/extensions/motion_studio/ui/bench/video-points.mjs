// Mounted only for a paired clip. All marks and trial keys live here until Apply.
import { projectPoint, videoCamera } from './point-camera.mjs';
import { solvePoints } from './point-solve.mjs';

const JOINTS = [
  ['armL', 'lower', 'Левый локоть'], ['armR', 'lower', 'Правый локоть'],
  ['armL', 'end', 'Левая кисть'], ['armR', 'end', 'Правая кисть'],
  ['legL', 'lower', 'Левое колено'], ['legR', 'lower', 'Правое колено'],
  ['legL', 'end', 'Левая стопа'], ['legR', 'end', 'Правая стопа'],
];
const clamp = (x, min, max) => Math.max(min, Math.min(max, x));

function skeleton({ rig, bones }) {
  const handles = new Map(), links = [];
  const edge = (a, b) => { if (bones[a] && bones[b]) links.push([a, b]); };
  let top = rig.hips;
  for (const id of ['torso', 'head']) {
    for (const i of rig.parts.find(p => p.id === id)?.bones || []) {
      if (id === 'head' && /end/i.test(bones[i].name)) break;
      edge(top, i); top = i;
    }
  }
  const neck = rig.parts.find(p => p.id === 'head')?.bones[0] ?? top;
  for (const [key, limb] of Object.entries(rig.limbs)) {
    if (!limb || !JOINTS.some(([k]) => k === key)) continue;
    edge(limb.kind === 'leg' ? rig.hips : neck, limb.upper);
    edge(limb.upper, limb.lower); edge(limb.lower, limb.end); edge(limb.end, limb.toe);
    for (const [k, joint, title] of JOINTS) {
      if (key === k && bones[limb[joint]]) handles.set(limb[joint], { limb: key, joint, title });
    }
  }
  if (!bones[rig.hips] || !handles.size) throw new Error('В клипе не найдены таз и суставы рук или ног');
  return { links, handles, ids: new Set([rig.hips, ...links.flat()]) };
}

export function openPoints({ host, bench: B, el, press, fps, duration, videoAt, url, commit }) {
  const { perf, doc, sources, t } = B, { root, path } = doc.video;
  const { handles, links, ids } = skeleton(perf), hip = perf.rig.hips;
  const frame = Math.round(t * fps()), time = videoAt(t);
  const player = el('video', { muted: true, playsinline: true, preload: 'auto' });
  const canvas = () => el('canvas', {}), still = canvas(), before = canvas(), after = canvas();
  const dialog = el('dialog', { class: 'bn-points', 'aria-label': 'Точки на видео' });
  const caption = el('span'), status = el('p', { role: 'status' }, 'Открываю кадр…');
  const list = el('div', { class: 'vp-list' }), buttons = new Map();
  const marks = new Map(), history = [];
  let original, corrected, camera, setup, preview, selected, drag, fixed = false, ready = false;
  const width = () => still.width, height = () => still.height;
  const beforeTitle = el('strong', {}, 'Исходная поза'), afterTitle = el('strong', {}, 'Разметка');
  const check = press('Предпросмотр', calculate), apply = press('Применить слоем', save, { cls: 'is-main' });
  const align = press('Совместить скелет', () => { fixed = false; selected = null; update(); });
  const undo = press('Шаг назад', back);
  const reset = press('Сбросить метки', () => { history.push(new Map(marks)); marks.clear(); invalidate(); });
  const toggle = el('input', { type: 'checkbox', checked: true, on: { change: draw } });
  function slider(title, min, max, initial, unit, action) {
    const label = el('output', {}, initial + unit);
    const input = el('input', { type: 'range', min, max, value: initial, 'aria-label': title });
    input.oninput = () => { label.value = input.value + unit; action(+input.value); };
    const field = el('label', { class: 'vp-slider' }, title, label, input);
    return { field, set(value) { input.value = value; label.value = input.value + unit; } };
  }
  const size = slider('Масштаб', 10, 250, 65, '%', n => { setup.scale = n / (100 * perf.height); calibrate(); });
  const yaw = slider('Ракурс', -180, 180, 0, '°', n => { setup.yaw = n; calibrate(); });
  let radius = 8;
  const span = slider('Плавный переход', 2, 30, radius, ' кадр.', n => { radius = n; invalidate(); });
  function coord(axis) {
    const input = el('input', { type: 'number', step: 'any', min: 0, 'aria-label': axis + ' в пикселях' });
    input.onchange = () => {
      if (selected == null || !input.value || !Number.isFinite(+input.value)) { update(); return; }
      const p = current(selected);
      setPoint({ ...p, [axis.toLowerCase()]: +input.value / (axis === 'X' ? width() : height()) });
    };
    return input;
  }
  const x = coord('X'), y = coord('Y'), panel = el('fieldset', { disabled: true, class: 'vp-tools' });
  for (const [limb, joint, title] of JOINTS) {
    const id = perf.rig.limbs[limb]?.[joint];
    if (!handles.has(id)) continue;
    const button = press(title, () => { fixed = true; selected = id; update(); });
    list.append(button); buttons.set(id, button);
  }
  panel.append(align, el('small', {}, 'Перетащи скелет на фигуру. Совмести таз и плечи.'),
    size.field, yaw.field, el('h3', {}, 'Суставы'), list,
    el('div', { class: 'vp-coords' }, 'X', x, 'Y', y, 'пкс'),
    el('div', { class: 'vp-pair' }, undo, reset), span.field, status,
    el('div', { class: 'vp-actions' }, check, apply));
  const figure = (title, c) => el('figure', {}, el('figcaption', {}, title),
    el('div', { class: 'vp-image' }, c));
  dialog.append(el('header', {}, el('h2', {}, 'Точки на видео'), caption,
    el('label', {}, toggle, ' Исходный скелет'), press('Закрыть', () => dialog.close())),
    el('div', { class: 'vp-stage' }, figure(beforeTitle, before), figure(afterTitle, after)), panel);
  host.append(dialog);
  dialog.addEventListener('close', () => {
    player.onloadedmetadata = player.onseeked = player.onloadeddata = player.onerror = null;
    player.removeAttribute('src'); player.load(); dialog.remove();
  }, { once: true });
  dialog.addEventListener('keydown', e => {
    if (e.target.tagName === 'INPUT') return;
    if ((e.ctrlKey || e.metaKey) && e.code === 'KeyZ') { e.preventDefault(); back(); }
  });

  function pose(assembly) {
    perf.pose(t, assembly, sources);
    return new Map([...ids].map(i => [i, perf.bones[i].getWorldPosition(new perf.T.Vector3())]));
  }
  function load() {
    if (!(time >= 0 && time < player.duration) || !dialog.open || ready || player.seeking || player.readyState < 2 || Math.abs(player.currentTime - time) > 0.001) return;
    for (const c of [still, before, after]) { c.width = player.videoWidth; c.height = player.videoHeight; }
    still.getContext('2d').drawImage(player, 0, 0);
    original = pose(doc);
    const saved = doc.layers.filter(l => l.on && l.weight === 1).map(l => l.videoPoints).reverse().filter(p =>
      p?.version === 1 && p.camera && p.video?.path === path && p.video.root === root && p.width === width() && p.height === height());
    const prior = saved.find(p => Math.abs(time - p.videoTime) < 0.0001 && Math.abs(t - p.time) < 0.0001);
    const previous = (prior || saved[0])?.camera;
    const anchor = previous ? projectPoint(previous, original.get(hip)) : { x: 0.5, y: 0.5 };
    setup = { ...anchor, aspect: width() / height(), scale: previous?.scale ?? 0.65 / perf.height,
      yaw: previous ? Math.round(Math.atan2(-previous.right[2], previous.right[0]) * 180 / Math.PI) : perf.front.z < 0 ? 180 : 0 };
    size.set(Math.round(setup.scale * perf.height * 100)); yaw.set(setup.yaw);
    if (prior) {
      for (const p of prior.targets || []) {
        const i = perf.rig.limbs[p.limb]?.[p.joint];
        if (handles.has(i)) marks.set(i, { x: p.x, y: p.y });
      }
      radius = prior.radius; span.set(radius);
    }
    x.max = width(); y.max = height();
    ready = true; panel.disabled = false;
    caption.textContent = 'Кадр клипа ' + (frame + 1) + ' · видео ' + time.toFixed(3).replace('.', ',') + ' с · ' + width() + ' × ' + height();
    calibrate();
  }
  player.onloadedmetadata = () => {
    if (!(time >= 0 && time < player.duration)) { status.textContent = 'Кадр за пределами видео. Проверь сдвиг.'; return; }
    player.currentTime = time;
  };
  player.onloadeddata = player.onseeked = load;
  player.onerror = () => { status.textContent = 'Не удалось прочитать видео проекта.'; };
  dialog.showModal();
  player.src = url;

  function calibrate() {
    camera = videoCamera(original.get(hip), setup);
    invalidate();
  }
  function invalidate() {
    preview = corrected = null;
    update();
  }
  function current(i) { return marks.get(i) ?? projectPoint(camera, original.get(i)); }
  function update(message) {
    const point = selected != null ? current(selected) : null;
    x.disabled = y.disabled = !point;
    x.value = point ? +(point.x * width()).toFixed(2) : '';
    y.value = point ? +(point.y * height()).toFixed(2) : '';
    align.setAttribute('aria-pressed', String(!point));
    for (const [id, button] of buttons) {
      button.setAttribute('aria-pressed', String(id === selected));
      button.classList.toggle('has-point', marks.has(id));
    }
    reset.disabled = !marks.size; undo.disabled = !history.length;
    check.disabled = !marks.size || !!preview; apply.disabled = !preview;
    afterTitle.textContent = preview ? 'После правки' : marks.size ? 'Метки · ' + marks.size : 'Разметка';
    after.style.cursor = point ? 'crosshair' : 'grab';
    status.classList.toggle('is-error', !!message);
    status.textContent = message || (preview
      ? 'Макс. ошибка в кадре · ' + (Math.max(...preview.errors) * height()).toFixed(2).replace('.', ',') + ' пкс. Проверь глубину в 3D.'
      : point ? 'Укажи место на видео или введи координаты. Красное кольцо — цель.'
        : 'Выбери сустав или перетащи его точку на правом кадре.');
    draw();
  }
  function draw() {
    if (!ready) return;
    function paint(canvas, positions, color, edit) {
      const ctx = canvas.getContext('2d'), w = width(), h = height();
      const unit = w / Math.max(canvas.getBoundingClientRect().width, 1);
      const px = p => [p.x * w, p.y * h];
      const at = i => px(projectPoint(camera, positions.get(i)));
      function line(a, b, ink, thickness) {
        ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b);
        ctx.strokeStyle = ink; ctx.lineWidth = thickness * unit; ctx.stroke();
      }
      function ring(p, r, fill, stroke) {
        ctx.beginPath(); ctx.arc(...p, r * unit, 0, Math.PI * 2);
        if (fill) { ctx.fillStyle = fill; ctx.fill(); }
        ctx.lineWidth = 1.8 * unit; ctx.strokeStyle = stroke; ctx.stroke();
      }
      ctx.drawImage(still, 0, 0);
      if (!edit && !toggle.checked) return;
      ctx.lineCap = 'round';
      for (const [a, b] of links) line(at(a), at(b), '#0a121ca6', 5);
      for (const [a, b] of links) line(at(a), at(b), color, 2.4);
      for (const i of ids) {
        const handle = edit && handles.has(i);
        ring(at(i), handle ? 5 : 2.5, color, '#0f1b23');
        if (edit && (i === selected || (selected == null && i === hip))) ring(at(i), 9, null, '#ffffff');
      }
      if (!edit) return;
      for (const [i, p] of marks) {
        ctx.setLineDash([4 * unit, 4 * unit]); line(at(i), px(p), '#ff7769', 2); ctx.setLineDash([]);
        ring(px(p), 7, null, '#40161f'); ring(px(p), 6.5, null, '#ff695b');
      }
    }
    paint(before, original, '#f7b752', false);
    paint(after, corrected ?? original, '#50e8cc', true);
  }
  const resize = new ResizeObserver(draw);
  resize.observe(after);
  dialog.addEventListener('close', () => resize.disconnect(), { once: true });
  function setPoint(p, remember = true) {
    if (remember) history.push(new Map(marks));
    marks.set(selected, { x: clamp(p.x, 0, 1), y: clamp(p.y, 0, 1) });
    invalidate();
  }
  function back() {
    if (!history.length) return;
    const was = history.pop();
    marks.clear();
    for (const [i, p] of was) marks.set(i, p);
    invalidate();
  }
  function cursor(event) {
    const rect = after.getBoundingClientRect();
    return { x: (event.clientX - rect.left) / rect.width, y: (event.clientY - rect.top) / rect.height };
  }
  after.onpointerdown = event => {
    if (!ready || drag || event.button !== 0) return;
    const p = cursor(event), rect = after.getBoundingClientRect();
    let near = 13, hit = null;
    for (const i of handles.keys()) {
      const q = current(i), d = Math.hypot((q.x - p.x) * rect.width, (q.y - p.y) * rect.height);
      if (d < near) { near = d; hit = i; }
    }
    // An explicitly chosen joint also works when two handles overlap.
    if (hit != null && !fixed) selected = hit;
    else if (hit !== selected) hit = null;
    after.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, start: p, origin: setup, moved: false };
    if (selected != null && (hit == null || fixed)) { setPoint(p); drag.moved = true; }
    else update();
  };
  after.onpointermove = event => {
    if (!drag || drag.id !== event.pointerId) return;
    const p = cursor(event);
    if (selected == null) {
      setup = { ...setup, x: drag.origin.x + p.x - drag.start.x, y: drag.origin.y + p.y - drag.start.y };
      calibrate();
    } else {
      setPoint(p, !drag.moved); drag.moved = true;
    }
  };
  after.onlostpointercapture = () => { drag = null; };

  function calculate() {
    const trial = { ...doc, layers: [...doc.layers] };
    const targets = Array.from(marks, ([i, p]) => {
      const { limb, joint } = handles.get(i);
      return { limb, joint, ...p };
    });
    try {
      const result = solvePoints({ perf, sources, doc: trial },
        { t, fps: fps(), duration: duration(), radius, targets, camera, prop: B.prop });
      corrected = pose(trial);
      result.layer.videoPoints = { version: 1, video: { root, path }, time: t, videoTime: time,
        width: width(), height: height(), camera, targets, radius, errors: result.errors };
      preview = result;
      update();
    } catch (error) {
      preview = corrected = null;
      update(error.message);
    } finally { perf.pose(B.t, B.doc, B.sources); }
  }
  function save() {
    if (!preview) return;
    if (B.doc !== doc || B.perf !== perf || B.t !== t || B.sources !== sources) {
      update('Клип изменился. Открой кадр заново.'); return;
    }
    dialog.close();
    commit(preview.layer);
  }
  return dialog;
}
