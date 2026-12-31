// Pictures in a card: one that opens large by a press, or many behind one another (the frames of a video, the sheets of a take)
// with a slider, steps and a slow run. The node of many has ``toggle()``, ``step(n)``, ``turn(i)`` and ``drop()``, like the player of a video.
import { button, el, icon, windowOf } from '/static/kit/kit.mjs';

const SMALL = 900;        // pixels of a picture in a card; the whole one opens by a press
const BEAT = 1000 / 12;   // the frames run no faster than this, and never before the next one has come

/** ``pages``: [{name, url, words}]; ``page()`` of the node of many is the one shown. ``full()``: what a press does instead of a window of
 *  its own. While the page holds it large (``hold(true)``) the file itself is shown, not its small copy; ``onpage()`` is called when another
 *  picture stands there. */
export function pictures(pages, { full = null } = {}) {
  let n = 0, running = 0, runs = 0, timer = 0, tries = 0, held = false;   // running: the number of the run that goes on, 0 when none does
  const img = el('img', { class: 'rb-picture', loading: 'lazy' });
  const large = el.action({ class: 'rb-open', title: 'Открыть крупно', on: () => {
    stop();
    if (full) { full(); return; }
    const big = windowOf(pages[n].name, el('img', { src: pages[n].url, alt: pages[n].name, title: 'Закрыть', on: () => big.close() }), { class: 'rb-big' });
  } }, img);
  const small = page => `${page.url}&small=${SMALL}`;
  const show = () => { tries = 0; img.src = held && !running ? pages[n].url : small(pages[n]); img.alt = pages[n].name; };
  const hold = on => { if (held === on) return; held = on; large.title = on ? 'Свернуть' : 'Открыть крупно'; show(); };
  img.addEventListener('load', () => node.onpage?.());
  img.addEventListener('error', () => { if (tries < 5) { tries += 1; const page = pages[n]; timer = setTimeout(() => { if (page === pages[n]) img.src = `${page.url}&retry=${tries}`; }, 2000 * tries); } });
  const stop = () => { const was = running; running = 0; clearTimeout(timer); words(); if (was && held) show(); };
  let words = () => {}, node;
  if (pages.length < 2) { node = Object.assign(el('div', { class: 'rb-pages' }, large), { sight: img, hold, onpage: null }); show(); return node; }

  const line = el.range({ min: 1, max: pages.length, step: 1, 'aria-label': 'Место в ряду' }), said = el('output', { class: 'rb-page-now' });
  const run = button('', { class: 'is-sign is-bare', on: () => node.toggle() }, 'play');
  words = () => {
    line.value = n + 1; line.style.setProperty('--b', `${n / (pages.length - 1) * 100}%`);
    said.textContent = [`${n + 1} / ${pages.length}`, pages[n].words].filter(Boolean).join(', ');
    line.setAttribute('aria-valuetext', said.textContent);
    const what = running ? 'Остановить (пробел)' : 'Прокрутить подряд (пробел)';
    run.title = what; run.setAttribute('aria-label', what); run.replaceChildren(icon(running ? 'pause' : 'play') || '');
  };
  const go = to => { n = Math.min(Math.max(0, to), pages.length - 1); show(); words(); };
  /** The next one is fetched while this one stands: a slow disk makes the run slower, it does not skip. */
  function on() {
    const mine = running, since = performance.now(), next = new Image(), to = (n + 1) % pages.length;
    const then = () => { if (mine === running) timer = setTimeout(() => { if (node.isConnected) { go(to); on(); } else stop(); }, Math.max(0, BEAT - (performance.now() - since))); };
    next.onload = then; next.onerror = then; next.src = small(pages[to]);
  }
  line.addEventListener('input', () => { const to = Number(line.value) - 1; stop(); go(to); });
  line.addEventListener('keydown', ev => { const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[ev.key]; if (by) { ev.preventDefault(); ev.stopPropagation(); node.step(by); } });
  node = Object.assign(el('div', { class: 'rb-pages' }, large, el('div', { class: 'rb-page-bar' }, run, el('span', { class: 'k-slider' }, line), said)), {
    toggle() { if (running) stop(); else { running = runs += 1; words(); on(); } },
    step(by) { stop(); go(n + by); },
    page: () => pages[n],
    turn(i) { stop(); go(i); },
    pages, sight: img, hold, onpage: null,
    drop: stop, rest: stop,
  });
  show(); words();
  return node;
}
