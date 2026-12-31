// The sound part of the kit: a recording drawn as a wave with its time, a piece chosen on it, and one player for the page.
// The numbers (peaks, ticks, borders of a piece) are plain functions, tested without a browser.
import { el, icon } from './kit.mjs';

// ---- numbers ---------------------------------------------------------------------------------------------------

const BLOCK = 256;  // samples in one step of the coarse copy that far views are drawn from

/** Lowest and highest sample of every block of a channel: [min, max, min, max…]. */
export function blocksOf(data, size = BLOCK) {
  const out = new Float32Array(Math.ceil(data.length / size) * 2);
  for (let b = 0, i = 0; i < data.length; b += 2) {
    let lo = Infinity, hi = -Infinity;
    for (const end = Math.min(i + size, data.length); i < end; i += 1) { if (data[i] < lo) lo = data[i]; if (data[i] > hi) hi = data[i]; }
    out[b] = lo; out[b + 1] = hi;
  }
  return out;
}

/** What each of ``width`` columns shows of the samples ``from``…``to``: [min, max] pairs; nothing to show is 0, 0. */
export function columns(data, blocks, from, to, width, size = BLOCK) {
  const out = new Float32Array(width * 2), step = (to - from) / width, coarse = step >= size * 2;
  for (let x = 0; x < width; x += 1) {
    let a = Math.floor(from + x * step), b = Math.max(a + 1, Math.floor(from + (x + 1) * step)), lo = Infinity, hi = -Infinity;
    if (coarse) {
      a = Math.max(0, Math.floor(a / size)); b = Math.min(blocks.length / 2, Math.ceil(b / size));
      for (let i = a; i < b; i += 1) { if (blocks[i * 2] < lo) lo = blocks[i * 2]; if (blocks[i * 2 + 1] > hi) hi = blocks[i * 2 + 1]; }
    } else {
      a = Math.max(0, a); b = Math.min(data.length, b);
      for (let i = a; i < b; i += 1) { if (data[i] < lo) lo = data[i]; if (data[i] > hi) hi = data[i]; }
    }
    if (hi >= lo) { out[x * 2] = lo; out[x * 2 + 1] = hi; }
  }
  return out;
}

const STEPS = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];

/** Seconds that are written under the wave between ``from`` and ``to``, no closer than ``room`` pixels. */
export function ticks(from, to, width, room = 72) {
  const need = (to - from) * room / Math.max(1, width), step = STEPS.find(s => s >= need) || STEPS.at(-1), out = [];
  for (let n = Math.ceil(from / step - 1e-6); n * step <= to + step * 1e-6; n += 1) out.push(Number((n * step).toFixed(3)));
  return { step, at: out };
}

/** «0,8 с», «1:05», «1:05,25»: as exact as the step asks. */
export function clock(seconds, step = 0.1) {
  const digits = step >= 1 ? 0 : step >= 0.1 ? 1 : step >= 0.01 ? 2 : 3, s = Math.max(0, Number(seconds) || 0);
  const round = Number(s.toFixed(digits));
  if (round < 60) return `${round.toFixed(digits).replace('.', ',')} с`;
  const m = Math.floor(round / 60), rest = (round - m * 60).toFixed(digits).replace('.', ',');
  return `${m}:${(round - m * 60) < 10 ? '0' : ''}${rest}`;
}

/** A piece inside a recording: in order, inside its length, at least ``least`` seconds long; null when there is none. */
export function pieceIn(a, b, length, least = 0.02) {
  let from = Math.max(0, Math.min(a, b)), to = Math.min(length, Math.max(a, b));
  if (!(length > 0) || !(to > from) || length < least) return null;
  if (to - from < least) { to = Math.min(length, from + least); from = Math.max(0, to - least); }
  return { from: Number(from.toFixed(3)), to: Number(to.toFixed(3)) };
}

/** The view ``{a, b}`` made ``times`` closer around the second ``at``, kept inside the recording. */
export function closer({ a, b }, times, at, length, least = 0.05) {
  const span = Math.min(length, Math.max(Math.min(least, length), (b - a) / times)), share = b > a ? (at - a) / (b - a) : 0.5;
  const start = Math.min(Math.max(0, at - share * span), length - span);
  return { a: start, b: start + span };
}

// ---- a recording --------------------------------------------------------------------------------------------------

const LONG = 600;      // seconds: a longer recording is read at a lower rate, for the picture alone
const LOW_RATE = 8000;

function lengthOf(url) {
  return new Promise(done => {
    const a = new Audio(), end = v => { a.onloadedmetadata = a.onerror = null; a.removeAttribute('src'); done(v); };
    a.preload = 'metadata';
    a.onloadedmetadata = () => end(Number.isFinite(a.duration) ? a.duration : 0);
    a.onerror = () => end(0);
    a.src = url;
  });
}

