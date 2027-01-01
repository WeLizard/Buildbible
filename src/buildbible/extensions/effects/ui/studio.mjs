import { button, el, toast } from '/static/kit/kit.mjs';
import { zipOf } from '/static/kit/zip.mjs';
import { applyRamp, ramps, settings, sheetPlan } from './atlas.mjs';
import { reference } from './reference.mjs';
import { nodeEditor } from './node-editor.mjs';
import { cues } from './cues.mjs';
import { mixture } from './mixture.mjs';
import { panes } from './panes.mjs';

function select(label, entries) {
  return el.dropdown({ 'aria-label': label }, entries.map(([value, name]) => el.option({ value }, name)));
}

function sample(src, dest, style) {
  const ctx = dest.getContext('2d', { willReadFrequently: true });
  ctx.clearRect(0, 0, dest.width, dest.height);
  ctx.imageSmoothingEnabled = !style;
  ctx.drawImage(src, 0, 0, dest.width, dest.height);
  if (style && style.palette !== 'original') {
    const pixels = ctx.getImageData(0, 0, dest.width, dest.height);
    applyRamp(pixels.data, style.palette);
    ctx.putImageData(pixels, 0, 0);
  }
}

export function studio(app, scene, timeline, place) {
  const view = scene.view, canvas = view.canvas;
  const ref = reference(app, scene.node.querySelector('.ef-stage'));
  const graph = cues(app);
  const editor = nodeEditor(app), mix = mixture(app);
  const pane = panes(app, scene.node, { time: timeline.node, nodes: editor.node, mix: mix.node, cues: graph.node });
  function mode(which) {
    graph.toggle(which === 'cues');
    pane.show(which);
    app.show();
  }
  app.openNodes = id => { mode('nodes'); editor.focus(id); };
  const pixels = el('canvas', { class: 'ef-pixels', hidden: true, 'aria-hidden': 'true' });
  canvas.after(pixels);
  const size = select('Высота кадра', [32, 64, 96, 128, 256].map(n => [n, n + ' px']));
  const palette = select('Палитра', Object.entries(ramps).map(([id, [name]]) => [id, name]));
  const rate = select('Кадров в секунду', [6, 12, 24, 30, 60].map(n => [n, n + ' к/с']));
  size.value = '96'; rate.value = '12';
  const styled = () => settings(app.now().effect.stage);
  function update(enabled) {
    app.edit(effect => {
      if (enabled) effect.stage.pixel = { height: Number(size.value), palette: palette.value };
      else delete effect.stage.pixel;
    });
  }
  for (const field of [size, palette]) field.addEventListener('change', () => { if (styled()) update(true); });
  const compare = button('Референс рядом', { on: () => ref.toggle() });
  const nodes = button('Связи', { title: 'Граф запуска слоёв', on: () => mode(graph.active ? 'time' : 'cues') });
  const flow = button('Ноды', { title: 'Граф частиц', on: () => editor.node.hidden ? app.openNodes(app.chosen) : mode('time') });
  const matters = button('Примеси', { title: 'Добавить в эффект молнию, скверну, огонь, лёд и другие стихии', on: () => mode(mix.node.hidden ? 'mix' : 'time') });
  const time = button('Лента', { title: 'Лента времени', on: () => mode('time') });
  const pixel = button('Пиксель-арт', { on: () => update(!styled()) });
  const save = button('Атлас', { title: 'Скачать прозрачную ленту кадров PNG и разметку JSON в ZIP', on: () => bake() }, 'down');
  const options = el('div', { class: 'ef-options' }, size, palette, rate, save);
  const controls = el('div', { class: 'ef-modes', role: 'group', 'aria-label': 'Что открыто рядом с просмотром' }, el('span', { class: 'ef-mode-set' }, time, flow, matters, nodes), pane.choice, compare, pixel, options);
  place.replaceWith(controls);
  let busy = false, disposed = false;
  function paint() {
    ref.paint(); graph.paint(); editor.paint(); mix.paint();
    const p = styled();
    if (p) { size.value = String(p.height); palette.value = p.palette; }
    pixels.hidden = !p;
    canvas.style.opacity = p ? '0' : '';
    palette.hidden = !p;
    pixel.disabled = app.locked();
    size.disabled = palette.disabled = !!p && app.locked();
    save.disabled = busy || !app.now().effect.layers.length;
    for (const [b, on] of [[time, !timeline.node.hidden], [flow, !editor.node.hidden], [matters, !mix.node.hidden], [compare, ref.active], [nodes, graph.active], [pixel, !!p]]) b.setAttribute('aria-pressed', String(on));
  }
  function preview() {
    const p = styled();
    if (!p || disposed) return;
    const w = Math.max(1, Math.round(p.height * canvas.width / canvas.height));
    if (pixels.width !== w || pixels.height !== p.height) { pixels.width = w; pixels.height = p.height; }
    sample(canvas, pixels, p);
  }
  view.afterPaint = preview;
  const ticked = app.ticked;
  app.ticked = () => { ticked?.(); ref.tick(); };
  async function bake() {
    if (busy) return;
    const doc = app.now(), effect = structuredClone(doc.effect), p = settings(effect.stage);
    const fps = Number(rate.value), height = Number(size.value);
    const width = Math.max(1, Math.round(height * canvas.width / canvas.height));
    const label = save.lastChild.textContent;
    const sheet = document.createElement('canvas'), tile = document.createElement('canvas');
    const before = [canvas.width, canvas.height];
    busy = true; save.disabled = true;
    try {
      const plan = sheetPlan(effect.duration, fps, width, height);
      sheet.width = plan.meta.size.w; sheet.height = plan.meta.size.h;
      tile.width = width; tile.height = height;
      const ctx = sheet.getContext('2d');
      const report = await view.capture(effect, async (render, pivot) => {
        plan.meta.pivot = pivot;
        let ink = false;
        for (const [i, { frame }] of plan.frames.entries()) {
          if (disposed || doc !== app.now() || canvas.width !== before[0] || canvas.height !== before[1]) throw new Error('Сцена изменилась. Соберите атлас заново.');
          sample(render(i / fps), tile, p);
          ctx.drawImage(tile, frame.x, frame.y);
          if (!ink) ink = tile.getContext('2d').getImageData(0, 0, width, height).data.some((v, n) => n % 4 === 3 && v);
          if (i % 4 === 3) {
            save.lastChild.textContent = (i + 1) + '/' + plan.frames.length;
            await new Promise(resolve => setTimeout(resolve, 0));
          }
        }
        if (!ink) throw new Error('Все кадры прозрачны. Проверьте слои, ракурс и частоту.');
        return new Promise(resolve => sheet.toBlob(resolve, 'image/png'));
      });
      if (!report || disposed) throw new Error('Не удалось записать PNG');
      const zip = zipOf([{ name: 'atlas.png', data: new Uint8Array(await report.arrayBuffer()) },
        { name: 'atlas.json', data: JSON.stringify(plan, null, 2) }]);
      const url = URL.createObjectURL(zip);
      el('a', { href: url, download: (effect.name || doc.name || 'effect') + '-atlas.zip' }).click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (e) { if (!disposed) toast(e.message, true); }
    finally { busy = false; save.lastChild.textContent = label; sheet.width = tile.width = 0; if (!disposed) paint(); }
  }
  window.addEventListener('pagehide', e => { if (!e.persisted) { disposed = true; ref.dispose(); view.dispose(); } });
  return { paint };
}
