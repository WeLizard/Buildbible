// States of a game set: what each of them is (a circle or once through), how one passes into another, and where they
// stand on the scheme. Pure rules without a screen, so node tests run the same code as the bench.

/** Living pauses of a figure that stands: played now and then out of «idle» by themselves. */
export const isPause = id => /^idle_/i.test(id || '');
const ONCE = /^(walk_start|walk_stop|sprint_start|sprint_stop|run_start|run_stop|turn_|pivot_|jump|land|attack|dodge|draw|sheath|interact|pickup|hit|victory|death)|_(start|stop|turn|land|hit)$/i;
const ROUND = /^(idle|walk|jog|run|sprint|crouch|sneak|crawl|swim|fly|fall|climb)([_-]|$)/i;
const GOING = ['walk', 'jog', 'run', 'sprint'], FAST = ['sprint', 'run', 'jog'];

/** Does the clip go round? What the owner said decides; a set made before he could say it is read by its names. */
export function goesRound(state) {
  if (typeof state?.loop === 'boolean') return state.loop;
  const id = state?.id || '';
  return !isPause(id) && !ONCE.test(id) && (Boolean(state?.autoLoop) || ROUND.test(id));
}

export const shortName = s => { const t = String(s?.title || s?.id || '').trim(), i = t.indexOf('('); return (i > 2 ? t.slice(0, i) : t).trim(); };

/** Where a movement made once leads when it is over. */
export function exitOf(id, ready, now = '') {
  const first = list => list.find(x => ready.has(x)) || '';
  if (/^walk_start$/i.test(id)) return first(['walk', 'idle']);
  if (/^(sprint|run)_start$/i.test(id)) return first([...FAST, 'walk', 'idle']);
  return first(['idle']) || (now !== id && ready.has(now) ? now : '');
}

/** From the state `now` to `to`: what is played first and what comes after it by itself. `chain` — through a start and
 *  a stop when the set has them. */
export function passage(states, to, now, ready, chain = true) {
  const by = new Map(states.map(s => [s.id, s])), name = id => shortName(by.get(id) || { id });
  const via = chain && now !== to && {
    walk: ['idle', ''].includes(now) && 'walk_start', idle: ['walk', 'walk_start'].includes(now) ? 'walk_stop' : [...FAST, 'sprint_start'].includes(now) && 'sprint_stop',
    ...Object.fromEntries(FAST.map(f => [f, ['idle', ''].includes(now) && 'sprint_start'])),
  }[to];
  const play = via && ready.has(via) ? via : to;
  const next = play !== to ? to : goesRound(by.get(to)) ? '' : exitOf(to, ready, now);
  return { play, next, says: [now && now !== play ? now : '', play, next].filter(Boolean).map(name).join(', потом ') };
}

/** The state the player's keys ask for: W goes, with Shift it hurries. */
export const goingOf = (ready, fast) => (fast ? [...FAST, 'walk'] : GOING).find(id => ready.has(id)) || '';
export function turningOf(states, ready, side) {
  const own = states.filter(s => ready.has(s.id) && new RegExp(`^turn_?(${side}|${side === 'l' ? 'left' : 'right'})`, 'i').test(s.id));
  return own[0]?.id || '';
}

/** The arrows of the scheme: [{ from, to, key }]. */
export function arrows(states) {
  const has = new Set(states.map(s => s.id)), out = new Map();
  const add = (from, to, key = '') => { if (from !== to && has.has(from) && has.has(to) && !out.has(`${from}>${to}`)) out.set(`${from}>${to}`, { from, to, key }); };
  const through = (from, middle, to, key) => { if (has.has(middle)) { add(from, middle, key); add(middle, to); } else add(from, to, key); };
  through('idle', 'walk_start', 'walk', 'W');
  through('walk', 'walk_stop', 'idle');
  const fast = FAST.find(id => has.has(id));
  if (fast) {
    through('idle', 'sprint_start', fast, 'Shift+W');
    through(fast, 'sprint_stop', 'idle');
    add('walk', fast, 'Shift'); add(fast, 'walk');
    if (fast !== 'jog') { add('walk', 'jog'); add('jog', fast); }
  }
  const known = new Set([...GOING, 'idle', 'walk_start', 'walk_stop', 'sprint_start', 'sprint_stop', 'run_start', 'run_stop']);
  for (const { id } of states) {
    if (known.has(id)) continue;
    add('idle', id, /^turn_?l/i.test(id) ? 'Q' : /^turn_?r/i.test(id) ? 'E' : '');
    if (!isPause(id)) add(id, 'idle');
  }
  return [...out.values()];
}

/** The set as an animator (the graph `graph.mjs` plays): the arrows of the scheme, each `fade` seconds long; what is made once goes on at
 *  its end, one gait goes over into another in the same step. `clipOf(state)` — { path, clip } of its file. */
export function graphOfSet(states, clipOf, fade = 0.2) {
  const list = arrows(states), first = (states.find(s => s.id === 'idle') || states[0])?.id;
  const to = s => list.filter(a => a.from === s.id).map(a => ({ to: a.to, seconds: fade, offset: 0, exit: goesRound(s) ? null : 'end', when: [], breaks: '', ordered: true, itself: true, ...(GOING.includes(s.id) && GOING.includes(a.to) ? { step: true } : {}) }));
  return { name: 'Набор', parameters: {}, notes: [], clips: Object.fromEntries(states.map(s => [s.id, { ...clipOf(s), loop: goesRound(s) }])),
    layers: [{ name: 'Набор', adds: false, weight: 1, mask: null, first, any: [], states: states.map(s => ({ id: s.id, name: shortName(s), motion: { clip: s.id }, speed: 1, offset: 0, defaults: true, to: to(s) })) }] };
}