/** Reads a recording by its address → {seconds, channels: [{data, blocks}], rate}. */
export async function readSound(url) {
  const about = await lengthOf(url), res = await fetch(url);
  if (!res.ok) throw new Error(res.status === 404 ? 'Запись не нашлась: её перенесли или удалили' : `Запись не открылась (${res.status})`);
  const bytes = await res.arrayBuffer();
  let sound;
  try { sound = await new OfflineAudioContext(1, 1, about > LONG ? LOW_RATE : 44100).decodeAudioData(bytes); }
  catch (e) { throw new Error('Браузер не читает этот вид записи: волны не будет, но обработать её можно'); }
  const channels = [];
  for (let c = 0; c < Math.min(2, sound.numberOfChannels); c += 1) { const data = sound.getChannelData(c); channels.push({ data, blocks: blocksOf(data) }); }
  return { seconds: sound.duration, rate: sound.sampleRate, channels };
}

// ---- the player: one sound at a time ----------------------------------------------------------------------------------

const player = { audio: null, key: null, seen: null, frame: 0, from: 0, to: null, skip: null };

export function stopSound() {
  if (!player.audio) return;
  cancelAnimationFrame(player.frame);
  player.audio.pause();
  const { seen } = player;
  player.key = null; player.seen = null;
  seen?.({ playing: false, at: null });
}

/** Plays ``url`` from ``from`` to ``to`` without the piece ``skip``; the same ``key`` once more stops it. ``seen`` gets
 *  {playing, at} on every frame, {playing: false} at the end and {failed} when it does not open. */
export function playSound(key, url, { from = 0, to = null, skip = null } = {}, seen = null) {
  const again = player.key === key;
  stopSound();
  if (again) return;
  const audio = player.audio || (player.audio = new Audio());
  Object.assign(player, { key, seen, from, to, skip });
  const mine = () => player.key === key;
  if (audio.dataset.url !== url) { audio.src = url; audio.dataset.url = url; }
  const step = () => {
    if (!mine()) return;
    const at = audio.currentTime;
    if (audio.ended || (to !== null && at >= to)) { stopSound(); return; }
    if (skip && at >= skip.from && at < skip.to) audio.currentTime = skip.to;
    seen?.({ playing: true, at: audio.currentTime });
    player.frame = requestAnimationFrame(step);
  };
  const start = () => {
    if (!mine()) return;
    audio.currentTime = from;
    audio.play().then(() => { if (mine()) step(); }, () => { if (mine()) { stopSound(); seen?.({ playing: false, at: null, failed: true }); } });
  };
  seen?.({ playing: true, at: from });
  if (audio.readyState >= 1) start();
  else { audio.onloadedmetadata = () => { audio.onloadedmetadata = null; start(); }; audio.onerror = () => { audio.onerror = null; if (mine()) { stopSound(); seen?.({ playing: false, at: null, failed: true }); } }; audio.load(); }
}
export const playing = key => player.key === key;

// ---- pictures -----------------------------------------------------------------------------------------------------------

const colour = (node, name) => getComputedStyle(node).getPropertyValue(name).trim();

function sized(canvas) {
  const dpr = globalThis.devicePixelRatio || 1, w = Math.max(1, Math.round(canvas.clientWidth * dpr)), h = Math.max(1, Math.round(canvas.clientHeight * dpr));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const g = canvas.getContext('2d');
  g.clearRect(0, 0, w, h);
  return { g, w, h, dpr };
}

function trace(g, channel, from, to, x, y, w, h, fill) {
  const cols = columns(channel.data, channel.blocks, from, to, Math.max(1, Math.round(w)));
  g.fillStyle = fill;
  for (let i = 0; i < cols.length / 2; i += 1) {
    const top = y + h / 2 - cols[i * 2 + 1] * h / 2, low = y + h / 2 - cols[i * 2] * h / 2;
    g.fillRect(x + i, top, 1, Math.max(1, low - top));
  }
}

