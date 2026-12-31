import { el as controls } from '../dom.mjs';
// Movements on the way from a video to the game: the list on the left, the owner's verdict and his remarks about
// frames on the right. The records are the review board's own (review_board.py, review_movements.py): a verdict
// given here is the verdict there. The bench shows the movement itself and asks this module what it shows.

import { icon } from './icons.mjs';
import { openMovementVideos } from './movement-videos.mjs';

export const REVIEW_TABS = ['video', 'capture', 'body', 'game'];
const VIDEO = /\.(mp4|webm|mov|m4v|mkv|avi)$/i;
const WHAT = [['fix', 'Исправить'], ['drop', 'Убрать'], ['keep', 'Так и оставить']];
const WHERE = [['motion', 'в движении'], ['video', 'в видео'], ['model', 'в модели'], ['game', 'в игре']];
const MARKS = { like: { do: 'Принять', done: 'принято' }, rework: { do: 'Переделать', done: 'на переделке' }, dislike: { do: 'Отклонить', done: 'отклонено' } };
const PLAIN_PARTS = ['Голова', 'Лицо', 'Глаза и взгляд', 'Корпус', 'Левая рука', 'Правая рука', 'Левая кисть, пальцы', 'Правая кисть, пальцы', 'Левая нога', 'Правая нога', 'Стопы', 'Хвост', 'Уши', 'Волосы', 'Одежда', 'Предмет', 'Камера и фон'];

/** The tab of a stage: the first is a video, the second a capture, the last the game, all between — the character. */
export const stageTab = (i, n) => (i === 0 ? 'video' : n > 2 && i === n - 1 ? 'game' : i === 1 ? 'capture' : 'body');

const STAGE_NAMES = { video: 'Видео', capture: 'Захват', body: 'На персонаже', game: 'В игре' };
/** The stages as the tabs call them. A project names them in its own words («Проба в R1»): those are for its documents. */
export function stageNames(own) {
  const tabs = own.map((_, i) => stageTab(i, own.length)), many = tabs.filter(t => t === 'body').length > 1;
  return tabs.map((t, i) => (t === 'body' && many ? `${STAGE_NAMES[t]}: ${own[i]}` : STAGE_NAMES[t]));
}

/** The stage a tab shows for this movement: of several the farthest with a result. */
export function stageOf(tab, steps) {
  const own = steps.map((_, i) => i).filter(i => stageTab(i, steps.length) === tab);
  return own.slice().reverse().find(i => steps[i].length) ?? own[0] ?? -1;
}

/** The first stage whose newest attempt is rejected (review_movements._stopped): nothing made from it goes on. ``aside``: stage →
 *  a rejected attempt he took away since; it holds the stage too, until a new one comes or he approves one that stayed. */
export const stoppedAt = (steps, aside = {}) => steps.findIndex((s, i) => { const said = s[s.length - 1]?.verdict; return said === 'dislike' || (aside[i] && said !== 'like'); });

/** First required step without a current approval (review_movements._state_of).
 *  The board marks an older approval stale when a newer rejection was removed. */
export function stateOf(steps, aside = {}, required = steps.map((_, i) => i)) {
  let previous = 0;
  for (const i of required) {
    const it = steps[i].at(-1);
    if (!it) return { stage: i, need: 'make' };
    if (['rework', 'dislike'].includes(it.verdict)) return { stage: i, need: 'redo' };
    const at = it.modified || 0;
    if (at < previous) return { stage: i, need: 'redo' };
    const witness = it.review_covered_by;
    const covered = it.review_since && it.was === 'like' && required.includes(witness) && witness > i
      && steps[witness].at(-1)?.verdict === 'like' && !steps[witness].at(-1).stale;
    if ((it.verdict !== 'like' && !covered) || it.stale) return { stage: i, need: 'review' };
    previous = Math.max(previous, at);
  }
  return { stage: required.at(-1) ?? 0, need: required.length ? 'done' : 'make' };
}

export function stageAllowed(m, stage) {
  const required = m.required || m.steps.map((_, i) => i);
  if (!required.includes(stage)) return false;
  const before = required.filter(i => i < stage);
  return !before.length || stateOf(m.steps, m.put_aside, before).need === 'done';
}

const OLD = /(^|[\\/_.-])(check|checks|backup|bak|prev|previous|old|archive|test|tests|tmp|orig|v\d+)([\\/_.-]|$)/i;

