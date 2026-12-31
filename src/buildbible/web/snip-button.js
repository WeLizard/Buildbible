// «Снимок». On the PC of the owner the screenshot helper (tray program) takes a region of the whole screen; everywhere else, and
// when there is no helper, the page takes the picture itself (screenshot.js). At home both are in the list beside the button.
(function () {
  'use strict';
  // What broke in the page lately: a picture of a mistake tells it too.
  const errors = window.BBShotErrors = [];
  const heard = text => { if (text) errors.push({ at: new Date().toISOString(), text: String(text).slice(0, 300) }); if (errors.length > 20) errors.shift(); };
  window.addEventListener('error', e => heard(e.message));
  window.addEventListener('unhandledrejection', e => heard(e.reason && (e.reason.message || e.reason)));

  const button = document.getElementById('btn-snip');
  if (!button) return;
  const atHome = ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);
  const note = document.createElement('span');
  note.className = 'snip-note';
  note.setAttribute('role', 'status');
  button.after(note);
  const say = text => { note.textContent = text; };

  // The project open in the Studio; the project of the old screens only while they are open.
  function projectHint() {
    const open = window.BBConnected && window.BBConnected.current();
    if (open) return open;
    const select = document.getElementById('project-select');
    return select && select.closest('details').open && select.value ? select.value : null;
  }

  const post = (path, body) => fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });

  /** The window of the page. On a phone the button is in the menu: the menu goes away first, it is not what is taken. */
  async function inPage(start) {
    const menu = document.getElementById('nav-toggle');
    if (menu && menu.getAttribute('aria-expanded') === 'true') menu.click();
    try { say(''); await (await import('/static/screenshot.js')).openShot(start); } catch (e) { say('Окно снимка не открылось. Обновите страницу.'); }
  }

  async function region() {
    const ask = () => post('/api/snip/trigger', { project_id: projectHint() });
    let answer = await ask();
    if (answer.status === 409) { // no helper yet: start it and take the shot, without asking the owner to do it
      say('Готовлю снимок…');
      if ((await post('/api/snip/start')).ok) {
        for (let i = 0; i < 12 && answer.status !== 202; i++) { // the helper appears within a few seconds
          await new Promise(r => setTimeout(r, 1000));
          answer = await ask();
        }
      }
    }
    say('');
    if (answer.status !== 202) await inPage(); // it does not start here: the page can do it too
  }

  button.addEventListener('click', () => (atHome ? region().catch(() => say('Студия не ответила.')) : inPage()));
  if (atHome && window.BBConnected) {
    button.title = 'Выделить область экрана и подписать';
    button.after(window.BBConnected.moreMenu([
      ['Область экрана', () => region().catch(() => say('Студия не ответила.'))],
      ['Этот экран Студии', () => inPage()],
      ['Картинка из файла или буфера', () => inPage('picture')],
    ], null, { words: '▾', name: 'Другие снимки', kind: 'secondary snip-more', floats: true, id: 'btn-snip-more' }));
  }
})();
