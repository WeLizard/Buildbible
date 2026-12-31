import { el as controls } from '../dom.mjs';
// Film uses the same assembled movement and job queue as the rest of the Animator.
const OPERATION = 'motion-film';
const MODEL = /\.glb$/i;
const AUDIO = /\.(wav|mp3|m4a|aac|ogg|opus|flac|mp4|mov|webm|mkv|avi|m4v)$/i;
const active = job => job?.status === 'queued' || job?.status === 'running';
const fileName = path => path.split('/').at(-1);
const timeOrder = (rows, key) => rows.every((row, i) => !i || row[key] > rows[i - 1][key]);

const choices = {
  format: [['portrait', 'Вертикальный · 9:16'], ['landscape', 'Широкий · 16:9'], ['square', 'Квадрат · 1:1']],
  quality: [['draft', 'Черновик · 360'], ['hd', 'HD · 720'], ['master', 'Мастер · 1080']],
  camera: [['wide', 'Общий план'], ['follow', 'В полный рост'], ['close', 'По грудь'], ['face', 'Лицо']],
  stage: [['neon', 'Неоновая'], ['studio', 'Студия'], ['dark', 'Тёмная']],
  fps: [24, 25, 30, 50, 60].map(n => [n, String(n)]),
};
const limits = {
  start_s: [0, 3600], duration_s: [0, 180], speed: [0.1, 4],
  audio_start_s: [0, 86400], audio_fade_s: [0, 10], fade_s: [0, 10],
  yaw: [-180, 180], elevation: [-30, 90], framing: [0.5, 1.6],
  beat: [0, 2], glow: [0, 2], at: [0, 180], source: [0, 3600],
};
const labels = {
  format: 'Формат', quality: 'Качество', fps: 'Кадров в секунду', camera: 'План', stage: 'Сцена',
  clip: 'Имя анимации в GLB', start_s: 'Начало в GLB, с', duration_s: 'Длина видео, с', speed: 'Скорость, ×',
  audio_start_s: 'Начало звука, с', audio_fade_s: 'Затухание звука, с', fade_s: 'Затемнение конца, с',
  yaw: 'Поворот, °', elevation: 'Наклон, °', framing: 'Приближение, ×', beat: 'Реакция света на звук',
  glow: 'Свечение', eyes: 'Оставить свечение красных глаз при затемнении',
  at: 'Время в видео, с', source: 'Время в GLB, с', cut: 'Резкая склейка',
};
const settings = {
  clip: '', fps: 30, start_s: 0, duration_s: 0, speed: 1, audio_start_s: 0, audio_fade_s: 0,
  format: 'portrait', quality: 'draft', camera: 'follow', yaw: 0, elevation: 5, framing: 1,
  stage: 'neon', glow: 0.7, beat: 1, fade_s: 0, eyes: false, accents: [], shots: [], sync: [],
};
const presets = [
  ['Вертикальный тизер', { format: 'portrait', stage: 'neon', camera: 'follow', quality: 'draft', fps: 30, yaw: 0, elevation: 5, framing: 1, glow: 0.7, beat: 1 }],
  ['Студийный просмотр', { format: 'landscape', stage: 'studio', camera: 'wide', quality: 'hd', fps: 30, yaw: 25, elevation: 8, framing: 1, glow: 0, beat: 0 }],
  ['Тёмный крупный план', { format: 'square', stage: 'dark', camera: 'close', quality: 'hd', fps: 30, yaw: 10, elevation: 5, framing: 1.1, glow: 0.7, beat: 0.6 }],
];

