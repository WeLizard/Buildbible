import { el as controls } from '../dom.mjs';
// Secondary views and references never turn into a new attempt on their own.
import { openWindow } from './windows.mjs';
import { answersBox, unread } from './said.mjs';

const labels = { view: 'Ракурсы', evidence: 'Материалы', unassigned: 'Без привязки', alias: 'Копии' };
const marks = { like: 'Принято', rework: 'На доработке', dislike: 'Отклонено' };

/** `open`: { attempt(code, stage, key), aside(video), read() }; `current`: the movement whose files stand first, `key`: the one shown first. */
export function openMovementVideos(ctx, data, open, current, key = '') {
  const { el, press, env, setChildren } = ctx;
  const pid = env.pid(), stages = data.own || data.stages;
  let videos = [], selected, filter = '', text = '', disposed = false;
  const viewer = el('div', { class: 'bn-video-view' });
  const result = el('div', { class: 'bn-video-items' });
  const chips = el('div', { class: 'bn-chips' });
  const info = el('p', { class: 'bn-muted', role: 'status' }, 'Сверяю версии…');
  const stop = () => { const player = viewer.querySelector('video'); if (player) { player.pause(); player.removeAttribute('src'); player.load(); } };
  const win = openWindow(ctx, { title: 'Видео движений', cls: 'is-wide bn-video-window', onClose: () => { disposed = true; stop(); } });
  const search = controls.search({ placeholder: 'Код, персонаж или имя файла', 'aria-label': 'Найти видео',
    on: { input: () => { text = search.value.toLowerCase(); list(); } } });
  win.draw(info, el('div', { class: 'bn-video-cols' }, el('div', { class: 'bn-video-rail' }, chips, search, result), viewer));
  const filename = key => key.split('/').pop();
  const sourceLabel = v => v.key.startsWith('companion:assets/') ? v.key.split('/')[1] : '';
  const review = (v, prefix = '') => el('div', {},
    el('p', {}, v[prefix + 'stale'] ? 'Предыдущая версия · ' : '', marks[v[prefix + 'verdict']] || 'Нет оценки',
      v[prefix + 'comment'] ? ' · ' + v[prefix + 'comment'] : ''),
    ...(v[prefix + 'remarks'] || []).map(r => el('small', { class: 'bn-muted' }, r.says)));
  const live = () => !disposed && pid === env.pid();
  function player(key) {
    const colon = key.indexOf(':');
    return el('video', { src: env.fileUrl(key.slice(0, colon), key.slice(colon + 1)), controls: true, preload: 'metadata', playsinline: true });
  }
  function attach(v) {
    const select = (name, choices) => el('select', { 'aria-label': name }, el('option', { value: '' }, name),
      choices.map(([value, name]) => el('option', { value }, name)));
    const movement = select('Движение', data.movements.map(m => [m.code, m.code + ' · ' + m.title]));
    const stage = select('Этап', stages.map((s, i) => [i, s]));
    const role = select('Роль', [['view', 'Дополнительный ракурс'], ['evidence', 'Проверочный материал']]);
    const status = el('p', { class: 'bn-muted', role: 'status' });
    const button = press('Связать с движением', async () => {
      if (!live() || selected !== v) return;
      if (!movement.value || !stage.value || !role.value) { status.textContent = 'Выбери движение, этап и роль.'; return; }
      button.disabled = true;
      try {
        await env.board('bind_movement_video', { project_id: pid, item_key: v.key, seen_modified: v.modified,
          binding: { code: movement.value, stage: Number(stage.value), role: role.value } });
        if (live()) { filter = role.value; await load(v.key); }
      } catch (e) { status.textContent = e.message; button.disabled = false; }
    });
    return el('section', { class: 'bn-box' }, el('h3', {}, 'Привязать эту версию'), movement, stage, role, button,
      el('small', { class: 'bn-muted' }, 'Оценка и порядок этапов сохранятся.'), status);
  }
  function answers(v) {
    const box = el('div'), paint = () => setChildren(box, answersBox(ctx, v, { read: () => { paint(); rows(); open.read(); } }));
    paint();
    return box;
  }
  function show(v) {
    stop();
    selected = v;
    const visible = filtered();
    for (const [i, b] of [...result.children].entries()) b.setAttribute('aria-pressed', String(visible[i] === v));
    if (!v) { setChildren(viewer, el('p', { class: 'bn-muted' }, 'Нет подходящих видео.')); return; }
    const original = v.canonical, m = data.movements.find(m => m.code === v.code);
    const jump = m && Number.isInteger(v.stage) ? press(original ? 'Открыть оригинал' : 'Открыть движение', () => { win.close(); open.attempt(m.code, v.stage, original || ''); }) : null;
    const own = v.role === 'alias' && (v.verdict || v.comment || v.remarks?.length), judged = ['view', 'evidence'].includes(v.role);
    const aside = m && Number.isInteger(v.stage) && (judged || own) ? press(judged ? 'Открыть и оценить' : 'Открыть копию', () => { win.close(); open.aside({ ...v, code: m.code }); }, { cls: judged ? 'is-main' : '' }) : null;
    setChildren(viewer,
      el('h3', {}, [v.code, v.character, stages[v.stage]].filter(Boolean).join(' · ') || labels[v.role]),
      player(v.key), el('small', { class: 'bn-video-key' }, v.key),
      el('p', { class: 'bn-muted' }, v.reason), v.note ? el('p', {}, v.note) : null,
      v.conflict ? el('p', { class: 'bn-warn' }, 'Связи или оценки расходятся. Обе записи сохранены.') : null,
      review(v),
      answers(v),
      original ? el('div', { class: 'bn-box' }, el('h3', {}, 'Оригинал'), el('small', { class: 'bn-video-key' }, original),
        review(v, 'canonical_')) : null,
      el('div', { class: 'bn-acts' }, aside, jump), v.role === 'unassigned' ? attach(v) : null);
  }
  function filtered() {
    return videos.filter(v => (!filter || v.role === filter) && (!text ||
      [v.code, v.character, v.key, v.canonical].join(' ').toLowerCase().includes(text)));
  }
  /** The rows on the left; the chosen one keeps its mark. */
  function rows() {
    const at = result.scrollTop;
    setChildren(result, ...filtered().map(v => el('button', { type: 'button', class: 'bn-move-name', 'aria-pressed': String(v === selected), on: () => show(v), title: v.key },
      el('span', {}, filename(v.key)), el('small', {}, [v.conflict ? '⚠' : '', unread(v).length ? 'агент ответил' : '', v.code, labels[v.role], v.character || (!v.code && sourceLabel(v))].filter(Boolean).join(' · ')))));
    result.scrollTop = at;
  }
  function list(key) {
    const items = filtered();
    setChildren(chips, ...Object.entries({ '': 'Все', ...labels }).map(([id, name]) =>
      el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(id === filter), on: () => { filter = id; list(); } },
        name, el('b', {}, String(videos.filter(v => !id || v.role === id).length)))));
    rows();
    result.scrollTop = 0;
    show(items.find(v => v.key === key) || items[0]);
  }
  async function load(key) {
    try {
      const loaded = [];
      let page;
      do {
        page = await env.board('list_movement_videos', { project_id: pid, limit: 500, offset: loaded.length });
        if (!live()) return;
        loaded.push(...page.videos);
      } while (page.videos.length && loaded.length < page.total);
      videos = loaded;
      const id = current?.code;
      if (!key && videos.some(v => v.code === id && id)) {
        videos.sort((a,b) => Number(b.code === id) - Number(a.code === id));
      }
      info.textContent = (page.partial ? 'Список неполный. ' : '') + 'Дополнительные ракурсы, копии и ролики без привязки. Они не меняют приёмку этапов.';
      list(key);
    } catch (e) { if (live()) info.textContent = 'Не удалось прочитать видео. ' + e.message; }
  }
  load(key);
  return win;
}
