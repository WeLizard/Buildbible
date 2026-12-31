// The player of the kit: a video or a recording with its own controls. It takes its file only near the screen and gives it back
// when it is scrolled far away: hundreds of loaded players starve the browser (black frames, nothing loads) and the Studio that
// serves the files. The numbers are plain functions, tested without a browser.
import { button, el, relabel, setChildren } from './kit.mjs';
import { clock } from './wave.mjs';

export const FRAME = 1 / 24;
export const SPEEDS = [1, 0.5, 0.25], SOUND_SPEEDS = [1, 1.5, 2, 0.5];
const TRIES = 5;  // a file that did not open (the Studio was restarting) is asked for again; the browser never does it by itself

/** «0:07», «12:03», «1:02:03» */
export function minutes(seconds) {
  const s = Math.floor(Number.isFinite(seconds) ? Math.max(0, seconds) + 1e-6 : 0), two = n => String(n).padStart(2, '0');
  return s < 3600 ? `${Math.floor(s / 60)}:${two(s % 60)}` : `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`;
}
export const speedWords = speed => `${String(speed).replace('.', ',')}x`;
export const nextSpeed = (speed, all = SPEEDS) => all[(all.indexOf(speed) + 1) % all.length];
/** How far an arrow goes in a recording: a sound of a second and an hour of talk are both walked through in some sixty steps. */
export const soundStep = length => Math.min(5, Math.max(0.05, (length || 0) / 60));
/** The moment ``n`` frames away, inside the film. */
export const framesAway = (at, n, length, frame = FRAME) => Math.min(Math.max(0, at + n * frame), length > 0 ? length : Infinity);

/** The stretch between two moments, in their order and inside the recording; null when it is shorter than a frame. */
export function stretchOf(a, b, length, least = FRAME) {
  const [from, to] = [Math.min(a, b), Math.max(a, b)].map(t => Math.min(Math.max(0, t), length));
  return to - from < least ? null : [from, to];
}
/** Where it plays on: while a stretch is chosen only that is played, over and over. */
export const inStretch = (at, stretch) => (!stretch || (at >= stretch[0] - 0.05 && at < stretch[1]) ? at : stretch[0]);
/** The first stretch of a recording: from this moment, long enough to be taken by its ends. */
export function stretchAt(at, length) {
  const long = Math.min(length, Math.max(FRAME * 4, Math.min(2, length / 4))), from = Math.min(Math.max(0, at), length - long);
  return [from, from + long];
}
/** The one of ``moments`` that lies within ``reach`` of ``at``: a pull takes hold of it; ``at`` itself when there is none. */
export const stickTo = (at, moments, reach) => moments.filter(t => t !== null && Math.abs(t - at) <= reach).sort((a, b) => Math.abs(a - at) - Math.abs(b - at))[0] ?? at;
/** Which of the marks is pressed at ``x``, or -1: the nearest one, of two that lie there the shorter, of two alike the one whose middle is
 *  nearer. ``boxes``: [[left, right]]. Marks of neighbouring moments all but lie on each other, the upper one must not take every press. */
export const markAt = (x, boxes) => boxes.map(([a, b], i) => [Math.max(a - x, x - b, 0), Math.round(b - a), Math.abs((a + b) / 2 - x), i]).sort((p, q) => p[0] - q[0] || p[1] - q[1] || p[2] - q[2])[0]?.[3] ?? -1;
/** Where the film stands once a stretch is chosen: on the frame something was drawn on, when the stretch has it, or else at its beginning. */
export const restOf = ([from, to], anchor = null) => (anchor !== null && anchor >= from && anchor <= to ? anchor : from);
/** «0:03», «0:03,2»: a moment as short as it can be told. */
export function moment(seconds) {
  const tenths = Math.round((Number.isFinite(seconds) ? Math.max(0, seconds) : 0) * 10);
  return `${minutes(Math.floor(tenths / 10))}${tenths % 10 ? `,${tenths % 10}` : ''}`;
}

