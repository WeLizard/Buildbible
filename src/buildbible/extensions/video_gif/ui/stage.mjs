// «Было» and «Стало» side by side, going by one time: the second of the source. A film plays by itself and leads; pictures of a GIF,
// or the ticked ones of the frames, are drawn on a canvas at the moments they stand. What comes of a stretch begins where the stretch does.
import { endOf } from '/static/kit/film.mjs';
import { frameAt } from '/static/kit/frame-at.mjs';
import { button, el, relabel, setChildren } from '/static/kit/kit.mjs';

const SPEEDS = [1, .5, .25, 2], FAR = .12;   // seconds two films may go apart before one is moved

/** A film. ``failed()``: the browser cannot show it. */
export function filmView(url, label, { failed = () => {}, ready = () => {} } = {}) {
  const media = el('video', { src: url, preload: 'auto', playsinline: true, 'aria-label': label });
  const end = endOf(media);
  let wanted = null;
  media.muted = true;
  media.addEventListener('error', () => failed()); media.addEventListener('loadedmetadata', () => ready());
  media.addEventListener('seeked', () => { if (wanted !== null) { const t = wanted; wanted = null; media.currentTime = t; } });
  return {
    node: media, film: true,
    get long() { return end.length; },
    now: () => (media.readyState >= 2 && !media.seeking && !media.paused ? media.currentTime : null),
    goes: () => !media.paused, loud(on) { media.muted = !on; },
    play(speed) { media.playbackRate = speed; if (media.paused) media.play().catch(() => {}); }, rest() { if (!media.paused) media.pause(); },
    show(t) { if (media.seeking) wanted = t; else if (Math.abs(media.currentTime - t) > .0005) media.currentTime = t; },
    away: t => (media.seeking ? 0 : Math.abs(media.currentTime - t)),
    /** Small pictures of the film at these moments, one after another; ``draw(i, picture)``. Ends when ``on()`` says no. */
    async pictures(moments, draw, on) {
      const own = el('video', { src: url, preload: 'auto', playsinline: true }); own.muted = true;
      const until = name => new Promise((done, bad) => { own.addEventListener(name, done, { once: true }); own.addEventListener('error', bad, { once: true }); });
      try {
        await until('loadeddata');
        if (own.duration === Infinity) { const known = until('seeked'); own.currentTime = 1e7; await known; }   // recorded by a browser: it learns its length at the end
        for (const [i, t] of moments.entries()) { if (!on() || !await frameAt(own, t, { longest: 20000 })) break; if (on()) draw(i, own, own.videoWidth, own.videoHeight); }
      } catch (e) { /* the strip stays without pictures */ }
      own.removeAttribute('src'); own.load();
    },
    drop() { media.pause(); media.removeAttribute('src'); media.load(); },
  };
}

/** Pictures one after another. ``frames``: [{picture | url, ms}]; one with an address is loaded when its turn comes near. */
export function reelView(frames, label) {
  const canvas = el('canvas', { role: 'img', 'aria-label': label }), starts = [];
  let long = 0, shown = -1, wanted = 0, gone = false;
  for (const f of frames) { starts.push(long); long += f.ms / 1000; }
  const at = t => { let i = starts.length - 1; while (i > 0 && starts[i] > t + .0005) i -= 1; return i; };
  const load = async f => (f.picture ||= await new Promise((done, bad) => { const image = new Image(); image.onload = () => done(image); image.onerror = bad; image.src = f.url; }));
  async function draw(i) {
    wanted = i; if (i === shown || !frames[i]) return;
    const picture = frames[i].picture || await load(frames[i]).catch(() => null);
    if (!picture || wanted !== i || gone) return;
    const w = picture.naturalWidth || picture.width, h = picture.naturalHeight || picture.height, g = canvas.getContext('2d');
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    g.clearRect(0, 0, w, h); g.drawImage(picture, 0, 0); shown = i;
    for (let k = 1; k < 6; k += 1) { const next = frames[(i + k) % frames.length]; if (next && !next.picture) load(next).catch(() => {}); }
  }
  draw(0);
  return {
    node: canvas, long, now: () => null, goes: () => false, loud() {}, play() {}, rest() {}, show(t) { draw(at(t)); }, away: () => 0,
    /** The moment of the picture ``n`` away from the one at ``t``. */
    beside(t, n) { return starts[Math.min(starts.length - 1, Math.max(0, at(t) + n))]; },
    async pictures(moments, put, on) { for (const [i, t] of moments.entries()) { const p = await load(frames[at(t)]).catch(() => null); if (!on()) return; if (p) put(i, p, p.naturalWidth || p.width, p.naturalHeight || p.height); } },
    drop() { gone = true; if (frames.some(f => f.picture?.close)) for (const f of frames) f.picture?.close?.(); },
  };
}

/** An animation the browser plays by itself: it cannot be led, only looked at. */
export const imageView = (url, label) => ({ node: el('img', { src: url, alt: label }), alone: true, long: 0, now: () => null, goes: () => false, loud() {}, play() {}, rest() {}, show() {}, away: () => 0, async pictures() {}, drop() {} });

