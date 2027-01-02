// The window «Кадры и ролик»: the effect as a film for editing. The page draws every picture in its full size and hands them over, the
// Studio puts them together (film.py): a film with transparency, a usual one or an archive of PNG.
import { button, count as counted, el, inside, jobLine, number, segmented, setChildren, slider, toast, windowOf } from '/static/kit/kit.mjs';
import { saveLink, toThing } from '/static/kit/work.mjs';
import { sample, settings } from './atlas.mjs';
import * as R from './rules.mjs';

const KINDS = {
  alpha: ['Прозрачный', 'Ролик MOV, ProRes 4444. Кладётся поверх съёмки в монтажной программе.'],
  plain: ['На фоне', 'Ролик MP4 на ровном фоне. Открывается везде.'],
  pictures: ['Кадры PNG', 'Архив: прозрачная картинка на каждый кадр.'],
};
export const SIZES = [[1920, 1080, 'Full HD'], [3840, 2160, '4K'], [1280, 720, 'черновик'], [1080, 1920, 'стоя'], [2160, 3840, 'стоя, 4K'], [2048, 2048, 'квадрат']];
export const RATES = [24, 25, 30, 50, 60];
const MOMENTS = 16;   // so many moments of the open shutter make one picture
const AT_ONCE = 4;    // pictures packed and sent at the same time
const USUAL = { kind: 'alpha', size: '1920x1080', fps: 24, all: true, blur: true, ground: '#000000' };

