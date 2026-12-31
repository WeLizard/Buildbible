// «Догенерировать кусок»: the chosen stretch of the movement is made anew, by words or without them: then the body goes by
// itself from the pose before the stretch to the one after it. The movement as it stands in the scene
// goes to the operation `motion-piece` (orders.mjs); what comes back is laid over it (piece.mjs), and the frames around stay
// as they were.
import { isHuman } from './anatomy.mjs';
import { layerKeys } from './doc.mjs';
import { tiles } from './emblem.mjs';
import { mountOrders, orderKey } from './orders.mjs';
import { isCreature } from './who.mjs';

const PIECE = 'motion-piece', KIND = 'pc';
// a human body of an engine has these parts; fingers, ears and a tail stay with the movement they had
const BODY = /^(root|torso|head|(arm|leg|toes)[LR])$/, FACE = /^(face|eyes)$/;
const comma = v => String(Math.round(v * 10) / 10).replace('.', ',');

export const pieceKey = (doc, now) => orderKey(KIND, doc, now);

/** What does an engine do: it is told what happens there, or it joins the poses around the stretch by itself. */
export const joins = engine => engine.words === false;

/** Is it a human body, by what the owner said of the character or by its bones. */
export const humanBody = (perf, kind) => (kind ? !isCreature(kind) : isHuman(perf) && !perf.rig.parts.some(p => /^(tail|wing|ear)/.test(p.id)));

/** Who moves decides what makes the piece: a human body goes to the engine that knows one, anybody else — and a human whose
 *  tail or ears are asked for — to the one that moves his own skeleton. `kind`: what the owner said of the character. */
export function bestEngine(list, perf, kind, parts = []) {
  const free = list.filter(x => !x.off && !(x.whole && parts.length));
  const want = humanBody(perf, kind) && parts.every(p => BODY.test(p)) ? 'human' : 'own';
  return (free.find(x => x.kind === want) || free[0] || list[0])?.id || '';
}

