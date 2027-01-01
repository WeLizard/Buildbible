import { createRigPose } from './rig-pose.mjs';
import { createRigDiagnostics } from './rig-diagnostics.mjs';
import { rigView } from './rig-view.mjs';
import { rigSeats } from './seats.mjs';
import { rigCard } from './rig-card.mjs';
import { autoCheckRig } from './rig-auto-check.mjs';
import { rigPicker } from './rig-models.mjs';
import { rigReview } from './rig-review.mjs';
import { rigAxisInputs } from './rig-axis-inputs.mjs';
import { rigChains } from './rig-chains.mjs';
import { MAPS } from './deform.mjs';

export async function digest(bytes) {
  const sha = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(sha), n => n.toString(16).padStart(2, '0')).join('');
}

const plural = (...a) => globalThis.BBWords.plural(...a);
const modes = { translate: 'Перенос', fk: 'FK', ik: 'IK', morph: 'Морф' };
const kinds = { 'auto-rig-pro': 'Auto-Rig Pro', biped: 'Две опоры', quadruped: 'Четыре опоры', 'tailed-biped': 'Две опоры и хвост', other: 'По цепям модели' };
const maps = [...MAPS.filter(m => m.id !== 'speed'), { id: 'weights', title: 'Веса выбранной кости', hint: 'Тёмный · нет влияния, жёлтый · полный вес' }];
const split = key => ({ root: key.slice(0, key.indexOf(':')), path: key.slice(key.indexOf(':') + 1) });
const stable = (_, value) => value && typeof value === 'object' && !Array.isArray(value)
  ? Object.fromEntries(Object.keys(value).sort().map(k => [k, value[k]])) : value;
function rulesOf(rules) {
  const entries = Object.entries(rules || {}).filter(([k]) => ['rules', 'params', 'bones'].includes(k));
  return entries.length ? Object.fromEntries(entries) : null;
}

