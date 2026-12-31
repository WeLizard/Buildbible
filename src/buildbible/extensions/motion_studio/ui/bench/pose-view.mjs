// Read the actual frame beside the offline animator check. A local file never leaves this tab.
import { readTrace, boneStats, mostChanged, dist } from './pose-trace.mjs';

import { diagnostics } from './pose-compare.mjs';
import { localTools } from './pose-tools.mjs';
import { mountFace } from './pose-face.mjs';
import { mountContacts } from './pose-contacts.mjs';

const cap = 64 * 1024 * 1024;
const mm = n => n == null ? '—' : (n * 1000).toLocaleString('ru', { maximumFractionDigits: 1 }) + ' мм';
const seconds = n => n.toFixed(3).replace('.', ',') + ' с';
const message = e => e instanceof SyntaxError ? 'Файл не удалось прочитать. Проверь, что запись завершилась.' : e.message;

function draw(canvas, trace, frame, name, side, stats) {
  const g = canvas.getContext('2d'), { width: w, height: h } = canvas, floor = h - 78;
  const x = side ? 2 : 0;
  g.fillStyle = '#101b23'; g.fillRect(0, 0, w, h);
  const pts = [frame.after, frame.before].flatMap(a => a ? Object.values(a) : []);
  const bounds = axis => { const coords = pts.map(p => p[axis]); return [Math.min(...coords), Math.max(...coords)]; };
  const [l, r] = bounds(x), [b, t] = bounds(1);
  const scale = Math.min((w - 56) / Math.max(r - l, .05), (floor - 48) / Math.max(t - b, .05));
  const xy = p => [w / 2 + (p[x] - (l + r) / 2) * scale, floor / 2 - (p[1] - (t + b) / 2) * scale];
  function line(a, b) { g.beginPath(); g.moveTo(...a); g.lineTo(...b); g.stroke(); }
  g.strokeStyle = '#23303b'; g.lineWidth = 1;
  for (let i = 0; i < floor; i += 36) line([0, i], [w, i]);
  for (let i = 0; i < w; i += 36) line([i, 0], [i, floor]);
  function figure(bones, color) {
    if (!bones) return;
    g.strokeStyle = color; g.fillStyle = color; g.lineWidth = 4;
    for (const [k, p] of Object.entries(bones)) {
      const parent = trace.parents.get(k);
      if (parent && Array.isArray(bones[parent])) line(xy(p), xy(bones[parent]));
      g.beginPath(); g.arc(...xy(p), 4, 0, 2 * Math.PI); g.fill();
    }
    if (Array.isArray(bones[name])) { g.beginPath(); g.arc(...xy(bones[name]), 11, 0, 2 * Math.PI); g.stroke(); }
  }
  figure(frame.before, '#f2b559'); figure(frame.after, '#59d5c7');
  g.strokeStyle = '#a4b9c9'; g.lineWidth = 2;
  const series = stats.series, key = stats.correction >= 0 ? 'del' : 'change';
  const max = series.reduce((v, p) => Math.max(v, p?.[key] || 0), .001);
  const at = i => 6 + (w - 12) * i / Math.max(1, series.length - 1);
  let prev;
  series.forEach((v, i) => {
    const p = v?.[key] == null ? null : [at(i), h - 7 - v[key] * 60 / max];
    if (prev && p && trace.rows[i].id === trace.rows[i - 1].id + 1) line(prev, p);
    prev = p;
  });
  const here = at(trace.rows.indexOf(frame)); g.strokeStyle = '#f2b559';
  line([here, floor], [here, h]);
}

