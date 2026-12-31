import { iterations, markedFrame } from '/static/kit/iteration.mjs';
import { formatAxisValue } from './rig-axis-inputs.mjs';

const status = v => ({ like: 'Принято', rework: 'На доработке' }[v] || 'Ждёт проверки');
const file = key => key.slice(key.indexOf(':') + 1);
const title = r => `${file(r.item_key).split('/').pop()} · ${r.sha256.slice(0, 9)}`;
const dateFormat = new Intl.DateTimeFormat('ru', { dateStyle: 'short', timeStyle: 'short' });

export function rigReview({ env, press, gallery, panel, lock, take, replay, anchor, choose, report, candidates }) {
  const { el, setChildren } = env;
  let api, active, selected, pictures = [], generation = 0, pending = false;
  const list = el('div', { class: 'rb-history' });
  const reader = el('div', { class: 'rb-review' });
  const note = el('textarea', { rows: 3, maxlength: 2000, 'aria-label': 'Комментарий к позе', placeholder: 'Что исправить в этом месте?' });
  const badge = verdict => el('span', { class: 'rb-review-badge', 'data-verdict': verdict || 'pending' }, status(verdict));
  function time(value) {
    if (!value) return null;
    const date = new Date(value);
    if (!Number.isFinite(date.getTime())) return null;
    return el('time', { datetime: value }, dateFormat.format(date));
  }
  const box = el('section', { class: 'rb-block rb-review-series' },
    el('div', { class: 'rb-row' }, el('h3', {}, 'История проверок'), press('Обновить', () => refresh(), { icon: 'turn' })), list);
  panel.append(reader, box);
  const url = key => env.fileUrl(key.split(':', 1)[0], file(key));
  const caller = () => api ??= iterations(env.board, env.pid(), 'rig-bench');
  async function refresh(offset = 0) {
    const mine = generation;
    try {
      const { iterations: rows, truncated } = await caller().list(offset);
      if (mine !== generation) return;
      setChildren(list, rows.length ? rows.map(s => {
        const button = press(title(s), () => open(s.id), { hint: file(s.item_key), active: active?.id === s.id });
        const meta = el('small', { class: `rb-review-meta${s.verdict === 'like' ? ' rb-ok' : ''}` },
          badge(s.verdict), s.remarks ? ` · Пометки: ${s.remarks}` : null);
        button.append(meta);
        return button;
      })
        : el('p', {}, 'Заморозь позу, чтобы сохранить первый кадр.'));
      if (offset) list.append(press('К началу истории', () => refresh()));
      if (truncated) list.append(press('Более ранние', () => refresh(offset + rows.length)));
    } catch (e) { if (mine === generation) setChildren(list, el('p', { class: 'rb-warn' }, `История недоступна · ${e.message}`)); }
  }
  function clean() {
    pictures.forEach(pic => pic.dispose()); pictures = [];
    setChildren(gallery); setChildren(reader); gallery.hidden = true;
  }
  function savedValues({ zoneValues: values }) {
    if (!Array.isArray(values?.axes)) return null;
    const axes = values.axes.slice(0, 3).filter(a => Array.isArray(a) && Number.isFinite(a[1]));
    if (!axes.length) return null;
    return el('div', { class: 'rb-saved-axis' }, el('h3', {}, String(values.name || 'Параметры позы')),
      values.label ? el('p', { class: 'rb-muted' }, String(values.label)) : null,
      el('ul', { class: 'rb-review-values' }, axes.map(([axis, value], i) => {
        const [min, max] = Array.isArray(values.ranges?.[i]) ? values.ranges[i] : [];
        const scaled = Number.isFinite(min) && Number.isFinite(max) && max > min;
        const row = el('li', { title: `${axis} ${value}` },
          el('span', {}, axis), ' ', el('span', {}, formatAxisValue(value)));
        if (scaled) {
          const track = el('span', { class: 'rb-saved-track', 'aria-hidden': 'true' });
          track.style.setProperty('--rb-fill', Math.max(0, Math.min(1, (value - min) / (max - min))) * 100 + '%');
          row.classList.add('has-track');
          row.firstChild.after(track);
        }
        return row;
      })));
  }
  function leave(reset = false) {
    generation++; pending = false; active = selected = null; clean(); lock(false);
    note.value = '';
    if (reset) { api = null; setChildren(list); }
  }
  async function perform(task) {
    if (pending) return;
    const mine = generation;
    pending = true;
    try {
      const result = await task(() => mine === generation);
      if (mine !== generation || !result) return;
      active = result.iteration;
      note.value = ''; show(active.revisions.at(-1)); refresh();
    } catch (e) { if (mine === generation) report(e.message || String(e)); }
    finally { if (mine === generation) pending = false; }
  }
  function open(id) { return perform(() => caller().read(id)); }
  function freeze() {
    return perform(async current => {
      const data = await take();
      return current() && caller().freeze(data);
    });
  }
  function show(rev) {
    clean();
    selected = rev;
    const rows = active.revisions, index = rows.indexOf(rev), head = rev.id === active.head;
    const prior = rows.slice(0, index).reverse().find(r => r.picture_key);
    const canMark = head && !rev.verdict && !!rev.picture_key;
    const usable = rev.compatibility.status === 'compatible';
    const mismatch = rev.compatibility.status === 'incompatible';
    const capturePending = !rev.picture_key && !mismatch && head && !rev.verdict;
    const compare = index > 0;
    const zone = rev.snapshot.zoneValues?.name;
    const compatibility = !usable && (rev.compatibility.reason || 'Привязка ещё не проверена');
    const frameRow = el('div', { class: 'rb-review-frames' + (prior ? ' is-pair' : '') });
    const controls = el('div', { class: 'rb-row rb-review-tools', role: 'group', 'aria-label': 'Инструменты разметки' });
    lock(true); gallery.hidden = false;
    setChildren(gallery, el('header', { class: 'rb-review-bar' },
      el('div', { class: 'rb-row' },
        el('h2', {}, compare ? 'Сравнение ревизий' : 'Поза зафиксирована'),
        badge(rev.verdict)),
      compatibility ? null : el('div', { class: 'rb-review-meta' },
        compare ? 'Одна поза и ракурс' : 'Сохранённый ракурс', zone ? el('span', {}, zone) : null),
      canMark ? controls : null),
    compatibility ? el('p', { class: 'rb-review-warning', role: 'status' }, compatibility) : null, frameRow);
    let spot, edit;
    function frame(r, label, editable) {
      const version = `№ ${rows.indexOf(r) + 1}`;
      const pic = r.picture_key ? markedFrame({ el, src: url(r.picture_key), title: `${label} · ${version} · ${title(r)}`,
        caption: null, marks: r.remarks, editable, change: value => { spot = value; } }) : null;
      if (pic) pictures.push(pic);
      frameRow.append(el('section', { class: 'rb-review-frame', 'aria-label': `${label} · ${version}` },
        el('header', { class: 'rb-review-frame-head', title: r.item_key },
          el('div', { class: 'rb-row' }, el('h3', {}, `${label} · ${version}`), badge(r.verdict)),
          el('div', { class: 'rb-review-meta' }, el('span', {}, title(r)), time(r.created_at))),
        pic?.box || el('p', { class: 'rb-review-missing' }, mismatch ? 'Кадр отсутствует · другая привязка' :
          capturePending ? 'Восстанови позу, чтобы сравнить кадры.' : 'Нет кадра')));
      return pic;
    }
    if (prior) frame(prior, 'Было', false);
    const picture = frame(rev, prior ? 'Стало' : 'Кадр позы', canMark);
    function tool(mode) {
      picture.mode(mode);
      setChildren(controls, [['point', 'Точка', 'follow'], ['stroke', 'Штрих', 'edit'], ['arrow', 'Стрелка']].map(([key, text, icon]) => {
        const button = press(text, event => {
          tool(key);
          if (event.detail === 0) controls.querySelector('[aria-pressed=true]')?.focus();
        }, { active: key === mode, icon });
        if (key === 'arrow') button.prepend(el('span', { class: 'rb-review-arrow', 'aria-hidden': 'true' }, '↗'));
        return button;
      }), press('Убрать', () => {
          if (edit) note.value = '';
          edit = null; picture.edit(null);
        }, { hint: 'Убрать черновик пометки', icon: 'close' }));
    }
    if (canMark) tool('stroke');
    function record() {
      if (!spot || !note.value.trim()) throw Error('Отметь место на кадре и напиши, что нужно исправить.');
      const { camera, zone } = rev.snapshot;
      const extra = anchor(spot.shape === 'arrow' ? spot.line.at(-1) : spot.line[0], rev);
      return caller().mark(active, { id: edit?.id || '', text: note.value.trim(), where: 'model', part: (zone || '').slice(0, 40),
        spot: { on: 'figure', shape: spot.shape, line: spot.line, extra_lines: spot.extra_lines || [],
          eye: camera.position, look: camera.target, ...extra } }, picture.evidence(), edit?.drawing_revision);
    }
    const decide = verdict => perform(async current => {
      if (verdict === 'like' && (!usable || !picture)) return;
      const comment = note.value.trim();
      if (spot) {
        const updated = await record();
        if (!current()) return;
        active = updated.iteration;
      }
      if (verdict === 'rework' && !comment && !rev.remarks.length && usable) throw Error('Опиши замечание или поставь пометку на кадре.');
      return caller().decide(active, verdict, comment || rev.compatibility.reason);
    });
    const restore = async current => {
      const data = await replay(rev, current);
      if (!current()) return;
      if (!picture && head && !rev.verdict) return caller().capture(active, data);
      leave();
    };
    const compareNew = f => perform(async current => {
      const updated = await caller().publish(active, f.key, f.sha);
      if (!current()) return;
      const next = updated.iteration.revisions.at(-1);
      if (next.compatibility.status === 'incompatible') return updated;
      try {
        const captured = await replay(next, current);
        if (current()) return await caller().capture(updated.iteration, captured);
      } catch (e) {
        if (current()) report(e.message || String(e));
      }
      return updated;
    });
    const history = el('div', { class: 'rb-review-revisions' }, [...rows].reverse().map((r, i) => {
      const number = rows.length - i;
      const button = press(`№ ${number}`, event => {
        if (pending || rev === r) return;
        const keyboard = event.detail === 0;
        note.value = ''; show(r);
        if (keyboard) reader.querySelector('.rb-review-revisions [aria-pressed=true]')?.focus();
      }, { active: rev === r, hint: title(r), cls: 'rb-review-revision' });
      button.append(el('span', { class: 'rb-review-meta' }, badge(r.verdict), time(r.created_at)),
        r.note || r.comment ? el('small', { class: 'rb-review-excerpt', title: r.note || r.comment }, r.note || r.comment) : '');
      return button;
    }));
    const previousRemarks = prior?.remarks.filter(m => !m.done) || [];
    const decision = head && !rev.verdict;
    const acceptBlock = !usable ? 'Для приёмки нужна совместимая привязка.' : !picture ? 'Сначала сохрани кадр кандидата.' : '';
    setChildren(reader,
      el('section', { class: 'rb-block rb-review-summary' },
        el('div', { class: 'rb-row' }, el('h2', {}, `Версия ${index + 1}`), badge(rev.verdict), press('К стенду', () => leave(), { icon: 'prev' })),
        active.task_id ? el('p', { class: 'rb-muted' }, 'Задача · ' + active.task_id) : null),
      rows.length > 1 ? el('section', { class: 'rb-block' }, el('h3', {}, 'История итераций'), history) : null,
      el('section', { class: 'rb-block' },
        el('div', { class: 'rb-row' }, el('h3', {}, 'Инспектор позы'), el('span', { class: 'rb-review-lock' }, 'Только чтение')),
        savedValues(rev.snapshot),
        prior && rev.snapshot.rig.calibration ? el('p', { class: 'rb-warn' }, 'При сверке используются параметры вспомогательных костей исходного рига.') : null,
        compatibility ? el('p', { class: 'rb-warn' }, compatibility) : null,
        !mismatch && (picture || capturePending) ? press(picture ? 'Открыть позу в 3D' : 'Восстановить и сравнить',
          () => perform(restore), { cls: picture ? '' : 'is-main', icon: 'camera' }) : null),
      previousRemarks.length || rev.remarks.length || canMark ? el('section', { class: 'rb-block rb-review-notes' },
        el('h3', {}, 'Пометки'),
        previousRemarks.length ? el('div', { class: 'rb-mark' },
          el('h4', {}, 'Замечания к № ' + (rows.indexOf(prior) + 1)),
          previousRemarks.map(m => el('p', {}, m.text))) : null,
        rev.remarks.map(mark => el('div', { class: 'rb-mark', 'data-done': String(Boolean(mark.done)) },
          el('p', {}, (mark.done ? 'Снято · ' : '') + mark.text),
          canMark ? el('div', { class: 'rb-row' },
            !mark.done ? press('Править', () => { edit = mark; note.value = mark.text; picture.edit(mark); note.focus(); }) : null,
            press(mark.done ? 'Открыть снова' : 'Снять замечание', () => perform(() => caller().close(active, mark, !mark.done)))) : null)),
        canMark ? [note, press('Сохранить пометку', () => perform(record), { icon: 'save' })] : null) : null,
      decision || rev.comment || (head && rev.verdict === 'rework') ? el('section', { class: 'rb-block rb-review-decision' },
        el('h3', {}, `Решение по № ${index + 1}`),
        rev.comment ? el('p', {}, rev.comment) : null,
        decision ? el('div', { class: 'rb-review-verdicts' },
          press('Вернуть на доработку', () => decide('rework'), { cls: 'rb-review-return', icon: 'rework' }),
          press('Принять', () => decide('like'), { disabled: Boolean(acceptBlock), hint: acceptBlock, cls: 'rb-review-accept', icon: 'check' }),
          acceptBlock ? el('p', { class: 'rb-muted' }, acceptBlock) : null) : null,
        head && rev.verdict === 'rework' ? [
          candidates(active).map(f => press('Сравнить в позе · ' + f.title, () => compareNew(f), { cls: 'is-main' })),
          choose(key => perform(() => caller().publish(active, key)))] : null) : null);
    panel.scrollTop = 0;
  }
  return { freeze, refresh, leave, get frozen() { return !!selected; }, get busy() { return pending; } };
}
