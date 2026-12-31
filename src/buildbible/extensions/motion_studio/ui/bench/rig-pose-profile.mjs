import { along, hingeOf } from './anatomy.mjs';
import { common } from './facelang.mjs';
import { shapeTitle } from './faces.mjs';
import { readName } from './rig.mjs';
import { arpBinding } from './rig-pose-arp.mjs';

const FACE_SHAPE = /^(blink|eye|squint|brow|jaw|mouth|lip|look|smile|frown|cheek|nose|tongue)/i;
const FACE_CORRECTIVE = /(?:_fix$|corrective|(?:^|_)hold_|(?:^|_)\d{2,3}(?:_|$))/i;
const DIRECTION_HANDLES = new Set(['jawOpen', 'mouthSmileLeft', 'mouthSmileRight', 'eyeBlinkLeft', 'eyeBlinkRight',
  'browOuterUpLeft', 'browOuterUpRight', 'browInnerUp', 'mouthFunnel']);
const ANIMAL_HANDLES = /^(?:Mouth_O|Brow_Up|Smile_[LR]|BrowRidge_Up_[LR])$/i;
const faceTitles = { Smile: 'Улыбка', Frown: 'Угол рта вниз', Mouth_O: 'Рот буквой О',
  Brow_Up: 'Брови вверх', BrowRidge_Up: 'Надбровье вверх', BrowRidge_Down: 'Надбровье вниз' };
function faceLabel(name) {
  const base = name.replace(/_[LR]$/, '');
  if (!Object.hasOwn(faceTitles, base)) return shapeTitle(name);
  return faceTitles[base] + (base === name ? '' : name.endsWith('_L') ? ', лево' : ', право');
}
const HELPERS = /\b(twist|helper|corrective|mch|org|aux|reference|ref|tweak|end)\b/;

function areaOf(name) {
  if (/brow/i.test(name)) return 'brow';
  if (/blink|squint|wide|lid/i.test(name)) return 'lid';
  if (/eye|look/i.test(name)) return 'gaze';
  if (/jaw/i.test(name)) return 'jaw';
  if (/mouth|lip|smile|frown/i.test(name)) return 'lip';
  return 'face';
}

function digest(value) {
  // A local structural compatibility tag. Revision attestation belongs to the
  // imported asset's SHA-256, which the review service records separately.
  const text = JSON.stringify(value);
  let a = 0x811c9dc5, b = 0x9e3779b9;
  for (let i = 0; i < text.length; i++) {
    a = Math.imul(a ^ text.charCodeAt(i), 0x01000193);
    b = Math.imul(b ^ text.charCodeAt(i), 0x85ebca6b);
  }
  return `rig-pose-1-${(a >>> 0).toString(16).padStart(8, '0')}${(b >>> 0).toString(16).padStart(8, '0')}`;
}

