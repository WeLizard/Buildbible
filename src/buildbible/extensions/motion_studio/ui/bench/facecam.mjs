// The camera over the character: a person plays, the character does the same at once, and what was played becomes a face
// track. The picture stays in this page; only the measures of the face go to the server, and the video itself only when
// it is asked to be kept. The camera is on when its button was pressed and off as soon as the card is left.
import { OF_LIPS } from './faces.mjs';
import { Calmer, asTrack, calmOf, evenly, mirrored, openReader, readAt, readFace, stands } from './facelive.mjs';

const CALM = 0.9, PATIENCE = 8, FPS = 30, LONGEST = 180;
const REFUSED = { NotAllowedError: 'Браузер не дал камеру: разрешите её для этой страницы.', NotFoundError: 'Камера не найдена: подключите её и включите снова.', NotReadableError: 'Камерой занята другая программа. Закройте её и включите снова.' };
const type = list => list.find(t => globalThis.MediaRecorder?.isTypeSupported(t)) || '';
const dataUrl = blob => new Promise((done, fail) => { const r = new FileReader(); r.onload = () => done(r.result); r.onerror = () => fail(r.error); r.readAsDataURL(blob); });

/** ctx: { env, el, press, bench, repaint(), ready() — a promise of a figure that can be played on, begin(), end(), taken({ track, film, at }), canUpper() } */
export function mountFacecam(ctx) {
  const { env, el, press, bench: B } = ctx;
  const C = { state: 'off', stream: null, trouble: '', era: 0, reader: null, calm: null, first: [], channels: null, seen: false, mirror: true, sound: true, film: false, upper: false, device: '', cameras: [], rows: [], since: 0, left: 0, timer: 0, recorders: [], perf: null, quiet: null, head: null };
  const live = el('video', { muted: true, playsinline: true, autoplay: true, class: 'bn-cam-picture' }), says = el('p', { class: 'bn-cam-says', 'aria-live': 'polite' }), clock = el('b', { class: 'bn-cam-count', hidden: true });
  live.muted = true;
  const on = () => C.state !== 'off', holds = () => ['count', 'record'].includes(C.state);

  function off(quiet = false) {
    C.era += 1;
    clearInterval(C.timer);
    C.recorders.forEach(r => { r.machine.onstop = null; if (r.machine.state !== 'inactive') r.machine.stop(); });
    C.stream?.getTracks().forEach(t => t.stop());
    live.srcObject = null;
    if (C.perf) C.perf.live = null;
    const was = C.state;
    Object.assign(C, { state: 'off', stream: null, calm: null, first: [], asked: 0, rows: [], recorders: [], perf: null, seen: false });
    if (was === 'record') ctx.end();
    if (!quiet && was !== 'off') ctx.repaint();
  }

  async function turnOn() {
    off(true);
    const era = C.era, mine = () => era === C.era;
    Object.assign(C, { state: 'opening', trouble: '' }); ctx.repaint();
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw Object.assign(new Error(), { name: 'Old' });
      const ask = audio => navigator.mediaDevices.getUserMedia({ audio, video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 }, ...(C.device ? { deviceId: { exact: C.device } } : {}) } });
      // no microphone is no reason to go without the face
      const stream = await ask(C.sound ? { echoCancellation: false, noiseSuppression: false } : false).catch(e => { if (!C.sound || e.name === 'NotAllowedError') throw e; return ask(false); });
      if (!mine()) { stream.getTracks().forEach(t => t.stop()); return; }
      C.stream = stream; live.srcObject = stream;
      C.cameras = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
      ctx.repaint();
      const reader = await openReader();
      await ctx.ready?.();
      if (!mine()) return;
      Object.assign(C, { reader, state: 'live', perf: B.perf, quiet: new Calmer(), head: new Calmer(1, 0.02, 10) });
      ctx.repaint();
      watch(era);
    } catch (e) {
      if (!mine()) return;
      off(true);
      C.trouble = REFUSED[e.name] || (e.name === 'Old' ? 'Здесь камеру открыть нельзя: снимите лицо телефоном и положите ролик во вкладке «Видео».' : `Лицо с камеры не читается: ${e.message || e}`);
      ctx.repaint();
    }
  }

  /** Every picture of the camera, when it comes. */
  function watch(era) {
    const next = (now, meta) => {
      if (era !== C.era) return;
      try { step((meta?.captureTime ?? now) / 1000); } catch (e) { off(true); C.trouble = `Лицо с камеры не читается: ${e.message || e}`; ctx.repaint(); return; }
      if (live.requestVideoFrameCallback) live.requestVideoFrameCallback(next); else requestAnimationFrame(next);
    };
    next(performance.now());
  }

  function step(t) {
    if (live.paused && live.srcObject) live.play().catch(() => {});  // a picture taken out of the page and put back stands still
    if (live.readyState < 2) return;
    const look = C.reader.look(live, performance.now()), was = C.seen, calm = Boolean(C.calm);
    C.seen = Boolean(look);
    if (look) {
      C.channels = look.channels;
      if (!C.calm) {
        // the last second of a face that stands still; one that never does is taken as it is
        C.first.push({ t, ...look.row }); C.asked ||= t;
        const last = C.first.filter(r => r.t > t - CALM);
        if (last.length < C.first.length && (stands(last) || t - C.asked > PATIENCE)) C.calm = calmOf(last);
        C.first = C.first.filter(r => r.t > t - 2 * CALM);
      } else show(readFace(look.row, C.calm, C.channels), t);
    }
    if (C.state === 'record') { C.rows.push({ t: t - C.since, ...(look ? look.row : { ok: 0 }) }); const s = t - C.since; clock.textContent = `${Math.max(0, s).toFixed(1).replace('.', ',')} с`; if (s > LONGEST) stop(); }
    if (was !== C.seen || calm !== Boolean(C.calm)) say();
    if (calm !== Boolean(C.calm)) ctx.repaint();
  }

  /** The character does it. The quiet of the numbers costs a moment, so it is small. */
  function show(face, t) {
    if (B.perf !== C.perf) { off(); return; }
    const f = C.mirror ? mirrored(face) : face, names = Object.keys(f.at), all = C.quiet.next([...names.map(n => f.at[n]), ...f.moves.data], t), at = Object.fromEntries(names.map((n, i) => [n, all[i]]));
    C.perf.live = { track: asTrack({ at, moves: { ...f.moves, data: all.slice(names.length) } }), head: C.head.next(f.head, t), only: C.upper && ctx.canUpper() ? c => !OF_LIPS.test(c) : null };
  }

  const say = () => { says.textContent = C.state === 'opening' ? 'Включаю камеру и чтение лица…' : !on() ? '' : !C.seen ? 'Лица не видно: сядьте напротив, свет спереди.' : !C.calm ? 'Смотрите прямо и секунду не двигайтесь: снимаю спокойное лицо…' : C.state === 'record' ? 'Пишу.' : 'Лицо персонажа повторяет за вами.'; };

  function recalm() { C.calm = null; C.first = []; C.asked = 0; C.quiet = new Calmer(); C.head = new Calmer(1, 0.02, 10); if (C.perf) C.perf.live = null; say(); ctx.repaint(); }

  function begin() {
    C.state = 'count'; C.left = 3; clock.hidden = false; clock.textContent = '3'; ctx.repaint();
    C.timer = setInterval(() => { C.left -= 1; clock.textContent = String(C.left); if (C.left > 0) return; clearInterval(C.timer); record(); }, 1000);
  }

  function machine(tracks, kinds, bits) {
    const mimeType = tracks.length ? type(kinds) : '';
    if (!mimeType) return null;
    const m = new MediaRecorder(new MediaStream(tracks), { mimeType, ...bits }), parts = [];
    m.ondataavailable = ev => { if (ev.data.size) parts.push(ev.data); };
    return { machine: m, begun: 0, done: () => new Promise(ok => { m.onstop = () => ok(new Blob(parts, { type: mimeType.split(';')[0] })); if (m.state === 'inactive') ok(null); else m.stop(); }) };
  }

  function record() {
    const voice = C.sound ? machine(C.stream.getAudioTracks(), ['audio/webm;codecs=opus', 'audio/mp4'], { audioBitsPerSecond: 64000 }) : null;
    const film = C.film ? machine(C.stream.getTracks(), ['video/mp4;codecs=avc1.640028,mp4a.40.2', 'video/mp4', 'video/webm;codecs=vp9,opus', 'video/webm'], { videoBitsPerSecond: 3e6 }) : null;
    C.recorders = [voice, film].filter(Boolean);
    C.recorders.forEach(r => { r.machine.onstart = () => { r.begun = performance.now() / 1000; }; r.machine.start(500); });
    Object.assign(C, { state: 'record', rows: [], since: performance.now() / 1000, voice, video: film, at: ctx.begin() });
    say(); ctx.repaint();
  }

  async function stop() {
    if (C.state !== 'record') return;
    const { era, rows, calm, channels, mirror, voice, video, since, at } = C, mine = () => era === C.era, length = performance.now() / 1000 - since;
    C.state = 'making'; clock.hidden = true; ctx.end(); say(); ctx.repaint();
    try {
      const [sound, film] = await Promise.all([voice?.done(), video?.done()]);
      C.recorders = [];
      if (rows.filter(r => r.ok).length < 5) throw new Error('на записи не видно лица');
      const frames = evenly(rows, FPS, length), one = { ok: 1, ...calm };
      const { track } = await env.studio('face_take', { fps: FPS, read: readAt(rows, FPS, frames.length), channels, mirror, calm: [one, one, one], frames });
      if (sound?.size > 400) Object.assign(track, { sound: await dataUrl(sound) });
      if (!film?.size) delete track.at;  // no picture is kept, so there is nothing to show the face in
      await ctx.taken({ track, film: film?.size ? new File([film], `face.${film.type.endsWith('mp4') ? 'mp4' : 'webm'}`, { type: film.type }) : null, at, upper: C.upper && ctx.canUpper() });
      if (mine()) off(true);
    } catch (e) { if (mine()) { C.state = 'live'; C.trouble = `Запись не собрана: ${e.message || e}`; } }
    ctx.repaint();
  }

  const tick = (title, get, set, hint = '') => el('label', { class: 'bn-tick', title: hint || null }, el('input', { type: 'checkbox', checked: get(), disabled: holds(), on: { change: ev => { set(ev.target.checked); ctx.repaint(); } } }), title);
  return {
    on, off, turnOn, stop,
    /** What stands in the card. */
    view() {
      say();
      live.classList.toggle('is-mirror', C.mirror);
      if (!on()) return [C.trouble ? el('p', { class: 'bn-warn' }, C.trouble) : null, el('p', { class: 'bn-muted' }, 'Персонаж сразу повторяет ваше лицо и поворот головы. Картинка с камеры не покидает этот компьютер.'),
        el('div', { class: 'bn-acts' }, press('Включить камеру', turnOn, { cls: 'is-main', icon: 'camera' }))];
      return [el('div', { class: `bn-cam is-${C.state}` }, live, clock), says, C.trouble ? el('p', { class: 'bn-warn' }, C.trouble) : null,
        C.state === 'making' ? el('p', { class: 'bn-muted' }, 'Собираю дорожку…') : null,
        el('div', { class: 'bn-acts' }, C.state === 'record' ? press('Закончить запись', stop, { cls: 'is-main' }) : C.state === 'count' ? press('Отменить', () => { clearInterval(C.timer); C.state = 'live'; clock.hidden = true; ctx.repaint(); }) : press('Записать', begin, { cls: 'is-main', disabled: C.state !== 'live' || !C.calm }),
          C.state === 'live' ? press('Спокойное лицо заново', recalm, { hint: 'Отсюда считается всё, что делает лицо: посмотрите прямо в камеру и расслабьте его' }) : null, holds() ? null : press('Выключить', () => off())),
        holds() ? null : el('div', { class: 'bn-ticks' }, tick('Как в зеркале', () => C.mirror, v => { C.mirror = v; }, 'Ваша левая сторона — левая на экране'), tick('Писать голос', () => C.sound, v => { C.sound = v; turnOn(); }),
          tick('Сохранить и ролик', () => C.film, v => { C.film = v; }, 'Ролик ляжет в рабочие файлы проекта: лицо можно будет сверить кадр в кадр'),
          ctx.canUpper() ? tick('Только брови, глаза и голова', () => C.upper, v => { C.upper = v; }, 'Губы останутся от голоса, который уже на лице') : null),
        C.cameras.length > 1 && !holds() ? el('select', { 'aria-label': 'Камера', on: { change: ev => { C.device = ev.target.value; turnOn(); } } }, C.cameras.map((c, i) => el('option', { value: c.deviceId, selected: C.stream?.getVideoTracks()[0]?.getSettings().deviceId === c.deviceId }, c.label || `Камера ${i + 1}`))) : null];
    },
  };
}
