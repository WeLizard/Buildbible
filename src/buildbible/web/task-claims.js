// Who holds a task, where they stopped, and how the owner hands it over. Mounted in the task's own page (connected.js).
// What agents wrote goes in as text; the server checks the ids that were on screen, so an old page changes nothing.
(() => {
  'use strict';
  const local = () => {
    const d = document.documentElement.dataset;
    return d.publicGateway !== 'true' && d.mobileDevice !== 'true';
  };
  // Free for anyone, or returned to the owner before claims existed: he takes it again.
  const canTake = claim => !claim || claim.status === 'free' ||
    (claim.status === 'returned' && claim.holder === 'owner' && !claim.claim_id);
  const active = claim => !!(claim && claim.claim_id && ['active', 'returned'].includes(claim.status));
  const nameOf = actor => (actor === 'owner' ? 'вы' : String(actor || '').replace(/^agent:/, ''));
  const actorOf = said => {
    const name = said.trim();
    if (!name) return null;
    if (/^(owner|я|сам|сама|мне|себе|вы)$/i.test(name)) return 'owner';
    return name.startsWith('agent:') ? name : `agent:${name}`;
  };

  // ``canFree``: the page around has its own button that puts the task back on the list, so none is drawn here.
  function render({ el, api, toast, reload, projectId, task, claim, agents = [], canFree = false, allowActions = true }) {
    if (!claim) return null;
    const conflict = claim.status === 'conflict', mine = claim.holder === 'owner', works = active(claim);
    const stop = works || claim.status === 'free' ? claim.checkpoint || claim.resume_from : null;
    const may = allowActions && local();
    const lost = works && !claim.checkpoint && !canFree && !!claim.version; // nobody wrote where the work stands
    if (!conflict && !stop && !(may && ((mine && works) || lost))) return null;

    const base = `/api/connected/${encodeURIComponent(projectId)}`;
    const box = el('div', { class: 'cx-work bb-claim', 'aria-label': 'Кто делает и на чём остановились' });
    if (conflict) {
      box.append(el('p', { class: 'cx-warn' }, `За задачу взялись двое: ${(claim.conflicting_actors || []).map(nameOf).join(' и ')}. `
        + 'Пока вы не решите, кто делает, работу по ней нельзя ни взять, ни сдать. Всё, что они записали, цело.'
        + (local() ? '' : ' Решить можно только на компьютере, где работает Студия.')));
    }
    if (stop) {
      box.append(el('div', { class: 'bb-claim-stop' },
        el('strong', {}, claim.checkpoint ? `На чём остановились: ${nameOf(stop.by || claim.holder)}` : `На чём остановился прежний исполнитель: ${nameOf(stop.by)}`),
        el('p', { class: 'cx-text' }, stop.text),
        el('p', {}, 'Дальше: ', stop.next_step),
        el('p', { class: 'cx-muted' }, 'Где лежит: ', stop.revision)));
    }
    if (!may) return box;

    const form = el('div', { class: 'bb-claim-form' });
    const names = `bb-claim-agents-${String(task).replace(/[^\w-]/g, '')}`;
    const field = (label, max, rows) => el(rows ? 'textarea' : 'input', { 'aria-label': label, placeholder: label, maxlength: String(max), ...(rows ? { rows: String(rows) } : { type: 'text' }) });
    const who = label => { const input = field(label, 86); if (input.setAttribute) input.setAttribute('list', names); return input; };
    const open = (about, fields, path, body, label, ready = () => true) => {
      const send = el('button', { class: 'primary', type: 'button' }, label);
      send.addEventListener('click', async () => {
        if (!ready()) return;
        const missing = fields.find(f => !f.optional && !f.value.trim());
        if (missing) { window.BBControls.askFor(missing); return; }
        send.disabled = true;
        try {
          await api(base + path, { method: 'POST', body: JSON.stringify(body()) });
          form.replaceChildren(); // written: a form with text in it would hold the old page (studio.js keeps drafts)
          await reload();
        } catch (e) { toast(e.message, true); send.disabled = false; }
      });
      form.replaceChildren(el('div', { class: 'cx-composer' }, el('p', { class: 'cx-muted' }, about), ...fields.map(f => f.shown || f),
        el('datalist', { id: names }, ...agents.map(a => el('option', { value: a }))),
        el('div', { class: 'cx-actions' }, send, el('button', { class: 'secondary', type: 'button', on: { click: () => form.replaceChildren() } }, 'Отмена'))));
      if (fields[0].focus) fields[0].focus();
    };
    const button = (label, title, run) => el('button', { class: 'secondary small', type: 'button', title, on: { click: run } }, label);
    const row = el('div', { class: 'cx-actions' });

    if (mine && works) {
      row.append(button('Записать, на чём остановились', 'Чтобы вернуться к задаче позже или передать её', () => {
        const done = field('Что уже сделано', 12000, 3), next = field('Что делать дальше', 4000, 2), where = field('Где это лежит: файл, папка или ссылка', 2000);
        open('Запись увидит тот, кто продолжит задачу. Это ещё не сдача работы.', [done, next, where], '/task-checkpoint', () => ({
          task, claim_id: claim.claim_id, summary: done.value.trim(), next_step: next.value.trim(), revision: where.value.trim(),
          previous_checkpoint_id: claim.checkpoint ? claim.checkpoint.id : null }), 'Сохранить запись');
      }));
    }
    if (works && claim.checkpoint) {
      row.append(button('Передать другому', 'Другой продолжит с того места, которое записано выше', () => {
        const next = who('Кому: имя агента или «я»'), why = field('Почему передаёте', 4000, 2);
        open(`${mine ? '' : `Сначала остановите агента ${nameOf(claim.holder)}, если он ещё работает: передача его не остановит. `}Новый исполнитель увидит запись выше. Сам он не запустится.`,
          [next, why], '/task-handoff', () => ({ task, claim_id: claim.claim_id, checkpoint_id: claim.checkpoint.id,
            successor: actorOf(next.value), reason: why.value.trim() }), 'Передать');
      }));
      if (mine && !canFree) {
        row.append(button('Не делаю', 'Задача вернётся в список, запись останется', () => {
          const why = field('Почему откладываете', 4000, 2);
          open('Задача вернётся в список. Запись о том, на чём остановились, останется.', [why], '/task-release', () => ({
            task, claim_id: claim.claim_id, checkpoint_id: claim.checkpoint.id, reason: why.value.trim() }), 'Вернуть в список');
        }));
      }
    }
    if (conflict || lost) {
      row.append(button('Решить, кто делает', 'Назвать одного исполнителя или вернуть задачу в список', () => {
        const next = who('Кто делает дальше: имя агента или «я». Пусто: никто, задача вернётся в список'), why = field('Почему так решили: это прочитают агенты', 4000, 2);
        const stopped = el('input', { type: 'checkbox', 'aria-label': 'Остальные остановлены' });
        next.optional = stopped.optional = true; // the tick is asked for below
        stopped.shown = el('label', { class: 'bb-claim-check' }, stopped, ' Остальные остановлены и файлы больше не меняют');
        open('Проверьте, что файлы проекта в порядке: где остановилась работа, никто не записал.', [next, why, stopped], '/task-recover', () => ({
          task, expected_version: claim.version, reason: why.value.trim(), successor: actorOf(next.value), confirm_stopped: stopped.checked === true }), 'Записать решение', () => {
          if (stopped.checked === true) return true;
          stopped.focus();
          return false;
        });
      }));
    }
    if (row.childNodes.length) box.append(row, form);
    return box;
  }
  window.BBClaims = { render, canTake, active };
})();
