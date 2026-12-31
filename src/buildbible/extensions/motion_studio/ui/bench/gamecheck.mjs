// «Проверка аниматора» on the tab «Набор»: the operation plays every passage and blend of a game's animator, or of the set
// on the screen, on the character without the engine (animator_cli.mjs). Here one asks for it, sees the list of places
// where a passage or the shape breaks, the worst first, and a click plays the place on the figure. A check an agent has
// made stands here just the same.
import { icon } from './icons.mjs';

export const CHECK = 'motion-animator';
const KEPT = 30000, FIRST = 8, ALSO = 3, RED = 3, AMBER = 1.5;  // for how long the list of animators is not asked for again, ms
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);

/** The animator that belongs to a character by the name of its file; '' — none does. */
export function animatorFor(name, animators) {
  const stem = String(name || '').replace(/\.[^.]+$/, '').toLowerCase();
  return (stem && animators.filter(a => a.name.toLowerCase().startsWith(stem)).sort((a, b) => a.name.length - b.name.length)[0]?.path) || '';
}
/** The model an animator of the game moves: it lies in the same folder of the project and the animator is called after it.
 *  Of several the one beside it, then the one with the longest name. null — none does. */
export function modelFor(animator, models) {
  const at = animator.indexOf(':'), root = at < 0 ? 'product' : animator.slice(0, at), path = animator.slice(at + 1), dir = path.slice(0, path.lastIndexOf('/') + 1), name = path.slice(dir.length).replace(/\.[^.]+$/, '').toLowerCase();
  const stem = f => f.path.split('/').pop().replace(/\.[^.]+$/, '').toLowerCase(), near = f => f.path.slice(0, f.path.lastIndexOf('/') + 1) === dir;
  const fits = f => f.source === root && /\.(glb|gltf|fbx)$/i.test(f.path) && name.startsWith(stem(f)) && /^($|[^a-z0-9]|anim|control)/.test(name.slice(stem(f).length));
  const [f] = models.filter(fits).sort((a, b) => near(b) - near(a) || stem(b).length - stem(a).length || (b.modified || 0) - (a.modified || 0));
  return f ? { root: f.source, path: f.path } : null;
}
/** The newest check of one animator, or of the set of one group: { now — still at work, last — the finished one }. */
export function checksOf(jobs, animator, track) {
  const mine = jobs.filter(j => j.operation === CHECK && !j.params?.script && (j.params?.animator || '') === animator && (animator || (j.params?.set_of || track) === track))
    .sort((a, b) => String(b.at).localeCompare(String(a.at)));
  return { now: mine.find(j => !j.finished) || null, last: mine.find(j => j.finished && j.outputs?.report) || null, failed: mine[0]?.finished && !mine[0].outputs?.report ? mine[0] : null };
}
/** A file a job has made, from the root of the companion. */
const fileOf = (job, out) => `jobs/${job.id}/${job.outputs[out].file}`;
/** Where in a clip a place breaks, as shares of its length. */
export const breaksOf = (place, seconds, fps = 30) => place.findings.map(f => { const from = Math.min(1, f.from_frame / fps / seconds); return { from, to: Math.max(from, Math.min(1, f.to_frame / fps / seconds)), what: f.what }; });

/** ctx: { env, el, press, section, toast, relay, character(), track(), pack(), save(now), states() — how many have a clip, laying() — the clips of the set are being written on its character, stand(who) — this figure stands in the scene, show(clip file, name of the clip) → { seconds }, shown() — { t, seconds } or null,
 *  at(t) — stand at a moment, said(text) — under the scene, clear() — a panel that covers the scene goes aside, leave() — the set comes back, readModel(url, ext, root, path), repaint() } */
