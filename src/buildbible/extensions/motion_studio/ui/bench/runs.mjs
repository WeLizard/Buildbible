// Runs with the owner's gates: an agent makes a take and waits for his word before the next step (onboarding/pipelines.py).
// They are judged here, in a window over the bench; an approved movement becomes an attempt of its movement.
import { titleFrom } from './relay.mjs';
import { openWindow } from './windows.mjs';

const WAITS = ['review', 'waiting'];

/** ctx: { env, el, press, toast, host, moves, load(what), repaint() } */
export function mountRuns(ctx) {
  const { env, el, press, toast, moves } = ctx;
  const R = { list: [], blocks: [], waited: new Set(), box: null };
  const waiting = () => R.list.filter(r => WAITS.includes(r.status));

  async function sync() {
    const pid = env.pid();
    if (!pid) return;
    try {
      const { runs } = await env.request(env.connected('/pipelines'));
      if (pid !== env.pid()) return;
      R.list = runs || [];
      ctx.repaint();
    } catch (e) { /* the list stays as it was: the next look will tell */ }
  }

  /** What was approved in this window goes where its kind belongs. */
  async function adopt(state) {
    const takes = state.steps.at(-1).takes, take = takes.filter(t => t.status === 'approved').at(-1), mark = take && `${state.id}:${take.n}`;
    takes.filter(t => t.status === 'review').forEach(t => R.waited.add(`${state.id}:${t.n}`));
    if (!take || !R.waited.delete(mark)) return;
    const binding = take.binding || (state.binding?.step === state.steps.at(-1).id && state.binding);
    if (binding) {
      await moves.load(true);
      if (!binding.output || binding.output === 'motion_glb') return;
    }
    if (!take.kept?.motion_glb) return;
    const code = (take.params?.slot || state.params?.slot || state.id.slice(0, 10)).trim(), words = state.params?.prompt_ru || take.params?.prompt || state.params?.prompt || '', fresh = !moves.state.data?.movements.some(m => m.code === code);
    try {
      const pid = env.pid(), file = await env.fileOf(take.kept.motion_glb);
      ctx.relay.still(pid);
      await ctx.relay.ensureRoute(ctx.relay.meant(code), 1, 'Готовое движение из запуска');
      ctx.relay.still(pid);
      await env.board('add_movement_step', { project_id: pid, code, stage: 1, enforce: true, item_key: `companion:${file}`, note: `Запуск ${state.id}, дубль ${take.n}`, ...(fresh && words ? { title: titleFrom(words) } : {}) });
      toast(`Движение лежит в «Захвате» под именем ${code}.`);
      await moves.load(true);
    } catch (e) { toast(`Движение одобрено, но в список не попало: ${e.message}`, 'bad'); }
  }

  async function open() {
    const pid = env.pid(), { mountPipelineRun } = await import('/static/pipeline-gates.js');
    if (pid !== env.pid() || R.box) return;
    const places = waiting().map(r => ({ r, place: el('div', {}) }));
    const box = R.box = openWindow(ctx, { title: 'Ждут вашего решения', cls: 'is-wide', onClose: () => { R.blocks.forEach(b => b.destroy()); R.blocks = []; R.box = null; sync(); } });
    box.draw(el('p', { class: 'bn-muted' }, 'Эти запуски начал агент или прежний экран. Если указаны движение и этап, одобренный результат сохранится там. Оценку этапа ты ставишь отдельно.'),
      places.map(({ r, place }) => el('section', { class: 'bn-run' }, el('p', { class: 'bn-muted' }, `От ${new Date(r.at).toLocaleDateString('ru', { day: 'numeric', month: 'long' })}`), place)));
    R.blocks = places.map(({ r, place }) => mountPipelineRun(place, pid, r.id, { movements: () => moves.state.data, onUpdate: adopt, onOpen: ({ path }) => { box.close(); ctx.load({ root: 'companion', path }); } }));
  }

  return {
    sync, open,
    /** Above the list of movements, only while something waits. */
    batch() { const n = waiting().length; return n ? el('div', { class: 'bn-pad bn-batch' }, press(`Запуски, которые ждут решения: ${n}`, open, { hint: 'Сделанное агентом с остановкой на ваше слово' })) : null; },
    forget() { R.box?.close(); R.list = []; R.waited.clear(); },
  };
}
