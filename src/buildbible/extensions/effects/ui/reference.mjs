// The reference follows the scene clock. It owns only its local video and never takes over the effect canvas.
import { button, el } from '/static/kit/kit.mjs';

const clamp = (value, min, max) => Math.max(min, Math.min(value, max));
const labelTime = value => value.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 3 });

/** The effect's seek rounds to milliseconds. Count from the frame grid, even after repeated steps. */
export function frameTime(time, fps, direction, duration) {
  const frame = time * fps, nearest = Math.round(frame);
  const onFrame = Math.abs(time - nearest / fps) <= 0.00051;
  const next = onFrame ? nearest + direction : direction < 0 ? Math.floor(frame) : Math.ceil(frame);
  return clamp(next / fps, 0, duration);
}

/** Play at the scene's rate, seek on scrubs and wraps, and correct the drift of the two clocks. */
export function referenceClock(video) {
  let previous = null, pending = null, byFrames = false;

  function pause() {
    pending = null;
    if (!video.paused) video.pause();
  }

  return function sync({ time, offset, speed, playing, visible, fps }) {
    const { duration } = video;
    if (!visible || video.readyState < 1 || !Number.isFinite(duration) || video.error) {
      pause();
      previous = null;
      byFrames = false;
      return;
    }
    const target = clamp(offset + time, 0, duration);
    const running = playing && target < duration;
    const wrapped = previous !== null && time < previous.time;
    const changed = previous === null || previous.offset !== offset;
    const continuous = running && speed >= 0.25 && !byFrames;
    const correction = continuous && !video.paused ? 0.08 : running ? (continuous ? 0.002 : 1 / fps) : 0.001;
    const error = Math.abs(video.currentTime - target);

    if (!continuous) pause();
    if (error > 0.001 && (changed || wrapped || (error > correction && (!video.seeking || !running)))) {
      video.currentTime = target;
    }
    if (continuous) {
      if (video.playbackRate !== speed) video.playbackRate = speed;
      if (video.paused && !pending) {
        const play = video.play();
        pending = play;
        play.then(() => {
          if (pending === play) pending = null;
        }, () => {
          if (pending !== play) return;
          pending = null;
          byFrames = true;
        });
      }
    }
    if (!playing) byFrames = false;
    previous = { time, offset };
  };
}

