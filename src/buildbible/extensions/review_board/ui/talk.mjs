// What he says of a file while he looks at it in full (V-180): words about this very moment, about a stretch, about a place he points at,
// or about the whole of it. The moment is taken from what is before him, so that he writes at once; the film waits while he does. An agent
// gets the seconds, the place and the frame itself.
import { button, el, relabel, segmented } from '/static/kit/kit.mjs';
import { moment, restOf, stretchOf } from '/static/kit/film.mjs';
import { TONES, WHOLE, closed, frameShot, inside, isWhole, linesOf, pathOf, pictureRect, pinAt, shotOf, stretchShot, strokeOf } from '/static/spots.js';
import { settled } from '/static/kit/frame-at.mjs';
import * as R from './rules.mjs';

const NS = 'http://www.w3.org/2000/svg';
const ALL = { video: 'Всё видео', audio: 'Вся запись', image: 'Вся картинка' };
const WHERE = { video: 'video', audio: 'sound', image: 'picture' };
const exact = t => Math.round(t * 1000) / 1000;
const MAX_STROKES = 32;  // Spot.line and Spot.extra_lines, small enough to send the group on pagehide
/** When it is: «0:03,2», «0:03 – 0:07»; of a tab the moment is kept with the place. */
export const momentWords = r => [r.at ?? r.spot?.moment, r.at === null || r.at === undefined ? null : r.until].filter(t => t !== null && t !== undefined).map(moment).join(' – ');

/** ``host``: the card. ``view()``: what stands in it, ``form()``: the tab, nothing for the file itself, ``file()``, ``urlOf(file)``, ``words``:
 *  its field of the comment, ``remarks()``: what is said already, ``keep(remark, picture)``: to the Studio, ``drop(id)``, ``show(title)`` a
 *  tab, ``lit(ids)``: these are said of what is before him. The parts go into the card: ``bar`` and ``row`` under the picture, ``layer`` and
 *  ``hint`` over it. */
