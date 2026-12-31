// The same frame coordinates, stroke reduction and evidence as the review board and motion clips.
import { closed, inside, linesOf, pathOf, pictureRect, shotOf, strokeOf, TONES } from '../spots.js';

export function iterations(board, project, tool) {
  const call = (action, data) => board(action, { project_id: project, ...data });
  const update = (action, series, data) => call(action, { iteration_id: series.id, expected_head: series.head, ...data });
  return {
    list: (offset = 0) => call('iteration_history', { tool_id: tool, offset }),
    read: iteration_id => call('iteration_history', { iteration_id }),
    freeze: data => call('freeze_iteration', { tool_id: tool, ...data }),
    capture: (s, data) => update('refreeze_iteration', s, data),
    publish: (s, item_key, expected_sha256) => update('publish_candidate', s, { item_key, ...(expected_sha256 ? { expected_sha256 } : {}) }),
    mark: (s, remark, picture, revision) => update('mark_iteration', s, { remark, picture, expected_remark_revision: revision }),
    close: (s, mark, closed) => update('mark_iteration', s, {
      remark_id: mark.id, expected_remark_revision: mark.drawing_revision, closed,
    }),
    decide: (s, verdict, comment) => update('verdict_iteration', s, { verdict, comment }),
  };
}

export function markedFrame({ el, src, title, caption = title, marks = [], editable = false, change = () => {} }) {
  const image = el('img', { src, alt: title, draggable: 'false' });
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const box = el('figure', { class: 'it-frame' }, image, svg, caption ? el('figcaption', {}, caption) : null);
  let drawing = null, active = null, mode = 'stroke', hide = '';
  function draw() {
    const rect = pictureRect(image), outer = box.getBoundingClientRect();
    const plot = ([x, y]) => [x * rect.width + rect.left - outer.left, y * rect.height + rect.top - outer.top];
    svg.replaceChildren();
    function stroke(points, colour) {
      const path = document.createElementNS(svg.namespaceURI, 'path');
      path.setAttribute('d', pathOf(points, closed(points)));
      path.setAttribute('stroke', colour);
      svg.append(path);
    }
    function show(spot, colour) {
      if (!spot?.line?.length) return;
      for (const line of linesOf(spot)) stroke(line.map(plot), colour);
    }
    for (const mark of marks) if (!hide || mark.id !== hide) show(mark.spot, mark.done ? '#86949d' : TONES[mark.what] || TONES.fix);
    show(active, TONES.fix);
  }
  function update(event) {
    const rect = pictureRect(image);
    drawing.push([event.clientX, event.clientY]);
    const line = strokeOf(mode === 'point' ? drawing.slice(0, 1) : mode === 'arrow' ? [drawing[0], drawing.at(-1)] : drawing, rect);
    active = { shape: line.length === 1 ? 'point' : mode, line };
    if (mode === 'arrow' && line.length > 1) {
      // Keep the head as an extra stroke so older readers and JPEG close-ups see it too.
      const [a, b] = line, angle = Math.atan2((a[1] - b[1]) * rect.height, (a[0] - b[0]) * rect.width);
      const wing = delta => [b[0] + Math.cos(angle + delta) * 14 / rect.width,
        b[1] + Math.sin(angle + delta) * 14 / rect.height].map(n => Math.max(0, Math.min(1, n)));
      active.extra_lines = [[wing(-0.5), b, wing(0.5)]];
    }
    draw();
  }
  if (editable) {
    svg.style.touchAction = 'none';
    svg.style.cursor = 'crosshair';
    svg.onpointerdown = e => {
      if (e.button || drawing || !image.naturalWidth || !inside(pictureRect(image), e.clientX, e.clientY)) return;
      svg.setPointerCapture(e.pointerId);
      drawing = []; update(e);
    };
    svg.onpointermove = e => { if (drawing && svg.hasPointerCapture(e.pointerId)) update(e); };
    svg.onpointerup = e => {
      if (!drawing || !svg.hasPointerCapture(e.pointerId)) return;
      update(e); drawing = null; change(active);
    };
    svg.onpointercancel = () => { drawing = active = null; draw(); change(null); };
  }
  const obs = new ResizeObserver(draw);
  obs.observe(box);
  image.onload = draw;
  return { box, mode(value) { mode = value; }, edit(mark) { hide = mark?.id || ''; active = mark?.spot ?? null; draw(); change(active); },
    evidence() {
      if (!active || !image.naturalWidth) return undefined;
      return shotOf(image, { x: 0, y: 0, w: image.naturalWidth, h: image.naturalHeight }, active.line, TONES.fix, active.extra_lines);
    }, dispose() { obs.disconnect(); image.onload = null; },
  };
}
