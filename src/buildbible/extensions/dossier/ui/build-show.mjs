// «Смотр» of a build (V-143): the film every take of a character goes through, beside the same film of another take. Both go together: what is
// done in one is done in the other at the same moment, though a take may have a pose more or no face yet.
import { el, icon, number, setChildren } from '/static/kit/kit.mjs';
import { timeLine } from './build-line.mjs';
import * as R from './build-rules.mjs';

const APART = .12;       // seconds two films may go apart before the other one is put right
const LAST = .04;        // at its very end a film is over and would begin anew: a moment is never that far

/** ``said()`` is told when another chapter goes: the panels name it, and the line of time stays as it is. A film: ``{src, sheet, report, words}``; one that is not there yet — ``{words, wait}``. */
export function showDesk({ said }) {
  const S = { on: false, films: [], videos: [], time: 0, plays: true, chapter: '', frame: 0 }, node = el('div', { class: 'bd-show' });
  let clock = null, press = null, list = [];

  const main = () => S.videos[0] || null, report = () => S.films[0]?.report || null;
  function drop() { for (const v of S.videos) if (v) { v.pause(); v.removeAttribute('src'); v.load(); } S.videos = []; }
  function draw() {
    drop();
    S.videos = S.films.map(f => (f.src ? Object.assign(el('video', { src: f.src, playsinline: true, preload: 'auto', 'aria-label': `Смотр, ${f.words}` }), { muted: true }) : null));
    main()?.addEventListener('loadedmetadata', () => { put(S.time); if (S.plays) play(); });
    main()?.addEventListener('click', toggle);
    if (!main() && S.videos[1]) Object.assign(S.videos[1], { loop: true, autoplay: true });      // while this one is being filmed, the other one goes by itself
    const shown = S.films.map((f, i) => el('figure', { class: 'bd-show-one' }, S.videos[i] || el('div', { class: 'bd-show-wait', role: 'status' }, f.wait), el('figcaption', {}, el('b', {}, f.words), el('span', { class: 'bd-show-none' }, 'этого ещё нет'))));
    setChildren(node, shown.reverse());                                    // the older one stands to the left: what was, what is
  }

  const play = () => main()?.play().catch(() => { /* the browser waits for a press: the button is there */ });
  /** The other film stands where the same is done; while both go, it is put right only when it has gone away. */
  function beside(exact = false) {
    const other = S.videos[1], film = S.films[1];
    if (!other || !film?.report || !report()) return;
    const same = R.sameMoment(report(), film.report, S.time), goes = S.plays && same && !same.over && !main().paused;       // its chapter may be shorter: it stands at the end of it and waits
    other.parentNode.classList.toggle('is-none', !same);
    if (!same) { other.pause(); return; }
    const { at } = same;
    if (other.readyState && !other.seeking && Math.abs(other.currentTime - at) > (exact || !goes ? .01 : APART)) other.currentTime = at;
    if (goes && other.paused) other.play().catch(() => {}); else if (!goes && !other.paused) other.pause();
  }
  function put(t) {
    const v = main(), long = v?.duration || report()?.seconds || t;
    S.time = Math.max(0, Math.min(t, long - LAST)); if (v?.readyState) v.currentTime = S.time; beside(true);
  }
  function tick() {
    if (!S.on) return;
    S.frame = requestAnimationFrame(tick);
    const v = main();
    if (!v || !report()) return;
    if (v.ended && S.plays) { S.time = v.currentTime = 0; play(); } else if (S.plays && !v.seeking && v.readyState > 1) S.time = v.currentTime;
    beside(); clock?.();
    const now = R.chapterAt(report(), S.time).id;
    if (now !== S.chapter) named(now);
  }
  /** Another chapter goes: the list marks it where it stands, or a list that is scrolled would jump. */
  function named(id) { S.chapter = id; list.forEach(([n, own]) => n.setAttribute('aria-pressed', String(own === id))); said(); }
  /** Stopped, both stand where the film itself stands: a film goes on while the screen draws nothing, and the last frame drawn may be far behind. */
  function stop() { const v = main(); v?.pause(); if (v?.readyState) S.time = v.currentTime; beside(true); }
  const turn = on => { S.plays = on; if (on) play(); else stop(); press?.(on); };
  const toggle = () => turn(!S.plays);
  /** A chapter from its beginning, or one moment of it: there the film stops. */
  function go(t, stands = false) {
    put(t + .001); turn(!stands);
    if (report()) named(R.chapterAt(report(), S.time).id);
  }

  return {
    node, go,
    /** ``films``: this take, and the one beside it if there is one. */
    show(films) {
      const key = list => JSON.stringify(list.map(f => [f.src, f.words])), same = S.on && key(films) === key(S.films), chapter = report() && films[0].report && R.sameMoment(report(), films[0].report, S.time)?.at;
      const again = S.films[0]?.src !== films[0].src;
      S.films = films;
      if (!same) { if (again && chapter) S.time = chapter; draw(); } else if (films[0].wait) node.querySelector('.bd-show-wait').textContent = films[0].wait;
      if (!S.on) { S.on = true; S.frame = requestAnimationFrame(tick); }
    },
    leave() { if (!S.on) return; S.on = false; cancelAnimationFrame(S.frame); drop(); setChildren(node); S.films = []; clock = press = null; list = []; },
    get on() { return S.on; },
    get ready() { return S.on && Boolean(report()); },
    /** The same while the same films stand here: what is drawn of them need not be drawn anew. */
    get stamp() { return JSON.stringify(S.films.map(f => [f.src, f.words])); },
    get title() { return report()?.chapters.find(c => c.id === S.chapter)?.title.toLowerCase() || ''; },
    /** The panel to the left: what is shown, one after another. */
    chapters() {
      const { sheet } = S.films[0], [w, h] = report().size;
      list = [];
      return el('div', { class: 'bd-moves' }, report().chapters.map(c => {
        const { size, place } = R.onSheet(R.pictureOf(c), report().sheet), mood = R.worstMood(c.marks);
        const row = el.action({ class: 'bd-item bd-move', 'data-id': c.id, 'aria-pressed': String(c.id === S.chapter), on: () => go(c.at) }, el('span', { class: 'bd-move-pic is-tall', style: `aspect-ratio:${w}/${h};background-image:url("${sheet}");background-size:${size};background-position:${place}` }),
          el('span', { class: 'bd-item-words' }, el('b', {}, c.title), el('small', {}, `${number(c.seconds, 1)} с`)), mood ? el('i', { class: `bd-move-mark ${mood}`, title: 'Есть замечания' }) : null);
        list.push([row, c.id]);
        return row;
      }));
    },
    /** ``more`` — what stands beside the time. */
    line(more = null) {
      const r = report(), made = timeLine({ label: 'Место в ролике', long: r.seconds, plays: S.plays, toggle, seek: t => { turn(false); put(t); },
        marks: r.chapters.flatMap(c => c.marks.map(m => ({ at: m.at, title: `${c.title}: ${m.title.toLowerCase()}`, mood: R.markMood(m), on: () => go(m.at, true) }))), more });
      clock = () => made.show(S.time); clock(); press = made.goes;
      return made.node;
    },
  };
}
