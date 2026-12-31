// Marks right on the figure and on the video. The person presses «Пометка», clicks a place or draws round it and writes
// a word beside it. A mark on the body hangs on its bone and goes along with it; a mark on the video stays on its frame.
// The agent gets the bone, the point and a picture, so it has nothing to look for (review_board.py, Spot).
import { TONES, closed, inside, linesOf, pathOf, pictureRect, pinAt, shotOf, strokeOf } from '/static/spots.js';
import { beside } from './calls.mjs';

const NS = 'http://www.w3.org/2000/svg';
const round = v => v.toArray().map(x => Math.round(x * 1e4) / 1e4);

/**
 * ctx: { el, three, bench: B, scene, middle, player, stage, moves, fps, hit(view, x, y), fileOfVideo(), videoTime(),
 *        path — the row of the steps, the hint takes its place; writing(on) — a word is being written over the line of time }
 */
export function mountSpots(ctx) {
  const { el, three: T, bench: B } = ctx;
  const S = { armed: false, points: null, place: null };
  const svg = document.createElementNS(NS, 'svg');
  const pins = el('div', { class: 'bn-spot-pins' });
  // what to do is told in the row of the steps: over the scene it would cover the head one wants to show
  const say = el('p', { class: 'bn-spot-say', role: 'status', hidden: true },
    el('span', {}, 'Щёлкните или обведите место на персонаже либо на видео'),
    el('button', { type: 'button', class: 'bn-btn is-low', on: { click: () => { disarm(); ctx.moves.wholeFrame(); } } }, 'Весь кадр'),
    el('button', { type: 'button', class: 'bn-btn is-low', on: { click: () => disarm() } }, 'Отмена'));
  const card = el('div', { class: 'bn-spot-card bn-glass', hidden: true });
  const box = el('div', { class: 'bn-spots' }, svg, pins, card);
  ctx.path.before(say);
  ctx.middle.appendChild(box);
  const nodes = new Map();

  // ---- pointing --------------------------------------------------------------------------------------------
  function arm() { S.armed = true; S.points = null; box.classList.add('is-armed'); say.hidden = false; ctx.path.classList.add('is-away'); ctx.armed(); }
  function disarm() { S.armed = false; S.points = null; S.place = null; box.classList.remove('is-armed'); say.hidden = true; ctx.path.classList.remove('is-away'); ctx.armed(); }

  /** What lies under the pointer: the picture of the video or one of the views of the scene. */
  function under(x, y) {
    const v = ctx.player;
    if (v.offsetParent && v.videoWidth) { const rect = pictureRect(v); if (inside(rect, x, y)) return { on: 'video', rect }; }
    if (B.watch) return null;
    const seen = B.views.filter(k => k.el.offsetParent && inside(k.el.getBoundingClientRect(), x, y)).sort((a, b) => a.el.offsetWidth - b.el.offsetWidth)[0];
    return seen ? { on: 'figure', rect: seen.el.getBoundingClientRect(), view: seen } : null;
  }

  box.addEventListener('pointerdown', ev => {
    if (!S.armed || ev.button !== 0 || ev.target.closest('button, .bn-spot-card')) return;
    S.place = under(ev.clientX, ev.clientY);
    if (!S.place) return;
    S.points = [[ev.clientX, ev.clientY]];
    box.setPointerCapture(ev.pointerId);
    ev.preventDefault(); ev.stopPropagation();
  });
  box.addEventListener('pointermove', ev => {
    if (!S.points) return;
    const last = S.points[S.points.length - 1];
    if (Math.hypot(ev.clientX - last[0], ev.clientY - last[1]) > 2) S.points.push([ev.clientX, ev.clientY]);
  });
  box.addEventListener('pointerup', async () => {
    if (!S.points) return;
    const { points, place } = S;
    disarm();
    const line = strokeOf(points, place.rect);
    const spot = place.on === 'video' ? onVideo(line) : onFigure(line, place);
    const more = place.on === 'video' ? await videoShot(line) : figureShot(line, place);
    ctx.moves.pointed(spot, more, place.on === 'figure' && spot.bone ? B.perf.byName.get(spot.bone) : -1);
  });

  const onVideo = line => ({ on: 'video', line, file: ctx.fileOfVideo(), moment: Math.round(ctx.player.currentTime * 1e3) / 1e3 });

  function onFigure(line, { view, rect }) {
    const cam = view.camera, spot = { on: 'figure', line, eye: round(cam.position), look: round(view.orbit.target) };
    const at = p => [rect.left + p[0] * rect.width, rect.top + p[1] * rect.height];
    const mid = line.reduce((a, p) => [a[0] + p[0] / line.length, a[1] + p[1] / line.length], [0, 0]);
    // the middle of the ring first; when it misses the body, half the way to its edge
    const tries = line.length === 1 ? [line[0]] : [mid, ...[0, 1, 2, 3, 4, 5].map(k => { const p = line[Math.floor(k * line.length / 6)]; return [(p[0] + mid[0]) / 2, (p[1] + mid[1]) / 2]; }), ...line.filter((_, i) => i % 6 === 0)];
    let hit = null;
    for (const p of tries) { hit = ctx.hit(view, ...at(p)); if (hit) break; }
    if (!hit) return spot;
    const bone = B.perf.bones[hit.bone];
    Object.assign(spot, { bone: B.perf.names[hit.bone], mesh: hit.mesh, at: round(hit.point), local: round(bone.worldToLocal(hit.point.clone())) });
    if (line.length > 1) {
      // the ring lies on a sheet that faces the camera at the depth of the place
      const plane = new T.Plane().setFromNormalAndCoplanarPoint(cam.getWorldDirection(new T.Vector3()).negate(), hit.point), ray = new T.Raycaster(), p2 = new T.Vector2();
      spot.loop = line.map(p => { ray.setFromCamera(p2.set(p[0] * 2 - 1, 1 - p[1] * 2), cam); const p3 = ray.ray.intersectPlane(plane, new T.Vector3()); return p3 && round(bone.worldToLocal(p3)); }).filter(Boolean);
    }
    return spot;
  }

  async function videoShot(line) {
    const v = ctx.player;
    if (v.seeking) await new Promise(r => { v.addEventListener('seeked', r, { once: true }); setTimeout(r, 800); });
    return shotOf(v, { x: 0, y: 0, w: v.videoWidth, h: v.videoHeight }, line);
  }
  function figureShot(line, { rect }) {
    const canvas = ctx.stage().renderer.domElement, c = canvas.getBoundingClientRect(), k = canvas.width / c.width;
    return shotOf(canvas, { x: (rect.left - c.left) * k, y: (rect.top - c.top) * k, w: rect.width * k, h: rect.height * k }, line);
  }

  // ---- showing ---------------------------------------------------------------------------------------------
  const now = r => {
    if (r.at === null || r.at === undefined) return true;
    const half = 0.5 / ctx.fps() + 1e-4, end = r.until ?? r.at;
    return ctx.time() >= r.at - half && ctx.time() <= end + (B.playing ? 0.35 : half);
  };

  /** Drawn on every frame: rings over the pictures, a number beside each, the word of the open one. */
  function draw() {
    const o = box.getBoundingClientRect(), list = ctx.moves.spots().filter(r => r.spot && (r.open || now(r))), seen = new Set();
    const wide = o.width;
    let anchor = null;
    list.forEach(r => {
      const shapes = r.spot.on === 'video' ? inVideo(r.spot) : inViews(r.spot);
      shapes.forEach((shape, k) => {
        const id = `${r.key}:${k}`;
        seen.add(id);
        let n = nodes.get(id);
        if (!n) {
          n = { back: document.createElementNS(NS, 'path'), line: document.createElementNS(NS, 'path'), pin: el('button', { type: 'button', class: 'bn-spot-pin' }) };
          svg.append(n.back, n.line); pins.appendChild(n.pin); nodes.set(id, n);
        }
        const strokes = shape.strokes || [shape];
        const points = strokes.map(s => s.line.map(p => [p[0] - o.left, p[1] - o.top]));
        const pts = points.length === 1 ? points[0] : points.flat();
        const d = points.map((line, i) => pathOf(line, strokes[i].ring)).join(' ');
        n.back.setAttribute('d', d); n.line.setAttribute('d', d);
        n.line.style.stroke = TONES[r.what] || TONES.fix;
        const right = pinAt(pts);
        n.pin.style.transform = `translate(${Math.min(wide - 26, right[0]).toFixed(1)}px, ${Math.max(2, right[1] - 22).toFixed(1)}px)`;
        n.pin.style.background = TONES[r.what] || TONES.fix;
        n.pin.textContent = r.number; n.pin.title = r.text || 'Открыть пометку';
        n.pin.onclick = () => ctx.moves.pickRemark(r.key);
        n.pin.classList.toggle('is-done', Boolean(r.done));
        if (r.open && !anchor) anchor = { l: Math.min(...pts.map(p => p[0])), r: Math.max(...pts.map(p => p[0]), right[0] + 24), t: Math.min(...pts.map(p => p[1])), b: Math.max(...pts.map(p => p[1])) };
      });
    });
    if (S.points) {
      const id = 'stroke', pts = S.points.map(p => `${p[0] - o.left},${p[1] - o.top}`).join('L');
      seen.add(id);
      let n = nodes.get(id);
      if (!n) { n = { back: document.createElementNS(NS, 'path'), line: document.createElementNS(NS, 'path'), pin: el('i') }; svg.append(n.back, n.line); nodes.set(id, n); }
      n.back.setAttribute('d', `M${pts}`); n.line.setAttribute('d', `M${pts}`); n.line.style.stroke = TONES.fix;
    }
    nodes.forEach((n, id) => { if (!seen.has(id)) { n.back.remove(); n.line.remove(); n.pin.remove(); nodes.delete(id); } });
    seat(anchor, o);
  }

  function inVideo(spot) {
    const v = ctx.player;
    if (!v.offsetParent || !v.videoWidth || (spot.file && spot.file !== ctx.fileOfVideo())) return [];
    const r = pictureRect(v);
    return [{ strokes: linesOf(spot).map(line => ({
      line: line.map(p => [r.left + p[0] * r.width, r.top + p[1] * r.height]), ring: closed(line),
    })) }];
  }

  function inViews(spot) {
    if (B.watch || B.lent || !B.perf || !B.views || !spot.local) return [];
    const bone = B.perf.bones[B.perf.byName.get(spot.bone) ?? -1];
    if (!bone) return [];
    const world = (spot.loop?.length ? spot.loop : [spot.local]).map(p => bone.localToWorld(new T.Vector3(...p)));
    return B.views.filter(v => v.el.offsetParent && (v.main || (v.flat ? B.four : true))).map(v => {
      const r = v.el.getBoundingClientRect(), to = world.map(p => p.clone().project(v.camera));
      if (to.some(p => p.z > 1 || Math.abs(p.x) > 1.05 || Math.abs(p.y) > 1.05)) return null;
      return { line: to.map(p => [r.left + (p.x + 1) / 2 * r.width, r.top + (1 - p.y) / 2 * r.height]), ring: closed(spot.line) };
    }).filter(Boolean);
  }

  /** The word is written beside the place itself; the card never covers it and stays between the panels. */
  function seat(anchor, o) {
    const open = ctx.moves.wordHere();
    card.hidden = !open;
    ctx.writing(open && o.width < 760);
    if (!open) return;
    const f = B.free, w = card.offsetWidth, h = card.offsetHeight;
    let x = (f.l + f.r - w) / 2, y = Math.max(f.t, f.b - h);
    // on a narrow screen it lies over the line of time: the figure is all there is to see
    if (o.width < 760) { x = (o.width - w) / 2; y = o.height - h - 10; if (anchor && anchor.b > y - 6) y = B.open.t; }
    else if (anchor) ({ x, y } = beside(anchor, { w, h }, [f, B.open]));
    const key = `${Math.round(x)}|${Math.round(y)}`;
    if (S.seat !== key) { S.seat = key; card.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`; }
  }

  return {
    get armed() { return S.armed; }, get card() { return card; }, arm, disarm, draw,
    hide() { if (S.armed) disarm(); nodes.forEach(n => { n.back.remove(); n.line.remove(); n.pin.remove(); }); nodes.clear(); card.hidden = true; ctx.writing(false); },
  };
}
