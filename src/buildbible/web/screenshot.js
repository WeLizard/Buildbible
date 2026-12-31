// «Снимок» in the page itself (V-190): the screen of the Studio, a picture from a file or the clipboard, or another window of this
// device; marks over it, a line of words, and it goes to a project like a shot of the PC's helper (onboarding/snapshots.py).
// Works from outside too: there is no helper there, and the shot goes in pieces (server/upload_parts.py).
import { TOOLS, board } from './screenshot-marks.js';

const el = globalThis.BBControls.shell;
const PART = 700_000;          // the entrance from outside takes a request up to a megabyte
const HEAVY = 5_000_000;       // a photograph grows several times as PNG: it is made smaller
const DOTS = 16_000_000, SIDE = 16_000; // what a canvas of a phone and the Studio (snapshots.py) take
const LATELY = 10 * 60_000;    // an older failure has nothing to do with this picture
const FRAME_WAIT = 25_000;
const NOTE = 500;
const errors = window.BBShotErrors || [];
const told = globalThis.BBControls.toastFor(5000); // only when the window is closed: an open one says it itself

let win = null;                // the window with everything typed and drawn in it: closed by mistake, it opens as it was

const wait = ms => new Promise(done => setTimeout(done, ms));
const painted = () => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));

// ---- Where the picture comes from ----------------------------------------------------------------------------------------------

const frames = () => [...document.querySelectorAll('iframe')].filter(f => f.checkVisibility() && f.getBoundingClientRect().width > 0);

const fit = (w, h) => Math.min(1, SIDE / Math.max(w, h), Math.sqrt(DOTS / (w * h)));
function drawn(source, w, h) {
  const k = fit(w, h), canvas = Object.assign(document.createElement('canvas'), { width: Math.max(1, Math.floor(w * k)), height: Math.max(1, Math.floor(h * k)) });
  canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas;
}

/** The page as the browser draws it, without asking for the screen: so it works on a phone and from outside. */
async function thisScreen() {
  const { snapdom } = await import('./vendor/snapdom.js');
  const made = snapdom(document.documentElement, { clip: 'viewport', embedFonts: true, excludeMode: 'remove',
    backgroundColor: getComputedStyle(document.body).backgroundColor }).then(r => r.toCanvas({ dpr: Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(DOTS / (innerWidth * innerHeight))) }));
  const picture = await Promise.race([made, wait(FRAME_WAIT).then(() => { throw new Error('Экран слишком тяжёлый и не снялся.'); })]);
  const closed = frames().filter(f => { try { return !f.contentDocument; } catch (e) { return true; } }).map(f => f.title || 'инструмента');
  return { picture: await lighter(picture), says: closed.length ? `Окно «${closed[0]}» браузер снять не даёт: на его месте пусто. Вложите снимок экрана картинкой.` : '' };
}

async function fromFile(file) {
  let bitmap;
  try { bitmap = await createImageBitmap(file); } catch (e) { throw new Error('Эта картинка не открылась. Подойдёт PNG, JPEG или WebP.'); }
  const canvas = drawn(bitmap, bitmap.width, bitmap.height);
  bitmap.close();
  return { picture: await lighter(canvas), says: '' };
}

async function lighter(canvas) {
  for (let i = 0; i < 6; i++) {
    const size = await new Promise(done => canvas.toBlob(b => done(b ? b.size : Infinity), 'image/png'));
    if (size <= HEAVY) break;
    const part = Math.max(.4, Math.min(.85, Math.sqrt(HEAVY / size)));
    const less = Object.assign(document.createElement('canvas'), { width: Math.round(canvas.width * part), height: Math.round(canvas.height * part) });
    less.getContext('2d').drawImage(canvas, 0, 0, less.width, less.height);
    canvas = less;
  }
  return canvas;
}

const canShare = () => Boolean(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);

async function otherWindow() {
  let stream;
  try { stream = await navigator.mediaDevices.getDisplayMedia({ video: { cursor: 'never' }, audio: false }); } catch (e) {
    if (e.name === 'NotAllowedError') return null; // he changed his mind
    throw new Error('Браузер не дал снять окно.');
  }
  const video = Object.assign(document.createElement('video'), { srcObject: stream, muted: true });
  try {
    await video.play();
    await wait(300); // the first frame may still have the browser's own question on it
    return { picture: await lighter(drawn(video, video.videoWidth, video.videoHeight)), says: '' };
  } finally { stream.getTracks().forEach(t => t.stop()); }
}