export function reference(app, stage) {
  const scene = stage.parentElement;
  let active = false, disposed = false, media = null, offset = 0, fps = 30;
  const file = el.file({ accept: 'video/*,.mp4,.webm,.mov,.m4v,.ogv', hidden: true });
  const pick = button('Открыть видео', { class: 'is-small', on: () => file.click() });
  const clear = button('Убрать', { class: 'is-small', hidden: true, 'aria-label': 'Убрать видео', on: () => {
    release();
    paint();
    pick.focus();
  } });
  const name = el('span', { class: 'ef-reference-name' });
  const notice = el.note({ class: 'ef-reference-status', role: 'status' });
  const screen = el('div', { class: 'ef-reference-screen' }, notice);
  const step = (direction, words, sign) => button('', { class: 'is-small is-sign', 'aria-label': words, title: words,
    on: () => seek(frameTime(app.time, fps, direction, duration())) }, sign);
  const back = step(-1, 'На кадр назад', 'earlier'), ahead = step(1, 'На кадр вперёд', 'later');
  const position = el.range({ min: 0, max: 1, step: 0.001, 'aria-label': 'Время сравнения, с' });
  const clock = el('span', { class: 'ef-reference-clock' });
  const start = el.textBox({ type: 'number', min: 0, step: 'any', value: offset });
  const rate = el.textBox({ type: 'number', min: 1, max: 120, step: 'any', value: fps, title: 'Частота кадров для пошагового просмотра' });
  const transport = el('div', { class: 'ef-reference-controls', hidden: true },
    el('div', { class: 'ef-reference-row' }, el('span', { class: 'ef-pair' }, back, ahead),
      el('div', { class: 'k-slider ef-reference-scrub' }, position), clock),
    el('div', { class: 'ef-reference-row' },
      el('label', { class: 'k-label' }, 'Кадр/с', rate),
      el('label', { class: 'k-label' }, 'Старт видео, с', start)));
  const comparison = el('div', { class: 'ef-reference-comparison' },
    el('div', { class: 'ef-reference-windows' },
      el('section', { class: 'ef-reference-pane', 'aria-label': 'Видеореференс' },
        el('div', { class: 'ef-reference-head' }, el('strong', {}, 'Видеореференс')), screen),
      el('section', { class: 'ef-reference-pane ef-reference-live', 'aria-label': 'Свой эффект' },
        el('div', { class: 'ef-reference-head' }, el('strong', {}, 'Свой эффект')))),
    el('div', { class: 'ef-reference-files' }, pick, file, clear, name),
    transport);
  const live = comparison.querySelector('.ef-reference-live');

  function duration() { return app.now().effect.duration; }

  function seek(time) {
    app.seek(time);
    paint();
  }

  function release() {
    if (!media) return;
    const { video, url } = media;
    media = null;
    video.pause();
    video.removeAttribute('src');
    video.load();
    video.remove();
    URL.revokeObjectURL(url);
    offset = 0;
    start.value = offset;
  }

  function load(selected) {
    release();
    const video = el('video', { preload: 'auto', playsinline: true, 'aria-label': 'Кадр видеореференса', hidden: true });
    video.muted = true;
    const local = { video, url: URL.createObjectURL(selected), name: selected.name, sync: referenceClock(video) };
    media = local;
    for (const type of ['loadedmetadata', 'loadeddata', 'durationchange', 'seeked', 'canplay', 'error']) {
      video.addEventListener(type, () => { if (media === local) paint(); });
    }
    screen.prepend(video);
    // Chromium reports Infinity on seekable WebM recordings with no duration in their header.
    video.addEventListener('loadedmetadata', () => {
      if (media === local && video.duration === Infinity) video.currentTime = 1e9;
    }, { once: true });
    video.src = local.url;
    paint();
  }

  file.addEventListener('change', () => {
    const selected = file.files[0];
    file.value = '';
    if (selected) load(selected);
  });
  position.addEventListener('input', () => seek(Number(position.value)));
  rate.addEventListener('change', () => {
    if (rate.validity.valid && Number.isFinite(rate.valueAsNumber)) fps = rate.valueAsNumber;
    rate.value = fps;
  });
  start.addEventListener('change', () => {
    if (Number.isFinite(start.valueAsNumber)) offset = clamp(start.valueAsNumber, 0, media.video.duration);
    start.value = offset;
    app.play(false);
    paint();
  });

  const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };

  function tick() {
    const video = media?.video;
    if (media) media.sync({ time: app.time, offset, fps, speed: app.speed, playing: app.playing,
      visible: active && !document.hidden });
    if (!active || !video || transport.hidden) return;
    const time = app.time, length = duration();
    position.value = time;
    position.style.setProperty('--b', `${100 * time / length}%`);
    setText(clock, `${labelTime(time)} / ${labelTime(length)} с`);
    const caption = time + offset >= video.duration ? 'Конец видео' : '';
    notice.hidden = !caption;
    setText(notice, caption);
    back.disabled = time <= 0;
    ahead.disabled = time >= length;
  }

  function paint() {
    if (!active) return;
    const video = media?.video;
    const known = video && Number.isFinite(video.duration) && video.duration > 0 && !video.error;
    if (known && video.readyState >= 2) media.decoded = true;
    // During a seek readyState can briefly fall to HAVE_METADATA. Keep the last frame and controls.
    const ready = known && media.decoded;
    if (video) video.hidden = !ready;
    const message = !video ? 'Выбери видео для сравнения' : video.error ? 'Браузер не смог открыть видео' : 'Загружается видео…';
    notice.hidden = Boolean(ready);
    if (!ready) setText(notice, message);
    pick.firstElementChild.textContent = media ? 'Заменить видео' : 'Открыть видео';
    clear.hidden = !media;
    setText(name, media?.name || '');
    name.title = media?.name || '';
    transport.hidden = !ready;
    position.max = duration();
    start.max = known ? video.duration : 0;
    tick();
  }

  function toggle(force = !active) {
    if (disposed || Boolean(force) === active) return active;
    active = Boolean(force);
    scene.classList.toggle('ef-reference-active', active);
    if (active) {
      stage.before(comparison);
      live.append(stage);
      paint();
    } else {
      comparison.before(stage);
      comparison.remove();
      tick();
    }
    app.show();
    return active;
  }

  function leave(event) {
    if (event.persisted) media?.sync({ visible: false });
    else dispose();
  }

  function dispose() {
    if (disposed) return;
    toggle(false);
    disposed = true;
    release();
    document.removeEventListener('visibilitychange', tick);
    window.removeEventListener('pagehide', leave);
    window.removeEventListener('pageshow', tick);
  }

  document.addEventListener('visibilitychange', tick);
  window.addEventListener('pagehide', leave);
  window.addEventListener('pageshow', tick);
  return { toggle, get active() { return active; }, paint, tick, dispose };
}