/** A film recorded by a browser does not tell how long it is: the browser finds the end when it is sent there. ``length`` is 0 until it
 *  is known, ``now`` the moment shown (while the end is being looked for: the one it comes back to), ``go(seconds)`` changes it. */
export function endOf(media) {
  let back = null;
  media.addEventListener('emptied', () => { back = null; });
  media.addEventListener('loadedmetadata', () => { if (media.duration === Infinity) { back = media.currentTime; media.currentTime = 1e7; } });
  media.addEventListener('durationchange', () => { if (back === null || !Number.isFinite(media.duration)) return; const to = back; back = null; media.currentTime = Math.min(to, media.duration); });
  return {
    get length() { return Number.isFinite(media.duration) ? media.duration : 0; },
    get now() { return back ?? media.currentTime; },
    go(seconds) { if (back === null) media.currentTime = seconds; else back = seconds; },
  };
}

let loudness = 1;  // set in one player, it is the loudness of them all
let watcher = null;
const near = () => (watcher ||= new IntersectionObserver(entries => { for (const e of entries) e.target.near?.(e.isIntersecting); }, { rootMargin: '800px 0px' }));

/** ``sound``: a recording, there is nothing to look at. ``stretches``: a part of it can be chosen on a line of its own over the slider;
 *  ``full()``: what «На весь экран» does instead of the browser's own; ``more``: buttons of the page among the others. The node has
 *  ``toggle()``, ``step(n)`` (frames of a video, ``soundStep`` of a recording), ``go(seconds)``, ``choose([from, to] | null)`` and
 *  ``stretch``, ``now`` — the moment shown, ``media``, ``frame`` — how long a frame is, for whoever knows it, and ``drop()`` for a player
 *  that is not needed any more. ``sight`` and ``controls`` are its two halves: a page may show them elsewhere for a while, then it says ``hold(true)``.
 *  ``edge(i)`` puts an end of the part to the moment shown, ``flags([{at, until, colour, words, act, chosen}])`` marks moments over the slider,
 *  a press on a mark does its ``act``. ``anchor``: the moment something was drawn at, or null: a part is measured from it, the film comes back
 *  to it, and a press beside the part only moves the film. ``tag({at, until, node} | null)`` holds ``node`` over that place of the line.
 *  ``ontime()`` is called whenever another moment is shown, ``onstretch(moved)`` when another part is chosen; ``moved``: it is the same part,
 *  one of its ends was moved. */