function object(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('В рецепте ожидался объект JSON.');
  return value;
}
function numeric(key, value) {
  const [min, max] = limits[key];
  if (!Number.isFinite(value) || value < min || value > max) throw new Error(`${labels[key]}. Введи число от ${min} до ${max}.`);
  return value;
}
function field(key, value) {
  if (choices[key]) {
    if (!choices[key].some(([id]) => id === value)) throw new Error(`Недопустимый вариант в поле «${labels[key]}».`);
    return value;
  }
  if (limits[key]) return numeric(key, value);
  if (key === 'clip' && typeof value === 'string' && value.length <= 200 && !/(?:[A-Za-z]:[\\/]|^~?[\\/]|file:\/\/)/i.test(value)) return value;
  if (['cut', 'eyes'].includes(key) && typeof value === 'boolean') return value;
  throw new Error(`Проверь значение поля «${labels[key]}».`);
}

/** Read the portable job params. Input refs, names of files and unknown fields are never copied. */
export function filmRecipe(value) {
  const payload = object(value), recipe = {};
  for (const [key, fallback] of Object.entries(settings)) {
    const given = Object.hasOwn(payload, key) ? payload[key] : fallback;
    if (!Array.isArray(fallback)) { recipe[key] = field(key, given); continue; }
    if (!Array.isArray(given) || given.length > (key === 'shots' ? 32 : 64)) throw new Error('Проверь число акцентов, ключей камеры и точек синхронизации.');
    recipe[key] = given.map(item => {
      if (key === 'accents') return numeric('at', item);
      const fields = key === 'shots' ? ['at', 'camera', 'yaw', 'elevation', 'framing', 'cut'] : ['at', 'source'];
      return Object.fromEntries(fields.map(k => [k, field(k, object(item)[k])]));
    });
  }
  if (!timeOrder(recipe.shots, 'at')) throw new Error('Время ключей камеры должно строго возрастать.');
  if (!timeOrder(recipe.sync, 'at') || !timeOrder(recipe.sync, 'source')) throw new Error('В точках синхронизации оба времени должны строго возрастать.');
  if (recipe.sync.some(p => p.source <= recipe.start_s || p.at <= 0 || (recipe.duration_s > 0 && p.at >= recipe.duration_s))) {
    throw new Error('Точки синхронизации должны быть внутри отрезка, без его начала и конца.');
  }
  return recipe;
}

