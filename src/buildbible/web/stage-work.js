// «Путь» (V-96): what is being done on a stage — its tasks and its things — and laying tasks out by stages.
// Data: ``work`` of GET /api/connected/{id}/route (onboarding/stage_work.py). Text only through text nodes (CSP).
(function () {
  'use strict';

  const { plural } = window.BBWords;
  const LIMIT = 8; // rows of a list before «показать все»
  // Only what differs from «not started» is said: a quiet row is an ordinary open task.
  const TASK = { review: ['ждёт вашей приёмки', 'review'], returned: ['на доработке', 'blocked'], in_progress: ['в работе', 'in_progress'],
    blocked: ['ждёт', 'blocked'], accepted: ['принята', 'done'], done: ['сделана', 'done'] };
  const THING = { review: ['ждёт вашего решения', 'review'], checks: ['на проверках', 'in_progress'], stale: ['устарела', 'blocked'],
    product: ['посмотреть в продукте', 'review'], work: ['в работе', 'in_progress'], published: ['готова', 'done'] };
  const THING_ORDER = ['review', 'product', 'stale', 'checks', 'work', 'new', 'published'];
  const CLOSED = new Set(['accepted', 'done']);

  const el = globalThis.BBControls.shell;

  async function place(projectId, body) {
    const res = await fetch(`/api/connected/${encodeURIComponent(projectId)}/route/place`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Не удалось сохранить этапы задач');
    return data;
  }

  const tasksWord = n => `${n} ${plural(n, 'задача', 'задачи', 'задач')}`;
  const thingsWord = n => `${n} ${plural(n, 'вещь', 'вещи', 'вещей')}`;

  // Under the name of a stage: how much is open there. Finished work is not counted, zero is not said.
  function count(work, stageId) {
    const c = work && work.stages && work.stages[stageId];
    if (!c || (!c.tasks && !c.things)) return null;
    return [c.tasks ? tasksWord(c.tasks) : null, c.things ? thingsWord(c.things) : null].filter(Boolean)
      .map(text => text.replace(' ', '\u00a0')).join(' · ');
  }

  const chip = pair => (pair ? el('span', { class: `task-badge ${pair[1]}` }, pair[0]) : null);
  const tag = (text, hint) => el('span', { class: 'sw-tag', title: hint }, text);
  const GUESS = 'Догадка по словам в названии. Поправить — «Разложить по этапам»';

  function rowList(rows, build, label) {
    const list = el('ul', { class: 'sw-rows', 'aria-label': label });
    const more = el.action({ class: 'link sw-more', on: { click: () => draw(true) } }, `Показать все (${rows.length})`);
    const draw = all => {
      list.replaceChildren(...(all ? rows : rows.slice(0, LIMIT)).map(build));
      more.hidden = all || rows.length <= LIMIT;
      if (all) list.children[LIMIT].querySelector('button').focus();
    };
    draw(false);
    return [list, more];
  }

  function taskRow(task, ctx) {
    return el('li', { class: 'sw-row' },
      el.action({ class: 'sw-open', title: task.detail || null, on: { click: () => ctx.openTask(task.id) } }, task.title),
      task.basis === 'words' ? tag('похоже', GUESS) : null, chip(task.identity_requires_owner ? ['сверить код задачи', 'blocked'] : TASK[task.status]));
  }

  function thingRow(thing, ctx) {
    const pair = THING[thing.station];
    return el('li', { class: 'sw-row' },
      el.action({ class: 'sw-open', on: { click: () => ctx.openThing(thing.id, thing.step_id) } }, thing.name,
        el('span', { class: 'sw-sub' }, ` ${[thing.kind_title, thing.station === 'published' ? null : thing.step].filter(Boolean).join(' · ')}`)),
      chip(pair));
  }

  function column(title, open, done, build, name, tool) {
    const node = el('div', { class: 'sw-col' },
      el('div', { class: 'sw-head' }, el('h5', {}, title, open.length ? el('span', { class: 'sw-n' }, open.length) : null), tool));
    if (open.length) node.append(...rowList(open, build, title));
    if (done.length) {
      node.append(el('details', { class: 'sw-done' }, el('summary', {}, `${name} (${done.length})`), ...rowList(done, build, name)));
    }
    return node;
  }

  // The stage's work inside its panel; null when nothing is known to be done there.
  function panel(stage, view, ctx) {
    const work = view.work;
    if (!work) return null;
    const tasks = work.tasks.filter(t => t.stage === stage.id);
    const things = work.things.filter(t => t.stage === stage.id)
      .sort((a, b) => THING_ORDER.indexOf(a.station) - THING_ORDER.indexOf(b.station));
    if (!tasks.length && !things.length) return null;
    const split = (rows, closed) => [rows.filter(r => !closed(r)), rows.filter(closed)];
    const [open, done] = split(tasks, t => CLOSED.has(t.status));
    const [made, ready] = split(things, t => t.station === 'published');
    const lost = open.filter(t => t.basis === null).length;
    const lay = work.tasks.some(t => !CLOSED.has(t.status))
      ? el.action({ class: 'link', on: { click: () => ctx.lay() } }, 'Разложить по этапам') : null;
    return el('div', { class: 'sw' },
      lost ? el('p', { class: 'cx-muted sw-note' }, lost === open.length
        ? 'Этап этих задач никто не назвал, поэтому они показаны на текущем.'
        : `Для ${lost} из ${open.length} этап никто не назвал, поэтому они показаны на текущем.`) : null,
      el('div', { class: 'sw-cols' },
        tasks.length ? column('Задачи', open, done, t => taskRow(t, ctx), 'Сделаны', lay) : null,
        things.length ? column('Вещи', made, ready, t => thingRow(t, ctx), 'Готовы', null) : null));
  }

  function select(stages, value, first, label) {
    const node = el('select', { 'aria-label': label }, el.option({ value: '' }, first),
      ...stages.map(s => el.option({ value: s.id }, s.title)));
    node.value = value || '';
    return node;
  }

  const picked = {}; // project id -> what the owner chose in the list and has not saved: it outlives closing and redrawing

  // Lays the open tasks out by stages: whole sections of the task file first, single tasks where they differ.
  // A guess stays a guess until the owner chooses: only what he chose is saved as his word.
  function sheet(view, ctx) {
    const { sections, tasks } = view.work;
    const mine = picked[ctx.projectId] || (picked[ctx.projectId] = new Map());
    const rows = []; // {kind, key, was, by, part, select}
    const likely = id => `похоже: ${(view.stages.find(s => s.id === id) || {}).title || id}`;
    const save = el.action({ class: 'primary' }, 'Сохранить');
    const changed = () => rows.filter(r => r.select.value !== r.was);
    const sync = () => { save.disabled = !changed().length; };
    const control = ({ kind, key, was, by, first, label, part }) => {
      const id = `${kind}:${key}`;
      const pick = select(view.stages, mine.has(id) ? mine.get(id) : was, first, label);
      const note = tag('', null);
      const say = () => { note.textContent = was && pick.value === was && by !== 'owner' ? 'разложил агент' : ''; };
      pick.addEventListener('change', () => {
        if (pick.value === was) mine.delete(id);
        else mine.set(id, pick.value);
        say();
        sync();
      });
      rows.push({ kind, key, was, by, part, select: pick });
      say();
      return [note, pick];
    };
    const one = (task, part, whole) => {
      const guess = task.basis === 'words' && !(part && part.guess === task.stage) ? likely(task.stage) : null;
      const [note, pick] = control({ kind: 'tasks', key: task.id, was: task.basis === 'task' ? task.stage : '', by: task.by,
        first: guess || whole, label: `Этап задачи «${task.title}»`, part });
      return { guess, pick, row: el('li', { class: 'sw-lay-task' }, el('span', { class: 'sw-lay-name', title: task.title }, task.title), note, pick) };
    };
    const open = tasks.filter(t => !CLOSED.has(t.status) && !t.identity_requires_owner);
    const parts = sections.map(part => {
      const inside = open.filter(t => t.section === part.title);
      // A task that goes with its section is folded; one with a stage of its own is shown at once.
      const own = inside.filter(t => t.basis === 'task' || (t.basis === 'words' && t.stage !== part.guess) || mine.has(`tasks:${t.id}`));
      const rest = inside.filter(t => !own.includes(t));
      const name = part.name || 'Задачи без раздела';
      const whole = part.name ? 'как весь раздел' : 'как все';
      const list = el('ul', { class: 'sw-lay-tasks' });
      const [note, pick] = control({ kind: 'sections', key: part.title, was: part.stage || '', by: part.by,
        first: part.guess ? likely(part.guess) : 'этап не указан', label: `Этап раздела «${name}»` });
      const guessed = [];
      // A stage named for the whole section is stronger than a guess about its task: the row says so at once.
      const follow = () => guessed.forEach(item => { item.pick.options[0].textContent = pick.value ? whole : item.guess; });
      const add = items => {
        const made = items.map(t => one(t, part, whole));
        guessed.push(...made.filter(m => m.guess));
        list.append(...made.map(m => m.row));
        follow();
        return made;
      };
      add(own);
      pick.addEventListener('change', follow);
      const more = rest.length ? el.action({ class: 'link sw-lay-more', on: { click: () => {
        more.remove();
        add(rest)[0].pick.focus();
      } } }, own.length ? `остальные ${tasksWord(rest.length)} по одной` : 'по одной') : null;
      return el('li', { class: 'sw-lay-part' }, el('div', { class: 'sw-lay-row' },
        el('span', { class: 'sw-lay-name' }, el('strong', {}, name), el('span', { class: 'sw-n' }, part.tasks), more), note, pick), list);
    });
    const loose = open.filter(t => t.section === null);
    if (loose.length) {
      parts.push(el('li', { class: 'sw-lay-part' }, el('div', { class: 'sw-lay-row' },
        el('span', { class: 'sw-lay-name' }, el('strong', {}, 'Не из файла задач'), el('span', { class: 'sw-n' }, loose.length))),
      el('ul', { class: 'sw-lay-tasks' }, ...loose.map(t => one(t, null, 'этап не указан').row))));
    }
    const node = el('div', { class: 'rt-panel sw-lay', role: 'region', 'aria-label': 'Разложить задачи по этапам' },
      el('div', { class: 'rt-panel-head' }, el('div', { class: 'rt-panel-title' }, el('h4', { tabindex: '-1' }, 'Разложить задачи по этапам')),
        el('button', { class: 'secondary small', type: 'button', on: { click: () => ctx.laid(null) } }, 'Закрыть')),
      el('p', { class: 'cx-muted' }, 'Файл задач останется как есть: BuildBible запомнит этап у себя.'),
      el('ul', { class: 'sw-lay-parts' }, ...parts));
    const acts = el('div', { class: 'cx-row' }, save);
    save.addEventListener('click', async () => {
      save.disabled = true;
      const body = { tasks: {}, sections: {} };
      changed().forEach(r => { body[r.kind][r.key] = r.select.value || null; });
      // The owner's word about a section is stronger than an agent's earlier word about its task. The owner saves
      // what he sees, so a task the list shows on a stage of its own stays there.
      rows.filter(r => r.part && r.was && r.by !== 'owner' && r.select.value === r.was && body.sections[r.part.title])
        .forEach(r => { body.tasks[r.key] = r.was; });
      try {
        const work = await place(ctx.projectId, body);
        mine.clear();
        ctx.laid(work);
      } catch (e) { ctx.fail(e.message); sync(); }
    });
    if (window.BBRuns) {
      acts.append(window.BBRuns.assignButton({ projectId: ctx.projectId, kind: 'place', title: 'разложить задачи по этапам пути' }, { host: node }));
    }
    node.append(acts);
    sync();
    return node;
  }

  const pickers = {}; // project id -> Map(task id -> draws the picker of its open page anew)

  // One line of a task's page: its stage, changed right there. ``load`` gives the route with its work.
  function picker({ projectId, taskId, load, onSaved, fail }) {
    const host = el('div', { class: 'sw-pick' });
    const draw = view => {
      const task = view && view.work && view.work.tasks.find(t => t.id === taskId);
      if (!task) { host.replaceChildren(); return; }
      if (task.identity_requires_owner) { host.replaceChildren(tag('Сверьте код задачи', 'Размещение недоступно до сверки')); return; }
      const title = (view.stages.find(s => s.id === task.stage) || {}).title || task.stage;
      const first = task.basis === 'section' ? `${task.section ? 'как весь раздел' : 'как все'}: ${title}` : task.basis === 'words' ? `похоже: ${title}` : 'не указан';
      const own = task.basis === 'task' ? task.stage : '';
      const pick = select(view.stages, own, task.basis === 'task' ? 'не указан' : first, 'Этап задачи');
      pick.addEventListener('change', async () => {
        pick.disabled = true;
        try {
          const work = await place(projectId, { tasks: { [taskId]: pick.value || null } });
          const now = await load(); // the route may have been read again meanwhile
          now.work = work;
          draw(now);
          host.querySelector('select')?.focus();
          if (onSaved) onSaved();
        } catch (e) { pick.value = own; pick.disabled = false; fail(e.message); }
      });
      host.replaceChildren(el('label', {}, el('span', { class: 'cx-muted' }, 'Этап'), pick));
    };
    (pickers[projectId] || (pickers[projectId] = new Map())).set(taskId, view => { if (!host.contains(document.activeElement)) draw(view); });
    load().then(draw).catch(() => host.replaceChildren()); // the route's own block says why it is not read
    return host;
  }

  // The tasks were laid out elsewhere on the page, or the route was read again: open pages of tasks say the new stage.
  const refresh = (projectId, view) => (pickers[projectId] || new Map()).forEach(draw => draw(view));

  window.BBStageWork = { count, panel, sheet, picker, refresh };
})();