export function mountGamecheck(ctx) {
  const { env, el, press, section, toast, relay } = ctx;
  const fresh = () => ({ list: null, readAt: 0, lost: '', deaf: '', jobs: [], report: null, open: 0, said: null, all: false, how: false, also: false, only: '', busy: '', bar: null, line: null, drawn: '' });
  // `era` — the project, `step` — the place that is being opened, `list`, `jobs` — the last question asked: an answer to an earlier one comes too late
  const C = fresh(), asked = { era: 0, step: 0, list: 0, jobs: 0 };

  const chosen = () => { const said = ctx.pack()?.animator; return said !== undefined && (!said || !C.list || C.list.some(a => a.path === said)) ? said : animatorFor(ctx.character()?.path.split('/').pop(), C.list || []); };
  const checks = () => checksOf(C.jobs, chosen(), ctx.track());
  /** Whom the check is made on: the model of the game's animator, else the character of the set. */
  const body = () => modelFor(chosen(), env.files().models) || ctx.character();
  /** Whom a check was made on. The model itself is taken when it is known, for it may stand in the scene already; else the copy that was taken into work. */
  function bodyOf(job, name) {
    const mine = [body(), ctx.character()].find(w => w?.path.split('/').pop() === name), { asset, sha } = job.inputs?.character || {}, copy = env.files().assets.find(a => a.asset === asset && a.sha === sha);
    return mine || (copy ? { root: 'companion', path: copy.file } : null);
  }
  const link = (job, out) => env.fileUrl('companion', fileOf(job, out));

  /** The page asks what animators the game has and which checks were made. Each answer is shown as it comes: looking through the
   *  folders of a big game takes its time. `again` — also when the list has only just been read. */
  function sync(again = false) {
    if (!env.pid()) return null;
    return Promise.all([again || Date.now() - C.readAt > KEPT ? readList() : null, readJobs()]);
  }
  async function readList() {
    const mine = asked.list += 1;
    C.readAt = Date.now();
    let found = null, trouble = '';
    try { found = (await env.studio('animators', { project: env.pid() })).animators; } catch (e) { trouble = `Аниматоры игры не прочитаны: ${e.message}`; }
    if (mine !== asked.list) return;
    C.lost = trouble;
    if (found) C.list = found; else C.readAt = 0;
    news();
  }
  async function readJobs() {
    const mine = asked.jobs += 1;
    let list = null, trouble = '';
    try { list = await env.jobs.list(200); } catch (e) { trouble = `Прежние проверки не прочитаны: ${e.message}`; }
    if (mine !== asked.jobs) return;
    C.deaf = trouble;
    if (list) C.jobs = list.filter(j => j.operation === CHECK);
    news(true);
  }
  /** The lists have changed. While the set of the project is not read yet nothing is chosen: the set asks for them again. */
  function news(again = false) { if (ctx.pack()) { take(again); draw(); } }
  /** The latest jobs of the project, as the page hears of them every few seconds: how far a check has come, and one an agent has begun. */
  function heard(jobs) {
    const mine = jobs.filter(j => j.operation === CHECK), known = new Map(C.jobs.map(j => [j.id, j]));
    if (!mine.length) return;
    C.jobs = [...mine, ...C.jobs.filter(j => !mine.some(n => n.id === j.id))];
    if (mine.some(j => j.finished && known.has(j.id) && !known.get(j.id).finished)) readList();  // a report speaks of the animator as it was
    news();
  }

  /** The list of places of the newest finished check. `again` — also when it could not be read a moment ago. */
  async function take(again = false) {
    const { last } = checks();
    if (C.report?.job === last?.id && !(again && C.report?.trouble)) return;
    if (C.open) shut();
    const r = C.report = last ? { job: last.id, made: last, waits: true, places: [] } : null;
    C.all = false;
    if (!r) return;
    let told;
    try {
      const res = await fetch(link(last, 'report'));
      if (!res.ok) throw new Error(res.status === 404 ? 'файла больше нет' : `ответ ${res.status}`);
      told = await res.json();
    } catch (e) { told = { trouble: e.message }; }
    if (C.report !== r) return;
    C.report = { job: last.id, made: last, places: [], ...told };
    draw();
  }

  /** The section is drawn anew only when it says something else. The progress of a check moves in its own line: a panel made
   *  anew every few seconds shuts an open list and takes the button from under the pointer. */
  function draw() {
    const { now, last, failed } = checks(), r = C.report, says = JSON.stringify([C.list, C.lost, C.deaf, chosen(), now && [now.id, env.jobs.waitsForRoom(now)], last?.id, failed?.id, r?.job, r?.waits, body()?.path]);
    if (says !== C.drawn || (now && (!C.line || C.line.text.isConnected === false))) { C.drawn = says; ctx.repaint(); } else if (now) tell(now);
  }

  async function start() {
    const who = body(), { era } = asked, animator = chosen();
    if (!who || C.busy) return;
    C.busy = 'Готовлю персонажа…'; ctx.repaint();
    try {
      if (!animator) await ctx.save(true);
      const character = await relay.rigRef(who);
      if (era !== asked.era) throw new Error('пока готовился персонаж, вы открыли другой проект');
      const job = await env.jobs.start(CHECK, { character }, { animator, set_of: animator ? '' : ctx.track(), only: C.only.trim() }, `${CHECK}:${Date.now()}`);
      if (era !== asked.era) return;
      asked.jobs += 1;  // a list asked for before knows nothing of it
      C.jobs = [job, ...C.jobs.filter(j => j.id !== job.id)];
    } catch (e) { toast(`Проверка не началась: ${e.message}`, 'bad'); }
    if (era !== asked.era) return;
    C.busy = '';
    ctx.repaint();
  }

  /** The place plays on the figure as it does in the game. */
  async function openPlace(p) {
    if (C.open === p.n) { close(); return; }
    if (ctx.laying()) return;
    const r = C.report, who = bodyOf(r.made, r.character?.name), mine = asked.step += 1, over = () => mine !== asked.step;
    C.open = p.n; C.said = null; ctx.repaint();
    try {
      if (!who) throw new Error(`модели ${r.character?.name || 'этой проверки'} больше нет в проекте`);
      const stands = await ctx.stand(who);
      if (over()) return;
      if (!stands) { close(); return; }  // the bench has said why
      const file = await clipsOf(r);
      if (over()) return;
      if (!ctx.show(file, p.clip)) throw new Error('персонаж ещё не стоит в сцене');
      ctx.clear(); ctx.repaint();
    } catch (e) {
      if (over()) return;
      toast(`Место не открылось: ${e.message}`, 'bad');
      close();
    }
  }
  /** The clips of the places are read once and belong to their report: the next one has its own. */
  function clipsOf(r) {
    const path = fileOf(r.made, 'clip_glb');
    r.file ||= ctx.readModel(env.fileUrl('companion', path), '.glb', 'companion', path).catch(e => { r.file = null; throw e; });
    return r.file;
  }
  function shut() { left(); ctx.leave(); }
  function close() { shut(); ctx.repaint(); }
  /** The set is played again: the place is over, and one still on its way comes too late. */
  function left() { asked.step += 1; C.open = 0; C.bar = null; }

  // ---- the section -------------------------------------------------------------------------------------------------
  function panel() {
    if (!C.list && !C.lost) return section('Проверка аниматора', el('p', { class: 'bn-muted' }, 'Ищу аниматоры игры…'));
    const list = C.list || [], lost = [C.lost, C.deaf].filter(Boolean), animator = chosen(), { now, last, failed } = checks(), has = animator || ctx.states() > 1, who = body(), looks = !who && env.files().searching;
    const pick = v => { if (C.open) shut(); ctx.pack().animator = v; ctx.save(); take(); ctx.repaint(); sync(); };
    const folder = a => a.path.split('/').slice(0, -1).pop() || '';
    return section('Проверка аниматора',
      el('p', { class: 'bn-muted' }, 'Проигрывает все переходы и смешения без движка и показывает, где ломается движение или форма.'),
      lost.length ? [lost.map(t => el('p', { class: 'bn-warn' }, t)), el('div', { class: 'bn-acts' }, press('Прочитать ещё раз', () => { C.lost = ''; C.deaf = ''; ctx.repaint(); sync(true); }))] : null,
      list.length ? el('label', { class: 'bn-stack' }, 'Что проверить', el('select', { 'data-focus': 'check-what', on: { change: ev => pick(ev.target.value) } }, el('option', { value: '', selected: !animator }, 'Этот набор'),
        el('optgroup', { label: 'Аниматоры игры' }, list.map(a => el('option', { value: a.path, selected: a.path === animator, title: a.path }, `${a.name} (${folder(a)})`))))) : null,
      !has ? el('p', { class: 'bn-muted' }, list.length ? 'В наборе меньше двух движений. Выберите аниматор игры или дайте состояниям клипы.' : 'Дайте клипы хотя бы двум состояниям: переходы между ними можно будет проверить.') : null,
      now ? running(now) : has ? [
        el('label', { class: 'bn-stack' }, 'Только состояния', el('input', { type: 'text', value: C.only, placeholder: 'все', title: 'Слова через запятую: имена состояний, клипов или слоёв', 'data-focus': 'check-only', on: { input: ev => { C.only = ev.target.value; } } })),
        press(C.busy || (last ? 'Проверить заново' : 'Проверить'), start, { cls: last ? '' : 'is-main', disabled: Boolean(C.busy) || !who, hint: who ? '' : 'Нужна модель персонажа' }),
        who && C.report?.character?.name === who.path.split('/').pop() ? null : el('p', { class: 'bn-muted' }, who ? `Проверю на модели ${who.path.split('/').pop()}.` : looks ? 'Ищу модель персонажа…' : 'Модель персонажа не найдена: выберите её в наборе.')] : null,
      failed && !now ? el('p', { class: 'bn-warn' }, failed.status === 'cancelled' ? 'Последняя проверка остановлена.' : failed.error || 'Последняя проверка не закончилась.') : null,
      last ? outcome(last, animator) : null);
  }

  const progressOf = job => job.progress?.text || (job.status === 'queued' ? 'Ждёт очереди…' : 'Проверяю…');
  function running(job) {
    C.line = { text: el('p', { 'aria-live': 'polite' }, progressOf(job)), bar: el('progress', { max: 1, value: job.progress?.fraction ?? null, 'aria-label': 'Ход проверки' }) };
    return el('div', { class: 'bn-made' }, C.line.text, C.line.bar,
      el('div', { class: 'bn-acts' }, press('Остановить', () => env.jobs.cancel(job.id).then(readJobs, e => toast(e.message, 'bad'))),
        env.jobs.waitsForRoom(job) ? press('Не ждать', () => env.jobs.hurry(job.id).then(readJobs, e => toast(e.message, 'bad')), { hint: 'Начать сейчас, хотя память занята' }) : null));
  }
  function tell(job) {
    const { text, bar } = C.line, words = progressOf(job);
    if (text.textContent !== words) text.textContent = words;
    if (job.progress?.fraction >= 0) bar.value = job.progress.fraction; else bar.removeAttribute('value');
  }

  function outcome(job, animator) {
    const r = C.report;
    if (!r || r.waits) return el('p', { class: 'bn-muted' }, 'Читаю итог проверки…');
    if (r.trouble) return [el('p', { class: 'bn-warn' }, `Итог проверки не прочитан: ${r.trouble}`), el('div', { class: 'bn-acts' }, press('Прочитать итог ещё раз', () => { take(true); ctx.repaint(); }))];
    const when = new Date(job.receipt?.at || job.at), at = when.toLocaleString('ru', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    const game = C.list?.find(a => a.path === animator), list = C.all ? r.places : r.places.slice(0, FIRST), only = job.params?.only, called = list.findIndex(p => p.kind === 'call');
    return [
      el('p', {}, r.places.length ? `Ломается мест: ${r.places.length}. ` : 'Переходы и форма целы. ', el('span', { class: 'bn-muted' }, `Проверено случаев: ${r.looked.cases}${only ? `, только «${only}»` : ''}; ${at}, персонаж ${r.character.name}.`)),
      game && game.modified * 1000 > when.getTime() ? el('p', { class: 'bn-warn' }, 'Аниматор с тех пор изменился.') : null,
      r.looked.left_out ? el('p', { class: 'bn-warn' }, `Не хватило времени на случаев: ${r.looked.left_out}. Назовите состояния, которые важнее.`) : null,
      r.places.length ? el('ol', { class: 'bn-places' }, list.flatMap((p, i) => [i === called && i > 0 ? el('li', { class: 'bn-places-head' }, 'Если код игры позовёт состояние сам') : null, placeRow(p)])) : null,
      r.places.length > list.length ? press(`Показать ещё ${r.places.length - list.length}`, () => { C.all = true; ctx.repaint(); }) : null,
      el('div', { class: 'bn-acts' }, job.outputs.film ? el('a', { class: 'bn-btn', href: link(job, 'film'), target: '_blank', rel: 'noopener' }, 'Видео худших мест') : null,
        job.outputs.sheet ? el('a', { class: 'bn-btn', href: link(job, 'sheet'), target: '_blank', rel: 'noopener' }, 'Лист кадров') : null),
      el('details', { class: 'bn-more', open: C.how || null, on: { toggle: ev => { C.how = ev.target.open; } } }, el('summary', {}, 'Как проверялось'), el('ul', { class: 'bn-left-out' }, [...r.assumed.map(cap), `Не учтено: ${r.not_covered.join('; ')}`, ...r.notes.map(cap)].map(t => el('li', {}, t))))];
  }

  function placeRow(p) {
    const open_ = C.open === p.n, hard = p.times_over >= RED ? 'is-red' : p.times_over >= AMBER ? 'is-amber' : '', [worst] = p.findings;
    return el('li', { class: `bn-place${open_ ? ' is-open' : ''}` },
      el('button', { type: 'button', class: 'bn-place-name', 'data-focus': `check-place-${p.n}`, 'aria-expanded': String(open_), disabled: !p.clip || ctx.laying(), title: !p.clip ? 'Клип этого места не записан: мест слишком много' : ctx.laying() ? 'Сначала соберётся набор: персонаж в сцене занят' : 'Показать на персонаже', on: { click: () => openPlace(p) } },
        el('i', { class: `bn-place-no ${hard}` }, String(p.n)), el('span', {}, el('b', {}, p.title), el('small', {}, worst.what))),
      open_ ? details(p) : null);
  }

  function details(p) {
    const now = ctx.shown();
    if (!now) return el('p', { class: 'bn-muted bn-place-body' }, 'Читаю клип…');
    const { fps = 30 } = C.report, marks = breaksOf(p, now.seconds, fps), go = f => { C.said = f; ctx.at(Math.min(now.seconds, f.worst_frame / fps)); ctx.said(says()); ctx.clear(); };
    C.bar = el('input', { type: 'range', min: 0, max: now.seconds, step: 0.001, value: now.t, 'aria-label': 'Время в этом месте, секунд', 'data-focus': 'check-time', on: { input: ev => ctx.at(Number(ev.target.value)) } });
    const where = p.where || '', rest = Object.entries(p.parameters || {}).map(([k, v]) => `${k} ${typeof v === 'number' ? String(Math.round(v * 100) / 100).replace('.', ',') : v ? 'да' : 'нет'}`).filter(w => !where.split(', ').includes(w));
    return el('div', { class: 'bn-place-body' },
      el('div', { class: 'bn-breaks' }, el('div', { 'aria-hidden': 'true' }, marks.map(m => el('i', { style: `left:${(m.from * 100).toFixed(1)}%;width:${Math.max(1, (m.to - m.from) * 100).toFixed(1)}%`, title: m.what }))), C.bar),
      p.why ? el('p', {}, `Причина: ${p.why}.`) : null,
      p.findings.map((f, i) => el('button', { type: 'button', class: 'bn-finding', 'data-focus': `check-finding-${i}`, title: 'Остановить на этом моменте', on: { click: () => go(f) } }, icon('tag', 14), el('span', {}, cap(f.what)))),
      p.more ? el('p', { class: 'bn-muted' }, `И ещё замечаний: ${p.more}.`) : null,
      el('p', { class: 'bn-muted' }, cap([where, ...rest].filter(Boolean).join(', '))),
      !p.also?.length ? null : p.also.length <= ALSO ? el('p', { class: 'bn-muted' }, `Так же ломаются: ${p.also.map(o => o.title).join('; ')}.`)
        : el('details', { class: 'bn-more', open: C.also || null, on: { toggle: ev => { C.also = ev.target.open; } } }, el('summary', {}, `Так же ломаются: ещё ${p.also.length}`), el('ul', { class: 'bn-left-out' }, p.also.map(o => el('li', {}, o.title)))),
      el('div', { class: 'bn-acts' }, press('Закрыть место', close, { hint: 'Вернуться к набору' })));
  }

  /** The place that is open, and the finding it was stopped at. */
  function says() { const p = C.open && C.report?.places.find(x => x.n === C.open); return p ? `${p.title}: ${(C.said || p.findings[0]).what}` : ''; }

  return {
    panel, sync, heard, close, left, state: C,
    /** The time of the place that plays goes on. */
    tick(t) { if (C.bar) C.bar.value = t; },
    says,
    forget() { for (const k of Object.keys(asked)) asked[k] += 1; Object.assign(C, fresh()); },
  };
}
