// «Записать себя»: a person plays the movement before the camera of this computer. The recording becomes the video of the
// movement — the same as an ordered one: it is judged, and the capture takes the body off it.
import { drawBones, lacking, openBody } from './draft.mjs';
import { openWindow } from './windows.mjs';

const LONGEST = 30, WAIT = [3, 5, 10];
const TYPES = ['video/mp4;codecs=avc1.640028', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm'];
const REFUSED = { NotAllowedError: 'Браузер не дал камеру: разрешите её для этой страницы.', NotFoundError: 'Камера не найдена: подключите её и откройте это окно снова.', NotReadableError: 'Камерой занята другая программа. Закройте её и откройте это окно снова.' };

export const recordType = (can = t => Boolean(globalThis.MediaRecorder?.isTypeSupported(t))) => TYPES.find(can) || '';

/** Did the reader see the recording from end to end? Only then may it be said that the body was in the picture. */
export const watchedWhole = (watched, lasted) => lasted > 0 && watched >= 0.9 * lasted - 0.2;

/** ctx: { el, press, setChildren, host, take(code, file), quiet() — the reader of bodies is needed here } */
export function mountRecord(ctx) {
  const { el, press } = ctx;

  function open(code, title = '') {
    const S = { watched: 0, whole: false, gone: 0, lack: [], lost: new Map(), stream: null, problem: '', state: 'wait', left: 0, wait: 5, since: 0, parts: [], file: null, url: '', recorder: null, timer: 0, device: '', cameras: [], era: 0 };
    const live = el('video', { muted: true, playsinline: true, autoplay: true, class: 'bn-rec-live' }), seen = el('video', { controls: true, playsinline: true, loop: true, class: 'bn-rec-live', hidden: true });
    live.muted = true;
    const count = el('b', { class: 'bn-rec-count', hidden: true }), clock = el('span', { class: 'bn-rec-clock', hidden: true });
    const bones = el('canvas', { class: 'bn-rec-bones', 'aria-hidden': 'true' }), told = el('p', { class: 'bn-rec-told', 'aria-live': 'polite', hidden: true });
    const picture = el('div', { class: 'bn-rec-picture' }, live, bones, seen, count, clock, told), says = el('div', { class: 'bn-rec-side' });
    const win = openWindow(ctx, { title: title ? `Записать себя: ${title}` : 'Записать себя', cls: 'is-record', onClose: () => { S.era += 1; stopAll(); if (S.url) URL.revokeObjectURL(S.url); } });
    win.draw(el('div', { class: 'bn-rec' }, picture, says));
    ctx.quiet?.();

    function stopAll() {
      clearInterval(S.timer);
      if (S.recorder?.state === 'recording') { S.recorder.onstop = null; S.recorder.stop(); }
      S.stream?.getTracks().forEach(t => t.stop());
      S.stream = null;
    }
    async function camera() {
      const era = S.era += 1;
      S.stream?.getTracks().forEach(t => t.stop());
      S.problem = '';
      try {
        if (!navigator.mediaDevices?.getUserMedia || !recordType()) throw Object.assign(new Error(), { name: 'Old' });
        const stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 }, ...(S.device ? { deviceId: { exact: S.device } } : {}) } });
        if (era !== S.era) { stream.getTracks().forEach(t => t.stop()); return; }  // the window was closed meanwhile
        S.stream = stream; live.srcObject = stream;
        look(era);
        S.cameras = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
      } catch (e) { S.problem = REFUSED[e.name] || 'Здесь камеру открыть нельзя: снимите ролик телефоном и положите его как свой.'; }
      if (era === S.era) paint();
    }
    /** The bones over the picture and what of the body it lacks. A camera is recorded without it too. */
    async function look(era) {
      let body;
      try { body = await openBody(); } catch (e) { return; }
      let at = -1;
      const step = () => {
        if (era !== S.era || !S.stream) return;
        if (live.readyState >= 2 && !live.hidden && live.currentTime !== at) {
          const now = performance.now();
          let found;
          try { found = body.look(live, now); } catch (e) { bones.hidden = told.hidden = true; return; }  // the reader broke: the rest is not watched
          const lack = lacking(found);
          if (bones.width !== live.videoWidth || bones.height !== live.videoHeight) { bones.width = live.videoWidth; bones.height = live.videoHeight; }
          drawBones(bones.getContext('2d'), found);
          if (S.state === 'record') {
            const gap = live.currentTime - at, s = at < 0 || gap > 0.5 ? 0 : gap;  // a longer one: the page was hidden
            S.watched += s;
            for (const l of lack) S.lost.set(l, (S.lost.get(l) || 0) + s);
          }
          at = live.currentTime;
          // a word that blinks is not read: it is changed when it has held for a moment
          if (lack.join() === S.lack.join()) S.gone = now; else if (now - S.gone > 500) { S.lack = lack; told.textContent = lack[0] || ''; told.hidden = !lack.length; }
        }
        if (live.requestVideoFrameCallback) live.requestVideoFrameCallback(step); else requestAnimationFrame(step);
      };
      step();
    }
    function begin() {
      S.state = 'count'; S.left = S.wait; paint();
      S.timer = setInterval(() => { S.left -= 1; if (S.left > 0) { paint(); return; } clearInterval(S.timer); record(); }, 1000);
    }
    function record() {
      const type = recordType();
      S.parts = []; S.recorder = new MediaRecorder(S.stream, { mimeType: type, videoBitsPerSecond: 8e6 });
      S.recorder.ondataavailable = ev => { if (ev.data.size) S.parts.push(ev.data); };
      S.recorder.onstop = () => {
        clearInterval(S.timer);
        const kind = type.split(';')[0], blob = new Blob(S.parts, { type: kind });
        S.whole = watchedWhole(S.watched, (performance.now() - S.since) / 1000);
        S.file = new File([blob], `camera.${kind.endsWith('mp4') ? 'mp4' : 'webm'}`, { type: kind });
        if (S.url) URL.revokeObjectURL(S.url);
        S.url = URL.createObjectURL(blob); seen.src = S.url; S.state = 'done'; paint(); seen.play().catch(() => {});
      };
      S.lost.clear(); S.watched = 0; S.whole = false; S.recorder.start(500); S.since = performance.now(); S.state = 'record'; paint();
      S.timer = setInterval(() => { if ((performance.now() - S.since) / 1000 >= LONGEST) S.recorder.stop(); else tick(); }, 200);
    }
    const tick = () => { clock.textContent = `${((performance.now() - S.since) / 1000).toFixed(1).replace('.', ',')} с`; };
    function paint() {
      const done = S.state === 'done', counting = S.state === 'count', rec = S.state === 'record';
      live.hidden = bones.hidden = done; seen.hidden = !done; if (done) told.hidden = true; const lost = [...S.lost].filter(([, s]) => s > 0.3); count.hidden = !counting; count.textContent = String(S.left); clock.hidden = !rec;
      picture.classList.toggle('is-on', rec);
      if (!done) seen.pause();
      ctx.setChildren(says, S.problem ? [el('p', { class: 'bn-warn' }, S.problem), press('Попробовать снова', camera)] : done ? [
        lost.length ? el('p', { class: 'bn-warn' }, `Лучше записать заново. ${lost.map(([l, s]) => `${l.replace(/[:.].*$/, '')}: ${s.toFixed(1).replace('.', ',')} с`).join('; ')}.`) : el('p', {}, S.whole ? 'Посмотрите запись. Всё тело было в кадре.' : 'Посмотрите запись. Видно ли всё тело, не обрезаны ли руки и стопы?'),
        el('div', { class: 'bn-acts' }, press('Взять запись', () => { const { file } = S; win.close(); ctx.take(code, file); }, { cls: 'is-main' }), press('Записать заново', () => { S.state = 'wait'; paint(); }))] : [
        el('ul', { class: 'bn-rec-tips' }, ['Встаньте так, чтобы было видно всё тело, от макушки до стоп.', 'Камера стоит неподвижно, свет ровный, фон однотонный.', 'Начните с прямой стойки, руки чуть в стороны.', `До ${LONGEST} секунд; одно движение за раз.`].map(t => el('li', {}, t))),
        S.cameras.length > 1 && !rec && !counting ? el('label', { class: 'bn-stack' }, 'Камера', el('select', { on: { change: ev => { S.device = ev.target.value; camera(); } } }, S.cameras.map((c, i) => el('option', { value: c.deviceId, selected: c.deviceId === S.device }, c.label || `Камера ${i + 1}`)))) : null,
        rec || counting ? null : el('div', { class: 'bn-chips', role: 'group', 'aria-label': 'Сколько ждать перед записью' }, el('span', { class: 'bn-muted' }, 'Отойти за'), WAIT.map(n => el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(S.wait === n), on: { click: () => { S.wait = n; paint(); } } }, `${n} с`))),
        rec ? press('Закончить запись', () => S.recorder.stop(), { cls: 'is-main' }) : counting ? press('Отменить', () => { clearInterval(S.timer); S.state = 'wait'; paint(); }) : press('Начать запись', begin, { cls: 'is-main', disabled: !S.stream })]);
    }
    paint();
    camera();
  }

  return { open };
}