export function mountTrace({ env, el, press, section }) {
  let card, serial = 0, generation = 0, timer;
  function reset() { serial++; generation++; clearTimeout(timer); card = null; }
  function panel() {
    if (card) return card;
    const hint = (...args) => el('p', { class: 'bn-muted' }, ...args);
    const warning = el('p', { class: 'bn-warn', role: 'status', hidden: true });
    const output = el('div', {}), files = el('div', { class: 'bn-acts' });
    const say = s => { warning.hidden = !s; warning.textContent = s; };
    const getLog = async (label, read, projectPath = '') => {
      const ticket = ++serial;
      output.inert = true;
      say('Читаю запись…');
      try {
        const file = await read();
        if (ticket !== serial) return;
        if (!file || file.size > cap) throw Error('Выбери запись до 64 МБ. Длинный дубль можно разделить на части.');
        const contents = await file.text();
        if (ticket !== serial) return;
        const trace = readTrace(JSON.parse(contents));
        clearTimeout(timer);
        show(trace, label, projectPath); say('');
      } catch (e) { if (ticket === serial) say(message(e)); }
      finally { if (ticket === serial) output.inert = false; }
    };
    const input = el('input', { type: 'file', accept: '.json,application/json', 'aria-label': 'Файл поз Unity', hidden: true,
      on: { change: ev => { const f = ev.target.files[0]; ev.target.value = ''; if (f) getLog(f.name, () => f); } } });
    async function discover() {
      const ticket = ++generation, project = env.pid();
      files.replaceChildren(hint('Проверяю папку записей…'));
      try {
        const { logs } = await env.studio('pose_logs', { project });
        if (ticket !== generation || project !== env.pid()) return;
        files.replaceChildren();
        for (const f of logs) {
          const parts = f.path.split('/');
          const dated = parts.at(-2)?.match(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)$/);
          const caption = dated ? dated.slice(1,4).join('-') + ' ' + dated.slice(4).join(':') + ' · ' : '';
          files.append(press(caption + parts.at(-1), () => getLog(f.path, async () => {
            if (f.size > cap) throw Error('Эта запись больше 64 МБ.');
            const r = await fetch(env.fileUrl('product', f.path), { cache: 'no-store' });
            if (!r.ok) throw Error('Не удалось открыть запись (' + r.status + ').');
            if (Number(r.headers.get('content-length')) > cap) throw Error('Эта запись больше 64 МБ.');
            return r.blob();
          }, f.path), { hint: f.path }));
        }
        if (!logs.length) files.append(hint('Нет записей в docs/media/poses. Можно открыть файл с диска.'));
      } catch (e) { if (ticket === generation) files.replaceChildren(hint('Записи проекта недоступны. ' + message(e))); }
    }

    function show(trace, label, projectPath) {
      const { rows, names } = trace, peaks = mostChanged(trace);
      let i = peaks[0]?.i || 0, name = peaks[0]?.name || names.find(k => /foot|toe/i.test(k)) || names[0], side = false;
      let stats = boneStats(trace, name), playing = false;
      const title = el('strong', {}), details = el('div', { class: 'bn-trace-values' }), clips = hint(), extremes = el('div', { class: 'bn-acts' });
      const bone = el('select', { 'aria-label': 'Кость записи', on: { change: e => select(e.target.value, i) } },
        names.map(k => el('option', { value: k, selected: k === name }, k)));
      const bar = el('input', { type: 'range', min: 0, max: rows.length - 1, step: 1, 'aria-label': 'Кадр записи', on: { input: e => seek(+e.target.value) } });
      const plot = el('canvas', { width: 496, height: 440, 'aria-label': 'Скелет и график положения кости' });
      const caption = hint(), toggle = el('button', { type: 'button', class: 'bn-btn', on: () => { if (playing) stop(); else play(); } }, 'Смотреть');
      const face = mountFace({el, press, trace, hint});
      const compare = diagnostics({el, press, hint, env, trace, seek, select, projectPath, face});
      const contacts = mountContacts({el, press, trace, hint, seek});
      function stop() { clearTimeout(timer); playing = false; toggle.textContent = 'Смотреть'; }
      function play() {
        if (i === rows.length - 1) i = 0;
        playing = true; toggle.textContent = 'Пауза';
        const clock = performance.now(), start = rows[i].time;
        function advance() {
          if (!playing || !bar.isConnected) { stop(); return; }
          const end = start + (performance.now() - clock) / 1000;
          while (rows[i + 1] && rows[i + 1].time <= end) i++;
          render();
          if (!rows[i + 1]) stop(); else timer = setTimeout(advance, Math.min(50, Math.max(10, (rows[i + 1].time - end) * 1000)));
        }
        advance();
      }
      function seek(n) { stop(); i = Math.max(0, Math.min(rows.length - 1, n)); render(); }
      function select(k, n) {
        name = k; bone.value = k; stats = boneStats(trace, name);
        extremes.replaceChildren();
        for (const [key, title] of [['correction', 'Сдвиг'], ['turn', 'Поворот'], ['move', 'Смещение']]) {
          const index = stats[key];
          if (index >= 0) extremes.append(press(title + ' · ' + rows[index].id, () => seek(index), { hint: 'К наибольшему изменению' }));
        }
        caption.textContent = stats.correction >= 0 ? 'График поправки относительно корпуса' : stats.move >= 0 ? 'График смещения в мире между кадрами' : 'Без мировых координат. Доступна только итоговая поза относительно персонажа.';
        seek(n);
      }
      function render() {
        const row = rows[i], p = stats.series[i];
        front.setAttribute('aria-pressed', String(!side)); profile.setAttribute('aria-pressed', String(side));
        bar.value = i; title.textContent = 'Кадр ' + row.id + ' · ' + seconds(row.time);
        details.replaceChildren();
        const value = (k, v) => details.append(el('span', {}, k), el('strong', {}, v));
        if (p?.del != null) {
          value('Поправка', mm(p.del)); value('Поворот', p.deltaAngle.toFixed(1).replace('.', ',') + '°');
        }
        if (p?.pos) value('В мире за кадр', mm(p.change));
        if (!p) value('Кость', 'нет замера');
        if (row.root && row.beforeRoot) value('Сдвиг корня', mm(dist(row.root, row.beforeRoot)));
        clips.textContent = row.clips.map(c => (Number.isInteger(c.layer) ? 'Слой ' + c.layer + ' · ' : '') + c.name + ' ' + Math.round(c.weight * 100) + '%').join(' · ');
        contacts.render(i, name);
        face.render(i);
        compare.render(i, name);
        draw(plot, trace, row, name, side, stats);
      }
      const front = press('Спереди', () => { side = false; render(); }), profile = press('Сбоку', () => { side = true; render(); });
      const legend = el('div', { class: 'bn-trace-key' }, peaks.length || rows.some(r => r.before) ? el('span', {}, 'После Animator') : null, el('strong', {}, 'В игре'));
      output.replaceChildren(hint(trace.actor || label.split('/').pop(), ' · ', rows.length, ' кадров'),
        hint(projectPath ? 'Из проекта · ' + projectPath.split('/').slice(-2).join('/') : 'Локальный файл · ' + label), bone, legend, plot, title, bar,
        el('div', { class: 'bn-acts' }, press('−1', () => seek(i - 1)), toggle, press('+1', () => seek(i + 1)),
          front, profile),
        details, clips, caption, extremes, contacts.panel, face.panel, compare.panel, peaks.length ? el('details', { class: 'bn-more' }, el('summary', {}, 'Наибольшие поправки'),
          hint('Смещение само по себе не означает ошибку. Сверь с движением персонажа.'),
          peaks.map(p => press(p.name + ' · ' + mm(p.diff), () => select(p.name, p.i), { hint: 'Кадр ' + rows[p.i].id }))) : document.createTextNode(''));
      select(name, i);
    }
    card = section('Позы из Unity', hint('Сравни движение после Animator с итогом того же кадра в игре.'),
      el('div', { class: 'bn-acts' }, press('Записи проекта', discover), press('Открыть файл', () => input.click())), input, files, warning, output, localTools({env,el,press,hint}));
    card.classList?.add('bn-trace');
    return card;
  }
  return { panel, reset };
}