/** ``seen(t)`` hears the second of the source that is on the screen. */
export function stage({ seen }) {
  const side = (title, look) => {
    const words = el('span', {}), box = el('div', { class: 'vg-box' }), empty = el('p', { class: 'vg-empty' });
    const node = el('figure', { class: `vg-side ${look}` }, el('figcaption', {}, title, words), box);
    return { node, box, empty, words, view: null };
  };
  const was = side('Было', 'is-was'), now = side('Стало', 'is-now');
  const go = button('', { class: 'is-sign', 'aria-label': 'Смотреть', title: 'Смотреть (пробел)', on: () => own.toggle() }, 'play'), time = el('output', { class: 'vg-time' });
  const steps = [[-1, '−1к', 'Кадр назад (стрелка влево)'], [1, '+1к', 'Кадр вперёд (стрелка вправо)']].map(([n, words, title]) => button(words, { class: 'is-small', title, on: () => own.step(n) }));
  const pace = button('1x', { class: 'is-small', title: 'Скорость: нажмите, чтобы сменить', on: () => { speed = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length]; relabel(pace, `${String(speed).replace('.', ',')}x`); pace.setAttribute('aria-pressed', String(speed !== 1)); } });
  const loud = button('Звук', { class: 'is-small', 'aria-pressed': 'false', title: 'Слышно исходный ролик', on: () => { hear = !hear; loud.setAttribute('aria-pressed', String(hear)); was.view?.loud(hear); } }, 'speaker');
  const full = button('', { class: 'is-small is-sign', 'aria-label': 'На весь экран', title: 'Сравнить на весь экран', on: () => (document.fullscreenElement ? document.exitFullscreen() : pair.requestFullscreen?.()) }, 'full');
  const pair = el('div', { class: 'vg-pair' }, was.node, now.node), tools = el('div', { class: 'vg-play' }, go, steps, time, el('span', { class: 'vg-gap' }), loud, pace, full);
  let from = 0, to = 0, whole = 0, begin = 0, frame = 1 / 24, t = 0, speed = 1, on = false, hear = false, last = 0;

  const there = view => Math.min(Math.max(0, t - begin), Math.max(0, (view.long || Infinity) - .001));
  const place = (view, moment) => { if (view) view.show(moment); };
  function face() { const a = on ? 'pause' : 'play', words = on ? 'Пауза (пробел)' : 'Смотреть (пробел)'; if (go.dataset.now !== a) { go.dataset.now = a; relabel(go, '', a); go.title = words; go.setAttribute('aria-label', on ? 'Пауза' : 'Смотреть'); } }
  function put(moment) { t = moment; place(was.view, t); if (now.view) place(now.view, there(now.view)); seen(t); }
  function run(stamp) {
    if (!on) return;
    if (!pair.isConnected) { own.rest(); return; }
    const past = last ? Math.min(.25, (stamp - last) / 1000) : 0; last = stamp;
    const led = was.view?.film ? was.view.now() : now.view?.film && t >= begin ? now.view.now() : null;
    if (led !== null) t = was.view?.film ? led : begin + led; else if (!was.view?.film || !was.view.goes()) t += past * speed;
    if (t >= to - .001) { put(from); }
    was.view?.play(speed);
    if (!was.view?.film) place(was.view, t);
    if (now.view) {
      const at = t - begin, inside = at >= 0 && (!now.view.long || at < now.view.long);
      if (now.view.film && inside) { if (now.view.away(at) > FAR * Math.max(1, speed) && was.view?.film) now.view.show(at); now.view.play(speed); } else { now.view.rest(); place(now.view, there(now.view)); }
    }
    seen(t); requestAnimationFrame(run);
  }
  function set(which, view, words = '', empty = '') {
    which.view?.drop(); which.view = view;
    setChildren(which.words, words); which.node.toggleAttribute('data-empty', !view);
    setChildren(which.box, view ? view.node : empty);
    if (view) { which.view.loud(which === was && hear); place(view, which === was ? t : there(view)); }
  }
  const own = {
    pair, tools, time,
    /** The source and what is known of it: ``long`` seconds, ``step`` — how long its picture stands. */
    source(view, { words = '', empty = '', long = 0, step = 1 / 24, shape = 16 / 9, sound = false } = {}) { own.rest(); set(was, view, words, empty); whole = long; frame = step; loud.hidden = !sound; pair.style.setProperty('--shape', shape); pair.toggleAttribute('data-tall', shape < 1); },
    /** What came of it; ``at``: the second of the source it begins with. */
    result(view, { words = '', empty = '', at = 0 } = {}) { begin = at; set(now, view, words, empty); if (view && t < at) put(at); },
    words(text) { setChildren(now.words, text); },
    stretch(a, b) { from = a; to = b; }, get at() { return t; }, get goes() { return on; }, get view() { return was.view; },
    go(moment) { put(Math.min(Math.max(0, moment), whole || moment)); },
    step(n) { own.rest(); const reel = was.view?.beside; own.go(reel ? reel(t, n) : (Math.round(t / frame - .1) + n + .1) * frame); },   // a hair inside the frame: at its very edge some files show the one before
    toggle() { if (on) own.rest(); else own.play(); },
    play() { if (!was.view && !now.view) return; if (t < from - .001 || t >= to - .05) put(from); on = true; last = 0; face(); requestAnimationFrame(run); },
    rest() { on = false; was.view?.rest(); now.view?.rest(); face(); },
  };
  face();
  return own;
}