// ---- What goes with it ---------------------------------------------------------------------------------------------------------

/** What an agent needs to see the same: the address, the open screen and tool, the window, what failed lately. Paths only, no values. */
function context(source) {
  const about = { source, window: { w: innerWidth, h: innerHeight, scale: window.devicePixelRatio || 1 }, browser: navigator.userAgent.slice(0, 200) };
  if (source !== 'studio') return about;
  const failed = [window, ...frames().map(f => { try { return f.contentWindow.performance ? f.contentWindow : null; } catch (e) { return null; } })].filter(Boolean)
    .flatMap(w => w.performance.getEntriesByType('resource').filter(r => r.responseStatus >= 400 && w.performance.now() - r.startTime < LATELY).map(r => ({ path: new URL(r.name).pathname.slice(0, 200), status: r.responseStatus })));
  return { ...about, address: location.pathname + location.hash, project: (window.BBConnected && window.BBConnected.current()) || null,
    screen: (document.querySelector('.view-section.active') || { id: '' }).id, tools: frames().map(f => (f.title || '').slice(0, 80)).filter(Boolean).slice(0, 5),
    failed: failed.slice(-10), errors: errors.filter(e => Date.now() - Date.parse(e.at) < LATELY).slice(-5) };
}

const base64 = blob => new Promise((done, fail) => {
  const reader = new FileReader();
  reader.onload = () => done(reader.result.slice(reader.result.indexOf(',') + 1));
  reader.onerror = () => fail(new Error('Картинка не прочиталась'));
  reader.readAsDataURL(blob);
});

class Refused extends Error {}

const SIGNED_OUT = 'Вход закончился. Сохраните снимок файлом и войдите заново.';

async function post(url, body, tries = 3) {
  for (let turn = 1; ; turn++) {
    let answer = null;
    try { answer = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, redirect: 'manual' }); } catch (e) { /* no connection: once more */ }
    if (answer && answer.type === 'opaqueredirect') throw new Refused(SIGNED_OUT); // the entrance from outside leads to its own page
    if (answer && answer.ok) return { status: answer.status, data: await answer.json() };
    if (answer && answer.status < 500) {
      const said = await answer.json().catch(() => null);
      throw new Refused(answer.status === 401 ? SIGNED_OUT : (said && typeof said.detail === 'string' && said.detail) || 'Снимок не принят.');
    }
    if (turn >= tries) throw new Error(answer ? 'Домашний ПК сейчас не отвечает.' : 'Нет связи со Студией.');
    await wait(1000 * turn);
  }
}

/** The same shot has the same name however many times it is sent: an answer lost on the way does not make two of it. */
async function nameOf(bytes) {
  const all = window.isSecureContext ? new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)) : crypto.getRandomValues(new Uint8Array(12));
  return Array.from(all.subarray(0, 12), b => b.toString(16).padStart(2, '0')).join('');
}

async function send(project, body, progress) {
  const url = `/api/connected/${encodeURIComponent(project)}/snapshots`, bytes = new TextEncoder().encode(JSON.stringify(body));
  const upload = await nameOf(bytes), of = Math.ceil(bytes.length / PART);
  for (let turn = 0; turn < 2; turn++) { // the Studio has started anew meanwhile and forgot the first pieces: all of them once more
    for (let part = 0; part < of; part++) {
      if (of > 1) progress(Math.round(100 * part / of));
      const { status, data } = await post(`${url}?${new URLSearchParams({ upload, part, of })}`, bytes.subarray(part * PART, (part + 1) * PART));
      if (status === 201) return data;
    }
  }
  throw new Error('Снимок дошёл не весь.');
}

// ---- The window ----------------------------------------------------------------------------------------------------------------