export const count = (duration, fps) => Math.ceil(duration * fps - 1e-9);
export const told = (duration, fps) => `${counted(count(duration, fps), 'кадр', 'кадра', 'кадров')}, ${number(duration, 2)} с`;
/** The shape of the picture chosen last, width by height. */
export const shapeOf = kept => { const [w, h] = chosen(kept).size.split('x'); return w / h; };
/** What was chosen last time, if it can still be chosen. */
export function chosen(kept) {
  const was = { ...USUAL, ...(kept && typeof kept === 'object' ? kept : {}) };
  return { kind: Object.hasOwn(KINDS, was.kind) ? was.kind : USUAL.kind, size: SIZES.some(([w, h]) => `${w}x${h}` === was.size) ? was.size : USUAL.size, fps: RATES.includes(was.fps) ? was.fps : USUAL.fps,
    all: was.all !== false, blur: was.blur !== false, ground: /^#[0-9a-f]{6}$/i.test(was.ground) ? was.ground : USUAL.ground };
}
/** Pixel art in a large picture: every pixel of it is ``k`` points of the film, whole ones, so they are all alike. */
export function pixelsOf(width, height, high) {
  const k = Math.max(1, Math.round(height / high));
  return { k, w: Math.ceil(width / k), h: Math.ceil(height / k) };
}
const rgb = hex => ({ r: parseInt(hex.slice(1, 3), 16) / 255, g: parseInt(hex.slice(3, 5), 16) / 255, b: parseInt(hex.slice(5, 7), 16) / 255 });

/** Draws the pictures of a film from a shot (view.shot): ``size`` names their size once, ``at(t)`` gives the canvas of a second. */
export function painter(shot, pixel, want) {
  const how = want.frame || (want.all ? 'all' : 'scene');
  const tile = document.createElement('canvas'), sheet = document.createElement('canvas'); let width = 0, height = 0, grid;
  const ground = want.kind === 'plain' ? rgb(want.ground) : null;
  return {
    size(w, h) {
      [width, height] = [w, h]; grid = pixel && pixelsOf(w, h, pixel.height);
      if (grid) { shot.aim(grid.w * grid.k, grid.h * grid.k, how); [tile.width, tile.height, sheet.width, sheet.height] = [grid.w, grid.h, w, h]; } else shot.aim(w, h, how);
    },
    at(t) {
      if (!grid) return shot.frame(t, { fps: want.fps, blur: want.blur ? MOMENTS : 1, ground });
      sample(shot.frame(t), tile, pixel);
      const ctx = sheet.getContext('2d'); ctx.imageSmoothingEnabled = false; ctx.clearRect(0, 0, width, height);
      if (ground) { ctx.fillStyle = want.ground; ctx.fillRect(0, 0, width, height); }
      ctx.drawImage(tile, -Math.floor((grid.w * grid.k - width) / 2), -Math.floor((grid.h * grid.k - height) / 2), grid.w * grid.k, grid.h * grid.k);
      return sheet;
    },
    /** The points of the picture just drawn → {points, over}: ``over`` — from the lowest line up. */
    points(into) { return grid ? { points: new Uint8Array(sheet.getContext('2d').getImageData(0, 0, width, height).data.buffer), over: false } : { points: shot.points(into), over: true }; },
  };
}

/** Pictures are packed by several hands at once: the browser does one at a time, and a film waited for that and not for the drawing. */
function packers(n) {
  const waiting = new Map(), spare = []; let next = 0;
  const hands = Array.from({ length: n }, () => {
    const hand = new Worker(new URL('./png-worker.mjs', import.meta.url), { type: 'module' });
    const end = (id, act) => { const one = waiting.get(id); waiting.delete(id); if (one) act(one); };
    hand.onmessage = ({ data }) => { if (data.points) spare.push(data.points); end(data.id, one => (data.error ? one.no(new Error(data.error)) : one.done(data.text))); };
    hand.onerror = ev => { for (const [id, one] of [...waiting]) if (one.hand === hand) end(id, it => it.no(new Error(ev.message || 'Кадр не записался: попробуй размер поменьше'))); };
    return hand;
  });
  return {
    spare: () => spare.pop(),
    pack: (width, height, { points, over }) => new Promise((done, no) => { const id = next; next += 1; const hand = hands[id % n]; waiting.set(id, { done, no, hand }); hand.postMessage({ id, width, height, points, over }, [points.buffer]); }),
    dispose() { for (const hand of hands) hand.terminate(); for (const one of waiting.values()) one.no(new Error('Остановлено')); waiting.clear(); },
  };
}

export async function filmWindow(app, view) {
  const doc = app.now(), effect = structuredClone(doc.effect), pixel = settings(effect.stage), want = chosen(app.kept.effectFilm);
  want.frame = effect.camera ? 'camera' : want.all ? 'all' : 'scene';
  let shot = null, at = Math.min(app.time || effect.duration / 2, effect.duration), busy = false, gone = false, halt = false, job = null, asked = 0;
  const show = el('canvas', { class: 'ef-film-show', role: 'img', 'aria-label': 'Кадр будущего ролика' }), place = el('div', { class: 'ef-film-place' }, show);
  const sizeOf = () => want.size.split('x').map(Number);
  const note = el.note({}), sum = el.note({}), state = el('div', { class: 'ef-told', role: 'status' });
  const kind = segmented('Что получится', Object.entries(KINDS).map(([id, [words]]) => [id, words]), want.kind, id => set({ kind: id }));
  const size = el.dropdown({ on: { change: () => set({ size: size.value }) } }, SIZES.map(([w, h, words]) => el.option({ value: `${w}x${h}`, selected: `${w}x${h}` === want.size }, `${w} × ${h}, ${words}`)));
  const fps = el.dropdown({ on: { change: () => set({ fps: Number(fps.value) }) } }, RATES.map(n => el.option({ value: n, selected: n === want.fps }, `${n}`)));
  const framing = segmented('Что в кадре', [...(effect.camera ? [['camera', 'Из камеры']] : []), ['all', 'Весь эффект'], ['scene', 'Как на сцене']], want.frame, id => set({ frame: id, ...(id === 'camera' ? {} : { all: id === 'all' }) }));
  const blur = el.check({ checked: want.blur, on: { change: () => set({ blur: blur.checked }) } }), smear = el.toggle({ title: 'Быстрое смазывается, как на плёнке: так эффект не выглядит приклеенным к съёмке' }, blur, 'Смаз движения, как у камеры');
  const ink = el('input', { type: 'color', value: want.ground, 'aria-label': 'Фон', on: { input: () => set({ ground: ink.value }) } }), ground = el.field('Фон', el('span', { class: 'ef-tint' }, ink));
  const moment = slider('Момент', { min: 0, max: effect.duration, step: 0.01, value: at, say: v => `${number(v, 2)} с`, change: v => { at = v; draw(); } });
  const go = button('Собрать', { class: 'is-yes', on: () => make() }, 'film');
  const choices = el('fieldset', { class: 'ef-film-choices' }, el.group('Что получится', kind, note), el('div', { class: 'ef-film-pair' }, el.field('Размер', size), el.field('Кадров в секунду', fps)), el.group('Что в кадре', framing), pixel ? null : smear, ground);
  const dialog = windowOf('Кадры и ролик', [el('div', { class: 'ef-film' }, el('div', { class: 'ef-film-left' }, place, moment), el('div', { class: 'ef-film-right' }, choices, sum, state, el.actions(go)))], { class: 'ef-film-window', shut: () => {
    gone = halt = true; if (job) app.project.cancel(job).catch(() => {});
    if (!busy) shot?.dispose();
  } });
  // a key pressed by chance does not throw away minutes of drawing; the cross does
  dialog.addEventListener('cancel', ev => { if (busy) ev.preventDefault(); });
  const say = (...words) => setChildren(state, ...words);

  function paint() {
    const [w, h] = sizeOf();
    note.textContent = KINDS[want.kind][1]; sum.textContent = told(effect.duration, want.fps); ground.hidden = want.kind !== 'plain';
    place.classList.toggle('is-flat', want.kind === 'plain'); place.style.aspectRatio = `${w} / ${h}`; place.classList.toggle('is-tall', h > w);
    choices.disabled = moment.querySelector('input').disabled = busy; go.hidden = busy;
  }
  function set(more) { Object.assign(want, more); app.keep('effectFilm', { ...want }); if (!busy) { say(); setChildren(place, show); } paint(); draw(); }
  /** The picture of the chosen moment, small, as it will be in the film. */
  function draw() {
    if (!shot || busy || asked) return;
    asked = requestAnimationFrame(() => {
      asked = 0; if (gone || busy) return;
      const [w, h] = sizeOf(), less = Math.min(1, 960 / Math.max(w, h)), brush = painter(shot, pixel, want);
      try { brush.size(Math.round(w * less), Math.round(h * less)); mirror(brush.at(at)); } catch (e) { say(el('p', { class: 'k-bad' }, e.message)); }
    });
  }
  function mirror(from) {
    const less = Math.min(1, 960 / Math.max(from.width, from.height)), w = Math.round(from.width * less), h = Math.round(from.height * less);
    if (show.width !== w || show.height !== h) { show.width = w; show.height = h; }
    const ctx = show.getContext('2d'); ctx.clearRect(0, 0, w, h); ctx.imageSmoothingEnabled = !pixel; ctx.drawImage(from, 0, 0, w, h);
  }

  async function make() {
    const [width, height] = sizeOf(), all = count(effect.duration, want.fps), flying = new Set(), hands = packers(AT_ONCE); let film = '', failed = null;
    busy = true; halt = false; setChildren(place, show); paint();
    const line = el('i', {}), words = el('span', { class: 'k-job-words' }), stop = button('Остановить', { class: 'is-small', on: () => { halt = true; stop.disabled = true; } });
    say(el('div', { class: 'k-job' }, words, el('span', { class: 'k-job-line', 'aria-hidden': 'true' }, line), stop));
    try {
      film = (await app.act('film_begin', { kind: want.kind, width, height, fps: want.fps, count: all, name: R.engineName(doc) || doc.title })).film;
      const brush = painter(shot, pixel, want); brush.size(width, height);
      let seen = 0;
      for (let i = 0; i < all && !halt && !failed; i += 1) {
        words.textContent = `Рисую кадр ${i + 1} из ${all}`; line.style.width = `${i / all * 100}%`;
        const picture = brush.at(i / want.fps);
        if (performance.now() - seen > 250) { mirror(picture); seen = performance.now(); }
        const sent = hands.pack(width, height, brush.points(hands.spare())).then(data => app.act('film_frame', { film, i, data })).catch(e => { failed ||= e; }).finally(() => flying.delete(sent));
        flying.add(sent);
        if (flying.size >= AT_ONCE) await Promise.race(flying);
      }
      await Promise.all(flying);
      if (failed) throw failed;
      if (halt) { say(el.note({}, 'Остановлено.')); return; }
      const order = await app.project.start({ operation: R.FILM, inputs: {}, params: { film } }), bar = jobLine(app.project, order, x => toast(x, true));
      job = order.id; say(bar);
      const end = await app.project.watch(job, now => bar.set(now)); job = null;
      if (end.status === 'cancelled') { say(el.note({}, 'Остановлено.')); return; }
      if (end.status !== 'preview') throw new Error(end.error || 'Ролик не собрался');
      film = '';
      const made = app.project.made(end, 'film', `${doc.title} ${width}×${height}`), weight = end.outputs.film.size;
      if (want.kind === 'plain') setChildren(place, el('video', { class: 'ef-film-show', src: made.url, controls: true, loop: true, autoplay: true, muted: true, playsinline: true }));
      say(el('p', { class: 'ef-made' }, el('span', {}, `Готово${weight ? `: ${number(weight / 1048576, weight > 1e7 ? 0 : 1)} МБ` : ''}`)), el('div', { class: 'ef-acts' }, saveLink(made),
        inside() ? button('В карточку вещи', { class: 'is-small', on: () => toThing(app.project, [{ root: 'companion', path: made.path, role: 'video', label: doc.title }], doc.title, text => state.append(el.note({}, text))) }, 'dossier') : null));
    } catch (e) { say(el('p', { class: 'k-bad' }, e.message)); } finally {
      busy = false; job = null; hands.dispose();
      if (film) app.act('film_drop', { film }).catch(() => {});
      if (gone) shot.dispose(); else paint();
    }
  }

  go.disabled = true; paint(); say(el.note({}, 'Готовлю кадр…'));
  try {
    shot = await view.shot(effect);
    if (gone) { shot.dispose(); return; }
    go.disabled = false; say(); draw();
  } catch (e) { say(el('p', { class: 'k-bad' }, e.message)); }
}
