// «Посадить на эталон» under the name of the model on the stand of the rig: a model of the project gives its skeleton to the one that is
// open (`seat.mjs`, run by the operation `rig-seat`). The model stays as it is, what comes out is another file.
import { mayHaveSkeleton } from './glb.mjs';
import { rigChecks } from './rig-models.mjs';
import { keyPart, titleOf } from './things.mjs';

const SEAT = 'rig-seat', KEY = /^seat:(.*):[^:]+$/, POLL = 2500, LAST = 'bb-motion-standard:';

/** What the report of a job says to a person: [what came of it, what he has to look at]. */
export function saysSeat(report) {
  const { bones, added, kept, absent = [], clips, known = {}, joints, twists } = report, n = globalThis.BBWords.plural;
  const done = [`Общих костей ${bones}${added ? `, добавлено ${added}` : ''}${kept ? `, своих осталось ${kept}` : ''}.`, 'Кожа не сдвинулась, поза эталона сошлась.', joints ? 'Суставы гнутся по правилам эталона.' : '', twists ? 'Поворот кистей и стоп делят между собой кости скрутки эталона, которых у модели не было.' : '', clips ? `${n(clips, 'Пересчитан', 'Пересчитаны', 'Пересчитано')} ${clips} ${n(clips, 'клип', 'клипа', 'клипов')}.` : ''].filter(Boolean).join(' ');
  const look = [absent.length ? `Этих суставов у модели нет, кости стоят по пропорциям: ${absent.slice(0, 4).join(', ')}${absent.length > 4 ? ` и ещё ${absent.length - 4}` : ''}.` : '',
    known.model === 'build' || known.standard === 'build' ? `Кости ${known.model === 'build' ? 'модели' : 'эталона'} узнаны по строению. Проверьте «Части тела» в «Правке».` : '', known.guessed ? 'Левая и правая сторона могут быть перепутаны.' : ''].filter(Boolean).join(' ');
  return [done, look];
}

