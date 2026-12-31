// Edit only measured Unity morphs. The download is a sparse patch in the recorded rig's names.
function measured(row) {
  const values = row?.sample?.blendshapes;
  if (!values || typeof values !== 'object' || Array.isArray(values)) return new Map();
  return new Map(Object.entries(values).filter(([name, weight]) => name && Number.isFinite(weight)));
}

export function mountFace({ el, press, hint, trace }) {
  const frames = trace.rows.map(measured);
  const started = frames.some(values => values.size > 0);
  const overrides = new Map();
  let active = -1;
  let channel = '';

  const select = el('select', {
    'aria-label': 'Канал лица',
    on: { change: event => { channel = event.target.value; showWeight(); } },
  });
  const slider = el('input', {
    type: 'range', 'aria-label': 'Вес канала лица, проценты', step: 'any',
    on: { input: event => changeWeight(event.target.valueAsNumber) },
  });
  const weight = el('input', {
    type: 'number', 'aria-label': 'Точный вес канала лица, проценты', step: 'any',
    on: { change: event => { changeWeight(event.target.valueAsNumber); showWeight(); } },
  });
  const recorded = hint('');
  const restore = press('Вернуть вес из записи', () => changeWeight(frames[active]?.get(channel)));
  const save = press('Скачать правки лица', download);
  const status = hint('');
  const controls = el('div', {}, select, slider,
    el('label', {}, 'Вес, % ', weight), recorded,
    el('div', { class: 'bn-acts' }, restore));
  const panel = el('section', { class: 'bn-box bn-trace-face' }, el('h3', {}, 'Лицо из записи Unity'),
    status, controls, el('div', { class: 'bn-acts' }, save));

  function changeWeight(value) {
    const original = frames[active]?.get(channel);
    if (!Number.isFinite(original) || !Number.isFinite(value)) return;
    if (value === original) {
      const byChannel = overrides.get(active);
      byChannel?.delete(channel);
      if (!byChannel?.size) overrides.delete(active);
    } else {
      if (!overrides.has(active)) overrides.set(active, new Map());
      overrides.get(active).set(channel, value);
    }
    showWeight();
  }

  function showWeight() {
    const original = frames[active]?.get(channel);
    const changed = overrides.get(active)?.get(channel);
    const current = changed ?? original;
    if (Number.isFinite(current)) {
      slider.min = Math.min(0, original, current);
      slider.max = Math.max(100, original, current);
      slider.value = current;
      weight.value = current;
      recorded.textContent = 'Записано: ' + original.toLocaleString('ru', { maximumFractionDigits: 3 }) + ' %';
    }
    restore.disabled = changed == null;
    save.disabled = overrides.size === 0;
  }

  function render(i) {
    if (active === i) return;
    active = i;
    const values = frames[i];
    controls.hidden = !values?.size;
    status.textContent = !started ? 'В записи нет весов лица.' : !values?.size ? 'В этом кадре нет замера лица.' : '';
    status.hidden = !status.textContent;
    if (values?.size) {
      if (!values.has(channel)) channel = values.keys().next().value;
      select.replaceChildren(...Array.from(values.keys(), name => el('option', { value: name }, name)));
      select.value = channel;
    }
    showWeight();
  }

  function download() {
    if (!overrides.size) return;
    const touched = new Set();
    const key = (i, values) => ({
      frame: trace.rows[i].id, time: trace.rows[i].time, blendshapes: Object.fromEntries(values),
    });
    const edits = Array.from(overrides, ([i, values]) => {
      for (const name of values.keys()) touched.add(name);
      return key(i, values);
    }).sort((a, b) => a.frame - b.frame);
    const baseline = frames.map((recorded, i) => key(i,
      [...touched].filter(name => recorded.has(name)).map(name => [name, recorded.get(name)])));
    const patch = {
      schema: 'unity-face/1', source: 'recorded', mode: 'patch', units: 'percent',
      targetNames: 'unity-rig', actor: trace.actor || '', frames: edits, baseline,
    };
    const blob = new Blob([JSON.stringify(patch, null, 2) + '\n'], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = el('a', { href: url, download: 'unity-face-patch.json' });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  render(0);
  function applyTransition(name, start, samples, mode) {
    for (let j = 1; j < samples.length - 1; j++) {
      const i = start + j, original = frames[i]?.get(name);
      if (!Number.isFinite(original)) continue;
      const value = samples[j][mode];
      if (value === original) {
        overrides.get(i)?.delete(name);
        if (!overrides.get(i)?.size) overrides.delete(i);
      } else {
        if (!overrides.has(i)) overrides.set(i, new Map());
        overrides.get(i).set(name, value);
      }
    }
    selectChannel(name);
  }
  function selectChannel(name) {
    const position = active;
    active = -1; channel = name; render(position);
  }
  return { panel, render, applyTransition, selectChannel, channel: () => channel };
}