export function mountFilm({ host, env, press, current, bake, goTab }) {
  const { el, setChildren, toast } = env, drafts = new Map();
  let dialog = null, refresh = () => {};

  function open() {
    if (dialog?.open) return;
    const pid = env.pid();
    if (!pid) { toast('Выбери проект для съёмки клипа.', 'bad'); return; }
    if (!drafts.has(pid)) drafts.set(pid, { recipe: filmRecipe({}), source: current().ready ? 'scene' : 'disk', audioSource: 'none' });
    const draft = drafts.get(pid);
    const box = el('dialog', { class: 'bn-film', 'aria-labelledby': 'bn-film-title' });
    dialog = box;
    const owned = () => box.open && env.pid() === pid;
    const still = () => { if (!owned()) throw new Error('Проект изменился. Открой окно заново.'); };
    const station = (label, title, action) => press(label, action, { hint: title, cls: 'is-low' });
    const line = (label, control) => {
      control.setAttribute('aria-label', label);
      return el('label', { class: 'bn-film-field' }, label, control);
    };
    const row = (...children) => el('div', { class: 'bn-film-row' }, ...children);
    const grid = (...children) => el('div', { class: 'bn-film-grid' }, ...children);
    const select = (values, value, attrs = {}) => el('select', attrs, values.map(([id, title]) =>
      el('option', { value: id, selected: String(id) === String(value) }, title)));
    const note = el('p', { class: 'bn-film-note', role: 'status' });
    function tell(message = '', bad = false) { note.textContent = message; note.classList.toggle('is-error', bad); }
    function settingInput(key, value, onChange) {
      const rule = limits[key];
      const input = choices[key] ? select(choices[key], value) : key === 'clip'
        ? el('input', { type: 'text', value, maxlength: 200, placeholder: 'Первый клип' }) : typeof value === 'boolean'
          ? el('input', { type: 'checkbox', checked: value })
          : el('input', { type: 'number', min: rule[0], max: rule[1], step: 'any', value, required: true, inputmode: 'decimal' });
      input.addEventListener('input', () => onChange(input.type === 'checkbox' ? input.checked : (key === 'fps' || rule) ? (input.value === '' ? NaN : Number(input.value)) : input.value));
      return line(labels[key], input);
    }
    const fields = (...keys) => grid(keys.map(k => settingInput(k, draft.recipe[k], v => { draft.recipe[k] = v; })));
    const details = (title, ...children) => el('details', {}, el('summary', {}, title), ...children);
    function editRows(key, keys, max, next) {
      const rows = el('div', { class: 'bn-film-keys' });
      const add = press(key === 'shots' ? 'Добавить ключ камеры' : 'Добавить точку', () => {
        if (draft.recipe[key].length >= max) return;
        draft.recipe[key].push(next(draft.recipe[key].at(-1)));
        draw();
        rows.lastElementChild?.querySelector('input,select')?.focus();
      });
      function draw() {
        setChildren(rows, draft.recipe[key].map((item, i) => el('fieldset', {},
          el('legend', {}, (key === 'shots' ? 'Ключ ' : 'Точка ') + (i + 1)),
          grid(keys.map(k => settingInput(k, item[k], v => { item[k] = v; }))),
          press('Убрать', () => { draft.recipe[key].splice(i, 1); draw(); add.focus(); }, { hint: `Убрать строку ${i + 1}` }))));
        add.disabled = draft.recipe[key].length >= max;
      }
      draw();
      return [rows, add];
    }

    const durationHint = el('p', { class: 'bn-film-note' }, 'При длине 0 Студия снимет весь остаток движения, до 180 секунд.');
    const clipSetting = el('div'), formats = el('div'), timing = el('div'), cameras = el('div'), syncRows = el('div'), soundSettings = el('div');
    function applyFields() {
      setChildren(clipSetting, fields('clip'));
      clipSetting.hidden = draft.source === 'scene';
      clipSetting.querySelector('input').disabled = clipSetting.hidden;
      setChildren(formats, fields('format', 'quality', 'fps'));
      setChildren(timing, fields('start_s', 'duration_s', 'speed'));
      setChildren(soundSettings, fields('audio_start_s', 'audio_fade_s'));
      const accents = el('input', { type: 'text', value: draft.accentText ?? draft.recipe.accents.join('; '), placeholder: '0,5; 1,25; 2' });
      accents.oninput = () => { draft.accentText = accents.value; };
      setChildren(cameras, fields('stage', 'camera', 'yaw', 'elevation', 'framing', 'glow', 'beat', 'fade_s'), fields('eyes'),
        line('Акценты, с (через точку с запятой)', accents),
        el('p', { class: 'bn-film-note' }, 'Красные глаза остаются видны, если у модели есть материал FS_Demon_Red.'),
        ...editRows('shots', ['at', 'camera', 'yaw', 'elevation', 'framing', 'cut'], 32, last => ({
          at: Math.min(180, (last?.at ?? -1) + 1), camera: draft.recipe.camera, yaw: draft.recipe.yaw,
          elevation: draft.recipe.elevation, framing: draft.recipe.framing, cut: false,
        })));
      setChildren(syncRows, ...editRows('sync', ['at', 'source'], 64, last => ({
        at: Math.min(180, (last?.at ?? 0) + 1), source: Math.min(3600, (last?.source ?? draft.recipe.start_s) + 1),
      })));
    }
    function readRecipe() {
      const accents = draft.accentText === undefined ? draft.recipe.accents
        : draft.accentText.split(';').map(s => s.trim()).filter(Boolean).map(s => Number(s.replace(',', '.')));
      const silent = draft.audioSource === 'none' ? { audio_start_s: 0, audio_fade_s: 0 } : {};
      return filmRecipe({ ...draft.recipe, ...silent, clip: draft.source === 'scene' ? '' : draft.recipe.clip, accents });
    }

    function picker(key, extension, sourceFiles, heading) {
      const search = controls.search({ placeholder: 'Имя или папка' });
      const list = el('select');
      const items = new Map();
      let previous = '';
      function draw() {
        const query = search.value.trim().toLowerCase();
        const matches = new Map();
        for (const file of sourceFiles()) {
          if (!extension.test(file.path)) continue;
          const id = file.source + ':' + file.path;
          if (id === draft[key] || file.path.toLowerCase().includes(query)) matches.set(id, file);
        }
        const shown = [...matches].slice(0, 100);
        if (matches.has(draft[key]) && !shown.some(([id]) => id === draft[key])) shown.push([draft[key], matches.get(draft[key])]);
        const stamp = JSON.stringify(shown.map(([id]) => id));
        if (stamp === previous) return;
        previous = stamp;
        items.clear();
        shown.forEach(([id, file]) => items.set(id, file));
        setChildren(list, el('option', { value: '' }, 'Выбери файл'), ...shown.map(([id, file]) =>
          el('option', { value: id, title: file.path }, file.path)));
        list.value = items.has(draft[key]) ? draft[key] : '';
      }
      list.onchange = () => { draft[key] = list.value; };
      search.oninput = draw;
      return { element: grid(line('Поиск по файлам BuildBible', search), line(heading, list)), draw, get: () => items.get(list.value) };
    }
    function filePicker(key, accept, label) {
      const name = el('small', { class: 'bn-film-note' }, draft[key]?.name);
      const input = el('input', { type: 'file', accept, on: { change: event => {
        draft[key] = event.target.files[0] || null;
        name.textContent = draft[key]?.name || '';
      } } });
      return grid(line(label, input), name);
    }
    const model = picker('projectMotion', MODEL, () => env.files().models, 'GLB с моделью и движением');
    const audio = picker('projectAudio', AUDIO, () => {
      const files = env.files();
      return [...files.videos, ...files.assets.filter(a => a.file).map(a => ({ source: 'companion', path: a.file }))];
    }, 'Музыка, запись или видео');
    const localModel = filePicker('diskMotion', '.glb', 'GLB с моделью и движением');
    const localAudio = filePicker('diskAudio', 'audio/*,video/*,.m4a,.flac,.mkv,.avi', 'Музыка, запись или видео');
    const scene = el('p', { class: 'bn-film-note' });
    const motionSource = select([['scene', 'Текущая сборка'], ['disk', 'GLB с диска'], ['project', 'GLB из BuildBible']], draft.source);
    const audioSource = select([['none', 'Без звука'], ['disk', 'Файл с диска'], ['project', 'Файл из BuildBible']], draft.audioSource);
    function sourceChanged() {
      const now = current();
      scene.textContent = now.ready ? `${now.name}. В клип попадут правки и физика.` : 'Открой движение на персонаже в формате GLB или выбери готовый GLB.';
      scene.hidden = draft.source !== 'scene';
      localModel.hidden = draft.source !== 'disk'; model.element.hidden = draft.source !== 'project';
      localAudio.hidden = draft.audioSource !== 'disk'; audio.element.hidden = draft.audioSource !== 'project';
      soundSettings.hidden = draft.audioSource === 'none';
      clipSetting.hidden = draft.source === 'scene';
      clipSetting.querySelector('input').disabled = clipSetting.hidden;
      if (!model.element.hidden) model.draw();
      if (!audio.element.hidden) audio.draw();
    }
    motionSource.onchange = () => { draft.source = motionSource.value; sourceChanged(); };
    audioSource.onchange = () => { draft.audioSource = audioSource.value; sourceChanged(); };

    const status = el('p', { class: 'bn-film-note', role: 'status' }), result = el('div', { class: 'bn-film-result' });
    const jobSelect = el('select'), jobs = new Map();
    const progress = el('progress', { max: 1, 'aria-label': 'Ход съёмки' });
    const cancel = press('Отменить съёмку', stopJob), reload = press('Обновить список', loadJobs);
    const close = press('Закрыть', () => box.close()), start = el('button', { type: 'submit', class: 'bn-btn is-main' }, 'Снять клип');
    const jobLabel = line('Съёмки проекта', jobSelect);
    let timer, pending = false, cancelling = false, pollToken = 0, jobsToken = 0, shownJob = '';
    function pick(jobId) { draft.jobId = jobId; drawJobs(); showJob(); }
    function drawJobs() {
      jobLabel.hidden = !jobs.size;
      setChildren(jobSelect, [...jobs.values()].sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).map(job => {
        const date = new Date(job.at).toLocaleString('ru');
        const title = job.params?.clip || 'Клип';
        return el('option', { value: job.id, selected: job.id === draft.jobId }, `${title} · ${date}`);
      }));
    }
    async function loadJobs() {
      const token = ++jobsToken;
      reload.disabled = true;
      try {
        const list = await env.jobs.list(200);
        if (!owned() || token !== jobsToken) return;
        for (const job of list.filter(j => j.operation === OPERATION)) {
          if (job.id !== draft.jobId || !jobs.has(job.id)) jobs.set(job.id, job);
        }
        if (draft.jobId && !jobs.has(draft.jobId)) {
          const job = await readJob(draft.jobId);
          if (!owned() || token !== jobsToken) return;
          if (job.operation === OPERATION) jobs.set(job.id, job);
        }
        pick(draft.jobId || [...jobs.keys()][0]);
      } catch (e) {
        if (owned()) status.textContent = `Список съёмок недоступен. ${e.message}`;
      } finally { reload.disabled = false; }
    }
    const readJob = id => env.request(env.connected(`/jobs/${encodeURIComponent(id)}`, pid));
    function paintJob(job) {
      const names = { queued: 'В очереди', running: 'Идёт съёмка', preview: 'Клип готов', failed: 'Съёмка не удалась',
        cancelled: 'Съёмка отменена', interrupted: 'Съёмка прервана', uncertain: 'Требуется проверка' };
      status.textContent = job ? [names[job.status] || job.status, job.error || (active(job) ? job.progress?.text : '')].filter(Boolean).join('. ') : 'Здесь появятся видео и лист кадров.';
      status.classList.toggle('is-error', Boolean(job?.error));
      progress.hidden = !active(job);
      const fraction = job?.progress?.fraction;
      if (Number.isFinite(fraction)) progress.value = fraction; else progress.removeAttribute('value');
      cancel.hidden = !active(job); cancel.disabled = cancelling;
      const toShow = job?.status === 'preview' ? job.id : '';
      if (shownJob === toShow) return;
      shownJob = toShow;
      const outputs = job?.outputs || {};
      const url = key => outputs[key]?.file && env.connected(`/file?root=companion&path=${encodeURIComponent(`jobs/${job.id}/${outputs[key].file}`)}`, pid);
      const download = (key, title) => url(key) && el('a', { href: url(key), download: fileName(outputs[key].file) }, title);
      const review = el('div', { class: 'bn-film-note', 'aria-live': 'polite' });
      if (toShow && url('report')) {
        fetch(url('report')).then(response => {
          if (!response.ok) throw Error();
          return response.json();
        }).then(report => {
          if (!owned() || shownJob !== toShow) return;
          const warnings = report.motion?.warnings || [];
          const info = [report.width + ' × ' + report.height, report.fps + ' кадр/с',
            Number(report.duration).toFixed(2) + ' с', report.audio ? 'Со звуком' : 'Без звука'].join(' · ');
          setChildren(review, info, warnings.length ? details('Проверить в движении (' + warnings.length + ')',
            el('p', {}, 'Кадры считаются с нуля. Отметки учитывают скорость и положение стоп, решение остаётся за тобой.'),
            el('ul', {}, warnings.map(warning => el('li', {}, warning)))) : null);
        }).catch(() => { review.textContent = 'Сведения о движении доступны в файле отчёта.'; });
      }
      setChildren(result, !toShow ? null : [
        url('film') && el('video', { src: url('film'), controls: true, playsinline: true, preload: 'metadata', 'aria-label': 'Готовый клип' }),
        review,
        row(download('film', 'Скачать MP4'), download('sheet', 'Скачать лист кадров'), download('recipe', 'Скачать рецепт съёмки'), download('report', 'Скачать отчёт')),
        url('sheet') && details('Лист кадров', el('img', { src: url('sheet'), alt: 'Лист кадров клипа', loading: 'lazy' })),
        job?.params && press('Повторить настройки этой съёмки', () => applyRecipe(job.params)),
      ]);
    }
    function showJob() {
      clearTimeout(timer);
      const token = ++pollToken, id = draft.jobId, job = jobs.get(id);
      paintJob(job);
      async function poll() {
        let next;
        try { next = await readJob(id); } catch (e) {
          if (!owned() || token !== pollToken) return;
          status.textContent = `Связь с очередью потеряна. Повторяю запрос. ${e.message}`;
          timer = setTimeout(poll, 3500); return;
        }
        if (!owned() || token !== pollToken) return;
        jobs.set(id, next); paintJob(next);
        if (active(next)) timer = setTimeout(poll, 1600);
      }
      if (id && (!job || active(job))) timer = setTimeout(poll, 1000);
    }
    jobSelect.onchange = () => pick(jobSelect.value);
    async function stopJob() {
      const id = draft.jobId;
      if (!active(jobs.get(id)) || cancelling) return;
      cancelling = true;
      cancel.disabled = true;
      try {
        await env.jobs.cancel(id);
        const job = await readJob(id);
        if (owned()) { jobs.set(id, job); showJob(); }
      } catch (e) { if (owned()) tell(`Съёмку не удалось отменить. ${e.message}`, true); }
      finally { cancelling = false; cancel.disabled = false; }
    }

    async function sourceRef(kind, disk, file, hint, extension) {
      if (kind === 'disk' && disk && extension.test(disk.name)) return env.uploadRef(disk, hint);
      if (kind === 'project' && file) return env.importFile(file.source, file.path, hint);
      throw new Error(hint === 'film-motion' ? 'Выбери GLB с моделью и анимацией.' : 'Выбери звуковой файл или видео.');
    }
    async function run(event) {
      event.preventDefault();
      if (pending) return;
      try {
        const params = readRecipe(), src = draft.source, sound = draft.audioSource, providedModel = model.get(), providedAudio = audio.get();
        if (src === 'scene' && !current().ready) throw new Error('В текущей сборке нужен GLB-персонаж с движением.');
        if ((src === 'disk' && !MODEL.test(draft.diskMotion?.name || '')) || (src === 'project' && !providedModel)) throw new Error('Выбери GLB с моделью и анимацией.');
        if ((sound === 'disk' && !AUDIO.test(draft.diskAudio?.name || '')) || (sound === 'project' && !providedAudio)) throw new Error('Выбери звуковой файл или видео.');
        const diskMotion = draft.diskMotion, diskAudio = draft.diskAudio;
        pending = start.disabled = close.disabled = true;
        tell(src === 'scene' ? 'Собираю движение с правками…' : 'Подготавливаю файлы…');
        const motion = src === 'scene' ? await bake().then(({ file }) => {
          still(); return env.uploadRef(file, 'film-motion');
        }) : await sourceRef(src, diskMotion, providedModel, 'film-motion', MODEL);
        still();
        const inputs = { motion };
        if (sound !== 'none') inputs.audio = await sourceRef(sound, diskAudio, providedAudio, 'film-audio', AUDIO);
        still();
        const job = await env.jobs.start(OPERATION, inputs, params);
        if (!owned()) return;
        jobs.set(job.id, job);
        pick(job.id);
        tell('Задание принято. Можно закрыть окно и вернуться позже.');
      } catch (e) { if (owned()) tell(`Съёмка не запущена. ${e.message}`, true); }
      finally { pending = start.disabled = close.disabled = false; }
    }
    box.addEventListener('cancel', event => { if (pending) event.preventDefault(); });

    function applyRecipe(payload) {
      try {
        draft.recipe = filmRecipe(payload);
        draft.accentText = undefined;
        applyFields(); sourceChanged();
        tell('Настройки загружены. Проверь файлы движения и звука перед съёмкой.');
      } catch (e) { tell(`Рецепт не прочитан. ${e.message}`, true); }
    }
    const recipeInput = el('input', { type: 'file', accept: '.json,application/json', on: { change: async event => {
      const file = event.target.files[0]; event.target.value = '';
      if (!file) return;
      try {
        if (file.size > 64 * 1024) throw new Error('Файл рецепта больше 64 КБ.');
        const payload = JSON.parse(await file.text());
        if (owned()) applyRecipe(payload);
      } catch (e) { if (owned()) tell(`Рецепт не прочитан. ${e.message}`, true); }
    } } });
    function saveRecipe() {
      try {
        const url = URL.createObjectURL(new Blob([JSON.stringify(readRecipe(), null, 2) + '\n'], { type: 'application/json' }));
        el('a', { href: url, download: 'motion-film.json' }).click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (e) { tell(`Рецепт не сохранён. ${e.message}`, true); }
    }
    const jump = (tab, label, title) => station(label, title, () => { if (!pending) { box.close(); goTab(tab); } });
    const form = el('form', { class: 'bn-film-form', novalidate: true, on: { submit: run } },
      el('h3', {}, 'Движение и звук'), grid(line('Источник движения', motionSource), line('Звуковая дорожка', audioSource)),
      scene, localModel, model.element, clipSetting, localAudio, audio.element,
      el('h3', {}, 'Видео'), row(...presets.map(([title, preset]) => press(title, () => {
        Object.assign(draft.recipe, preset); applyFields();
      }, { cls: 'is-low' }))),
      formats,
      details('Отрезок, темп и звук', timing, durationHint, soundSettings),
      details('Камера, свет и акценты', cameras),
      details('Точки синхронизации', el('p', { class: 'bn-film-note' }, 'Свяжи момент видео с моментом внутри выбранного отрезка GLB. Между точками меняется темп движения.'), syncRows),
      details('Рецепт съёмки', el('p', { class: 'bn-film-note' }, 'В JSON сохраняются настройки съёмки. При повторе выбери исходные файлы.'), row(press('Скачать настройки', saveRecipe), line('Загрузить настройки из JSON', recipeInput))),
      row(start, note),
      details('Подготовка движения', row(jump('video', 'Видео', 'Подготовить исходное видео'), jump('capture', 'Захват', 'Снять движение с видео'), jump('body', 'На персонаже', 'Перенести движение на модель'), jump('edit', 'Правка', 'Довести движение'))));
    box.append(el('link', { rel: 'stylesheet', href: new URL('./film.css', import.meta.url).href }),
      el('header', {}, el('h2', { id: 'bn-film-title' }, 'Снять клип'), close),
      form, el('aside', { 'aria-label': 'Результаты съёмки' }, el('h3', {}, 'Результат'), row(jobLabel, reload), status, progress, cancel, result));
    host.append(box);
    box.onclose = () => {
      clearTimeout(timer); box.remove();
      if (dialog === box) { dialog = null; refresh = () => {}; }
    };
    refresh = sourceChanged;
    applyFields(); sourceChanged(); paintJob(); box.showModal(); loadJobs();
  }

  return { open, refresh: () => refresh(), close: () => dialog?.close() };
}
