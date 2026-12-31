// What is said of a recording: the owner's verdict and the answers of the agents. The list of movements and «Видео движений» show
// the same. The Studio keeps both by the file (workbench/review_board.py, review_attention.py).
import { icon } from './icons.mjs';

export const MARKS = { like: { do: 'Принять', done: 'принято' }, rework: { do: 'Переделать', done: 'на переделке' }, dislike: { do: 'Отклонить', done: 'отклонено' } };

/**
 * The three verdicts and the words about the whole recording. `now`: the verdict that holds, pressed again it is taken back (`pick('')`);
 * `keep()`: the words are finished. Words and a button pressed right after them are one answer: leaving the field would save the words
 * first, the panel would be drawn anew under the pointer and the press would be lost, so the words wait for it and go with it.
 */
export function verdictForm(el, { now, disabled = false, pick, keep, field }) {
  let pressed = 0;
  const press = ev => {
    if (!ev.target.closest('button:not(:disabled)')) return;
    const mine = pressed = ev.timeStamp || 1, ends = ['pointerup', 'pointercancel'];
    const up = () => { ends.forEach(e => removeEventListener(e, up, true)); setTimeout(() => { if (pressed === mine) { pressed = 0; keep(); } }, 400); };  // let go beside the button; a touch clicks a little later
    ends.forEach(e => addEventListener(e, up, true));
  };
  return [
    el('div', { class: 'bn-verdicts', on: { pointerdown: press } }, Object.entries(MARKS).map(([id, mark]) => el('button', { type: 'button', class: `bn-verdict is-${id}`, disabled,
      'aria-pressed': String(now === id), title: mark.do, on: { click: () => { pressed = 0; pick(now === id ? '' : id); } } }, icon(id, 24), mark.do))),
    el('textarea', { placeholder: 'Комментарий ко всему ролику', 'aria-label': 'Комментарий', ...field, on: { ...field.on, change: () => { if (!pressed) keep(); } } }),
  ];
}

/** The answers given after his decision that he has not marked as read. */
export const unread = it => (it?.answers || []).filter(a => a.unread);

/** What the agents answered for this recording: their words on the remarks to the earlier ones and what they left. `read`: the owner has read it. */
export function answersBox({ env, el, press, toast }, it, { read, ...fold }) {
  if (!it.answers?.length) return null;
  const fresh = unread(it), day = at => new Date(at).toLocaleDateString('ru', { day: 'numeric', month: 'short' });
  return el('details', { class: 'bn-box bn-answer', open: true, ...fold }, el('summary', {}, fresh.length ? 'Новый ответ агента' : 'Ответ агента'),
    it.answers.slice().reverse().map(a => el('div', {}, it.answers.length > 1 ? el('small', {}, `${a.agent}, ${day(a.at)}`) : null, el('p', {}, a.text), a.left ? el('p', {}, el('small', {}, 'Что осталось'), a.left) : null)),
    fresh.length ? press('Прочитано', async () => {
      try {
        await env.board('read_replies', { project_id: env.pid(), ids: fresh.map(a => a.id) });
        fresh.forEach(a => { delete a.unread; });
        read();
      } catch (e) { toast(`Ответ не отмечен: ${e.message}`, 'bad'); }
    }, { cls: 'is-low' }) : null);
}
