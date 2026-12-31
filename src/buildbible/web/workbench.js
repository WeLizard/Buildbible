// Workbench panel of a project (BB-50.4): the owner adds an asset, starts an operation, looks at the
// preview, applies it or takes it back — with buttons, without any AI and without commands.
// The same contract agents use through MCP (onboarding/jobs.py); ids are the same on both sides.
// Data is shown as text only (el(), textContent); files are read through the Studio's own /file route.
(function () {
  'use strict';

  const POLL_MS = 2000;
  const UPLOAD_LIMIT = 1024 * 1024 * 1024; // the route takes one file up to this size, sent as it is
  const TEXT_PEEK = 20000; // characters of a text result shown in the panel
  const IMAGE = /\.(png|jpe?g|webp|gif|bmp)$/i;
  const AUDIO = /\.(wav|mp3|ogg|oga|flac|m4a|opus)$/i;
  const VIDEO = /\.(mp4|mov|m4v|mkv|webm|avi|mts|m2ts|ts|flv|ogv|3gp)$/i;
  const MODEL = /\.(glb|gltf|fbx)$/i;
  // What an input of an operation is, by its name in the contract: the files that suit it stand first in its list and
  // can be taken from the computer right there. A name that says nothing («profile», «tracks») takes any file.
  const KINDS = {
    image: { fits: f => IMAGE.test(f), accept: 'image/*', word: 'картинку' },
    video: { fits: f => VIDEO.test(f), accept: '.mp4,.mov,.m4v,.mkv,.webm,.avi,.mts,.m2ts,.ts,.flv,.ogv,.3gp,video/*', word: 'видео' },
    sound: { fits: f => AUDIO.test(f), accept: 'audio/*', word: 'запись' },
    media: { fits: f => VIDEO.test(f) || AUDIO.test(f), accept: 'audio/*,video/*', word: 'запись' },
    model: { fits: f => MODEL.test(f), accept: '.glb,.gltf,.fbx', word: 'модель' },
  };
  for (const [name, kind] of Object.entries({ mask: 'image', patch: 'image', take1: 'video', take2: 'video', take3: 'video', take4: 'video',
    mesh: 'model', glb: 'model', character: 'model', motion: 'model' })) KINDS[name] = KINDS[kind];
  const kindOf = name => (Object.hasOwn(KINDS, name) ? KINDS[name] : null);
  // …and which files of a thing's package (their roles, packages.js) an input is meant for, the likeliest first.
  const ROLES = { image: ['concept', 'view.front', 'maps.basecolor'], video: ['video'], sound: ['sound'], mask: ['maps.mask'], mesh: ['mesh', 'rig'], model: ['mesh', 'rig'],
    glb: ['mesh', 'rig'], character: ['rig'], motion: ['clip'], clip: ['clip'], other: ['clip'], face: ['face'], physics: ['physics'] };
  const ANY = new Set(['image', 'video', 'sound', 'media', 'patch', 'take1', 'take2', 'take3', 'take4']);   // any file of the kind will do
  const ALONG = new Set(['character', 'face', 'physics']);   // goes with the main file by itself, when the thing has one
  function inputKind(op, name) {
    const formats = op.input_formats?.[name], kind = kindOf(name);
    if (!Array.isArray(formats) || !formats.length) return kind;
    return { fits: file => formats.some(ext => String(file).toLowerCase().endsWith('.' + ext)),
      accept: formats.map(ext => '.' + ext).join(','), word: kind?.word || 'файл' };
  }
  const roleList = (op, name) => op.input_roles?.[name] || (Object.hasOwn(ROLES, name) ? ROLES[name] : []);
  function suits(op, name, f) {
    const kind = inputKind(op, name);
    if (op.input_formats?.[name] && !kind.fits(f.file)) return 0;
    if (roleList(op, name).includes(f.role)) return 2;
    return !op.input_roles?.[name] && ANY.has(name) && kind?.fits(f.file) ? 1 : 0;
  }
  /** The input of an operation (as the menu of tools describes it) that takes this file, or null. */
  function inputFor(op, f) {
    const names = inputsOf(op).map(name => [suits(op, name, f), name]).filter(([n]) => n).sort((a, b) => b[0] - a[0]);
    return names.length ? names[0][1] : null;
  }
  /** Never choose between two files of the same role for the user. */
  function fill(op, files) {
    const out = {};
    for (const name of inputsOf(op)) {
      const roles = roleList(op, name);
      if (!roles.length || !(op.inputs.includes(name) || ALONG.has(name) || op.input_roles?.[name])) continue;
      const available = files.filter(f => !f.temporary && suits(op, name, f));
      const primary = roles.find(role => available.some(f => f.role === role));
      const matches = available.filter(f => primary ? f.role === primary : f.role !== 'preview');
      if (matches.length === 1 && !Object.values(out).includes(matches[0].ref)) out[name] = matches[0].ref;
    }
    return out;
  }
  const inputsOf = op => [...op.inputs, ...(op.optional || [])];
  const STATUS = {
    queued: ['в очереди', 'backlog'], running: ['выполняется', 'in_progress'], preview: ['готово, решите', 'review'],
    failed: ['ошибка', 'blocked'], cancelled: ['остановлено', 'backlog'], interrupted: ['прервано', 'blocked'],
    uncertain: ['возможно, ещё идёт во внешней программе', 'in_progress'],
  };
  const projects = {}; // project id -> what the panel remembers while the page lives

  const el = globalThis.BBControls.shell;

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const issue = Array.isArray(body.detail) ? body.detail[0] : null;
      const field = issue?.loc?.filter(part => part !== 'body').join('.');
      const reason = issue?.msg ? [field, issue.msg].filter(Boolean).join(' — ') : res.statusText;
      const err = new Error(typeof body.detail === 'string' ? body.detail : (reason || 'Ошибка'));
      err.status = res.status;
      throw err;
    }
    return body;
  }

  const toast = globalThis.BBControls.toastFor(4500);

  // A panel is kept per project, or per project and tool (``<project>#<tool>``): the screen of one workbench from
  // the menu «Инструменты» shows only that tool's operations and their jobs.
  const urlOperation = (() => { try { return new URLSearchParams(location.search).get('op') || null; } catch (e) { return null; } })();
  const st = id => projects[id] || (projects[id] = { data: null, error: null, op: urlOperation, inputs: {}, params: {}, key: null,
    busy: false, applyTo: {}, root: null, timer: null, paintTab: null, shape: '', only: null, packs: [], thing: null });
  const projectOf = id => String(id).split('#')[0];
  const base = id => `/api/connected/${encodeURIComponent(projectOf(id))}`;
  const fileUrl = (id, path) => `${base(id)}/file?root=companion&path=${encodeURIComponent(path)}`;
  const short = sha => (sha || '').slice(0, 12);
  const fileName = path => (path || '').split('/').pop();
  const who = by => by === 'owner' ? 'вы' : (by || '').startsWith('agent:') ? `агент ${by.slice(6)}` : by;
  const when = iso => {
    const d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  };
  const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2));
  // The owner's words for an input or an output of an operation, when the operation gives them.
  const labelOf = (op, name) => (op && op.labels && op.labels[name]) || name;
  const sizeOf = bytes => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1).replace('.', ',')} МБ` : `${Math.max(1, Math.round(bytes / 1024))} КБ`);
  const assetName = file => fileName(file).replace(/\.[^.]*$/, '').toLowerCase().replace(/\s+/g, '-').replace(/[^\p{L}\p{N}_.-]+/gu, '').replace(/^\.+/, '').slice(0, 80);

  // What the contract says in its own words, in the owner's.
  function plain(message) {
    if (/resolves outside the allowed root|outside the allowed/.test(message)) return 'Файл должен лежать внутри папки проекта.';
    let m = /^(.*) is not a file in source /.exec(message);
    if (m) return `В проекте нет файла «${m[1]}».`;
    if (/^Bad asset id/.test(message)) return 'Имя — латинские буквы, цифры, точка, дефис и подчёркивание, до 80 знаков.';
    m = /^(.*) needs inputs \[(.*)\], got/.exec(message);
    if (m) return 'Выберите все нужные файлы.';
    m = /^Bad parameters for [^:]+: (.*)$/.exec(message);
    if (m) return `Параметры операции не приняты: ${m[1]}`;
    return message;
  }

  function conflict(id, e) {
    if (e.status !== 409) return false;
    toast('Файл уже изменился: кто-то успел раньше вас. Здесь показано, как сейчас, — решите заново.', true);
    load(id);
    return true;
  }

  // A name no file of the project has yet: a taken one gets a number. ``from``: the number to begin with.
  function freeName(id, wanted, from = 1) {
    const taken = new Set(((st(id).data || {}).assets || []).map(a => a.asset.toLowerCase())), stem = wanted.slice(0, 70);
    for (let n = from; ; n++) { const name = n > 1 ? `${stem}-${n}` : stem; if (!taken.has(name.toLowerCase())) return name; }
  }

  // ---- assets -----------------------------------------------------------------------------------------

  function thumb(id, path, alt) {
    return IMAGE.test(path) ? el('img', { class: 'wb-thumb', src: fileUrl(id, path), alt, loading: 'lazy' })
      : el('span', { class: 'wb-thumb wb-thumb-file', 'aria-hidden': 'true' }, (fileName(path).split('.').pop() || 'файл').slice(0, 5));
  }

  // The kinds the owner tells files apart by; the first that takes the file wins.
  const FILE_KINDS = [['image', 'Картинки', 'картинка', IMAGE], ['model', 'Модели', 'модель', MODEL], ['video', 'Видео', 'видео', VIDEO], ['sound', 'Звук', 'звук', AUDIO],
    ['other', 'Прочее', 'файл', /./]];
  const fileKind = a => FILE_KINDS.find(k => k[3].test(a.file));
  // An id of a machine inside a name says nothing to a person; the words are kept.
  const human = name => name.replace(/[-_]?\b(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-)?[0-9a-f]{12,}\b/gi, '').replace(/[-_]+/g, ' ').trim() || name;
  // «walk-video», «walk-capture» and «walk-rig-2» are one piece of work: the name without its last word and number.
  function stem(name) {
    const words = name.replace(/-\d+$/, '').split('-');
    return words.length > 1 ? words.slice(0, -1).join('-') : words[0];
  }
  const lastTouch = a => (a.log && a.log.length ? a.log[a.log.length - 1] : { at: '', by: '' });

  // The files of a list as pieces of work, the latest first.
  function works(assets) {
    const byName = new Map();
    for (const a of assets) (byName.get(stem(a.asset)) || byName.set(stem(a.asset), []).get(stem(a.asset))).push(a);
    return [...byName].map(([name, files]) => {
      const last = files.map(lastTouch).reduce((x, y) => (y.at > x.at ? y : x));
      return { name: files.length > 1 ? human(name) : human(files[0].asset), stem: name, files, last };
    }).sort((x, y) => (y.last.at > x.last.at ? 1 : y.last.at < x.last.at ? -1 : 0));
  }

  // A frame of a video is read only when its tile comes into view.
  const inView = 'IntersectionObserver' in window ? new IntersectionObserver(seen => seen.filter(e => e.isIntersecting).forEach(e => {
    inView.unobserve(e.target);
    e.target.src = e.target.dataset.src;
  }), { rootMargin: '200px' }) : null;

  function cover(id, files) {
    const image = files.find(a => IMAGE.test(a.file)), video = files.find(a => VIDEO.test(a.file));
    if (image) return el('img', { src: `${fileUrl(id, image.file)}&small=320`, alt: '', loading: 'lazy' });
    if (video) {
      const node = el('video', { muted: true, playsinline: true, preload: 'metadata', tabindex: '-1', 'data-src': `${fileUrl(id, video.file)}#t=0.5` });
      if (inView) inView.observe(node); else node.src = node.dataset.src;
      return node;
    }
    return window.BBStubs.glyph({ model: 'viewport', sound: 'wave' }[fileKind(files[0])[0]] || 'form');
  }

  function openFile(id, a) {
    if (window.BBViewer) window.BBViewer.open({ projectId: projectOf(id), root: 'companion', path: a.file });
    else window.open(fileUrl(id, a.file), '_blank', 'noopener');
  }

  async function undo(id, asset) {
    try {
      await api(`${base(id)}/assets/${encodeURIComponent(asset.asset)}/undo`, { method: 'POST',
        body: JSON.stringify({ expected: asset.sha, generation: asset.generation }) });
      toast(`«${human(asset.asset)}»: вернулась прежняя версия.`);
      load(id);
    } catch (e) { if (!conflict(id, e)) toast(e.message, true); }
  }

  /** The file of the project has changed since it was taken: its new content becomes the next version of the same copy. */
  async function renew(id, asset) {
    try {
      await api(`${base(id)}/assets`, { method: 'POST', body: JSON.stringify({ asset: asset.asset, ...asset.behind }) });
      load(id);
    } catch (e) { if (!conflict(id, e)) toast(plain(e.message), true); }
  }

  /** Every copy that has fallen behind, one after another: a project brings dozens of them at once. */
  async function renewAll(id, assets, button) {
    const kept = [];
    button.disabled = true;
    for (const [n, a] of assets.entries()) {
      button.textContent = `Обновляю ${n + 1} из ${assets.length}…`;
      try { await api(`${base(id)}/assets`, { method: 'POST', body: JSON.stringify({ asset: a.asset, ...a.behind }) }); } catch (e) { kept.push(human(a.asset)); }
    }
    if (kept.length) toast(`Не обновились: ${kept.slice(0, 3).join(', ')}${kept.length > 3 ? ` и ещё ${kept.length - 3}` : ''}. Посмотрите их по одному.`, true);
    load(id);
  }

  function workTile(id, work) {
    const main = work.files.find(a => IMAGE.test(a.file)) || work.files.find(a => VIDEO.test(a.file)) || work.files[0];
    const words = work.files.map(a => fileKind(a)[2]);
    const part = (a, i) => (words.filter(w => w === words[i]).length > 1 ? `${words[i]} ${human(a.asset.slice(work.stem.length).replace(/^-/, '')) || ''}`.trim() : words[i]);
    const back = work.files.map((a, i) => [a, part(a, i)]).filter(([a]) => a.can_undo);
    const old = work.files.map((a, i) => [a, part(a, i)]).filter(([a]) => a.behind);
    return el('li', { class: 'wf-card', 'data-assets': work.files.map(a => a.asset).join(' ') },
      el.action({ class: 'wf-pic', 'aria-label': `Открыть «${work.name}»`, on: { click: () => openFile(id, main) } }, cover(id, work.files)),
      el('div', { class: 'wf-text' }, el('span', { class: 'wf-name' }, work.name),
        el('span', { class: 'wf-about' }, [work.files.length > 1 ? null : words[0], who(work.last.by), when(work.last.at)].filter(Boolean).join(', ')),
        work.files.length > 1 ? el('div', { class: 'wf-parts' }, work.files.map((a, i) => el.action({ class: 'pj-chip', title: `Открыть ${fileName(a.file)}`,
          on: { click: () => openFile(id, a) } }, part(a, i)))) : null,
        old.length ? el('div', { class: 'wf-old' }, el('span', {}, 'В проекте файл новее'), old.map(([a, word]) => el.action({ class: 'secondary small', 'data-act': 'renew',
          title: `Взять ${a.behind.path}. Прежняя версия останется, её можно вернуть`, on: { click: () => renew(id, a) } }, old.length > 1 ? `Обновить: ${word}` : 'Обновить'))) : null,
        back.length ? el('details', { class: 'wf-back' }, el('summary', {}, 'Прежняя версия'), back.map(([a, word]) => el.action({ class: 'secondary small', 'data-act': 'undo',
          title: 'Вернуть файл таким, каким он был до последнего изменения', on: { click: () => undo(id, a) } }, work.files.length > 1 ? `Вернуть: ${word}` : 'Вернуть'))) : null));
  }

  async function addFromProject(id, form) {
    const path = form.querySelector('[name=path]').value.trim().replace(/\\/g, '/');
    const name = form.querySelector('[name=asset]').value.trim() || assetName(path);
    if (!path) { toast('Впишите путь к файлу внутри папки проекта.', true); return; }
    try {
      await api(`${base(id)}/assets`, { method: 'POST', body: JSON.stringify({ asset: name, path }) });
      toast(`«${name}» взят в работу копией. Сам файл проекта не изменился.`);
      form.reset();
      load(id);
    } catch (e) {
      toast(e.status === 409 && !/не менялся/.test(e.message) ? `Имя «${name}» уже занято: назовите иначе.` : plain(e.message), true);
    }
  }

  // The file goes as it is, not inside JSON: a video or a recording is far too big for that.
  function uploadFile(id, name, file) {
    return api(`${base(id)}/assets/${encodeURIComponent(name)}/content?name=${encodeURIComponent(file.name)}`,
      { method: 'PUT', body: file, headers: { 'Content-Type': 'application/octet-stream' } });
  }

  /** A file of the computer becomes an asset under a name nobody has: the list here may be old or not read at all. */
  async function upload(id, file, fallback = 'file') {
    if (!file.size) throw new Error('Файл пуст.');
    if (file.size > UPLOAD_LIMIT) throw new Error('Файл больше 1 ГБ: положите его в папку проекта и добавьте оттуда.');
    for (let n = 1; ; n++) {
      try { return await uploadFile(id, freeName(id, assetName(file.name) || fallback, n), file); } catch (e) { if (e.status !== 409 || n > 20) throw new Error(plain(e.message)); }
    }
  }

  // Files of the computer, one or several at once: each is added as soon as it is chosen.
  function fromComputer(id) {
    const title = 'Добавить с компьютера', input = el.file({ multiple: true, hidden: true, 'data-add': 'computer' });
    const button = el.action({ class: 'secondary', on: { click: () => input.click() } }, title);
    input.addEventListener('change', async () => {
      const files = [...input.files];
      input.value = '';
      button.disabled = true;
      try {
        for (const file of files) {
          button.textContent = `Загружаю ${sizeOf(file.size)}…`;
          await upload(id, file);
        }
      } catch (e) { toast(e.message, true); } finally { button.disabled = false; button.textContent = title; }
      load(id);
    });
    return [button, input];
  }

  // On the screen of one tool: its own files — those its operations take, and those like what it makes. The rest of the
  // project's files is one line away, for a tool whose inputs say nothing about their kind — all of them are its own.
  function suiting(data) {
    const kinds = data.operations.flatMap(op => inputsOf(op).map(name => inputKind(op, name)));
    if (kinds.some(k => !k)) return () => true;
    const ext = f => (fileName(f).split('.').pop() || '').toLowerCase();
    const made = new Set(data.jobs.flatMap(j => Object.values(j.outputs || {}).map(o => ext(o.file))).filter(x => !['json', 'txt', 'zip'].includes(x)));
    return a => kinds.some(k => k.fits(a.file)) || made.has(ext(a.file));
  }

  const FEW = 12; // pieces of work shown before «Показать все»

  function assetsBox(id, data) {
    const s = st(id), suits = s.only ? suiting(data) : () => true;
    const own = data.assets.filter(suits), rest = data.assets.filter(a => !suits(a)), old = own.filter(a => a.behind);
    const grid = el('ul', { class: 'wf-grid' }), foot = el('div', { class: 'wf-foot' });
    const found = own.filter(a => fileKind(a)).length ? FILE_KINDS.filter(([kind]) => own.some(a => fileKind(a)[0] === kind)) : [];
    const draw = () => {
      const q = (s.find || '').trim().toLowerCase();
      const list = works(own.filter(a => (!s.kind || fileKind(a)[0] === s.kind) && (!q || `${a.asset} ${human(a.asset)} ${fileName(a.file)}`.toLowerCase().includes(q))));
      const shown = s.all || q ? list : list.slice(0, FEW);
      grid.replaceChildren(...shown.map(w => workTile(id, w)));
      foot.replaceChildren(...[own.length && !list.length ? el('span', { class: 'cx-muted' }, 'Ничего не нашлось.') : null,
        list.length > shown.length ? el.action({ class: 'secondary', on: { click: () => { s.all = true; draw(); } } }, `Показать все: ${list.length}`) : null,
        ...fromComputer(id)].filter(Boolean));
      kinds.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String((s.kind || '') === b.dataset.kind)));
    };
    const chip = (kind, title, n) => el.action({ class: 'pj-chip', 'data-kind': kind, on: { click: () => { s.kind = kind; draw(); } } }, `${title} ${n}`);
    const kinds = el('div', { class: 'wf-kinds' }, found.length > 1 ? [chip('', 'Все', own.length), ...found.map(([kind, title]) => chip(kind, title, own.filter(a => fileKind(a)[0] === kind).length))] : []);
    if (s.kind && !found.some(([kind]) => kind === s.kind)) s.kind = '';
    const find = own.length > FEW ? el.search({ placeholder: 'Найти файл', 'aria-label': 'Найти файл', value: s.find || '', on: { input: ev => { s.find = ev.target.value; draw(); } } }) : null;
    const fromProject = el('form', { class: 'wb-add', 'data-form': 'project', on: { submit: ev => { ev.preventDefault(); addFromProject(id, ev.target); } } },
      el('label', {}, 'Файл в папке проекта', el('input', { name: 'path', type: 'text', maxlength: '1000', placeholder: 'например: art/skin.png', autocomplete: 'off' })),
      el('label', {}, 'Как назвать', el('input', { name: 'asset', type: 'text', maxlength: '80', placeholder: 'по имени файла', autocomplete: 'off' })),
      el('button', { class: 'secondary', type: 'submit' }, 'Взять в работу'));
    draw();
    return el('section', { class: 'cx-block wb-box wb-assets' },
      el('div', { class: 'wf-head' }, el('h3', {}, s.only ? 'Файлы для этого инструмента' : 'Файлы в работе'), find),
      own.length ? el('p', { class: 'cx-muted wb-note' }, 'Копии, с которыми работают инструменты и агенты. Сами файлы проекта от этого не меняются.')
        : window.BBStubs.empty({ glyph: 'cards', title: 'Файлов в работе пока нет', about: rest.length ? 'Для этого инструмента ещё ничего не взяли.'
          : 'Возьмите картинку, модель, видео или запись: инструменты сделают из неё новую, а исходный файл останется нетронутым.' }),
      old.length > 1 ? el('div', { class: 'wf-old', 'data-old': '' }, el('span', {}, `В проекте новее: ${old.length}`), el.action({ class: 'secondary small',
        title: 'Прежние версии останутся, любую можно вернуть', on: { click: ev => renewAll(id, old, ev.currentTarget) } }, 'Обновить все')) : null,
      kinds, grid, foot,
      packsBox(id, data),
      rest.length ? el('details', { class: 'wb-more', 'data-rest': '' }, el('summary', {}, `Остальные файлы: ${rest.length}`), el('ul', { class: 'wf-grid' }, works(rest).map(w => workTile(id, w)))) : null,
      el('details', { class: 'wb-more' }, el('summary', {}, 'Взять файл из папки проекта'), fromProject));
  }

  // Files kept with the things of the project: every section opens and takes the same ones.
  const isPack = value => typeof value === 'string' && (value.startsWith('pack:') || value.startsWith('card:'));
  function packsBox(id, data) {
    const s = st(id), op = data.operations.find(o => o.id === s.op) || data.operations[0];
    if (!s.packs.length) return null;
    const open = f => window.BBViewer.open({ projectId: projectOf(id), ...window.BBPackages.place(f.path) });
    const take = (f, input) => { s.inputs[`${op.id}/${input}`] = f.ref; paint(id, true); s.root.querySelector('[data-slot="run"]').scrollIntoView({ block: 'nearest', behavior: 'smooth' }); };
    const box = el('details', { class: 'wb-more', 'data-packs': '', open: s.packsOpen }, el('summary', {}, `Файлы из карточек вещей: ${s.packs.length}`), el('ul', { class: 'wb-list' }, s.packs.map(f => {
      const input = op && inputFor(op, f);
      return el('li', { class: 'wb-asset', 'data-pack': f.ref }, f.kind === 'image' ? el('img', { class: 'wb-thumb', src: window.BBPackages.fileUrl(projectOf(id), f.path, 160), alt: '', loading: 'lazy' })
        : el('span', { class: 'wb-thumb wb-thumb-file', 'aria-hidden': 'true' }, (f.file.split('.').pop() || 'файл').slice(0, 5)),
      el('span', { class: 'wb-asset-name' }, window.BBPackages.title(f), el('small', {}, f.of || f.file)),
      el('span', { class: 'wb-acts' }, el.action({ class: 'secondary small', on: { click: () => open(f) } }, 'Посмотреть'),
        input ? el.action({ class: 'secondary small', title: `В операцию «${op.title}»: ${labelOf(op, input)}`, on: { click: () => take(f, input) } }, 'Взять') : null));
    })));
    box.addEventListener('toggle', () => { s.packsOpen = box.open; });
    return box;
  }

  // ---- an operation and its parameters -----------------------------------------------------------------

  // One field per property of the operation's JSON schema. Returns { node, read() } — read gives the value
  // to send, or undefined to leave the default; it throws a message when the field cannot be read.
  function paramField(name, spec, saved) {
    const kinds = (spec.anyOf || []).filter(v => v.type !== 'null'), free = kinds.length === 1 && kinds.length < spec.anyOf.length;
    if (free) spec = { ...kinds[0], ...spec };  // a value that may be left out: the same field, and empty is an answer
    const label = spec.title && spec.title.toLowerCase() !== name.replace(/_/g, ' ') ? spec.title : name;
    const start = saved !== undefined ? saved : spec.default;
    const range = [spec.minimum !== undefined ? `от ${spec.minimum}` : '', spec.maximum !== undefined ? `до ${spec.maximum}` : '',
      spec.description ? `· ${spec.description}` : ''].filter(Boolean).join(' ');
    const wrap = (input, hint) => el('label', { class: 'wb-param' }, el('span', {}, label, hint ? el('small', {}, hint) : null), input);
    // a choice of one (one engine for a slot) comes as `const`: still a list, so its title shows, not its id
    const choices = Array.isArray(spec.enum) ? spec.enum : spec.const !== undefined ? [spec.const] : null;
    if (choices) {
      const input = el('select', { name }, free ? el.option({ value: '' }, 'не выбрано') : null, choices.map(v => el.option({ value: String(v), selected: v === start },
        spec.enum_titles?.[v] || String(v))));
      return { node: wrap(input, spec.description), read: () => (free && input.selectedIndex === 0 ? undefined : choices.find(v => String(v) === input.value)) };
    }
    if (spec.type === 'boolean') {
      const input = el('input', { name, type: 'checkbox', checked: !!start });
      return { node: wrap(input), read: () => input.checked };
    }
    if (spec.type === 'integer' || spec.type === 'number') {
      const input = el('input', { name, type: 'number', min: spec.minimum, max: spec.maximum, step: spec.type === 'integer' ? '1' : 'any',
        value: start !== undefined && start !== null ? String(start) : '' });
      return { node: wrap(input, range), read: () => {
        if (input.value.trim() === '') return undefined;
        const n = Number(input.value);
        if (!Number.isFinite(n) || (spec.type === 'integer' && !Number.isInteger(n))) throw new Error(`«${label}»: нужно ${spec.type === 'integer' ? 'целое ' : ''}число`);
        return n;
      } };
    }
    if (spec.type === 'string' && /#\[0-9a-fA-F\]\{6\}/.test(spec.pattern || '')) {
      const input = el('input', { name, type: 'color', value: /^#[0-9a-fA-F]{6}$/.test(start || '') ? start : '#ff0000' });
      return { node: wrap(input), read: () => input.value };
    }
    if (spec.type === 'string') {
      const long = (spec.maxLength || 0) > 200;
      const input = long ? el('textarea', { name, rows: '3', maxlength: spec.maxLength }) : el('input', { name, type: 'text', maxlength: spec.maxLength });
      input.value = start !== undefined && start !== null ? String(start) : '';
      return { node: wrap(input, spec.description), read: () => (input.value === '' ? undefined : input.value) };
    }
    const input = el('textarea', { name, rows: '2', spellcheck: 'false' });
    input.value = start !== undefined && start !== null ? JSON.stringify(start) : '';
    return { node: wrap(input, ['значение в формате JSON', spec.description].filter(Boolean).join(' · ')), read: () => {
      if (input.value.trim() === '') return undefined;
      try { return JSON.parse(input.value); } catch (e) { throw new Error(`«${label}»: это не JSON`); }
    } };
  }

  async function run(id, op, fields) {
    const s = st(id);
    if (s.busy) return;
    const inputs = {}, params = {};
    try {
      for (const name of [...op.inputs, ...(op.optional || [])]) {
        const chosen = s.inputs[`${op.id}/${name}`];
        if (isPack(chosen)) { inputs[name] = chosen; continue; }
        const asset = s.data.assets.find(a => a.asset === chosen);
        if (!asset && (op.optional || []).includes(name)) continue;
        if (!asset) throw new Error(`Выберите файл: ${labelOf(op, name)}.`);
        inputs[name] = `${asset.asset}@${asset.sha}`;
      }
      for (const [name, field] of Object.entries(fields)) {
        const value = field.read();
        if (value !== undefined) params[name] = value;
        s.params[`${op.id}/${name}`] = value;
      }
    } catch (e) { toast(e.message, true); return; }
    // a paid engine spends the owner's money: its price is asked about before every run, never after
    const engine = op.params?.properties?.engine;
    const price = engine?.enum_paid?.[params.engine ?? engine.default];
    if (price && !window.confirm(`«${engine.enum_titles?.[params.engine] || params.engine}» — платный движок: ${price}. `
      + 'Деньги спишутся с вашего счёта в этом сервисе. Запустить?')) return;
    s.busy = true;
    try {
      await api(`${base(id)}/jobs`, { method: 'POST', body: JSON.stringify({ operation: op.id, version: op.version, inputs, params, key: s.key, ...(s.thing?.id?.startsWith('t-') ? { thing: s.thing.id } : {}) }) });
      s.key = newKey(); // the next click is a new job; a repeated click before this line was the same one
      toast(`«${op.title}» запущена.`);
    } catch (e) { toast(plain(e.message), true); }
    s.busy = false;
    load(id);
  }

  // The file for one input, taken from the computer in one step: it is added to the project's files and chosen.
  function uploadFor(id, op, name, kind, fields) {
    const s = st(id);
    const title = `Взять ${kind.word} с компьютера`;
    const input = el.file({ hidden: true, 'data-upload': name, accept: kind.accept });
    const button = el.action({ class: 'secondary small', disabled: !!s.uploading,
      on: { click: () => { if (!s.uploading) input.click(); } } },
      s.uploading ? 'Загружаю…' : title);
    input.addEventListener('change', async () => {
      const file = input.files[0];
      input.value = '';
      if (!file || s.uploading) return;
      s.uploading = true;
      button.disabled = true;
      button.textContent = `Загружаю ${sizeOf(file.size)}…`;
      try {
        const asset = await upload(id, file, name);
        for (const [field, control] of Object.entries(fields)) {
          try { s.params[`${op.id}/${field}`] = control.read(); } catch (_) { /* unchanged */ }
        }
        s.inputs[`${op.id}/${name}`] = asset.asset;
        s.shape = ''; // the lists of the form are drawn anew with the file chosen
      } catch (e) {
        toast(e.message, true);
        return;
      } finally {
        s.uploading = false;
        button.disabled = false;
        button.textContent = title;
      }
      await load(id);
    });
    return el('span', { class: 'wb-acts' }, button, input);
  }

  function runBox(id, data) {
    const s = st(id);
    const head = el('h3', {}, 'Сделать что-то с файлом');
    if (!data.operations.length) return el('section', { class: 'cx-block wb-box wb-run' }, head,
      el('p', { class: 'cx-muted' }, 'Инструментов пока нет.'));
    if (!data.operations.some(o => o.id === s.op)) s.op = data.operations[0].id;
    if (!s.key) s.key = newKey();
    const op = data.operations.find(o => o.id === s.op);
    const pick = el('select', { 'aria-label': 'Операция', 'data-act': 'operation' },
      data.operations.map(o => el.option({ value: o.id, selected: o.id === s.op }, o.title)));
    pick.addEventListener('change', () => { s.op = pick.value; s.key = newKey(); paint(id, true); });
    const props = (op.params && op.params.properties) || {};
    const fields = {};
    const inputs = inputsOf(op).map(name => {
      const key = `${op.id}/${name}`, kind = inputKind(op, name);
      const packs = s.packs.filter(f => (kind || roleList(op, name).length ? suits(op, name, f) : true)), given = s.inputs[key];
      if (!isPack(given) && !data.assets.some(a => a.asset === given)) delete s.inputs[key];
      const option = a => el.option({ value: a.asset, selected: a.asset === s.inputs[key] }, a.behind ? `${human(a.asset)} (в проекте новее)` : human(a.asset));
      const fit = kind ? data.assets.filter(a => kind.fits(a.file)) : data.assets, other = kind ? data.assets.filter(a => !kind.fits(a.file)) : [];
      const select = el('select', { name: `in:${name}` }, el.option({ value: '' }, '— выберите файл —'),
        fit.map(option),
        packs.length ? el('optgroup', { label: 'из карточек вещей' }, packs.map(f => el.option({ value: f.ref, selected: f.ref === given }, window.BBPackages.title(f)))) : null,
        isPack(given) && !packs.some(f => f.ref === given) ? el.option({ value: given, selected: true }, `из карточки вещи: ${given.split('/').pop()}`) : null,  // of a version that is not in force
        other.length ? el('optgroup', { label: 'другие файлы' }, other.map(option)) : null);
      select.addEventListener('change', () => { s.inputs[key] = select.value; });
      const label = labelOf(op, name), spare = (op.optional || []).includes(name) && !/необязательно/.test(label);
      const field = el('label', { class: 'wb-param' }, el('span', {}, label + (spare ? ' (необязательно)' : '')), select);
      return kind ? el('div', { class: 'wb-in' }, field, uploadFor(id, op, name, kind, fields)) : field;
    });
    for (const [name, spec] of Object.entries(props)) {
      if (spec.studio_context === 'project' && projectOf(id)) {
        const project = projectOf(id);
        const title = window.BBConnected?.row?.(project)?.name || project;
        fields[name] = { node: el('div', { class: 'wb-param' }, el('span', {}, spec.title), el('strong', {}, title)), read: () => project };
      } else fields[name] = paramField(name, spec, s.params[`${op.id}/${name}`]);
    }
    // fields the chosen engine does not read are not shown: they would promise what will not happen
    const idle = props.engine?.enum_idle, engine = fields.engine?.node.querySelector('select');
    const fit = () => { for (const [name, field] of Object.entries(fields)) field.node.hidden = (idle[engine.value] || []).includes(name); };
    if (idle && engine) { engine.addEventListener('change', fit); fit(); }
    const go = el('button', { class: 'primary', type: 'submit', 'data-act': 'run',
      disabled: !!op.problem || (!data.assets.length && !s.packs.length && op.inputs.length > 0) }, 'Запустить');
    const files = inputs.length ? el('div', { class: 'wb-fields' }, inputs) : null;
    const settings = Object.keys(fields).length ? el('div', { class: 'wb-fields' }, Object.values(fields).map(f => f.node)) : null;
    const form = el('form', { class: 'wb-form', on: { submit: ev => { ev.preventDefault(); run(id, op, fields); } } },
      op.inputs.length ? [files, settings] : [settings, files],  // when no file is needed, the words come first
      el('div', { class: 'wb-acts' }, go,
        el('span', { class: 'cx-muted' }, op.derives ? 'Результат появится ниже: его можно открыть и сохранить. Исходный файл не изменяется.'
          : 'Результат появится ниже. Файл изменится, только когда вы нажмёте «Применить».')));
    return el('section', { class: 'cx-block wb-box wb-run' }, head,
      data.operations.length > 1 ? el('label', { class: 'wb-param wb-op' }, el('span', {}, 'что сделать'), pick)
        : el('h3', { class: 'wb-only' }, op.title),  // one thing to do: nothing to choose
      op.about ? el('p', { class: 'wb-about' }, op.about) : null,
      op.problem ? el('div', { class: 'cx-warn wb-problem', role: 'status' }, `Сейчас не запустить. ${op.problem}`) : null,
      s.thing ? el('p', { class: 'wb-for' }, 'Для вещи ', el('b', {}, s.thing.name), el.action({ class: 'pk-link', title: 'Запускать без вещи',
        on: { click: () => { s.thing = null; paint(id, true); } } }, 'убрать')) : null,
      form,
      op.outputs && op.outputs.length ? el('p', { class: 'cx-muted wb-note' }, `Что получится: ${op.outputs.map(o => labelOf(op, o)).join(', ')}`
        + (op.extra_outputs && op.extra_outputs.length ? `; бывает ещё ${op.extra_outputs.map(o => labelOf(op, o)).join(', ')}` : '') + '.') : null);
  }

  // ---- jobs -------------------------------------------------------------------------------------------

  async function applyOutput(id, job, output, select) {
    const asset = st(id).data.assets.find(a => a.asset === select.value);
    if (!asset) { toast('Выберите файл, к которому применить результат.', true); return; }
    try {
      await api(`${base(id)}/assets/${encodeURIComponent(asset.asset)}/apply`, { method: 'POST',
        body: JSON.stringify({ job: job.id, output, expected: asset.sha, generation: asset.generation }) });
      toast(`Применено к «${asset.asset}». Вернуть можно кнопкой «Отменить последнее применение».`);
      load(id);
    } catch (e) { if (!conflict(id, e)) toast(e.message, true); }
  }

  async function cancel(id, job) {
    try { await api(`${base(id)}/jobs/${job.id}/cancel`, { method: 'POST' }); } catch (e) { toast(e.message, true); }
    load(id);
  }

  // A text result can be read right in the panel: loaded when the owner opens it, shown as text only.
  function textPeek(id, path) {
    const body = el('pre', { class: 'wb-text' }, 'Читаю…');
    const box = el('details', { class: 'wb-peek' }, el('summary', {}, 'Показать текст'), body);
    let asked = false;
    box.addEventListener('toggle', async () => {
      if (!box.open || asked) return;
      asked = true;
      try {
        const res = await fetch(fileUrl(id, path));
        if (!res.ok) throw new Error(res.statusText || 'не прочитан');
        const text = await res.text();
        body.textContent = text.length > TEXT_PEEK ? `${text.slice(0, TEXT_PEEK)}\n… показано начало; весь текст — по кнопке «Открыть»` : (text || '(пусто)');
      } catch (e) { body.textContent = `Текст не прочитан: ${e.message}`; asked = false; }
    });
    return box;
  }

  // Results of an operation that makes new files from the input (frames of a video, the text of a recording):
  // there is nothing to apply them to — they are opened and saved.
  function derivedRow(id, job, name, produced, op) {
    const path = `jobs/${job.id}/${produced.file}`;
    const url = fileUrl(id, path);
    const isText = /\.(txt|json)$/i.test(produced.file) && produced.size <= 1048576;
    const isAudio = AUDIO.test(produced.file);
    return el('li', { class: 'wb-output wb-derived', 'data-output': name },
      el('a', { href: url, target: '_blank', rel: 'noopener', title: 'Открыть результат' }, thumb(id, path, name)),
      el('span', { class: 'wb-asset-name' }, labelOf(op, name), el('small', {}, `${fileName(produced.file)}, ${sizeOf(produced.size)}`)),
      el('span', { class: 'wb-acts' },
        el('a', { class: 'wb-link', href: url, target: '_blank', rel: 'noopener', 'data-act': 'open' }, 'Открыть'),
        el('a', { class: 'wb-link', href: url, download: fileName(produced.file), 'data-act': 'save' }, 'Сохранить'),
        el.action({ class: 'secondary small', 'data-act': 'keep',
          title: 'Файл появится среди файлов в работе, и его можно взять в другой инструмент',
          on: { click: () => keep(id, job, name, produced) } }, 'Оставить в проекте')),
      isText ? textPeek(id, path) : null,
      isAudio ? el('audio', { class: 'wb-audio', controls: true, preload: 'none', src: url, 'aria-label': `Прослушать «${labelOf(op, name)}»` }) : null);
  }

  // The output becomes a new asset named after its file, like a file the owner adds; a taken name gets a number.
  async function keep(id, job, name, produced) {
    const asset = freeName(id, assetName(produced.file) || name);
    try {
      const kept = await api(`${base(id)}/jobs/${job.id}/keep`, { method: 'POST', body: JSON.stringify({ output: name, asset }) });
      const warning = kept.resource_warning?.message;
      toast(`«${human(asset)}» теперь среди файлов в работе.` + (warning ? ' К карточке не привязан. ' + warning : ''), Boolean(warning));
      load(id);
    } catch (e) { toast(e.message, true); }
  }

  function outputRow(id, job, name, produced, data) {
    const s = st(id);
    const op = data.operations.find(o => o.id === job.operation);
    if (job.derives ?? op?.derives) return derivedRow(id, job, name, produced, op);
    const path = `jobs/${job.id}/${produced.file}`;
    const key = `${job.id}/${name}`;
    // The usual wish: the result replaces the asset it was made from — offered only when it is a file of the same kind.
    const ext = path => (fileName(path).split('.').pop() || '').toLowerCase();
    const first = job.inputs && data.assets.find(a => a.asset === (Object.values(job.inputs)[0] || {}).asset);
    const guess = s.applyTo[key] || (first && ext(first.file) === ext(produced.file) ? first.asset : '');
    const select = el('select', { 'aria-label': `К какому файлу применить «${name}»` }, el.option({ value: '' }, '— к какому файлу —'),
      data.assets.map(a => el.option({ value: a.asset, selected: a.asset === guess }, human(a.asset))));
    select.addEventListener('change', () => { s.applyTo[key] = select.value; });
    const applied = (job.applied || []).filter(x => x.sha === produced.sha).map(x => x.asset);
    return el('li', { class: 'wb-output', 'data-output': name },
      el('a', { href: fileUrl(id, path), target: '_blank', rel: 'noopener', title: 'Открыть результат' }, thumb(id, path, name)),
      el('span', { class: 'wb-asset-name' }, labelOf(op, name), el('small', {}, `${fileName(produced.file)}, ${sizeOf(produced.size)}`
        + (applied.length ? `, применено к: ${applied.map(human).join(', ')}` : ''))),
      data.assets.length ? el('span', { class: 'wb-acts' }, select,
        el('button', { class: 'secondary small', type: 'button', 'data-act': 'apply', on: { click: () => applyOutput(id, job, name, select) } }, 'Применить'))
        : null);
  }

  function jobRow(id, job, data) {
    const op = data.operations.find(o => o.id === job.operation);
    // New files made from the input are simply ready: there is no preview to decide about.
    const [word, look] = job.status === 'preview' && (job.derives ?? op?.derives) ? ['готово', 'done'] : (STATUS[job.status] || [job.status, 'backlog']);
    const progress = job.progress || {};
    const live = job.status === 'queued' || job.status === 'running';
    const percent = typeof progress.fraction === 'number' && !progress.waiting ? `${Math.round(progress.fraction * 100)} %` : '';
    return el('li', { class: 'wb-job', 'data-job': job.id, 'data-status': job.status },
      el('div', { class: 'wb-job-head' },
        el('span', { class: `task-badge ${look}` }, word),
        el('span', { class: 'wb-job-title' }, job.operation_title || job.operation),
        el('span', { class: 'cx-muted' }, [who(job.by), when(job.at)].filter(Boolean).join(', ')),
        window.BBFeedback && document.documentElement.dataset.publicGateway !== 'true' && document.documentElement.dataset.mobileDevice !== 'true'
          ? el.action({ class: 'secondary small', on: { click: () => window.BBFeedback.open(projectOf(id), { job_id: job.id, operation_id: job.operation }) } }, 'В Курилку') : null,
        job.status === 'queued' ? window.BBHeavy.hurry(projectOf(id), job.id, progress.waiting, e => { if (e) toast(e.message, true); load(id); }) : null,
        live ? el('button', { class: 'secondary small', type: 'button', 'data-act': 'cancel', on: { click: () => cancel(id, job) } }, 'Остановить') : null),
      live && (percent || progress.text) ? el('div', { class: 'cx-muted wb-progress' }, [percent, progress.text].filter(Boolean).join(', ')) : null,
      // The last word of a finished operation («Готово: плитка 2048×2048, шов не виден») stays with its results.
      job.status === 'preview' && progress.fraction === 1 && progress.text ? el('div', { class: 'cx-muted wb-progress wb-verdict' }, progress.text) : null,
      job.error ? el('div', { class: 'cx-warn wb-error' }, job.error) : null,
      job.status === 'uncertain' ? el('div', { class: 'cx-muted' }, 'Повторять нельзя: работа могла остаться во внешней программе. Проверьте её там.') : null,
      job.status === 'preview' ? el('ul', { class: 'wb-list wb-outputs' },
        Object.entries(job.outputs || {}).map(([name, produced]) => outputRow(id, job, name, produced, data))) : null,
      job.status === 'preview' && op && op.roles ? packRow(id, job) : null);
  }

  // The results of an operation that makes files of a thing go into its card from here; where they already are is said.
  function packRow(id, job) {
    const made = new Set(Object.values(job.outputs || {}).map(o => o.sha)), projectId = projectOf(id);
    const held = [...new Map(st(id).packs.filter(f => made.has(f.sha)).map(f => [f.thing, f])).values()];
    return el('div', { class: 'wb-acts wb-pack' }, held.map(f => el.action({ class: 'pk-link', on: { click: () => window.BBConnected.openThing(projectId, f.thing) } },
      `В карточке: ${f.name}, версия ${f.version}`)),
    el.action({ class: 'secondary small', 'data-act': 'pack', on: { click: () => window.BBPackages.save({ projectId, sources: [{ from: `job:${job.id}` }] }) } },
      held.length ? 'Сохранить ещё раз' : 'В карточку вещи'));
  }

  // A job drawn as it is now keeps its row: a take being listened to goes on, an opened text stays open.
  function paintJobs(id, data, host) {
    const s = st(id), had = s.rows || new Map(), assets = JSON.stringify([data.assets.map(a => [a.asset, a.file]), s.packs.map(f => f.ref)]);
    const shown = data.jobs.slice(0, s.only || s.allJobs ? 10 : 3); // beside the files of the project the last few are enough
    s.rows = new Map(shown.map(j => {
      const said = JSON.stringify([j, (data.operations.find(o => o.id === j.operation) || {}).labels]) + assets, old = had.get(j.id);
      return [j.id, old && old.said === said ? old : { said, node: jobRow(id, j, data) }];
    }));
    const ids = rows => [...rows.keys()].join(' ');
    if (shown.length && ids(had) === ids(s.rows) && [...had.values()].every(row => host.contains(row.node))) {
      for (const [job, row] of s.rows) if (row !== had.get(job)) had.get(job).node.replaceWith(row.node);
      return;
    }
    host.replaceChildren(el('section', { class: 'cx-block wb-box wb-jobs' }, el('h3', {}, 'Что сделали инструменты'),
      shown.length ? el('ul', { class: 'wb-list' }, shown.map(j => s.rows.get(j.id).node))
        : el('p', { class: 'cx-muted' }, 'Пока ничего: запустите инструмент, и результат появится здесь.'),
      data.jobs.length > shown.length ? (shown.length < 10 ? el.action({ class: 'secondary', on: { click: () => { s.allJobs = true; paintJobs(id, data, host); } } }, 'Показать прошлые')
        : el('p', { class: 'cx-muted wb-note' }, `Показаны последние ${shown.length} из ${data.jobs.length}.`)) : null));
  }

  // ---- the panel ----------------------------------------------------------------------------------------

  // Every part is redrawn only when what it is built from changed, so a refresh does not take the text out from under
  // the owner's hands and does not close what they opened.
  function paint(id, force) {
    const s = st(id);
    if (!s.root) return;
    if (s.error) { s.root.replaceChildren(el('div', { class: 'cx-warn' }, `Файлы не прочитаны: ${s.error}`)); s.shape = ''; return; }
    if (!s.data) { s.root.replaceChildren(el('p', { class: 'cx-muted', role: 'status' }, 'Читаю файлы…')); s.shape = ''; return; }
    const data = s.data;
    const packs = s.packs.map(f => f.ref);
    const shape = JSON.stringify([data.operations.map(o => [o.id, o.version]), data.assets.map(a => [a.asset, a.sha]), packs, s.op]);
    const slot = name => s.root.querySelector(`:scope > [data-slot="${name}"]`);
    if (!slot('assets')) {
      // the screen of one tool begins with what to do and what came of it; its files follow
      s.root.replaceChildren(...(s.only ? ['run', 'jobs', 'assets', 'errors'] : ['assets', 'jobs', 'run', 'errors']).map(name => el('div', { 'data-slot': name })));
      s.shape = s.assetsShape = '';
    }
    const assetsShape = JSON.stringify([data.assets, packs, s.op, s.only && data.operations.map(o => o.id), s.only && data.jobs.map(j => Object.values(j.outputs || {}).map(o => o.file))]);
    const typing = slot('assets').contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
    if (force || (!typing && assetsShape !== s.assetsShape)) { slot('assets').replaceChildren(assetsBox(id, data)); s.assetsShape = assetsShape; }
    if (force || shape !== s.shape) { slot('run').replaceChildren(runBox(id, data)); s.shape = shape; }
    paintJobs(id, data, slot('jobs'));
    const failed = Object.entries(data.load_errors || {});
    slot('errors').replaceChildren(failed.length ? el('p', { class: 'cx-muted wb-note' },
      `Не загрузились инструменты: ${failed.map(([name, why]) => `${name.split('.').pop()} (${why})`).join('; ')}`) : '');
    // A finished job waits for the owner only when its result is something to apply, not new files to open.
    const derived = new Set(data.operations.filter(o => o.derives).map(o => o.id));
    if (s.paintTab) s.paintTab({ previews: data.jobs.filter(j => j.status === 'preview' && !(j.applied || []).length && !derived.has(j.operation)).length,
      live: data.jobs.filter(j => j.status === 'queued' || j.status === 'running').length, assets: data.assets.length });
  }

  async function load(id) {
    const s = st(id);
    clearTimeout(s.timer);
    if (!s.root || !s.root.isConnected) return;
    try {
      const prefix = s.capability ? `/capabilities/${encodeURIComponent(s.capability)}` : '';
      const [data, packs] = await Promise.all([api(`${base(id)}${prefix}/workbench`), window.BBPackages.list(projectOf(id)).catch(() => s.packs)]);
      s.packs = s.thing?.sources?.length ? [...packs.filter(f => f.state !== 'source'), ...s.thing.sources] : packs;
      if (s.only) {
        // in the order the workbench lists them, not the order their packs happened to load
        data.operations = s.only.map(op => data.operations.find(o => o.id === op)).filter(Boolean);
        data.jobs = data.jobs.filter(j => s.only.includes(j.operation));
      }
      s.data = data;
      s.error = null;
    } catch (e) { s.error = e.message; }
    paint(id);
    const live = s.data && s.data.jobs.some(j => j.status === 'queued' || j.status === 'running');
    if (live && !s.error) s.timer = setTimeout(() => { if (document.hidden) s.timer = setTimeout(() => load(id), POLL_MS); else load(id); }, POLL_MS);
  }

  // ``tool``: {id, operations} — the panel of that workbench only; ``open(root.dataset.key)`` loads it.
  // ``thing``: {id, name} — for which thing of the project the work is done; its card is offered for the result.
  function panel({ projectId, paintTab, tool, capability, operation, inputs, thing }) {
    const key = tool ? `${projectId}#${tool.id}` : projectId;
    const s = st(key);
    clearTimeout(s.timer);
    s.root = el('div', { class: 'wb', 'data-project': projectId, 'data-key': key });
    s.capability = capability;
    s.paintTab = paintTab || null;
    s.only = tool ? [...tool.operations] : null;
    if (thing !== undefined) {
      if (s.thing?.id !== thing?.id) { s.inputs = {}; s.key = null; }
      s.thing = thing;
    }
    if (operation && (!s.only || s.only.includes(operation))) {
      s.op = operation; s.key = null;
      for (const [name, asset] of Object.entries(inputs || {})) if (typeof asset === 'string') s.inputs[`${operation}/${name}`] = asset;
    }
    s.shape = '';
    paint(key);
    return s.root;
  }

  const libraries = {}; // project id -> { open, all }: the page is redrawn under his hands, the library stays as he left it

  function capabilities(projectId) {
    const kept = libraries[projectId] = libraries[projectId] || { open: false, all: false };
    const path = base(projectId) + '/capabilities';
    const rows = el('div', {});
    const moreWrap = el('div', { class: 'wb-cap-more' });
    const detail = el('div', {});
    const status = el('p', { class: 'cx-muted', role: 'status' });
    const picker = el.file({ accept: '.json,application/json' });
    const filter = el.search({ 'aria-label': 'Найти возможность', placeholder: 'Название или ID' });
    const summaryCount = el('span', { class: 'cx-muted wb-cap-summary-meta' }, '');
    const summary = el('summary', { class: 'wb-cap-summary' },
      el('span', { class: 'wb-cap-summary-title' }, 'Библиотека возможностей'),
      summaryCount);
    const controls = el('div', { class: 'wb-cap-controls' },
      filter,
      el('label', { class: 'wb-cap-import' }, ' Импорт манифеста JSON ', picker));
    const node = el('details', { class: 'cx-block wb-cap-disclosure', 'data-capability-library': '' },
      summary, el('div', { class: 'wb-cap-body' }, controls, status, rows, moreWrap, detail));
    let entries = [], revision = 0, selection = 0;
    node.open = kept.open;
    node.addEventListener('toggle', () => { kept.open = node.open; });

    function updateSummary() {
      const approvedCount = entries.filter(row => !!row.approved_version).length;
      summaryCount.textContent = entries.length ? ` · подключено: ${approvedCount} из ${entries.length}` : '';
    }

    function display() {
      updateSummary();
      const term = filter.value.trim().toLocaleLowerCase();
      const matches = entries.filter(row => [row.id, row.title, row.summary].join(' ').toLocaleLowerCase().includes(term));
      const approvedMatches = matches.filter(row => !!row.approved_version);
      const visible = term || kept.all ? matches : approvedMatches;
      const hiddenCount = matches.length - visible.length;
      rows.replaceChildren(...visible.map(row => {
        const url = path + '/' + encodeURIComponent(row.id);
        const approved = row.version === row.approved_version;
        const button = (label, action, disabled = false) => el.action({ class: 'secondary small', disabled,
          on: { click: async event => {
            const control = event.currentTarget;
            control.disabled = true;
            try { await action(); } catch (e) { status.textContent = e.message; }
            finally { control.disabled = disabled; }
          } } }, label);
        const access = async enabled => {
          try {
            await api(url, { method: 'PUT', body: JSON.stringify({ version: row.version, expected: row.approved_version, enabled }) });
          } finally { await open(); }
        };
        return el('section', { class: 'cx-block', 'data-capability': row.id },
          el('h4', {}, row.title), el('p', {}, row.summary),
          el('p', { class: 'cx-muted' }, [row.id, 'v' + row.version, row.source,
            row.kind === 'skill' ? 'инструкция' : 'операция', approved ? 'разрешено' :
            (row.approved_version ? 'ранее разрешена v' + row.approved_version : 'доступ закрыт')].join(' · ')),
          row.problem ? el('p', { class: 'cx-warn' }, row.problem) : null,
          el('div', { class: 'wb-acts' },
            button('Инструкция', async () => {
              const token = ++selection;
              const info = await api(url);
              if (token === selection) detail.replaceChildren(el('h4', {}, info.title), el('pre', { class: 'wb-text' }, info.instruction));
            }),
            !approved ? button('Разрешить проекту', () => access(true), !!row.problem) : null,
            row.approved_version ? button('Отозвать', () => access(false)) : null,
            approved && !row.problem && row.kind === 'operation' ? button('Открыть мастерскую', () => {
              selection++;
              const view = panel({ projectId, capability: row.id, tool: { id: 'cap-' + row.id, operations: [row.id] } });
              detail.replaceChildren(view);
              return load(view.dataset.key);
            }) : null));
      }));
      if (!matches.length) {
        rows.append(el('p', { class: 'cx-muted' }, 'Возможностей по этому запросу нет.'));
        moreWrap.replaceChildren();
        return;
      }
      if (!term && hiddenCount > 0) {
        if (!approvedMatches.length) rows.append(el('p', { class: 'cx-muted' }, 'Подключённых возможностей пока нет.'));
        moreWrap.replaceChildren(el.action({ class: 'secondary small', 'data-cap-toggle': 'all',
          on: { click: () => { kept.all = true; display(); } } },
        approvedMatches.length ? `Показать ещё доступные (${hiddenCount})` : `Показать все доступные (${matches.length})`));
      } else if (!term && kept.all && approvedMatches.length < matches.length) {
        moreWrap.replaceChildren(el.action({ class: 'secondary small', 'data-cap-toggle': 'hide',
          on: { click: () => { kept.all = false; display(); } } }, 'Скрыть неподключённые'));
      } else {
        moreWrap.replaceChildren();
      }
    }

    async function open() {
      const token = ++revision;
      selection++;
      detail.replaceChildren();
      try {
        const items = await api(path);
        if (token !== revision) return;
        entries = items;
        status.textContent = '';
        display();
      } catch (e) {
        if (token === revision) { entries = []; updateSummary(); rows.replaceChildren(); moreWrap.replaceChildren(); status.textContent = e.message; }
      }
    }
    filter.addEventListener('input', display);
    picker.addEventListener('change', async () => {
      const file = picker.files[0];
      if (!file) return;
      picker.disabled = true;
      try {
        if (file.size > 131072) throw new Error('Манифест должен помещаться в 128 КиБ.');
        const added = await api('/api/capabilities/import', { method: 'POST', body: JSON.stringify(JSON.parse(await file.text())) });
        kept.all = true;
        node.open = true;
        await open();
        status.textContent = 'Добавлено ' + added.id + ' v' + added.version;
      } catch (e) { status.textContent = e.message; }
      finally { picker.disabled = false; picker.value = ''; }
    });
    return { node, open };
  }

  window.addEventListener('bb-package-saved', ev => Object.keys(projects).filter(id => projectOf(id) === ev.detail.projectId).forEach(load));

  window.BBWorkbench = { panel, open: load, capabilities, inputFor, fill, upload };
})();
