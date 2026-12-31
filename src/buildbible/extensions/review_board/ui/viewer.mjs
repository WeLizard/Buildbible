// The full screen of the board (V-180): the card itself takes the whole screen, its marks and words float over the picture and fade while he
// only looks. From here he goes on to the next file without leaving it.
import { button, el } from '/static/kit/kit.mjs';

const REST = 2600;  // everything but the picture fades when the hand has rested this long
const APART = 'dialog, .rb-undo, .cx-toast';   // these are said over the picture as well
const PARTS = ['.rb-card-head', '.rb-tabs', '.k-film-controls', '.rb-page-bar', '.rb-acts', '.rb-say', '.rb-say-row', '.rb-side'];

/** ``order()``: the keys of all files of the list; ``cardAt(key)``: the card of one, made when there was none; ``left(card, first)``: he has
 *  gone from it, ``first`` — the mark it had before he gave another one here, null when he gave none. */
export function viewerOf({ order, cardAt, left }) {
  const at = el('span', { class: 'rb-view-at' });
  const back = button('', { class: 'is-sign', on: () => step(-1) }, 'left'), next = button('', { class: 'is-sign', on: () => step(1) }, 'right');
  const shut = button('Свернуть', { class: 'rb-view-shut', title: 'Вернуться к доске (клавиши F или Esc)', on: () => close() }, 'close');
  const bar = el('div', { class: 'rb-view' }, back, at, next, shut);
  let card = null, first = null, index = 0, timer = 0, real = false, waking = false, touch = false, hand = [0, 0], behind = [];

  function open(one, how = {}) {
    if (card === one) { if (how.point) one.talk.point(); else if (how.remark) one.talk.open(how.remark); else close(); return; }
    if (card) close();
    enter(one);
    one.full(true);
    if (how.point) one.talk.point(); else if (how.remark) one.talk.open(how.remark);
    if (document.fullscreenElement) return;
    document.documentElement.requestFullscreen?.({ navigationUI: 'hide' }).then(() => { real = true; if (!card) document.exitFullscreen(); }, () => { /* without it the card still covers the page */ });
  }
  function enter(one) { card = one; first = null; one.node.querySelector('.rb-card-head').append(bar); alone(); paint(); wake(); }
  /** The board behind the picture is not to be reached with the keys: he would press what he does not see. */
  function alone() {
    free();
    for (let n = card.node; n !== document.body && n.parentElement; n = n.parentElement) behind.push(...[...n.parentElement.children].filter(x => x !== n && !x.inert && !x.matches(APART)));
    for (const n of behind) n.inert = true;
  }
  function free() { for (const n of behind) n.inert = false; behind = []; }
  function close() {
    if (!card) return;
    const was = card, before = first;
    card = null; clearTimeout(timer); free(); bar.remove(); was.node.classList.remove('is-idle');
    was.full(false);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    left(was, before);
    was.node.scrollIntoView({ block: 'nearest' });
  }
  const place = () => { const i = card ? order().indexOf(card.key) : -1; return i < 0 ? index : i; };
  function step(by) { const key = order()[place() + by]; if (key) go(key); }
  /** Another file takes the screen; the film goes on as this one did, with its sound and its speed. */
  function go(key) {
    const was = card, before = first, had = was.player?.media, one = cardAt(key);
    if (!one || one === was) return;
    enter(one); one.full(true);
    const media = one.player?.media;
    if (media) { if (had) { media.muted = had.muted; media.playbackRate = media.defaultPlaybackRate = had.playbackRate; } if (media.paused) one.player.toggle(); }
    was.node.classList.remove('is-idle'); was.full(false); was.rest();
    left(was, before);
  }

  function paint() {
    const all = order(), i = place(), name = (n, words, key) => `${words} файл${all[n] ? '' : ': его нет'} (стрелка ${key})`;
    index = i;
    at.textContent = `${Math.min(i + 1, all.length)} из ${all.length}`;
    back.disabled = !all[i - 1]; next.disabled = !all[i + 1];
    for (const [b, words] of [[back, name(i - 1, 'Предыдущий', 'вверх')], [next, name(i + 1, 'Следующий', 'вниз')]]) { b.title = words; b.setAttribute('aria-label', words); }
  }

  // ---- it fades while he only looks ----
  const held = () => card.kind === 'audio' || card.talk.writing() || (!touch && PARTS.some(p => card.node.querySelector(`${p}:hover`))) || Boolean(document.querySelector('dialog[open]'));
  function wake() { if (!card) return; card.node.classList.remove('is-idle'); clearTimeout(timer); timer = setTimeout(rest, REST); }
  function rest() { if (!card) return; if (held()) timer = setTimeout(rest, 700); else card.node.classList.add('is-idle'); }
  addEventListener('pointermove', ev => { if (ev.clientX === hand[0] && ev.clientY === hand[1]) return; hand = [ev.clientX, ev.clientY]; wake(); });  // the browser tells of a move when the page moves under the hand, too
  addEventListener('keydown', wake, true);
  // on a touch screen the first touch only brings everything back
  addEventListener('pointerdown', ev => { touch = ev.pointerType !== 'mouse'; waking = Boolean(card) && touch && card.node.classList.contains('is-idle'); if (waking) ev.stopPropagation(); wake(); }, true);
  addEventListener('click', ev => { if (waking) { waking = false; ev.preventDefault(); ev.stopPropagation(); } }, true);
  // Esc is the browser's own here, it only tells that the screen is given back. While he points at a place Esc is of the place: the card stays
  document.addEventListener('fullscreenchange', () => {
    if (document.fullscreenElement) return;
    const was = real;
    real = false;
    if (was && card?.talk.armed) card.talk.disarm(); else if (was) close();
  });

  return {
    open, close, step, go,
    get card() { return card; },
    /** The mark a card had before one was given here. */
    marked(before) { if (first === null) first = before; },
    /** The file to go to when this one leaves the list. */
    after() { const all = order(), i = place(); return all[i + 1] || all[i - 1] || null; },
    /** The list was read anew: the card may be another one by now, or gone. ``now``: the card of the same file. */
    check(now) {
      if (!card) return;
      if (now === card) { alone(); paint(); return; }
      if (now) { const before = first; enter(now); first = before; now.full(true); } else close();
    },
  };
}
