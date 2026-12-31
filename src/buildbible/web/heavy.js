// Heavy work and a busy computer (onboarding/heavy.py): the owner's «Не ждать» for a job that waits for memory, and the
// question before a program is started on a computer that has no room for it. Shared by every screen that shows jobs
// or starts programs.
(function () {
  'use strict';

  async function post(path) {
    const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' } });
    const body = await res.json().catch(() => ({}));
    if (res.ok) return body;
    const err = new Error(typeof body.detail === 'string' ? body.detail : (res.statusText || 'Ошибка'));
    err.status = res.status;
    throw err;
  }

  // A button for a job that waits for memory or the processor (``waiting`` of its progress), else null: a turn is
  // waited out, two heavy jobs never work at once. ``after``: called when the server has answered (with an error or not).
  function hurry(project, job, waiting, after) {
    if (!waiting || waiting === 'turn') return null;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'secondary small';
    button.dataset.act = 'hurry';
    button.textContent = 'Не ждать';
    button.title = 'Запустить, хотя компьютер занят: он может надолго замедлиться';
    button.addEventListener('click', async event => {
      event.stopPropagation();
      button.disabled = true;
      let failed = null;
      try { await post(`/api/connected/${encodeURIComponent(project)}/jobs/${encodeURIComponent(job)}/hurry`); } catch (e) { failed = e; }
      if (failed) button.disabled = false;
      if (after) after(failed);
    });
    return button;
  }

  // Start a program or a service. On a busy computer (409) the owner is asked; without his yes the error says so.
  async function start(service, project) {
    const path = `/api/services/${encodeURIComponent(service)}/start`, query = new URLSearchParams(project ? { project } : {});
    try {
      return await post(`${path}?${query}`);
    } catch (e) {
      if (e.status !== 409) throw e;
      if (!window.confirm(`${e.message}\n\nЗапустить всё равно? Компьютер может надолго замедлиться.`)) throw e;
      query.set('anyway', 'true');
      return post(`${path}?${query}`);
    }
  }

  window.BBHeavy = { hurry, start };
}());