function build() {
  const d = {};
  const say = (text, bad = false) => { d.status.textContent = text; d.status.classList.toggle('bad', bad); };
  const stage = el('div', { class: 'shot-stage' });
  d.message = el('p', { class: 'shot-message', role: 'status' });
  const marks = board(stage, { changed: () => refresh(), ask: askWords });

  function refresh() {
    const has = marks.has(), busy = Boolean(d.busy);
    d.undo.disabled = busy || !marks.undoes();
    d.send.disabled = d.save.disabled = !has || busy;
    d.tools.forEach(b => { b.disabled = !has || busy; });
    [...d.sources, d.later, d.project].forEach(b => { b.disabled = busy; }); // what is being sent stays as it is until the answer
    stage.inert = busy;
    const { source } = marks.about() || {};
    d.sources.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.source === source)));
    d.facts.hidden = source !== 'studio';
    if (has) { const { w, h } = marks.size(); d.size.textContent = `${w} × ${h}`; } else d.size.textContent = '';
  }

  function pick(id) {
    marks.pick(id);
    d.tools.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tool === id)));
  }

  function askWords(at, done) {
    const box = stage.getBoundingClientRect(), input = el('input', { type: 'text', class: 'k-input shot-words', maxlength: '300', 'aria-label': 'Подпись на картинке', placeholder: 'Подпись и Enter' });
    input.style.left = `${Math.max(4, Math.min(at.left - box.left, box.width - 230))}px`;
    input.style.top = `${Math.max(4, Math.min(at.top - box.top, box.height - 44))}px`;
    let over = false;
    const finish = keep => { if (over) return; over = true; const text = input.value; input.remove(); if (keep) done(text); };
    input.addEventListener('keydown', e => {
      if (e.key !== 'Enter' && e.key !== 'Escape') return;
      e.preventDefault(); e.stopPropagation(); finish(e.key === 'Enter');
    });
    input.addEventListener('blur', () => finish(true));
    stage.append(input);
    input.focus();
  }

  function show(got, source) {
    if (!got || d.busy) return;
    const drawnOn = marks.marked();
    marks.show(got.picture, { ...context(source), taken: new Date().toISOString() });
    pick('rect');
    chooseProject();
    say(got.says || (drawnOn ? 'Картинка новая. Прежнюю с пометками вернёт «Отменить».' : ''), Boolean(got.says));
  }

  function refused(e) {
    say(e.message, true);
    if (!marks.has()) empty(e.message);
  }

  function empty(text) { d.message.textContent = text; stage.replaceChildren(d.message); }

  /** The window steps aside, the screen is taken as it stands, the window comes back with it. */
  async function takeScreen(seconds = 0) {
    if (d.taking || d.busy) return;
    d.taking = true;
    d.dialog.close();
    const note = el('div', { class: 'shot-count', role: 'status', 'data-capture': 'exclude' });
    let stop = false;
    document.body.append(note);
    if (note.showPopover) { note.setAttribute('popover', 'manual'); note.showPopover(); } // over an open window too
    try {
      for (let left = seconds; left > 0 && !stop; left--) {
        note.replaceChildren(`Откройте то, что снять. Снимаю через ${left}…`, el.action({ class: 'secondary small', on: { click: () => { stop = true; } } }, 'Отменить'));
        await wait(1000);
      }
      if (!stop) {
        note.replaceChildren('Снимаю экран…');
        await painted();
        show(await thisScreen(), 'studio');
      }
    } catch (e) { refused(e.message ? e : new Error('Экран не снялся.')); } finally { d.taking = false; note.remove(); open(); }
  }

  async function takeFile(file) {
    if (!file || d.busy) return;
    try { show(await fromFile(file), 'picture'); } catch (e) { refused(e); }
  }

  const file = el.file({ accept: 'image/*', class: 'shot-file', 'aria-label': 'Картинка с этого устройства', tabindex: '-1', on: { change: () => { takeFile(file.files[0]); file.value = ''; } } });
  const source = (id, label, title, run) => el.action({ 'data-source': id, 'aria-pressed': 'false', title, on: { click: run } }, label);
  d.sources = [source('studio', 'Этот экран', 'Студия, как она видна сейчас', () => takeScreen()),
    source('picture', 'Картинка', 'С этого устройства. Скопированную можно вставить сочетанием Ctrl+V', () => file.click()),
    canShare() ? source('window', 'Другое окно', 'Любая программа или весь экран: браузер спросит, что показать', async () => {
      try { show(await otherWindow(), 'window'); } catch (e) { refused(e); }
    }) : null].filter(Boolean);
  d.later = el.action({ class: 'secondary small', title: 'Успеете открыть меню или окно, которое надо снять', on: { click: () => takeScreen(5) } }, 'Экран через 5 с');
  d.tools = TOOLS.map(([id, label, title]) => el.action({ class: 'shot-tool', 'data-tool': id, 'aria-pressed': 'false', title, on: { click: () => pick(id) } }, label));
  d.undo = el.action({ class: 'secondary small', title: 'Убрать последнюю пометку (Ctrl+Z)', on: { click: () => marks.undo() } }, 'Отменить');
  d.size = el('span', { class: 'shot-size' });

  d.note = el.textArea({ rows: '3', maxlength: String(NOTE), placeholder: 'Что здесь не так или что это', 'aria-label': 'Что на снимке' });
  d.project = el.dropdown({ 'aria-label': 'Проект', on: { change: () => { d.chosen = d.project.value; } } });
  d.mine = el.check({});
  d.with = el.check({ checked: true });
  d.facts = el.toggle({ title: 'Адрес экрана, открытый инструмент и ошибки страницы за последние десять минут. По ним понятно, что сломалось' }, d.with, 'Приложить адрес и ошибки экрана');
  d.send = el.action({ class: 'primary', on: { click: () => deliver() } }, 'Отправить');
  d.save = el.action({ class: 'secondary', on: { click: () => keep() } }, 'Сохранить файлом');
  d.status = el('p', { class: 'shot-status', role: 'status' });
  d.form = el('form', { class: 'shot-form' },
    el.field('Что здесь', d.note), el.field('В какой проект', d.project),
    el.toggle({ title: 'Останется в проекте, но агенты его не увидят' }, d.mine, 'Только для меня'), d.facts,
    el('div', { class: 'shot-ends' }, d.send, d.save), d.status);
  d.form.addEventListener('submit', e => { e.preventDefault(); deliver(); });
  d.after = el('div', { class: 'shot-form', hidden: true });

  d.dialog = el('dialog', { class: 'shot', 'aria-labelledby': 'shot-title', 'data-capture': 'exclude' },
    el('header', { class: 'shot-head' }, el('h2', { id: 'shot-title' }, 'Снимок'),
      el('div', { class: 'shot-seg', role: 'group', 'aria-label': 'Что снять' }, d.sources), d.later, file,
      el.action({ class: 'shot-x', 'aria-label': 'Закрыть', title: 'Закрыть (Esc). Начатое останется', on: { click: () => d.dialog.close() } }, '×')),
    el('div', { class: 'shot-body' },
      el('section', { class: 'shot-main', 'aria-label': 'Картинка' },
        el('div', { class: 'shot-tools', role: 'toolbar', 'aria-label': 'Пометки' }, d.tools, d.undo, d.size), stage),
      el('aside', { class: 'shot-side' }, d.form, d.after)));
  d.dialog.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.code === 'KeyZ' && !d.busy && !e.target.closest('input, textarea')) { e.preventDefault(); marks.undo(); }
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && e.target === d.note) { e.preventDefault(); deliver(); }
  });
  d.dialog.addEventListener('paste', e => {
    const copied = e.clipboardData, picture = [...(copied ? copied.files : [])].find(f => f.type.startsWith('image/'));
    if (picture && e.target.closest('input, textarea') && copied.types.includes('text/plain')) return; // a table copies itself both ways: in a field its words are wanted
    if (picture) { e.preventDefault(); takeFile(picture); }
  });
  d.dialog.addEventListener('dragover', e => e.preventDefault());
  d.dialog.addEventListener('drop', e => { e.preventDefault(); takeFile([...e.dataTransfer.files].find(f => f.type.startsWith('image/'))); });

  /** A picture of the Studio is about the Studio: its own project when it is connected. Any other goes to the open project. */
  function chooseProject() {
    const all = d.projects || [], own = all.find(p => p.own), current = window.BBConnected && window.BBConnected.current();
    const want = d.chosen || (all.length === 1 ? all[0].id : own && (marks.about() || {}).source === 'studio' ? own.id : current);
    d.project.value = all.some(p => p.id === want) ? want : ''; // none fits: he says it himself, the first of the list is nobody's choice
  }

  async function readProjects() {
    try {
      const answer = await fetch('/api/snip/projects');
      if (!answer.ok) throw new Error();
      d.projects = await answer.json();
    } catch (e) { d.projects = d.projects || (window.BBConnected ? await window.BBConnected.known().catch(() => []) : []); }
    if (d.busy) return;
    d.project.replaceChildren(el.option({ value: '' }, 'Выберите проект'), ...d.projects.map(p => el.option({ value: p.id }, p.name)));
    chooseProject();
  }

  async function deliver() {
    if (d.busy || !marks.has()) return;
    const note = d.note.value.replace(/\s+/g, ' ').trim();
    if (!note) { say('Напишите, что на снимке: без слов его не понять.', true); d.note.focus(); return; }
    if (!d.project.value) { say('Выберите проект.', true); d.project.focus(); return; }
    const to = { id: d.project.value, name: d.project.selectedOptions[0].textContent };
    d.busy = true; refresh(); say('Готовлю снимок…');
    try {
      const { original, preview, shapes } = await marks.result();
      const about = marks.about(), { source, taken } = about;
      const body = { note, private: d.mine.checked, original_png: await base64(original), shapes, context: d.with.checked ? about : { source, taken }, ...(preview ? { preview_png: await base64(preview) } : {}) };
      const made = await send(to.id, body, percent => say(`Отправляю… ${percent} %`));
      sent(made, preview, to);
    } catch (e) {
      say(e instanceof Refused ? e.message : `${e.message} Снимок остался здесь: отправьте ещё раз позже или сохраните файлом.`, true);
      if (!d.dialog.open) told('Снимок не отправился. Он ждёт вас под кнопкой «Снимок».', true);
    } finally { d.busy = false; refresh(); }
  }

  function sent(made, preview, { id: project, name }) {
    if (!d.dialog.open) { // he has gone on with his work: a word is enough
      win = null;
      d.dialog.remove();
      told(`Снимок отправлен в проект «${name}».`);
      return;
    }
    const look = () => {
      d.dialog.close();
      const path = `inbox/snapshots/${made.id}/original.png`;
      window.BBViewer.open({ projectId: project, projectName: name, root: 'companion', path, ...(preview ? { compare: { root: 'companion', path: path.replace('original', 'preview') } } : {}) });
    };
    win = null; // the next one begins clean
    d.form.hidden = true;
    d.after.hidden = false;
    d.dialog.classList.add('is-sent');
    d.after.replaceChildren(el('h3', {}, 'Снимок отправлен'),
      el('p', {}, made.private ? `Он в проекте «${name}», агенты его не увидят.` : `Он в проекте «${name}». Агент увидит его, когда возьмётся за проект.`),
      el('div', { class: 'shot-ends' }, el.action({ class: 'primary', on: { click: () => d.dialog.close() } }, 'Готово'),
        window.BBViewer ? el.action({ class: 'secondary', on: { click: look } }, 'Открыть') : null));
    d.dialog.addEventListener('close', () => d.dialog.remove(), { once: true });
    d.after.querySelector('button').focus();
  }

  async function keep() {
    const { original, preview } = await marks.result(), link = el('a', { href: URL.createObjectURL(preview || original), download: `Снимок ${new Date().toLocaleString('sv').replace(/:/g, '-')}.png` });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
  }

  function open() {
    if (!d.dialog.isConnected) document.body.append(d.dialog);
    if (!d.dialog.open) d.dialog.showModal();
    if (matchMedia('(hover: hover)').matches && marks.has()) d.note.focus(); // on a phone the keyboard would cover the picture
    readProjects();
  }

  refresh();
  return { open, takeScreen, choosePicture: () => { if (!marks.has()) empty(matchMedia('(hover: hover)').matches ? 'Выберите файл, вставьте скопированную картинку или перетащите её сюда.' : 'Выберите картинку.'); open(); file.click(); },
    begun: () => marks.has() && Boolean(marks.marked() || d.note.value.trim()), taking: () => Boolean(d.taking),
    remind: () => say(`Это неотправленный снимок, начатый в ${new Date(marks.about().taken).toLocaleTimeString('ru', { hour: '2-digit', minute: '2-digit' })}. Снять заново — «Этот экран».`) };
}

/** ``start``: 'studio' takes the screen at once, 'picture' asks for a file. What was begun and not sent comes back first. */
export async function openShot(start = 'studio') {
  win = win || build();
  if (win.taking()) return; // it is being taken already
  if (win.begun()) { win.open(); win.remind(); return; }
  if (start === 'picture') win.choosePicture();
  else await win.takeScreen();
}

// The picture and its marks live in this page only.
window.addEventListener('beforeunload', e => { if (win && win.begun()) e.preventDefault(); });
