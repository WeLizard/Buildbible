import { el as controls } from '../dom.mjs';
// «Лицо»: everything a face is made of, in one card. A voice or a text gives the lips, a camera or a video the whole face;
// over them lie feelings and corrections by hand — by sounds (visemes), by muscles (Action Units) or shape by shape; under
// them are the shapes that set themselves and the folds of the skin.
import { clipMark } from './orders.mjs';
import { correct, evalCurve } from './doc.mjs';
import { mountFacecam } from './facecam.mjs';
import { faceCards } from './facecards.mjs';
import { PRESET_FILE, feelsOf, goodPreset, layFeel, newFeel, presetOf, speaksIn } from './facefeel.mjs';
import { ARKIT, FEELINGS, UNITS, VISEMES, codeOf, common, fromCode, shapeKey, spoken, unitsAt, visemesIn } from './facelang.mjs';
import { byVoice, faceTitle, joined, shapeTitle } from './faces.mjs';
import { foldFiles } from './foldout.mjs';
import { ZONES } from './wrinkles.mjs';

const VOICE = 'face-voice', FILM = 'face-track', POLL = 1500, SEEN = 'bb-bench:faces', THUMB = 144, MEDIA = /\.(mp4|mov|webm|mkv|avi|m4v)$/i;
const TABS = [['voice', 'Речь'], ['film', 'Съёмка'], ['feel', 'Эмоции'], ['units', 'Мышцы'], ['shapes', 'Формы'], ['skin', 'Кожа']];
const SPEECH = [['clear', 'Чётко'], ['even', 'Ровно'], ['quiet', 'Почти не раскрывая рта']];
const MOODS = [['', 'Спокойно'], ['joy', 'Радостно'], ['sadness', 'Грустно'], ['anger', 'Зло'], ['fear', 'Испуганно'], ['surprise', 'Удивлённо'], ['disgust', 'С отвращением'], ['pain', 'Больно'], ['grief', 'В горе'], ['sly', 'Дерзко'], ['breathless', 'Запыхавшись']];
const MOUTH = ARKIT.filter(n => /^(mouth|jaw|tongue)/.test(n)), comma = v => String(v).replace('.', ',');
export const faceKey = (doc, now = Date.now()) => `fc:${clipMark(doc)}:${now.toString(36)}`;

/** ctx: { env, el, press, section, fold, setChildren, toast, bench, three, fps, duration, snap, play, seek, changed, layer,
 *  readFace(src, quiet, at), stretch(seconds) → true when the movement was drawn out, setVideo(v), sound, repaint() } */