/** A small wave of a take that also shows what has been played. ``node.play()`` starts and stops it. */
export function strip(url, label) {
  const canvas = el('canvas', { class: 'k-strip', 'aria-hidden': 'true' }), said = el('span', { class: 'k-strip-time' });
  const key = {}, go = el('button', { type: 'button', class: 'k-play', 'aria-label': `Слушать: ${label}` });
  const node = el('div', { class: 'k-take-wave' }, go, canvas, said);
  let sound = null, at = null, failed = '';
  const draw = () => {
    go.replaceChildren(icon(playing(key) ? 'pause' : 'play', 20));
    go.setAttribute('aria-label', `${playing(key) ? 'Остановить' : 'Слушать'}: ${label}`);
    const { g, w, h } = sized(canvas);
    said.textContent = failed ? '' : sound ? clock(at ?? sound.seconds, 0.1) : '…';
    if (!sound) return;
    const n = sound.channels[0].data.length, done = at === null ? 0 : at / sound.seconds;
    trace(g, sound.channels[0], 0, n, 0, 0, w, h, colour(canvas, done ? '--graphite' : '--link'));
    if (done) { g.save(); g.beginPath(); g.rect(0, 0, w * done, h); g.clip(); g.clearRect(0, 0, w * done, h); trace(g, sound.channels[0], 0, n, 0, 0, w, h, colour(canvas, '--link')); g.restore(); }
  };
  const seen = s => { at = s.playing ? s.at : null; if (s.failed) { failed = 'не играет'; } draw(); node.classList.toggle('is-playing', s.playing); };
  node.play = (from = 0) => playSound(key, url, { from }, seen);
  node.stop = () => { if (playing(key)) stopSound(); };
  go.addEventListener('click', () => node.play());
  canvas.addEventListener('click', ev => { if (!sound) return; node.stop(); node.play(ev.offsetX / canvas.clientWidth * sound.seconds); });
  readSound(url).then(s => { sound = s; draw(); }, e => { failed = e.message; node.title = e.message; draw(); });
  new ResizeObserver(draw).observe(canvas);
  return node;
}

/** The big wave: time under it, a piece chosen by drawing over it, moved by its two handles or the arrow keys.
 *  ``piece(p)`` hears about every change ({from, to} or null). ``words(p)`` names the chosen piece over it. ``played(s)``
 *  hears what playSound says, whatever started the sound: a button of the page or a click on the wave. */