/** ctx: { env, B, press, report(text), openModel(key) } */
export function rigSeats({ env, B, press, report, openModel }) {
  const { el, setChildren } = env, jobs = new Map(), said = new Map(), checks = rigChecks(env, mayHaveSkeleton);
  const box = el('details', { class: 'rb-resource' }), body = el('div', { class: 'rb-picker' });
  let busy = false, timer = 0, standard = '', empty = '';  // the title of a model he has chosen that turned out to have no skeleton
  const last = () => { try { return localStorage.getItem(LAST + env.pid()) || ''; } catch { return ''; } };
  const keep = (key, pid = env.pid()) => { try { if (key) localStorage.setItem(LAST + pid, key); else localStorage.removeItem(LAST + pid); } catch { /* the choice lives till the page is closed */ } };
  const nameOf = job => decodeURIComponent(KEY.exec(job.key || '')?.[1] || '');
  box.append(el('summary', {}, 'Посадить на эталон'), body);
  box.addEventListener('toggle', () => { if (box.open) { paint(); sync(); } else checks.reset(); });

  async function sync() {
    clearTimeout(timer);
    const pid = env.pid();
    if (!pid || !box.open) return;
    let list = [];
    try { list = await env.jobs.list(60); } catch { if (pid === env.pid() && [...jobs.values()].some(j => !j.finished)) timer = setTimeout(sync, 2 * POLL); return; }
    if (pid !== env.pid()) return;
    for (const j of list.filter(j => j.operation === SEAT && KEY.test(j.key || ''))) {
      jobs.set(j.id, j);
      if (j.status === 'preview' && !said.has(j.id)) await tell(j, pid);
      if (pid !== env.pid()) return;  // another project is open by now
    }
    paint();
    if ([...jobs.values()].some(j => !j.finished)) timer = setTimeout(sync, POLL);
  }

  /** What came of a finished job, and its file among those of the project. */
  async function tell(job, pid) {
    said.set(job.id, {});
    try {
      const report = await env.request(env.connected(`/file?root=companion&path=${encodeURIComponent(`jobs/${job.id}/${job.outputs.report.file}`)}`, pid));
      const name = `seat-${job.id.slice(2, 14)}`, kept = env.files().assets.find(a => a.asset === name);
      said.set(job.id, { report, file: kept?.file || (await env.jobs.keep(job.id, 'rigged_glb', name)).file });
    } catch (e) { said.set(job.id, { problem: e.message }); }
  }

  async function send() {
    const pid = env.pid(), { key: model, name } = B.file || {}, split = key => [key.slice(0, key.indexOf(':')), key.slice(key.indexOf(':') + 1)];
    if (!model || !standard) return;
    busy = true; paint();
    try {
      const inputs = { model: await env.importFile(...split(model), 'model'), standard: await env.importFile(...split(standard), 'model') };
      if (pid !== env.pid()) return;
      keep(standard, pid);
      const job = await env.jobs.start(SEAT, inputs, {}, `seat:${keyPart(name, 90)}:${Date.now().toString(36)}`);
      jobs.set(job.id, job);
      timer = setTimeout(sync, 900);
    } catch (e) { report(`Модель не посажена: ${e.message}`); } finally { busy = false; paint(); }
  }

  function row(job) {
    const { report: told, file, problem } = said.get(job.id) || {}, wrong = job.error || problem;
    const state = wrong ? 'Не вышло' : file ? 'Готово' : job.status === 'cancelled' ? 'Остановлено' : job.status === 'queued' ? 'В очереди' : `${job.progress?.text || 'Сажаю'}…`, [done, look] = told ? saysSeat(told) : ['', ''];
    return el('div', { class: 'rb-seat' }, el('strong', {}, `${nameOf(job)} · ${state}`), wrong ? el('p', { class: 'rb-warn' }, wrong) : null, done ? el('p', { class: 'rb-muted' }, done) : null, look ? el('p', { class: 'rb-warn' }, look) : null,
      file ? press('Открыть', () => openModel(`companion:${file}`)) : !job.finished ? press('Остановить', () => env.jobs.cancel(job.id).then(sync, e => report(e.message))) : null);
  }

  /** A chair or a tree has no skeleton to give. What could not be looked into stays: that is no proof. */
  async function sift(files, keys, options, first) {
    await Promise.all(files.map(async (f, i) => {
      if (await checks.check(f) !== false || !options[i].isConnected) return;
      if (last() === keys[i]) keep('');
      if (standard === keys[i]) { standard = ''; empty = titleOf(f); paint(); } else options[i].remove();
    }));
    if (files.length && first.isConnected && options.every(o => !o.isConnected) && !env.files().searching) first.textContent = 'Других моделей со скелетом в проекте нет';
  }

  function paint() {
    if (!box.open) return;
    const all = env.files().models.filter(f => /\.glb$/i.test(f.path) && `${f.source}:${f.path}` !== B.file?.key).sort((a, b) => titleOf(a).localeCompare(titleOf(b))), keys = all.map(f => `${f.source}:${f.path}`);
    if (!keys.includes(standard)) standard = keys.includes(last()) ? last() : '';
    const titles = all.map(titleOf), first = el('option', { value: '', selected: !standard }, env.files().searching ? 'Ищу модели…' : all.length ? 'Выберите модель' : 'Других моделей в проекте нет');
    const options = all.map((f, i) => el('option', { value: keys[i], selected: keys[i] === standard, title: keys[i] }, titles.indexOf(titles[i]) === titles.lastIndexOf(titles[i]) ? titles[i] : keys[i]));
    setChildren(body, el('p', { class: 'rb-muted' }, 'Скелет эталона встанет в эту модель. Движения эталона будут играть на ней сразу, без переноса. Сама модель не изменится, получится новый файл.'),
      el('label', { class: 'rb-field' }, 'Эталон', el('select', { on: { change: ev => { standard = ev.target.value; empty = ''; paint(); } } }, first, options)),
      empty ? el('p', { class: 'rb-warn' }, `В модели «${empty}» нет скелета. Выберите другую.`) : null,
      press(busy ? 'Отправляю…' : 'Посадить', send, { cls: 'is-main', disabled: busy || !standard || !B.file }),
      [...jobs.values()].sort((a, b) => String(b.at || '').localeCompare(String(a.at || ''))).slice(0, 3).map(row));
    sift(all, keys, options, first);
  }

  return { box, release: checks.reset, refresh() { box.hidden = !/\.glb$/i.test(B.file?.path || B.file?.name || ''); paint(); }, forget() { clearTimeout(timer); jobs.clear(); said.clear(); checks.reset(); standard = empty = ''; } };
}
