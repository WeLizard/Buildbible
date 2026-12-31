// The first steps of a newcomer (server: onboarding/first_steps.py): where things are kept, what this computer has, the first
// project, an AI helper, the phone. Every step can be skipped, and the page never comes back by itself once it is closed.
(function () {
  'use strict';

  const el = globalThis.BBControls.shell;
  const plural = (n, ...forms) => window.BBWords.plural(n, ...forms);
  const page = () => window.BBConnected.page;
  const go = view => document.querySelector(`.nav-item[data-view="${view}"]`).click();
  const TITLES = { storage: 'Где хранить проекты', computer: 'Что уже есть на компьютере', project: 'Первый проект',
    agent: 'ИИ-помощник', phone: 'Телефон' };

  let data = null;
  let open; // the step that is unfolded; undefined: the first one nothing is decided about
  let moving = null; // the folder the data goes to while the Studio is closed

  const MB = 1024 ** 2, GB = 1024 ** 3; // as the machine bar counts them
  const size = bytes => (bytes == null ? '' : bytes < MB ? 'меньше 1 МБ' : bytes < GB ? `${Math.round(bytes / MB)} МБ`
    : `${(bytes / GB).toFixed(bytes < 10 * GB ? 1 : 0).replace('.', ',')} ГБ`);
  const remote = () => document.documentElement.dataset.publicGateway === 'true';
  const menu = () => document.querySelector('.nav-item[data-view="start"]');

  async function send(path, body, keep) {
    data = await page().api(path, { method: 'POST', body: JSON.stringify(body) });
    if (!keep) open = undefined;
    menu().hidden = !data.show;
    draw();
  }

  /** A press that goes to the server: the button waits, what went wrong is said beside it. */
  function press(attrs, label, work) {
    return el.action({ ...attrs, on: { click: async ev => {
      const button = ev.currentTarget, body = button.closest('.fs-body, .fs-foot, .fs-again-row');
      body.querySelectorAll('.cx-warn').forEach(w => w.remove());
      button.disabled = true;
      try { await work(); } catch (e) {
        body.append(el('p', { class: 'cx-warn', role: 'alert' }, e.message));
      }
      button.disabled = false;
    } } }, label);
  }
  const pass = (step, label) => press({ class: 'secondary' }, label, () => send('/api/start', { action: 'pass', step }));

  function folderRow(id, value, label, act, done) {
    const input = el('input', { id, type: 'text', value, maxlength: '1000', spellcheck: 'false', autocomplete: 'off' });
    const save = press({ class: 'primary' }, act, () => done(input.value.trim()));
    input.addEventListener('keydown', ev => { if (ev.key === 'Enter') save.click(); });
    return el('div', { class: 'fs-folder' }, el('label', { for: id }, label), input,
      el('div', { class: 'fs-acts' }, save,
        el.action({ class: 'secondary', on: { click: async () => { const chosen = await window.BBFolderPicker.pick(''); if (chosen) { input.value = chosen; input.focus(); } } } },
          'Выбрать папку…')));
  }

  function storage() {
    const home = data.projects_folder, own = data.data_folder;
    const add = () => folderRow('fs-home', home.path ? '' : home.suggested, home.path ? 'Ещё одна папка с проектами' : 'Папка для проектов',
      home.path ? 'Добавить' : 'Хранить здесь', folder => send('/api/start/folder', { folder }));
    const more = el('details', { class: 'fs-more' }, el('summary', {}, 'Добавить ещё одну папку'), home.path ? add() : null);
    return [
      el('p', {}, 'Проект для BuildBible — обычная папка: игра, книга, ролик, модель для печати. Выберите, где лежат или будут лежать ваши проекты. Если такой папки ещё нет, она создастся.'),
      el('p', { class: 'fs-dim' }, 'Рядом с проектами появится папка «_buildbible»: в ней задачи, оценки и история. В папки самих проектов BuildBible ничего не пишет.'),
      home.path ? el('p', { class: 'fs-path' }, el('b', {}, home.path), el('span', {}, `свободно ${size(home.free)}`)) : null,
      home.path ? more : add(),
      home.path ? null : el('p', { class: 'fs-dim' }, `На этом диске свободно ${size(home.suggested_free)}. Картинки, видео и модели занимают много места, поэтому лучше диск, где его больше.`),
      dataFolder(own),
    ];
  }

  function dataFolder(own) {
    const about = own.size.whole ? size(own.size.bytes) : `больше ${size(own.size.bytes)}`;
    const box = el('details', { class: 'fs-more', open: Boolean(own.failed || own.moved_from) },
      el('summary', {}, 'Данные самой Студии: ', el('span', {}, about)),
      el('p', { class: 'fs-path' }, el('b', {}, own.path), el('span', {}, `свободно ${size(own.free)}`)),
      el('p', { class: 'fs-dim' }, 'Здесь список проектов, настройки и временные картинки. Самих проектов тут нет.'),
      own.failed ? el('p', { class: 'cx-warn' }, own.failed) : null,
      own.moved_from ? el('p', { class: 'fs-said' }, 'Данные переехали. Прежняя папка осталась как запасная: ', el('b', {}, own.moved_from),
        '. Когда убедитесь, что всё на месте, удалите её сами.') : null,
      own.movable ? el('p', { class: 'fs-dim' }, 'Если на этом диске мало места, данные можно перенести. Студия закроется, скопирует их и откроется сама.') : null,
      own.movable ? folderRow('fs-data', '', 'Перенести в пустую или новую папку', 'Перенести', async folder => {
        await page().api('/api/start/data', { method: 'POST', body: JSON.stringify({ folder }) });
        moving = { from: own.path, to: folder };
        draw();
        await comeBack(own.path);
      }) : el('p', { class: 'fs-dim' }, own.why));
    return box;
  }

  /** The Studio is closed while its data is copied: ask until it answers from the new place, or says why it stayed. */
  async function comeBack(from) {
    const until = Date.now() + 30 * 60 * 1000;
    while (Date.now() < until) {
      await new Promise(done => setTimeout(done, 1500));
      let now = null;
      try { now = await page().api('/api/start'); } catch { continue; } // closed: that is what we wait for
      if (now.data_folder.path === from && !now.data_folder.failed) continue;
      data = now; moving = null; open = 'storage';
      draw();
      return;
    }
    moving = null;
    draw();
  }

  function computer() {
    const n = data.programs.length;
    return [
      n ? el('p', {}, `Нашлось ${n} ${plural(n, 'программа', 'программы', 'программ')}, с которыми BuildBible умеет работать. На странице проекта вы откроете их одной кнопкой.`)
        : el('p', {}, 'Знакомых программ не нашлось. Это не мешает: задачи, оценки и просмотр файлов работают без них.'),
      n ? el('ul', { class: 'fs-chips', 'aria-label': 'Найденные программы' }, data.programs.map(p => el('li', {}, p.title))) : null,
      el('p', { class: 'fs-dim' }, 'Поиск только смотрит, что установлено. Ничего не запускает, не меняет и никуда не отправляет.'),
      el('div', { class: 'fs-acts' }, press({ class: 'primary' }, 'Понятно', () => send('/api/start', { action: 'pass', step: 'computer' })),
        el.action({ class: 'secondary', on: { click: () => go('catalog') } }, 'Что ещё можно поставить')),
    ];
  }

  const choice = (title, about, act) => el('li', { class: 'fs-choice' },
    el.action({ on: { click: act } }, title), el('p', {}, about));

  function project() {
    const have = data.projects;
    return [
      have.length ? el('p', {}, have.length === 1 ? 'Проект подключён. Остальные добавятся так же.' : `Подключено ${have.length} ${plural(have.length, 'проект', 'проекта', 'проектов')}.`)
        : el('p', {}, 'С чего начать?'),
      have.length ? el('div', { class: 'fs-acts' }, have.slice(0, 4).map(p => el.action({ class: 'secondary',
        on: { click: () => document.dispatchEvent(new CustomEvent('bb:open-project', { detail: p.id })) } }, `Открыть «${p.name}»`))) : null,
      el('ul', { class: 'fs-choices' },
        choice('Проект уже есть', 'Укажите его папку. Студия покажет документы, картинки, модели и историю работы.', () => go('connected')),
        choice('Начать новый', 'Несколько вопросов о замысле, и Студия соберёт папку, этапы и подходящие инструменты.', () => go('wizard')),
        data.samples.filter(s => !s.project).map(s => el('li', { class: 'fs-choice' }, press({}, `Посмотреть пример «${s.title}»`, () => sample(s.id)),
          el('p', {}, s.about, ' ', el('span', { class: 'fs-dim' }, `Копия ляжет в ${data.projects_folder.path || data.projects_folder.suggested}, её можно менять и удалить.`))))),
      have.length ? null : el('div', { class: 'fs-acts' }, pass('project', 'Решу позже')),
    ];
  }

  async function sample(id) {
    const { project: put } = await page().api('/api/start/sample', { method: 'POST', body: JSON.stringify({ id }) });
    document.dispatchEvent(new CustomEvent('bb:open-project', { detail: put }));
  }

  function agent() {
    const { ready, others, known, connected } = data.agents, projects = data.projects;
    const connect = projects.length && ready.length;
    return [
      el('p', {}, 'BuildBible сделана для совместной работы: вы ставите задачи и принимаете результат, помощник делает свою часть. Он видит те же задачи, правки и оценки, что и вы, а решение остаётся за вами.'),
      connected ? el('p', { class: 'fs-said' }, 'Помощник подключён. Другому проекту или второй программе он подключается так же.') : null,
      ready.length ? el('p', {}, projects.length ? 'Выберите помощника, и Студия покажет, что запишет в его настройки, до того как запишет.'
        : `На компьютере есть ${ready.map(a => a.title).join(' и ')}. Подключить можно, как только появится первый проект.`)
        : el('p', {}, `Помощников на компьютере не нашлось. Полностью подключаются ${known.join(' и ')}: установите один из них, и он появится здесь.`),
      connect ? el('div', { class: 'fs-acts' }, ready.map((a, i) => el.action({ class: i || connected ? 'secondary' : 'primary',
        on: { click: () => document.dispatchEvent(new CustomEvent('bb:connect-agent', { detail: { id: projects[0].id, client: a.id } })) } }, `Подключить ${a.title}`))) : null,
      connect && projects.length > 1 ? el('p', { class: 'fs-dim' }, `Подключится к проекту «${projects[0].name}». К остальным — на их страницах, раздел «Инструменты».`) : null,
      others.length ? el('p', { class: 'fs-dim' }, `Ещё нашлось: ${others.join(', ')}. Что умеет каждая из этих программ вместе с BuildBible, видно в разделе «Инструменты» на странице проекта.`) : null,
      el('p', { class: 'fs-dim' }, 'Всё в Студии работает и без ИИ.'),
      connected ? null : el('div', { class: 'fs-acts' }, pass('agent', 'Пока без ИИ')),
    ];
  }

  function phone() {
    return [
      el('p', {}, 'С телефона удобно смотреть результаты, ставить оценки и отвечать на вопросы помощника. Проекты остаются на этом компьютере.'),
      el('p', { class: 'fs-dim' }, 'Способов несколько: частная сеть, бесплатный адрес или свой сервер. Студия расскажет про каждый и ничего не откроет наружу без вас.'),
      el('div', { class: 'fs-acts' },
        el.action({ class: 'primary', on: { click: () => document.getElementById('mobile-device-open')?.click() } }, 'Настроить доступ с телефона'),
        pass('phone', 'Не сейчас')),
    ];
  }

  const BODIES = { storage, computer, project, agent, phone };

  function summary(step) {
    const { id, state } = step;
    if (id === 'storage') return state === 'done' ? data.projects_folder.path : 'папка для проектов и данные Студии';
    if (id === 'computer') return `найдено программ:\u00a0${data.programs.length}`;
    if (id === 'project') return state === 'done' ? data.projects.slice(0, 3).map(p => p.name).join(', ') : state === 'passed' ? 'решите позже' : 'готовый, новый или пока никакого';
    if (id === 'agent') return state === 'done' ? 'подключён' : state === 'passed' ? 'пока без него' : 'по желанию';
    return state === 'passed' ? 'не сейчас' : 'по желанию';
  }

  /** The list of programs is only to be read: once read, that is done, not left out. */
  const seen = step => step.state === 'done' || (step.id === 'computer' && step.state === 'passed');

  function stepRow(step, n) {
    const shown = open === step.id, body = `fs-body-${step.id}`;
    return el('li', { class: `fs-step is-${seen(step) ? 'done' : step.state}${shown ? ' is-shown' : ''}` },
      el('h3', {}, el.action({ class: 'fs-head', 'aria-expanded': String(shown), 'aria-controls': body, on: { click: () => { open = shown ? null : step.id; draw(); } } },
        el('span', { class: 'fs-n', 'aria-hidden': 'true' }, seen(step) ? '✓' : String(n + 1)),
        el('span', { class: 'fs-title' }, TITLES[step.id]),
        el('span', { class: 'fs-sum' }, seen(step) ? el('span', { class: 'fs-hid' }, 'Готово: ') : null, summary(step)))),
      shown ? el('div', { class: 'fs-body', id: body }, BODIES[step.id]()) : null);
  }

  function draw() {
    const host = document.getElementById('first-steps');
    if (!host || !data) return;
    if (moving) {
      host.replaceChildren(el('h2', { class: 'section-title' }, 'Переношу данные'),
        el('p', { class: 'fs-lead', role: 'status' }, `Студия закрылась и копирует данные в «${moving.to}». Когда закончит, откроется сама. Эту страницу закрывать не нужно.`),
        el('div', { class: 'fs-bar' }, el('i')));
      return;
    }
    if (open === undefined) open = (data.steps.find(s => s.state === 'open') || {}).id || null;
    const left = data.left;
    host.replaceChildren(
      el('div', { class: 'fs-main' },
        el('h2', { class: 'section-title' }, left ? 'Первые шаги' : 'Всё готово'),
        el('p', { class: 'fs-lead' }, left ? 'Здесь вы и ваши ИИ-помощники ведёте проекты вместе. Пять коротких шагов, и можно начинать. Любой шаг можно пропустить.'
          : 'Можно работать. Всё, что вы выбрали, меняется потом: места проектов в «Добавить проекты», помощники на странице проекта.'),
        el('ol', { class: 'fs-steps' }, data.steps.map(stepRow)),
        el('div', { class: 'fs-foot' }, press({ class: left ? 'secondary' : 'primary' }, left ? 'Пропустить и открыть Студию' : 'Открыть Студию',
          async () => { await send('/api/start', { action: 'close' }); go(data.projects.length ? 'attention' : 'connected'); }))),
      el('img', { class: 'fs-pic', src: '/static/tools/first-steps.webp', alt: '', width: '840', height: '1269' }));
  }

  async function render() {
    const host = document.getElementById('first-steps');
    if (moving) return;
    if (!data) host.replaceChildren(el('p', { class: 'cx-muted', role: 'status' }, 'Смотрю, что есть на компьютере…'));
    try {
      data = await page().api('/api/start');
      open = undefined;
      draw();
      if (!data.known) { // from now on the steps stay in the menu until he closes them
        // Nothing on the page changes by it, so it is not drawn again: he may already be typing his folder there.
        const { known, show } = await page().api('/api/start', { method: 'POST', body: JSON.stringify({ action: 'open' }) });
        Object.assign(data, { known, show });
        menu().hidden = !show;
      }
    } catch (e) {
      host.replaceChildren(el('p', { class: 'cx-warn' }, e.message),
        el('div', { class: 'fs-acts' }, el.action({ class: 'secondary', on: { click: render } }, 'Попробовать ещё раз')));
    }
  }

  /** A new Studio with no projects opens here; one whose owner has closed the steps opens on the page that adds projects. */
  async function begin() {
    let show = false;
    const here = document.querySelector('.view-section.active');
    try { show = !remote() && (await page().api('/api/start/wanted')).show; } catch { /* seen from a phone or a site: not for them */ }
    if (document.querySelector('.view-section.active') === here) go(show ? 'start' : 'connected');  // else he has opened something himself meanwhile
  }

  document.addEventListener('DOMContentLoaded', async () => {
    if (remote()) return;
    document.querySelectorAll('[data-first-steps]').forEach(b => { b.hidden = false; b.addEventListener('click', () => { menu().hidden = false; go('start'); }); });
    try {
      const { show, samples } = await page().api('/api/start/wanted'), row = document.querySelector('#view-connected .fs-again-row');
      menu().hidden = !show;
      samples.forEach(s => {
        const button = press({ class: 'fs-again', title: s.about }, `Посмотреть пример «${s.title}»`, async () => { await sample(s.id); button.remove(); });
        row.append(button);
      });
    } catch { /* the menu does without it */ }
  });

  window.BBFirstSteps = { render, begin };
})();