/** The scheme from the left: what is made once out of the standing figure (one frame, one arrow), the figure that stands,
 *  its starts and stops, what it does going; living pauses lie in a frame under it.
 *  Returns { at: id -> box, frames: [{ id, x, y, w, h }], width, height }; a box in a frame names it in `frame`. */
export function place(states, { w = 124, h = 40, gapX = 40, gapY = 12, high = 4 } = {}) {
  const known = id => id === 'idle' || GOING.includes(id) || /^(walk|run|sprint)_(start|stop)$/i.test(id), at = new Map(), frames = [], pad = 8;
  const stands = states.filter(s => s.id === 'idle'), edges = states.filter(s => /_(start|stop)$/i.test(s.id) && known(s.id)), goes = GOING.map(id => states.find(s => s.id === id)).filter(Boolean);
  const pauses = states.filter(s => isPause(s.id)), once = states.filter(s => !known(s.id) && !isPause(s.id));
  const rows = Math.max(1, Math.min(high, Math.max(edges.length, goes.length, Math.min(2, once.length)))), step = h + gapY, tall = rows * step - gapY, top = once.length ? 6 + pad : 6;
  let x = 6;
  const grid = (list, x0, y0, n, frame) => list.forEach((s, i) => at.set(s.id, { state: s, frame, x: x0 + Math.floor(i / n) * (w + (frame ? gapY : gapX)), y: y0 + (i % n) * step, w, h }));
  const frame = (id, x0, y0, cols, n) => { const f = { id, x: x0, y: y0, w: cols * (w + gapY) - gapY + 2 * pad, h: n * step - gapY + 2 * pad }; frames.push(f); return f; };
  if (once.length) {
    const cols = Math.ceil(once.length / rows), n = Math.min(rows, once.length), f = frame('once', x, top - pad + (tall - (n * step - gapY)) / 2, cols, n);
    grid(once, f.x + pad, f.y + pad, rows, 'once');
    x = f.x + f.w + gapX;
  }
  const middle = x;
  for (const col of [stands, edges, goes]) {
    if (!col.length) continue;
    const n = Math.min(rows, col.length);
    grid(col, x, top + (tall - (n * step - gapY)) / 2, rows, '');
    x += Math.ceil(col.length / rows) * (w + gapX);
  }
  if (pauses.length) {
    const wide = Math.max(1, Math.floor((x - gapX - 6 - 2 * pad + gapY) / (w + gapY))), n = Math.ceil(pauses.length / wide), cols = Math.min(wide, pauses.length), y = top + tall + pad + gapX * 0.7;
    const f = frame('pauses', Math.max(6, Math.min(middle + w / 2 - (cols * (w + gapY) - gapY + 2 * pad) / 2, x - gapX - (cols * (w + gapY) - gapY + 2 * pad))), y, cols, n);
    pauses.forEach((s, i) => at.set(s.id, { state: s, frame: 'pauses', x: f.x + pad + (i % cols) * (w + gapY), y: f.y + pad + Math.floor(i / cols) * step, w, h }));
  }
  const all = [...at.values(), ...frames];
  return { at, frames, width: Math.max(6, ...all.map(b => b.x + b.w)) + 6, height: Math.max(6, ...all.map(b => b.y + b.h)) + 6 };
}

// What a state is called in the words of a movement: «Крадётся вдоль стены» stands for no state, «Бег трусцой» — for a jog.
const WORDS = [
  ['walk_start', /начина\S* (идти|шаг|ход)|первый шаг|walk.?start/i], ['walk_stop', /останавлива|остановк|тормоз|walk.?stop/i],
  ['jog', /трусц|\bjog/i], ['sprint', /спринт|мчит|со всех ног|\bsprint/i], ['run', /(?<![а-яё])(бег|бежит|бежать|бежа|убега|пробег)|\brun/i],
  ['walk', /(?<![а-яё])(шаг|шага|ходьб|идёт|идет|ходит|поход)|\bwalk/i], ['jump', /прыг|прыж|скач|\bjump/i], ['idle', /(?<![а-яё])(поко|стоит|стоя|ожидан|дыш)|\bidle|\bstand/i],
  ['turn_l', /повор\S* (на)?лево|turn.?l/i], ['turn_r', /повор\S* (на)?право|turn.?r/i], ['dodge', /уклон|перекат|\bdodge|\broll/i], ['attack', /удар|атак|бьёт|бьет|\battack|\bpunch/i], ['victory', /побед|ликует|\bvictory/i], ['hit', /получает удар|отшат|\bhit/i],
];
/** Which of the movements suits a state by its name: [{ movement, n }] from the best; an empty list when none does. */
export function suited(state, movements) {
  const id = state.id.toLowerCase(), word = WORDS.find(([k]) => id === k || (id.startsWith(k) && !['walk', 'run'].includes(k)))?.[1];
  return movements.map(m => {
    const says = `${m.code} ${m.title}`, first = WORDS.find(([, re]) => re.test(says))?.[1];
    return { movement: m, n: m.code.toLowerCase() === id ? 3 : word && first === word ? 2 + (m.liked ? 0.5 : 0) : 0 };
  }).filter(x => x.n).sort((a, b) => b.n - a.n);
}
