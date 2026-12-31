// V-140, О1: the card of a thing — what it looks like (a live model, pictures, sound) and everything known about
// it, by groups of fields. The fields are data of the server (catalog/cards.json and the project's own), so this
// screen names none of them. conveyor.js keeps one of these per panel and puts its parts into the page of a thing:
// the parts live between redraws, so an open model is not loaded again on every click.
(function () {
  'use strict';

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const counted = (n, one, few, many) => `${n} ${window.BBWords.plural(n, one, few, many)}`;
  const ru = n => String(n).replace('.', ',');
  const size = b => b >= 1048576 ? `${ru((b / 1048576).toFixed(b < 10485760 ? 1 : 0))} МБ` : `${Math.max(1, Math.round(b / 1024))} КБ`;
  const nameOf = path => String(path).split('/').pop();
  const extOf = path => (/\.[^.]+$/.exec(nameOf(path).toLowerCase()) || [''])[0];
  const who = by => by === 'owner' ? 'вы' : String(by || '').replace(/^agent:/, '');
  const when = at => { const d = new Date(at); return !at || isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };
  const here = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
  const MODEL_AUTO = (here ? 100 : 8) * 1048576;   // a heavier model waits for a click
  const LONG = 340, ITEMS = 6, CHIPS = 12;
  const SHOWN = ['model', 'image', 'audio', 'video'];
  const TYPES = [['text', 'Строка'], ['long', 'Текст'], ['number', 'Число'], ['list', 'Список'], ['size3', 'Размер: ширина, глубина, высота'],
    ['table', 'Таблица'], ['relation', 'Другие вещи']];
  const KIND_WORD = { model: '3D', audio: 'звук', video: 'видео' };

  function create(options) {
    // ``options.bare``: only the fields are wanted — the page around shows the thing itself (the tool «Досье»); ``options.aside`` — the ids
    // of the fields it shows in its own way.
    const S = { ...options, name: null, data: null, error: null, at: null, stage: null, edit: null, adding: false, own: false, look: false,
      open: {}, more: new Set(), busy: false, turn: 0 };
    const view = document.createElement('section'), fields = document.createElement('section');
    view.className = 'tc-view'; fields.className = 'tc-fields';
    view.setAttribute('aria-label', 'Как выглядит'); fields.setAttribute('aria-label', 'Карточка');

    const base = `/api/connected/${encodeURIComponent(S.projectId)}`;
    const fileUrl = (path, small) => window.BBPackages.fileUrl(S.projectId, path, small);
    async function api(path, body, method) {
      const r = await fetch(`${base}/conveyor${path}`, body === undefined && !method ? {} : { method: method || 'POST',
        headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) });
      const data = await r.json().catch(() => null);
      if (r.ok) return data;
      const error = new Error(data && typeof data.detail === 'string' ? data.detail : `Сервер ответил ${r.status}`);
      error.status = r.status;
      throw error;
    }

    // ---------- reading ----------

    /** ``known`` — the card, when the page has just read it. */
    async function open(name, known = null) {
      if (name !== S.name) {
        Object.assign(S, { name, data: null, error: null, at: null, edit: null, adding: false, own: false, look: false, busy: null, more: new Set() });
        dropStage();
        view.innerHTML = ''; fields.innerHTML = '<div class="cv-empty">Читаю карточку…</div>';
      }
      const turn = ++S.turn;
      try {
        const data = known || await api(`/card?name=${encodeURIComponent(name)}`);
        if (turn !== S.turn) return;
        const before = JSON.stringify((S.data || {}).media);
        S.data = data; S.error = null;
        if (!S.bare && JSON.stringify(data.media) !== before) drawView();
        if (!writing()) drawFields();
      } catch (e) {
        if (turn !== S.turn) return;
        S.error = e.message;
        fields.innerHTML = `<div class="cv-empty">Карточка не прочиталась: ${esc(e.message)}</div>`;
      }
      if (S.onRead) S.onRead(S.data);
    }

    /** An open field, or words in the form of a field of his own or of another look: they are not redrawn and not left silently. */
    const writing = () => Boolean(S.edit) || [...fields.querySelectorAll('[data-form="own"] input, [data-form="look"] input')].some(i => i.value.trim());

    // ---------- how it looks ----------

    const shown = () => ((S.data || {}).media || []).filter(m => SHOWN.includes(m.kind));

    function firstItem(items) {
      const cover = S.data.cover && items.find(m => m.path === S.data.cover);
      const model = items.find(m => m.kind === 'model');
      return (model && model.size <= MODEL_AUTO && model) || cover || items.find(m => m.kind === 'image') || model || items[0] || null;
    }

    function dropStage() {
      S.loading = null;
      if (S.stage) { S.stage.dispose(); S.stage = null; }
    }

    function drawView() {
      const items = shown();
      dropStage();
      if (!items.length) {
        view.innerHTML = '<div class="tc-none">Картинок и моделей пока нет. Они появятся здесь, когда на каком-нибудь шаге сдадут файлы.</div>';
        return;
      }
      if (!S.at || !items.some(m => m.path === S.at)) S.at = firstItem(items).path;
      view.innerHTML = `<div class="tc-stage"></div><div class="tc-cap"></div>
        ${items.length > 1 ? `<div class="tc-strip" role="group" aria-label="Файлы вещи">${items.map(thumb).join('')}</div>` : ''}`;
      show();
    }

    function thumb(m) {
      const inner = m.kind === 'image' ? `<img src="${esc(fileUrl(m.path, 160))}" alt="" loading="lazy" decoding="async">`
        : `<span class="tc-th-w">${KIND_WORD[m.kind]}<small>${esc(extOf(m.path).slice(1))}</small></span>`;
      return `<button type="button" class="tc-th ${m.kind}" data-show="${esc(m.path)}" aria-pressed="false"
        title="${esc(m.title)}: ${esc(nameOf(m.path))}">${inner}</button>`;
    }

    function show(force) {
      const m = shown().find(x => x.path === S.at);
      const stage = view.querySelector('.tc-stage');
      if (!m || !stage) return;
      dropStage();
      view.querySelectorAll('.tc-th').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.show === m.path)));
      view.querySelector('.tc-cap').innerHTML = `<span class="tc-cap-t" title="${esc(m.path)}">${esc(m.title)} · ${esc(nameOf(m.path))} · ${size(m.size)}</span>
        <button type="button" class="cv-linkbtn" data-open="${esc(m.path)}">Открыть отдельно</button>`;
      stage.className = `tc-stage ${m.kind}`;
      if (m.kind === 'image') stage.innerHTML = `<img src="${esc(fileUrl(m.path))}" alt="${esc(m.title)}">`;
      else if (m.kind === 'video') stage.innerHTML = `<video controls preload="metadata" src="${esc(fileUrl(m.path))}"></video>`;
      else if (m.kind === 'audio') sound(stage, m);
      else if (m.size > MODEL_AUTO && !force) {
        stage.innerHTML = `<button type="button" class="secondary" data-load="1">Показать модель · ${size(m.size)}</button>`;
      } else model(stage, m);
    }

    async function model(host, m) {
      host.innerHTML = '<div class="tc-wait">Открываю модель…</div>';
      const turn = S.turn, path = m.path, mine = S.loading = {};   // the same model asked for twice is drawn once
      try {
        const [mod, { besideOf }] = await Promise.all([import('./viewer3d.js'), import('./beside.js')]);
        const loaded = await mod.loadModel(fileUrl(path), extOf(path), besideOf(path, fileUrl));
        if (S.loading !== mine || S.at !== path || !host.isConnected && turn !== S.turn) return;
        host.innerHTML = '';
        const stage = S.stage = new mod.Stage3D(host);
        stage.setLight('studio');
        stage.near = .72;
        stage.put(0, loaded);
        const names = stage.clipNames();
        if (names.length) stage.setClip(names[0]);
      } catch (e) {
        if (S.loading === mine && S.at === path) host.innerHTML = `<div class="tc-wait">Модель не открылась: ${esc(e.message)}</div>`;
      }
    }

    function sound(host, m) {
      host.innerHTML = `<canvas class="tc-wave" aria-hidden="true"></canvas><audio controls preload="metadata" src="${esc(fileUrl(m.path))}"></audio>`;
      if (m.size > 60 * 1048576) return;
      const canvas = host.querySelector('canvas'), audio = host.querySelector('audio');
      fetch(fileUrl(m.path)).then(r => r.arrayBuffer()).then(buffer => new OfflineAudioContext(1, 1, 22050).decodeAudioData(buffer)).then(sound => {
        const data = sound.getChannelData(0), peaks = [];
        const bars = 220, step = Math.max(1, Math.floor(data.length / bars));
        for (let i = 0; i < bars; i++) { let top = 0; for (let k = i * step; k < Math.min(data.length, (i + 1) * step); k += 8) top = Math.max(top, Math.abs(data[k])); peaks.push(top); }
        const draw = () => {
          if (!canvas.isConnected) return;
          const w = canvas.width = canvas.clientWidth * devicePixelRatio, h = canvas.height = canvas.clientHeight * devicePixelRatio, g = canvas.getContext('2d');
          const past = audio.duration ? audio.currentTime / audio.duration : 0, css = getComputedStyle(canvas);
          peaks.forEach((p, i) => { g.fillStyle = css.getPropertyValue(i / bars < past ? '--paper' : '--line-strong'); const y = Math.max(2, p * h * .92); g.fillRect(i * w / bars, (h - y) / 2, Math.max(1, w / bars - 1), y); });
        };
        audio.addEventListener('timeupdate', draw);
        canvas.addEventListener('click', ev => { if (audio.duration) { audio.currentTime = audio.duration * ev.offsetX / canvas.clientWidth; draw(); } });
        draw();
      }).catch(() => canvas.remove());  // the player itself still plays it
    }

    view.addEventListener('click', ev => {
      ev.stopPropagation();   // the page around has buttons of its own
      const b = ev.target.closest('button');
      if (!b) return;
      if (b.dataset.show) { S.at = b.dataset.show; show(); }
      else if (b.dataset.load) show(true);
      else if (b.dataset.open) S.openFile(b.dataset.open);
    });

    // ---------- the fields ----------

    const allFields = () => S.data.groups.flatMap(g => g.fields.map(f => ({ ...f, group: g })));
    const field = id => allFields().find(f => f.id === id);
    const filled = f => f.value !== null && f.value !== undefined;

    const cardLink = (c, text) => `<button type="button" class="cv-linkbtn tc-ref" data-ref="${esc(c.thing || c.source)}" title="${esc(c.kind_title)}">${esc(text || c.name)}</button>`;
    const refOf = (f, column, value) => ((f.cards || {})[column] || {})[value];
    const inline = (f, column, value) => { const c = refOf(f, column, value); return c ? cardLink(c) : esc(word(f, column, value)); };
    const word = (f, column, value) => (f.words || {})[column ? `${column}.${value}` : value] || (f.words || {})[value] || value;

    function long(key, html, text) {
      if (text.length <= LONG || S.more.has(key)) return html + (text.length > LONG ? moreButton(key, 'Свернуть') : '');
      return `<div class="tc-clamp">${html}</div>${moreButton(key, 'Целиком')}`;
    }
    const moreButton = (key, text) => `<button type="button" class="cv-linkbtn tc-more" data-more="${esc(key)}">${text}</button>`;

    // As many rows as a reader takes in at a glance: six short ones or a couple of long ones. One row is never hidden alone.
    function several(key, rows, tag, cls, length = () => 0) {
      let first = 0;
      for (let read = 0; first < rows.length && first < ITEMS && (first < 2 || read + length(first) <= LONG); first++) read += length(first);
      const folds = rows.length > first + 1, open = !folds || S.more.has(key);
      return `<${tag} class="${cls}">${(open ? rows : rows.slice(0, first)).join('')}</${tag}>`
        + (folds ? moreButton(key, open ? 'Свернуть' : `ещё ${rows.length - first}`) : '');
    }

    function valueView(f, value = f.value) {
      if (value === null || value === undefined) return '<span class="cv-mut">пусто</span>';
      if (f.type === 'number') return esc(ru(value)) + (f.unit ? ` ${esc(f.unit)}` : '');
      if (f.type === 'size3') return `<span title="ширина × глубина × высота">${value.map(v => esc(ru(v))).join(' × ')}${f.unit ? ` ${esc(f.unit)}` : ''}</span>`;
      if (f.type === 'choice') return esc((f.options.find(o => o.value === value) || { title: value }).title);
      if (f.type === 'files') return several(f.id, value.map(p => `<button type="button" class="cv-file" data-open="${esc(p)}" title="${esc(p)}">${esc(nameOf(p))}</button>`), 'div', 'cv-files');
      if (f.type === 'relation') return `<span class="tc-inline">${value.map(v => inline(f, '', v)).join(', ')}</span>`;
      if (f.type === 'list') {
        if (value.every(v => v.length < 28 && !/[.,;]/.test(v))) return `<span class="tc-inline">${value.map(v => `<span class="tc-word">${inline(f, '', v)}</span>`).join('<span class="tc-comma">, </span>')}</span>`;
        return several(f.id, value.map(v => `<li>${inline(f, '', v)}</li>`), 'ul', 'tc-list', i => value[i].length);
      }
      if (f.type === 'table') return tableView(f, value);
      const text = refOf(f, '', value) ? inline(f, '', value) : esc(value);
      return long(f.id, `<span class="tc-text">${text}</span>`, value);
    }

    function tableView(f, rows) {
      if (!f.columns) {
        return several(f.id, rows.map(r => `<div class="tc-pair"><span class="cv-mut">${esc((f.titles || {})[r.key] || r.key || '')}</span><span>${inline(f, r.key, r.value || '')}</span></div>`), 'div', 'tc-pairs', i => (rows[i].value || '').length);
      }
      const [first, ...rest] = f.columns;
      const known = new Set(f.columns.map(c => c.id));
      return several(f.id, rows.map(r => {
        const other = [...rest.map(c => [c, r[c.id]]), ...Object.keys(r).filter(k => !known.has(k)).map(k => [{ id: k, title: (f.titles || {})[k] || k }, r[k]])].filter(([, v]) => v);
        return `<div class="tc-rec"><b>${r[first.id] ? inline(f, first.id, r[first.id]) : '—'}</b>${other.map(([c, v], i) =>
          `<span${i ? '' : ' class="tc-rec-1"'} title="${esc(c.title)}">${inline(f, c.id, v)}</span>`).join('')}</div>`;
      }), 'div', 'tc-recs', i => Object.values(rows[i]).join(' ').length);
    }

    function row(f) {
      if (S.edit === f.id) return editor(f);
      const marks = f.from === 'studio' ? `<span class="tc-mark studio" title="${esc(when(f.at))}">${f.by === 'owner' ? 'ваша правка' : `правка: ${esc(who(f.by))}`}</span>`
        : f.from === 'base' ? '<span class="tc-mark" title="Значение берётся у вещи, обликом которой служит эта">как у основы</span>' : '';
      const was = f.from === 'studio' && (f.file !== null && f.file !== undefined)
        ? `<div class="tc-was"><span class="cv-mut">В файле проекта${f.changed ? ' теперь' : ''}:</span> ${valueView({ ...f, id: `${f.id}:file` }, f.file)}
            <button type="button" class="cv-linkbtn" data-reset="${esc(f.id)}">Вернуть как в файле</button></div>` : '';
      return `<div class="tc-f${f.changed ? ' changed' : ''}" data-field="${esc(f.id)}"><div class="tc-k"${f.hint ? ` title="${esc(f.hint)}"` : ''}>${esc(f.title)}</div>
        <div class="tc-v">${valueView(f)}${f.note ? `<div class="tc-note">${esc(f.note)}</div>` : ''}${marks}${was}</div>
        ${f.type === 'files' ? '' : `<button type="button" class="tc-pen" data-edit="${esc(f.id)}" aria-label="Изменить: ${esc(f.title)}" title="Изменить">✎</button>`}</div>`;
    }

    /** The fields of a group in the order they are given, under the headings that stand in it. */
    function sectioned(rows) {
      let now;
      return rows.map(f => { const head = f.section !== now && f.section ? `<h4 class="tc-sec" data-section="${esc(f.section)}">${esc(f.section)}</h4>` : ''; now = f.section; return head + row(f); }).join('');
    }

    const aside = f => (S.aside || []).includes(f.id);
    function drawFields() {
      const d = S.data;
      if (!d) return;
      const missing = allFields().filter(f => f.missing);
      const groups = d.groups.map(g => {
        const rows = g.fields.filter(f => !aside(f) && (filled(f) || f.from === 'studio' || S.edit === f.id));
        if (!rows.length) return '';
        const open = (S.open[g.id] ?? !g.closed) || rows.some(f => S.edit === f.id);
        return `<details class="tc-field-group" data-group="${esc(g.id)}"${open ? ' open' : ''}><summary>${esc(g.title)} <span class="cv-mut">${rows.length}</span></summary>${sectioned(rows)}</details>`;
      }).join('');
      fields.innerHTML = `${d.problem ? `<div class="cv-stop cv-small">${esc(d.problem)}</div>` : ''}
        ${missing.length ? `<div class="tc-missing"><span>Ещё нужно заполнить:</span> ${missing.map(f => `<button type="button" class="cv-chip" data-edit="${esc(f.id)}"${f.step ? ` title="Нужно шагу «${esc(f.step)}»"` : ''}>${esc(f.title)}</button>`).join('')}</div>` : ''}
        ${d.base ? `<div class="tc-base">Облик вещи ${cardLink(d.base)}: здесь хранятся только отличия.</div>` : ''}
        ${groups || '<div class="tc-empty cv-mut">Карточка пока пустая. Заполните то, что уже знаете: размер, вид, для чего вещь нужна.</div>'}
        ${adder()}${links()}${rest()}${edits()}`;
      const box = fields.querySelector('.tc-edit');
      if (box) ready(box);
    }

    // The fields that are empty now are offered by name: a card is filled as far as somebody needs it.
    function adder() {
      if (!S.adding) return '<div class="tc-add"><button type="button" class="secondary cv-sm" data-act="add">+ Заполнить поле</button></div>';
      const free = S.data.groups.map(g => [g, g.fields.filter(f => !aside(f) && !filled(f) && f.from !== 'studio' && f.type !== 'files')]).filter(([, list]) => list.length);
      const own = S.own ? `<form class="tc-own" data-form="own"><label>Название<input name="title" maxlength="80" required></label>
          <label>Что в нём<select name="type">${TYPES.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select></label>
          <label>Единица<input name="unit" maxlength="20" placeholder="м, кг, шт."></label>
          <div class="cv-gate"><button type="submit" class="primary cv-sm">Добавить всем: ${esc(S.data.kind_title)}</button><button type="button" class="secondary cv-sm" data-act="own-cancel">Отмена</button></div></form>`
        : '<button type="button" class="cv-linkbtn" data-act="own">Нужного поля нет — добавить своё</button>';
      return `<div class="tc-add open">${free.map(([g, list]) => `<div class="tc-add-g"><span class="cv-mut cv-small">${esc(g.title)}</span>${list.map(f =>
        `<button type="button" class="cv-chip" data-edit="${esc(f.id)}"${f.step ? ` title="Нужно к шагу «${esc(f.step)}»"` : f.hint ? ` title="${esc(f.hint)}"` : ''}>${esc(f.title)}</button>`).join('')}</div>`).join('')}
        <div class="tc-add-e">${own}<button type="button" class="cv-linkbtn" data-act="add-cancel">Свернуть</button></div></div>`;
    }

    function links() {
      const d = S.data;
      const chip = c => (c.thing || c.source) ? `<button type="button" class="tc-chip" data-ref="${esc(c.thing || c.source)}" title="${esc(c.kind_title)}">${c.cover
        ? `<img src="${esc(fileUrl(c.cover, 64))}" alt="" loading="lazy" decoding="async">` : `<span class="tc-chip-l" aria-hidden="true">${esc((c.kind_title || '?')[0])}</span>`}<span>${esc(c.name)}</span></button>`
        : `<span class="tc-chip gone" title="Карточки с таким ключом нет">${esc(c.name)}</span>`;
      const block = (key, title, items, more = 0) => {
        const open = items.length <= CHIPS + 2 || S.more.has(key);
        return `<div class="tc-link"><h5>${esc(title)}</h5><div class="tc-chips">${(open ? items : items.slice(0, CHIPS)).map(chip).join('')}
          ${items.length > CHIPS + 2 ? moreButton(key, open ? 'Свернуть' : `ещё ${items.length - CHIPS + more}`) : ''}</div></div>`;
      };
      const looks = `<div class="tc-link"><h5>Облики</h5>${d.looks.length ? `<div class="tc-chips">${d.looks.map(chip).join('')}</div>` : ''}
        ${S.look ? `<form class="tc-own" data-form="look"><label>Название облика<input name="title" maxlength="120" required placeholder="Например: в плаще, сломанный"></label>
          <div class="cv-gate"><button type="submit" class="primary cv-sm">Создать</button><button type="button" class="secondary cv-sm" data-act="look-cancel">Отмена</button></div></form>`
        : '<button type="button" class="cv-linkbtn" data-act="look" title="Та же вещь с отличиями: другая одежда или состояние. Общие поля берутся отсюда.">+ Новый облик</button>'}</div>`;
      return `<div class="tc-links">${d.links.map((l, i) => block(`link${i}`, l.title, l.items, l.more)).join('')}${d.base ? '' : looks}</div>`;
    }

    function rest() {
      const r = S.data.rest;
      return r.length ? `<details class="tc-rest"><summary>Ещё в файле карточки: ${counted(r.length, 'запись', 'записи', 'записей')}</summary>${r.map(x =>
        `<div class="tc-pair"><span class="cv-mut" title="${esc(x.file)}">${esc(x.name)}</span><span>${esc(x.value)}</span></div>`).join('')}</details>` : '';
    }

    function edits() {
      const e = S.data.edits;
      return e.length ? `<details class="tc-rest"><summary>Правки карточки: ${e.length}</summary>${e.map(x =>
        `<div class="tc-pair"><span class="cv-mut">${esc(when(x.at))} · ${esc(who(x.by))}</span><span>${esc(x.text)}</span></div>`).join('')}</details>` : '';
    }

    // ---------- changing a field ----------

    function editor(f) {
      const v = f.value;
      const note = S.data.files.length ? '<div class="cv-small cv-mut">Правка останется в BuildBible, файл проекта не меняется.</div>' : '';
      const input = {
        text: () => `<input name="v" maxlength="300" value="${esc(v || '')}">`,
        long: () => `<textarea name="v" rows="5" maxlength="6000">${esc(v || '')}</textarea>`,
        number: () => `<span class="tc-unit"><input name="v" inputmode="decimal" value="${esc(v == null ? '' : ru(v))}">${esc(f.unit || '')}</span>`,
        // a value of the file that is none of the known words stays in the list: saving must not lose it
        choice: () => f.options.length ? `<select name="v"><option value="">не указано</option>${[...f.options,
          ...[...new Set([v, f.file])].filter(x => x && !f.options.some(o => o.value === x)).map(x => ({ value: x, title: word(f, '', x) }))].map(o => `<option value="${esc(o.value)}"${o.value === v ? ' selected' : ''}>${esc(o.title)}</option>`).join('')}</select>`
          : `<input name="v" maxlength="300" value="${esc(v || '')}">`,
        list: () => `<textarea name="v" rows="${Math.min(10, Math.max(3, (v || []).length + 1))}" placeholder="Каждая строка — отдельный пункт">${esc((v || []).map(x => inWords(f, '', x)).join('\n'))}</textarea>`,
        size3: () => `<span class="tc-size">${['Ширина', 'Глубина', 'Высота'].map((t, i) => `<label>${t}<input name="v${i}" inputmode="decimal" value="${esc(v ? ru(v[i]) : '')}"></label>`).join('')}<span>${esc(f.unit || '')}</span></span>`,
        table: () => `<div class="tc-rows">${(v && v.length ? v : [{}]).map(r => tableRow(f, r)).join('')}</div><button type="button" class="cv-linkbtn" data-act="row-add">+ Строка</button>`,
        relation: () => `<div class="tc-picked">${(v || []).map(x => picked(x, (refOf(f, '', x) || { name: x }).name)).join('')}</div><input name="find" placeholder="Найти вещь по имени" autocomplete="off"><div class="tc-found"></div>`,
      }[f.type]();
      const asks = f.type === 'choice' ? `<label class="tc-asks"${askOf(f, v) ? '' : ' hidden'}><span>${esc(askOf(f, v))}</span><textarea name="note" rows="2" maxlength="1000">${esc(askOf(f, v) && f.note || '')}</textarea></label>` : '';
      return `<form class="tc-edit" data-form="field" data-field="${esc(f.id)}"><div class="tc-k">${esc(f.title)}</div>${f.hint ? `<div class="cv-small cv-mut">${esc(f.hint)}</div>` : ''}${input}${asks}${note}
        <div class="cv-gate"><button type="submit" class="primary cv-sm">Сохранить</button><button type="button" class="secondary cv-sm" data-act="cancel">Отмена</button>
          ${f.added ? `<button type="button" class="cv-linkbtn tc-drop" data-act="drop" data-id="${esc(f.id)}" title="Поле исчезнет у всех вещей этого вида; записанное останется в журнале">Убрать это поле</button>` : ''}</div></form>`;
    }

    /** The words a value of a choice asks for («Что поправить»), '' when it needs none. */
    const askOf = (f, value) => (f.options.find(o => o.value === value) || {}).ask || '';

    // A form shows the same words as the card; what was not touched, or is one of the known words, goes back as it is stored.
    const inWords = (f, column, value) => (refOf(f, column, value) || {}).name || word(f, column, value);
    function meant(f, column, text) {
      const same = (Array.isArray(f.value) ? f.value : []).map(v => typeof v === 'string' ? v : v[column]).find(v => v && inWords(f, column, v) === text);
      return same || (Object.entries(f.words || {}).find(([k, t]) => t === text && (column ? k.startsWith(`${column}.`) : !k.includes('.'))) || [])[0]?.replace(column ? `${column}.` : '', '') || text;
    }

    function tableRow(f, r) {
      const columns = f.columns || [{ id: 'key', title: 'Что' }, { id: 'value', title: 'Значение' }];
      const known = new Set(columns.map(c => c.id));
      const other = Object.keys(r).filter(k => !known.has(k)).map(k => ({ id: k, title: (f.titles || {})[k] || k }));
      const cells = [...columns, ...other], tall = cells.length > 2;
      return `<div class="tc-row${tall ? ' tall' : ''}">${cells.map(c => {
        const raw = r[c.id] || '';
        const text = f.columns ? raw && inWords(f, c.id, raw) : c.id === 'key' ? (f.titles || {})[raw] || raw : raw && inWords(f, r.key, raw);
        const cell = `<textarea data-c="${esc(c.id)}" rows="1" placeholder="${tall ? '' : esc(c.title)}" aria-label="${esc(c.title)}"${text !== raw ? ` data-raw="${esc(raw)}" data-said="${esc(text)}"` : ''}>${esc(text)}</textarea>`;
        return tall ? `<label><span>${esc(c.title)}</span>${cell}</label>` : cell;
      }).join('')}<button type="button" class="tc-x" data-act="row-drop" aria-label="Убрать строку">×</button></div>`;
    }

    const picked = (ref, name) => `<span class="tc-chip" data-picked="${esc(ref)}">${esc(name)}<button type="button" class="tc-x" data-act="unpick" aria-label="Убрать: ${esc(name)}">×</button></span>`;

    const grow = t => { t.style.height = 'auto'; t.style.height = `${Math.min(360, t.scrollHeight + 2)}px`; };
    function ready(box) {
      box.querySelectorAll('textarea').forEach(grow);
      const first = box.querySelector('input, textarea, select');
      if (first && !box.contains(document.activeElement)) { first.focus({ preventScroll: true }); box.scrollIntoView({ block: 'nearest' }); }
    }

    function readForm(f, form) {
      const value = name => form.elements[name].value.trim();
      if (f.type === 'size3') { const s = [0, 1, 2].map(i => value(`v${i}`)); return s.some(Boolean) ? s : null; }
      if (f.type === 'list') return value('v').split(/\r?\n/).map(x => x.trim()).filter(Boolean).map(x => meant(f, '', x));
      if (f.type === 'relation') return [...form.querySelectorAll('[data-picked]')].map(x => x.dataset.picked);
      if (f.type === 'table') {
        return [...form.querySelectorAll('.tc-row')].map(r => Object.fromEntries([...r.querySelectorAll('textarea')]
          .map(t => [t.dataset.c, t.dataset.said && t.value.trim() === t.dataset.said ? t.dataset.raw : f.columns ? meant(f, t.dataset.c, t.value.trim()) : t.value.trim()]).filter(([, v]) => v)));
      }
      return value('v') || null;
    }

    async function send(work) {
      if (S.busy) return;
      // An answer may come when he is already at another thing: ``here`` says whether it is still about the one on the screen.
      const mine = S.busy = {}, name = S.name, here = () => S.name === name;
      fields.querySelectorAll('button').forEach(b => { b.disabled = true; });
      try {
        await work(here);
      } catch (e) {
        S.say(e.message, true);
        if (here()) fields.querySelectorAll('button').forEach(b => { b.disabled = false; });
      } finally {
        if (S.busy === mine) S.busy = null;
      }
    }

    const took = (data, here) => { if (!here()) return; S.data = data; S.edit = null; drawFields(); if (S.onRead) S.onRead(data); };

    fields.addEventListener('click', ev => {
      ev.stopPropagation();
      const b = ev.target.closest('button');
      if (!b) return;
      const act = b.dataset.act;
      if (b.dataset.ref) { S.openCard(b.dataset.ref); return; }
      if (b.dataset.open) { S.openFile(b.dataset.open); return; }
      if (b.dataset.more) { const k = b.dataset.more; if (S.more.has(k)) S.more.delete(k); else S.more.add(k); redraw(); return; }
      if (b.dataset.edit) { S.edit = b.dataset.edit; S.adding = false; drawFields(); return; }
      if (b.dataset.reset) { send(async here => took(await api('/card', { name: S.name, field: b.dataset.reset, reset: true }), here)); return; }
      if (act === 'cancel') { S.edit = null; drawFields(); }
      else if (act === 'add') { S.adding = true; S.own = false; drawFields(); }
      else if (act === 'add-cancel') { S.adding = false; drawFields(); }
      else if (act === 'own') { S.own = true; drawFields(); fields.querySelector('[data-form="own"] input').focus(); }
      else if (act === 'own-cancel') { S.own = false; drawFields(); }
      else if (act === 'look') { S.look = true; drawFields(); fields.querySelector('[data-form="look"] input').focus(); }
      else if (act === 'look-cancel') { S.look = false; drawFields(); }
      else if (act === 'row-add') {
        const rows = fields.querySelector('.tc-rows');
        rows.insertAdjacentHTML('beforeend', tableRow(field(S.edit), {}));
        rows.lastElementChild.querySelector('textarea').focus();
      } else if (act === 'row-drop') b.closest('.tc-row').remove();
      else if (act === 'unpick') b.closest('[data-picked]').remove();
      else if (act === 'pick') {
        const box = fields.querySelector('.tc-picked');
        if (![...box.children].some(x => x.dataset.picked === b.dataset.id)) box.insertAdjacentHTML('beforeend', picked(b.dataset.id, b.textContent));
        fields.querySelector('.tc-found').innerHTML = '';
        fields.querySelector('[name="find"]').value = '';
      } else if (act === 'drop') {
        if (!window.confirm(`Убрать поле «${field(b.dataset.id).title}» у всех вещей этого вида? Записанное останется в журнале.`)) return;
        send(async here => { await api(`/card/fields/${encodeURIComponent(b.dataset.id)}`, undefined, 'DELETE'); if (!here()) return; S.edit = null; await open(S.name); drawFields(); });
      }
    });

    // Redraws around an open editor: what is typed in it stays.
    function redraw() {
      const box = fields.querySelector('.tc-edit');
      drawFields();
      const fresh = fields.querySelector('.tc-edit');
      if (box && fresh) fresh.replaceWith(box);
    }

    fields.addEventListener('toggle', ev => { const g = ev.target.dataset && ev.target.dataset.group; if (g) S.open[g] = ev.target.open; }, true);

    let looking = 0;
    fields.addEventListener('input', ev => {
      const t = ev.target;
      if (t.tagName === 'TEXTAREA') grow(t);
      if (t.tagName === 'SELECT' && t.name === 'v') {
        const host = t.form.querySelector('.tc-asks'), ask = askOf(field(t.form.dataset.field), t.value);
        host.hidden = !ask; host.firstElementChild.textContent = ask;
      }
      if (t.name !== 'find') return;
      const turn = ++looking, q = t.value.trim();
      const host = fields.querySelector('.tc-found');
      if (!q) { host.innerHTML = ''; return; }
      setTimeout(async () => {
        if (turn !== looking) return;
        try {
          const found = await S.find(q);
          if (turn === looking) host.innerHTML = found.map(c => `<button type="button" class="tc-chip" data-act="pick" data-id="${esc(c.id)}" title="${esc(c.kind_title)}">${esc(c.name)}</button>`).join('') || '<span class="cv-mut cv-small">Такой вещи нет.</span>';
        } catch (e) { host.textContent = e.message; }
      }, 200);
    });

    fields.addEventListener('keydown', ev => {
      const box = ev.target.closest('.tc-edit');
      if (!box) return;
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); S.edit = null; drawFields(); }
      if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey) && ev.target.tagName === 'TEXTAREA') { ev.preventDefault(); box.requestSubmit(); }
      if (ev.key === 'Enter' && ev.target.name === 'find') ev.preventDefault();
    });

    fields.addEventListener('submit', ev => {
      const form = ev.target.closest('form[data-form]');
      if (!form) return;
      ev.preventDefault(); ev.stopPropagation();
      const kind = form.dataset.form, value = name => form.elements[name].value.trim();
      if (kind === 'field') {
        const f = field(form.dataset.field), given = readForm(f, form), same = given === (f.value ?? null);
        if (f.type !== 'choice') { send(async here => took(await api('/card', { name: S.name, field: f.id, value: given }), here)); return; }
        // The words that stand with a value stay with it; saved as it was, nothing is written over them.
        const words = askOf(f, given) ? value('note') : same ? f.note || '' : '';
        if (same && words === (f.note || '')) { S.edit = null; drawFields(); return; }
        send(async here => took(await api('/card', { name: S.name, field: f.id, value: given, note: words }), here));
      } else if (kind === 'own') {
        const made = { kind: S.data.kind, title: value('title'), type: form.elements.type.value, unit: value('unit') };
        send(async here => { const { id } = await api('/card/fields', made); if (!here()) return; S.own = S.adding = false; await open(S.name); S.edit = id; drawFields(); });
      } else if (kind === 'look') {
        send(async here => { const made = await api('/card/look', { name: S.name, title: value('title') }); if (!here()) return; form.reset(); S.look = false; await S.made(made.thing); });
      }
    });

    return { view, fields, open, get name() { return S.name; }, get data() { return S.data; }, get editing() { return writing(); },
      close() { if (!S.name) return; Object.assign(S, { name: null, data: null, at: null, edit: null, adding: false, own: false, look: false, busy: null }); S.turn++; dropStage(); view.innerHTML = ''; fields.innerHTML = ''; } };
  }

  window.BBThingCard = { create };
}());
