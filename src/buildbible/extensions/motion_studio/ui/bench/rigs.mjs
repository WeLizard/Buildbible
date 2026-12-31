// A skeleton for a character that came without one: a model is only a statue till it has bones. The skeleton is built by
// the machine («Подготовка рига»); the result becomes the character of the group, so its movements open on it at once.
import { titleOf } from './things.mjs';
const RIG = 'motion-rig-character', KEY = /^rig:([^:]*):/, POLL = 4000;

/** ctx: { env, el, press, toast, moves, relay, load(what), repaint() } */
export function mountRigs(ctx) {
  const { env, el, press, toast, moves, relay } = ctx;
  const O = { track: null, model: '', skip: '', busy: false, open: false, jobs: new Map(), timer: 0 };
  const { groups } = relay;
  const whose = track => { const g = groups().find(x => x.track === track) || { track: '', title: '', names: [] }; return { track: g.track, group: g.title, names: g.names }; };
  const track = () => O.track ?? moves.current()?.track ?? groups()[0]?.track ?? '';

  async function sync() {
    clearTimeout(O.timer);
    const pid = env.pid();
    if (!pid) return;
    let list = [];
    try { list = await env.jobs.list(60); } catch (e) { return; }
    if (pid !== env.pid()) return;
    list.filter(j => j.operation === RIG && KEY.test(j.key || '')).forEach(j => O.jobs.set(j.id, { ...j, taken: O.jobs.get(j.id)?.taken }));
    for (const j of O.jobs.values()) if (j.status === 'preview' && !j.taken) await take(j, pid);
    ctx.repaint();
    if ([...O.jobs.values()].some(j => !j.finished)) O.timer = setTimeout(sync, POLL);
  }

  /** A finished skeleton is kept once, also when the page was closed while it was made. */
  async function take(job, pid) {
    job.taken = true;
    const name = `rig-${job.id.slice(2, 14)}`, kept = env.files().assets.find(a => a.asset === name);
    if (kept) { job.file = kept.file; return; }
    try {
      const made = await env.jobs.keep(job.id, 'rigged_glb', name);
      if (pid !== env.pid()) return;
      job.file = made.file;
      await relay.setWay(whose(decodeURIComponent(KEY.exec(job.key)[1])), { character: `companion:${made.file}` });
    } catch (e) { job.problem = e.message; }
  }

  async function send() {
    const pid = env.pid(), [root, path] = O.model.split(/:(.*)/s);
    if (!path) { toast('Выберите модель, которой нужен скелет.', 'bad'); return; }
    O.busy = true; ctx.repaint();
    try {
      const mesh = await env.importFile(root, path, 'model');
      relay.still(pid);
      const job = await env.jobs.start(RIG, { mesh }, { provider: 'skintokens', skip_meshes: O.skip.trim().slice(0, 300) }, `rig:${encodeURIComponent(track()).slice(0, 60)}:${Date.now().toString(36)}`);
      O.jobs.set(job.id, job);
      O.timer = setTimeout(sync, 1500);
    } catch (e) { toast(`Скелет не заказан: ${e.message}`, 'bad'); } finally { O.busy = false; ctx.repaint(); }
  }

  function form() {
    const list = groups(), now = whose(track()), words = now.names.map(n => n.toLowerCase());
    const like = f => (f.pack ? (words.includes(f.pack.name.toLowerCase()) ? -1 : 0.5) : words.some(w => f.name.toLowerCase().includes(w)) ? 0 : /(^|\/)(characters?|heroes|npcs?|models?)\//i.test(f.path) ? 1 : 2);
    const models = env.files().models.filter(f => /\.glb$/i.test(f.path) && (f.pack ? f.pack.role === 'mesh' : !/anim|clip|mocap/i.test(f.path))).sort((a, b) => like(a) - like(b) || a.path.localeCompare(b.path)).slice(0, 120);
    return el('details', { class: 'bn-more', open: O.open || null, on: { toggle: ev => { O.open = ev.target.open; } } }, el('summary', {}, 'Скелет для модели без костей'),
      el('form', { class: 'bn-form', on: { submit: ev => { ev.preventDefault(); send(); } } },
        el('p', { class: 'bn-muted' }, 'Для фигуры, похожей на человека: кости и веса строятся сами. Готовый персонаж встанет в этой группе на место прежнего.'),
        list.length > 1 ? el('label', { class: 'bn-stack' }, 'Чей персонаж', el('select', { on: { change: ev => { O.track = ev.target.value; ctx.repaint(); } } }, list.map(g => el('option', { value: g.track, selected: g.track === now.track }, g.title)))) : null,
        el('label', { class: 'bn-stack' }, 'Модель', el('select', { on: { change: ev => { O.model = ev.target.value; ctx.repaint(); } } }, el('option', { value: '', selected: !O.model, disabled: true }, env.files().searching ? 'Ищу модели…' : 'Выберите файл GLB'),
          models.map(f => el('option', { value: `${f.source}:${f.path}`, selected: O.model === `${f.source}:${f.path}` }, titleOf(f))))),
        el('label', { class: 'bn-stack' }, 'Чему кости не нужны', el('input', { type: 'text', value: O.skip, placeholder: 'Имена деталей через запятую, если есть', 'data-focus': 'rig-skip', on: { input: ev => { O.skip = ev.target.value; } } })),
        el('button', { type: 'submit', class: 'bn-btn is-main', disabled: O.busy || !O.model }, O.busy ? 'Отправляю…' : 'Сделать скелет'),
        [...O.jobs.values()].slice(-3).map(j => el('div', { class: 'bn-layer' }, el('span', { class: 'bn-layer-name' }, j.error || j.problem ? 'Скелет не вышел' : j.file ? 'Скелет готов' : j.status === 'queued' ? 'В очереди' : 'Строю скелет'), el('small', { class: 'bn-muted' }, j.error || j.problem || (j.file ? '' : j.progress?.text || '')),
          j.file ? press('Открыть', () => ctx.load({ root: 'companion', path: j.file })) : !j.finished ? press('Остановить', () => env.jobs.cancel(j.id).then(sync, e => toast(e.message, 'bad'))) : null))));
  }

  return { form, sync, unfold() { O.open = true; }, forget() { clearTimeout(O.timer); O.jobs.clear(); Object.assign(O, { track: null, model: '', skip: '', busy: false }); } };
}
