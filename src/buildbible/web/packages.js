// V-140, О2: the package of a thing on the screens. One window «В карточку вещи» saves files from any section, one
// block in the card shows the versions, and one list «Открыть в…» leads from a file to the tools that take it.
// What a file may be (its role), which step it belongs to and which tool takes or makes it comes from the server:
// no tool and no kind of thing is named here.
(function () {
  'use strict';

  const HELD = 'companion:', FRESH_MS = 20000, NEAR = 7, AT_ONCE = 20;  // files one hand-in takes (conveyor.FILES_LIMIT)
  const DONE = ['ok', 'skip', 'made'], WAITS = ['wait', 'chk', 'chk_bad'];
  const STATE = { acc: ['принята', 'cv-ok'], cur: ['ждёт решения', 'cv-sig'], rej: ['возвращена', 'cv-stop'], old: ['заменена новой', 'cv-mut'] };
  const STEP_WORD = { no: 'не начат', work: 'в работе', chk: 'на автопроверке', chk_bad: 'не прошёл автопроверку', wait: 'ждёт решения',
    redo: 'на доработке', ok: 'принят', skip: 'пропущен', made: 'есть в файлах проекта' };
  const worn = role => String(role || '').startsWith('worn.');   // a file of something the character puts on, not of the character itself
  const FIND_KINDS = [['model', 'модель'], ['image', 'картинка'], ['audio', 'звук'], ['video', 'видео']];
  const LICENSES = globalThis.BBControls.LICENSES;

  const el = globalThis.BBControls.shell;

  // The same rules for what is put into a node that is drawn again.
  const put = (node, ...children) => node.replaceChildren(...el('div', null, ...children).childNodes);

  const base = projectId => `/api/connected/${encodeURIComponent(projectId)}`;
  async function api(projectId, path, body) {
    const res = await fetch(`${base(projectId)}${path}`, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => null);
    if (res.ok) return data;
    const said = data && data.detail;
    throw new Error(typeof said === 'string' ? said : Array.isArray(said) && said[0] ? said[0].msg : `Сервер ответил ${res.status}`);
  }

  // A file as the server names it: ``companion:packages/…`` is kept by BuildBible, anything else is of the project.
  const place = path => (String(path).startsWith(HELD) ? { root: 'companion', path: path.slice(HELD.length) }
    : { root: 'product', path: String(path).replace(/^product:/, '') });
  const fileUrl = (projectId, path, small) => {
    const p = place(path);
    return `${base(projectId)}/file?root=${p.root}&path=${encodeURIComponent(p.path)}${small ? `&small=${small}` : ''}`;
  };
  const nameOf = path => place(path).path.split('/').pop();
  const extOf = name => (/\.([^.]+)$/.exec(nameOf(name)) || ['', 'файл'])[1].toLowerCase();
  const sizeOf = b => (b >= 1048576 ? `${(b / 1048576).toFixed(1).replace('.', ',')} МБ` : `${Math.max(1, Math.round((b || 0) / 1024))} КБ`);
  const counted = (n, one, few, many) => `${n} ${window.BBWords.plural(n, one, few, many)}`;
  const who = by => (by === 'owner' ? 'вы' : String(by || '').replace(/^agent:/, '') || '—');
  const when = at => { const d = new Date(at); return !at || isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };
  const meta = parts => parts.filter(Boolean).join(' · ');
  const button = (text, click, cls = 'secondary small', attrs = {}) => el.action({ class: cls, ...attrs, on: { click } }, text);

  function picture(projectId, f) {
    return f.kind === 'image' ? el('img', { class: 'pk-pic', src: fileUrl(projectId, f.path, 160), alt: '', loading: 'lazy', decoding: 'async' })
      : el('span', { class: 'pk-pic', 'aria-hidden': 'true' }, extOf(f.file || f.name).slice(0, 5));
  }

  // ---------- files of packages, for every section ----------

  const lists = new Map(); // project id -> { at, files }
  function list(projectId, fresh) {
    const held = lists.get(projectId);
    if (!fresh && held && Date.now() - held.at < FRESH_MS) return held.files;
    const files = api(projectId, '/conveyor/packages').then(d => d.files);
    lists.set(projectId, { at: Date.now(), files });
    files.catch(() => lists.delete(projectId));
    return files;
  }
  function saved(projectId, thing) {
    lists.delete(projectId);
    window.dispatchEvent(new CustomEvent('bb-package-saved', { detail: { projectId, thing } }));
  }
  /** «Имя · Модель · версия 3» — a file of a package in a list of any section. */
  const title = f => meta([f.name, f.label ? `${f.title} «${f.label}»` : f.title || f.file, f.state === 'source' ? 'из проекта' : `версия ${f.version}`]) + (f.state === 'waiting' ? ' (ждёт решения)' : '');

  // ---------- where a file can be opened, what makes a file for a step ----------

  const shopsOf = projectId => window.BBTools.shops().filter(w => !w.project || w.project === projectId);

  /** Tools that take this file: their pages that open it and their operations with the file already in its place. */
  function targets(projectId, f, thing) {
    return shopsOf(projectId).map(w => {
      const items = (w.opens || []).includes(f.kind) && (w.opens_kept !== false || !f.path.startsWith('companion:')) ? [{ title: w.ui_title || 'Экран', go: () => window.BBTools.openShop(w, { project: projectId, thing, open: f.path }) }] : [];
      for (const o of w.offers || []) {
        const input = window.BBWorkbench.inputFor(o, f);
        if (input) items.push({ title: o.title, go: () => window.BBTools.openShop(w, { tab: 'ops', project: projectId, thing, operation: o.id, inputs: { [input]: f.ref } }) });
      }
      return { title: w.title, items };
    }).filter(t => t.items.length);
  }

  const partOf = (roles, id) => roles.find(r => r.id === id) || roles.find(r => r.id.includes('.') && r.id.split('.')[0] === String(id).split('.')[0]);

  /** Operations whose result belongs to a step of the thing, each with the files of its package it needs. */
  function makers(projectId, data, step, thing) {
    if (!data) return [];
    const at = data.versions.find(v => v.kept && v.state === 'cur') || data.versions.find(v => v.version === data.current && v.kept);
    const files = at ? at.files : [];
    return shopsOf(projectId).flatMap(w => (w.offers || [])
      .filter(o => Object.values(o.roles || {}).some(r => (partOf(data.roles, r) || { steps: [] }).steps.includes(step)))
      .map(o => {
        const inputs = window.BBWorkbench.fill(o, files);
        const ready = o.inputs.length > 0 && o.inputs.every(name => inputs[name]);
        return { title: o.title, tool: w.title, ready, with: Object.values(inputs).map(ref => (files.find(f => f.ref === ref) || {}).title),
          go: () => window.BBTools.openShop(w, { tab: 'ops', project: projectId, thing, operation: o.id, inputs }) };
      })).sort((a, b) => b.ready - a.ready);
  }

  // ---------- «В карточку вещи» ----------

  /** The window that puts files into the card of a thing. ``sources``: ``[{from, made_from, role, label, replace}]`` as the server takes them.
   * ``files``: ``[{file, role, worn}]`` — files of the computer, dropped on a page: they are sent to BuildBible once the window is open;
   * ``worn`` — the name of the thing the character puts on that they belong to.
   * ``card``: ``{name, title, kind}`` — a card nobody has taken into work: it is taken when the files are saved. ``have``: roles the thing has
   * files for besides its package. Gives ``{version, thing, name, step}`` when saved, null when closed. */
  function save({ projectId, sources = [], thing = null, step = null, text = '', files = [], card = null, have = [] }) {
    if (!projectId || document.querySelector('dialog.pk-dialog[open]')) return Promise.resolve(null);
    return new Promise(done => new SaveWindow({ projectId, sources, thing, step, text, files, card, have }, done));
  }

  class SaveWindow {
    constructor({ projectId, sources, thing, step, text, files, card, have }, done) {
      Object.assign(this, { projectId, sources: sources.map(s => ({ from: s.from, made_from: s.made_from || [], role: s.role || '', label: s.label || '', worn: '' })), thing, step, text, result: null, chosenStep: Boolean(step),
        dropped: files, have: new Set(have), card, fresh: !thing && card ? { kind: card.kind, name: card.title, card: card.name } : null, sending: '',
        rows: [], roles: [], roots: [], made: [], needs: [], data: null, query: '', born: null, kept: [], versions: [], keptOf: null, reading: null, unread: '', later: [], withWaiting: true, temporary: false, ai: false, origin: '', license: '', source: '', finding: false, busy: '' });
      this.where = el('section', { class: 'pk-sec' });
      this.list = el('section', { class: 'pk-sec' });
      this.whose = el('section', { class: 'pk-sec', hidden: true });
      this.about = el('section', { class: 'pk-sec' });
      this.error = el('p', { class: 'cx-warn pk-error', role: 'alert', hidden: true });
      this.keep = button('Сохранить', () => this.send(false), 'primary');
      this.accept = button('Сохранить и принять', () => this.send(true), 'secondary', { title: 'Шаг вещи сразу станет принятым' });
      this.node = el('dialog', { class: 'mb-dialog pk-dialog', 'aria-label': 'В карточку вещи' }, el('h3', {}, 'В карточку вещи'),
        el('div', { class: 'pk-body' }, this.where, this.list, this.whose, this.about),
        el('div', { class: 'pk-foot' }, this.error, el('div', { class: 'pk-acts' }, this.keep, this.accept, button('Отмена', () => this.node.close(), 'secondary'))));
      this.node.addEventListener('close', () => { this.node.remove(); this.leave(); done(this.result); });
      this.node.addEventListener('cancel', ev => { if (this.busy === 'save') ev.preventDefault(); });
      document.body.appendChild(this.node);
      this.node.showModal();
      this.drawAbout();
      this.start();
    }

    fail(message, field) {
      this.error.textContent = message || '';
      this.error.hidden = !message;
      if (field) field.focus();
    }

    /** Nothing can be put away here: the window says why, and asks for nothing. */
    only(words) { put(this.where, words); for (const part of [this.list, this.whose, this.about]) part.hidden = true; }

    async start() {
      put(this.where, el('p', { class: 'cx-muted', role: 'status' }, 'Читаю вещи проекта…'));
      this.busy = 'plan';
      this.drawFiles();
      try {
        const [data] = await Promise.all([api(this.projectId, '/conveyor'), this.plan()]);
        this.data = data;
      } catch (e) { this.only(el('p', { class: 'cx-warn' }, e.message)); return; }
      this.busy = '';
      if (!this.data.enabled) {
        this.only(el('p', {}, this.data.reason || 'В этом проекте ещё нет списка вещей.'));
        this.keep.disabled = this.accept.disabled = true;
        return;
      }
      if (this.thing && !this.found()) this.thing = null;
      this.pickStep();
      this.drawWhere();
      if (this.dropped.length) await this.upload(this.dropped);
      else { this.drawFiles(); this.next(); }
    }

    /** What was brought while the window was busy is taken up now: nothing he has given is dropped. */
    next() { if (!this.busy && this.later.length && this.node.isConnected) this.later.shift()(); }

    /** Asks the server what the files are; what was already set by hand here stays. */
    async plan(added = 0) {
      if (!this.sources.length) return;
      this.busy = 'plan';
      try {
        const got = await api(this.projectId, '/conveyor/packages/plan', { sources: this.sources });
        const was = new Map(this.rows.map(r => [r.from, r]));
        this.rows = got.files.map(f => ({ ...f, ...(was.has(f.from) ? { on: was.get(f.from).on, role: was.get(f.from).role, label: was.get(f.from).label, replace: was.get(f.from).replace, same: was.get(f.from).same, chosen: was.get(f.from).chosen } : {}) }));
        Object.assign(this, { roles: got.roles, roots: got.roots, made: got.made_with, needs: got.needs });
        if (!this.thing && got.for) this.thing = got.for;
        // a picture he has added himself and of which nothing is known is asked about, not guessed
        if (added) this.rows.filter(r => !was.has(r.from) && !r.known).forEach(r => { r.role = null; r.on = false; });
        // what was added by hand is wanted; of two files for one place the first of them takes it
        if (added) this.rows.filter(r => !was.has(r.from) && r.role && !r.problem).reverse().forEach(r => { r.on = true; this.alone(r); });
        this.busy = '';
        this.weigh();
        this.fail(this.rows.length ? '' : 'Среди результатов нет файлов, которые хранят у вещи: это отчёты. Добавьте файл сами.');
      } catch (e) { this.sources.splice(this.sources.length - added, added); this.busy = ''; this.fail(e.message); } // a file that is not taken must not spoil the rest
      this.drawFiles(); this.drawWhose(); this.drawAbout();
    }

    /** A place that holds one file in a package goes to the file chosen last: the other one is switched off. */
    alone(row) {
      const many = (this.roles.find(x => x.id === row.role) || { many: true }).many;
      if (!row.on || (many && !row.label.trim())) return;
      this.rows.forEach(r => { if (r !== row && r.on && r.role === row.role && (!many || r.label.trim() === row.label.trim())) { r.on = false; if (r.show) r.show(); } });
    }

    /** The very same file in the same place is not handed in for the second time, unless he wants it. A file whose name says
     *  nothing is told by its content, when the thing has it already. */
    weigh() {
      const have = [...this.kept, ...this.waiting(step => step !== this.step || this.withWaiting)];
      for (const r of this.rows) {
        r.role ||= (have.find(f => f.sha256 === r.sha && !worn(f.role)) || { role: null }).role;
        // the flat relief of a cap may be the very file of a rucksack: of things that are put on each has its own
        const same = have.some(f => f.role === r.role && f.sha256 === r.sha && (!worn(r.role) || (f.label || '') === r.label.trim()));
        if (same !== Boolean(r.same) && !r.chosen) { r.on = !same; if (r.show) r.show(); }
        r.same = same && !r.chosen;
      }
    }
    /** What a file will be for the thing, in a word beside it. */
    fate(r) {
      if (r.problem) return '';
      if (!r.role) return ['не узнан по имени: выберите, что это', 'is-ask'];
      if (r.same) return ['такой же файл у вещи уже есть', ''];
      const role = this.roles.find(x => x.id === r.role) || {}, kept = this.held().filter(f => f.role === r.role), there = this.have.has(r.role) || kept.length > 0, name = r.label.trim();
      if (worn(r.role)) return !name ? ['чьё это: впишите имя вещи', 'is-ask'] : kept.some(f => (f.label || '') === name) ? ['вместо прежнего', 'is-old'] : ['новый', 'is-new'];
      if (role.many) return r.replace || (name && kept.some(f => (f.label || '') === name)) ? ['вместо прежнего', 'is-old'] : [there ? 'рядом с теми, что есть' : 'новый', 'is-new'];
      return there ? ['вместо прежнего', 'is-old'] : ['новый', 'is-new'];
    }
    tally() {
      const n = this.rows.length, known = this.rows.filter(r => r.role), on = known.filter(r => r.on).map(r => this.fate(r)[1]), old = on.filter(x => x === 'is-old').length, fresh = on.filter(x => x === 'is-new').length;
      return n < 2 ? '' : meta([`узнано по имени ${known.length} из ${n}`, old ? `вместо прежних ${old}` : '', fresh ? counted(fresh, 'новый', 'новых', 'новых') : '']);
    }

    // -- the thing and its step

    found() { return this.data.things.find(t => t.id === this.thing) || null; }
    /** The steps the chosen files belong to, the first file's first. */
    wanted() { return [...new Set(this.rows.filter(r => r.on && r.role).flatMap(r => (this.roles.find(x => x.id === r.role) || { steps: [] }).steps))]; }
    steps() {
      if (this.fresh) return ((this.data.kinds.find(k => k.id === this.fresh.kind) || {}).steps || []).map(s => ({ ...s, state: 'no', takes: [] }));
      const t = this.thing && this.found();
      return t ? t.steps : [];
    }
    pickStep() {
      const steps = this.steps(), fits = steps.filter(s => this.wanted().includes(s.id));
      if (this.chosenStep && steps.some(s => s.id === this.step)) return;
      const next = fits.find(s => !DONE.includes(s.state)) || fits[0] || steps.find(s => !DONE.includes(s.state)) || steps[0];
      this.step = next ? next.id : null;
      this.chosenStep = false;
    }

    /** The files of the variant that waits on the chosen step: they go on into the new one unless he says otherwise. */
    waiting(here = step => step === this.step) {
      return this.versions.filter(v => v.state === 'cur' && v.kept && here(v.step)).flatMap(v => v.files.filter(f => f.since === v.version));
    }
    held() { return this.withWaiting ? [...this.kept, ...this.waiting()] : this.kept; }
    /** The step or what goes on from it has changed: what each file will be is told anew. */
    again() { this.weigh(); this.rows.forEach(r => { if (r.show) r.show(); }); this.count?.(); }

    /** What the chosen thing has already: a new clip or sound stands beside those, or takes the place of one of them. */
    readKept() {
      const t = !this.fresh && this.thing && this.found(), id = t && (t.package || t.steps.some(s => s.takes.some(k => k.package))) ? t.id : null;
      if (id === this.keptOf) return;   // it is read already, or being read
      Object.assign(this, { keptOf: id, kept: [], versions: [], unread: '' });
      this.reading = this.readThing(id);
    }
    async readThing(id) {
      if (id) {
        try {
          const got = await api(this.projectId, `/conveyor/things/${encodeURIComponent(id)}/packages`);
          if (this.keptOf !== id) return;
          this.versions = got.versions;
          this.kept = (got.versions.find(v => v.version === got.current) || { files: [] }).files;
        } catch (e) { if (this.keptOf !== id) return; Object.assign(this, { keptOf: null, unread: `Что уже есть у вещи, не прочиталось: ${e.message}. Файлы, которые ждут решения, останутся вместе с новыми.` }); }
      }
      this.sayStep?.();
      this.again();
    }

    drawWhere() {
      if (!this.data || !this.data.enabled) return;
      this.readKept();
      const t = !this.fresh && this.thing && this.found();
      if (t) put(this.where, el('div', { class: 'pk-thing' }, el('b', {}, t.name), el('span', { class: 'cx-muted' }, t.kind_title),
        button('Другая вещь', () => { this.other(); }, 'pk-link')), this.stepField());
      else if (this.fresh && this.fresh.card) put(this.where, el('div', { class: 'pk-thing' }, el('b', {}, this.fresh.name), el('span', { class: 'cx-muted' }, 'ещё не на конвейере: встанет на него вместе с файлами'),
        button('Другая вещь', () => { this.other(); }, 'pk-link')), this.stepField());
      else if (this.fresh) put(this.where, ...this.freshFields());
      else this.drawThings();
    }

    /** What the page said of its own thing is not true of another one. */
    other() { this.thing = this.fresh = null; this.have.clear(); this.chosenStep = false; this.drawWhere(); this.drawFiles(); }

    stepField() {
      const steps = this.steps();
      const pick = el('select', { 'aria-label': 'Шаг' }, steps.map(s => el.option({ value: s.id, selected: s.id === this.step }, `${s.title}${s.state === 'no' ? '' : ` — ${STEP_WORD[s.state] || s.state}`}`)));
      const note = el('p', { class: 'cx-muted pk-hint' }), lost = el('p', { class: 'cx-warn pk-lost' }), going = el('span', {});
      const stay = el('label', { class: 'pk-tick pk-stay' }, el.check({ checked: this.withWaiting, on: { change: ev => { this.withWaiting = ev.target.checked; say(); this.again(); } } }), going);
      const say = () => {
        const s = steps.find(x => x.id === this.step), last = s && s.takes[s.takes.length - 1], goes = last ? this.waiting() : [];
        const beside = this.rows.some(r => r.on && r.role) && this.rows.every(r => !r.on || worn(r.role)) && !(this.withWaiting && goes.some(f => !worn(f.role)));
        stay.hidden = !goes.length;
        going.textContent = `Добавить к варианту ${last ? last.n : ''}, который ждёт решения: ${counted(goes.length, 'файл', 'файла', 'файлов')}`;
        lost.textContent = this.unread; lost.hidden = !this.unread;
        const instead = s && WAITS.includes(s.state) && last && !(goes.length && this.withWaiting) ? `Здесь уже ждёт решения вариант ${last.n}. Новый его заменит.` : '';
        note.textContent = !s ? '' : beside ? `Здесь только то, что надето на персонажа: решение будет о нём, а сам шаг останется как есть. ${instead}`.trim() : s.state === 'ok' ? 'Шаг уже принят. Новые файлы откроют его заново, прежние останутся в истории.'
          : s.state === 'skip' ? 'Шаг был пропущен. Новые файлы откроют его.' : s.state === 'made' ? 'Шаг закрыт файлами проекта. Новые файлы откроют его заново.'
            : instead;
        note.hidden = !note.textContent;
      };
      pick.addEventListener('change', () => { this.step = pick.value; this.chosenStep = true; say(); this.again(); });
      this.sayStep = say;
      say();
      return el('div', { class: 'pk-step' }, el('label', {}, el('span', {}, 'К какому шагу это относится'), pick), stay, note, lost);
    }

    drawThings() {
      const host = el('ul', { class: 'pk-things' });
      const paint = () => {
        const q = this.query.trim().toLowerCase(), wanted = this.wanted();
        // what stands at such a step now comes first, then what has it ahead, then what has it behind
        const rank = t => { const s = t.steps.filter(x => wanted.includes(x.id)); return wanted.includes((t.steps[t.current] || {}).id) ? 0 : s.some(x => !DONE.includes(x.state)) ? 1 : s.length ? 2 : 3; };
        const rows = this.data.things.filter(t => !q || t.name.toLowerCase().includes(q)).map(t => [rank(t), t]).filter(([r]) => q || r < 3 || !wanted.length)
          .sort((a, b) => a[0] - b[0] || a[1].name.localeCompare(b[1].name, 'ru'));
        put(host, ...rows.slice(0, NEAR).map(([, t]) => el('li', {}, el.action({ class: 'pk-row', 'data-thing': t.id,
          on: { click: () => { this.thing = t.id; this.chosenStep = false; this.pickStep(); this.drawWhere(); } } },
        el('span', { class: 'pk-row-n' }, t.name), el('span', { class: 'cx-muted' }, meta([t.kind_title, t.version ? `v${t.version}` : '']))))),
        rows.length > NEAR ? el('li', { class: 'cx-muted pk-hint' }, `Ещё ${rows.length - NEAR}: найдите по имени.`) : '',
        rows.length ? '' : el('li', { class: 'cx-muted pk-hint' }, q ? 'Такой вещи нет.' : this.data.things.length ? 'Вещей, которым подходят эти файлы, нет. Найдите вещь по имени или создайте новую.' : 'Вещей пока нет: создайте первую.'));
      };
      const find = el.search({ placeholder: 'Найти вещь', 'aria-label': 'Найти вещь', value: this.query, on: { input: ev => { this.query = ev.target.value; paint(); } } });
      put(this.where, el('div', { class: 'pk-find' }, find, button('+ Новая вещь', () => { this.fresh = { kind: this.kindFor(), name: '' }; this.pickStep(); this.drawWhere(); this.where.querySelector('input').focus(); }, 'secondary')), host);
      paint();
    }

    kindFor() {
      const wanted = this.wanted();
      return (wanted.map(s => this.data.kinds.find(k => k.steps.some(x => x.id === s))).find(Boolean) || this.data.kinds[0]).id;
    }

    freshFields() {
      const wanted = this.wanted(), fits = this.data.kinds.filter(k => k.steps.some(s => wanted.includes(s.id))), rest = this.data.kinds.filter(k => !fits.includes(k));
      const option = k => el.option({ value: k.id, selected: k.id === this.fresh.kind }, k.title);
      const kind = el('select', { 'aria-label': 'Вид вещи' }, fits.length ? [fits.map(option), rest.length ? el('optgroup', { label: 'другие виды' }, rest.map(option)) : null] : rest.map(option));
      kind.addEventListener('change', () => { this.fresh.kind = kind.value; this.chosenStep = false; this.pickStep(); this.drawWhere(); });
      const name = el('input', { type: 'text', maxlength: '120', value: this.fresh.name, placeholder: 'Например: Сундук', on: { input: ev => { this.fresh.name = ev.target.value; } } });
      return [el('div', { class: 'pk-fields' }, el('label', {}, el('span', {}, 'Название новой вещи'), name), el('label', {}, el('span', {}, 'Вид'), kind)), this.stepField(),
        button('Выбрать из списка', () => { this.fresh = null; this.drawWhere(); }, 'pk-link')];
    }

    // -- the files

    drawFiles() {
      const rows = this.rows.map(r => {
        const role = () => this.roles.find(x => x.id === r.role);
        const several = () => Boolean((role() || {}).many) && r.role !== 'preview';
        // a thing that is put on has one file of a kind: the name says whose it is, there is nothing to stand beside
        const choice = () => several() && !worn(r.role);
        const label = el('input', { type: 'text', maxlength: '60', placeholder: 'имя, если таких несколько', 'aria-label': `Имя файла ${r.name}`, value: r.label,
          on: { input: ev => { r.label = ev.target.value; r.replace = false; if (worn(r.role)) this.weigh(); beside.value = instead(); told(); } } });
        // files of this kind the thing has already; the same name takes the place of one, no name stands beside them
        const there = () => (choice() ? this.held().filter(f => f.role === r.role) : []);
        const instead = () => { const name = r.label.trim(), f = (name || r.replace) && there().find(x => (x.label || '') === name); return f ? f.file : ''; };
        const beside = el('select', { 'aria-label': `Рядом или вместо: ${r.name}`, on: { change: () => {
          const f = there().find(x => x.file === beside.value);
          Object.assign(r, { label: f ? f.label || '' : '', replace: Boolean(f) });
          label.value = r.label; label.hidden = Boolean(f); told();
        } } });
        const state = el('small', { class: 'pk-fate' });
        const told = () => {
          const [said, look] = this.fate(r);
          state.textContent = r.on || !r.role || r.same ? said || '' : 'не берётся'; state.className = `pk-fate ${r.on || !r.role ? look || '' : ''}`; state.hidden = !state.textContent;
          this.count?.();
        };
        const pick = el('select', { 'aria-label': `Что это: ${r.name}` }, el.option({ value: '' }, '— что это —'),
          this.roles.filter(x => !x.files.length || x.files.includes(r.kind)).map(x => el.option({ value: x.id, selected: x.id === r.role }, x.title)));
        const on = el.check({ checked: r.on, disabled: Boolean(r.problem), 'aria-label': `Взять ${r.name}` });
        r.show = () => {
          on.checked = r.on; pick.value = r.role || ''; line.classList.toggle('off', !r.on);
          put(beside, el.option({ value: '' }, 'Добавить к тем, что есть'), there().map(f => el.option({ value: f.file }, `Вместо «${f.label || f.file}»`)));
          beside.value = instead(); beside.hidden = !there().length; label.hidden = !several() || r.replace;
          label.placeholder = worn(r.role) ? 'что это за вещь: Кепка' : 'имя, если таких несколько';
          told();
        };
        const redo = () => { Object.assign(r, { same: false, chosen: true }); r.show(); this.alone(r); this.follow(); this.drawWhose(); this.drawAbout(); };
        pick.addEventListener('change', () => { r.role = pick.value || null; r.replace = false; r.on = Boolean(r.role) && !r.problem; redo(); });
        on.addEventListener('change', () => { r.on = on.checked; redo(); });
        const line = el('li', { class: `pk-file${r.on ? '' : ' off'}`, 'data-from': r.from }, on,
          el('a', { href: fileUrl(this.projectId, r.path), target: '_blank', rel: 'noopener', title: 'Посмотреть в новой вкладке' }, picture(this.projectId, r)),
          el('span', { class: 'pk-file-n' }, r.name, el('small', {}, meta([r.of, sizeOf(r.size)])), state, r.problem ? el('small', { class: 'pk-bad' }, r.problem) : null),
          el('span', { class: 'pk-file-r' }, pick, beside, label));
        r.show();
        return line;
      });
      const input = el.file({ multiple: true, hidden: true });
      input.addEventListener('change', () => this.upload([...input.files].map(file => ({ file }))));
      const tally = el('span', { class: 'cx-muted' });
      this.count = () => { tally.textContent = this.tally(); };
      this.count();
      put(this.list, el('h4', {}, 'Файлы ', tally),
        rows.length ? el('ul', { class: 'pk-files' }, rows) : null,
        this.sending || !rows.length ? el('p', { class: 'cx-muted', role: 'status' }, this.sending || (this.busy ? 'Смотрю файлы…' : 'Файлов пока нет: добавьте их с компьютера или из проекта.')) : null,
        el('div', { class: 'pk-acts' }, button(this.busy === 'upload' ? 'Загружаю…' : '+ С компьютера', () => input.click(), 'secondary small', { disabled: Boolean(this.busy) }), input,
          button('+ Из проекта', () => { this.finding = !this.finding; this.drawFiles(); }, 'secondary small', { 'aria-expanded': String(this.finding), disabled: Boolean(this.busy) })),
        this.finding ? this.finder() : null);
    }

    /** The step follows the files until it is chosen by hand. */
    follow() { this.sayStep?.(); if (this.data && this.data.enabled) { const was = this.step; this.pickStep(); if (was !== this.step || (!this.thing && !this.fresh)) { this.drawWhere(); this.again(); } } }

    /** ``files``: ``[{file, role}]``; the role is there when the file was put on a place of its own on the page. */
    async upload(files) {
      if (!files.length) return;
      if (this.busy) { this.later.push(() => this.upload(files)); return; }
      this.busy = 'upload'; this.fail('');
      const was = this.sources.length, bad = [];
      if (was + files.length > AT_ONCE) { bad.push(`За один раз берётся до ${AT_ONCE} файлов: остальные добавьте следующим разом`); files = files.slice(0, Math.max(0, AT_ONCE - was)); }
      for (const [i, { file, role, worn, made_from }] of files.entries()) {
        this.sending = files.length > 1 ? `Загружаю ${i + 1} из ${files.length}: ${file.name}` : `Загружаю ${file.name}…`;
        this.drawFiles();
        try {
          const asset = await window.BBWorkbench.upload(this.projectId, file);
          this.sources.push({ from: `asset:${asset.asset}`, made_from: made_from || [], role: role || '', worn: worn || '' });
        } catch (e) { bad.push(`${file.name}: ${e.message}`); }
        if (!this.node.isConnected) return;   // he has closed the window meanwhile
      }
      const said = bad.join('. ');
      this.busy = this.sending = '';
      await this.plan(this.sources.length - was);
      if (said) this.fail(said);
      this.follow();
      this.next();
    }

    finder() {
      const kind = el('select', { 'aria-label': 'Какой файл искать' }, FIND_KINDS.map(([v, t]) => el.option({ value: v }, t)));
      const q = el.search({ placeholder: 'Имя или папка', 'aria-label': 'Найти файл проекта' }), host = el('ul', { class: 'pk-things' });
      let files = null, turn = 0;
      const paint = () => {
        const words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const hits = (files || []).filter(f => words.every(w => f.path.toLowerCase().includes(w)));
        put(host, ...(files ? hits.slice(0, NEAR).map(f => el('li', {}, el.action({ class: 'pk-row', on: { click: () => this.add(`product:${f.path}`) } },
          el('span', { class: 'pk-row-n' }, f.name || nameOf(f.path)), el('span', { class: 'cx-muted' }, f.path.split('/').slice(0, -1).join('/'))))) : [el('li', { class: 'cx-muted pk-hint' }, 'Ищу файлы проекта…')]),
        files && !hits.length ? el('li', { class: 'cx-muted pk-hint' }, 'Таких файлов нет.') : '', hits.length > NEAR ? el('li', { class: 'cx-muted pk-hint' }, `Ещё ${hits.length - NEAR}: уточните имя.`) : '');
      };
      const read = async () => {
        const mine = ++turn;
        files = null; paint();
        try { const got = await api(this.projectId, `/find?root=product&kind=${kind.value}`); if (mine === turn) { files = got.files; paint(); } } catch (e) { if (mine === turn) put(host, el('li', { class: 'cx-warn' }, e.message)); }
      };
      kind.addEventListener('change', read);
      q.addEventListener('input', paint);
      read();
      return el('div', { class: 'pk-finder' }, el('div', { class: 'pk-find' }, kind, q), host);
    }

    async add(from) {
      if (this.busy) { this.later.push(() => this.add(from)); return; }
      if (this.sources.some(s => s.from === from)) { this.finding = false; this.drawFiles(); return; }
      this.sources.push({ from, made_from: [] });
      this.finding = false;
      await this.plan(1);
      this.follow();
      this.next();
    }

    // -- whose the files are, asked once for a file and remembered

    unknown() { const used = new Set(this.rows.filter(r => r.on).flatMap(r => r.roots)); return this.roots.filter(r => used.has(r.sha) && !r.known); }

    drawWhose() {
      const ask = this.unknown(), known = [...new Set(this.rows.filter(r => r.on).flatMap(r => r.outside).map(t => `${t.license} — ${t.source}`))];
      const names = ask.map(r => r.name).join(', ');
      const radio = (value, text) => el('label', { class: 'pk-tick' }, el.radio({ name: 'pk-whose', value, checked: this.origin === value, on: { change: () => { this.origin = value; this.drawWhose(); const i = this.whose.querySelector('input[type=text]'); if (i) i.focus(); } } }), text);
      const field = (key, title, more) => el('label', {}, el('span', {}, title), el('input', { type: 'text', maxlength: '300', value: this[key], ...more, on: { input: ev => { this[key] = ev.target.value; } } }));
      this.whose.hidden = !ask.length && !known.length;
      put(this.whose, ...(ask.length ? [el('h4', {}, ask.length === 1 ? `Чей файл ${names}?` : `Чьи это файлы: ${names}?`),
        el('div', { class: 'pk-ticks' }, radio('own', 'Мой'), radio('outside', 'Со стороны')),
        this.origin === 'outside' ? el('div', { class: 'pk-fields' }, field('source', 'Откуда: адрес или имя автора'), field('license', 'На каких условиях', { list: 'pk-licenses' }), el('datalist', { id: 'pk-licenses' }, LICENSES.map(l => el.option({ value: l })))) : ''] : []),
      ...known.map(k => el('p', { class: 'cx-muted pk-hint' }, `Условия файлов со стороны: ${k}`)));
    }

    // -- the rest

    drawAbout() {
      // of the files that will be saved, not of all that lie here
      const on = this.rows.filter(r => r.on), made = this.made.filter(m => on.some(r => r.made_with.includes(m.id))), needs = this.needs.filter(n => on.some(r => r.needs.includes(n.thing)));
      const tick = (key, text, title) => el('label', { class: 'pk-tick', title }, el.check({ checked: this[key], on: { change: ev => { this[key] = ev.target.checked; } } }), text);
      put(this.about, el('label', { class: 'pk-note' }, el('span', {}, 'Что сделано (необязательно)'), el('textarea', { rows: '2', maxlength: '3900', on: { input: ev => { this.text = ev.target.value; } } }, this.text)),
        el('div', { class: 'pk-ticks' }, tick('temporary', 'Временное: потом заменить настоящим', 'Перед выпуском программа покажет всё временное'), made.length ? null : tick('ai', 'Сделано нейросетью')),
        made.length ? el('p', { class: 'cx-muted pk-hint' }, `Чем сделано: ${made.map(m => m.title).join(', ')}${on.some(r => r.ai) ? ' (нейросеть)' : ''}`) : '',
        ...needs.map(n => el('p', { class: 'cx-muted pk-hint' }, `Сделано из вещи «${n.name}», версия ${n.version}${n.newer ? ` (сейчас ${n.now})` : ''}`)));
    }

    /** A thing made here for files that were not saved into it is taken back: nobody asked for an empty one. */
    async leave() {
      const id = this.born, at = `/conveyor/things/${encodeURIComponent(id)}`;
      if (!id || (this.result && this.result.thing === id)) return;
      try {
        // the answer about a saving may be lost on the way: what has a package stays
        if ((await api(this.projectId, `${at}/packages`)).versions.length) return;
        await fetch(`${base(this.projectId)}${at}`, { method: 'DELETE' });
      } catch (e) { return; }
      saved(this.projectId, id);
    }

    async send(accept) {
      if (this.busy || !this.data) return;
      const on = this.rows.filter(r => r.on);
      if (!this.thing && !this.fresh) { this.fail('Выберите вещь или создайте новую.', this.where.querySelector('input')); return; }
      if (this.fresh && !this.fresh.name.trim()) { this.fail('Назовите новую вещь.', this.where.querySelector('input')); return; }
      if (!on.length) { this.fail('Отметьте хотя бы один файл.'); return; }
      if (on.some(r => !r.role)) { this.fail('Скажите, что это за файл: выберите из списка рядом с ним.', this.list.querySelector('select')); return; }
      const whose = on.find(r => worn(r.role) && !r.label.trim());
      if (whose) { this.fail(`Впишите, что это за вещь на персонаже: ${whose.name}.`, this.list.querySelector(`[aria-label="Имя файла ${CSS.escape(whose.name)}"]`)); return; }
      if (this.unknown().length && !this.origin) { this.fail('Скажите, чьи это файлы.', this.whose.querySelector('input')); return; }
      if (this.unknown().length && this.origin === 'outside' && (!this.source.trim() || !this.license.trim())) { this.fail('Для файла со стороны нужны источник и условия.', this.whose.querySelector('input[type=text]')); return; }
      this.busy = 'save';
      this.fail('');
      const press = accept ? this.accept : this.keep, was = press.textContent;
      press.textContent = 'Сохраняю…';
      this.node.querySelectorAll('button').forEach(b => { b.disabled = true; });
      try {
        await this.reading;   // whether anything waits on the step must be known before it is replaced
        if (this.fresh && this.fresh.card) {
          const { thing } = await api(this.projectId, '/conveyor/card/take', { name: this.fresh.card });
          this.data = await api(this.projectId, '/conveyor');
          Object.assign(this, { thing, born: thing, fresh: null });
        } else if (this.fresh) {
          const made = await api(this.projectId, '/conveyor/things', { kind: this.fresh.kind, name: this.fresh.name.trim() });
          this.data.things.push(made.thing);
          Object.assign(this, { thing: made.thing.id, born: made.thing.id, fresh: null });
        }
        const got = await api(this.projectId, `/conveyor/things/${encodeURIComponent(this.thing)}/packages`, { step: this.step, accept, with_waiting: this.withWaiting && Boolean(this.unread || this.waiting().length), text: this.text.trim(), temporary: this.temporary,
          ai: this.ai && !on.some(r => r.made_with.length) ? true : null, ...(this.unknown().length ? { origin: this.origin, license: this.license.trim(), source: this.source.trim() } : {}),
          files: on.map(r => ({ from: r.from, role: r.role, label: r.label.trim(), replace: Boolean(r.replace), made_from: r.made_from })) });
        this.result = { version: got.version, thing: got.thing.id, name: got.thing.name, step: this.step };
        this.busy = '';
        saved(this.projectId, this.thing);
        if (got.problem) throw new Error(`Файлы сохранены версией ${got.version} и ждут решения, но принять их не вышло: ${got.problem}. Нажмите «Сохранить и принять» ещё раз или решите в карточке.`);
        this.node.close();
      } catch (e) {
        this.busy = '';
        press.textContent = was;
        this.node.querySelectorAll('button').forEach(b => { b.disabled = false; });
        this.drawWhere();
        this.fail(e.message);
      }
    }
  }

  // ---------- the package in the card of a thing ----------

  function roleMatches(role, allowed) {
    return allowed.some(id => id.endsWith('*') ? String(role).startsWith(id.slice(0, -1)) : role === id);
  }
  function inputFiles(data, tool) {
    const roles = data.template?.inputs?.[tool.id] || [];
    if (!roles.length || data.temporary || data.missing) return [];
    const accepts = file => tool.resource_formats?.length ? tool.resource_formats.includes(extOf(file.path)) : tool.opens?.includes(file.kind);
    const matches = (data.versions || []).filter(v => v.version === data.current && v.state === 'acc' && v.kept && !v.temporary)
      .flatMap(v => (v.files || []).filter(file => file.path && !file.temporary && roleMatches(file.role, roles) && accepts(file) &&
        (tool.opens_kept !== false || !file.path.startsWith(HELD))).map(file => ({ ...file, version: v.version })));
    if (!matches.length) matches.push(...(data.sources || []).filter(file => file.state === 'source' &&
      file.thing === data.thing && file.path?.startsWith('product:') && file.ref && file.sha256 &&
      roleMatches(file.role, roles) && accepts(file)));
    return [...new Map(matches.map(file => [file.path, file])).values()];
  }
  function launch(project, id, data, tool) {
    const files = tool.id === 'dossier' ? [] : inputFiles(data, tool);
    const thing = { id, resource_id: data.resource_id || '', name: data.name, source: data.source, kind: data.template?.kind, tools: data.template?.tools || [],
      sources: files.filter(file => file.state === 'source') };
    const open = file => window.BBTools.openShop(tool, { project, thing, card: id,
      ...(file ? { open: file.path, sha256: file.sha256, role: file.role } : {}) });
    if (files.length < 2) return open(files[0]);
    const title = `${data.name} · ${tool.ui_title || tool.title} · ${files[0].state === 'source' ? 'из проекта' : 'версия ' + data.current}`;
    const dialog = el('dialog', { class: 'mb-dialog pk-dialog', 'aria-label': title }, el('h3', {}, title),
      el('div', { class: 'pk-body pk-inputs' }, 'Какой файл открыть?', files.map(file =>
        button([file.title, file.label, files.some(f => f !== file && nameOf(f.path) === nameOf(file.path)) ? place(file.path).path : nameOf(file.path)].filter(Boolean).join(' · '), () => { dialog.close(); open(file); }))),
      el('div', { class: 'pk-foot pk-acts' }, button('Отмена', () => dialog.close())));
    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
  }

  function dossier(project, card) {
    const tool = shopsOf(project).find(w => w.id === 'dossier');
    if (tool && card) window.BBTools.openShop(tool, { project, thing: null, card });
  }

  function toolButton(project, id, data, tool, before) {
    const files = inputFiles(data, tool), file = files.length === 1 && files[0];
    const suffix = file ? file.state === 'source' ? ' · из проекта' : ` · версия ${file.version}`
      : files.length ? ` · выбрать (${files.length})` : '';
    return button((tool.ui_title || tool.title) + suffix, () => {
      before?.(); launch(project, id, data, tool);
    }, 'secondary cv-sm', { title: file ? nameOf(file.path) : files.length ? 'Выбрать файл' : 'Открыть в контексте этой карточки' });
  }

  async function showPhysics(project, id, data, first) {
    const { physicsPanel } = await import('/static/kit/prop-physics.mjs');
    const models = shopsOf(project).find(t => t.id === 'models' && data.template?.tools?.includes(t.id));
    physicsPanel(project, id, first || { name: data.name }, { api, el, button, saved, fileUrl,
      openCard: card => dossier(project, card), openModel: models && (() => launch(project, id, data, models)) });
  }

  const resourceDetail = (project, id) => api(project, '/conveyor/packages?card=' + encodeURIComponent(id));

  async function openResource(project, id) {
    const body = el('div', { class: 'pk-body pk-inputs', role: 'status' }, 'Сверяю файлы карточки…');
    const title = el('h3', {}, 'Инструменты');
    const dialog = el('dialog', { class: 'mb-dialog pk-dialog', 'aria-label': 'Инструменты карточки' }, title, body,
      el('div', { class: 'pk-foot pk-acts' }, button('Закрыть', () => dialog.close())));
    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog); dialog.showModal();
    try {
      const data = await resourceDetail(project, id);
      if (!dialog.open) return;
      if (data.thing !== id) throw new Error('Карточку уже взяли в работу. Открой её заново из Досье.');
      title.textContent = data.name;
      const tools = shopsOf(project).filter(t => t.id !== 'dossier' && data.template?.tools?.includes(t.id));
      const sections = [];
      for (const ready of [true, false]) {
        const choices = tools.filter(t => !!inputFiles(data, t).length === ready);
        if (!choices.length) continue;
        sections.push(el('b', {}, ready ? 'Открыть файл' : 'Начать работу без файла'),
          el('div', { class: 'pk-resource-tools' }, choices.map(t => toolButton(project, id, data, t, () => dialog.close()))));
      }
      if (data.template?.kind === 'prop') {
        const physics = button('Физика и хват', async () => {
          physics.disabled = true; physics.textContent = 'Проверяю модель…';
          try {
            const view = await api(project, '/conveyor/cards?physics=true&thing=' + encodeURIComponent(id));
            if (!dialog.open) return;
            await showPhysics(project, id, data, view.items[0]);
            dialog.close();
          } catch (e) { physics.textContent = e.message; physics.disabled = false; }
        });
        sections.push(el('b', {}, 'Параметры предмета'), physics);
      }
      if (data.derived?.length) {
        sections.push(el('b', {}, 'Сохранённые результаты'), ...data.derived.map(f =>
          el('a', { class: 'pk-link', href: fileUrl(project, f.path), target: '_blank', rel: 'noopener' },
            meta([f.asset, f.file, f.state === 'outdated' ? 'исходник изменился' :
              f.state === 'linked' ? 'для этой карточки' : 'из этой карточки']))));
      }
      put(body, sections.length ? sections : 'Для этого вида ресурса пока доступны только материалы Досье.');
    } catch (e) { body.textContent = e.message; }
  }

  // Fetch again on a hand-off: an owner may have changed the accepted version in another tool.
  function resourcePicker(project, tool, stillHere) {
    if (!project || !tool || (!tool.resource_formats?.length && !tool.opens?.length) || tool.id === 'dossier') return null;
    return button('Из Досье', async () => {
      const title = 'Из Досье · ' + (tool.ui_title || tool.title);
      const search = el.search({ placeholder: 'Название, файл или ID ресурса', 'aria-label': 'Найти ресурс' });
      const results = el('div', { class: 'pk-inputs' });
      const info = el('span', { class: 'cv-small cv-mut', role: 'status' }, 'Читаю Досье…');
      const dialog = el('dialog', { class: 'mb-dialog pk-dialog', 'aria-label': title }, el('h3', {}, title),
        el('div', { class: 'pk-body pk-inputs' }, search, info, results),
        el('div', { class: 'pk-foot pk-acts' }, button('Закрыть', () => dialog.close())));
      dialog.addEventListener('close', () => dialog.remove());
      document.body.append(dialog); dialog.showModal();
      let choosing = false;
      const choose = async row => {
        if (choosing) return;
        choosing = true; info.textContent = 'Сверяю файлы карточки…';
        try {
          const data = await resourceDetail(project, row.thing);
          if (!dialog.open || !stillHere()) return;
          if (data.thing !== row.thing || (row.resource_id && data.resource_id !== row.resource_id) || data.template?.kind !== row.kind || !data.template?.tools?.includes(tool.id))
            throw new Error('Состав карточки изменился. Открой Досье заново.');
          dialog.close(); launch(project, row.thing, data, tool);
        } catch (e) { info.textContent = e.message; }
        finally { choosing = false; }
      };
      try {
        const { resources, templates, problem } = await api(project, '/conveyor/packages?resources=true');
        if (!dialog.open) return;
        const plans = new Map(templates.filter(t => t.tools.includes(tool.id)).map(t => [t.kind, t]));
        const rows = resources.filter(r => plans.has(r.kind) && !r.missing && !r.temporary).map(r => {
          const plan = plans.get(r.kind);
          const matches = Object.entries(r.roles).filter(([role]) => roleMatches(role, plan.inputs[tool.id]))
            .flatMap(([, files]) => files.approved || files.source || []).filter(f => tool.resource_formats?.length ? tool.resource_formats.includes(extOf(f.path)) : tool.opens.includes(f.kind));
          const state = matches.length > 1 ? 'Выбор файла' : matches.length ? (matches[0].state === 'source' ? 'Из проекта' : 'Версия ' + r.version) : 'Без файла';
          const hint = matches.length === 1 ? matches[0].file : r.source;
          return { ...r, title: plan.title, state, hint, ready: !!matches.length,
            words: [r.name, r.resource_id, plan.title, r.source, ...matches.map(f => f.file)].join(' ').toLowerCase() };
        }).sort((a, b) => Number(b.ready) - Number(a.ready) || a.name.localeCompare(b.name, 'ru', { numeric: true }));
        function draw(offset = 0) {
          const words = search.value.toLowerCase().trim().split(/\s+/);
          const found = rows.filter(r => words.every(w => r.words.includes(w)));
          info.textContent = problem || (found.length ? `Найдено · ${found.length}` : 'Подходящих карточек нет');
          const items = found.slice(offset, offset + 24);
          put(results, items.map(row => button([el('b', {}, row.name), el('small', {}, meta([row.title, row.state, row.hint, row.resource_id]))],
            () => choose(row), 'secondary small pk-resource')),
            offset ? button('Назад', () => draw(offset - 24)) : null,
            offset + items.length < found.length ? button('Далее', () => draw(offset + 24)) : null);
          results.parentNode.scrollTop = 0;
        }
        search.oninput = () => draw(); draw();
      } catch (e) { info.textContent = e.message; }
    }, 'secondary small tv-thing');
  }

  function toolMenu(project, thing, current, stillHere) {
    const card = () => thing.id.startsWith('d-') ? dossier(project, thing.source) : window.BBConnected.openThing(project, thing.id);
    const entries = [['Открыть карточку', card]];
    const picker = resourcePicker(project, shopsOf(project).find(w => w.id === current), stillHere);
    if (picker) entries.push(['Другой ресурс из Досье', () => picker.click()]);
    for (const id of thing.tools || []) {
      const tool = shopsOf(project).find(w => w.id === id);
      if (!tool || id === current) continue;
      entries.push([tool.ui_title || tool.title, async () => {
        let data;
        try { data = await resourceDetail(project, thing.id); }
        catch { if (stillHere()) card(); return; }
        if (!stillHere()) return;
        if (data.thing !== thing.id || (thing.resource_id && data.resource_id !== thing.resource_id) || !data.template?.tools.includes(id)) return card();
        launch(project, thing.id, data, tool);
      }]);
    }
    return window.BBConnected.moreMenu(entries, null, { words: thing.name + ' ▾', floats: true,
      name: 'Инструменты · ' + thing.name, kind: 'secondary small tv-thing' });
  }

  /** The block of one card: it lives between redraws of the page, so what is open in it stays open. */
  function block({ projectId, openFile, openThing, onRead }) {
    const node = el('details', { class: 'pk', hidden: true });
    const S = { thing: null, data: null, error: '', at: null, doors: null, turn: 0 };

    async function open(thing, fresh) {
      if (thing === S.thing && S.data && !fresh) return;
      if (thing !== S.thing) { Object.assign(S, { thing, data: null, at: null, doors: null }); node.open = false; node.hidden = true; }
      const turn = ++S.turn;
      try {
        const data = await api(projectId, `/conveyor/things/${encodeURIComponent(thing)}/packages`);
        if (turn !== S.turn) return;
        if (!S.data && (data.candidates?.length || data.template?.tools?.length)) node.open = true;
        S.data = data; S.error = '';
      } catch (e) { if (turn !== S.turn) return; S.error = e.message; }
      draw();
      if (onRead) onRead(S.data);
    }

    const shown = () => (S.data.versions || []).find(v => v.version === S.at) || (S.data.versions || []).find(v => v.state === 'cur') || (S.data.versions || []).find(v => v.version === S.data.current) || (S.data.versions || [])[0];
    const word = v => (v.state === 'merged' ? [`вошла в ${v.into}`, 'cv-mut'] : v.state === 'acc' && v.version !== S.data.current ? ['прошлая', 'cv-mut'] : STATE[v.state] || [v.state, 'cv-mut']);

    function roleTitle(role) {
      return S.data.template?.role_titles?.[role] || (S.data.roles || []).find(item => item.id === role)?.title || 'Файл без подписи роли';
    }

    function templateBlock() {
      const template = S.data.template;
      const candidates = (S.data.candidates || []).filter(candidate => !candidate.thing || candidate.thing === S.thing);
      if (!template && !candidates.length) return [];
      const sections = [];
      if (template) sections.push(el('section', { class: 'pk-template' },
        template.roles?.length ? el('details', { class: 'cv-small cv-mut' },
          el('summary', {}, 'Что хранится в карточке · ' + template.title),
          el('p', {}, template.roles.map(roleTitle).join(' · '))) : null,
        el('div', { class: 'pk-template-tools' }, (template.tools || []).map(id => {
          const tool = shopsOf(projectId).find(shop => shop.id === id);
          if (!tool) return null;
          return el('div', { class: 'pk-template-tool' }, toolButton(projectId, S.thing, S.data, tool));
        }))));
      if (template?.kind === 'prop') {
        const id = S.thing;
        const summary = el('span', { class: 'cv-small cv-mut' });
        let first = null;
        const review = button('Физика и хват', async () => {
          try {
            if (review.isConnected && id === S.thing) await showPhysics(projectId, id, S.data, first);
          } catch (e) { summary.textContent = e.message; }
        });
        sections.push(el('div', { class: 'pk-acts' }, review, summary));
        if (S.data.current || S.data.sources?.some(f => f.role === 'mesh')) {
          summary.textContent = S.data.current ? 'Измеряю принятую модель…' : 'Измеряю модель из проекта…';
          review.disabled = true;
          api(projectId, '/conveyor/cards?physics=true&thing=' + encodeURIComponent(id)).then(view => {
            first = view.items[0];
            summary.textContent = first?.problem || (first?.confirmed ? 'Принято · ' + first.mass_kg.toLocaleString('ru-RU', { maximumSignificantDigits: 5 }) + ' кг' : 'Проверьте размер, массу и хват');
          }).catch(e => { first = { name: S.data.name, problem: e.message }; summary.textContent = e.message; }).finally(() => { review.disabled = false; });
        } else summary.textContent = 'Сначала выбери модель для этого предмета.';
      }
      if (candidates.length) sections.push(el('section', { class: 'pk-candidates' }, el('b', {}, 'Кандидаты на приёмку'),
        candidates.map(candidate => el('div', { class: 'pk-candidate' },
          el('span', {}, `${roleTitle(candidate.role)} · ${candidate.state === 'outdated' ? 'устарел' : 'новый кандидат'}`),
          candidate.state === 'outdated' ? el('small', { class: 'cv-old' }, 'Основание устарело. Перед отправкой проверьте новую версию источника.') : null,
          candidate.path ? button('Открыть файл', () => openFile(candidate.path), 'secondary cv-sm') : null,
          candidate.path && candidate.role ? button(candidate.state === 'outdated' ? 'Всё равно вынести на приёмку' : 'Вынести на приёмку', () => save({ projectId, thing: S.thing,
            sources: [{ from: candidate.path, role: candidate.role }] }), 'secondary cv-sm') : null))));
      return sections;
    }

    function draw() {
      if (S.error) { node.hidden = false; put(node, el('summary', {}, 'Файлы вещи не прочитались'), el('p', { class: 'cv-stop cv-small' }, S.error)); return; }
      const v = S.data && (S.data.versions || []).length ? shown() : null;
      const extra = S.data ? templateBlock() : [];
      node.hidden = !v && !extra.length;
      if (!v && !extra.length) { node.replaceChildren(); return; }
      const [state, look] = v ? word(v) : ['пакет ещё не создан', 'cv-mut'];
      const bad = v ? v.checks.filter(c => !c.ok) : [], good = v ? v.checks.filter(c => c.ok) : [];
      put(node, el('summary', {}, el('b', {}, S.data.template?.tools?.length ? 'Инструменты и файлы' : 'Файлы вещи'), v ? el('span', { class: 'cv-mut' }, `версия ${v.version}`) : null, el('span', { class: look }, state),
        v ? el('span', { class: 'cv-mut' }, counted(v.files.length, 'файл', 'файла', 'файлов')) : null,
        v?.temporary ? el('span', { class: 'cv-tmp', title: 'Временная: перед выпуском её заменят настоящей' }, 'врем.') : null, v?.ai ? el('span', { class: 'cv-ai', title: 'Сделано нейросетью' }, 'ИИ') : null,
        bad.length ? el('span', { class: 'cv-old' }, counted(bad.length, 'замечание', 'замечания', 'замечаний')) : null),
      S.data.versions?.length > 1 ? el('div', { class: 'cv-takes', role: 'group', 'aria-label': 'Версии файлов вещи' }, S.data.versions.map(x => el.action({ class: `cv-tk${x === v ? ' on' : ''}${x.state === 'rej' ? ' rej' : ''}`, 'aria-pressed': String(x === v),
        on: { click: () => { S.at = x.version; S.doors = null; draw(); } } }, `${x.version} · ${word(x)[0]}`))) : null,
      v ? el('div', { class: 'cv-small cv-mut' }, meta([`Шаг «${v.step_title}»`, who(v.by), when(v.made_at), v.made_with.length ? `сделано: ${v.made_with.map(o => S.data.operations[o] || o).join(', ')}` : ''])) : null,
      v?.note ? el('div', { class: 'cv-note' }, v.note) : null,
      v?.comment && v.state === 'rej' ? el('div', { class: 'cv-wants' }, `Вернули: ${v.comment}`) : null,
      bad.map(c => el('div', { class: 'pk-warn' }, c.text)),
      v && !v.kept ? el('div', { class: 'cv-small cv-mut' }, 'Файлы этой версии убраны: хранятся принятая сейчас, прошлая и первая.') : null,
      v ? el('ul', { class: 'pk-files' }, v.files.map(f => fileRow(v, f))) : null,
      good.map(c => el('div', { class: 'cv-small cv-ok' }, c.text)),
      v?.measures?.texel_per_m ? el('div', { class: 'cv-small cv-mut' }, `Плотность текстуры: ${v.measures.texel_per_m} точек на метр`) : null,
      (v?.needs || []).map(n => el('div', { class: 'cv-small' }, 'Сделана из вещи ', button(n.name, () => openThing(n.thing), 'cv-linkbtn'), `, версия ${n.version}`, n.newer ? el('span', { class: 'cv-old' }, ` — у неё уже ${n.now}`) : '')),
      (v?.licenses || []).map(l => el('div', { class: 'cv-small cv-mut' }, `Со стороны: ${l.license} — ${l.source}`)), extra);
    }

    function fileRow(v, f) {
      const open = S.doors === f.file, doors = open ? targets(projectId, f, { id: S.thing, name: S.data.name }) : [];
      return el('li', { class: 'pk-file', 'data-file': f.file }, v.kept ? el.action({ class: 'pk-open', 'aria-label': `Открыть ${f.title}`, on: { click: () => openFile(f.path) } }, picture(projectId, f)) : null,
        el('span', { class: 'pk-file-n' }, f.title, f.label ? ` «${f.label}»` : '', f.new && v.from ? el('span', { class: 'pk-new' }, 'новый') : null, el('small', { title: f.file }, meta([f.of, sizeOf(f.size), f.temporary && !v.files.every(x => x.temporary) ? 'временный' : '']))),
        v.kept ? el('span', { class: 'pk-file-a' }, button('Открыть в…', () => { S.doors = open ? null : f.file; draw(); }, 'secondary cv-sm', { 'aria-expanded': String(open) })) : null,
        open ? el('div', { class: 'pk-doors' }, doors.length ? doors.map(t => el('div', {}, el('span', { class: 'cv-mut cv-small' }, t.title), el('div', {}, t.items.map(i => el.action({ class: 'cv-chip', on: { click: i.go } }, i.title)))))
          : el('span', { class: 'cv-mut cv-small' }, 'Инструментов, которые берут такой файл, пока нет.')) : null);
    }

    node.addEventListener('click', ev => ev.stopPropagation()); // the page around has buttons of its own
    return { node, open, close() { S.thing = null; S.data = null; S.turn++; node.hidden = true; node.replaceChildren(); }, get data() { return S.data; }, get thing() { return S.thing; },
      /** Remarks of the version that waits on this take, for the place where the decision is made. */
      remarks: number => (((S.data || {}).versions || []).find(v => v.version === number) || { checks: [] }).checks.filter(c => !c.ok) };
  }

  window.BBPackages = { place, fileUrl, nameOf, list, title, targets, makers, save, block, saved, toolMenu, openResource, resourcePicker };
}());