export function mountRigBench(ctx) {
  const { host, env, B, stage, press, load, THREE: T, look, hitAt } = ctx;
  const { el, setChildren } = env;
  const div = (cls, ...children) => el('div', { class: cls }, children);
  const row = (...items) => div('rb-row', items);
  const block = (...items) => el('section', { class: 'rb-block' }, items);
  const text = (value, cls = '') => el('p', { class: cls }, value);
  const field = (name, control) => el('label', { class: 'rb-field' }, name, control);
  // These buttons rebuild their own group. Keep keyboard navigation on the
  // same command, without stealing focus from a pointer drag.
  function modeButton(key, label, active, on, icon) {
    const b = press(label, event => {
      const keyboard = event.detail === 0;
      on();
      if (keyboard) root.querySelector(`[data-rig-command="${key}"]`)?.focus();
    }, { active, icon });
    b.dataset.rigCommand = key;
    return b;
  }
  function selectInput(label, choices, picked, on) {
    return el('select', { 'aria-label': label, on: { change: e => on(e.target.value) } },
      choices.map(c => el('option', { value: c.id, selected: c.id === picked, title: c.hint }, c.label || c.title)));
  }

  let pose, perf, diagnostics, fingerprint, ready, previousMap, version = 0, selected = '', face = false, turn = false;
  let points = [], results = [], map = '', skeleton = false, opened = false, loading = false;
  const controls = div('rb-controls'), source = div('rb-source'), stageNode = div('rb-view'), gallery = div('rb-gallery');
  const modelName = el('strong'), modelHash = text('', 'rb-muted');
  const summary = el('summary', { title: 'Выбрать другую модель' }, modelName);
  const picker = rigPicker(ctx, openModel);
  const details = el('details', {}, summary, modelHash, picker.node);
  const resource = rigCard(ctx, picker, openModel, report), seats = rigSeats({ env, B, press, report, openModel, moves: ctx.moves });
  const automatic = el('details', { class: 'rb-block rb-native', hidden: true });
  let check = null;
  source.append(details);
  const message = el('p', { role: 'status', class: 'rb-feedback' });
  const task = el('input', { type: 'text', maxlength: 120, placeholder: 'ID задачи, если есть', 'aria-label': 'ID задачи проекта' });
  const axisInputs = rigAxisInputs({ el, setChildren, beforeEdit: () => view.finish(), onEnd: () => change() });
  const morphList = el('div', { class: 'rb-morphs', role: 'group', 'aria-label': 'Морфы лица', hidden: true });
  const morphRows = new Map();
  let morphPose = null, revealedMorph = null;
  const channelDetails = div('rb-channel-details');
  let probe = null, grid = true, chains, pick, undo, redo;
  const boneIndex = () => probe ?? current()?.bone ?? -1;
  const result = div('rb-results'), channel = div('rb-channel'), action = div('rb-actions'), native = div('rb-native');
  const inspector = el('section', { class: 'rb-block rb-channel-block' }, channel, axisInputs.node, morphList, channelDetails);
  const panel = el('aside', { class: 'rb-right bn-glass', 'aria-label': 'Инспектор и проверка рига' }, inspector, automatic, result, native);
  const tools = el('aside', { class: 'rb-left bn-glass', 'aria-label': 'Управление ригом' },
    block(el('h2', {}, 'Стенд рига'), source, resource.box, seats.box), controls);
  const cameras = div('rb-cameras'), floater = div('rb-floor');
  const frameBox = div('rb-stage', cameras, stageNode, floater, action, gallery);
  const root = div('rb', tools, frameBox, panel, message);
  const mobile = div('rb-mobile', ...[['left', 'Цепи'], ['', 'Модель'], ['right', 'Инспектор']].map(([key, name]) =>
    press(name, () => { root.dataset.panel = key; if (key === 'right') revealMorph(); })));
  root.prepend(mobile); host.append(root);
  gallery.hidden = root.hidden = true;
  let scope = 'all';
  const visibility = new Map();
  let floor = null;
  const view = rigView({ ...ctx, el, node: stageNode, change, select, state: () => ({ perf, pose, face, selected, turn, points, scope }) });
  let candidatePicker = null;
  function dropCandidate() {
    candidatePicker?.release();
    candidatePicker = null;
  }
  function choose(fn) {
    dropCandidate();
    candidatePicker = rigPicker(ctx, fn, true);
    return candidatePicker.node;
  }
  const review = rigReview({ env, press, panel, gallery, lock, take, replay, anchor, choose, report, candidates: resource.candidates });
  let boundRules = null, reference = null;
  const current = () => points.find(h => h.id === selected);
  const available = () => [...pose.profile.chains.filter(c => !c.region), ...pose.profile.face].filter(c => (c.region === 'face') === face);
  const reportError = e => report(e.message || String(e));
  function report(msg) { message.textContent = msg; message.hidden = !msg; }
  function nativeReport() {
    const info = div('rb-native-facts');
    const input = el('input', { type: 'file', accept: '.json', 'aria-label': 'Отчёт о риге из копии Blender' });
    input.onchange = async () => {
      try {
        const file = input.files[0];
        if (!file) return;
        if (file.size > 16 * 1024 * 1024) throw Error('Размер отчёта больше 16 МБ.');
        const data = JSON.parse(await file.text());
        if (data.schema !== 'buildbible/rig-native/1' || data.mode !== 'blender-native'
            || !/^[0-9a-f]{64}$/.test(data.source?.sha256) || !Array.isArray(data.rig?.bones)
            || !Array.isArray(data.meshes)) throw Error('Нужен отчёт о риге, снятый с копии Blender.');
        const { bones } = data.rig;
        const handles = bones.filter(b => b.controller?.custom_shape || b.controller?.constraint_target);
        const common = bones.filter(b => perf?.byName.has(b.name)).length;
        const facts = div('rb-native-details');
        function boneInfo(id) {
          const b = bones[Number(id)];
          if (!b) return;
          setChildren(facts, text(b.name), text(b.constraints.map(c => c.type).join(', ') || 'Нет ограничений на кости'),
            text(Object.entries(b.ik_limits).map(([axis, range]) => axis + ' · ' + range.join(' … ') + ' рад').join(' / ') || 'Пределы IK не заданы'));
        }
        setChildren(info, text(data.source.name + ' · ' + data.source.sha256.slice(0, 12)),
          text('Кадр ' + data.frame.number + ' · Blender ' + data.blender.version),
          text('Костей ' + bones.length + ', признаки контроллеров у ' + handles.length),
          text('Совпали имена ' + common + plural(common, ' кости', ' костей', ' костей') + '. Поза и вершины GLB с исходником не сопоставлены.', 'rb-warn'),
          data.meshes.map(m => text(m.name + ' · вершин в выборке ' + m.vertices.length + ' из ' + m.vertex_count)),
          field('Кость исходного рига', selectInput('Кость исходного рига', bones.map((b, i) => ({ id: i, label: b.name })), 0, boneInfo)), facts,
          data.warnings.map(w => text(String(w), 'rb-warn')));
        boneInfo(0);
      } catch (e) { setChildren(info, text(e.message, 'rb-warn')); }
    };
    setChildren(native, el('details', { class: 'rb-block' }, el('summary', {}, 'Исходный риг · Blender'),
      text('Загрузи отчёт о риге в JSON, снятый с копии файла Blender. Это данные сохранённого кадра.'), input, info));
  }
  function finishInputs() {
    axisInputs.finish();
    for (const { editor } of morphRows.values()) editor.finish();
  }
  function lock(on) {
    finishInputs();
    const entering = on && !root.classList.contains('is-frozen');
    root.classList.toggle('is-frozen', on);
    for (const part of [tools, inspector, action, automatic, result, native, cameras]) part.inert = on;
    view.lock(on);
    syncInputs();
    report(on ? '' : residualText());
    if (entering) root.dataset.panel = '';
    if (!on && opened) files();
  }

  async function openModel(key, exactSha = '') {
    if (loading || review.busy) return;
    if (B.dirty && !window.confirm('Заново открыть модель? Несохранённые правки движения останутся в черновике.')) return;
    loading = true;
    try {
      review.leave(); report('Открываю модель…');
      if (!await load({ ...split(key), clean: true, expectedSha: exactSha || resource.expected(key) })) throw Error('Модель не открылась. Нужен GLB с костями и весами.');
      await ready; details.open = false; picker.reset(); files(); report(''); root.dataset.panel = '';
    } catch (e) { reportError(e); }
    finally { loading = false; }
  }
  function files() {
    if (!opened) return;
    // The project index and the initial character can arrive in either order,
    // including while someone is typing or choosing a different model.
    if (candidatePicker?.node.isConnected) candidatePicker.filter(true);
    else dropCandidate();
    const file = pose && B.file;
    const editing = picker.node.contains(document.activeElement);
    if (!file) details.open = true;
    else if (!source.dataset.key && !editing) details.open = false;
    picker.filter(editing || source.dataset.key === file?.key);
    resource.refresh(file); seats.refresh();
    summary.hidden = modelHash.hidden = !file;
    source.dataset.key = modelName.title = file?.key || '';
    modelName.textContent = picker.title(file?.key) || file?.name || '';
    modelHash.textContent = file?.sha256 ? `${file.name} · SHA-256 · ${file.sha256.slice(0, 12)}` : 'Для приёмки нужен GLB проекта';
  }
  function select(id) {
    finishInputs();
    if (selected !== id) turn = false;
    selected = id; results = []; probe = null;
    paintChannel(); paintResults(); refreshMap();
    if (pick) pick.value = id;
    view.sync();
  }
  function switchArea(on) {
    finishInputs();
    view.finish();
    face = on; selected = available().find(c => face ? c.drag : c.id === 'hips')?.id || available()[0]?.id || '';
    turn = false; results = []; probe = null; report(residualText());
    paint(); refreshMap(); view.frame(face ? 'front' : 'free');
  }
  function residualText() {
    return points.filter(h => (h.region === 'face') === face && h.residual && !h.residual.reached)
      .map(h => `${h.label} · осталось ${Number(h.residual.position.toPrecision(4))} ед. модели, ${(h.residual.orientation * 180 / Math.PI).toFixed(1)}°`).join(' · ');
  }
  function change(outcome, moving = false) {
    if (!pose) return;
    if (outcome?.ok === false) { report(outcome.reason); return; }
    version++; points = pose.handles(); results = [];
    report(residualText());
    if (moving) {
      syncInputs();
      // Measurements of the old pose are stale even before pointerup.
      result.querySelector('.rb-measurements')?.remove();
    }
    else { view.sync(); paintChannel(); paintResults(); }
    refreshMap();
  }
  function refreshMap() {
    if (!pose || !map) return;
    if (map === 'weights') look.state.deform?.paint(null, boneIndex());
    else look.draw('rig-' + version);
  }
  function setMap(id) {
    map = id;
    look.state.map = id; look.dress();
    refreshMap();
    floater.textContent = maps.find(m => m.id === id)?.hint || '';
  }
  function morphInputs(channelInfo, morphs, label = 'Вес морфа') {
    const { id, mode, min, max, rest, label: name } = channelInfo, activePose = pose;
    return { id, pose, mode, name, label, values: [morphs[id] ?? rest], scale: [[min, max, .001]],
      axes: [['weight', 'Вес', `Ползунок веса · ${name}`, `Вес · ${name}`]],
      disabled: root.classList.contains('is-frozen'), write: ([weight], moving) => {
        if (pose === activePose && id === selected && !root.classList.contains('is-frozen')) change(pose.morph(id, weight), moving);
      } };
  }
  function revealMorph() {
    const item = morphRows.get(selected)?.item;
    if (!item || revealedMorph === item || !morphList.clientHeight) return;
    const bounds = morphList.getBoundingClientRect(), rect = item.getBoundingClientRect();
    if (rect.top < bounds.top) morphList.scrollTop -= bounds.top - rect.top;
    if (rect.bottom > bounds.bottom) morphList.scrollTop += rect.bottom - bounds.bottom;
    revealedMorph = item;
  }
  function syncMorphInputs() {
    const next = face ? pose : null;
    if (next !== morphPose) {
      morphRows.clear();
      morphPose = next;
      revealedMorph = null;
      const morphs = next?.profile.face.filter(c => c.mode === 'morph') || [];
      // The visible handles also come first in the inspector. Preserve the
      // ordering of the source within each group and the identity of each row.
      morphs.sort((a, b) => Number(b.drag) - Number(a.drag));
      for (const info of morphs) {
        const editor = rigAxisInputs({ el, setChildren, onEnd: () => change(), beforeEdit: () => {
          const active = morphList.ownerDocument.activeElement;
          if (morphList.contains(active) && active.type === 'number' && !editor.node.contains(active)) active.blur();
          view.finish();
          if (selected !== info.id) {
            revealedMorph = item;
            select(info.id);
          }
        } });
        const reset = press('', () => {
          select(info.id); change(pose.morph(info.id, info.rest));
        }, { icon: 'turn', hint: 'Исходный вес · ' + info.rest, cls: 'rb-restore-weight' });
        reset.setAttribute('aria-label', 'Вернуть исходный вес · ' + info.label);
        const item = el('div', { class: 'rb-morph', 'data-rig-morph': info.id, title: info.id }, editor.node, reset);
        morphRows.set(info.id, { info, editor, item });
      }
      setChildren(morphList, [...morphRows.values()].map(({ item }) => item));
      morphList.hidden = !morphRows.size;
    }
    if (!morphRows.size) return;
    const morphs = pose.snapshot().morphs;
    for (const { info, editor, item } of morphRows.values()) {
      item.setAttribute('aria-current', String(info.id === selected));
      editor.sync(morphInputs(info, morphs, info.label));
    }
    if (selected !== revealedMorph?.dataset.rigMorph) revealedMorph = null;
    revealMorph();
  }
  function selectionInputs() {
    const h = current(), channelInfo = pose && available().find(c => c.id === selected);
    if (!channelInfo) return null;
    const id = selected, activePose = pose, mode = channelInfo.mode, frozen = root.classList.contains('is-frozen');
    if (mode === 'morph') return morphInputs(channelInfo, pose.snapshot().morphs);
    let values, scale, label, axes, write, disabled = frozen;
    const ikRotation = mode === 'ik' && turn;
    if (mode === 'fk' || ikRotation) {
      const rotation = new T.Quaternion().fromArray(ikRotation ? h.rotation : pose.localRotation(id));
      const angles = new T.Euler().setFromQuaternion(rotation, 'XYZ');
      // Avoid displaying quaternion round-off such as −1e−15° on untouched axes.
      values = [angles.x, angles.y, angles.z].map(T.MathUtils.radToDeg)
        .map(degrees => Math.abs(degrees) < 1e-10 ? 0 : degrees);
      scale = [[-180, 180, .1], [-90, 90, .1], [-180, 180, .1]];
      const name = ikRotation ? 'IK' : 'FK';
      label = ikRotation ? 'Поворот цели XYZ в сцене, °' : 'Локальный поворот XYZ от исходной позы, °';
      axes = ['X', 'Y', 'Z'].map(a => [a.toLowerCase(), a, `Ползунок ${a} ${name}`, `Поворот ${a} ${name}`]);
      const pin = ikRotation ? h.pin : points.find(p => p.id === h.limb)?.pin;
      disabled ||= Boolean(pin?.orientation || !ikRotation && pin?.position);
      write = v => {
        const q = new T.Quaternion().setFromEuler(new T.Euler(...v.map(T.MathUtils.degToRad), 'XYZ')).toArray();
        return ikRotation ? activePose.rotate(id, q) : activePose.rotateLocal(id, q);
      };
    } else {
      const isIK = mode === 'ik', target = isIK ? 'цели' : 'таза';
      const origin = isIK ? perf.bones[h.indices[0]].getWorldPosition(new T.Vector3()) : perf.restWorld[h.bone];
      const span = isIK ? h.limits.lengths.reduce((sum, length) => sum + length, 0) : perf.height;
      values = h.position;
      scale = origin.toArray().map(center => [center - span, center + span, span / 500]);
      label = `Положение ${target} XYZ в сцене, ед. модели`;
      axes = ['X', 'Y', 'Z'].map(a => [a.toLowerCase(), a, `Ползунок ${a} ${target}`, `Координата ${a} ${target}`]);
      disabled ||= isIK && h.pin.position;
      write = v => activePose.move(id, v);
    }
    return { id, pose, mode: ikRotation ? 'rotation' : mode, name: channelInfo.label, label, axes, values, scale, disabled, write: (v, moving) => {
      if (pose === activePose && id === selected && !root.classList.contains('is-frozen')) change(write(v), moving);
    } };
  }
  function syncInputs() {
    const selectedChannel = current() || (pose && available().find(c => c.id === selected));
    axisInputs.sync(selectedChannel?.mode === 'morph' ? null : selectionInputs());
    syncMorphInputs();
  }
  function togglePin(id, key) {
    finishInputs(); view.finish();
    const h = points.find(a => a.id === id);
    if (h?.mode === 'ik') change(pose.pin(id, { [key]: !h.pin[key] }));
  }
  function paintChannel() {
    const h = current(), channelInfo = available().find(c => c.id === selected);
    chains?.sync(selected, points);
    if (undo) undo.disabled = !pose.canUndo;
    if (redo) redo.disabled = !pose.canRedo;
    syncInputs();
    if (!channelInfo) { setChildren(channel, text('Нет применимых каналов.')); setChildren(channelDetails); return; }
    const isMorph = channelInfo.mode === 'morph';
    const name = isMorph ? 'Каналы лица' : channelInfo.label;
    const mode = el('span', { class: 'rb-mode' }, modes[channelInfo.mode]);
    setChildren(channel, row(el('h2', {}, name), mode),
      text(channelInfo.controlName || channelInfo.bones?.join(' → ') || selected, 'rb-muted'));
    const items = [];
    if (isMorph) {
      items.push(text(h ? 'Тяни за дугу на лице или задай вес ползунком.' : 'У этой формы нет рукоятки. Задай вес ползунком.', 'rb-muted'));
    } else if (h?.mode === 'ik') {
      function tool(on) {
        finishInputs(); view.finish(); turn = on; paintChannel(); view.sync();
      }
      channel.append(div('rb-pair', modeButton('move', 'Тянуть', !turn, () => tool(false), 'hand'),
        modeButton('turn', 'Повернуть', turn, () => tool(true), 'turn')));
      const toggle = (id, label) => modeButton(id, label, h.pin[id], () => togglePin(h.id, id));
      items.push(row(text('Закрепить', 'rb-muted'), toggle('position', 'Положение'), toggle('orientation', 'Поворот')));
      if (channelInfo.limits) items.push(text(`Ось сгиба · ${channelInfo.limits.hinge.map(n => n.toFixed(2)).join('  ')}`, 'rb-muted'));
    } else if (h?.mode === 'fk') {
      const pin = points.find(p => p.id === h.limb)?.pin;
      if (pin?.position || pin?.orientation) items.push(text('Сними закрепления цепи перед поворотом FK.', 'rb-warn'));
    } else items.push(text('Закрепи опоры и потяни таз вниз.', 'rb-muted'));
    setChildren(channelDetails, items);
  }
  function paintResults() {
    const name = perf?.names[boneIndex()];
    setChildren(result, pose ? block(row(el('h3', {}, 'Деформация'), text('GLB · Three.js', 'rb-ok')),
      field('Поверхность', selectInput('Поверхность', maps, map, setMap)),
      field('Кость для замера и карты весов', selectInput('Кость для замера', [
        { id: '', label: 'По рукоятке' + (probe === null && name ? ' · ' + name : '') },
        ...perf.names.map((label, id) => ({ id: String(id), label: label || '№ ' + id })),
      ], probe === null ? '' : String(probe), id => {
        probe = id === '' ? null : Number(id); results = []; refreshMap(); paintResults();
      })),
      press('Проверить вершины', () => { results = diagnostics.measure(boneIndex()); paintResults(); }, { icon: 'ruler' }),
      results.length ? div('rb-measurements', results.map(line => text(line)))
        : text('Длины звеньев сохранены. Авторские пределы углов не подтверждены.', 'rb-muted')) : null);
  }
  function paintTools(p) {
    const channels = available();
    chains = rigChains({ el, press, channels, face, choose: select, pin: togglePin });
    pick = selectInput('Контроллер', channels.map(c => ({ id: c.id, label: modes[c.mode] + ' · ' + c.label })), selected, select);
    const pin = p.presets.find(v => v.id === 'support');
    const presets = p.presets.filter(v => !['rest', 'support'].includes(v.id));
    const preset = selectInput('Пробная поза', presets, presets[0]?.id, () => {});
    const filter = ['all', 'area', 'one'].map((key, index) => press(['Все', 'Область', 'Выбор'][index], () => {
      scope = key; filter.forEach((b, i) => b.setAttribute('aria-pressed', String(i === index))); view.sync();
    }, { active: scope === key, hint: ['Основные рукоятки', 'Рукоятки выбранной области', 'Только выбранная рукоятка'][index] }));
    setChildren(controls, block(div('rb-pair',
      modeButton('body', 'Тело', !face, () => switchArea(false), 'body'),
      modeButton('face', 'Лицо', face, () => switchArea(true), 'face')),
      text(`${kinds[p.kind] || p.kind} · ${perf.bones.length} ${plural(perf.bones.length, 'кость', 'кости', 'костей')}`, 'rb-muted'),
      reference ? text('Для сравнения применены настройки исходной ревизии.', 'rb-warn') : null,
      (face ? p.unavailable : p.bodyUnavailable).map(s => text(s, 'rb-warn'))),
      channels.length ? block(el('h3', {}, face ? 'Области лица' : 'Выбор цепи'), chains.tree, pick,
        text('Рукоятки на модели', 'rb-muted'), div('rb-filter', filter)) : null,
      chains.support ? block(el('h3', {}, 'Фиксация опор'), chains.support,
        pin ? press(pin.label, () => change(pose.preset(pin.id)), { icon: 'pin' }) : null) : null,
      !face && presets.length ? block(el('h3', {}, 'Позы'),
        div('rb-preset', preset, press('Применить', () => change(pose.preset(preset.value))))) : null);
  }
  function paint() {
    files();
    if (!pose) {
      for (const part of [controls, channel, channelDetails, result, action, native, cameras]) setChildren(part);
      syncInputs();
      setChildren(floater, text('Выбери модель с костями и весами. Клип не нужен.'));
      return;
    }
    paintTools(pose.profile);
    function toggle(label, icon, active, apply) {
      return press(label, event => {
        const on = event.currentTarget.getAttribute('aria-pressed') !== 'true';
        event.currentTarget.setAttribute('aria-pressed', String(on)); apply(on); draw();
      }, { active, icon });
    }
    setChildren(cameras, row([['free', '3D'], ['front', 'Спереди'], ['side', 'Сбоку'], ['top', 'Сверху']].map(([id, name]) =>
      press(name, () => view.frame(id)))),
      row(toggle('Кости', 'bone', skeleton, on => { skeleton = on; }),
        toggle('Сетка', 'four', grid, on => { grid = on; })));
    undo = press('Отменить', () => change(pose.undo()), { icon: 'undo' });
    redo = press('Повторить', () => change(pose.redo()), { icon: 'redo' });
    setChildren(action, row(undo, redo, press('Сбросить', () => change(pose.reset()), { icon: 'turn' })),
      task, press('Заморозить позу', review.freeze, { cls: 'is-main', icon: 'frame', disabled: !B.file?.sha256 }));
    paintChannel(); paintResults();
  }

  async function take() {
    finishInputs();
    view.finish();
    if (!pose || !B.file?.sha256 || !fingerprint) throw Error('Для снимка нужен загруженный GLB проекта.');
    view.sync(); draw();
    const camera = view.snapshot(), file = B.file;
    const inputs = selectionInputs();
    const zoneValues = inputs ? { name: inputs.name, label: inputs.label,
      axes: inputs.axes.map((axis, i) => [axis[1], inputs.values[i]]),
      ranges: inputs.scale.map(([min, max]) => [min, max]) } : null;
    const snapshot = { schema: 'rig-bench/1', resource: resource.snapshot(), portable_checks: check?.checks, camera, zone: selected, face, map, skeleton, grid, scope, turn, pose: pose.snapshot(),
      rig: { fingerprint, backend: pose.profile.backend, kind: pose.profile.kind, rules: boundRules,
        calibration: pose.profile.calibration || null, calibrationSource: reference || file.sha256 },
      evaluation: 'portable', model: { key: file.key, sha256: file.sha256 }, measurements: results, probe, zoneValues,
      residuals: Object.fromEntries(points.filter(h => h.mode === 'ik').map(h => [h.id, h.residual])),
      morphValues: Object.fromEntries([...perf.shapes].map(([name, list]) =>
        [name, list.map(({ mesh, index }) => mesh.morphTargetInfluences[index])])),
      transforms: perf.bones.map(b => [b.position.toArray(), b.quaternion.toArray(), b.scale.toArray()]) };
    return { task_id: task.value.trim() || undefined, item_key: file.key, expected_sha256: file.sha256, snapshot, picture: view.capture(camera.aspect) };
  }
  async function replay(rev, valid) {
    const snap = rev.snapshot;
    if (B.dirty && B.file?.sha256 !== rev.sha256) throw Error('Сначала сохрани правки движения.');
    if (B.file?.sha256 !== rev.sha256) {
      if (!await load({ ...split(rev.artifact_key), clean: true })) throw Error('Архив модели недоступен.');
      await ready;
    }
    if (!valid()) return;
    if (!pose || B.file.sha256 !== rev.sha256) throw Error('Не совпала ревизия модели.');
    const initial = snap.model.sha256 === rev.sha256;
    const rules = initial ? snap.rig.rules : rulesOf(rev.rig_rules);
    const baseline = !initial && snap.rig.calibration ? snap.rig.calibrationSource : null;
    if (JSON.stringify(rules, stable) !== JSON.stringify(snap.rig.rules, stable)) throw Error('Изменились правила коррекции. Нужна новая привязка.');
    if (baseline !== reference || JSON.stringify(boundRules, stable) !== JSON.stringify(rules, stable)) {
      await bind(B.file, rules, baseline);
      if (!valid()) return;
    }
    if (fingerprint !== snap.rig.fingerprint) throw Error('Не совпали кости, формы или правила. Нужна новая привязка.');
    const restored = pose.restore(snap.pose);
    if (!restored.ok) throw Error(restored.reason);
    face = snap.face; selected = snap.zone; skeleton = snap.skeleton; scope = snap.scope || 'all';
    grid = snap.grid === true; turn = snap.turn === true;
    probe = snap.probe ?? null;
    view.restore(snap.camera); setMap(snap.map); change(); paint(); draw();
    return { expected_sha256: rev.sha256, rig_fingerprint: fingerprint, picture: view.capture(snap.camera.aspect) };
  }
  function anchor([x, y], rev) {
    const s = rev.snapshot;
    if (!pose || rev.sha256 !== B.file.sha256 || fingerprint !== s.rig.fingerprint
        || JSON.stringify(pose.snapshot(), stable) !== JSON.stringify(s.pose, stable)) return {};
    // The marker is in the saved camera's coordinates even after a window resize.
    const camera = view.savedCamera(s.camera);
    const hit = hitAt({ camera, el: { getBoundingClientRect: () => ({ left: 0, top: 0, width: 1, height: 1 }) } }, x, y);
    return hit && perf.bones[hit.bone] ? { mesh: hit.mesh, bone: perf.names[hit.bone], at: hit.point.toArray(), local: perf.bones[hit.bone].worldToLocal(hit.point.clone()).toArray() } : {};
  }
  function detach() {
    finishInputs();
    version++;
    if (floor && floor.slot.grid === floor.grid) {
      floor.stage.layFloor(floor.x, floor.z, floor.near, floor.moves);
    }
    floor = null;
    for (const [object, was] of visibility) object.visible = was;
    visibility.clear();
    diagnostics?.dispose(); diagnostics = null;
    check = null; automatic.hidden = true; setChildren(automatic);
    pose = perf = fingerprint = reference = boundRules = null; points = results = [];
    chains = pick = null;
    syncInputs();
    view.clear();
  }
  async function attach(file, performer) {
    if (!file?.skinned) { paint(); return; }
    await file.rulesReady;
    if (!opened || performer !== B.perf || file !== B.file) return;
    perf = performer;
    await bind(file, rulesOf(file.rules));
  }
  async function bind(file, rules, baseline = null) {
    finishInputs();
    diagnostics?.dispose();
    reference = baseline; boundRules = rules;
    perf.setCorrectives(rules);
    pose = createRigPose(T, perf, { assetSha256: file.sha256, referenceSha256: reference });
    const mine = pose;
    try {
      check = autoCheckRig(pose, perf);
    } catch (e) {
      check = { status: 'warning', summary: 'Автопроверка недоступна', lines: [e.message || String(e)] };
    }
    automatic.hidden = false;
    setChildren(automatic, el('summary', {}, check.summary + (check.status === 'warning' ? ' · есть замечания' : '')), check.lines.map(line => text(line, 'rb-muted')),
      check.status === 'warning' ? text('Проверь замечания на модели.', 'rb-warn') : null);
    diagnostics = createRigDiagnostics(T, perf);
    points = pose.handles(); face = turn = false; scope = 'all'; probe = null;
    selected = available().find(c => c.id === 'hips')?.id || available()[0]?.id || '';
    view.mount(); setMap(''); view.frame(); paint(); change(); nativeReport();
    const key = JSON.stringify([pose.profile.fingerprint, rules], stable);
    const sha = file.sha256 && await digest(new TextEncoder().encode(key));
    if (mine === pose) fingerprint = sha;
  }
  function open() {
    if (!opened) {
      opened = true; previousMap = look.state.map; look.halt(); root.hidden = false;
      if (!B.file?.skinned) root.dataset.panel = 'left';
      review.refresh();
    }
    view.mount(); stage().fit();
    if (perf !== B.perf || !pose) ready = attach(B.file, B.perf).catch(reportError);
    else { pose.apply(); paint(); }
  }
  function draw() {
    if (!opened) return;
    const s = stage();
    const slot = s.slots[0];
    if (slot.grid && floor?.grid !== slot.grid) {
      // The clip workspace can leave a moving floor centred on the runner.
      // In the rig the reference frame is fixed at the model origin.
      const { x, z } = slot.grid.position;
      const offset = slot.lines?.material.uniforms.mid.value;
      floor = { stage: s, slot, grid: slot.grid, x, z, moves: Boolean(slot.moves),
        near: [x + (offset?.x || 0), z + (offset?.y || 0)] };
      for (const helper of [slot.grid, slot.axes]) if (helper) visibility.set(helper, helper.visible);
      s.layFloor();
    }
    s.skeleton = skeleton;
    for (const helper of [...slot.helpers.children, B.ghost?.root]) {
      if (!helper || helper === slot.skeleton) continue;
      if (!visibility.has(helper)) visibility.set(helper, helper.visible);
      helper.visible = helper === slot.grid && grid;
    }
  }
  function close(reset = false) {
    if (!opened && !reset) return;
    if (opened) {
      finishInputs();
      view.finish();
      stage().skeleton = false;
      if (B.perf) { setMap(''); B.perf.setCorrectives(B.file.rules || null); B.perf.pose(B.t, B.doc, B.sources); look.state.map = previousMap; look.dress(); }
    }
    opened = false; root.hidden = true;
    review.leave(true); dropCandidate(); picker.release(); seats.release(); detach(); report(''); root.dataset.panel = '';
    task.value = '';
    if (reset) { picker.reset(); seats.forget(); source.dataset.key = ''; skeleton = false; grid = true; setChildren(native); }
  }
  return { open, openCard: resource.open, draw, close, files, detach, stand: () => pose?.apply() };
}