export function mountAnew(ctx) {
  const { env, el, press, section, bench: B, fps, partTitle } = ctx;
  const A = { says: '', only: false, silent: false, engine: '', open: false, edit: { id: '', says: '', silent: false } };
  const orders = mountOrders(ctx, { operation: PIECE, kind: KIND, seen: 'bb-bench:pieces', what: job => `Кусок ${job.params.prompt ? `«${job.params.prompt}» ` : ''}готов`,
    made: ({ params: { engine, parts, seed } }) => ({ engine, seed, parts: parts ? parts.split(',') : [] }),
    laid(strips, at) {
      B.item = strips[0].id; B.range = null; B.keys = new Set();
      ctx.changed();
      if (!B.playing) ctx.seek(Math.max(0, at.at - 0.4));  // from the frames before it: the joint is what is looked at first
    } }), { mine, working, leave } = orders;
  /** The engines with what the status of the studio says of a piece: `words` — it is told what to do, `whole` — it moves the whole body. */
  const engines = () => {
    const told = new Map((env.status()?.pieces || []).map(p => [p.id, p]));
    return env.engines(PIECE).map(x => ({ words: told.get(x.id)?.words, whole: Boolean(told.get(x.id)?.whole), ...x, title: x.title.replace(/ \(.*\)$/, '') }));
  };
  const frames = (a, b) => `${Math.round(a * fps())}–${Math.round(b * fps())}`;
  const make = ({ from, to, says, parts, engine, instead = '' }) => orders.order({ engine, prompt: says, from_s: from, to_s: to, parts: parts.join(','), seed: 1 + Math.floor(Math.random() * 2e9), auto_translate: true }, { instead });

  // ---- what is shown -----------------------------------------------------------------------------------------------
  /** Pieces of this clip that are being made, that did not come out, and those that came while it was closed. */
  function news() {
    return mine().map(job => {
      const p = job.params || {}, words = el('p', {}, p.prompt ? `«${p.prompt}»` : 'Без слов: от позы до отрезка к позе после него'), where = frames(p.from_s, p.to_s), go = job.progress || {}, light = engines().some(x => x.id === p.engine && joins(x));
      if (working(job)) return section(`Делаю кусок: кадры ${where}`, words, el('progress', { max: '1', value: go.fraction || null }), el('p', { class: 'bn-muted' }, go.text || (job.status !== 'queued' ? 'Идёт' : light ? 'В очереди' : 'В очереди за видеокартой')),
        env.jobs.waitsForRoom(job) ? press('Не ждать', () => orders.hurry(job), { hint: 'Запустить, хотя компьютер занят' }) : null,
        press('Остановить', () => orders.stop(job)));
      if (job.status === 'cancelled') { orders.drop(job); return null; }
      if (job.status !== 'preview' || job.trouble) return section(`Кусок не вышел: кадры ${where}`, words, el('p', { class: 'bn-warn' }, job.trouble || job.error || 'Задание прервалось.'),
        el('div', { class: 'bn-acts' }, press('Ещё раз', () => { leave(job); make({ from: p.from_s, to: p.to_s, says: p.prompt, parts: p.parts ? p.parts.split(',') : [], engine: p.engine, instead: job.instead }); }, { cls: 'is-main', disabled: orders.state.starting }), press('Убрать', () => leave(job))));
      return section(`Готов кусок: кадры ${where}`, words, el('div', { class: 'bn-acts' }, press('Положить на место', () => orders.put(job), { cls: 'is-main' }), press('Не нужен', () => leave(job))));
    });
  }

  /** The words and the button. `piece`: a strip of the piece that is made once more; without it — a new stretch. */
  function form({ from, to, piece = null }) {
    const all = engines(), kind = ctx.kindOf();
    if (!all.length) return el('p', { class: 'bn-muted' }, 'Сделать отрезок заново нечем: движок не подключён.');
    if (piece && A.edit.id !== piece.piece) A.edit = { id: piece.piece, says: piece.says || '', silent: Boolean(all.find(x => x.id === piece.made?.engine && joins(x))) };
    const says = piece ? A.edit : A, ways = [false, true].filter(v => all.some(x => joins(x) === v && (!v || x.kind !== 'human' || humanBody(B.perf, kind)))), silent = ways.includes(says.silent) ? says.silent : ways[0], list = all.filter(x => joins(x) === silent);
    const was = piece?.made, whole = list.every(x => x.whole), part = !piece && !whole && B.part && !FACE.test(B.part) ? B.part : '', parts = whole ? [] : piece ? was?.parts || [] : A.only && part ? [part] : [];
    const best = bestEngine(list, B.perf, kind, parts), chosen = list.find(x => x.id === (A.engine || was?.engine) && !x.off), now = chosen && (chosen.kind !== 'human' || parts.every(p => BODY.test(p))) ? chosen : list.find(x => x.id === best);
    const [least, most] = now.seconds || [0, Infinity], long = to - from, wrong = now.off || (long < least - 1e-6 ? `Отрезок короткий: нужно от ${comma(least)} с.` : long > most + 1e-6 ? `Отрезок длинный: этот движок делает до ${comma(most)} с.` : '');
    const busy = orders.busy(), own = piece ? 0 : B.doc.layers.filter(l => l.on).reduce((n, l) => n + layerKeys(l).filter(k => k.t > from && k.t < to).length, 0);
    const send = ev => { ev.preventDefault(); if (!busy && !wrong) make({ from, to, says: silent ? '' : says.says.trim(), parts, engine: now.id, instead: piece?.piece || '' }); };
    return el('form', { class: 'bn-form bn-anew', on: { submit: send } },
      ways.length > 1 ? el('div', { class: 'bn-seg', role: 'group', 'aria-label': 'Как сделать кусок' }, [[false, 'По словам'], [true, 'Соединить без слов']].map(([v, t]) => el('button', { type: 'button', 'aria-pressed': String(silent === v), on: { click: () => { says.silent = v; ctx.repaint(); } } }, t))) : null,
      silent ? el('p', { class: 'bn-muted' }, 'Тело само перейдёт от позы до отрезка к позе после него. Для стыка двух движений и для плохого места, где слова не нужны. Кадры до и после не изменятся.') : el('label', { class: 'bn-stack' }, 'Что здесь происходит', el('textarea', { rows: 3, required: true, minlength: 3, maxlength: 600, 'data-focus': 'piece-says', value: says.says, placeholder: now.kind === 'own' ? 'Поднимает передние лапы и потягивается' : 'Останавливается и машет правой рукой', on: { input: ev => { says.says = ev.target.value; } } }),
        el('small', { class: 'bn-muted' }, 'Одно действие, с началом и концом. Кадры до и после не изменятся: к концу отрезка тело вернётся туда, откуда движение идёт дальше.')),
      part ? el('div', { class: 'bn-seg', role: 'group', 'aria-label': 'Что сделать заново' }, [[false, 'Всё тело'], [true, `Только: ${partTitle(part).toLowerCase()}`]].map(([v, t]) => el('button', { type: 'button', 'aria-pressed': String(A.only === v), on: { click: () => { A.only = v; ctx.repaint(); } } }, t))) : null,
      list.length > 1 ? el('details', { class: 'bn-more', open: A.open || null, on: { toggle: ev => { A.open = ev.target.open; } } }, el('summary', {}, `Чем делать: ${now.title}`),
        tiles(el, 'Чем сделать кусок', list.map(x => (x.kind === 'human' && !parts.every(p => BODY.test(p)) ? { ...x, off: 'Двигает только человеческое тело: этой части в нём нет.' } : x)), now.id, id => { A.engine = id; ctx.repaint(); })) : null,
      own ? el('p', { class: 'bn-muted' }, 'На отрезке есть правки руками: они лягут и на новый кусок.') : null,
      wrong ? el('p', { class: 'bn-warn' }, wrong) : null,
      el('button', { type: 'submit', class: 'bn-btn is-main', disabled: busy || Boolean(wrong), title: silent && piece ? 'Пригодится, если движение вокруг куска с тех пор изменилось' : silent ? 'Несколько секунд, видеокарта не нужна' : 'Около минуты работы видеокарты' }, orders.state.starting ? 'Отправляю…' : piece ? (silent ? 'Соединить заново' : 'Сделать другой вариант') : silent ? 'Соединить' : 'Догенерировать кусок'));
  }

  /** The pieces that lie on this movement: a line of time folded to one row has no place to press on them. */
  function laid() {
    const all = B.doc.strips.filter((s, i, list) => s.piece && !s.cloth && list.findIndex(x => x.piece === s.piece) === i), now = B.doc.strips.find(s => s.id === B.item)?.piece;
    if (!all.length || (all.length === 1 && now)) return null;
    return section('Новые куски', ...all.sort((a, b) => a.at - b.at).map(s => el('div', { class: 'bn-mark is-piece' }, el('button', { type: 'button', 'aria-pressed': String(s.piece === now), on: { click: () => { B.item = s.id; B.range = null; B.keys = new Set(); ctx.seek(Math.max(0, s.at - 0.4)); ctx.repaint(true); } } },
      el('span', {}, s.says || 'Без слов'), el('small', {}, `кадры ${frames(s.at, s.at + s.len)}${s.on === false ? ', выключен' : ''}`)))));
  }

  /** A piece that lies on the movement: its words, another try, off and on, away. */
  function pieceBox(strip, { flip, remove }) {
    const { made } = strip, by = engines().find(x => x.id === made?.engine)?.title;
    return section(`Новый кусок: кадры ${frames(strip.at, strip.at + strip.len)}`,
      el('p', { class: 'bn-muted' }, [made?.parts?.length ? `Только: ${made.parts.map(p => partTitle(p).toLowerCase()).join(', ')}.` : 'Всё тело.', by ? `Сделал ${by}.` : '', 'Исходный клип не изменён.'].filter(Boolean).join(' ')),
      el('div', { class: 'bn-acts' }, press(strip.on === false ? 'Показать кусок' : 'Показать как было', flip, { hint: 'Сравнить новый кусок с тем, что было на этих кадрах' }), press('Удалить кусок', remove)),
      form({ from: strip.at, to: strip.at + strip.len, piece: strip }));
  }

  return { form, news, laid, pieceBox, sync: orders.sync, state: A,
    forget() { orders.forget(); Object.assign(A, { says: '', only: false, silent: false, engine: '', edit: { id: '', says: '', silent: false } }); } };
}
