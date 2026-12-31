// The points of a face over the model: a person takes a part of the face, runs round it with a pencil and the points lie down along his line,
// or he moves a point by hand. A card beside shows how a part is run round. What is set on one side is set on the other, if he wants it so.
import { button, el, icon, link, segmented, setChildren } from '/static/kit/kit.mjs';
import * as L from './face-lines.mjs';

const SVG = 'http://www.w3.org/2000/svg', REACH = { mouse: 22, pen: 24, touch: 34 }, KEEP = 60, SAMPLES = 72;
const svg = (tag, attrs = {}, ...kids) => { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) if (v !== null) n.setAttribute(k, v); n.append(...kids.flat().filter(Boolean)); return n; };
const part = id => L.PARTS.find(p => p.id === id), colour = id => part(L.partOf(id)).colour;
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const SEEN = L.PARTS.flatMap(p => p.lines.map(line => ({ ...line, part: p })));

/** ``said()`` — what the panels show has changed; ``changed({points, alone, mirror})`` — he has set the points so, ``null`` for what is as it was; ``alone`` — the ones the take was made by are let go;
 *  ``before(wide)`` — where the camera stands for the whole face. */
export function marksDesk({ scene, said, changed, before }) {
  const S = { on: false, report: null, part: '', tool: 'pencil', pairs: true, moved: {}, was: [], held: null, over: null, stroke: null, axis: null, size: 1, drawn: new Set(), seen: '', anew: false };
  const over = scene.view.over, lines = svg('svg', { 'aria-hidden': 'true' }), grips = el('div', {}), tag = el('span', { class: 'bd-mark-tag', hidden: true }), layer = el('div', { class: 'bd-marks', hidden: true }, lines, grips, tag);
  const middle = svg('path', { class: 'bd-mark-middle' }), drawn = [svg('path', { class: 'bd-mark-under' }), svg('path', { class: 'bd-mark-line' })], pairs = SEEN.map(line => [line, svg('path', { class: 'bd-mark-under' }), svg('path', { class: 'bd-mark-line', style: `--dot:${line.part.colour}` })]);
  lines.append(middle, ...pairs.flatMap(p => p.slice(1)), ...drawn);
  const words = el('p', { class: 'bd-mark-said', role: 'status', hidden: true }), tools = segmented('Чем поправлять', [['pencil', 'Карандаш', 'pencil', 'Обвести часть лица одним движением: точки лягут по линии'], ['dots', 'Точки', 'pin', 'Двигать точки по одной']], S.tool, id => take(id));
  const both = el.check({ on: { change: () => { S.pairs = both.checked; middle.style.display = S.pairs ? '' : 'none'; S.seen = ''; tell(); said(); } } }), bothBox = el.toggle({}, both, 'Симметрично');
  const undo = button('Отменить', { class: 'is-small', title: 'Вернуть точки, как были до последнего движения (Ctrl+Z)', on: () => back() }, 'undo'), bar = el('div', { class: 'bd-mark-bar', hidden: true }, words, el('div', { class: 'bd-mark-row' }, tools, bothBox, undo));
  over.append(layer, bar);
  let marks = new Map(), skin = null;

  // ---- the skin, the points on it ----
  /** The triangles of the face as it stands now, once: a ray through the model itself goes through every shape of the face, and is slow. */
  function peel() {
    const { lib } = scene.view.scene, v = new lib.THREE.Vector3(), all = S.report.points.map(p => L.flat(p.at, S.report.frame)), near = [0, 1, 2].map(k => { const list = all.map(p => p[k]), low = Math.min(...list), high = Math.max(...list), more = (k === 2 ? 1.5 : .8) * S.size; return [low - more, high + more]; });
    const out = [];
    for (const [mesh] of scene.figure.meshes) {
      const { position } = mesh.geometry.attributes, index = mesh.geometry.index, at = new Float64Array(position.count * 3), inside = new Uint8Array(position.count);
      mesh.updateWorldMatrix(true, false);
      for (let i = 0; i < position.count; i += 1) {
        mesh.getVertexPosition(i, v).applyMatrix4(mesh.matrixWorld);
        at.set([v.x, v.y, v.z], i * 3);
        inside[i] = L.flat([v.x, v.y, v.z], S.report.frame).every((q, k) => q > near[k][0] && q < near[k][1]) ? 1 : 0;
      }
      const count = index ? index.count : position.count, corner = i => (index ? index.getX(i) : i);
      for (let i = 0; i + 2 < count; i += 3) { const t = [corner(i), corner(i + 1), corner(i + 2)]; if (t.some(k => inside[k])) for (const k of t) out.push(at[k * 3], at[k * 3 + 1], at[k * 3 + 2]); }
    }
    return Float32Array.from(out);
  }
  const flat = p => L.flat(p, S.report.frame);
  /** A place of the flat face on the skin, as it is seen from the front. Past the edge of the head it is drawn in to the middle. */
  function onSkin([x, y], deep) {
    const { frame } = S.report, way = frame[2].map(v => -v);
    for (let k = 0; k <= 12; k += 1) {
      const [u, v] = S.axis.to([x, y]), at = S.axis.back([u * (1 - k * .02), v * (1 - k * .02)]), hit = L.hitOf(skin, L.solid([at[0], at[1], S.far], frame), way);
      if (hit) return hit;
    }
    return L.solid([x, y, deep], frame);
  }
  /** Where the look through a place of the window goes. */
  function ray([x, y]) {
    const { stage, lib } = scene.view.scene, cast = ray.own ||= new lib.THREE.Raycaster();
    cast.setFromCamera(new lib.THREE.Vector2(x / layer.clientWidth * 2 - 1, 1 - y / layer.clientHeight * 2), stage.camera);
    return [cast.ray.origin.toArray(), cast.ray.direction.toArray()];
  }
  const hit = at => { const [o, d] = ray(at); return L.hitOf(skin, o, d); };
  /** The same, and past the edge of the head — on a sheet that stands across the face at this depth. */
  function onSheet(at, deep) {
    const [o, d] = ray(at), got = L.hitOf(skin, o, d);
    if (got) return got;
    const way = flat(d)[2], t = Math.abs(way) > 1e-6 ? (deep - flat(o)[2]) / way : 0;
    return o.map((v, k) => v + d[k] * t);
  }

  /** Every point stands where the program has it, where he has put it, or where its neighbours have taken it. */
  function stand(exact = {}) {
    const own = Object.fromEntries(Object.entries(S.moved).filter(([id]) => marks.has(id)).map(([id, p]) => [id, flat(p)])), along = L.trail(S.base, own);
    for (const m of marks.values()) {
      const to = exact[m.id] || S.moved[m.id] || (along[m.id] ? onSkin(along[m.id], S.base[m.id][2]) : m.first);
      m.to = to; m.node.classList.toggle('is-moved', Boolean(S.moved[m.id]));
      if (S.held || calm()) m.at = [...to];
    }
    S.seen = '';
  }
  /** He has set these: {id: [x, y] on the flat face}; ``exact`` — the place on the skin, where it is known. */
  function put(points, exact = {}) {
    const next = {}, round = p => p.map(v => Math.round(v * 1e5) / 1e5);
    for (const [id, p] of Object.entries(points)) {
      const t = L.twin(id), own = S.pairs && t === id ? S.axis.onto(p) : p;
      next[id] = round(S.pairs && t === id || !exact[id] ? onSkin(own, S.base[id][2]) : exact[id]);
      if (S.pairs && t !== id && !points[t]) next[t] = round(onSkin(S.axis.other(p), S.base[t][2]));
    }
    S.moved = { ...S.moved, ...next };
    stand();
  }
  const tell = () => changed({ points: S.anew || Object.keys(S.moved).length ? { ...S.moved } : null, alone: S.anew, mirror: S.pairs === S.mirror ? null : S.pairs });
  const remember = () => { S.was.push({ moved: { ...S.moved }, drawn: new Set(S.drawn), anew: S.anew }); if (S.was.length > KEEP) S.was.shift(); };
  function back() {
    const was = S.was.pop();
    if (!was) return;
    Object.assign(S, was); say(''); stand(); settle();
  }
  const settle = () => { undo.disabled = !S.was.length; tell(); said(); };
  function say(text) { words.textContent = text; words.hidden = !text; }

  // ---- what is seen ----
  function lay() {
    const { report } = S;
    marks = new Map(report.points.map(p => {
      const one = { id: p.id, title: p.title, part: L.partOf(p.id), first: p.at, at: [...p.at], to: p.at, x: 0, y: 0, node: el.action({ class: 'bd-dot-grip', 'data-id': p.id, style: `--dot:${colour(p.id)}`, title: p.title, 'aria-label': `${p.title}: тяните мышью или двигайте стрелками` }) };
      one.node.addEventListener('keydown', ev => nudge(ev, one));
      one.node.addEventListener('focus', () => { if (one.node.matches(':focus-visible')) light(one); });
      one.node.addEventListener('blur', () => { if (S.over === one) light(null); });
      return [p.id, one];
    }));
    S.base = Object.fromEntries(report.points.map(p => [p.id, flat(p.at)]));
    S.far = Math.max(...Object.values(S.base).map(p => p[2])) + 4 * S.size;
    setChildren(grips, [...marks.values()].map(m => m.node));
    stand();
    for (const m of marks.values()) m.at = [...m.to];
    dress();
  }
  /** The part that is set is bright, the others are quiet; what is under the hand stands out, and its twin with it. */
  function dress() {
    const lit = S.held?.mark || S.over, pair = lit && S.pairs ? L.twin(lit.id) : '';
    layer.dataset.part = S.part; layer.classList.toggle('is-busy', Boolean(S.held)); layer.classList.toggle('is-drawn', S.tool === 'pencil' && Boolean(S.part));
    for (const m of marks.values()) {
      const on = !S.part || m.part === S.part;
      m.node.className = `bd-dot-grip${on ? ' is-on' : ''}${S.moved[m.id] ? ' is-moved' : ''}${m === lit ? S.held ? ' is-held' : ' is-lit' : m.id === pair ? ' is-twin' : ''}`;
      m.node.tabIndex = on ? 0 : -1;
    }
    for (const [line, ...own] of pairs) own.forEach(n => n.classList.toggle('is-on', !S.part || line.part.id === S.part));
    tag.hidden = !lit; tag.textContent = lit?.title || '';
    over.style.cursor = S.held ? 'grabbing' : S.over ? 'grab' : S.tool === 'pencil' && S.part ? 'crosshair' : '';
    S.seen = '';
  }
  const light = m => { if (S.over !== m) { S.over = m; dress(); } };
  /** Before every frame: the points run to their places and stand over the model. */
  function follow() {
    const { stage, lib } = scene.view.scene, w = layer.clientWidth, h = layer.clientHeight, v = follow.v ||= new lib.THREE.Vector3();
    let runs = false;
    for (const m of marks.values()) m.at = m.at.map((x, k) => { const gap = m.to[k] - x; if (Math.abs(gap) < S.size * .002) return m.to[k]; runs = true; return x + gap * .28; });
    stage.camera.updateMatrixWorld();
    const seen = `${w}/${h}/${stage.camera.matrixWorld.elements.map(x => x.toFixed(5))}`;
    if (!runs && seen === S.seen) return;
    S.seen = runs ? '' : seen;
    const eye = stage.camera.position.toArray(), mid = S.report.points.find(p => p.id === 'nose').at, [aside, , ahead] = flat(eye.map((x, k) => x - mid[k])), hides = Math.abs(aside) > .55 * Math.hypot(aside, ahead) ? Math.sign(aside) : 0;      // from the side the far half is behind the face
    const at = {};
    for (const m of marks.values()) {
      v.fromArray(m.at).project(stage.camera);
      Object.assign(m, { x: (v.x + 1) / 2 * w, y: (1 - v.y) / 2 * h, gone: hides * S.axis.to(flat(m.at))[0] < -.08 * S.size });
      at[m.id] = m.gone ? null : [m.x, m.y];
      m.node.hidden = m.gone;
      m.node.style.transform = `translate(${m.x}px, ${m.y}px)`;
    }
    for (const [line, ...own] of pairs) { const p = line.ids.map(id => at[id]).filter(Boolean), d = L.curve(p, line.closed && p.length === line.ids.length); own.forEach(n => n.setAttribute('d', d)); }
    middle.setAttribute('d', L.curve(['front', 'nose_top', 'nose', 'nose_low', 'mouth_mid', 'chin', 'neck'].map(id => at[id]).filter(Boolean)));
    const lit = S.held?.mark || S.over;
    if (lit) {      // the name stands over the point; at the upper edge — beside it, to the middle, or the finger lies on it
      const off = S.held?.touch ? 54 : 28, high = lit.y < off + 40, left = lit.x > w / 2;
      tag.style.transform = high ? `translate(${lit.x + (left ? -off : off)}px, ${Math.max(20, lit.y)}px) translate(${left ? -100 : 0}%, -50%)` : `translate(${Math.min(w - 8, Math.max(8, lit.x))}px, ${lit.y - off}px) translate(${Math.round(Math.min(1, Math.max(0, lit.x / w)) * -100)}%, -100%)`;
    }
  }

  // ---- the hand ----
  const place = ev => { const box = layer.getBoundingClientRect(); return [ev.clientX - box.left, ev.clientY - box.top]; };
  /** The point under the hand: one of the part that is set, or of another part when the hand is right on it. */
  function under(ev) {
    const [x, y] = place(ev), far = REACH[ev.pointerType] || REACH.mouse, near = m => Math.hypot(m.x - x, m.y - y) + (!S.part || m.part === S.part ? 0 : far * .5);
    const [best] = [...marks.values()].filter(m => !m.gone && near(m) < far).sort((a, b) => near(a) - near(b));
    return best || null;
  }
  const turns = on => { const c = scene.view.scene?.stage.controls; if (c) c.enableRotate = on; };
  const ours = ev => S.on && scene.view.scene && !bar.contains(ev.target);
  over.addEventListener('pointerdown', ev => {
    if (!ours(ev) || ev.button) return;
    if (S.held || S.stroke) { drop(); return; }      // a second finger: two of them move the picture
    say('');
    if (S.tool === 'pencil' && S.part) { S.stroke = { id: ev.pointerId, at: [place(ev)] }; turns(false); draw(); return; }
    const m = under(ev);
    if (!m) return;
    const [x, y] = place(ev);
    S.held = { mark: m, id: ev.pointerId, touch: ev.pointerType === 'touch', dx: m.x - x, dy: m.y - y, x, y, was: S.moved, went: false };
    turns(false); ev.preventDefault(); m.node.focus({ preventScroll: true });
    if (S.part && m.part !== S.part) { S.part = m.part; said(); }
    dress();
  }, true);
  over.addEventListener('pointermove', ev => {
    if (!ours(ev) && !S.held && !S.stroke) return;
    if (S.stroke?.id === ev.pointerId) {
      for (const one of ev.getCoalescedEvents?.() || [ev]) { const p = place(one), last = S.stroke.at.at(-1); if (Math.hypot(p[0] - last[0], p[1] - last[1]) > 2) S.stroke.at.push(p); }
      draw();
    } else if (S.held?.id === ev.pointerId) {
      const [x, y] = place(ev), h = S.held;
      if (!h.went && Math.hypot(x - h.x, y - h.y) < 2) return;
      if (!h.went) { remember(); h.went = true; }
      drag(h.mark, [x + h.dx, y + h.dy]);
    } else if (ev.pointerType !== 'touch' && !ev.buttons) light(S.tool === 'pencil' && S.part ? null : under(ev));
  }, true);
  for (const name of ['pointerup', 'pointercancel']) over.addEventListener(name, ev => {
    if (S.stroke?.id === ev.pointerId) { const { at } = S.stroke; drop(); if (name === 'pointerup') lie(at); } else if (S.held?.id === ev.pointerId) { const { went } = S.held; drop(); if (went) settle(); }
  }, true);
  over.addEventListener('pointerleave', () => { if (S.on && !S.held) light(null); });
  /** The hand lets go of everything. */
  function drop() {
    if (S.held?.went === false) S.moved = S.held.was;
    S.held = S.stroke = null; turns(true); draw();
    if (S.on) dress();
  }
  function drag(m, at) {
    const got = hit(at);
    if (got) put({ [m.id]: flat(got) }, { [m.id]: got });
  }
  function nudge(ev, m) {
    const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key];
    if (!way) return;
    ev.preventDefault(); ev.stopPropagation();
    if (!ev.repeat) remember();
    drag(m, [m.x + way[0] * (ev.shiftKey ? 8 : 1.5), m.y + way[1] * (ev.shiftKey ? 8 : 1.5)]);
    m.at = [...m.to]; light(m); settle();
  }
  const draw = () => { const p = S.stroke?.at || [], d = p.length > 1 ? `M${p.map(q => q.map(v => v.toFixed(1)).join(' ')).join('L')}` : ''; drawn.forEach(n => { n.setAttribute('d', d); n.style.setProperty('--dot', part(S.part)?.colour || ''); }); };
  /** The line is finished: the points of the part lie down along it. */
  function lie(at) {
    if (at.length < 3) { say('Нажмите и ведите, не отпуская: точки лягут по линии.'); return; }
    const p = part(S.part), own = [...marks.values()].filter(m => m.part === p.id).map(m => flat(m.at)), deep = own.reduce((s, q) => s + q[2], 0) / own.length, line = L.even(at, SAMPLES).map(q => flat(onSheet(q, deep)));
    const now = id => S.axis.to(flat(marks.get(id).at))[1], tip = (now('nose') - now('nose_low')) / (now('nose_top') - now('nose_low'));
    const got = L.pencil(p.id, line, { line: S.report.mirror, size: S.size, pairs: S.pairs, tip: tip > .05 && tip < .9 ? tip : .3 });
    if (got.say) { say(got.say); return; }
    remember(); put(got.points); S.drawn.add(p.id);
    if (S.pairs || !p.sided || L.pointsOf(p.id).every(id => S.moved[id])) take('dots');
    settle();
  }

  // ---- what he chooses ----
  function take(tool) {
    S.tool = tool; tools.set(tool); say('');
    if (tool === 'pencil' && !S.part) { pick(L.PARTS[0].id); return; }
    light(null); dress(); said();
  }
  /** A part of the face: the camera comes to it. Without a name the whole face is seen, and a point is moved by hand. */
  function pick(id, tool = id ? 'pencil' : 'dots') {
    Object.assign(S, { part: id, tool, over: null }); tools.set(tool); say('');
    look(); dress(); said(); over.scrollIntoView({ block: 'nearest', behavior: calm() ? 'auto' : 'smooth' });
  }
  function look() {
    const { stage, lib } = scene.view.scene, T = lib.THREE;
    let seen = before(1.15);
    if (S.part) {
      const own = new Set(S.part === 'jaw' ? part('jaw').lines[0].ids : L.pointsOf(S.part)), p = [...marks.values()].filter(m => own.has(m.id)).map(m => flat(m.to)), ends = k => [Math.min(...p.map(q => q[k])), Math.max(...p.map(q => q[k]))], [x, y, z] = [0, 1, 2].map(ends);
      const high = Math.max(y[1] - y[0], .5 * S.size) * 1.75, tall = Math.max(high, (x[1] - x[0]) * 1.35 / stage.camera.aspect), target = new T.Vector3(...L.solid([(x[0] + x[1]) / 2, (y[0] + y[1]) / 2 - bar.offsetHeight / 2 / layer.clientHeight * tall, (z[0] + z[1]) / 2], S.report.frame));
      seen = { target, position: target.clone().addScaledVector(new T.Vector3(...S.report.frame[2]).setY(.04).normalize(), tall / 2 / Math.tan(stage.camera.fov * Math.PI / 360) + (z[1] - z[0]) / 2) };
    }
    stage.setTurntable(false); stage.camera.position.copy(seen.position); stage.controls.target.copy(seen.target); stage.controls.update(); scene.free();
  }
  addEventListener('keydown', ev => {
    if (!S.on || !layer.isConnected || ev.defaultPrevented || ev.target.closest?.('input[type="text"], input[type="number"], textarea, dialog')) return;
    if (ev.code === 'KeyZ' && (ev.ctrlKey || ev.metaKey) && !ev.shiftKey) { ev.preventDefault(); back(); }
    if (ev.key === 'Escape' && (S.held || S.stroke)) { const was = S.held?.went; ev.preventDefault(); drop(); if (was) back(); }
  });

  // ---- the panel beside ----
  /** The face the hint is drawn on, and on it the stroke of the part: where it begins, which way it goes, where the points lie down. */
  function hint(id) {
    const p = part(id), up = q => q.map(([x, y]) => [x, -y]), line = (q, closed, attrs) => svg('path', { d: L.curve(up(q), closed), ...attrs });
    const face = [[0, 88], [44, 77], [68, 42], [70, 0], [58, -42], [32, -71], [0, -82]], quiet = L.PARTS.filter(x => x.id !== 'cheek' && x.id !== 'jaw').flatMap(x => [x, ...(x.sided || x.id === 'nose' ? [{ ...x, path: x.path.map(([a, b]) => [-a, b]) }] : [])]);
    const base = [line([...face, ...face.slice(1, -1).reverse().map(([x, y]) => [-x, y])], true, { class: 'bd-hint-head' }), ...[35, -35].map(x => svg('circle', { cx: x, cy: -7, r: 6, class: 'bd-hint-pupil' }))];
    if (!p) return svg('svg', { viewBox: '-84 -96 168 186', class: 'bd-hint', 'aria-hidden': 'true' }, base, ...L.PARTS.flatMap(x => [x, ...(x.sided || x.id === 'nose' ? [{ ...x, path: x.path.map(([a, b]) => [-a, b]) }] : [])].map(y => line(y.path, y.closed && y.id !== 'nose', { class: 'bd-hint-part', style: `--dot:${y.colour}` }))));
    const loop = p.closed && p.id !== 'nose', full = L.even(p.path, 90, loop), stroke = loop ? [...full, full[0]] : full, laid = Object.entries(L.pencil(p.id, stroke, { pairs: false }).points || {}).map(([, q]) => q);
    const xs = p.path.map(q => q[0]), ys = p.path.map(q => -q[1]), mid = [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2], wide = Math.min(168, Math.max(124, (Math.max(...xs) - Math.min(...xs)) * 1.5, (Math.max(...ys) - Math.min(...ys)) * 2)), high = wide * .8;
    const d = L.curve(up(stroke)), moves = S.tool === 'pencil' && !calm();
    const pen = svg('g', { class: 'bd-hint-pen' }, svg('path', { d: 'M0 0l2-7 15-15 5 5-15 15z' }), svg('path', { d: 'M0 0l2-7 5 5z', class: 'is-tip' }), moves ? svg('animateMotion', { dur: '2.8s', repeatCount: 'indefinite', path: d, keyPoints: '0;1;1', keyTimes: '0;.75;1', calcMode: 'linear' }) : null);
    if (!moves) pen.setAttribute('transform', `translate(${up([stroke.at(-1)])[0].join(' ')})`);
    return svg('svg', { viewBox: [mid[0] - wide / 2, mid[1] - high / 2, wide, high].map(v => v.toFixed(1)).join(' '), class: `bd-hint is-one${moves ? ' is-moving' : ''}`, style: `--dot:${p.colour};--thin:${(wide / 168).toFixed(3)}`, 'aria-hidden': 'true' }, base,
      ...quiet.filter(x => x.id !== p.id).map(x => line(x.path, x.closed && x.id !== 'nose', { class: 'bd-hint-quiet' })), svg('path', { d, class: 'bd-hint-track' }), svg('path', { d, class: 'bd-hint-stroke', pathLength: 1 }),
      ...laid.map(([x, y]) => svg('circle', { cx: x, cy: -y, r: 3.4 * wide / 168, class: 'bd-hint-dot' })), svg('circle', { cx: stroke[0][0], cy: -stroke[0][1], r: 6.5 * wide / 168, class: 'bd-hint-from' }), S.tool === 'pencil' ? pen : null);
  }
  /** His points are let go: the program looks for the face by itself, as at the first time. */
  function forget() { remember(); S.moved = {}; S.anew = true; stand(); dress(); settle(); }
  const next = () => L.PARTS[L.PARTS.findIndex(p => p.id === S.part) + 1] || null;
  function panel() {
    const p = part(S.part), pencil = S.tool === 'pencil', after = p && next(), one = !p ? 'Выберите часть лица. Камера подойдёт ближе, и вы обведёте её карандашом. Точку, которая стоит мимо, можно подвинуть и отсюда.'
      : pencil ? p.how : 'Точка стоит мимо? Потяните её мышью или пальцем. Выбранную точку понемногу двигают стрелки на клавиатуре.';
    const two = p?.sided && pencil ? (S.pairs ? 'Достаточно одной стороны: на второй точки встанут сами.' : 'Потом так же обведите другую сторону.') : '';
    return [[p ? `${pencil ? 'Как обвести' : 'Точки'}: ${p.title.toLowerCase()}` : 'Разметка лица', el('div', { class: 'bd-hint-card' }, hint(S.part), el('p', {}, one), two ? el('p', { class: 'k-note' }, two) : null,
      p || S.report.by !== 'person' ? null : S.anew ? el('p', { class: 'k-note' }, 'Прежние ваши точки сняты. Остальное программа найдёт сама, когда вы сделаете лицо заново.') : link('Пусть программа найдёт лицо сама', forget, { title: 'Снять ваши точки: и эти, и прежние' }),
      p && !pencil ? el('div', { class: 'bd-hint-act' }, button('Обвести ещё раз', { class: 'is-small', on: () => take('pencil') }, 'pencil'), after ? button(`Дальше: ${after.title.toLowerCase()}`, { class: 'is-small', on: () => pick(after.id) }, 'next') : null) : null)],
    ['Части лица', el('div', { class: 'bd-mark-parts' }, [{ id: '', title: 'Всё лицо', colour: 'var(--paper-dim)' }, ...L.PARTS].map(x => { const own = x.id && L.pointsOf(x.id).some(id => S.moved[id]); return el.action({ class: 'bd-mark-part', 'data-id': `part-${x.id}`, 'aria-pressed': String(S.part === x.id), title: own ? 'Вы поправили эту часть' : null, on: () => pick(x.id) }, el('i', { style: `background:${x.colour}` }), el('b', {}, x.title), own ? icon('tick', 15) : null); }))]];
  }

  return {
    get on() { return S.on; },
    get title() { return part(S.part)?.title.toLowerCase() || ''; },
    get count() { return Object.keys(S.moved).length; },
    panel, follow,
    /** ``moved`` — what he has set and the face is not made by yet, ``pairs`` — how the take was made, ``now`` — how he has it since. */
    open({ report, moved, pairs: made, now = made, still = () => {} }) {
      if (S.report !== report || !S.on) {
        Object.assign(S, { report, on: true, part: '', tool: 'dots', moved: { ...moved }, was: [], held: null, stroke: null, over: null, anew: false, drawn: new Set(), size: report.eyes, axis: L.axisOf(report.mirror), mirror: made });
        S.pairs = both.checked = now && (report.mirror.even || now !== made);
        bothBox.title = report.mirror.even ? 'Точка одной стороны ставит такую же на другой. Выключите, если стороны должны отличаться' : 'Половины этого лица разные, поэтому точки стоят каждая сама по себе. Включите, если всё равно хотите парами';
        if (!report.mirror.even) S.mirror = false;
        middle.style.display = S.pairs ? '' : 'none';
        still(); skin = peel(); lay();
        layer.hidden = bar.hidden = false; tools.set(S.tool); undo.disabled = true; say('');
        look();
      } else if (!S.held && JSON.stringify(moved) !== JSON.stringify(S.moved)) { S.moved = { ...moved }; stand(); dress(); }
    },
    close() { if (!S.on) return; drop(); S.on = false; skin = null; layer.hidden = bar.hidden = true; over.style.cursor = ''; },
  };
}
