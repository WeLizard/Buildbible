// One card of the board: the file, the owner's mark and words, and what the agents say of it. What is saved for one card goes
// strictly one after another, so that a comment kept late never wipes a mark that was given after it. Words that are not kept
// yet live in the card: the board does not let go of it until they are (``unsaved``, ``failed``).
// What is made from the file (its frames, a sheet, a comparison) stands in the same card behind tabs: one work, one mark (V-174).
// The card can take the whole screen (viewer.mjs); there he also says things of a moment, a stretch and a place (talk.mjs).
import { button, el, icon, link, relabel, repaint, segmented, setChildren, stamp, when, windowOf } from '/static/kit/kit.mjs';
import { toBin } from '/static/kit/bin.mjs';
import { film } from '/static/kit/film.mjs';
import { TONES, lighter, linesOf } from '/static/spots.js';
import { pictures } from './pages.mjs';
import * as R from './rules.mjs';
import { momentWords, talkOf } from './talk.mjs';

const LATER = 850;  // the words are kept by themselves this long after the last letter
const LETTERS = 700_000;  // the picture of a remark is no heavier: from outside the Studio takes a megabyte at once
const LOOKS = { like: 'good', rework: 'draft', dislike: 'bad' };

/** ``taken(card, item, form)``: the file, or one tab of its card, lies in the bin now; ``notice(words)``: said when the card is not on the screen any more. ``board``: the project's marks, notes and names; ``kind``; ``urlOf(file)``; ``act(action, payload)`` asks the Studio;
 *  ``marked(card, before)``: a new mark is kept; ``refused(card, error)``; ``hide(folder)``; ``renamed(moved)``: the signature is kept,
 *  ``moved``: the file goes to another cell; ``known(file)``: names given before and the files beside it, for the form; ``draft``:
 *  what was being written in the card this one takes the place of, and why it does; ``enlarge(card, {point, remark})``: to the whole
 *  screen, at once pointing or with one of the remarks open, or back. */
