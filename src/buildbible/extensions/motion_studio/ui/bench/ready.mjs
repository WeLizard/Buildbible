// A clip that is not made but is there already: the owner's own file or one of the machine's clip library. It becomes an
// attempt of a movement like any other, with the same verdicts and the same way onto the character.
import { TAKEN } from './relay.mjs';

const AS_IS = /\.(glb|gltf|fbx)$/i, THROUGH = /\.bvh$/i;

/** ctx: { env, el, press, toast, moves, relay, repaint() } */
export function mountReady(ctx) {
  const { env, el, toast, moves, relay } = ctx;
  const O = { to: '', seen: '', from: 'file', file: null, lib: '', clip: '', loop: false, busy: false };
  const library = () => env.status()?.clip_library || {};
  const named = path => path.split('/').pop().replace(/\.[^.]+$/, '');

  async function send(stage) {
    const m = relay.meant(O.to.trim()), pid = env.pid();
    if (!m.code) { toast('Назовите движение: по имени клип попадёт в список.', 'bad'); return; }
    O.busy = true; ctx.repaint();
    try {
      const at = stage === 'body' ? relay.bodyStage(m) : 1;
      await relay.ensureRoute(m, at, stage === 'body' ? 'Готовый клип на персонаже' : 'Готовое движение');
      await relay.checkStage(m.code, at);
      const loop = { slot: m.code.slice(0, 80), auto_loop: O.loop };
      if (O.from === 'library') {
        if (!O.lib || !O.clip) throw new Error('выберите клип библиотеки');
        await relay.startJob(TAKEN, m.code, 1, `${O.lib}#${O.clip}|${O.loop}|${Date.now()}`, {}, { provider: 'clip_library', library_file: O.lib, library_clip: O.clip, ...loop });
      } else {
        if (!O.file) throw new Error('выберите файл');
        if (THROUGH.test(O.file.name) || (O.loop && /\.glb$/i.test(O.file.name))) {
          const clip = await env.uploadRef(O.file, 'clip');
          relay.still(pid);
          await relay.startJob(TAKEN, m.code, 1, `${O.file.name}|${O.loop}|${Date.now()}`, { clip }, { provider: 'clip_import', ...loop });
        } else if (AS_IS.test(O.file.name)) {
          const kept = await env.keepFile(O.file, `clip-${m.code}`);
          relay.still(pid);
          await env.board('add_movement_step', { project_id: pid, code: m.code, stage: at, enforce: true, item_key: `companion:${kept}`, note: `Свой файл: ${O.file.name}`.slice(0, 200), ...(m.fresh ? { title: named(O.file.name) } : {}) });
          relay.still(pid);
          await moves.load(true);
          moves.open(m.code, stage === 'body' ? relay.bodyStage(m) : 1);
        } else throw new Error('подходят GLB, GLTF, FBX и BVH');
      }
      O.file = null;
    } catch (e) { toast(`Клип не взят: ${e.message}`, 'bad'); } finally { O.busy = false; ctx.repaint(); }
  }

  /** `stage`: 'capture' — a bare movement for the movement `code`, 'body' — a clip that already lies on the character. */
  function form(stage, code = '') {
    const lib = library(), files = lib.files || [], shelf = files.find(f => f.file === O.lib), body = stage === 'body', from = body ? 'file' : O.from;
    if (body) relay.follow(O, 2); else O.to = code;
    const choice = (id, title) => el('label', { class: 'bn-check-line' }, el('input', { type: 'radio', name: 'bn-ready-from', checked: from === id, on: { change: () => { O.from = id; ctx.repaint(); } } }), title);
    return el('form', { class: 'bn-form', on: { submit: ev => { ev.preventDefault(); send(stage); } } },
        body ? [el('h3', {}, 'Готовый клип на персонаже'), el('p', { class: 'bn-muted' }, 'Принятый захват переносится сюда сам или кнопкой у движения. Здесь кладут клип, сделанный в другой программе.')] : null,
        body ? relay.moveFields(O, 2) : null,
        body ? null : el('div', { class: 'bn-acts' }, choice('file', 'Свой файл'), choice('library', 'Библиотека клипов')),
        from === 'file' ? el('label', { class: 'bn-stack' }, body ? 'Файл, где движение уже на персонаже' : 'Файл движения', el('input', { type: 'file', accept: body ? '.glb,.gltf,.fbx' : '.glb,.gltf,.fbx,.bvh', on: { change: ev => { O.file = ev.target.files[0] || null; ctx.repaint(); } } }), O.file ? el('small', {}, O.file.name) : null)
          : !files.length ? el('p', { class: 'bn-muted' }, `${lib.detail || 'Библиотека клипов не подключена.'} Папку задают в меню проекта, «Подключения инструментов».`) : [
            el('label', { class: 'bn-stack' }, 'Файл библиотеки', el('select', { on: { change: ev => { O.lib = ev.target.value; O.clip = files.find(f => f.file === O.lib)?.clips[0] || ''; ctx.repaint(); } } }, el('option', { value: '', selected: !shelf, disabled: true }, 'Выберите'), files.map(f => el('option', { value: f.file, selected: f === shelf }, `${f.file} (${f.clip_count})`)))),
            shelf ? el('label', { class: 'bn-stack' }, 'Клип', el('select', { on: { change: ev => { O.clip = ev.target.value; } } }, shelf.clips.map(c => el('option', { value: c, selected: c === O.clip }, c)))) : null],
        body ? null : el('label', { class: 'bn-check-line', title: 'Из движения вырежется отрезок, который повторяется без шва' }, el('input', { type: 'checkbox', checked: O.loop, on: { change: ev => { O.loop = ev.target.checked; } } }), 'По кругу'),
        el('button', { type: 'submit', class: 'bn-btn is-main', disabled: O.busy }, O.busy ? 'Беру…' : 'Взять клип'),
        body ? null : relay.underway(TAKEN));
  }

  return { form, from(where) { O.from = where; }, forget() { Object.assign(O, { to: '', seen: '', file: null, lib: '', clip: '', busy: false }); } };
}