export function film(url, { label = '', sound = false, stretches = false, full: whole = null, more = [] } = {}) {
  const media = el(sound ? 'audio' : 'video', { preload: 'metadata', loop: !sound, playsinline: !sound, 'aria-label': label, 'data-src': url });
  media.muted = !sound;
  const end = endOf(media);
  const said = el('p', { class: 'k-film-said', hidden: true }), time = el('output', { class: 'k-film-time' });
  const sign = (name, words, act) => { const b = button('', { class: 'is-sign is-bare', 'aria-label': words, title: words, on: act }, name); b.now = ''; b.say = (n, w) => { if (b.now === n) return; b.now = n; relabel(b, '', n); b.title = w; b.setAttribute('aria-label', w); }; return b; };
  const go = sign('play', 'Смотреть', () => node.toggle()), loud = sign('mute', 'Включить звук', () => { media.muted = !media.muted; });
  const line = el('input', { type: 'range', min: 0, max: 1, step: 'any', value: 0, 'aria-label': 'Место в записи' });
  const full = sound ? null : sign('full', 'На весь экран', () => { if (whole) whole(); else if (document.fullscreenElement) document.exitFullscreen(); else if (node.requestFullscreen) node.requestFullscreen(); else media.webkitEnterFullscreen?.(); });
  const volume = el('input', { type: 'range', min: 0, max: 1, step: 0.05, 'aria-label': 'Громкость', on: { input: () => { loudness = media.volume = Number(volume.value); media.muted = !loudness; }, keydown: ev => ev.key.startsWith('Arrow') && ev.stopPropagation() } });
  const speed = button(speedWords(1), { class: 'is-small k-film-speed', title: sound ? 'Скорость: нажмите, чтобы сменить' : 'Скорость: нажмите, чтобы замедлить', on: () => { media.playbackRate = media.defaultPlaybackRate = nextSpeed(media.playbackRate, sound ? SOUND_SPEEDS : SPEEDS); } });
  const frames = [[-1, '−1к', 'Кадр назад (стрелка влево)'], [1, '+1к', 'Кадр вперёд (стрелка вправо)']].map(([n, words, hint]) => button(words, { class: 'is-small', title: hint, on: () => node.step(n) }));
  const grips = ['from', 'to'].map((side, i) => el('button', { type: 'button', class: `k-lane-grip is-${side}`, role: 'slider', 'aria-label': i ? 'Конец участка' : 'Начало участка', title: 'Потяните, чтобы сдвинуть край',
    on: { keydown: ev => { const n = { ArrowLeft: -1, ArrowRight: 1 }[ev.key]; if (!n) return; ev.preventDefault(); ev.stopPropagation(); const ends = [...stretch]; ends[i] += n * (sound ? soundStep(end.length) : node.frame); if (ends[1] - ends[0] >= FRAME) { node.choose(stretchOf(...ends, end.length), true); node.go(stretch[i]); } } } }));
  const part = el('span', { class: 'k-lane-part', hidden: true }, grips), marks = el('span', { class: 'k-lane-marks' }), tagBox = el('span', { class: 'k-lane-tag', hidden: true }), lane = stretches ? el('div', { class: 'k-lane', title: 'Потяните по этой линии, чтобы выделить участок' }, el('small', {}, 'потяните, чтобы выделить участок'), marks, part, tagBox) : null;
  const cut = stretches ? button('', { class: 'is-sign is-bare k-film-cut', title: 'Выделить участок', 'aria-label': 'Участок', 'aria-pressed': 'false', on: () => { attach(); if (stretch) node.choose(null); else known(() => { if (!stretch) node.choose(stretchAt(node.anchor ?? end.now, end.length)); }); } }, 'stretch') : null;
  const bar = el('div', { class: 'k-film-bar' }, go, el('span', { class: 'k-slider' }, lane, line), sound ? time : null, el('span', { class: 'k-film-loud' }, loud, el('span', { class: 'k-slider k-film-volume' }, volume)), sound ? [cut, more, speed] : full);
  const node = el('div', { class: `k-film${sound ? ' is-sound' : ''}` }, el('div', { class: 'k-film-box' }, media, said), el('div', { class: 'k-film-controls' }, bar, sound ? null : el('div', { class: 'k-film-line' }, time, el('span', { class: 'k-film-gap' }), cut, more, speed, frames)));
  let held = false, tries = 0, at = 0, again = 0, stretch = null, kept = false, flagged = [], tagged = null;
  // The line of the parts and its button stand there before the film has told how long it is. What the hand does with them by then is not
  // lost: it is done as soon as that is known, unless the film is let go of or another part is chosen first.
  let waiting = [];
  const known = act => { if (end.length && !waiting.length) act(); else waiting.push(act); };
  media.addEventListener('durationchange', () => { if (end.length) for (const act of waiting.splice(0)) act(); });

  const paint = () => {
    const { length } = end, now = held ? end.now : at, write = sound && length < 60 ? s => clock(s) : minutes, words = `${write(now)} / ${write(length)}`;
    if (length) { line.max = length; line.value = now; line.style.setProperty('--b', `${now / length * 100}%`); }
    if (time.textContent !== words) { time.textContent = words; line.setAttribute('aria-valuetext', words); }
    go.say(media.paused ? 'play' : 'pause', media.paused ? 'Смотреть (пробел)' : 'Пауза (пробел)');
    loud.say(media.muted ? 'mute' : 'speaker', media.muted ? 'Включить звук' : 'Выключить звук');
    const heard = media.muted ? 0 : media.volume;
    if (Number(volume.value) !== heard || !volume.style.length) { volume.value = heard; volume.style.setProperty('--b', `${heard * 100}%`); }
    if (speed.textContent !== speedWords(media.playbackRate)) relabel(speed, speedWords(media.playbackRate));
    speed.setAttribute('aria-pressed', String(media.playbackRate !== 1));
    paintPart(length);
    node.ontime?.();
  };
  function paintPart(length) {
    if (!lane) return;
    media.loop = !sound || Boolean(stretch);
    if (marks.dataset.of !== String(length)) {
      marks.dataset.of = length;
      const long = f => Math.max(0, Math.min(length, f.until ?? f.at) - f.at);   // the shorter ones lie above: each can be pressed
      setChildren(marks, length ? [...flagged].sort((a, b) => long(b) - long(a)).map(f => Object.assign(el('i', { class: [f.act && 'is-open', f.chosen && 'is-chosen'].filter(Boolean).join(' ') || null, title: f.words,
        style: `left: ${Math.min(1, f.at / length) * 100}%; width: ${long(f) / length * 100}%; background: ${f.colour}` }), { flag: f })) : null);
    }
    tagBox.hidden = !tagged || !length;
    if (!tagBox.hidden) tagBox.style.setProperty('--at', `${Math.min(1, (tagged.at + Math.min(length, tagged.until ?? tagged.at)) / 2 / length) * 100}%`);
    part.hidden = !stretch || !length;
    if (part.hidden) return;
    part.style.left = `${stretch[0] / length * 100}%`; part.style.width = `${(stretch[1] - stretch[0]) / length * 100}%`;
    grips.forEach((g, i) => { const words = moment(stretch[i]); if (g.getAttribute('aria-valuetext') !== words) { g.setAttribute('aria-valuetext', words); g.setAttribute('aria-valuenow', stretch[i].toFixed(2)); } });
  }
  const say = text => { said.hidden = !text; setChildren(said, text ? [text, ' ', el('a', { class: 'k-link', href: url, target: '_blank', rel: 'noopener' }, 'Открыть отдельно')] : null); };
  const attach = () => { if (held) return; held = true; media.src = url; if (at) media.currentTime = at; };
  const detach = () => { if (!held || !media.paused) return; clearTimeout(again); at = end.now; held = false; waiting = []; media.removeAttribute('src'); media.load(); };
  const round = () => { const to = media.paused ? media.currentTime : inStretch(media.currentTime, stretch); if (to !== media.currentTime) media.currentTime = to; };
  const run = () => { round(); paint(); if (!media.paused && node.isConnected) requestAnimationFrame(run); };

  if (lane) {
    // A pull along the line makes a part, a pull at an end moves that end; the picture follows the hand. A press without a pull lets the part go.
    let pull = null;
    const under = ev => { const r = lane.getBoundingClientRect(); return Math.min(1, Math.max(0, (ev.clientX - r.left) / (r.width || 1))) * end.length; };
    // The hand need not hit the very frame: near the moment shown, or the one something was drawn at, that moment is taken.
    const near = (ev, moments) => stickTo(under(ev), moments, 9 / (lane.getBoundingClientRect().width || 1) * end.length);
    const flagAt = x => { const open = [...marks.children].filter(n => n.flag.act); return open[markAt(x, open.map(n => { const r = n.getBoundingClientRect(); return [r.left, r.right]; }))]?.flag; };
    lane.addEventListener('pointerdown', ev => {
      if (tagBox.contains(ev.target)) return;
      attach();
      if (ev.button) return;
      lane.setPointerCapture(ev.pointerId); ev.preventDefault();
      known(() => press(ev));
    });
    const press = ev => {
      const i = grips.indexOf(ev.target.closest('.k-lane-grip')), to = i < 0 ? [node.anchor, end.now] : [node.anchor], from = i < 0 ? near(ev, to) : stretch[1 - i];
      pull = { x: ev.clientX, from, to: to.filter(t => t !== from), was: stretch, moved: false, going: !media.paused, grip: i >= 0, flag: ev.target.closest('i') ? flagAt(ev.clientX) : null };
      if (i >= 0) grips[i].focus({ preventScroll: true });
    };
    const move = ev => {
      if (!pull || (!pull.moved && Math.abs(ev.clientX - pull.x) < 4)) return;
      if (!pull.moved) { pull.moved = true; media.pause(); lane.classList.add('is-pulled'); }
      const at = near(ev, pull.to);
      stretch = stretchOf(pull.from, at, end.length) || stretch;
      node.go(at);
    };
    const done = ev => {
      if (!pull) return;
      const { moved, was, going, grip, flag } = pull;
      pull = null; lane.classList.remove('is-pulled');
      if (moved) { node.go(stretch ? restOf(stretch, node.anchor) : under(ev)); if (going) media.play().catch(() => {}); if (stretch !== was) node.onstretch?.(grip); }
      else if (flag?.act && ev.type === 'pointerup') flag.act();
      else if (!grip) { node.go(under(ev)); if (was && node.anchor === null) node.choose(null); }
    };
    lane.addEventListener('pointermove', ev => { if (ev.buttons) known(() => move(ev)); });
    for (const name of ['pointerup', 'pointercancel']) lane.addEventListener(name, ev => known(() => done(ev)));
  }
  for (const ev of ['pause', 'timeupdate', 'durationchange', 'volumechange', 'ratechange', 'seeked']) media.addEventListener(ev, paint);
  media.addEventListener('play', () => { if (media.volume !== loudness && loudness) media.volume = loudness; run(); });
  media.addEventListener('loadeddata', () => { tries = 0; say(''); });
  media.addEventListener('error', () => {
    if (!held) return;
    if (tries >= TRIES) { say('Браузер не открыл этот файл.'); return; }
    tries += 1;
    again = setTimeout(() => { if (held) media.src = `${url}&retry=${tries}`; }, 2000 * tries);  // a new address starts a new load
  });
  media.addEventListener('click', () => node.toggle());
  media.addEventListener('dblclick', () => full?.click());
  line.addEventListener('input', () => node.go(Number(line.value)));
  line.addEventListener('keydown', ev => { const n = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[ev.key]; if (n) { ev.preventDefault(); ev.stopPropagation(); node.step(n); } });

  Object.assign(node, {
    media, frame: FRAME, sight: node.firstElementChild, controls: node.lastElementChild, ontime: null, onstretch: null, anchor: null,
    choose(ends, moved = false) { stretch = ends; waiting = []; cut?.setAttribute('aria-pressed', String(Boolean(stretch))); if (cut) cut.title = stretch ? 'Снять выделение' : 'Выделить участок'; paint(); node.onstretch?.(moved); },
    toggle() { attach(); if (media.paused) media.play().catch(() => {}); else media.pause(); },
    step(n) { attach(); if (!sound) media.pause(); end.go(framesAway(end.now, n, end.length, sound ? soundStep(end.length) : node.frame)); },
    go(seconds) { attach(); end.go(seconds); paint(); },
    drop() { near().unobserve(node); media.pause(); detach(); },
    edge(i) { attach(); const t = end.now, ends = stretch ? [...stretch] : node.anchor !== null ? [node.anchor, node.anchor] : i ? [t - 2, t] : [t, t + 2]; ends[i] = t; if (end.length && ends[0] < ends[1]) node.choose(stretchOf(...ends, end.length), Boolean(stretch)); },
    flags(list) { flagged = list; delete marks.dataset.of; paint(); },
    tag(what) { tagged = what; if (what && tagBox.firstChild !== what.node) setChildren(tagBox, what.node); paintPart(end.length); },
    near: on => { if (on) attach(); else if (!kept) detach(); },
    hold(on) { kept = on; if (on) attach(); },
  });
  Object.defineProperties(node, { stretch: { get: () => stretch }, now: { get: () => end.now } });
  near().observe(node);
  paint();
  return node;
}
