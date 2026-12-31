// The same pinned rig and raw ARKit shape keys that the animation bench plays.
import { button, el, openTool, setChildren } from '/static/kit/kit.mjs';
import { checkedResourceBytes } from '/static/kit/resource-input.mjs';
import { Stage3D, THREE, disposeHierarchy, loadModel } from '/static/viewer3d.js';
import { besideOf } from '/static/beside.js';
import { ARKIT } from '/api/workbench/ui/motion-studio/bench/facelang.mjs';
import { Performer } from '/api/workbench/ui/motion-studio/bench/performer.mjs';
import { asSkeleton } from '/api/workbench/ui/motion-studio/bench/rig.mjs';
import {
  VOICE_FILE, characterKey, dossierCharacters, makeVoiceHandoff, pinDossierSource, verifyVoiceAudio, voiceAddress,
} from '/api/workbench/ui/motion-studio/bench/voice-handoff.mjs';

const STATES = { approved: 'Принят', source: 'Исходник', waiting: 'На проверке', candidate: 'Кандидат' };
const NO_SHAPES = { matched: [], missing: [...ARKIT] };

export function mountPortrait({ project, onCharacter = () => {}, onCoverage = () => {} }) {
  const view = el('div', { class: 'sn-portrait-view', 'aria-label': 'Лицо выбранного персонажа' });
  const note = el.note({ class: 'sn-portrait-note', role: 'status' }, 'Открой Досье и выбери риг персонажа.');
  const alert = el.note({ class: 'sn-portrait-alert k-bad', role: 'alert', hidden: true });
  const pick = el.dropdown({ 'aria-label': 'Риг персонажа из Досье',
    on: { change: ev => { void choose(ev.target.value); } },
  });
  const head = button('Фас', { class: 'is-small', on: () => angle(false) });
  const turn = button('Три четверти', { class: 'is-small', on: () => angle(true) });
  const control = el('div', { class: 'sn-portrait-controls', hidden: true }, head, turn);
  const coverage = el('p', { class: 'k-note sn-portrait-info', hidden: true });
  const node = el('section', { class: 'k-panel sn-portrait', 'aria-label': '3D-просмотр персонажа' },
    el.panelHead(el('h2', {}, '3D-просмотр персонажа'), pick),
    el('div', { class: 'sn-portrait-stage' }, view, note, control), coverage, alert);

  let list = [], selected = null, current = null, face = null, stage = null;
  let shapeInfo = NO_SHAPES, weights = {}, headTurn = null, shown = null, serial = 0, catalogue = 0, frame = null, closed = false, handing = false;

  function message(text, error = false) {
    alert.hidden = !error;
    alert.textContent = error ? text : '';
    note.hidden = !text || error && Boolean(face);
    note.textContent = note.hidden ? '' : text;
  }

  function redraw() {
    if (frame !== null || !stage || node.hidden || closed) return;
    frame = requestAnimationFrame(() => { frame = null; if (!closed && stage && view.clientWidth) stage.draw(); });
  }

  function angle(side) {
    if (!stage || !face) return;
    stage.lookFrom('head');
    const centre = stage.controls.target;
    const offset = stage.camera.position.clone().sub(centre);
    centre.y -= offset.length() * .045;
    if (side) offset.applyAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 5);
    stage.camera.position.copy(centre).addScaledVector(offset, .83);
    stage.controls.update();
    head.setAttribute('aria-pressed', String(!side));
    turn.setAttribute('aria-pressed', String(side));
    redraw();
  }

  function makeStage() {
    stage = new Stage3D(view);
    stage.paused = true;
    stage.controls.enableDamping = false;
    stage.controls.addEventListener('change', redraw);
    stage.setLight('plain');
  }

  const sizing = new ResizeObserver(() => redraw());
  sizing.observe(view);

  function options() {
    setChildren(pick, el.option({ value: '' }, list.length ? 'Выбери персонажа' : 'Нет ригов в Досье'),
      list.map(row => el.option({ value: row.key },
        row.title + ' · ' + (STATES[row.state] || row.state) + ' · ' + (row.file || row.path.split('/').pop()) +
        (row.sha ? ' · ' + row.sha.slice(0, 8) : ''))));
    pick.value = selected?.key || '';
    pick.disabled = !list.length;
  }

  async function load() {
    if (closed) return [];
    const mine = ++catalogue;
    try {
      const result = await fetch(project.base + '/conveyor/packages?resources=true', { cache: 'no-store' });
      if (!result.ok) throw new Error('Досье недоступно (' + result.status + ').');
      const data = await result.json();
      if (closed || mine !== catalogue) return [];
      list = dossierCharacters(data);
      if (selected && !list.some(row => row.key === selected.key)) await choose('');
      options();
      if (!selected) message(list.length ? 'Выбери риг персонажа из Досье.' : data.problem || 'В Досье нет GLB с точной привязкой к ригу.');
      return list;
    } catch (error) {
      if (!closed && mine === catalogue) { options(); message(error.message, true); }
      return [];
    }
  }

  async function choose(wanted) {
    if (closed) return false;
    const key = typeof wanted === 'object' && wanted ? characterKey(wanted) : wanted || '';
    let remembered = [];
    try { remembered = JSON.parse(key) || []; } catch { /* an empty or unknown choice */ }
    const [thing, path, sha] = Array.isArray(remembered) ? remembered : [];
    const candidate = list.find(row => row.key === key) || list.find(row => !row.sha &&
      row.thing === thing && row.root + ':' + row.path === path);
    if (candidate && selected?.key === candidate.key && face && (!sha || sha === current?.sha)) return true;
    const mine = ++serial;
    selected = candidate || null; current = null; shown = null; face = null;
    shapeInfo = NO_SHAPES;
    stage?.clear(0);
    control.hidden = coverage.hidden = true;
    onCharacter(null); onCoverage(shapeInfo); options(); redraw();
    if (!candidate) {
      message(key ? 'Эта версия рига больше не доступна из карточки.' : 'Выбери риг персонажа из Досье.', Boolean(key));
      return false;
    }
    message('Открываю модель «' + candidate.title + '»…');
    let unmounted = null;
    try {
      let chosen = candidate;
      if (!chosen.sha) {
        const response = await fetch(project.base + '/conveyor/packages?card=' + encodeURIComponent(candidate.thing), { cache: 'no-store' });
        if (!response.ok) throw new Error('Карточка рига недоступна (' + response.status + ').');
        chosen = pinDossierSource(await response.json(), candidate, sha);
        if (closed || mine !== serial) return false;
      }
      const { root, path: file, sha: expected } = chosen, url = project.url(root, file);
      const { buffer } = await checkedResourceBytes({ url, sha: expected });
      if (closed || mine !== serial) return false;
      const got = await loadModel(url, '.glb', besideOf(file, name => project.url(root, name)), buffer);
      unmounted = got.root;
      if (closed || mine !== serial) return false;
      if (!asSkeleton(got.root).skinned) throw new Error('В выбранном GLB нет модели с ригом.');
      if (!stage) makeStage();
      stage.put(0, { root: got.root, clips: [] });
      unmounted = null;
      const { grid, axes } = stage.slots[0];
      if (grid) grid.visible = false;
      if (axes) axes.visible = false;
      const perf = new Performer(THREE, got.root);
      const matched = ARKIT.filter(c => perf.shapesOf(c).length);
      shapeInfo = { matched, missing: ARKIT.filter(c => !matched.includes(c)) };
      current = chosen; face = perf;
      message('');
      coverage.hidden = control.hidden = false;
      coverage.textContent = matched.length ? 'Формы ARKit: ' + matched.length + ' из ' + ARKIT.length :
        'У рига нет подходящих форм ARKit. Доступен просмотр модели.';
      angle(false);
      void got.ready?.then(() => { if (!closed && mine === serial) redraw(); });
      if (project.act) void project.act('motion-studio', 'face_rules', { character: root + ':' + file }).then(({ rules }) => {
        if (!rules || closed || mine !== serial || face !== perf) return;
        perf.setCorrectives(rules);
        perf.fixes.apply();
        redraw();
      }).catch(() => {});
      paint(weights, headTurn);
      onCoverage(shapeInfo); onCharacter(current);
      return true;
    } catch (error) {
      if (!closed && mine === serial) {
        current = null; face = null; stage?.clear(0);
        message(error.message, true); redraw();
      }
      return false;
    } finally { if (unmounted) disposeHierarchy(unmounted); }
  }

  function paint(values = {}, rotation = null) {
    weights = values || {};
    const previousTurn = headTurn;
    headTurn = Array.isArray(rotation) && rotation.length === 3 && rotation.every(Number.isFinite) &&
      rotation.some(v => Math.abs(v) > 0.01) ? rotation : null;
    if (!face) return;
    const next = Object.fromEntries(shapeInfo.matched.filter(c => Number.isFinite(weights[c])).map(c => [c, weights[c]]));
    const key = JSON.stringify([next, headTurn]);
    if (key === shown) return;
    shown = key;
    // Keep rest values on channels the source does not name, just as on the bench.
    for (const channel of shapeInfo.matched) for (const form of face.shapesOf(channel)) {
      form.mesh.morphTargetInfluences[form.index] = next[channel] ?? form.rest ?? 0;
    }
    if (previousTurn || headTurn) {
      for (const index of face.headChain) face.bones[index].quaternion.copy(face.rest[index].q);
      face.root.updateMatrixWorld(true);
      face.turnHead(headTurn);
    }
    face.fixes.apply();
    redraw();
  }

  const canTransfer = () => Boolean(!closed && !handing && current && shapeInfo.matched.length);
  async function transfer(args) {
    if (!canTransfer()) throw new Error('Сначала открой риг, который поддерживает формы лица.');
    if (window.parent === window) throw new Error('Открой вкладку «Студия звука» внутри BuildBible.');
    const source = current, handoff = makeVoiceHandoff(project.id, source, shapeInfo.matched, args);
    handing = true;
    try {
      await verifyVoiceAudio(handoff);
      if (closed || current !== source) throw new Error('Персонаж сменился во время передачи. Проверь выбранный риг.');
      const ref = await project.upload(new File([JSON.stringify(handoff)], VOICE_FILE, { type: 'application/json' }));
      if (closed || current !== source) throw new Error('Персонаж сменился во время передачи. Проверь выбранный риг.');
      const path = voiceAddress(ref);
      openTool('motion-studio', project.id, { open: 'companion:' + path });
      return { ref, path };
    } finally { handing = false; }
  }

  options();
  return { node, load, choose, paint, canTransfer, transfer, dispose() {
    if (closed) return;
    closed = true; ++serial; ++catalogue;
    sizing.disconnect();
    if (frame !== null) cancelAnimationFrame(frame);
    stage?.dispose();
    stage = face = selected = current = null;
  } };
}
