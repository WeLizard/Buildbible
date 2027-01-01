// How the figure is looked at: the light of the scene, maps of what the movement does to its surface, and the look
// over the whole clip that turns them into findings. The bench owns the scene and the time, this module reads them.
import { LIGHTS } from '/static/viewer3d.js';
import { Deform, MAPS } from './deform.mjs';

const KEEP = 'bb-bench-light';
/** The map that shows a finding of each kind. */
const SHOWN_BY = { stretch: 'strain', squash: 'strain', fold: 'fold', limit: 'clay' };

/** ctx: { env, el, setChildren, bench: B, stage(), three, legendHost, duration(), fps(), repaint() } */
export function mountLook(ctx) {
  const { el, setChildren, bench: B } = ctx;
  const L = { light: 'studio', turn: 0, map: '', of: null, deform: null, shown: '', run: 0, marks: [], busy: false, cost: 0, skip: 0 };
  try { Object.assign(L, JSON.parse(localStorage.getItem(KEEP) || '{}')); } catch (e) { /* no storage */ }
  const keep = () => { try { localStorage.setItem(KEEP, JSON.stringify({ light: L.light, turn: L.turn })); } catch (e) { /* no storage */ } };

  function deform() {
    if (L.of !== B.perf) { drop(); L.of = B.perf; L.deform = B.perf?.skinned ? new Deform(ctx.three, B.perf) : null; }
    return L.deform;
  }

  function drop() { L.run += 1; L.deform?.dispose(); Object.assign(L, { of: null, deform: null, shown: '', marks: [], busy: false }); }

  function light() { ctx.stage()?.setLight(L.light, L.turn * Math.PI / 180); }

  function setMap(id) {
    L.map = id;
    dress();
    ctx.repaint();
  }

  /** The figure wears the chosen map: on a new figure it is put on again. */
  function dress() {
    if (!B.perf) return;
    if (L.map || L.deform) deform()?.show(L.map);
    L.shown = '';
    legend();
  }

  function legend() {
    const map = MAPS.find(m => m.id === L.map);
    ctx.legendHost.hidden = !map?.scale || !B.perf || Boolean(B.watch);
    if (ctx.legendHost.hidden) return;
    setChildren(ctx.legendHost, el('i', { style: `background: linear-gradient(90deg, ${map.colours.join(', ')})` }), el('div', {}, map.scale.map(t => el('span', {}, t))));
  }

  /** Before a frame is drawn: colours of the pose the figure is in. */
  function draw(key) {
    if (!L.map || L.map === 'clay' || !B.perf) return;
    if (L.skip > 0 && B.playing) { L.skip -= 1; return; }
    if (key === L.shown && !B.grab) return;
    const started = performance.now();
    deform()?.paint(L.map === 'speed' ? dt => { B.perf.pose(Math.max(0, B.t - dt), B.doc, B.sources); } : null);
    if (L.map === 'speed') B.perf.pose(B.t, B.doc, B.sources);
    L.shown = key;
    L.cost = performance.now() - started;
    L.skip = Math.floor(L.cost / 14);  // a heavy figure keeps its movement smooth, its colours follow a frame later
  }

  /** Go over the clip in small bites; findings appear when it is through. */
  async function scan() {
    const over = B.perf ? deform() : null;  // made before the look is counted: a new one puts an end to every look before it
    const mine = ++L.run;
    Object.assign(L, { marks: [], busy: false });
    if (!over || !B.sources.base) return;
    L.busy = true;
    // a slider that is moved between the bites counts from the face and the pose it sees: they are those of the frame that is shown
    const back = () => B.perf?.pose(B.t, B.doc, B.sources), breathe = () => { back(); return new Promise(done => { setTimeout(() => done(mine === L.run), B.playing ? 40 : 4); }); };
    if (await breathe() === false) return;
    const found = await over.scan(t => B.perf.pose(t, B.doc, B.sources), ctx.duration(), ctx.fps(), breathe);
    if (mine !== L.run) return;  // stopped: the figure is another's by now, as on the stand of the rig
    back();
    L.busy = false; L.marks = found || []; L.shown = '';
    ctx.found();
  }

  /** Show a finding on the figure: its map goes on by itself. */
  function show(mark) { const id = SHOWN_BY[mark.kind]; if (id && L.map !== id && id !== 'clay') setMap(id); }

  function tools(has) {
    return [  // the strip of the scene puts a dot between them
      el('label', { class: 'bn-field' }, 'Свет', el('select', { on: { change: ev => { L.light = ev.target.value; keep(); light(); } } }, LIGHTS.map(o => el('option', { value: o.id, selected: o.id === L.light, title: o.hint }, o.title))),
        el('input', { type: 'range', class: 'bn-turn', min: -180, max: 180, step: 5, value: L.turn, title: 'Повернуть свет вокруг персонажа', 'aria-label': 'Повернуть свет', on: { input: ev => { L.turn = Number(ev.target.value); light(); }, change: keep } })),
      el('label', { class: 'bn-field' }, 'Поверхность', el('select', { disabled: !has, on: { change: ev => setMap(ev.target.value) } }, MAPS.filter(m => m.id !== 'speed' || B.sources?.base && !ctx.apart()).map(m => el('option', { value: m.id, selected: m.id === L.map, title: m.hint || null }, m.title)))),
    ];
  }

  return { tools, light, dress, draw, scan, show, legend, setMap, drop, /** The scene is taken for something else than this clip: the look over it stops, and the map that needs its time goes off. */
    halt() { L.run += 1; L.busy = false; if (L.map === 'speed') setMap(''); }, get marks() { return L.marks; }, get busy() { return L.busy; }, state: L };
}