export function cardOf(file, { board, kind, urlOf, act, marked, refused, taken, notice, hide, renamed, known, enlarge, draft = null }) {
  const key = R.keyOf(file);
  let asked = null;      // the mark pressed and not yet kept
  let reconsiderToken = null, reconsiderArmed = null;
  let next = null;       // what waits for its turn to be sent
  let failed = '', wished = '';  // why the last one was not kept, and what mark it was
  let gone = false, going = false, dirty = false, timer = 0, turn = 0, line = Promise.resolve();
  let large = false, talk = null, lit = [], waiting = draft?.waiting || [];   // waiting: remarks on their way to the Studio, {remark, picture, error}
  let snapshots = Promise.resolve();
  const dropping = new Set();

  // ---- the parts ----
  const name = el('h2', { class: 'rb-item-name' }), version = el('span', { class: 'rb-version' });
  const tabs = el('div', { class: 'rb-tabs', hidden: true }), media = el('div', { class: 'rb-media' });
  const facts = el('span', { title: new Date((file.modified || 0) * 1000).toLocaleString('ru-RU') }, [R.sizeWords(file.frames?.size || file.size), when((file.modified || 0) * 1000)].filter(Boolean).join(', '));
  const by = el('span', { class: 'rb-generator-badge', hidden: true });
  const status = el('span', { class: 'rb-status', role: 'status' });
  const reason = el('p', { class: 'rb-reason', hidden: true });
  const marks = R.MARKS.map(m => button(m.act, { class: `rb-mark is-${m.id}`, 'data-mark': m.id, on: () => press(m.id) }, m.sign));
  const reconsider = button('Пересмотреть', { class: 'is-small rb-reconsider', hidden: true, on: reconsiderMark });
  const trash = button('', { class: 'is-sign rb-trash', 'aria-label': 'В корзину', disabled: !R.canGo(file), on: () => away() }, 'trash');
  const words = el.textArea({ class: 'rb-textarea', rows: 1, 'aria-label': 'Комментарий', placeholder: 'Комментарий… (Enter)', on: { input: typed, keydown: entered } });
  const seal = el('div', { class: 'rb-seal', 'aria-hidden': 'true' });
  const remarks = el('ul', { class: 'rb-remarks', hidden: true }), past = el('details', { class: 'rb-history', hidden: true });
  const notes = el('details', { class: 'rb-notes rb-agent-comments', hidden: true }), replies = el('details', { class: 'rb-notes rb-replies', hidden: true });

  const node = el('article', { class: 'k-panel rb-card', 'data-key': key, 'aria-label': file.name },
    el('header', { class: 'rb-card-head' }, name, version, button('', { class: 'is-small is-sign is-bare rb-about', 'aria-label': `О файле: ${file.name}`, title: `О файле\n${file.sourceName} / ${file.path}`, on: about }, 'folder')),
    tabs, media,
    el('div', { class: 'rb-card-body' },
      el('div', { class: 'rb-meta' }, facts, by, status),
      reason, el('div', { class: 'rb-acts' }, el('div', { class: 'rb-marks', role: 'group', 'aria-label': 'Оценка' }, marks), trash), el('div', { class: 'rb-reconsider-row' }, reconsider), words, el('div', { class: 'rb-side' }, remarks, past, notes, replies)), seal);
  // after a press of the mouse the keys go to the card again, not to the button pressed last
  node.addEventListener('click', ev => { if (ev.detail) ev.target.closest('button, summary')?.blur(); });

  // ---- the file and its other forms ----
  let open = '', view = null;   // the title of the tab before him ('' — the file itself) and what stands there
  const views = new Map();      // what was looked at stays where it was: the moment of a video, the frame of a row
  const formNow = () => file.forms?.find(form => form.title === open) || null;
  const signOf = form => JSON.stringify(form ? [form.frames, form.files] : [file.frames, file.modified]);
  function viewOf(title) {
    const form = formNow(), sign = signOf(form), had = views.get(title);
    if (had?.sign === sign) return had.node;
    had?.node.drop?.();
    const what = form?.kind || kind, first = form ? form.files[0] : file;
    const full = () => enlarge(own), pin = button('', { class: 'is-sign is-bare rb-point', title: 'Пометка: место или слова к этому моменту (клавиша M)', 'aria-label': 'Пометка', on: () => enlarge(own, { point: true }) }, 'pin');
    const node = what !== 'image' ? film(urlOf(first), { label: form ? `${form.title}: ${first.name}` : file.name, sound: what === 'audio', stretches: !form, full, more: [pin] })
      : pictures((form || file.frames ? R.pagesOf(form || { frames: file.frames, files: [file] }) : [file]).map(f => ({ ...f, url: urlOf(f), words: f.says && form ? f.says : '' })), { full });
    node.ontime = node.onpage = () => talk?.draw(); node.onstretch = moved => talk?.stretched(moved);
    views.set(title, { sign, node });
    return node;
  }
  function show(title) {
    open = title; tabs.firstElementChild?.set(title);
    const next = viewOf(title);
    if (next === view) return;
    if (large) talk.settle();                      // what is said of the frame before him is kept while the frame is there
    view?.rest?.(); view?.media?.pause(); view?.choose?.(null); view?.hold?.(false);
    view = next; view.hold?.(large);
    setChildren(media, view);
    if (large) talk.paint();
  }
  function paintForms() {
    if (going) return;                            // a player made now would hold the file that is on its way to the bin
    const forms = file.forms || [];
    if (open && !formNow()) open = '';
    const all = R.wholeOf(file).length;
    trash.title = trash.disabled ? 'Рабочий файл Студии защищён' : `Проверить и убрать в корзину (Delete)${all > 1 ? ` · файлов в карточке: ${all}` : ''}`;
    if (!same(tabs, forms.map(form => [form.title, form.frames?.count || form.files.length]))) {
      tabs.hidden = !forms.length;
      setChildren(tabs, forms.length ? segmented('Что показать', [['', file.says || 'Файл', '', file.name], ...forms.map(form => {
        const many = form.frames?.count || form.files.length;
        return [form.title, [form.title, many > 1 ? el('small', {}, many) : null], '', many > 1 ? R.folderOf(form.files[0].path) : form.files[0].name];
      })], open, show) : null);
    }
    show(open);
  }

  // ---- the mark and the words ----
  const mark = () => R.markOf(file, board), now = () => (asked === null ? mark().verdict : asked);
  /** A confirmed reconsideration never clears the decision by pressing it again. */
  function press(id) {
    const m = mark();
    if (m.protected && reconsiderToken !== m.token) { tell(m.reason || 'Эта оценка защищена. Для пересмотра нажмите кнопку «Пересмотреть».', 'is-bad'); return; }
    return save(m.protected && now() === id ? id : now() === id && !(m.answered && asked === null) ? '' : id, true);
  }

  function reconsiderMark() {
    const m = mark();
    if (!m.protected) return;
    if (reconsiderArmed !== m.token) {
      reconsiderArmed = m.token;
      reconsider.textContent = 'Подтвердить пересмотр';
      tell(`${m.reason || 'Оценка защищена.'} Нажмите ещё раз, чтобы разрешить один вердикт для этой версии.`, 'is-bad');
      return;
    }
    reconsiderArmed = null; reconsiderToken = m.token;
    tell('Разрешён один вердикт для этой версии. Выберите оценку.', 'is-ok');
    paint();
  }

  function save(verdict, pressed = false) {
    const initial = mark();
    if (initial.protected && reconsiderToken !== initial.token) { tell(initial.reason || 'Эта оценка защищена.', 'is-bad'); return Promise.resolve(); }
    const allowedToken = initial.token;
    clearTimeout(timer); timer = 0;
    const comment = words.value, mine = (turn += 1);
    asked = verdict; failed = ''; next = { verdict, comment };
    paintMarks(); tell('Сохраняю…');
    line = line.then(async () => {
      if (mine !== turn) return;              // something newer goes instead: it carries both the mark and the words
      const before = mark();
      try {
        if (before.protected && (before.token !== allowedToken || reconsiderToken !== allowedToken)) throw new Error('Версия оценки изменилась. Пересмотр нужно подтвердить заново.');
        next = null;
        const { entry, attention } = await send(verdict, comment, before, Boolean(before.protected));
        board.keep(key, entry);
        if (attention && board.attention instanceof Map) board.attention.set(key, attention);
        if (before.protected && reconsiderToken === allowedToken) reconsiderToken = null;
        if (mine !== turn) return;            // something newer is on its way
        asked = null;
        if (words.value === comment) dirty = false;
        paint(); tell('Сохранено', 'is-ok');
        if (pressed) marked(own, before.verdict); else marked(own, null);
        Promise.resolve().then(() => board.refresh?.()).catch(() => {});
      } catch (e) {
        if (mine !== turn || timer) return;   // it goes again with the words he is typing
        reconsiderToken = null;
        asked = null; failed = e.message; wished = verdict;
        paint(); tell(`Не сохранилось: ${failed}`, 'is-bad');
        refused(own, e);
      }
    });
    return line;
  }
  /** The Studio refuses it when the file was written over since this page read it. */
  const send = (verdict, comment, before = mark(), reconsidering = false) => act('save_verdict', { ...of(before), verdict, comment, ...(before.protected && reconsidering ? { reconsider: true } : {}) });
  /** What is told of the file with everything he says of it. */
  function of(before = mark()) {
    return { item_key: key, root: file.root, path: file.path, kind, seen_modified: file.modified, new_version: before.stale,
      seen_updated_at: before.said?.updated_at || '', ...(before.token ? { review_token: before.token } : {}) };
  }
  function typed() { if (mark().protected) return; dirty = true; failed = ''; tell(''); clearTimeout(timer); timer = setTimeout(() => save(now()), LATER); }
  function entered(ev) { if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); if (dirty && !mark().protected) save(now()); } }
  function tell(text, look = '') { status.textContent = text; status.className = `rb-status ${look}`.trim(); }

  // ---- remarks ----
  /** ``picture``: makes a picture of what he saw, null when there is nothing new to show; ``seen``: a picture is due. The words go first and at
   *  once: a picture takes seconds, and the page may be closed by then. */
  function keepRemark(remark, picture, seen, first) { const w = { remark, picture, seen, first, error: '' }; waiting.push(w); return sendRemark(w); }
  function keptRemark(w) {
    const at = waiting.indexOf(w);
    waiting = waiting.filter((older, i) => i > at || older.remark.id !== w.remark.id);
  }
  function sendRemark(w) {
    w.error = ''; tell('Сохраняю…'); paint();
    w.sent = line.then(async () => {
      if (!waiting.includes(w)) return;  // a later edit already replaced this retry
      try {
        const { entry } = await act('save_remark', { ...of(), remark: w.remark, picture_mode: 'stretch', create_only: w.first });
        w.kept = true; keptRemark(w);
        board.keep(key, entry); paint();
        if (w.picture) {
          tell('Сохраняю снимок…');
          snapshots = snapshots.then(() => sendPicture(w.remark, w.picture));
        } else tell(w.seen ? 'Сохранено, но без снимка кадра' : 'Сохранено', 'is-ok');
        marked(own, null);
      } catch (e) { w.error = e.message; paint(); tell(`Пометка не сохранилась: ${e.message}`, 'is-bad'); refused(own, e); }
    });
    return line = w.sent;
  }
  // Decode one sheet at a time without delaying the next stroke. Only the write joins the card's queue.
  async function sendPicture(saved, picture) {
    const current = () => {
      const m = mark(), r = !m.stale && m.said.remarks?.find(r => r.id === saved.id);
      if (!r || dropping.has(saved.id) || r.at !== saved.at || r.until !== saved.until) return false;
      // A newer stroke needs another sheet. A change to the shared caption can use this one.
      if (waiting.some(w => w.remark.id === saved.id && w.picture && !w.error)) return false;
      const strokes = one => JSON.stringify(one.spot ? linesOf(one.spot) : []);
      return strokes(r) === strokes(saved);
    };
    if (!current()) return;
    const shot = await picture().then(p => p && lighter(p, LETTERS)).catch(() => null);
    return line = line.then(async () => {
      if (!current()) return;
      try {
        if (shot) board.keep(key, (await act('save_remark', { ...of(), remark: saved, picture: shot, picture_mode: 'attach' }, { keepalive: false })).entry);
        paint(); if (!own.failed) tell(shot ? 'Сохранено' : 'Сохранено, но без снимка кадра', 'is-ok');
      } catch (e) { tell(`Пометка сохранена, но без снимка кадра: ${e.message}`, 'is-bad'); }
    });
  }
  function dropRemark(id) {
    dropping.add(id);
    waiting = waiting.filter(w => w.remark.id !== id);
    paint();
    tell('Удаляю…');
    line = line.then(async () => {
      try { board.keep(key, (await act('drop_remark', { ...of(), remark_id: id })).entry); tell('Пометка удалена', 'is-ok'); marked(own, null); }
      catch (e) { tell(`Не удалилось: ${e.message}`, 'is-bad'); refused(own, e); }
      finally { dropping.delete(id); paint(); }
    });
    return line;
  }
  /** His remarks of this version of the file, with what he has changed in them and is not kept yet. */
  const pendingRemarks = () => new Map(waiting.map(w => [w.remark.id, w.remark]));
  function saidNow(includeNew = false) {
    const m = mark(), said = m.stale ? [] : m.said.remarks || [];
    if (!waiting.length) return dropping.size ? said.filter(r => !dropping.has(r.id)) : said;
    const pending = pendingRemarks();
    const edited = said.filter(r => !dropping.has(r.id)).map(r => {
      const update = pending.get(r.id);
      pending.delete(r.id);
      return update ? { ...r, ...update } : r;
    });
    return includeNew ? [...edited, ...pending.values()] : edited;
  }
  /** The whole screen is his, or the card is one of the board again. */
  function full(on) {
    large = on;
    if (on && !talk) {
      talk = talkOf({ kind, node, words, view: () => view, form: formNow, file: () => file, urlOf, remarks: () => saidNow(true),
        saving: id => waiting.some(w => w.remark.id === id && !w.error), keep: keepRemark, drop: dropRemark, show,
        lit: ids => { lit = ids; for (const li of remarks.querySelectorAll('[data-id]')) li.classList.toggle('is-lit', ids.includes(li.dataset.id)); } });
      node.append(talk.layer, talk.hint); words.after(talk.bar, talk.row);
      if (draft?.remark || draft?.at) talk.take(draft.remark, Boolean(draft.at));
    }
    if (!on) talk?.look(false);
    node.classList.toggle('is-full', on);
    view?.hold?.(on);
    if (on) talk.look(true); else view?.choose?.(null);
    paint();
  }

  /** To the bin: the whole card, or the ``files`` of one tab of it. The players let the files go first: Windows does not move a file
   *  that is being read. */
  async function away(files = null) {
    if (going || trash.disabled) return;
    going = true; node.inert = true;
    if (large) talk.settle();
    if (timer || (dirty && asked === null)) save(now());
    await line;
    await snapshots;
    if (own.failed) { going = false; node.inert = false; return; }  // the card says what was not kept
    const all = files || R.wholeOf(file), [first] = all;
    tell('Проверяю оценку и зависимости…');
    for (const v of views.values()) v.node.drop?.();
    views.clear(); view = null; setChildren(media, el('div', { class: 'rb-going' }, icon('trash', 30)));
    try {
      const done = await toBin((action, payload) => act(action, payload, { keepalive: false }), all.map(f => ({ key: R.keyOf(f), modified: f.modified })), rows => new Promise(resolve => {
        let yes = false;
        const dialog = windowOf('Файлы проекта', [
          el('p', {}, 'Убрать эти файлы из проекта в корзину?'),
          ...rows.map(row => el('p', {}, row.key)),
          button('Отмена', { on: () => dialog.close() }),
          button('В корзину', { on: () => { yes = true; dialog.close(); } }, 'trash'),
        ], { shut: () => resolve(yes) });
      }));
      if (!done) throw new Error("Перенос отменён");
      const { item, bin } = done;
      if (files) {
        const left = new Set(files.map(R.keyOf));
        file = { ...file, forms: file.forms.map(form => ({ ...form, files: form.files.filter(f => !left.has(R.keyOf(f))) })).filter(form => form.files.length) };
        open = ''; tell('');
      }
      taken(own, item, bin, Boolean(files));
    } catch (e) { if (gone) notice(`${R.titleOf(file, board)}: не убралось. ${e.message}`); else tell(`Не убралось: ${e.message}`, 'is-bad'); }
    going = false; node.inert = false;
    if (!gone) paint();
  }

  // ---- painting ----
  function paintMarks() {
    const current = mark(), v = now(), { answered, said } = current;
    if (reconsiderToken !== null && reconsiderToken !== current.token) reconsiderToken = null;
    if (reconsiderArmed !== null && reconsiderArmed !== current.token) reconsiderArmed = null;
    reconsider.hidden = !current.protected || !current.token;
    reconsider.disabled = !current.protected || reconsiderToken === current.token;
    reconsider.textContent = reconsiderArmed === current.token ? 'Подтвердить пересмотр' : reconsiderToken === current.token ? 'Разрешён один вердикт' : 'Пересмотреть';
    if (!same(seal, v)) setChildren(seal, v ? stamp(R.markWords(v), LOOKS[v]) : null);
    node.classList.remove('v-like', 'v-rework', 'v-dislike');
    if (v) node.classList.add(`v-${v}`);
    for (const [i, b] of marks.entries()) {
      const m = R.MARKS[i], on = v === m.id;
      b.setAttribute('aria-pressed', String(on));
      b.disabled = Boolean(current.protected && reconsiderToken !== current.token);
      b.title = `${on ? (current.protected || answered ? 'Оставить оценку' : 'Снять оценку') : m.act} (клавиша ${m.key})${on && asked === null ? `\nПоставлена: ${when(said.updated_at)}` : ''}`;
    }
  }

  function paint() {
    const m = mark(), info = R.infoOf(file, board);
    if (m.protected && timer) { clearTimeout(timer); timer = 0; dirty = false; }
    name.textContent = info.title || file.name; name.title = name.textContent;
    by.textContent = info.generator || ''; by.title = `Где создано: ${info.generator}`; by.hidden = !info.generator;
    node.classList.toggle('is-attn', Boolean(m.waits));
    reason.hidden = !m.reason; reason.textContent = m.reason;
    words.disabled = Boolean(m.protected);
    words.title = m.protected ? (m.reason || 'Комментарий к этой оценке закрыт для изменения.') : '';
    if (!dirty && document.activeElement !== words) { const text = m.protected ? m.said.comment || '' : m.stale ? '' : m.said.comment || ''; if (words.value !== text) words.value = text; }
    paintForms(); paintMarks(); paintRemarks(); paintPast(m); paintNotes(notes, R.notesOf(file, board), board.notesError, m.unread ? m.replies : null);
  }

  const same = (host, what) => { const sign = JSON.stringify(what); if (host.dataset.sign === sign) return true; host.dataset.sign = sign; return false; };
  /** ``n``: its number, the same as over the picture; none for a remark of an earlier version, which is only read. The row stays while it
   *  looks the same (``repaint``), so a press asks what the remark is by then. */
  function remarkRow(r, n = 0) {
    const at = momentWords(r), newest = () => saidNow().find(x => x.id === r.id) || r, edit = () => enlarge(own, { remark: newest() });
    return el('li', { class: [r.done && 'is-done', n && lit.includes(r.id) && 'is-lit'].filter(Boolean).join(' '), 'data-id': r.id },
      n ? el.action({ class: 'rb-pin', style: `background: ${TONES[r.what] || TONES.fix}`, 'aria-label': `Пометка ${n}`, on: edit }, n) : null,
      !at ? null : n ? link(at, () => { const { at: from, spot } = newest(); show(spot?.file ? R.formOf(file, spot.file)?.title || '' : ''); view.go(from ?? spot.moment); }, { title: 'Показать этот момент' }) : el('span', { class: 'rb-at' }, at),
      n ? link(R.remarkWords(r), edit, { class: 'rb-said', title: 'Открыть пометку' }) : el('span', {}, R.remarkWords(r)), R.remarkState(r) ? el('small', {}, R.remarkState(r)) : null, answerTo(r));
  }
  /** What the agent wrote on putting it right, and the file it is right in when that is another one. */
  function answerTo(r) {
    if (!r.fixed) return null;
    const at = r.fixed.item_key.indexOf(':'), there = { root: r.fixed.item_key.slice(0, at), path: r.fixed.item_key.slice(at + 1) };
    return el('p', { class: 'rb-answer' }, el('b', {}, r.fixed.agent), ` ${r.fixed.text} `,
      there.path === file.path && there.root === file.root ? null : el('a', { class: 'k-link', href: urlOf(there), target: '_blank', rel: 'noopener', title: there.path }, 'Открыть исправленное'));
  }
  const waitingRow = w => el('li', { class: 'is-waiting' }, momentWords(w.remark) ? el('span', { class: 'rb-at' }, momentWords(w.remark)) : null, el('span', {}, R.remarkWords(w.remark)),
    w.error ? link('Повторить', () => sendRemark(w), { title: w.error }) : el('small', {}, 'сохраняю…'));

  function paintRemarks() {
    const said = saidNow(), all = said.map((r, i) => ({ r, n: i + 1 })).sort((a, b) => Number(a.r.done) - Number(b.r.done) || a.n - b.n);
    if (same(remarks, [said, large, waiting.map(w => [w.remark, w.error])])) return;
    const few = large ? all.length : 3, rows = all.map(({ r, n }) => remarkRow(r, n)), going = waiting.filter(w => w.error || !said.some(r => r.id === w.remark.id));
    remarks.hidden = !all.length && !going.length;
    // The picture of a remark comes seconds after its words: the row he presses at that moment is not taken from under the hand.
    rows.forEach((row, i) => { row.known = all[i].r.id; });
    const more = rows.length > few ? el('li', { class: 'is-more' }, el('details', {}, el('summary', {}, `Ещё ${rows.length - few}`), el('ul', { class: 'rb-remarks' }, rows.slice(few)))) : null;
    if (more) more.firstElementChild.open = Boolean(remarks.querySelector('.is-more > details')?.open);
    repaint(remarks, [...going.map(waitingRow), ...rows.slice(0, few), more].filter(Boolean));
    if (large) talk.paint();
  }

  function paintPast(m) {
    const items = R.marksBefore(m);
    if (same(past, items)) return;
    past.hidden = !items.length; past.open = m.stale;
    setChildren(past, el('summary', {}, m.stale ? `${m.said.verdict ? 'Оценка' : 'Пометки'} прежней версии файла` : `${items.some(v => v.verdict) ? 'Оценки' : 'Пометки'} прежних версий: ${items.length}`), items.map(v => el('div', { class: 'rb-past' },
      el('p', {}, el('b', {}, R.markWords(v.verdict)), el('small', {}, when(v.updated_at))), v.comment ? el('p', {}, v.comment) : null, v.remarks?.length ? el('ul', { class: 'rb-remarks' }, v.remarks.map(r => remarkRow(r))) : null)));
  }

  function paintNotes(box, all, failed = '', unread = null) {
    if (same(box, [all, failed, unread])) return;
    box.hidden = !all.length && !failed;
    if (box.hidden) { setChildren(box); return; }
    const last = all.at(-1), head = n => [
      n.iteration ? el('strong', { class: 'rb-reply-title' }, n.previous ? 'Ответ на предыдущую итерацию' : `Ответ на итерацию v${n.iteration}`) : null,
      el('span', { class: 'rb-note-head' }, `Агент: ${n.agent}`, el('small', {}, [when(n.created_at), n.previous && `v${n.iteration}`, n.of && `вкладка «${n.of}»`].filter(Boolean).join(', '))),
    ];
    const read = unread ? button('Прочитано', { class: 'is-small', on: async () => { try { await board.readReplies(unread); paint(); } catch (e) { tell(`Не удалось отметить ответ: ${e.message}`, 'is-bad'); } } }) : null;
    setChildren(box, el('summary', {}, failed ? el('span', { class: 'k-bad' }, failed) : [head(last), el('span', { class: 'rb-note-last' }, last.observation), all.length > 1 ? el('small', { class: 'rb-note-more' }, `Всего заметок: ${all.length}`) : null]), read,
      failed ? null : [...all].reverse().map((n, i) => el('section', { class: 'rb-agent-note' }, i ? head(n) : null, el('p', {}, n.observation),
        n.suggested_uses?.length ? [el('b', {}, 'Куда подходит'), el('ul', {}, n.suggested_uses.map(u => el('li', {}, u)))] : null, n.issues ? el('p', { class: 'rb-issues' }, el('b', {}, 'Что осталось: '), n.issues) : null)));
  }

  // ---- «О файле» ----
  const linksOf = f => [el('a', { class: 'k-link', href: urlOf(f), target: '_blank', rel: 'noopener' }, 'Открыть файл отдельно'), el('a', { class: 'k-link', href: urlOf(f), download: f.name }, 'Скачать')];
  /** The words of a file as they are and ``made_from``: where its cell is. */
  async function moveTo(f, made_from) {
    const id = R.keyOf(f), info = R.infoOf(f, board);
    const { entry } = await act('set_media_info', { item_key: id, title: info.title || f.name, generator: info.generator || '', series: info.series || '', made_from });
    board.info.set(id, entry);
    renamed(true);
  }
  /** What is said of another form of the work: where it lies, and that it may stand by itself. */
  function aboutForm(form) {
    const f = view.page?.() || form.files[0], said = el.note({ role: 'status' });
    const apart = button('Сделать отдельной карточкой', { on: async () => {
      apart.disabled = true;
      try { await moveTo(form.frames ? form.files[0] : f, 'alone'); dialog.close(); } catch (e) { apart.disabled = false; said.className = 'k-bad'; said.textContent = e.message; }
    } }, 'unfold');
    const bin = button('В корзину', { disabled: !R.canGo(f), title: form.frames ? 'Проверить кадры вкладки перед переносом' : 'Проверить файл перед переносом', on: () => { dialog.close(); away(form.frames ? R.pagesOf(form) : [f]); } }, 'trash');
    const dialog = windowOf(`О файле: ${form.title.toLowerCase()}`, [el('p', { class: 'rb-item-path' }, `${file.sourceName} / ${f.path}`), el('p', { class: 'rb-links' }, linksOf(f)),
      el.note({}, `${R.infoOf(f, board).title && R.infoOf(f, board).title !== f.name ? `«${R.infoOf(f, board).title}». ` : ''}Сделано из «${R.titleOf(file, board)}». Оценка у них общая.`), el.actions(said, bin, apart)]);
  }

  function about() {
    if (formNow()) { aboutForm(formNow()); return; }
    const info = R.infoOf(file, board), names = known(file), folder = R.folderOf(file.path), said = el.note({ role: 'status' });
    const list = (id, all) => el('datalist', { id }, all.map(v => el.option({ value: v })));
    const field = (words_, value, attrs) => { const input = el.textBox({ type: 'text', value, ...attrs }); return [input, el.field(words_, input)]; };
    const [title, titleRow] = field('Название', info.title || file.name, { required: true, maxlength: 200 });
    const [generator, generatorRow] = field('Где создано', info.generator, { maxlength: 80, placeholder: 'Не указано', list: 'rb-generators' });
    const [series, seriesRow] = field('Серия', info.series, { maxlength: 120, placeholder: 'Без серии', list: 'rb-series', title: 'Файлы одной серии — версии одного результата: на доске это одна карточка' });
    const m = mark().said, spoken = Boolean(m.verdict || m.comment || m.remarks?.length), whole = Boolean(file.forms?.length);
    const from = el.dropdown({ disabled: spoken || whole, title: spoken ? 'На файле стоит ваша оценка: он остаётся отдельной карточкой' : whole ? 'В этой карточке уже собраны другие формы файла' : 'Кадры, лист, сравнение или крупный план встанут вкладкой в карточку исходного файла' },
      el.option({ value: '' }, 'Отдельная работа'), names.beside.map(f => el.option({ value: R.keyOf(f) }, R.titleOf(f, board))));
    const keep = button('Сохранить', { class: 'is-yes', type: 'submit' }, 'tick');
    const send = async ev => {
      ev.preventDefault();
      keep.disabled = true; said.className = 'k-note'; said.textContent = 'Сохраняю…';
      try {
        const { entry } = await act('set_media_info', { item_key: key, title: title.value.trim(), generator: generator.value.trim(), series: series.value.trim(), ...(from.value ? { made_from: from.value } : {}) });
        board.info.set(key, entry);
        dialog.close(); paint(); renamed(Boolean(from.value));
      } catch (e) { keep.disabled = false; said.className = 'k-bad'; said.textContent = e.message; }
    };
    // Attempts with the same name that nobody has put together: one press makes them versions on one card.
    const takes = el('p', { class: 'rb-takes', hidden: true });
    if (!info.series && !file.earlierOf) act('list_takes', { item_key: key }).then(({ takes: beside }) => {
      if (!beside.length) return;
      const nameOf = k => k.slice(k.lastIndexOf('/') + 1).replace(/^[^:/]*:/, '');
      const join = button('Собрать в одну карточку', { class: 'is-small', title: 'Новейшая будет сверху, прежние откроются по номеру версии. Оценки остаются у своих файлов', on: async () => {
        join.disabled = true;
        try {
          const { entries } = await act('join_takes', { item_key: key });
          for (const [k, entry] of Object.entries(entries)) board.info.set(k, entry);
          dialog.close(); renamed(true);
        } catch (e) { join.disabled = false; said.className = 'k-bad'; said.textContent = e.message; }
      } });
      takes.append(el('span', {}, `Рядом ${beside.length === 1 ? 'ещё одна попытка' : `другие попытки: ${beside.length}`} — ${beside.slice(0, 3).map(nameOf).join(', ')}${beside.length > 3 ? '…' : ''}`), join);
      takes.hidden = false;
    }, () => {});   // the rest of the window works without it
    const dialog = windowOf('О файле', [
      el('p', { class: 'rb-item-path' }, `${file.sourceName} / ${(view.page?.() || file).path}`),
      board.infoError ? el('p', { class: 'k-bad' }, board.infoError) : null,
      el('p', { class: 'rb-links' }, linksOf(view.page?.() || file),
        info.made_from === 'alone' && !spoken ? link('Вернуть в карточку исходного', () => { dialog.close(); moveTo(file, '').catch(e => tell(`Не сохранилось: ${e.message}`, 'is-bad')); }) : null,
        folder ? link('Не показывать эту папку', () => { dialog.close(); hide(folder); }, { title: `«${folder}». Вернуть её можно в «Что показывать»` }) : null),
      takes,
      el('form', { class: 'rb-form', on: { submit: send } }, titleRow, el('div', { class: 'rb-pair' }, generatorRow, seriesRow), names.beside.length ? el.field('Сделано из', from) : null, list('rb-generators', names.generators), list('rb-series', names.series), el.actions(said, keep)),
    ]);
  }

  const own = {
    node, kind, key, press, save, paint, away, full,
    /** In the whole screen: what he says there. */
    get talk() { return talk; },
    /** The film stops: another one takes the screen. */
    rest() { view?.rest?.(); view?.media?.pause(); },
    get file() { return file; },
    /** What the keys of a player go to: the video, the recording or the row of pictures before him. */
    get player() { return view?.toggle ? view : null; },
    /** The same file read anew: something made from it may have come or gone. */
    take(fresh) { file = fresh; paint(); },
    get failed() { return failed || waiting.find(w => w.error)?.error || ''; },
    /** What was not kept. */
    get lost() { return failed ? (dirty ? 'Не сохранился комментарий к' : 'Не сохранилась оценка') : 'Не сохранилась пометка к'; },
    get dirty() { return dirty; },
    get gone() { return gone; },
    /** Something of his is not in the Studio yet. */
    unsaved: () => dirty || asked !== null || Boolean(failed) || waiting.length > 0 || dropping.size > 0 || Boolean(talk?.unsaved()),
    /** He is writing here: the card stays where it is, whatever comes to the list. */
    busy: () => large || dirty || document.activeElement === words,
    /** Once more. When the file is another one by now, the words go to it, a mark does not: he has not seen it. */
    async again(fresh) {
      const other = Boolean(fresh) && fresh.modified !== file.modified;
      if (fresh) file = fresh;
      for (const w of waiting) if (w.error) sendRemark(w);
      if (!failed) await line; else if (other && !dirty) failed = ''; else await save(other ? now() : wished);
    },
    /** What passes to the card that takes its place: the words and the place of the cursor. */
    draft: () => (own.unsaved() || document.activeElement === words
      ? { text: dirty ? words.value : null, at: document.activeElement === words ? [words.selectionStart, words.selectionEnd] : null, waiting, remark: talk?.draft() || null } : null),
    /** The version of a series this card stands for: its number and the switch that shows the others. */
    version(files, open, toggle) {
      const folded = !open && files.length > 1 && file === files.at(-1);
      const history = folded ? R.historyOf(files, board) : null, warning = history?.warning;
      paintNotes(replies, history?.replies || []);
      const text = files.length > 1 ? `v${files.indexOf(file) + 1} / ${files.length}` : '';
      if (same(version, [text, folded, warning, R.infoOf(file, board).series])) return;
      setChildren(version, !text ? null : !folded ? el('span', { class: 'k-tag', title: 'Версия этого результата' }, text)
        : button(text, { class: `is-small rb-iter${warning ? ' has-news' : ''}`, 'aria-expanded': 'false', title: warning || `Показать все версии рядом: ${files.length}`, on: toggle }, 'unfold'));
    },
    /** What is typed and not sent yet is sent. */
    flush() { if (timer || (dirty && asked === null && !failed)) save(now()); },
    /** The page is being left: there will be no turn to wait for. */
    leave() {
      const last = !mark().protected && (timer || (dirty && asked === null)) ? { verdict: now(), comment: words.value } : next;
      clearTimeout(timer); timer = 0;
      if (last) send(last.verdict, last.comment).catch(() => {});
      // what was sent already goes once more: nobody waits here to see whether it arrived, and the Studio knows a remark by its name
      const pending = pendingRemarks(), remark = talk?.last();
      if (remark) pending.set(remark.id, remark);
      for (const latest of pending.values()) if (!dropping.has(latest.id)) act('save_remark', { ...of(), remark: latest, picture_mode: 'stretch' }).catch(() => {});
      for (const id of dropping) act('drop_remark', { ...of(), remark_id: id }).catch(() => {});
    },
    drop() { clearTimeout(timer); timer = 0; gone = true; for (const v of views.values()) v.node.drop?.(); node.remove(); },
  };
  if (draft && draft.text !== null) { words.value = draft.text; dirty = true; }
  paint();
  if (draft) tell(draft.why, 'is-bad');
  // remarks the card before this one was still sending: it tells how that ended
  for (const w of waiting) if (!w.error) w.sent.then(() => { if (w.kept) keptRemark(w); paint(); });
  return own;
}
