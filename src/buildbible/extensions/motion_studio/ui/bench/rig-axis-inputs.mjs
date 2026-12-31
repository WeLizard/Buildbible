const rangeKeys = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown', 'Home', 'End']);
export function formatAxisValue(value) {
  const compact = String(Number(value.toPrecision(6)));
  return compact.length <= 10 ? compact : value.toExponential(3);
}

export function rigAxisInputs({ el, setChildren, beforeEdit, onEnd }) {
  const node = el('div', { class: 'rb-axis-inputs', hidden: true });
  const warning = el('p', { class: 'rb-warn', role: 'status', hidden: true });
  let config, gesture, rows = [];

  function finish() {
    if (!gesture) return;
    const { pose, edited, clean } = gesture;
    gesture = null;
    clean?.();
    pose.end();
    if (edited) onEnd();
  }
  function start(row, clean) {
    if (config?.disabled || gesture?.row === row) return;
    finish();
    beforeEdit();
    const { pose, values } = config;
    pose.begin();
    gesture = { pose, row, values, clean };
  }
  function apply(row, value) {
    if (!config || config.disabled || !Number.isFinite(value)) return;
    warning.hidden = true;
    if (!gesture) beforeEdit();
    const values = [...(gesture?.values ?? config.values)];
    if (value === values[row.index] && !gesture?.edited) return;
    values[row.index] = value;
    if (gesture) gesture.edited = true;
    config.write(values, Boolean(gesture));
  }
  function update() {
    if (!config) return;
    for (const [i, row] of rows.entries()) {
      const { range, number } = row, value = config.values[i];
      if (gesture?.row !== row) {
        const [min, max, step] = config.scale[i];
        // An unreachable target is still a valid number. Keep the slider's
        // physical scale so one distant target cannot destroy its precision.
        range.min = min;
        range.max = max;
        if (['fk', 'rotation', 'morph'].includes(config.mode)) {
          number.min = min;
          number.max = max;
        }
        range.step = step;
        range.value = value;
      }
      const span = +range.max - +range.min;
      const fraction = span > 0 ? (range.valueAsNumber - +range.min) / span : 0;
      range.style.setProperty('--rb-fill', fraction * 100 + '%');
      number.value = node.ownerDocument.activeElement === number ? String(value) : formatAxisValue(value);
      number.title = String(value);
      range.disabled = number.disabled = config.disabled;
    }
  }
  function axis([key, name, rangeLabel, numberLabel], index) {
    const row = { index };
    const range = el('input', { type: 'range', 'aria-label': rangeLabel, on: {
      pointerdown: event => {
        if (event.button || gesture?.row === row || config?.disabled) return;
        const active = node.ownerDocument.activeElement;
        if (node.contains(active) && active.type === 'number') active.blur();
        const win = node.ownerDocument.defaultView;
        const stop = end => { if (end.pointerId === event.pointerId) finish(); };
        win.addEventListener('pointerup', stop, true);
        win.addEventListener('pointercancel', stop, true);
        start(row, () => {
          win.removeEventListener('pointerup', stop, true);
          win.removeEventListener('pointercancel', stop, true);
        });
      },
      keydown: event => { if (rangeKeys.has(event.key)) start(row); },
      keyup: event => { if (rangeKeys.has(event.key) && gesture?.row === row) finish(); },
      blur: () => { if (gesture?.row === row) finish(); },
      input: () => apply(row, range.valueAsNumber),
    } });
    const number = el('input', { type: 'number', step: 'any', 'aria-label': numberLabel, on: {
      focus: () => { number.value = String(config.values[index]); },
      blur: () => { if (config && rows[index] === row) number.value = formatAxisValue(config.values[index]); },
      change: () => {
        if (!config || rows[index] !== row) return;
        if (number.validity.rangeUnderflow || number.validity.rangeOverflow) {
          warning.textContent = numberLabel + ' · допустимый ввод от ' + number.min + ' до ' + number.max;
          warning.hidden = false;
        } else apply(row, number.valueAsNumber);
        update();
      },
    } });
    return Object.assign(row, { range, number, element: el('div', { class: 'rb-axis', 'data-rig-axis': key },
      el('span', { 'aria-hidden': 'true' }, name), range, number) });
  }
  function sync(next) {
    const changed = config?.id !== next?.id || config?.pose !== next?.pose || config?.mode !== next?.mode;
    if (changed || next?.disabled) finish();
    config = next;
    node.hidden = !config;
    if (!config) {
      rows = [];
      setChildren(node);
      return;
    }
    if (changed) {
      warning.hidden = true;
      rows = config.axes.map(axis);
      setChildren(node, el('p', { class: 'rb-muted' }, config.label), rows.map(row => row.element), warning);
    }
    update();
  }
  return { node, sync, finish };
}
