// «Посчитать тканью»: the clothes of the clip in the scene are counted as cloth by the operation `motion-cloth`; what comes
// back lies over the whole movement on the part of the clothes alone, as a piece (orders.mjs, piece.mjs). Springs answer at
// once and serve all the clips of the character; cloth takes some seconds, belongs to this clip, and makes real folds.
import { mountOrders, movementMark } from './orders.mjs';
import { physicsOn } from './springs.mjs';

const CLOTH = 'motion-cloth';
export const FABRICS = [
  { id: 'thin', title: 'Тонкая', hint: 'Струится и ложится на тело' },
  { id: 'usual', title: 'Обычная', hint: 'Хлопок, трикотаж: школьная юбка, рубашка' },
  { id: 'dense', title: 'Плотная', hint: 'Пальто, плащ, джинса: крупные складки' },
  { id: 'shaped', title: 'Держит форму', hint: 'Пышная юбка, как на подъюбнике: не опадает' }];
const share = v => `${String(Math.round(v * 10) / 10).replace('.', ',')}%`;

export function mountCloth(ctx) {
  const { env, el, press, section, bench: B, changed } = ctx, C = { fabric: '' };
  const orders = mountOrders(ctx, { operation: CLOTH, kind: 'cl', seen: 'bb-bench:cloth', what: () => 'Ткань посчитана',
    made: ({ key, params }, note) => ({ engine: params.engine, fabric: params.fabric, over: (key || '').split(':').pop(), was: note?.inside?.[0], now: note?.inside?.[1] }),
    laid(strips) { B.item = ''; C.fabric = ''; changed(); if (!B.playing) ctx.seek(0); } });
  const engine = () => { const all = env.engines(CLOTH); return all.find(x => !x.off) || all[0]; }, titled = id => FABRICS.find(f => f.id === id)?.title.toLowerCase() || '';
  const count = (fabric, instead = '') => orders.order({ engine: engine().id, fabric }, { instead, tail: movementMark(B.doc) });

  /** The clothes that are being counted, that did not come out, and those that came while the clip was closed. */
  function news() {
    return orders.mine().map(job => {
      const go = job.progress || {}, title = `Ткань, ${titled(job.params?.fabric)}`;
      if (orders.working(job)) return section(`${title}: считаю`, el('progress', { max: '1', value: go.fraction || null }), el('p', { class: 'bn-muted' }, go.text || (job.status === 'queued' ? 'В очереди за видеокартой' : 'Идёт')),
        env.jobs.waitsForRoom(job) ? press('Не ждать', () => orders.hurry(job), { hint: 'Запустить, хотя компьютер занят' }) : null, press('Остановить', () => orders.stop(job)));
      if (job.status === 'cancelled') { orders.drop(job); return null; }
      if (job.status !== 'preview' || job.trouble) return section(`${title}: не вышло`, el('p', { class: 'bn-warn' }, job.trouble || job.error || 'Задание прервалось.'),
        el('div', { class: 'bn-acts' }, press('Ещё раз', () => { orders.drop(job); count(job.params.fabric, job.instead); }, { cls: 'is-main', disabled: orders.state.starting }), press('Убрать', () => orders.leave(job))));
      return section(`${title}: готово`, el('div', { class: 'bn-acts' }, press('Надеть', () => orders.put(job), { cls: 'is-main' }), press('Не нужно', () => orders.leave(job))));
    }).filter(Boolean);
  }

  /** Which cloth it is and the button; over clothes that are counted already — what came of it as well. */
  function box(strip = B.doc.strips.find(s => s.cloth)) {
    const by = engine(), made = strip?.made || {}, chosen = C.fabric || made.fabric || 'usual', on = strip && strip.on !== false, stale = strip && made.over && made.over !== movementMark(B.doc);
    const flip = () => { strip.on = !on; changed(); }, remove = () => { B.doc.strips = B.doc.strips.filter(s => s.piece !== strip.piece); B.item = ''; changed(); };
    return section(strip ? strip.says || 'Ткань' : 'Ткань',
      strip ? [Number.isFinite(made.now) ? el('p', { class: 'bn-muted' }, `Внутри тела было ${share(made.was)} одежды, осталось ${share(made.now)}. Исходный клип не изменён.`) : null,
        stale ? el('p', { class: 'bn-warn' }, 'Движение с тех пор изменилось: посчитайте заново.') : null,
        el('div', { class: 'bn-acts' }, press(on ? 'Показать как было' : 'Показать ткань', flip), press('Удалить', remove))]
        : el('p', { class: 'bn-muted' }, 'Складки, вес и касания тела считаются по-настоящему, на весь этот клип. Тело и само движение не меняются.'),
      !by ? el('p', { class: 'bn-muted' }, 'Считать нечем: движок ткани не подключён.') : by.off ? el('p', { class: 'bn-warn' }, by.off) : [
        el('div', { class: 'bn-chips', role: 'group', 'aria-label': 'Какая ткань' }, FABRICS.map(f => press(f.title, () => { C.fabric = f.id; ctx.repaint(); }, { active: f.id === chosen, hint: f.hint }))),
        press(orders.state.starting ? 'Отправляю…' : strip ? 'Посчитать заново' : 'Посчитать тканью', () => count(chosen, strip?.piece), { cls: strip && !stale && chosen === made.fabric ? '' : 'is-main', disabled: orders.busy() || !B.perf?.skinned, hint: 'Работает видеокарта. Короткий клип — меньше минуты' })],
      on && physicsOn(B.doc.physics) && B.doc.physics.out === 'engine' ? el('p', { class: 'bn-muted' }, 'Качание у этого персонажа считает игра. Для этого клипа выключите его у одежды, иначе оно ляжет поверх ткани.') : null);
  }

  return { news, box, sync: orders.sync, forget() { orders.forget(); C.fabric = ''; } };
}