export function waveView({ piece, words, played = null, empty = '' }) {
  const canvas = el('canvas', { class: 'k-wave-canvas' }), head = el('i', { class: 'k-wave-head', hidden: true });
  const name = el('span', { class: 'k-piece-name' });
  const grip = side => el('button', { type: 'button', class: `k-grip is-${side}`, role: 'slider', 'aria-label': side === 'from' ? 'Начало куска' : 'Конец куска', 'data-side': side, title: 'Тяните или двигайте стрелками' });
  const grips = { from: grip('from'), to: grip('to') };
  const box = el('div', { class: 'k-piece', hidden: true }, name, grips.from, grips.to), blank = el('p', { class: 'k-wave-empty' }, empty);
  const field = el('div', { class: 'k-wave-field' }, canvas, box, head, blank), axis = el('div', { class: 'k-wave-axis', 'aria-hidden': 'true' });
  const node = el('div', { class: 'k-wave' }, field, axis), key = {};
  let sound = null, view = { a: 0, b: 1 }, chosen = null, url = '', turn = 0, at = null, locked = false;

  const width = () => field.clientWidth || 1, x = t => (t - view.a) / (view.b - view.a) * width();
  const t = clientX => { const r = field.getBoundingClientRect(); return view.a + Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * (view.b - view.a); };

  function place() {
    box.hidden = !chosen || !sound;
    if (!box.hidden) {
      const l = x(chosen.from), r = x(chosen.to), W = width();
      box.style.left = `${Math.max(-2, Math.min(W, l))}px`;
      box.style.width = `${Math.max(0, Math.min(W + 2, r) - Math.max(-2, l))}px`;
      grips.from.hidden = l < -1; grips.to.hidden = r > W + 1;
      name.textContent = words(chosen);
      for (const side of ['from', 'to']) {
        const g = grips[side];
        g.setAttribute('aria-valuemin', '0'); g.setAttribute('aria-valuemax', sound.seconds.toFixed(3)); g.setAttribute('aria-valuenow', String(chosen[side])); g.setAttribute('aria-valuetext', clock(chosen[side], 0.01));
      }
    }
    head.hidden = at === null || at < view.a || at > view.b;
    if (!head.hidden) head.style.left = `${x(at)}px`;
  }

  function draw() {
    const { g, w, h, dpr } = sized(canvas), lanes = sound ? sound.channels.length : 2;
    const marks = ticks(view.a, view.b, width());
    g.fillStyle = colour(canvas, '--line-soft');
    if (sound) for (const s of marks.at) g.fillRect(Math.round((s - view.a) / (view.b - view.a) * w), 0, Math.max(1, dpr * .75), h);
    for (let c = 1; c < lanes; c += 1) g.fillRect(0, Math.round(h * c / lanes), w, Math.max(1, dpr * .75));
    const wave = colour(canvas, '--link');
    for (let c = 0; c < lanes; c += 1) {
      const lane = h / lanes, y = lane * c + lane * .06;
      if (sound) trace(g, sound.channels[c], view.a * sound.rate, view.b * sound.rate, 0, y, w, lane * .88, wave);
      else { g.fillStyle = colour(canvas, '--line'); g.fillRect(0, Math.round(lane * (c + .5)), w, Math.max(1, dpr)); }
    }
    axis.replaceChildren(...(sound ? marks.at.map(s => { const m = el('span', { class: x(s) < 24 ? 'is-first' : x(s) > width() - 24 ? 'is-last' : '' }, clock(s, marks.step)); m.style.left = `${x(s)}px`; return m; }) : []));
    place();
  }

  function choose(next, quiet = false) { chosen = next && sound ? pieceIn(next.from, next.to, sound.seconds) : null; place(); if (!quiet) piece(chosen); }
  function look(next) { view = next; draw(); }

  // draw a new piece over the wave; a click without a movement plays from there
  field.addEventListener('pointerdown', ev => {
    if (!sound || locked || ev.button || ev.target.closest('.k-grip')) return;
    const start = t(ev.clientX), x0 = ev.clientX;
    let moved = false;
    field.setPointerCapture(ev.pointerId);
    const move = e => { if (!moved && Math.abs(e.clientX - x0) < 4) return; moved = true; choose({ from: start, to: t(e.clientX) }); };
    const up = () => { field.removeEventListener('pointermove', move); field.removeEventListener('pointerup', up); field.removeEventListener('pointercancel', up); if (!moved) listen({ from: start }); };
    field.addEventListener('pointermove', move); field.addEventListener('pointerup', up); field.addEventListener('pointercancel', up);
  });
  for (const side of ['from', 'to']) {
    const g = grips[side];
    g.addEventListener('pointerdown', ev => {
      if (ev.button || locked) return;
      ev.stopPropagation();
      g.setPointerCapture(ev.pointerId);
      const other = chosen[side === 'from' ? 'to' : 'from'];
      const move = e => { const v = t(e.clientX); choose(side === 'from' ? { from: Math.min(v, other - .02), to: other } : { from: other, to: Math.max(v, other + .02) }); };
      const up = () => { g.removeEventListener('pointermove', move); g.removeEventListener('pointerup', up); g.removeEventListener('pointercancel', up); };
      g.addEventListener('pointermove', move); g.addEventListener('pointerup', up); g.addEventListener('pointercancel', up);
    });
    g.addEventListener('keydown', ev => {
      const way = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
      if (!way || !chosen || locked) return;
      ev.preventDefault();
      const v = chosen[side] + way * (ev.shiftKey ? .1 : .01);
      choose(side === 'from' ? { from: Math.min(v, chosen.to - .02), to: chosen.to } : { from: chosen.from, to: Math.max(v, chosen.from + .02) });
    });
  }
  field.addEventListener('wheel', ev => {
    if (!sound || !(ev.ctrlKey || ev.shiftKey)) return;  // the bare wheel scrolls the page
    ev.preventDefault();
    const by = ev.deltaY || ev.deltaX;
    if (ev.shiftKey) { const span = view.b - view.a, a = Math.min(Math.max(0, view.a + Math.sign(by) * span * .15), sound.seconds - span); look({ a, b: a + span }); }
    else look(closer(view, by < 0 ? 1.4 : 1 / 1.4, t(ev.clientX), sound.seconds));
  }, { passive: false });
  new ResizeObserver(() => draw()).observe(field);

  const heard = s => { at = s.playing ? s.at : null; place(); played?.(s); };
  const stop = () => { if (playing(key)) stopSound(); };
  function listen(range = {}) { stop(); if (url) playSound(key, url, range, heard); }

  return {
    node,
    get sound() { return sound; },
    get piece() { return chosen; },
    set piece(p) { choose(p, true); },
    set locked(v) { locked = Boolean(v); node.classList.toggle('is-locked', locked); },
    /** Plays the recording, or the ``range`` of playSound, from its start. */
    listen, stop,
    /** A piece in the middle of what is seen: where a pointer cannot draw it. */
    middle() { if (sound && !locked) choose({ from: view.a + (view.b - view.a) / 3, to: view.b - (view.b - view.a) / 3 }); },
    get playing() { return playing(key); },
    zoom(times) { if (sound) look(times ? closer(view, times, chosen ? (chosen.from + chosen.to) / 2 : (view.a + view.b) / 2, sound.seconds) : { a: 0, b: sound.seconds }); },
    get whole() { return !sound || view.b - view.a >= sound.seconds - 1e-6; },
    /** Shows another recording (or none); the promise says what was read, or throws why it was not. */
    async show(next, text = '') {
      const mine = (turn += 1);
      stop();
      url = next || ''; sound = null; chosen = null; at = null; view = { a: 0, b: 1 };
      blank.textContent = next ? 'Читаю запись…' : text || empty; blank.hidden = false;
      draw();
      if (!next) return null;
      try {
        const got = await readSound(next);
        if (mine !== turn) return null;
        sound = got; view = { a: 0, b: got.seconds }; blank.hidden = true;
        draw();
        return got;
      } catch (e) { if (mine === turn) { blank.textContent = e.message; } throw e; }
    },
  };
}
