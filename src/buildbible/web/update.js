// The version of BuildBible at the foot of the menu and the window of its update (/api/updates, onboarding/updates.py). A newer version is
// said in that one line and nowhere else. The page stays open while the program is replaced and loads itself anew from the new one.
(function () {
  'use strict';

  const el = globalThis.BBControls.shell, { setChildren } = globalThis.BBControls;
  const HOUR = 3600 * 1000;
  const line = document.getElementById('nav-update');
  const root = document.documentElement.dataset;
  if (!line || root.publicGateway === 'true' || root.mobileDevice === 'true') return;

  let data = null, says = '', leaving = false, draw = () => {};

  async function ask(action) {
    const res = await fetch('/api/updates', action ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }) } : {});
    const got = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof got.detail === 'string' ? got.detail : 'Студия не ответила. Попробуйте ещё раз.');
    return got;
  }

  function show(got) {
    data = got;
    line.hidden = false;
    const step = data.work.step, news = data.newer || data.failed;
    line.classList.toggle('is-new', !!news);
    line.textContent = step ? `Обновляю до ${data.work.version}…` : data.newer ? `Вышла BuildBible ${data.newer.version}` : `BuildBible ${data.version}`;
    line.title = data.newer ? 'Что нового и как обновить' : 'Версия программы и обновления';
    draw();
  }

  const day = at => new Date(at * 1000).toLocaleString('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
  const mb = bytes => Math.round(bytes / 1024 ** 2);

  function going() {
    const { step, got, size, waits } = data.work;
    if (step === 'install') return [el('p', { role: 'status' }, 'Ставлю новую версию. Студия закроется и откроется сама, эта страница обновится вместе с ней. Закрывать её не нужно.'), el('div', { class: 'fs-bar' }, el('i'))];
    if (step === 'wait') return [el('p', { role: 'status' }, 'Новая версия скачана и проверена. Поставлю её, когда закончится эта работа:'), el('ul', { class: 'up-waits' }, waits.map(w => el('li', {}, w)))];
    return [el('p', { role: 'status' }, size ? `Скачиваю: ${mb(got)} из ${mb(size)} МБ` : `Скачиваю: ${mb(got)} МБ`),
      el('progress', { class: 'up-bar', max: size || 1, value: Math.min(got, size || 1), 'aria-label': 'Скачано' })];
  }

  const page = (href, words) => el('a', { href, target: '_blank', rel: 'noopener noreferrer' }, words);

  /** A copy of the sources is brought to the new version by the person: the steps are for this very copy. */
  function byHand(now, { way, commands, archive }) {
    if (way !== 'git') {
      return el('div', { class: 'up-hand' }, el('h4', {}, 'Как обновить'), el('p', {}, 'Эта копия скачана архивом. Закройте Студию, скачайте ', page(archive, `архив версии ${now.version} ↗`), ', распакуйте его в новую папку и запустите так же, как эту. Проекты и настройки лежат отдельно: они останутся.'),
        el('p', { class: 'tp-care' }, page(now.page, 'Страница выпуска ↗')));
    }
    const text = commands.join('\n'), copy = el.action({ class: 'secondary', on: { click: async () => {
      try { await navigator.clipboard.writeText(text); copy.textContent = 'Скопировано'; } catch (e) { copy.textContent = 'Не скопировалось: выделите команды сами'; }
    } } }, 'Скопировать команды');
    return el('div', { class: 'up-hand' }, el('h4', {}, 'Как обновить'), el('p', {}, 'Эта копия скачана через git. Закройте Студию, выполните эти команды в терминале и запустите её снова. Проекты и настройки останутся.'), el('pre', { tabindex: '0', 'aria-label': 'Команды обновления' }, text), copy,
      el('p', { class: 'tp-care' }, 'Если вы меняли код BuildBible, сначала сохраните свои правки в git: иначе он может отказаться обновлять. ', page(now.page, 'Страница выпуска ↗')));
  }

  function about() {
    const now = data.newer;
    const head = now ? `Вышла версия ${now.version}. У вас ${data.version}.` : data.asked_at ? `У вас последняя версия, ${data.version}.` : `У вас версия ${data.version}.`;
    return [el('p', { class: 'tg-lead' }, head),
      data.updated && data.updated.to === data.version && !now ? el('p', { class: 'tp-care' }, `Обновлена с ${data.updated.from} ${day(data.updated.at)}.`) : null,
      data.failed ? el('p', { class: 'cx-warn', role: 'alert' }, data.failed) : null,
      now && now.news ? el('div', { class: 'up-news', tabindex: '0', role: 'region', 'aria-label': 'Что нового' }, globalThis.BBMarkdown.render(now.news, { lines: false }).node) : null,
      now && data.can ? el('p', { class: 'tp-care' }, 'Студия закроется, поставит новую версию и откроется сама. Проекты, оценки и настройки останутся. Агенты, подключённые к BuildBible сейчас, потеряют связь: перезапустите их после обновления.') : null,
      now && data.itself && !data.can ? el('p', { class: 'tp-care' }, 'Установщика у этой версии нет. ', page(now.page, 'Страница выпуска ↗')) : null,
      now && data.by_hand ? byHand(now, data.by_hand) : null,
      el('p', { class: 'tp-care', role: 'status' }, says || data.silent || (data.asked_at ? `Проверено ${day(data.asked_at)}.` : data.first_at ? `Первый раз проверю ${day(data.first_at)}.` : ''))];
  }

  function open() {
    if (!data || document.querySelector('dialog.tp-dialog[open]')) return;
    const body = el('div', { class: 'tg-body' }), foot = el('div', { class: 'mb-dlg-actions' });
    const dialog = el('dialog', { class: 'mb-dialog tg-dialog tp-dialog tp-update', 'aria-labelledby': 'tp-update-title' }, el('h3', { id: 'tp-update-title', tabindex: '-1' }, 'Обновление BuildBible'), body, foot);
    const act = async action => {
      says = action === 'ask' ? 'Спрашиваю GitHub…' : '';
      foot.querySelectorAll('button').forEach(b => { b.disabled = true; });
      draw(true);
      try { const got = await ask(action); says = ''; show(got); if (got.work.step) follow(); } catch (e) { says = e.message; draw(); }
    };
    let buttons = '';  // what the row of buttons now holds: while a download is followed the window is drawn anew every 0.7 s
    const mine = draw = waiting => {
      const step = data.work.step;
      setChildren(body, ...(step ? going() : about()),
        step ? null : el('label', { class: 'up-auto' }, el('input', { type: 'checkbox', checked: data.auto, on: { change: ev => act(ev.target.checked ? 'auto_on' : 'auto_off') } }),
          el('span', {}, 'Раз в день проверять, нет ли новой версии. О вас и вашем компьютере ничего не передаётся.')));
      const now = JSON.stringify([step, data.can, data.newer && data.newer.version, !!waiting]);
      if (now === buttons) return;  // the same buttons stay: a finger on one of them is not lost under a new one
      buttons = now;
      setChildren(foot, step === 'download' || step === 'wait' ? el.action({ class: 'secondary', disabled: waiting, on: { click: () => act('stop') } }, 'Не обновлять сейчас') : null,
        !step && data.can ? el.action({ class: 'primary', disabled: waiting, on: { click: () => act('install') } }, `Обновить до ${data.newer.version}`) : null,
        !step ? el.action({ class: 'secondary', disabled: waiting, on: { click: () => act('ask') } }, 'Проверить сейчас') : null,
        el.action({ class: 'secondary', on: { click: () => dialog.close() } }, 'Закрыть'));
    };
    dialog.addEventListener('close', () => { dialog.remove(); if (draw === mine) { draw = () => {}; says = ''; } });
    document.body.append(dialog);
    draw();
    dialog.showModal();
    dialog.querySelector('h3').focus();
  }

  /** While it is brought and put in place: a Studio that does not answer is being replaced, one that answers after that is the new one. */
  async function follow() {
    if (leaving) return;
    leaving = true;
    let closed = false;
    for (;;) {
      await new Promise(done => setTimeout(done, 700));
      let got;
      try { got = await ask(); } catch (e) { closed = closed || data.work.step === 'install'; continue; }
      if (closed) { location.reload(); return; }
      show(got);
      if (!got.work.step) break;
    }
    leaving = false;
  }

  const look = () => ask().then(got => { show(got); if (got.work.step) follow(); }, () => {}); // no line without an answer
  line.addEventListener('click', open);
  look();
  setTimeout(look, 20000); // the first question of the day goes to GitHub after the answer to this page
  setInterval(() => { if (!document.hidden && !leaving) look(); }, HOUR);
})();