export function mountFace(ctx) {
  const { env, el, press, section, toast, bench: B, fps, duration, sound } = ctx;
  const F = { tab: 'voice', from: 'record', way: 'camera', file: null, text: '', babble: false, language: 1, pitch: 0, speech: 'clear', mood: '', mood_strength: 0.6, jobs: new Map(), timer: 0, starting: false, busy: false, trouble: '',
    mic: null, micSince: 0, strength: 1, hold: 1.5, sides: false, query: '', find: '', live: [], shown: '', cards: new WeakMap(), presets: new Map(), presetName: '', code: null };
  const cam = mountFacecam({ ...ctx, canUpper: () => byVoice(B.sources.face) && Boolean(B.doc.face), ready: async () => { await ctx.stand(); await ctx.study(); }, begin: startWith, end: () => ctx.play(false), taken });
  const has = () => Boolean(B.perf?.shapes.size), track = () => (B.doc?.face ? B.sources.face : null);

  // ---- the face as it is now, and a hand on it ----------------------------------------------------------------
  const own = name => (B.perf.shapes.has(name) ? [name] : B.perf.shapeByKey.get(shapeKey(name)) || []);
  const now = name => B.perf.shapeNow(own(name)[0]);
  /** Shapes at new strengths on this frame: a correction of the layer over everything that is under it. */
  function put(values, spread = B.spread) {
    const l = ctx.layer(), target = l.feel ? null : l;
    if (!target) { toast('Выбран слой эмоции: правки руками пишутся в обычный слой. Выберите его в «Слоях правок».', 'bad'); return; }
    for (const [name, v] of Object.entries(values)) for (const n of own(name)) {
      const is = B.perf.shapeNow(n);
      if (Math.abs(v - is) < 1e-3) continue;
      const keys = { [n]: { v: l.shapes[n] || [] } }, base = is - evalCurve(l.shapes[n], B.t, 1)[0] * l.weight;
      correct(keys, n, 'v', B.t, [(v - base) / (l.weight || 1)], spread, duration(), B.perf.cyclic);
      l.shapes[n] = keys[n].v;
    }
    B.perf.pose(B.t, B.doc, B.sources);
  }
  const slider = (get, set, { max = 1, title = '' } = {}) => {
    const node = el('input', { type: 'range', min: 0, max, step: 0.01, value: get(), 'aria-label': title, on: { input: ev => { set(Number(ev.target.value)); ctx.repaintTime(); }, change: () => ctx.changed() } });
    F.live.push({ node, get });
    return node;
  };

  /** A button that takes a file of this computer. */
  function fileButton(title, accept, take, how = {}) {
    const input = el('input', { type: 'file', accept, hidden: true, on: { change: () => { if (input.files[0]) take(input.files[0]); } } });
    return [press(title, () => input.click(), how), input];
  }

  // ---- a track comes on the face --------------------------------------------------------------------------------
  /** Where a take begins: at the start of the clip or of the chosen stretch; the clip plays under it. */
  function startWith() { const at = B.range?.[0] || 0; ctx.seek(at); if (B.sources.base) { B.loop = false; ctx.play(true); } return at; }

  async function lay(made, name, at = 0) {
    const path = await env.keepFile(new File([JSON.stringify(made)], `${env.stem(name)}.face.json`, { type: 'application/json' }), 'face');
    await put_(path, at);
  }
  async function put_(path, at = 0) {
    const doc = B.doc;
    await ctx.readFace({ root: 'companion', path }, false, at);
    if (B.doc !== doc || !B.doc.face || !B.sources.face) return;
    const need = at + B.sources.face.n / B.sources.face.fps;
    if (need > duration() + 0.05) ctx.stretch(need);
    ctx.seek(at); ctx.repaint();
  }
  /** What the camera has seen. Lips that were taken off a voice stay when only the rest was played. */
  async function taken({ track: made, film, at, upper }) {
    const lips = upper ? B.sources.face : null, start = lips ? B.doc.face.at - (B.doc.face.from || 0) : at;
    const all = lips ? joined(lips, made, at - start) : made;
    await lay(all, `${B.doc.title || 'face'}-camera`, start);
    if (film) ctx.setVideo({ root: 'companion', path: await env.keepFile(film, 'face-film'), offset: -at });
  }

  // ---- jobs: lips by a voice, a face by a video ------------------------------------------------------------------
  const seen = () => { try { return JSON.parse(localStorage.getItem(SEEN) || '[]'); } catch (e) { return []; } };
  const see = id => { F.jobs.delete(id); try { localStorage.setItem(SEEN, JSON.stringify([...seen().filter(x => x !== id), id].slice(-200))); } catch (e) { /* no storage: it is offered once more */ } };
  const mine = () => [...F.jobs.values()].filter(j => B.doc && (j.key || '').startsWith(`fc:${clipMark(B.doc)}:`)), working = j => !j.finished;

  async function order(operation, inputs, params, how = {}) {
    await ctx.stand();
    const pid = env.pid(), key = faceKey(B.doc);
    Object.assign(F, { starting: true, trouble: '' }); ctx.repaint();
    try {
      const given = {};
      for (const [k, v] of Object.entries(inputs)) given[k] = typeof v === 'string' ? v : v instanceof File ? await env.uploadRef(v, k) : await env.importFile(v.root, v.path, k);
      if (env.pid() !== pid) throw new Error('пока готовилось задание, вы открыли другой проект');
      const job = await env.jobs.start(operation, given, params, key);
      F.jobs.set(job.id, { ...job, key, ...how, begun: true });
      clearTimeout(F.timer); F.timer = setTimeout(sync, 800);
    } catch (e) { F.trouble = e.message || String(e); } finally { F.starting = false; ctx.repaint(); }
  }

  async function sync() {
    clearTimeout(F.timer);
    const pid = env.pid();
    if (!pid) return;
    let list = [];
    try { list = await env.jobs.list(60); } catch (e) { F.timer = setTimeout(sync, POLL * 3); return; }
    if (pid !== env.pid()) return;
    const done = new Set(seen());
    for (const job of list) if ([VOICE, FILM].includes(job.operation) && (job.key || '').startsWith('fc:') && !done.has(job.id)) F.jobs.set(job.id, { ...F.jobs.get(job.id), ...job });
    for (const job of mine()) if (job.begun && job.status === 'preview' && !job.trouble) await adopt(job);
    ctx.repaint();
    if ([...F.jobs.values()].some(working)) F.timer = setTimeout(sync, POLL);
  }

  async function adopt(job) {
    if (F.busy) return;
    F.busy = true;
    const doc = B.doc;
    try {
      const kept = await env.jobs.keep(job.id, 'track', `face-${env.stem(B.doc.title || 'clip')}`), { doc: { face }, sources } = B, at = face && job.join ? face.at - (face.from || 0) : B.range?.[0] || 0;
      if (B.doc !== doc) return;
      if (job.join && sources.face) {  // the lips from the voice, the rest stays from the picture
        const res = await fetch(env.fileUrl('companion', kept.file));
        await lay(joined(await res.json(), sources.face), `${B.doc.title || 'face'}-lips`, at);
      } else await put_(kept.file, at);
      see(job.id);
    } catch (e) { job.trouble = e.message || String(e); } finally { F.busy = false; }
  }

  function news() {
    return mine().map(job => {
      const name = job.operation === VOICE ? 'Губы по голосу' : 'Лицо с ролика', go = job.progress || {};
      if (working(job)) return section(`${name}: считаю`, el('progress', { max: '1', value: go.fraction || null }), el('p', { class: 'bn-muted' }, job.status === 'queued' ? 'В очереди' : go.text || go.message || 'Начинаю'), press('Остановить', () => env.jobs.cancel(job.id).then(sync, e => toast(e.message, 'bad'))));
      if (job.status === 'cancelled') { see(job.id); return null; }
      if (job.status !== 'preview' || job.trouble) return section(`${name}: не вышло`, el('p', { class: 'bn-warn' }, job.trouble || job.error || 'Задание прервалось.'), press('Убрать', () => { see(job.id); ctx.repaint(); }));
      return section(`${name}: готово`, el('div', { class: 'bn-acts' }, press('Положить на лицо', async () => { await adopt(job); ctx.repaint(); }, { cls: 'is-main', disabled: F.busy }), press('Не нужно', () => { see(job.id); ctx.repaint(); })));
    });
  }

  // ---- «Речь» --------------------------------------------------------------------------------------------------
  const lacks = operation => env.status()?.problems?.[operation] || '', voiceProblem = () => lacks(VOICE), params = () => ({ babble: F.babble, language: F.language, pitch: F.pitch, speech: F.speech, mood: F.mood, mood_strength: F.mood_strength });
  /** The voice that is on the face already, as a file. */
  const ownSound = async () => { const blob = await (await fetch(track().sound)).blob(); return new File([blob], `voice.${/mp4/.test(blob.type) ? 'm4a' : 'webm'}`, { type: blob.type }); };

  async function mic() {
    if (F.mic) { F.mic.stop(); return; }
    F.trouble = '';
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false } }), kind = ['audio/webm;codecs=opus', 'audio/mp4'].find(t => MediaRecorder.isTypeSupported(t)), parts = [], m = new MediaRecorder(stream, { mimeType: kind, audioBitsPerSecond: 96000 });
      m.ondataavailable = ev => { if (ev.data.size) parts.push(ev.data); };
      m.onstop = () => { stream.getTracks().forEach(t => t.stop()); clearInterval(F.micTimer); F.mic = null; const type = kind.split(';')[0]; F.file = new File(parts, `voice.${type.endsWith('mp4') ? 'm4a' : 'webm'}`, { type }); ctx.repaint(); };
      m.start(500); F.mic = m; F.micSince = performance.now();
      F.micTimer = setInterval(() => { if (F.micClock) F.micClock.textContent = `${((performance.now() - F.micSince) / 1000).toFixed(0)} с`; }, 250);
    } catch (e) { F.trouble = e.name === 'NotAllowedError' ? 'Браузер не дал микрофон: разрешите его для этой страницы.' : 'Микрофон не найден: подключите его или возьмите готовую запись.'; }
    ctx.repaint();
  }

  function voiceTab() {
    const why = voiceProblem(), chip = (id, title) => el('button', { type: 'button', 'aria-pressed': String(F.from === id), on: { click: () => { F.from = id; ctx.repaint(); } } }, title), set = (key, num = false) => ({ change: ev => { F[key] = num ? Number(ev.target.value) : ev.target.value; ctx.repaint(); } });
    const pick = (title, key, list) => el('label', { class: 'bn-row' }, el('span', {}, title), el('select', { on: set(key) }, list.map(([v, t]) => el('option', { value: v, selected: F[key] === v }, t))));
    const ready = F.from === 'text' ? F.text.trim() : F.file && !F.mic, made = track(), said = made?.sound;
    return [section('', el('div', { class: 'bn-switch is-small' }, chip('record', 'Запись'), chip('text', 'Текст')),
      F.from === 'text' ? el('textarea', { rows: 3, placeholder: 'Что сказать. Прочтёт голос этого компьютера.', value: F.text, 'data-focus': 'face-text', 'aria-label': 'Текст реплики', on: { input: ev => { F.text = ev.target.value; F.go.disabled = Boolean(why) || F.starting || !F.text.trim(); } } })
        : [el('div', { class: 'bn-acts' }, press(F.mic ? 'Закончить' : 'Записать голос', mic, { cls: F.mic ? 'is-main' : '' }), F.mic ? F.micClock = el('b', {}, '0 с') : fileButton('Взять файл', 'audio/*,video/*', file => { F.file = file; ctx.repaint(); })),
          F.file && !F.mic ? el('p', { class: 'bn-muted' }, `Запись: ${F.file.name}, ${comma((F.file.size / 1048576).toFixed(1))} МБ`) : F.mic ? null : el('p', { class: 'bn-muted' }, 'Звук или ролик со звуком. Язык любой.')],
      el('label', { class: 'bn-tick' }, el('input', { type: 'checkbox', checked: F.babble, on: { change: ev => { F.babble = ev.target.checked; ctx.repaint(); } } }), 'Тарабарщина: слов не разобрать'),
      F.babble ? el('label', { class: 'bn-row', title: 'Другое число — другой выдуманный язык. У одного народа держите одно' }, el('span', {}, 'Выдуманный язык №'), el('input', { type: 'number', min: 1, max: 999, value: F.language, on: { change: ev => { F.language = Math.min(999, Math.max(1, Math.round(Number(ev.target.value) || 1))); ctx.repaint(); } } })) : null,
      pick('Как говорит', 'speech', SPEECH), pick('Настроение', 'mood', MOODS),
      F.mood ? el('label', { class: 'bn-row' }, el('span', {}, 'Сила настроения'), el('input', { type: 'range', min: 0, max: 1, step: 0.05, value: F.mood_strength, on: set('mood_strength', true) })) : null,
      el('label', { class: 'bn-row' }, el('span', {}, F.pitch ? `Голос ${F.pitch > 0 ? 'выше' : 'ниже'} на ${comma(Math.abs(F.pitch))}` : 'Голос как есть'), el('input', { type: 'range', min: -8, max: 8, step: 0.5, value: F.pitch, 'aria-label': 'Высота голоса', on: set('pitch', true) })),
      why ? el('p', { class: 'bn-warn' }, why) : null, F.trouble ? el('p', { class: 'bn-warn' }, F.trouble) : null,
      F.go = press(F.starting ? 'Отправляю…' : 'Сделать губы', () => order(VOICE, F.from === 'text' ? {} : { sound: F.file }, { ...params(), text: F.from === 'text' ? F.text.trim() : '' }), { cls: 'is-main', disabled: Boolean(why) || F.starting || !ready })),
    said ? section('Голос на этом лице', el('div', { class: 'bn-acts' },
      !byVoice(made) ? press('Губы по этому голосу', async () => order(VOICE, { sound: await ownSound() }, { ...params(), babble: false, pitch: 0, mood: '', text: '' }, { join: true }), { disabled: Boolean(why) || F.starting, hint: 'Слова видны лучше, чем снимает камера. Брови, глаза и голова останутся со съёмки' }) : null,
      !F.babble ? null : press('Сделать тарабарщиной', async () => order(VOICE, { sound: await ownSound() }, { ...params(), text: '' }, { join: !byVoice(made) }), { disabled: Boolean(why) || F.starting }))) : null,
    ctx.fold('face-sounds', 'Поправить звук руками', el('p', { class: 'bn-muted' }, 'Рот на этом кадре встанет так, как на выбранном звуке.'), el('div', { class: 'bn-sounds' }, VISEMES.map(v => press(v.letters, () => viseme(v), { hint: v.says }))))];
  }

  function viseme(v) {
    const names = visemesIn(B.perf.shapes.keys()), ready = names.size && !B.perf.shapesOf('jawOpen').length;
    put(ready ? Object.fromEntries([...names].map(([id, n]) => [n, id === v.id && id !== 'sil' ? 1 : 0])) : Object.fromEntries(MOUTH.map(n => [n, v.shapes[n] || 0])), Math.min(B.spread || 0.1, 0.1));
    ctx.changed();
  }

  // ---- «Съёмка» -------------------------------------------------------------------------------------------------
  function filmTab() {
    const why = lacks(FILM), chip = (id, title) => el('button', { type: 'button', 'aria-pressed': String(F.way === id), on: { click: () => { F.way = id; if (id !== 'camera') cam.off(true); ctx.repaint(); } } }, title);
    const q = F.find.toLowerCase(), order_ = input => order(FILM, { video: input }, {}), all = env.files().videos.filter(f => MEDIA.test(f.path) && (!q || f.path.toLowerCase().includes(q))), v = B.doc.video;
    return section('', el('div', { class: 'bn-switch is-small' }, chip('camera', 'Камера'), chip('video', 'Видео')),
      F.way === 'camera' ? cam.view() : [el('p', { class: 'bn-muted' }, 'Лицо снимется с ролика. Начните ролик со спокойного лица: от него считается всё остальное.'), why ? el('p', { class: 'bn-warn' }, why) : null, F.trouble ? el('p', { class: 'bn-warn' }, F.trouble) : null,
        el('div', { class: 'bn-acts' }, fileButton('Взять ролик с компьютера', 'video/*', order_, { cls: 'is-main', disabled: Boolean(why) || F.starting }),
          v ? press('С ролика рядом', () => order_({ root: v.root, path: v.path }), { disabled: Boolean(why) || F.starting, hint: v.path.split('/').pop() }) : null),
        controls.search({ placeholder: 'Найти ролик проекта', value: F.find, 'data-focus': 'face-film', 'aria-label': 'Найти ролик проекта', on: { input: ev => { F.find = ev.target.value; ctx.repaint(); } } }),
        el('div', { class: 'bn-shapes' }, all.slice(0, 40).map(f => el('div', { class: 'bn-file' }, el('span', { class: 'bn-file-name', title: f.path }, el('span', {}, f.name)), press('Снять лицо', () => order_({ root: f.source, path: f.path }), { disabled: Boolean(why) || F.starting })))),
        all.length ? null : el('p', { class: 'bn-muted' }, env.files().searchingVideo ? 'Ищу ролики проекта…' : 'Роликов нет.')]);
  }

  // ---- «Эмоции» -------------------------------------------------------------------------------------------------
  /** The feelings on the very character, small: made once, when the card is opened. */
  function cards() {
    const { perf, file } = B, spot = perf.faceSpot();
    if (!spot || F.cards.has(perf)) return F.cards.get(perf);
    F.cards.set(perf, null);
    const at = () => perf.bones[spot.bone].localToWorld(spot.at.clone()), kept = perf.live;
    Promise.resolve(file.ready).then(() => {
      if (perf !== B.perf) { F.cards.delete(perf); return; }
      try { F.cards.set(perf, faceCards(ctx.three, { root: file.root, height: perf.height, front: perf.front, size: spot.size, at, show: s => perf.showShapes(s) }, FEELINGS, { cell: THUMB, share: 0.62, ground: '#24323b' }).toDataURL('image/webp', 0.9)); } catch (e) { console.info(`Снимки эмоций не сделаны: ${e.message || e}`); }
      perf.live = kept; perf.pose(B.t, B.doc, B.sources); ctx.repaint();
    });
    return null;
  }
  const named = name => own(name);
  async function feel(f) {
    await ctx.stand();
    const [from, to] = B.range || [B.t, Math.min(duration(), B.t + F.hold)], at = Math.min(from, Math.max(0, duration() - 0.2)), l = newFeel(f, at, Math.max(0.2, to - at), speaksIn(B.doc.face, B.sources.face, from, to));
    l.weight = F.strength;
    B.doc.layers.splice(Math.max(0, B.doc.layers.indexOf(ctx.layer())), 0, layFeel(l, duration(), named));  // under the corrections by hand
    ctx.changed(); ctx.seek(Math.min(duration(), at + Math.min(0.4, l.feel.len / 2)));
  }
  function feelTab() {
    const sheet = cards(), across = Math.ceil(Math.sqrt(FEELINGS.length + 1)), kept = env.files().assets.filter(a => PRESET_FILE.test(a.file)), laid = feelsOf(B.doc);
    kept.filter(a => !F.presets.has(a.file)).forEach(a => { F.presets.set(a.file, null); fetch(env.fileUrl('companion', a.file)).then(r => r.json()).then(p => { F.presets.set(a.file, goodPreset(p)); ctx.repaint(); }).catch(() => {}); });
    const card = (f, n) => el('button', { type: 'button', class: 'bn-feel', title: `${f.title}: ${f.code}`, on: { click: () => feel(f) } }, n === null ? el('i', { class: 'is-own' }, '★') : el('i', { style: sheet ? `background-image:url(${sheet});background-size:${across * 100}% ${Math.ceil((FEELINGS.length + 1) / across) * 100}%;background-position:${across > 1 ? (n + 1) % across / (across - 1) * 100 : 0}% ${Math.floor((n + 1) / across) / Math.max(1, Math.ceil((FEELINGS.length + 1) / across) - 1) * 100}%` : null }), el('span', {}, f.title));
    const frame = (l, title, get, set) => el('label', { class: 'bn-field' }, title, el('input', { type: 'number', min: 0, value: Math.round(get() * fps()), on: { change: ev => { set((Number(ev.target.value) || 0) / fps()); layFeel(l, duration(), named); ctx.changed(); } } }));
    return [section('', el('p', { class: 'bn-muted' }, B.range ? 'Нажмите: эмоция ляжет на выделенный отрезок.' : 'Нажмите: эмоция ляжет с этого кадра.'),
      el('label', { class: 'bn-row' }, el('span', {}, `Сила: ${Math.round(F.strength * 100)} %`), el('input', { type: 'range', min: 0.1, max: 1.5, step: 0.05, value: F.strength, on: { change: ev => { F.strength = Number(ev.target.value); ctx.repaint(); } } })),
      B.range ? null : el('label', { class: 'bn-row' }, el('span', {}, 'Держать, секунд'), el('input', { type: 'number', min: 0.2, max: 60, step: 0.1, value: F.hold, on: { change: ev => { F.hold = Math.max(0.2, Number(ev.target.value) || 1.5); } } })),
      el('div', { class: 'bn-feels' }, FEELINGS.map((f, i) => card(f, i)), [...F.presets.values()].filter(Boolean).map(p => card({ id: 'own', ...p }, null)))),
    laid.length ? section('На этом движении', laid.map(l => el('div', { class: 'bn-layer' }, el('b', { class: 'bn-layer-name' }, l.name, l.feel.words ? el('small', {}, ' рот оставлен словам') : null),
      el('label', { class: 'bn-weight' }, el('input', { type: 'range', min: 0, max: 1.5, step: 0.05, value: l.weight, 'aria-label': `Сила: ${l.name}`, on: { input: ev => { l.weight = Number(ev.target.value); ev.target.nextSibling.textContent = `${Math.round(l.weight * 100)}%`; B.perf.pose(B.t, B.doc, B.sources); }, change: () => ctx.changed() } }), el('output', {}, `${Math.round(l.weight * 100)}%`)),
      el('div', { class: 'bn-xyz' }, frame(l, 'С кадра', () => l.feel.at, v => { l.feel.at = Math.min(duration() - 0.1, Math.max(0, v)); }), frame(l, 'кадров', () => l.feel.len, v => { l.feel.len = Math.max(0.1, v); }), press('Убрать', () => { B.doc.layers = B.doc.layers.filter(x => x !== l); ctx.changed(); }))))) : null,
    section('Своё лицо в набор', el('p', { class: 'bn-muted' }, 'Лицо этого кадра останется в проекте готовой эмоцией.'), el('div', { class: 'bn-acts' }, el('input', { type: 'text', placeholder: 'Название', value: F.presetName, 'data-focus': 'face-preset', 'aria-label': 'Название эмоции', on: { input: ev => { F.presetName = ev.target.value; } } }), press('Запомнить', keepPreset)))];
  }
  async function keepPreset() {
    const title = F.presetName.trim(), p = presetOf(title, now);
    if (!title || !Object.keys(p.shapes).length) { toast(title ? 'Лицо на этом кадре спокойно: запоминать нечего.' : 'Назовите эмоцию.', 'bad'); return; }
    try { await env.saveJson(`face-${title}`, `${env.stem(title)}.expression.json`, p); F.presets.clear(); F.presetName = ''; ctx.repaint(); } catch (e) { toast(`Не сохранено: ${e.message}`, 'bad'); }
  }

  // ---- «Мышцы» --------------------------------------------------------------------------------------------------
  function setUnit(u, v, side = '') {
    const out = {};
    for (const [n, k] of Object.entries(u.shapes)) if (!side || n.endsWith(side)) out[n] = k * v;
    put(out);
  }
  function unitsTab() {
    const groups = [...new Set(UNITS.map(u => u.group))], can = u => Object.keys(u.shapes).some(n => own(n).length), at = u => unitsAt(now).get(u.au) || { v: Math.max(0, Math.min(...Object.entries(u.shapes).map(([n, k]) => now(n) / k))), left: 0, right: 0 };
    const code = el('input', { type: 'text', class: 'bn-code', value: F.code ?? codeOf(now), spellcheck: 'false', 'data-focus': 'face-code', 'aria-label': 'Код лица', on: { input: ev => { F.code = ev.target.value; }, blur: () => { F.code = null; }, change: ev => { F.code = null; try { const want = fromCode(ev.target.value); put(Object.fromEntries(ARKIT.filter(n => own(n).length).map(n => [n, want[n] || 0]))); ctx.changed(); } catch (e) { toast(`${e.message}. Пример: 1C+4B+L12D`, 'bad'); } } } });
    F.live.push({ node: code, get: () => codeOf(now) });
    return [section('', el('label', { class: 'bn-stack', title: 'Номера мышц и сила буквой, от A до E. L и R — только левая или правая сторона' }, 'Код лица (FACS)', code), el('p', { class: 'bn-muted' }, 'Код можно вписать: 6D+12E — радость.'),
      el('label', { class: 'bn-tick' }, el('input', { type: 'checkbox', checked: F.sides, on: { change: ev => { F.sides = ev.target.checked; ctx.repaint(); } } }), 'Стороны лица отдельно')),
    ...groups.map(g => section(g, el('div', { class: 'bn-shapes is-all' }, UNITS.filter(u => u.group === g && can(u)).map(u => el('label', { class: F.sides && u.sides ? 'is-two' : '' }, el('span', { title: `${u.title}${u.near ? '. Своей формы у лица нет, взята ближайшая' : ''}` }, el('small', {}, String(u.au)), ` ${u.title}`),
      F.sides && u.sides ? [slider(() => at(u).left, v => setUnit(u, v, 'Left'), { title: `${u.title}, лево` }), slider(() => at(u).right, v => setUnit(u, v, 'Right'), { title: `${u.title}, право` })] : slider(() => at(u).v, v => setUnit(u, v), { title: u.title }))))))];
  }

  // ---- «Формы» --------------------------------------------------------------------------------------------------
  function shapesTab() {
    const q = F.query.toLowerCase(), all = [...B.perf.shapes.keys()].filter(n => !B.perf.between.has(n)), names = all.filter(n => !q || n.toLowerCase().includes(q) || shapeTitle(n).toLowerCase().includes(q)), says = spoken(all);
    return section(`Форм: ${all.length}`, el('p', { class: 'bn-muted' }, says.arkit ? `Из общих 52 (ARKit) есть ${says.arkit}${says.missing.length && says.missing.length <= 6 ? `, нет: ${says.missing.map(shapeTitle).join(', ').toLowerCase()}` : ''}.${says.visemes.size ? ` Виземы: ${says.visemes.size}.` : ''}` : says.visemes.size ? `Лицо говорит виземами: ${says.visemes.size}.` : 'Имена форм незнакомые: дорожки на них не лягут, двигать можно руками.'),
      controls.search({ placeholder: 'Найти форму', value: F.query, 'data-focus': 'face-shape', 'aria-label': 'Найти форму', on: { input: ev => { F.query = ev.target.value; ctx.repaint(); } } }),
      el('div', { class: 'bn-shapes is-all' }, names.slice(0, 160).map(n => el('label', {}, el('span', { title: n }, shapeTitle(n)), slider(() => now(n), v => put({ [n]: v }), { title: shapeTitle(n) })))));
  }

  // ---- «Кожа» ---------------------------------------------------------------------------------------------------
  function skinTab() {
    const { fixes } = B.perf, meter = get => { const node = el('meter', { min: 0, max: 1, value: get() }); F.live.push({ node, get }); return node; }, on = B.doc.wrinkles || 0, w = B.perf.wrinkles;
    return [section('Морщины', el('p', { class: 'bn-muted' }, 'Складки кожи на лбу, у глаз, у рта появляются вместе с мимикой. Нарисованы под это лицо, каждая сторона отдельно.'),
      el('label', { class: 'bn-row' }, el('span', {}, on ? `Сила: ${Math.round(on * 100)} %` : 'Выключены'), el('input', { type: 'range', min: 0, max: 1.5, step: 0.05, value: on, 'aria-label': 'Сила морщин', on: { input: ev => { B.doc.wrinkles = Number(ev.target.value); B.perf.pose(B.t, B.doc, B.sources); }, change: () => ctx.changed() } })),
      on && w && !w.ok ? el('p', { class: 'bn-warn' }, 'На этом лице их не нарисовать: формы не показывают, где у него брови, глаза и рот, или у кожи нет развёртки.') : null,
      on && w?.ok ? [el('div', { class: 'bn-shapes is-all' }, ZONES.map((z, i) => el('label', {}, el('span', {}, z.title), meter(() => Math.max(...(w.now?.[i] || [0])))))), press('Карты морщин для игры', () => foldFiles(B.perf, B.file.name, env.stem(B.file.name)).then(give, e => toast(`Карты не собраны: ${e.message || e}`, 'bad')), { hint: 'Рельеф, маски, правила и готовый материал для Unity' })] : null),
    section(`Встают сами: ${fixes.list.length}`, el('p', { class: 'bn-muted' }, fixes.list.length ? 'Поправки, которые включаются от других форм и от поворота суставов. В клип они уходят вместе с движением.' : 'У этой модели нет поправок, которые включаются сами.'),
      fixes.list.length ? el('div', { class: 'bn-shapes' }, fixes.list.map(r => el('label', { title: r.name }, el('span', {}, r.title === 'по правилу модели' ? r.name : r.title), meter(() => now(r.name))))) : null,
      fixes.unknown.length ? el('p', { class: 'bn-muted', title: fixes.unknown.join(', ') }, `Похожи на поправки, но правило не понятно: ${fixes.unknown.length}. Положите рядом с моделью файл правил, и они заработают.`) : null)];
  }
  function give(files) { files.forEach((f, i) => setTimeout(() => { const url = URL.createObjectURL(f), a = el('a', { href: url, download: f.name }); a.click(); setTimeout(() => URL.revokeObjectURL(url), 5000); }, i * 250)); }

  // ---- the card --------------------------------------------------------------------------------------------------
  function trackBox() {
    const made = track();
    if (!made) return null;
    const { face } = B.doc, long = face.at + (made.n / made.fps) - (face.from || 0), cut = long > face.at + face.len + 0.1 && long > duration() + 0.05;
    return section('', el('div', { class: 'bn-acts' }, el('b', { class: 'bn-face-name', title: face.src.path }, faceTitle(face)), made.sound ? press(sound.muted ? 'Звук выключен' : 'Звук', () => { sound.mute(!sound.muted); ctx.repaint(); }, { active: !sound.muted }) : null,
      press('Отключить', () => { B.doc.face = null; B.doc.long = 0; ctx.changed(); ctx.views(); ctx.repaint(); })),
    made.head?.some(v => Math.abs(v) > 1) ? el('label', { class: 'bn-row', title: 'Голова и шея повернутся так, как у того, кто снят' }, el('span', {}, `Поворот головы: ${Math.round((face.head || 0) * 100)} %`), el('input', { type: 'range', min: 0, max: 1.5, step: 0.05, value: face.head || 0, on: { input: ev => { face.head = Number(ev.target.value); B.perf.pose(B.t, B.doc, B.sources); }, change: () => ctx.changed() } })) : null,
    cut ? el('div', {}, el('p', { class: 'bn-muted' }, `Лицо длится ${comma(long.toFixed(1))} с, движение ${comma(duration().toFixed(1))} с.`), press('Продлить движение', () => { ctx.stretch(long, true); ctx.repaint(); }, { hint: 'Повторяющееся пойдёт по кругу, остальное замрёт в последней позе' })) : null);
  }

  return {
    sync, cam,
    open(tab = '') { if (tab) F.tab = tab; },
    view() {
      F.live = [];
      if (!B.perf) return el('p', { class: 'bn-muted bn-pad' }, 'Сначала откройте движение или персонажа.');
      if (!has()) return el('p', { class: 'bn-muted bn-pad' }, 'У этого персонажа нет форм лица (shape keys): оживлять нечего. Их делают в Blender, например аддоном Faceit.');
      if (F.tab !== 'film' && cam.on()) cam.off(true);
      const body = { voice: voiceTab, film: filmTab, feel: feelTab, units: unitsTab, shapes: shapesTab, skin: skinTab }[F.tab];
      return el('div', { class: 'bn-face-card bn-forms' }, el('div', { class: 'bn-chips bn-face-tabs', role: 'group', 'aria-label': 'Что делать с лицом' }, TABS.map(([id, title]) => el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(F.tab === id), on: { click: () => { F.tab = id; F.trouble = ''; ctx.repaint(); } } }, title))),
        trackBox(), news(), body());
    },
    /** Sliders and meters go with the face while a person looks at another frame. */
    tick() {
      const mark = `${B.t.toFixed(3)}|${B.perf?.live ? performance.now() >> 7 : 0}`;
      if (F.shown === mark) return;
      F.shown = mark;
      for (const { node, get } of F.live) if (document.activeElement !== node && node.isConnected) node.value = get();
    },
    leave() { cam.off(true); if (F.mic) F.mic.stop(); },
    forget() { cam.off(true); clearTimeout(F.timer); F.jobs.clear(); F.presets.clear(); sound.forget(); },
  };
}
