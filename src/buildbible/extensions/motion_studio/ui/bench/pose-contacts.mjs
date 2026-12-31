import { transform, dist } from './pose-trace.mjs';

const world = [0, 0, 0, 0, 0, 0, 1];
function supportPose(row, support) {
  if (!support) return world;
  const all = row.sample?.supports;
  if (all && Object.hasOwn(all, support)) return all[support];
}
function contactPoint(row, name, support, offset) {
  const basis = supportPose(row, support), joint = row.after[name];
  if (!basis || !row.root || !Array.isArray(joint)) throw Error('Нет кости или опоры в кадре ' + row.id);
  return transform(basis, transform(row.root, transform(joint, offset)), true);
}

// Distances in metres, rotation and translation of the support removed. Positive Y is the support's local up.
export function contactRange(trace, {name, support = '', from, to, offset = [0, 0, 0]}) {
  const { rows } = trace;
  if (!Number.isInteger(from) || !Number.isInteger(to) || !rows[from] || !rows[to] || from >= to)
    throw Error('Конец должен быть позже начала.');
  if (!Array.isArray(offset) || offset.length !== 3 || !offset.every(x => Number.isFinite(x) && Math.abs(x) <= 2))
    throw Error('Задай три смещения от кости в пределах двух метров.');
  const anchor = contactPoint(rows[from], name, support, offset);
  const frames = [];
  let far = 0, lift = 0, slide = 0;
  for (let i = from; i <= to; i++) {
    const row = rows[i], basis = supportPose(row, support);
    if (i > from && row.id !== rows[i - 1].id + 1) throw Error('Пропуск перед кадром ' + row.id);
    const actual = contactPoint(row, name, support, offset), target = transform(basis, anchor);
    const delta = dist(anchor, actual), normal = actual[1] - anchor[1];
    const tangent = Math.hypot(actual[0] - anchor[0], actual[2] - anchor[2]);
    frames.push({frame: row.id, time: row.time, target, actual: transform(basis, actual), delta, normal, tangent});
    if (delta > frames[far].delta) far = i - from;
    if (Math.abs(normal) > Math.abs(frames[lift].normal)) lift = i - from;
    if (tangent > frames[slide].tangent) slide = i - from;
  }
  return {bone: name, support, from: rows[from].id, to: rows[to].id, anchor, offset, frames, far, lift, slide};
}

export function contactFile(trace, contacts) {
  if (!contacts.length) throw Error('Сначала отметь контакт.');
  return {schema: 'unity-contacts/1', actor: trace.actor, fps: trace.fps, units: 'metres',
    frameCount: trace.rows.length, axes: 'Unity Y-up', contacts};
}

export function mountContacts({el, press, hint, trace, seek}) {
  let index = 0, bone = '', first = null, last = null, result;
  const contacts = [], choices = new Set();
  for (const r of trace.rows) for (const s of Object.keys(r.sample?.supports || {})) choices.add(s);
  const select = el('select', {'aria-label': 'Опора контакта', on: {change: check}},
    el('option', {value: ''}, 'Пол · мир'), [...choices].sort().map(k => el('option', {value: k}, k)));
  const offsets = ['X','Y','Z'].map(axis => el('input', {type: 'number', 'aria-label': 'Смещение ' + axis,
    min: -2000, max: 2000, step: 1, value: '0', on: {input: check}}));
  const status = hint(), marks = hint(), cursor = hint(), values = el('div', {}), saved = el('div', {});
  function check() {
    result = null;
    values.replaceChildren();
    marks.textContent = bone + ' · ' + (trace.rows[first]?.id ?? '…') + ' → ' + (trace.rows[last]?.id ?? '…');
    if (first === null || last === null) { status.textContent = 'Отметь начало и конец на шкале записи.'; return; }
    try {
      result = contactRange(trace, { name: bone, support: select.value, from: first, to: last, offset: offsets.map(a => a.valueAsNumber / 1000) });
      const {frames, far, lift, slide} = result;
      status.textContent = 'Отклонение от точки в первом кадре';
      for (const [k, label, key] of [[far, 'Всего', 'delta'], [slide, 'По XZ', 'tangent'], [lift, 'По Y', 'normal']])
        values.append(press(label + ' ' + (frames[k][key] * 1000).toFixed(1) + ' мм · ' + frames[k].frame,
          () => seek(first + k)));
      values.append(press('Сохранить контакт', add));
    } catch (e) { status.textContent = e.message; }
  }
  function add() {
    if (!result) return;
    if (contacts.some(c => c.bone === result.bone && c.from <= result.to && c.to >= result.from)) {
      status.textContent = 'Эта кость уже занята на части отрезка. Удали прежнюю отметку или смени границы.'; return;
    }
    contacts.push(result); list();
  }
  function list() {
    saved.replaceChildren();
    for (const c of contacts) {
      saved.append(hint(c.bone + ' · ' + (c.support || 'мир') + ' · ' + c.from + '–' + c.to),
        press('Удалить отметку', () => { contacts.splice(contacts.indexOf(c), 1); list(); }));
    }
    if (contacts.length) saved.append(press('Скачать контакты для Unity', () => {
      const file = new Blob([JSON.stringify(contactFile(trace, contacts))], {type:'application/json'});
      const url = URL.createObjectURL(file);
      const a = el('a', {download: 'contacts.json', href: url}); a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }));
  }
  const panel = el('details', {class:'bn-more'}, el('summary', {}, 'Контакты и опоры'),
    hint('Выбери кость и опору. Оси XZ и Y относятся к опоре. Сдвиг вдоль двери может быть частью жеста.'), select,
    hint('От кости до точки касания, мм по её X, Y, Z'), el('div', {class:'bn-trace-xyz'}, offsets),
    el('div', {class:'bn-acts'}, press('Начало здесь', () => { first = index; check(); }),
      press('Конец здесь', () => { last = index; check(); })), marks, cursor, status, values, saved);
  panel.hidden = !trace.rows.some(r => r.root);
  function render(i, name) {
    index = i; cursor.textContent = 'Кадр ' + trace.rows[i].id;
    if (bone !== name) { bone = name; first = last = null; offsets.forEach(a => a.value = 0); check(); }
  }
  return {panel, render};
}