export function talkOf(host) {
  const { kind, node } = host;
  // d: what is being said and is not kept yet; going: the film ran before he began to write
  // caret: where the cursor stood in the card this one takes the place of
  // armed: he points at a place; repeat: on a video this goes on, one remark after another, until he says it is enough; kept: the one before
  // is saved and nothing is begun yet; pick: the stroke of ``d`` he pressed, hit: what lies under his press; original: strokes ``d`` was opened with
  const S = { on: false, d: null, caret: null, whole: kind === 'image', what: 'fix', armed: false, repeat: false, kept: false, original: -1, pick: -1, hit: null, points: null, pointer: null, going: false, quiet: false, sure: false, lit: '' };
  const film = () => host.view()?.media || null, sight = () => (kind === 'audio' && !host.form() ? null : film() || host.view()?.sight || null);
  const main = () => Boolean(film()) && !host.form();   // seconds of a remark are seconds of the file itself; of a tab they are kept with the place
  const video = () => kind === 'video' && main();
  const shown = () => R.keyOf(host.view()?.page?.() || host.form()?.files[0] || host.file());
  const now = () => exact(film() ? host.view().now : 0);
  const oneSight = () => Boolean(sight()) && !film() && !host.view().pages;   // a picture: «here» on it is a place and nothing else
  const placed = d => Boolean(d?.spot) && (d.auto || d.drawing_revision > 0 || !isWhole(d.spot.line));
  const count = d => placed(d) ? 1 + (d.spot.extra_lines?.length || 0) : 0;
  const numberOf = d => (d?.id ? host.remarks().findIndex(r => r.id === d.id) + 1 : 0);
  /** Is the film on the frame the strokes of ``d`` were drawn on? A stroke of another frame does not belong to them. */
  const onFrame = d => Math.abs(now() - d.spot.moment) <= host.view().frame / 2;
  /** Is what is said here said of another moment? Without a drawing it is of its seconds: a stroke elsewhere must not carry the words away. */
  const elsewhere = d => (placed(d) ? !onFrame(d) : d.at === null || now() < d.at - host.view().frame / 2 || now() > (d.until ?? d.at) + host.view().frame / 2);
  /** Nothing is left of it when this stroke goes: no other stroke and no words. */
  const lastOf = d => count(d) === 1 && !(main() && d.text.trim());
  // Merely previewing a stretch must not create a remark. An explicit save can mark it without words.
  const spoken = (d, explicit = false) => Boolean(d) && (d.id ? d.changed : Boolean(d.text.trim()) || placed(d) || (d.until !== null && (d.what !== 'fix' || explicit)));
  const frameHere = (line = WHOLE) => ({ on: film() ? 'video' : 'picture', line, file: shown(), ...(film() ? { moment: now() } : {}) });

  // ---- the parts ----
  const chip = el('span', { class: 'rb-chip' });
  const scope = segmented('О чём слова', [['here', chip, '', kind === 'image' ? 'Слова об одном месте. Нажмите ещё раз, чтобы показать другое' : 'Слова о том, что сейчас на экране. Нажмите ещё раз, чтобы взять другой момент'], ['whole', ALL[kind]]], S.whole ? 'whole' : 'here', to => {
    if (to === 'whole' && S.armed) finish();
    const again = to === 'here' && !S.whole;
    S.whole = to === 'whole';
    if (again) { retime(); paint(); } else paint();
    if (to === 'here' && oneSight()) point(); else (S.whole ? host.words : field).focus();
  }, { class: 'rb-scope' });
  const what = segmented('Что сделать', [['fix', 'Исправить'], ['drop', 'Убрать'], ['keep', 'Оставить так']], 'fix', id => { S.what = id; if (S.d) { S.d.what = id; S.d.changed = true; } paint(); }, { class: 'rb-what' });
  const place = button(kind === 'video' ? 'Правка' : 'Место', { class: 'is-small rb-draw', title: kind === 'video' ? 'Включить или закончить правку (M)' : 'Щелчок ставит точку. Зажмите и ведите, чтобы рисовать (M)', on: () => point() }, 'pencil');
  const duration = el('input', { type: 'number', min: 0, step: 'any', placeholder: '0', 'aria-label': 'Длительность в секундах',
    on: { focus: () => { film()?.pause(); duration.select(); }, change: setDuration, keydown: ev => {
      if (ev.key === 'Enter') { ev.preventDefault(); duration.blur(); }
    } } });
  const span = el('label', { class: 'rb-duration', title: 'Длительность от текущего кадра. Введите 0, чтобы вернуться к одному кадру' }, 'Участок', duration, 'с');
  const reach = button('До этого кадра', { class: 'is-small', hidden: true, on: () => host.view().edge(now() < S.d.spot.moment ? 0 : 1) });
  const done = button('Исправлено', { class: 'is-small rb-done', on: () => { S.d.done = !S.d.done; S.d.changed = true; save(); } }, 'tick');
  const drop = button('Удалить', { class: 'is-small rb-drop', on: dropIt }, 'trash');
  // what is open stands over its place on the line and over the stroke he pressed, each with a bin of its own
  const tagWords = el('span', {}), tagDrop = button('', { class: 'is-small is-sign is-bare', on: dropIt }, 'trash'), tag = el('span', { class: 'rb-tag' }, tagWords, tagDrop);
  const wipe = button('Стереть обводку', { class: 'is-small rb-wipe', hidden: true, on: () => { if (lastOf(S.d)) dropIt(); else eraseStroke(); } }, 'trash');
  const cancel = button('', { class: 'is-small is-sign is-bare', 'aria-label': 'Не сохранять', title: 'Не сохранять', on: () => { if (S.repeat) { forget(); choose(null); paint(); } else clear(); } }, 'close');
  const bar = el('div', { class: 'rb-say' }, scope, el('span', { class: 'rb-say-more' }, span, reach, what, place, done, drop, cancel));
  const field = el.textArea({ class: 'rb-say-text', rows: 1, 'aria-label': 'Слова об этом месте', on: {
    focus: hush, blur: () => { if (!S.armed && !spoken(S.d)) go(); },
    input: () => { const d = begin(); d.text = field.value; d.changed = true; paint(); },
    keydown: ev => { if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); save(); } } } });
  const send = button('Сохранить', { class: 'is-yes', title: 'Сохранить (Enter)', on: () => save() }, 'tick');
  const row = el('div', { class: 'rb-say-row' }, field, send);
  const svg = document.createElementNS(NS, 'svg'), pins = el('div', { class: 'rb-pins' }, wipe), layer = el('div', { class: 'rb-spots' }, svg, pins), drawn = new Map();
  const none = button('Без места', { class: 'is-small', on: () => { const d = begin(); d.spot = main() ? null : frameHere(); d.changed = true; disarm(); snap(); paint(); field.focus(); } });
  const cue = el('span', {}), stop = button('Готово', { class: 'is-small', on: finish });
  const undo = button('Отменить штрих', { class: 'is-small', on: undoStroke });
  const hint = el('div', { class: 'rb-hint', role: 'status', hidden: true }, cue, none, undo, stop);
  // the comment of the whole file is written in the field of the card itself
  host.words.addEventListener('focus', () => { if (S.on) hush(); });
  host.words.addEventListener('blur', () => { if (S.on) go(); });
  host.words.addEventListener('keydown', ev => { if (S.on && ev.key === 'Enter' && ev.defaultPrevented) host.words.blur(); });

  // ---- the film waits for the words ----
  function hush() { const m = film(); if (m && !m.paused && !host.view().stretch) { S.going = true; m.pause(); } }
  function go() { if (S.going && S.on) film()?.play().catch(() => {}); S.going = false; }

  // ---- what is being said ----
  function begin(capture = true) {
    if (S.d) return S.d;
    const part = main() ? host.view().stretch : null;
    S.d = { id: '', born: R.newId(), at: part ? exact(part[0]) : main() ? now() : null, until: part ? exact(part[1]) : null, what: S.what, text: '', spot: main() ? null : frameHere(), done: false, picture: null, fresh: true, changed: false };
    if (capture) snap();
    return S.d;
  }
  const told = (who, name, longest) => new Promise(yes => { who.addEventListener(name, yes, { once: true }); setTimeout(yes, longest); });
  /** The frame is taken while it stands before him: later the film is somewhere else. */
  function snap() {
    const d = S.d, node = sight(), m = film(), spot = placed(d) ? d.spot : null, colour = TONES[d.what];
    d.fresh = true;
    d.picture = !node ? null : (async () => {
      if (m ? m.readyState < 2 : !node.naturalWidth) await told(node, m ? 'loadeddata' : 'load', 6000);
      if (m) await settled(m, { longest: 1500 });
      const w = node.videoWidth || node.naturalWidth, h = node.videoHeight || node.naturalHeight;
      return !w ? null : spot ? shotOf(node, { x: 0, y: 0, w, h }, spot.line, colour, spot.extra_lines) : m ? frameShot(node, w, h) : null;
    })().catch(() => null);
  }
  function retime() {
    const d = S.d;
    if (!d || !film() || host.view().stretch) return;
    if (main()) d.at = now();
    if (d.spot) d.spot = { ...d.spot, moment: now() };
    d.changed = true; snap();
  }
  /** Choose a stretch just as a pull on the lane does. Near the end keep the requested length if it fits. */
  function setDuration() {
    if (!video()) return;
    const view = host.view(), length = film().duration, seconds = duration.valueAsNumber;
    if ((!duration.value && !duration.validity.badInput) || seconds === 0) {
      if (view.stretch) view.choose(null);
      duration.value = ''; return;
    }
    if (Number.isFinite(length) && Number.isFinite(seconds) && seconds > 0) {
      const start = Math.max(0, Math.min(view.stretch?.[0] ?? view.anchor ?? now(), length - seconds));
      const part = stretchOf(start, start + seconds, length);
      if (part) { view.choose(part, Boolean(view.stretch)); view.go(restOf(part, view.anchor)); duration.value = exact(part[1] - part[0]); return; }
    }
    duration.value = view.stretch ? exact(view.stretch[1] - view.stretch[0]) : '';
  }
  /** Another part of the film is chosen: the words are about it. ``moved``: an end of the part he had was moved. */
  function stretched(moved) {
    if (S.quiet || !S.on) return;
    const part = host.view().stretch, own = S.d?.spot?.moment ?? S.d?.at;
    // Of another part another thing is said: the remark he only opened stays as it was. While he draws, a part with its own frame in it is of it.
    if (part && !moved && S.d?.id && !S.d.changed && !S.d.auto && !(S.repeat && own >= part[0] && own <= part[1])) forget();
    if (part) { S.whole = false; Object.assign(begin(false), { at: exact(part[0]), until: exact(part[1]), fresh: true, changed: true }); }
    else if (S.d?.id ? S.d.changed || S.d.auto : S.d && (S.d.text.trim() || placed(S.d))) {   // the words are of one moment now: of the place he showed, or of what is before him
      const { d } = S;
      Object.assign(d, { at: placed(d) ? d.spot.moment : now(), until: null, fresh: true, changed: true });
      if (!placed(d) || !d.picture) { host.view().go(d.at); snap(); }
    } else forget();
    paint();
  }
  const choose = part => { S.quiet = true; host.view().choose?.(part); S.quiet = false; };

  function forget() { S.d = null; S.what = 'fix'; S.sure = false; S.pick = S.original = -1; field.value = ''; }
  function clear() {
    forget(); choose(null); disarm();
    if (document.activeElement === field) field.blur();
    paint(); go();
  }
  /** What goes to the Studio of what he says. */
  const sent = d => ({ ...(d.id ? R.toSend(d.given) : { where: WHERE[kind] }), id: d.id || d.born, at: d.at, until: d.until, what: d.what, text: d.text.trim(), done: d.done, spot: d.spot,
    ...(S.repeat || d.drawing_revision ? { drawing_revision: (d.drawing_revision || 0) + 1 } : {}) });
  function keep(d) {
    const { at, until, spot, what, picture: frame } = d;
    let picture = d.fresh && frame ? () => frame : null;
    if (d.fresh && until !== null && kind === 'video') {
      const url = host.urlOf(host.file()), line = placed(d) ? spot.line : null;
      picture = () => stretchShot(url, [at, until], { line, extraLines: spot?.extra_lines, moment: spot?.moment ?? null, colour: TONES[what], words: moment });
    }
    const remark = sent(d);
    host.keep(remark, picture, d.fresh && Boolean(sight()), !d.id);
    return remark;
  }
  /** What is said is kept and let go of. While he draws on a video he stays at it: the next one can be begun at once. */
  function save() {
    if (!S.repeat) { settle(true); return; }
    S.kept = Boolean(S.d) && (spoken(S.d, true) || Boolean(S.d.auto));
    letGo(true);
    if (document.activeElement === field) field.blur();
    paint();
  }
  function letGo(explicit) { if (spoken(S.d, explicit)) keep(S.d); forget(); choose(null); }
  /** What he has begun is kept, what says nothing goes away. */
  function settle(explicit = false) { if (S.d) { letGo(explicit); clear(); } else if (S.armed) disarm(); }

  /** What is before him becomes what ``d`` is said of: its tab, its picture, its stretch, its moment. ``stay``: he pressed what he sees of it,
   *  the film stops where it is. */
  function bring(d, stay = false) {
    host.show(d.spot?.file ? R.formOf(host.file(), d.spot.file)?.title || '' : '');
    const view = host.view(), at = (main() ? d.at : null) ?? d.spot?.moment ?? null;
    if (view.pages) view.turn(Math.max(0, view.pages.findIndex(p => R.keyOf(p) === d.spot?.file)));
    if (main()) choose(d.until !== null ? [d.at, d.until] : null);
    if (stay && main() && d.until !== null && view.now >= d.at && view.now <= d.until) film().pause();
    else if (film() && at !== null) { film().pause(); view.go(main() && placed(d) ? restOf([at, d.until ?? at], d.spot.moment) : at); }
  }
  /** One said before is opened: the film goes to its moment, its words and its place can be changed. ``pick``: the stroke of it he pressed. */
  function open(r, pick = -1) {
    S.whole = S.sure = S.kept = false;
    if (S.armed && !S.repeat) disarm();
    if (S.d?.id === r.id) {   // it is open: what he has changed in it stays
      if (!S.repeat) S.d.auto = false;
      if (pick < 0) bring(S.d);
      choosePick(pick); return;
    }
    if (S.repeat) letGo(false); else settle();
    S.d = { ...r, at: r.at ?? null, until: r.until ?? null, what: r.what || 'fix', text: r.text || '', spot: r.spot || null, done: Boolean(r.done), picture: null, fresh: false, changed: false, given: r };
    const { d } = S;
    S.d = null; bring(d, pick >= 0); S.d = d;   // the tab he leaves has nothing to do with it
    S.what = d.what; field.value = d.text; S.original = count(d);
    choosePick(pick);
  }

  // ---- taking away ----
  function choosePick(i) { S.pick = i; S.sure = false; if (document.activeElement === field) field.blur(); paint(); }   // the key Delete is of the stroke now, not of the words
  /** The whole remark goes. Words are asked about once more: a stroke is easily drawn again, they are not. */
  function dropIt() {
    const { d } = S;
    if (!d?.id || host.saving(d.id)) return;
    if (!S.sure && (d.text.trim() || d.given?.text || d.done || d.fixed)) { S.sure = true; paint(); return; }
    if (S.repeat) { forget(); choose(null); } else clear();
    host.drop(d.id); paint();
  }
  /** The one stroke he pressed goes, the others and the words stay. */
  function eraseStroke() {
    const { d } = S, left = linesOf(d.spot);
    left.splice(S.pick, 1);
    if (S.pick < S.original) S.original -= 1;
    S.pick = -1;
    d.spot = left.length ? { ...d.spot, line: left[0], extra_lines: left.slice(1) } : null;
    recordDrawing(d);
  }
  /** The key Delete: true when it is of what he points at, and not of the file. */
  function erase() {
    if (S.pick >= 0 && !lastOf(S.d)) eraseStroke(); else if (S.d?.id) dropIt(); else return S.armed;
    return true;
  }

  // ---- pointing ----
  function point() {
    if (!S.on) return;
    if (S.armed) { finish(); return; }
    S.whole = false;
    if (!sight()) { paint(); field.focus(); return; }
    const m = film();
    if (m && !m.paused) { S.going = true; m.pause(); }
    S.armed = true; S.points = null;
    S.repeat = video();
    S.original = S.d?.id ? count(S.d) : -1;
    stop.lastElementChild.textContent = S.repeat ? 'Готово' : 'Отмена';
    none.hidden = S.repeat || (!film() && !host.view().pages);
    hint.hidden = false; node.classList.add(S.repeat ? 'is-drawing' : 'is-pointing');
    paint();
  }
  function disarm() {
    S.armed = S.repeat = S.kept = false; S.points = S.pointer = S.hit = null; S.pick = -1; hint.hidden = true;
    if (host.view()) host.view().anchor = null;
    node.classList.remove('is-pointing', 'is-drawing'); hold();
    place.setAttribute('aria-pressed', 'false');
    reach.hidden = true;
    draw();
  }
  function finish() {
    if (S.repeat && S.d?.id) settle(true);
    else { disarm(); if (!S.d) go(); }
  }
  /** What he can do now, one step at a time. */
  const cues = (number, when) => ({
    picked: 'Обводка выбрана. Сотрите её кнопкой рядом или клавишей Delete.',
    full: `В правке уже ${MAX_STROKES} штриха. Сохраните её и начните следующую.`,
    open: `Открыта правка ${number}. Измените её или удалите урной над полосой.`,
    lasts: `Правка действует ${when}. Нажмите «Сохранить».`,
    stretch: 'Участок выбран. Обведите место на кадре.',
    drawn: 'Дольше одного кадра? Потяните по полосе. Потом нажмите «Сохранить».',
    kept: 'Сохранено. Найдите следующее место и обведите его.',
    first: 'Обведите место на кадре или щёлкните по нему.',
  });
  function guide() {
    const { d } = S, say = cues(numberOf(d), d ? momentWords(d) : '');
    if (!S.repeat) return 'Щёлкните или обведите место на кадре';
    if (S.pick >= 0) return say.picked;
    if (count(d) >= MAX_STROKES) return say.full;
    if (placed(d) && !d.auto && !d.changed) return say.open;
    if (d?.until != null) return placed(d) ? say.lasts : say.stretch;
    if (placed(d)) return say.drawn;
    return S.kept ? say.kept : say.first;
  }
  /** What he draws on and the line of the film with its marks must not move away from under his hand when the words or the buttons change.
   *  How many rows they take is told by the font and by the window: their fullest look is tried on once, and its height is kept. */
  let held = '';
  function hold() {
    const marked = S.repeat || (S.on && video() && host.remarks().length > 0), is = [node.clientWidth, node.clientHeight, S.repeat, marked].join();
    if (is === held) return;
    held = is;
    hint.style.minHeight = bar.style.minHeight = '';
    bar.classList.toggle('is-held', marked); bar.classList.remove('is-tight');
    if (!marked) return;
    const end = film()?.duration || 0, when = momentWords({ at: exact(end * .9), until: exact(end) }), sure = drop.lastElementChild, more = bar.lastElementChild;
    const words = [cue, chip, sure].map(n => [n, n.textContent]), seen = [more, done, cancel, drop].map(n => [n, n.hidden]);
    if (S.repeat) hint.style.minHeight = `${Math.max(...Object.values(cues(host.remarks().length + 1, when)).map(text => { cue.textContent = text; return hint.offsetHeight; }))}px`;
    chip.textContent = when; sure.textContent = 'Точно удалить?';
    for (const [n] of seen) n.hidden = false;
    const full = bar.offsetHeight;
    bar.classList.add('is-tight');   // in a low window those that have a twin over the line go when they would take a row of their own
    if (bar.offsetHeight === full) bar.classList.remove('is-tight');
    const height = bar.offsetHeight;
    for (const [n, text] of words) n.textContent = text;
    for (const [n, hidden] of seen) n.hidden = hidden;
    bar.style.minHeight = `${height}px`;
  }
  function undoStroke() {
    const d = S.d, extra = d.spot.extra_lines;
    if (extra?.length) d.spot = { ...d.spot, extra_lines: extra.slice(0, -1) };
    else if (d.text.trim() || S.original >= 0) d.spot = null;
    else {
      forget(); host.drop(d.id);
      if (host.view().stretch) stretched(true); else paint();
      return;
    }
    recordDrawing(d);
  }
  function recordDrawing(d) {
    // Keep each queued version immutable, including its reference frame and every separate path.
    d.changed = d.fresh = true;
    if (S.repeat) d.auto = true;
    if (d.until === null) {
      if (film() && d.at !== null && Math.abs(now() - d.at) > 0.001) host.view().go(d.at);
      snap();
    }
    const given = keep(d);
    Object.assign(d, { id: given.id, drawing_revision: given.drawing_revision, given, changed: false, fresh: false, picture: null });
    paint();
  }
  layer.addEventListener('pointerdown', ev => {
    if (!S.armed || S.points || !ev.isPrimary || ev.button || wipe.contains(ev.target)) return;
    const hit = (S.repeat && ev.target.closest('.is-hit, .rb-pin')?.run) || null;
    if (!hit && !inside(pictureRect(sight()), ev.clientX, ev.clientY)) return;
    if (!hit && S.repeat && count(S.d) >= MAX_STROKES && onFrame(S.d)) return;
    film()?.pause();
    S.hit = hit; S.pointer = ev.pointerId;
    S.points = [[ev.clientX, ev.clientY]]; layer.setPointerCapture(ev.pointerId); ev.preventDefault();
  });
  layer.addEventListener('pointermove', ev => {
    if (!S.points || S.pointer !== ev.pointerId) return;
    const last = S.points.at(-1);
    if (Math.hypot(ev.clientX - last[0], ev.clientY - last[1]) > 2) { S.points.push([ev.clientX, ev.clientY]); draw(); }
  });
  function interrupt(ev) {
    if (!S.points || S.pointer !== ev.pointerId) return;
    S.points = S.pointer = S.hit = null;
    draw();
  }
  layer.addEventListener('pointercancel', interrupt);
  layer.addEventListener('lostpointercapture', interrupt);
  layer.addEventListener('pointerup', ev => {
    if (!S.points || S.pointer !== ev.pointerId) return;
    const line = strokeOf([...S.points, [ev.clientX, ev.clientY]], pictureRect(sight()));
    const { hit } = S, press = S.repeat && line.length === 1;
    S.points = S.pointer = S.hit = null;
    if (press && hit) { hit(); return; }
    if (press && S.pick >= 0) { choosePick(-1); return; }   // beside the stroke he had chosen: it is let go of, no point is put
    // A stroke drawn against another pose does not go onto the first one's frame: it is the next remark, and the film stays where it is.
    if (S.repeat && S.d && elsewhere(S.d)) letGo(false);
    S.pick = -1; S.kept = false;
    const d = begin(false);
    if (S.repeat && placed(d)) d.spot = { ...d.spot, extra_lines: [...(d.spot.extra_lines || []), line] };
    else {
      d.spot = frameHere(line);
      if (main() && d.until === null) d.at = d.spot.moment;
    }
    if (S.repeat) { recordDrawing(d); field.focus({ preventScroll: true }); return; }
    d.changed = true;
    if (d.until === null) snap(); else d.fresh = true;
    disarm();
    paint(); field.focus({ preventScroll: true });
  });

  // ---- drawing ----
  /** Is it said of what is before him? */
  function isNow(r) {
    if (r.spot?.file ? r.spot.file !== shown() : host.form()) return false;
    const m = film();
    if (!m) return Boolean(r.spot);
    const from = (main() ? r.at : null) ?? r.spot?.moment ?? null, to = (main() ? r.until : null) ?? from, half = host.view().frame / 2 + 1e-3, t = host.view().now;
    return from !== null && t >= from - half && t <= to + (m.paused || r.until != null ? half : 0.4);
  }
  const momentHere = () => (S.d ? momentWords(S.d) : film() ? moment(now()) : '') || (host.view()?.pages ? `Кадр ${host.view().pages.indexOf(host.view().page()) + 1}` : 'Место');

  /** On every moment shown: the second in the switch, the rings and the numbers over the picture. */
  function draw() {
    if (!S.on) return;
    if (S.pick >= 0 && !(S.d && isNow(S.d))) { S.pick = -1; S.sure = false; paint(); return; }   // what he does not see any more is not chosen
    const words = momentHere(), node = sight(), seen = new Set(), all = host.remarks();
    if (chip.textContent !== words) chip.textContent = words;
    const here = all.map((r, i) => ({ r, n: i + 1 })).filter(({ r }) => isNow(r)), lit = here.map(x => x.r.id).join();
    if (S.lit !== lit) { S.lit = lit; host.lit(here.map(x => x.r.id)); }
    if (node) {
      const o = layer.getBoundingClientRect(), p = pictureRect(node);
      const path = look => { const n = document.createElementNS(NS, 'path'); n.setAttribute('class', look); return n; };
      const put = (id, line, colour, number, act, picked = false) => {
        seen.add(id);
        let n = drawn.get(id);
        if (!n) { n = { back: path('is-back'), line: path('is-line'), hit: act ? path('is-hit') : null, pin: number ? el.action({ class: 'rb-pin' }) : null }; svg.append(...[n.back, n.line, n.hit].filter(Boolean)); if (n.pin) pins.append(n.pin); drawn.set(id, n); }
        const pts = line.map(q => [p.left - o.left + q[0] * p.width, p.top - o.top + q[1] * p.height]), d = pathOf(pts, closed(line)), [x, y] = pinAt(pts);
        for (const p of [n.back, n.line, n.hit]) p?.setAttribute('d', d);
        n.line.style.stroke = colour; n.back.classList.toggle('is-picked', picked);
        if (n.hit) { n.hit.classList.toggle('is-point', line.length === 1); n.hit.run = act.pick; n.hit.onclick = S.repeat ? null : act.pick; }   // while he draws a press is told from a stroke by its way
        if (picked) {
          wipe.hidden = false;
          const right = x + (number ? 30 : 8), wide = wipe.offsetWidth;
          wipe.style.transform = `translate(${Math.max(4, Math.min(o.width - wide - 6, right)).toFixed(1)}px, ${Math.max(4, y - 26).toFixed(1)}px)`;
        }
        if (n.pin) { n.pin.style.transform = `translate(${Math.min(o.width - 28, x).toFixed(1)}px, ${Math.max(4, y - 22).toFixed(1)}px)`; n.pin.style.background = colour; n.pin.textContent = number; n.pin.setAttribute('aria-label', `Пометка ${number}: ${act.words}`); n.pin.title = act.words; n.pin.run = act.run; n.pin.onclick = ev => { if (!S.repeat || !ev.detail) act.run(); }; }
      };
      const drawing = (id, r, number = 0) => linesOf(r.spot).forEach((line, i) => put(`${id}:${i}`, line, TONES[r.what] || TONES.fix, i ? 0 : number,
        number ? { words: R.remarkWords(r), run: () => open(r), pick: () => open(r, i) } : null, r === S.d && i === S.pick));
      const draft = S.d;
      wipe.hidden = true;
      for (const { r, n } of here) if (placed(r) && !r.done && r.id !== draft?.id) drawing(r.id, r, n);
      if (placed(draft) && isNow(draft)) drawing(draft.id || 'draft', draft, numberOf(draft));
      if (S.repeat && placed(draft)) {   // the length of what he has drawn can be taken from the slider as well
        const words = now() < draft.spot.moment ? 'С этого кадра' : 'До этого кадра';
        reach.disabled = onFrame(draft); if (reach.textContent !== words) reach.lastElementChild.textContent = words;
      }
      if (S.points) put('stroke', S.points.map(q => [(q[0] - p.left) / p.width, (q[1] - p.top) / p.height]), TONES[S.what], 0);
    }
    for (const [id, n] of drawn) if (!seen.has(id)) { for (const part of [n.back, n.line, n.hit, n.pin]) part?.remove(); drawn.delete(id); }
  }

  function paint() {
    const { d } = S;
    scope.set(S.whole ? 'whole' : 'here'); what.set(d?.what || S.what);
    node.classList.toggle('is-whole', S.whole);
    bar.lastElementChild.hidden = S.whole;
    place.hidden = !sight() || oneSight(); place.setAttribute('aria-pressed', String(S.armed));
    span.hidden = !video();
    if (document.activeElement !== duration) duration.value = d?.until != null ? exact(d.until - d.at) : '';
    if (S.armed) cue.textContent = guide();
    // While he draws the buttons stand in their places from the start: the line must not move away from under his hand after the first stroke.
    reach.hidden = !S.repeat; if (!placed(d)) reach.disabled = true;
    undo.hidden = !S.repeat;
    // Even on pagehide, a deletion must reach the Studio after the original stroke. No need to wait for its picture.
    const saving = Boolean(d?.id && host.saving(d.id));
    drop.disabled = saving || !d?.id;
    undo.disabled = !d?.auto || count(d) <= Math.max(0, S.original) || (saving && count(d) === 1);
    done.hidden = !d?.id || d.auto; drop.hidden = !S.repeat && !d?.id; done.setAttribute('aria-pressed', String(Boolean(d?.done))); drop.lastElementChild.textContent = S.sure ? 'Точно удалить?' : 'Удалить'; drop.classList.toggle('is-danger', S.sure);
    wipe.lastElementChild.textContent = d && !lastOf(d) ? 'Стереть обводку' : S.sure ? 'Точно удалить?' : `Удалить ${kind === 'video' ? 'правку' : 'пометку'}`;
    wipe.classList.toggle('is-danger', S.sure); wipe.disabled = saving && lastOf(d);
    cancel.hidden = !d || (d.auto && (S.original < 0 || !d.changed));   // what he has just drawn is kept already: it is taken away, not left unsaved
    send.disabled = !spoken(d, true) && !d?.auto;   // what he has drawn is in the Studio already: the button says that this remark is ready
    field.placeholder = d?.auto ? 'Что исправить… (Enter)' : d?.until != null ? 'Что на этом участке… (Enter)' : film() ? 'Что здесь не так… (Enter)' : 'Что в этом месте не так… (Enter)';
    if (main()) {
      const view = host.view();
      view.anchor = S.repeat && placed(d) ? d.spot.moment : null;
      view.flags?.(host.remarks().filter(r => r.at !== null && r.at !== undefined && !r.done).map(r => ({ at: r.at, until: r.until, colour: TONES[r.what] || TONES.fix, words: `${momentWords(r)}: ${R.remarkWords(r)}`, act: () => open(r), chosen: r.id === d?.id })));
      tagWords.textContent = `${kind === 'video' ? 'Правка' : 'Пометка'} ${numberOf(d) || ''} · ${d ? momentWords(d) : ''}`;
      tagDrop.title = S.sure ? 'Точно удалить?' : `Удалить ${kind === 'video' ? 'правку' : 'пометку'}`; tagDrop.setAttribute('aria-label', tagDrop.title);
      if (S.sure !== (tagDrop.childElementCount > 1)) relabel(tagDrop, S.sure ? 'Точно удалить?' : '', 'trash');
      tagDrop.classList.toggle('is-danger', S.sure); tagDrop.classList.toggle('is-sign', !S.sure); tagDrop.disabled = saving;
      view.tag?.(d?.id && d.at !== null ? { at: d.at, until: d.until, node: tag } : null);
    }
    hold();
    draw();
  }

  new ResizeObserver(draw).observe(layer);
  new ResizeObserver(hold).observe(node);
  return {
    bar, row, layer, hint, draw, paint, stretched, settle, open, point, erase, disarm: finish,
    get armed() { return S.armed; },
    /** He is saying something: nothing fades from before him. */
    writing: () => S.armed || spoken(S.d) || [field, host.words, duration].includes(document.activeElement),
    unsaved: () => spoken(S.d),
    look(on) { S.on = on; if (!on) { settle(); disarm(); S.going = false; S.lit = ''; } else { paint(); if (S.caret) { field.focus({ preventScroll: true }); field.setSelectionRange(...S.caret); S.caret = null; } } },
    /** For a page that is being left: the remark by itself, there is no time for a picture. */
    last: () => (spoken(S.d) ? sent(S.d) : null),
    /** For the card that takes the place of this one: the words and where the cursor stands in them. */
    draft: () => (spoken(S.d) ? { ...S.d, picture: null, caret: document.activeElement === field ? [field.selectionStart, field.selectionEnd] : null } : null),
    /** ``whole``: he was writing of the whole file, in the card's own field. What he says of a moment is said of the new version now, and
     *  so is its picture; one said before stays with the version it is of. */
    take(draft, whole) {
      S.whole = whole;
      if (!draft) return;
      const { caret, ...d } = draft;
      bring(d); S.d = d; S.what = d.what; field.value = d.text; S.caret = whole ? null : caret;
      if (!d.id) snap();
    },
  };
}