/** The model of a group of movements: the file is called like the group's own folders; the newest of such files. */
export function characterFor(names, models) {
  const words = names.map(n => n.toLowerCase());
  const score = f => {
    const stem = f.name.replace(/\.[^.]+$/, '').toLowerCase();
    if (!words.includes(stem) || OLD.test(f.path) || f.temp) return -1;  // a trial in the folder of temporary files is nobody's character
    return (/characters?|heroes|npc/i.test(f.path) ? 2 : 0) + (/^(assets|.*\/assets)\//i.test(f.path) ? 1 : 0);
  };
  return models.map(f => ({ f, n: score(f) })).filter(x => x.n >= 0).sort((a, b) => b.n - a.n || (b.f.modified || 0) - (a.f.modified || 0))[0]?.f || null;
}

/** «Сторож · w02 Тяжёлый шаг» in the group «Сторож» with the code w02 → «Тяжёлый шаг». */
export function shortTitle(m) {
  let t = m.title;
  for (const word of [m.group, m.code]) if (word && t.toLowerCase().startsWith(word.toLowerCase())) t = t.slice(word.length).replace(/^[\s·:—-]+/, '');
  return t || m.code;
}

export const splitKey = key => { const i = key.indexOf(':'); return [key.slice(0, i), key.slice(i + 1)]; };
const newest = list => list[list.length - 1] || null;
const day = at => new Date(at).toLocaleDateString('ru', { day: 'numeric', month: 'short' });

/**
 * ctx: { env, el, setChildren, press, section, toast, bench: B, seek, fps, duration, show(move, stage, item), repaint() }
 */
export function mountMoves(ctx) {
  const { env, el, press, section, toast } = ctx;
  const M = { data: null, error: '', old: false, loading: false, q: '', show: '', code: '', stage: 0, key: '', draft: null, typed: new Map(), routeDraft: new Map(), reconsider: new Map(), saving: '', closed: new Set(), loose: null, begun: null, run: 0 };

  const moves = () => M.data?.movements || [];
  const current = () => moves().find(m => m.code === M.code) || (M.begun?.code === M.code ? M.begun : null);
  const attempts = () => current()?.steps[M.stage] || [];
  /** The result chosen in the list: it may still be on its way to the scene. */
  const chosen = () => attempts().find(i => i.key === M.key) || newest(attempts());
  /** The result that is open now. A file opened by itself, outside of any movement, is spoken of too. */
  const item = () => {
    const it = chosen(), key = ctx.openKey();
    return !key || (it && [it.key, it.model, it.video].includes(key)) ? it : M.loose?.key === key ? M.loose : null;
  };
  async function opened(key) {
    if (!key || M.loose?.key === key) return;
    M.loose = null;
    const { run } = M;
    try {
      const said = (await env.board('list_verdicts', { project_id: env.pid(), item_key: key })).verdicts?.[key] || {}, stale = Boolean(said.stale);
      if (run === M.run && ctx.openKey() === key) { M.loose = { key, model: key, video: '', verdict: stale ? '' : said.verdict || '', was: stale ? said.verdict || '' : '', comment: said.comment || '', updated_at: said.updated_at || '', remarks: said.remarks || [], stale }; ctx.repaintTime(); ctx.repaintMark(); }
    } catch (e) { /* the file is simply without remarks */ }
  }
  /** How fast the owner has said a clip goes (`clipKey`, floor.mjs), metres a second; 0 — as its feet tell, undefined — he has not said. */
  const speedOf = key => M.data?.speeds?.[key];
  function keepSpeed(key, v) { if (!M.data) return; const { [key]: was, ...others } = M.data.speeds || {}; M.data.speeds = v === undefined ? others : { ...others, [key]: v }; }
  const count = need => moves().filter(m => m.now.need === need).length;
  const waitingAt = tab => moves().filter(m => m.now.need === 'review' && stageTab(m.now.stage, m.steps.length) === tab).length;

  async function load(quiet = false) {
    if (M.loading || !env.pid()) return;
    const { run } = M;
    M.loading = true;
    if (!quiet) ctx.repaint();
    try {
      const data = await env.board('list_movements', { project_id: env.pid() });
      if (run !== M.run) return;  // another project is open by now
      M.data = { ...data, own: data.stages, stages: stageNames(data.stages) };
      M.error = ''; M.old = false;
      ctx.listed?.();
      if (!M.show) M.show = count('review') ? 'review' : 'all';
    } catch (e) {
      if (run !== M.run) return;
      M.old = /неизвестное действие/i.test(e.message);
      M.error = M.old ? 'Студия запущена до обновления и ещё не умеет показывать движения. Список появится после её перезапуска.' : `Список движений не прочитан: ${e.message}`;
    } finally { if (run === M.run) { M.loading = false; ctx.repaint(); } }
  }

  // ---- opening ------------------------------------------------------------------------------------------
  function open(code, stage = null, key = '') {
    const m = moves().find(x => x.code === code);
    if (!m) return Promise.resolve();
    // a movement that waits for its next stage is opened where there is something to look at
    const last = m.steps.reduce((a, s, i) => (s.length ? i : a), 0);
    M.reconsider.clear();
    Object.assign(M, { code, stage: stage ?? Math.min(m.now.stage, last), key, draft: null });
    const it = chosen();
    M.key = it?.key || '';
    return ctx.show(m, M.stage, it);
  }

  /** A movement made by hand from the first pose on: it is in the project only when its first attempt is given. */
  function begin(m, stage) { Object.assign(M, { begun: m, code: m.code, stage, key: '', draft: null }); }

  /** The next movement that waits for the owner's word, from the open one on. */
  function next() {
    const list = moves(), from = list.findIndex(m => m.code === M.code);
    const found = [...list.slice(from + 1), ...list.slice(0, Math.max(0, from))].find(m => m.now.need === 'review');
    if (found) open(found.code); else toast('Больше ничего не ждёт вашей оценки.');
  }

  // ---- the left list ------------------------------------------------------------------------------------
  const says = m => {
    const { stage, need } = m.now, title = M.data.stages[stage];
    if (m.legacy_final) return 'Принято ранее · маршрут не задан';
    return { review: `${title}: ждёт оценки`, redo: `${title}: переделать`, make: `Дальше: ${title}`, done: 'Готово' }[need];
  };
  const matches = m => {
    const q = M.q.trim().toLowerCase();
    if (q) return `${m.code} ${m.title}`.toLowerCase().includes(q);
    return M.show === 'all' || m.now.need === M.show || m.code === M.code;
  };

  function reviewNote(it) {
    if (it?.refusal_pending) return 'Более поздняя попытка отклонена. Подтвердите оставшуюся версию.';
    if (!it?.review_since) return '';
    return it.review_covered_by != null
      ? `Оценка сохранена. После ${it.review_since} принят этап «${M.data.stages[it.review_covered_by]}». Перепроверка нужна только для новой попытки.`
      : `По решению от ${it.review_since} нужна повторная оценка.`;
  }
  function stageInfo(m, i) {
    const it = newest(m.steps[i]), skipped = !(m.required || m.steps.map((_, j) => j)).includes(i);
    const blocked = m.blocked ? m.blocked.includes(i) : !stageAllowed(m, i);
    const word = skipped ? 'не требуется по выбранному маршруту' : blocked ? `заблокировано до принятия: ${M.data.stages[m.now.stage]}`
      : reviewNote(it) || (!it ? 'ещё нет' : it.verdict ? MARKS[it.verdict].done : it.stale ? 'файл изменён после оценки' : 'ждёт оценки');
    return { state: skipped || blocked ? 'none' : it?.verdict || (it ? 'wait' : 'none'), word, past: skipped || blocked };
  }

  function dot(m, stage) {
    const { state: v, word, past } = stageInfo(m, stage);
    return el('button', { type: 'button', class: `bn-dot is-${v}${past ? ' is-past' : ''}`, title: `${M.data.stages[stage]}: ${word}`, 'aria-label': `${m.code}, ${M.data.stages[stage]}: ${word}`,
      'aria-current': m.code === M.code && stage === M.stage ? 'step' : null, on: { click: () => open(m.code, stage) } });
  }

  /** What the empty scene says: nothing while the list is still being read. */
  const invite = () => (!env.pid() ? 'Проект не выбран.' : !M.data ? '' : 'Выберите движение слева.');
  const isEmpty = () => Boolean(env.pid() && M.data && !moves().length);
  function list() {
    if (!env.pid()) return el('p', { class: 'bn-muted bn-pad' }, 'Подключите проект в Студии: его движения появятся здесь.');
    if (M.error) return el('div', { class: 'bn-pad' }, el('p', { class: 'bn-muted' }, M.error), M.old ? null : press('Прочитать снова', () => load()));
    if (!M.data) return el('p', { class: 'bn-muted bn-pad' }, 'Читаю движения проекта…');
    const videos = press('Видео движений', () => {
      ctx.stop();
      openMovementVideos(ctx, M.data, open, current());
    }, { hint: 'Дополнительные ракурсы, копии и материалы без привязки' });
    const begin_ = press('Новое движение', () => ctx.begin(), { icon: 'make', cls: 'is-main bn-begin', hint: 'Кто двигается, на какой модели и откуда взять движение' });
    if (!moves().length) return el('div', { class: 'bn-moves is-none' }, el('div', { class: 'bn-pad' }, begin_, videos), ctx.batch(), el('p', { class: 'bn-muted bn-pad' }, 'Движений пока нет: начните первое.'));
    const chip = (id, title) => el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(M.show === id && !M.q), on: { click: () => { M.show = id; M.q = ''; ctx.repaint(); } } }, title, id === 'all' ? null : el('b', {}, String(count(id))));
    const groups = new Map();
    moves().filter(matches).forEach(m => { const g = m.group || 'Движения'; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(m); });
    return el('div', { class: 'bn-moves' },
      el('div', { class: 'bn-pad bn-find' }, el('div', { class: 'bn-chips' }, begin_, videos),
        controls.search({ placeholder: 'Найти движение', value: M.q, 'data-focus': 'find-move', 'aria-label': 'Найти движение', on: { input: ev => { M.q = ev.target.value; ctx.repaintLeft(); } } }),
        el('div', { class: 'bn-chips' }, chip('review', 'Ждут меня'), chip('make', 'Сделать'), chip('redo', 'Переделать'), chip('all', 'Все'))),
      ctx.batch(),
      groups.size ? null : el('p', { class: 'bn-muted bn-pad' }, M.q ? 'Такого движения нет.' : 'Здесь пусто: всё оценено.'),
      [...groups].map(([title, rows]) => el('div', { class: 'bn-move-group' },
        el('button', { type: 'button', class: 'bn-group-name', 'aria-expanded': String(!M.closed.has(title)), on: { click: () => { if (M.closed.has(title)) M.closed.delete(title); else M.closed.add(title); ctx.repaintLeft(); } } }, title, el('small', {}, String(rows.length))),
        M.closed.has(title) ? null : rows.map(m => el('div', { class: `bn-move is-${m.now.need}${m.code === M.code ? ' is-now' : ''}` },
          el('button', { type: 'button', class: 'bn-move-name', title: `${m.code}: ${shortTitle(m)}`, on: { click: () => open(m.code) } }, el('span', {}, shortTitle(m)), el('small', {}, m.code === shortTitle(m) ? '' : `${m.code} · `, says(m))),
          el('span', { class: 'bn-dots' }, m.steps.map((_, i) => dot(m, i))))))));
  }

  // ---- the verdict ----------------------------------------------------------------------------------------
  async function send(action, it, more) {
    const [root, path] = splitKey(it.key), before = it.updated_at;
    const res = await env.board(action, { project_id: env.pid(), item_key: it.key, root, path, kind: VIDEO.test(path) ? 'video' : 'model',
      seen_modified: it.written, new_version: Boolean(it.stale), seen_updated_at: before || '', ...(it.attention?.token ? { review_token: it.attention.token } : {}), ...more });
    const { verdict = '', comment = '', updated_at = '', remarks = [] } = res.entry;
    // a word on a remark of the earlier version («исправлено») does not make the file seen
    const stale = Boolean(it.stale) && updated_at === before && Boolean(verdict || comment.trim() || remarks.length);
    Object.assign(it, { verdict: stale ? '' : verdict, was: stale ? verdict : '', comment, updated_at, remarks, stale });
    if (res.attention) it.attention = res.attention;
    return it;
  }

  /** The Studio keeps nothing about a file written over since the list was read: the new one is opened, what he was writing stays. */
  async function refused(it, error) {
    const { run, code, stage, draft } = M;
    if (error.status !== 422) return;
    await load(true);
    const now = run === M.run && M.code === code && attempts().find(i => i.key === it.key);
    if (!now || !it.written || now.written === it.written) return;
    await open(code, stage, it.key);
    M.draft = draft;
  }

  /** The words about the version that is on the screen: those about an earlier one are not said of it. */
  const ofNow = it => (it.stale ? '' : it.comment || '');

  async function judge(it, verdict) {
    const m = current(), { stage, run } = M, comment = M.typed.has(it.key) ? M.typed.get(it.key) : ofNow(it);
    const gate = M.reconsider.get(it.key), protectedNow = Boolean(it.attention?.protected);
    if (protectedNow && (!gate?.allowed || gate.token !== it.attention.token)) {
      M.saving = it.attention.reason || 'Эта оценка защищена. Для пересмотра нажмите кнопку ниже.';
      ctx.repaintRight(); return;
    }
    if (verdict === it.verdict && comment === (it.comment || '') && !it.stale && !protectedNow) return;
    M.saving = 'Сохраняю…'; ctx.repaintRight();
    try {
      await send('save_verdict', it, { verdict, comment, ...(protectedNow ? { reconsider: true } : {}) });
      if (protectedNow && M.reconsider.get(it.key)?.token === gate.token) M.reconsider.delete(it.key);
      if (run !== M.run) return;
      M.typed.delete(it.key);
      M.saving = 'Сохранено';
      m.now = stateOf(m.steps, m.put_aside, m.required);
      await load(true);
      const refreshed = moves().find(x => x.code === m.code) || m;
      const latest = newest(refreshed.steps[stage] || []);
      if (verdict === 'like' && run === M.run && latest?.key === it.key && latest.verdict === 'like' && !latest.stale) ctx.approved(refreshed, stage, latest);
    } catch (e) { if (protectedNow && M.reconsider.get(it.key)?.token === gate.token) M.reconsider.delete(it.key); M.saving = ''; toast(`Оценка не сохранена: ${e.message}`, 'bad'); await refused(it, e); }
    ctx.repaint();
  }

  function routeBox(m) {
    const required = m.required || m.steps.map((_, i) => i);
    const route = Object.entries(M.data.routes || {}).find(([code]) => code.toLowerCase() === m.code.toLowerCase())?.[1];
    const draft = M.routeDraft.get(m.code) || { choices: required.slice(), reason: route?.reason || '', open: false };
    M.routeDraft.set(m.code, draft);
    const choices = draft.choices;
    const reason = el('input', { type: 'text', maxlength: 400, placeholder: 'Например, готовый клип на риге', value: draft.reason, 'data-focus': `route:${m.code}`, on: { input: ev => { draft.reason = ev.target.value; } } });
    return el('details', { class: 'bn-box bn-fold', open: draft.open || null, on: { toggle: ev => { draft.open = ev.target.open; } } }, el('summary', {}, el('span', {}, 'Маршрут приёмки'), icon('down', 15)),
      el('p', { class: 'bn-muted' }, m.legacy_final ? 'Финальная запись принята ранее. Новый проход требует явного маршрута.' : 'Отметьте обязательные ступени. Пропущенные не считаются принятыми; прежние файлы и оценки сохраняются.'),
      ...m.steps.map((_, i) => el('label', { class: 'bn-check-line' }, el('input', { type: 'checkbox', checked: choices.includes(i), disabled: i === m.steps.length - 1, on: { change: ev => { if (ev.target.checked && !choices.includes(i)) choices.push(i); else if (!ev.target.checked) choices.splice(choices.indexOf(i), 1); } } }), M.data.stages[i])),
      el('label', { class: 'bn-stack' }, 'Почему этот маршрут', reason),
      press('Сохранить маршрут', async () => { try {
        const why = reason.value.trim(); if (!why) { toast('Укажите, почему допустим этот маршрут.', 'bad'); return; }
        const { run } = M;
        await env.board('set_movement_route', { project_id: env.pid(), code: m.code, required: choices.slice().sort((a, b) => a - b), reason: why });
        if (run !== M.run) return;
        M.routeDraft.delete(m.code); await load(true); toast('Маршрут сохранён. Оценки не изменены.');
      } catch (e) { toast(`Маршрут не сохранён: ${e.message}`, 'bad'); } }));
  }

  function verdictBox(it) {
    const protectedNow = Boolean(it.attention?.protected), gate = M.reconsider.get(it.key);
    if (gate && gate.token !== it.attention?.token) M.reconsider.delete(it.key);
    const allowed = !protectedNow || Boolean(gate?.allowed && gate.token === it.attention?.token);
    const b = id => el('button', { type: 'button', class: `bn-verdict is-${id}`, disabled: !allowed, 'aria-pressed': String(it.verdict === id && !it.stale), title: MARKS[id].do, on: { click: () => judge(it, !protectedNow && it.verdict === id && !it.stale ? '' : id) } },
      icon(id, 24), MARKS[id].do);
    const reconsider = protectedNow ? press(gate?.armed && gate.token === it.attention.token ? 'Подтвердить пересмотр' : allowed ? 'Разрешён один вердикт' : 'Пересмотреть', () => {
      const currentGate = M.reconsider.get(it.key);
      if (currentGate?.armed && currentGate.token === it.attention?.token) M.reconsider.set(it.key, { token: it.attention.token, allowed: true });
      else if (!currentGate?.allowed || currentGate.token !== it.attention?.token) M.reconsider.set(it.key, { token: it.attention.token, armed: true, allowed: false });
      ctx.repaintRight();
    }, { cls: 'is-low', disabled: allowed, hint: it.attention.reason || 'Даст право выставить один вердикт только этой версии.' }) : null;
    const all = attempts();
    return section(null,
      all.length > 1 ? el('div', { class: 'bn-tries', role: 'group', 'aria-label': 'Попытки' }, all.map((a, i) => el('button', { type: 'button', class: 'bn-chip', 'aria-pressed': String(a === it), title: a.note || a.key.split('/').pop(),
        on: { click: () => open(M.code, M.stage, a.key) } }, `${i + 1}`, a.verdict ? el('i', { class: `bn-mark-of is-${a.verdict}`, title: MARKS[a.verdict].done }, icon(a.verdict, 14)) : null)), el('span', { class: 'bn-muted' }, `попытка от ${day(it.modified * 1000)}`)) : null,
      reviewNote(it) ? el('p', { class: it.review_covered_by != null ? 'bn-muted' : 'bn-warn' }, reviewNote(it)) : it.stale ? el('p', { class: 'bn-warn' }, `Файл обновился после ${it.was ? `оценки «${MARKS[it.was].done}»` : 'ваших замечаний'}: посмотрите заново.`) : null,
      protectedNow ? el('p', { class: 'bn-warn' }, it.attention.reason || 'Эта версия защищена от обычной переоценки.', reconsider) : null,
      it.stale && it.comment?.trim() ? el('p', { class: 'bn-muted' }, `О прежней версии вы сказали: «${it.comment.trim()}»`) : null,
      el('div', { class: 'bn-verdicts' }, b('like'), b('rework'), b('dislike')),
      el('textarea', { rows: 3, disabled: protectedNow, title: protectedNow ? (it.attention.reason || 'Комментарий к этой версии закрыт для изменения.') : '', placeholder: 'Комментарий ко всему ролику', 'aria-label': 'Комментарий', 'data-focus': `say:${it.key}`, value: M.typed.get(it.key) ?? ofNow(it),
        on: { input: ev => { if (protectedNow) return; M.typed.set(it.key, ev.target.value); M.saving = ''; }, change: () => { if (M.typed.has(it.key) && !protectedNow) judge(it, it.stale ? '' : it.verdict); } } }),
      el('p', { class: 'bn-muted bn-saved', 'aria-live': 'polite' }, M.saving || (it.updated_at ? `Оценка от ${day(it.updated_at)}` : 'Оценка сохраняется сразу, агент её увидит.')));
  }

  /** What the agent answered for this attempt: his words on the remarks to the earlier ones and what he left. */
  const answerBox = it => (it.answers?.length ? el('details', { class: 'bn-box bn-answer', open: !M.quiet, on: { toggle: ev => { M.quiet = !ev.target.open; } } }, el('summary', {}, 'Ответ агента'),
    it.answers.slice().reverse().map(a => el('div', {}, it.answers.length > 1 ? el('small', {}, `${a.agent}, ${day(a.at)}`) : null, el('p', {}, a.text),
      a.left ? el('p', {}, el('small', {}, 'Что осталось'), a.left) : null))) : null);

  // ---- remarks about a frame or a stretch -----------------------------------------------------------------
  const frames = r => (r.at === null || r.at === undefined ? 'Весь клип' : r.until === null || r.until === undefined ? `Кадр ${Math.round(r.at * (r.fps || ctx.fps()))}` : `Кадры ${Math.round(r.at * (r.fps || ctx.fps()))}–${Math.round(r.until * (r.fps || ctx.fps()))}`);
  const parts = () => ctx.parts() || PLAIN_PARTS.map(t => ({ id: '', title: t }));

  const sorted = it => [...(it?.remarks || [])].sort((a, b) => (a.at ?? -1) - (b.at ?? -1));

  /** A new remark: first its place on the figure or the video, then the word. */
  function mark() {
    if (!item()) { toast('Сначала откройте движение или файл, к которому относится пометка.'); return; }
    ctx.stop();
    ctx.point();
  }

  /** A remark about the shown frame or the chosen stretch, without a place. */
  function wholeFrame() {
    ctx.stop();
    M.draft = draftNow(ctx.part());
    ctx.repaint();
    ctx.focus('remark-text');
  }

  /** The place is shown: `picture` is what the person saw, `part` — what of the body it is. */
  function pointed(spot, picture, part) {
    const d = M.draft || (M.draft = draftNow(part));
    Object.assign(d, { spot, picture });
    if (part) { d.part = part.id; d.part_title = part.title; }
    if (spot.on === 'video' && !ctx.bench.watch) d.where = 'motion';
    ctx.repaint();
    ctx.focus('remark-text');
  }

  function draftNow(part) {
    const range = ctx.range(), m = current();
    return { at: range ? range[0] : ctx.time(), until: range ? range[1] : null, part: part?.id || '', part_title: part?.title || '', what: 'fix', where: (m && item() !== M.loose && { video: 'video', game: 'game' }[stageTab(M.stage, m.steps.length)]) || 'motion', text: '' };
  }

  /** A finding of the program becomes a remark: the owner may add his own word before it is kept. */
  function take(m) {
    if (!item()) return;
    ctx.stop();
    M.draft = { at: m.from, until: m.to > m.from ? m.to : null, part: m.part, part_title: parts().find(p => p.id === m.part)?.title || '', what: 'fix', where: ['stretch', 'squash', 'fold'].includes(m.kind) ? 'model' : 'motion', text: m.text };
    ctx.repaint();
    ctx.focus('remark-text');
  }

  async function keepRemark() {
    const it = item(), d = M.draft;
    if (!it || !d) return;
    const { id, at, until, part, part_title, what, where, text, done, spot, picture } = d;
    try {
      await send('save_remark', it, { remark: { ...(id ? { id } : {}), at, until, fps: ctx.fps(), part, part_title, what, where, text, done: Boolean(done), spot: spot || null }, ...(picture ? { picture } : {}) });
      M.draft = null;
    } catch (e) { toast(`Замечание не сохранено: ${e.message}`, 'bad'); await refused(it, e); }
    ctx.repaint();
  }

  async function dropRemark(id) {
    try { await send('drop_remark', item(), { remark_id: id }); M.draft = null; } catch (e) { toast(`Замечание не удалено: ${e.message}`, 'bad'); }
    ctx.repaint();
  }

  function draftForm() {
    const d = M.draft, set = (k, v) => { d[k] = v; ctx.repaint(); }, range = ctx.range();
    return el('form', { class: 'bn-remark is-draft', on: { submit: ev => { ev.preventDefault(); keepRemark(); } } },
      el('div', { class: 'bn-draft-head' }, el('strong', {}, `${frames(d)}${d.part_title ? `, ${d.part_title.toLowerCase()}` : ''}`),
        range && (d.at !== range[0] || d.until !== range[1]) ? press('Взять отрезок', () => { [d.at, d.until] = range; ctx.repaint(); }, { cls: 'is-low', hint: 'Отнести к выделенному отрезку' }) : null),
      el('textarea', { rows: 2, 'data-focus': 'remark-text', placeholder: 'Что не так и как должно быть', 'aria-label': 'Замечание', value: d.text, on: { input: ev => { d.text = ev.target.value; }, keydown: ev => {
        if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); keepRemark(); } else if (ev.key === 'Escape') { ev.stopPropagation(); M.draft = null; ctx.repaint(); } } } }),
      el('div', { class: 'bn-seg', role: 'group', 'aria-label': 'Что сделать' }, WHAT.map(([id, t]) => el('button', { type: 'button', 'aria-pressed': String(d.what === id), on: { click: () => set('what', id) } }, t))),
      el('details', { class: 'bn-more', open: Boolean(M.more), on: { toggle: ev => { M.more = ev.target.open; } } }, el('summary', {}, 'Уточнить'),
        el('label', { class: 'bn-field' }, 'Часть тела', el('select', { on: { change: ev => { const p = parts()[Number(ev.target.value)]; d.part = p?.id || ''; d.part_title = p?.title || ''; ctx.repaint(); } } },
          el('option', { value: '' }, 'Всё тело'), parts().map((p, i) => el('option', { value: i, selected: p.title === d.part_title }, p.title)))),
        el('label', { class: 'bn-field' }, 'Беда', el('select', { on: { change: ev => { d.where = ev.target.value; } } }, WHERE.map(([id, t]) => el('option', { value: id, selected: d.where === id }, t)))),
        el('div', { class: 'bn-acts' }, d.at === null ? press('К этому кадру', () => { d.at = ctx.time(); d.until = null; ctx.repaint(); }) : press('Ко всему клипу', () => { d.at = null; d.until = null; ctx.repaint(); }),
          press(d.spot ? 'Указать место заново' : 'Указать место', () => ctx.point()), d.spot ? press('Без места', () => { d.spot = null; d.picture = ''; ctx.repaint(); }) : null)),
      el('div', { class: 'bn-acts' }, el('button', { type: 'submit', class: 'bn-btn is-main', title: 'Enter' }, d.id ? 'Сохранить' : 'Добавить'), press('Отмена', () => { M.draft = null; ctx.repaint(); }), d.id ? press('Удалить', () => dropRemark(d.id)) : null));
  }

  function openRemark(r) {
    if (r.at !== null) ctx.goto(r.at, r.until, r.part);
    M.draft = { ...r };
    if (r.spot?.eye) ctx.lookFrom(r.spot);
    ctx.repaint();
  }

  const isOf = (it, key) => [it.key, it.model, it.video].includes(key);
  /** Where among the attempts of this movement a file is. */
  function tryOf(key) {
    for (const [stage, s] of (current()?.steps || []).entries()) { const n = s.findIndex(x => isOf(x, key)); if (n >= 0) return { stage, n, it: s[n] }; }
    return null;
  }
  const nameOf = (stage, n) => `${stage === M.stage ? '' : `${M.data.stages[stage]}, `}попытка ${n + 1}`;

  /** What the agent did about a remark; pressed, it opens the attempt he did it in. */
  function fixedNote(r, it) {
    if (!r.fixed) return null;
    const at = tryOf(r.fixed.item_key), here = isOf(it, r.fixed.item_key), text = `${r.done ? 'Исправлено' : 'Вы вернули. Агент писал'}${at && !here ? `, ${nameOf(at.stage, at.n)}` : ''}: ${r.fixed.text}`;
    return at && !here ? el('button', { type: 'button', class: 'bn-fixed', title: 'Открыть эту попытку', on: { click: () => open(M.code, at.stage, at.it.key) } }, text) : el('small', { class: 'bn-fixed' }, text);
  }

  /** «Исправлено»: the agent sets it when he has put it right, the person may take it off or set it too. */
  const tick = (r, of) => el('label', { title: r.done ? 'Исправлено. Снимите, если это не так' : 'Исправлено' }, el('input', { type: 'checkbox', checked: r.done, 'aria-label': 'Исправлено', on: { change: async ev => {
    try { await send('save_remark', of, { remark: { ...pick(r), done: ev.target.checked } }); } catch (e) { toast(`Не сохранено: ${e.message}`, 'bad'); } ctx.repaint(); } } }));

  /** Remarks to the earlier attempts that this one answers for: those put right in it and those nobody has closed yet. */
  function earlier(it) {
    const m = current(), found = [];
    if (it === M.loose) return found;
    m.steps.slice(0, M.stage + 1).forEach((s, stage) => (stage === M.stage ? s.slice(0, s.indexOf(it)) : s).forEach((of, n) => sorted(of).forEach(r => { if (!r.done || (r.fixed && isOf(it, r.fixed.item_key))) found.push({ r, of, stage, n }); })));
    return found;
  }

  function earlierBox(it) {
    const list = earlier(it), done = list.filter(x => x.r.done).length;
    if (!list.length) return null;
    // the same moment from the same side, now in this attempt; a remark to another stage is looked at where it was made
    const look = ({ r, of, stage }) => { if (stage !== M.stage) { open(M.code, stage, of.key); return; } if (r.at !== null) ctx.goto(r.at, r.until, r.part); if (r.spot?.eye) ctx.lookFrom(r.spot); };
    return section(`Прошлые пометки: исправлено ${done} из ${list.length}`, ...list.map(x => el('div', { class: `bn-remark is-${x.r.what}${x.r.done ? ' is-fixed' : ''}` },
      el('div', { class: 'bn-remark-said' }, el('button', { type: 'button', class: 'bn-remark-name', title: x.stage === M.stage ? 'Показать это место в этой попытке' : 'Открыть, где пометка поставлена', on: { click: () => look(x) } },
        el('span', {}, `${x.stage === M.stage ? `Попытка ${x.n + 1}` : nameOf(x.stage, x.n)} · ${frames(x.r)}${x.r.part_title ? ` · ${x.r.part_title}` : ''}`), el('small', {}, x.r.text || WHAT.find(w => w[0] === x.r.what)[1])), fixedNote(x.r, it)),
      tick(x.r, x.of))));
  }

  function remarksBox(it) {
    const list = sorted(it), here = M.draft && !M.draft.spot;
    return section(list.length ? `Пометки: ${list.length}` : 'Пометки',
      ...list.map((r, i) => (here && M.draft.id === r.id ? draftForm() : el('div', { class: `bn-remark is-${r.what}${r.done ? ' is-done' : ''}${M.draft?.id === r.id ? ' is-open' : ''}` },
        el('div', { class: 'bn-remark-said' }, el('button', { type: 'button', class: 'bn-remark-name', on: { click: () => openRemark(r) } },
          el('span', {}, el('b', { class: 'bn-remark-no' }, String(i + 1)), `${frames(r)}${r.part_title ? ` · ${r.part_title}` : ''}`), el('small', {}, r.text || WHAT.find(w => w[0] === r.what)[1])), fixedNote(r, it)),
        tick(r, it)))),
      here && !M.draft.id ? draftForm() : press(ctx.range() ? 'Пометка на отрезок' : 'Поставить пометку', mark, { icon: 'mark', hint: 'Клавиша M. Щёлкните место на персонаже или обведите его на видео' }));
  }

  const pick = r => Object.fromEntries(['id', 'at', 'until', 'fps', 'part', 'part_title', 'what', 'where', 'text', 'done', 'spot'].map(k => [k, r[k] ?? null]));

  /** Remarks as items of the time scale. */
  function rows() {
    const it = item();
    if (!it) return [];
    const one = r => ({ id: `remark:${r.id || 'new'}`, type: 'remark', what: r.what, done: r.done, at: r.at ?? 0, len: r.at === null ? ctx.duration() : r.until === null || r.until === undefined ? 0 : r.until - r.at, title: r.text || r.part_title || 'замечание', fadeIn: 0, fadeOut: 0 });
    return [...(it.remarks || []).filter(r => r.id !== M.draft?.id), ...(M.draft ? [M.draft] : [])].filter(r => !(r.at === null && !r.id)).map(one);
  }

  function pickRemark(id) {
    const r = (item()?.remarks || []).find(x => `remark:${x.id}` === id);
    if (r && M.draft?.id !== r.id) { M.draft = { ...r }; ctx.repaint(); ctx.focus('remark-text'); }
  }

  function dragRemark(was, edge, dt) {
    const d = M.draft;
    if (!d || d.at === null) return;
    const dur = ctx.duration(), a = was.at, b = was.at + was.len;
    if (edge === 'all' || !was.len) { const at = Math.min(dur - was.len, Math.max(0, a + dt)); d.at = at; d.until = was.len ? at + was.len : null; }
    else if (edge === 'from') d.at = Math.min(b - 1 / ctx.fps(), Math.max(0, a + dt));
    else d.until = Math.max(a + 1 / ctx.fps(), Math.min(dur, b + dt));
    ctx.repaintTime();
  }

  /** What was said about this movement at its earlier stages: the next one has to answer it. */
  function before() {
    const m = current(), said = [];
    m.steps.slice(0, M.stage + 1).forEach((s, i) => s.forEach(x => { if (x !== item() && x.comment?.trim()) said.push([`${M.data.stages[i]}${s.length > 1 ? `, попытка ${s.indexOf(x) + 1}` : ''}`, x]); }));
    if (!said.length) return null;
    return el('details', { class: 'bn-box bn-before' }, el('summary', {}, `Сказано раньше: ${said.length}`), said.map(([t, x]) => el('p', {}, el('small', {}, x.verdict ? el('i', { class: `bn-mark-of is-${x.verdict}`, title: MARKS[x.verdict].done }, icon(x.verdict, 14)) : null, ` ${t}`), x.comment)));
  }

  /** The right panel of a review tab. */
  function panel() {
    const m = current();
    if (!m) return [el('div', { class: 'bn-pad' }, el('p', { class: 'bn-muted' }, !M.data ? '' : moves().length ? 'Выберите движение слева: здесь будут оценка, замечания к кадрам и следующий шаг.' : 'Здесь будут оценка, замечания к кадрам и следующий шаг.'), count('review') ? press(`Показать первое из ждущих: ${count('review')}`, next, { cls: 'is-main' }) : null)];
    const it = item();
    return [
      el('section', { class: 'bn-box bn-head-box' }, el('h3', {}, shortTitle(m)), el('p', { class: 'bn-muted' }, [m.group, m.code, M.data.stages[M.stage]].filter(Boolean).join(', ')),
        count('review') && !(m.now.need === 'review' && count('review') === 1) ? press(`Следующее из ждущих: ${count('review') - (m.now.need === 'review' ? 1 : 0)}`, next, { hint: 'Клавиша N' }) : null),
      it ? verdictBox(it) : null,
      it ? remarksBox(it) : null,
      it ? earlierBox(it) : null,
      it ? answerBox(it) : null,
      routeBox(m),
      it || !chosen() ? ctx.nextStep(m, M.stage, it) : el('section', { class: 'bn-box' }, el('p', { class: 'bn-muted' }, 'Открываю…')),
      before(),
    ];
  }

  return {
    get state() { return M; }, titleOf: shortTitle, speedOf, keepSpeed,
    /** The stages of the open movement with what was said of each. */
    path() {
      const m = current();
      return m ? m.steps.map((_, i) => {
        const { state, word } = stageInfo(m, i);
        return { title: M.data.stages[i], own: M.data.own[i], state, now: i === M.stage, says: word, run: () => open(m.code, i) };
      }) : [];
    },
    load, open, next, begin, list, invite, isEmpty, panel, rows, mark, wholeFrame, pointed, opened, take, tabOf: stageTab,
    /** The marked places with their numbers, the open one among them. */
    spots() {
      const it = item(), list = sorted(it).map((r, i) => (M.draft?.id === r.id ? { ...M.draft, number: i + 1, open: true } : { ...r, number: i + 1 }));
      if (M.draft && !M.draft.id) list.push({ ...M.draft, number: list.length + 1, open: true });
      return it ? list.map(r => ({ ...r, key: `remark:${r.id || 'new'}` })) : [];
    },
    /** The word is written beside its place, not in the panel. */
    wordHere: () => Boolean(M.draft?.spot), word: () => (M.draft?.spot ? draftForm() : null), dropDraft() { if (!M.draft) return false; M.draft = null; ctx.repaint(); return true; },
    openAnd: open, show: side => ctx.side(side),
    chosen: () => (M.draft ? `remark:${M.draft.id || 'new'}` : ''), pickRemark, dragRemark, current, item, waitingAt,
    /** A tab was pressed: the same movement at the stage of this tab. */
    openTab(tab, m = current()) { if (!m) return false; const s = stageOf(tab, m.steps); if (s < 0) return false; open(m.code, s); return true; },
    dragged(done) { if (done && M.draft?.id) keepRemark(); },
    forget() { M.run += 1; Object.assign(M, { loading: false, loose: null, begun: null, data: null, error: '', code: '', stage: 0, key: '', draft: null, show: '' }); M.typed.clear(); M.routeDraft.clear(); M.reconsider.clear(); },
  };
}