export function rigPoseProfile(T, perf, provenance) {
  const { bones, names, rest, restWorld, parentOf, rig } = perf;
  const descends = (from, to) => {
    for (let i = parentOf[to]; i >= 0; i = parentOf[i]) if (i === from) return true;
    return false;
  };
  const has = (i) => i >= 0 && Boolean(bones[i]?.parent);
  const unique = i => names.indexOf(names[i]) === i && names.lastIndexOf(names[i]) === i;
  const bind = [];
  const knownSkins = new Set();
  perf.root.traverse(mesh => {
    if (!mesh.isSkinnedMesh || knownSkins.has(mesh.skeleton)) return;
    knownSkins.add(mesh.skeleton);
    bind.push(mesh.skeleton.boneInverses.map((m, i) => [mesh.skeleton.bones[i].name, m.toArray()]));
  });
  const structure = [names.map((name, i) => [name, parentOf[i], rest[i].p.toArray(), rest[i].q.toArray(), rest[i].s.toArray()]), bind];
  const hasArpControls = names.some(n => /^c_hand_ik\.[lr]$/i.test(n)) && names.some(n => /^c_root_master\./i.test(n));
  const arp = hasArpControls ? arpBinding(perf, descends, digest(structure), provenance) : null;
  const rigify = !arp && Object.entries(rig.limbs).some(([id, l]) =>
    /^DEF-/.test(names[l.end]) && /^(arm|leg)[LR]$/.test(id) && perf.byName.has(`${l.kind === 'arm' ? 'hand' : 'foot'}_ik.${l.side}`));
  const candidates = arp?.limbs ?? (hasArpControls ? {} : rig.limbs);
  const hips = arp?.hips ?? (hasArpControls ? -1 : rig.hips);
  const controls = new Map(), face = [], unavailable = [], bodyUnavailable = [];
  const part = id => rig.parts.find(p => p.id === id);
  const add = (id, label, mode, indices, more = {}) => {
    if (!indices.every(i => has(i) && unique(i))) return null;
    const c = { id, label, mode, kind: more.kind || mode, indices, bones: indices.map(i => names[i]), bone: indices.at(-1), pin: mode === 'ik', ...more };
    controls.set(id, c);
    return c;
  };
  if (has(hips)) add('hips', 'Таз', 'translate', [hips], { kind: 'body' });
  if (hasArpControls && !arp) bodyUnavailable.push('Неполная схема контроллеров Auto-Rig Pro');
  if (arp && !arp.calibration) bodyUnavailable.push('Нет подтверждённых параметров встроенного профиля твиста и вспомогательных костей для этой версии. Применяются правила, приложенные к модели, если они есть.');

  for (const [id, l] of Object.entries(candidates)) {
    const { upper, lower, end } = l, indices = [upper, lower, end];
    if (!indices.every(has) || !descends(upper, lower) || !descends(lower, end)) continue;
    const lengths = [restWorld[lower].distanceTo(restWorld[upper]), restWorld[end].distanceTo(restWorld[lower])];
    // A non-uniform inherited scale turns rotations into shears and invalidates
    // the existing two-segment solver's assumption of fixed world lengths.
    const scaleOK = indices.every(i => {
      const { x, y, z } = bones[i].getWorldScale(new T.Vector3());
      return x > 0 && Math.max(Math.abs(x - y), Math.abs(x - z)) <= x * 1e-4;
    });
    if (!scaleOK || lengths.some(x => x < 1e-7)) {
      unavailable.push(`${part(id)?.title || id}: некорректный масштаб или длина звена`);
      continue;
    }
    const label = part(id)?.title || id;
    const rigifyControl = rigify && /^DEF-/.test(names[end]) ? perf.byName.get(`${l.kind === 'arm' ? 'hand' : 'foot'}_ik.${l.side}`) : undefined;
    const control = l.control ?? rigifyControl ?? end;
    // Use the authored pole where the mechanism supplies one. Otherwise reuse
    // the imported rig's rest geometry and the existing limb solver's axis.
    if (l.pole !== undefined) {
      const up = restWorld[lower].clone().sub(restWorld[upper]).normalize();
      const axis = restWorld[l.pole].clone().sub(restWorld[upper]).cross(up).normalize();
      if (axis.lengthSq() > 0.9) {
        (perf._hinge ??= new Map()).set(l, axis.applyQuaternion(perf.restTurn[upper].clone().invert()));
      }
    }
    const hinge = hingeOf(T, perf, l).applyQuaternion(perf.restTurn[upper].clone().invert()).toArray();
    const limits = { lengths, hinge, space: 'upper-local', jointAngles: 'unknown', stretch: false };
    add(id, label, 'ik', indices, { kind: l.kind, l, control, controlName: names[control], poleName: names[l.pole] ?? null,
      limits, stands: Boolean(l.stands), axes: indices.map(i => along(T, perf, i).toArray()) });
    indices.forEach((i, k) => add(`fk:${names[i]}`, `${label} · ${['верхнее звено', 'нижнее звено', 'конец'][k]}`,
      'fk', [i], { kind: l.kind, limb: id, axes: [along(T, perf, i).toArray()] }));
  }

  const headChain = arp ? [arp.neck, arp.head] : perf.headChain.filter(i => !HELPERS.test(readName(names[i]).words));
  const head = headChain.at(-1) ?? -1;
  if (has(head)) add('head', 'Голова', 'fk', [head], { kind: 'head', axes: [along(T, perf, head).toArray()] });
  const extra = ['tail', 'ears', 'whiskers', 'hair', 'cloth', 'wingL', 'wingR'];
  for (const id of extra) {
    const p = part(id);
    for (const i of p?.bones || []) if (!HELPERS.test(readName(names[i]).words)) {
      add(`fk:${names[i]}`, `${p.title} · ${names[i]}`, 'fk', [i], { kind: id, axes: [along(T, perf, i).toArray()] });
    }
  }
  for (const i of headChain.slice(0, -1)) if (has(i)) add(`fk:${names[i]}`, `Шея · ${names[i]}`, 'fk', [i], { kind: 'head', axes: [along(T, perf, i).toArray()] });

  for (const [name, shapes] of perf.shapes) {
    const channel = common(name);
    if (perf.between.has(name) || FACE_CORRECTIVE.test(name) || !(channel || FACE_SHAPE.test(name))) continue;
    const area = areaOf(channel || name);
    const label = faceLabel(channel || name);
    face.push({ id: name, label, kind: 'face', mode: 'morph', region: 'face', area, bone: head,
      min: 0, max: 1, rest: shapes[0].rest, drag: DIRECTION_HANDLES.has(channel) || ANIMAL_HANDLES.test(name) });
  }
  const faceAreas = new Set(face.map(c => c.area));
  for (const i of part('face')?.bones || []) {
    const { words } = readName(names[i]);
    const area = areaOf(words);
    if (!['jaw', 'lip', 'lid', 'brow'].includes(area) || faceAreas.has(area) || HELPERS.test(words)) continue;
    const c = add(`fk:${names[i]}`, names[i], 'fk', [i], { kind: 'face', area, region: 'face', axes: [along(T, perf, i).toArray()] });
    if (c) face.push(c);
  }
  for (const [area, label] of [['jaw', 'Челюсть'], ['lip', 'Губы'], ['lid', 'Веки'], ['brow', 'Брови']]) {
    if (!face.some(c => c.area === area)) unavailable.push(`${label}: нет канала`);
  }
  const limbs = [...controls.values()].filter(c => c.mode === 'ik');
  const pairedLegs = controls.has('legL') && controls.has('legR') && !perf.onFour;
  const forward = new T.Vector3();
  if (pairedLegs) for (const id of ['legL', 'legR']) {
    const c = controls.get(id);
    if (has(c.l.toe)) forward.add(restWorld[c.l.toe].clone().sub(restWorld[c.bone]).setY(0));
  }
  const forwardKnown = forward.lengthSq() > 1e-10;
  if (forwardKnown) forward.normalize();
  // The animation importer sees ARP reference branches as fingers. The bench
  // supplies the bound controller paths to the same existing curl routine
  // while leaving the performer's ordinary retargeting profile alone.
  const hands = arp ? Object.create(perf) : perf;
  if (arp) {
    hands.rig = { ...rig, limbs: arp.limbs, fingers: arp.fingers };
    hands.fingerAxes = hands._fingerAxes();
  }
  const gripSides = ['L', 'R'].filter(s => {
    const arm = controls.get(`arm${s}`), fingers = hands.rig.fingers[s];
    return !perf.onFour && arm && arm.bone === hands.rig.limbs[`arm${s}`]?.end && Boolean(fingers.thumb) &&
      Object.entries(fingers).filter(([, chain]) => chain.some(i => descends(arm.bone, i) && hands.fingerAxes.get(i)?.curl.lengthSq() > 0.9)).length >= 3;
  });
  const digitNames = { thumb: 'Большой', index: 'Указательный', middle: 'Средний', ring: 'Безымянный', pinky: 'Мизинец' };
  for (const side of ['L', 'R']) {
    const arm = controls.get('arm' + side);
    if (!arm || perf.onFour) continue;
    for (const [digit, chain] of Object.entries(hands.rig.fingers[side])) {
      chain.forEach((i, index) => {
        const axis = hands.fingerAxes.get(i);
        if (!axis || axis.last || !descends(arm.bone, i) || HELPERS.test(readName(names[i]).words)) return;
        const label = (side === 'L' ? 'Левая кисть' : 'Правая кисть') + ' · ' + (digitNames[digit] || digit) + ' ' + (index + 1);
        add('fk:' + names[i], label, 'fk', [i], { kind: 'finger', side, digit, area: arm.id,
          axes: [axis.curl.toArray(), axis.fan.toArray()] });
      });
    }
  }
  const kind = arp?.kind ?? (perf.onFour ? 'quadruped' : limbs.some(c => c.kind === 'leg') ? (part('tail') ? 'tailed-biped' : 'biped') : 'other');
  const family = arp?.kind ?? (rigify ? 'rigify' : 'exchange');
  const calibration = arp?.calibration?.id ?? null;
  const fingerprint = digest([family, ...structure, calibration,
    [...perf.shapes].map(([n, list]) => [n, list.map(s => s.rest)]).sort(([a], [b]) => a.localeCompare(b)),
    [...controls.values()].map(c => [c.id, c.indices, c.control, c.limits]), perf.laws ? [...perf.laws.names].sort() : []]);
  const chains = [...controls.values()].map(({ l, ...info }) => info);
  return { controls, arp, gripSides, hands, forward, profile: { fingerprint, kind, family, backend: arp ? 'portable-arp' : rigify ? 'portable-rigify' : 'portable', skinned: perf.skinned,
    chains, face, unavailable, bodyUnavailable, calibration, calibrationSource: arp?.calibration?.source ?? null,
    native: arp || rigify ? 'requires-dcc' : 'unknown',
    presets: [{ id: 'rest', label: 'Исходная поза' }, ...(limbs.some(c => c.stands) && has(hips) ? [
      { id: 'support', label: 'Закрепить опоры' }, { id: 'squat', label: 'Опустить таз' },
    ] : []), ...(pairedLegs ? [{ id: 'split', label: 'Поднять ноги в стороны' }] : []),
    ...(forwardKnown ? [{ id: 'stepL', label: 'Высокий шаг левой' }, { id: 'stepR', label: 'Высокий шаг правой' },
      ...(has(hips) ? [{ id: 'long-split', label: 'Продольный шпагат' }] : [])] : []),
    ...gripSides.map(s => ({ id: `grip${s}`, label: `Хват ${s === 'L' ? 'левой' : 'правой'} кистью` }))] } };
}
