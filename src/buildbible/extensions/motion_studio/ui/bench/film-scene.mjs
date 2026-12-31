// The same local three.js and rig vocabulary as the animation bench. No wall-clock playback.
import * as T from '/vendor/three/three.module.js';
import { GLTFLoader } from '/vendor/three/loaders/GLTFLoader.js';
import { describeRig } from './rig.mjs';
import { faceInside } from './faces.mjs';
import { byKeys, shapeKey } from './facelang.mjs';
import { faceSpotOf } from './facespot.mjs';
import { motionMetrics } from './film-motion.mjs';
import { timeline } from './film-time.mjs';
import { FOV, fit, hazeAt, lookedAt, putOn, takeAt, wayOf } from './film-camera.mjs';
import { lighting } from './film-light.mjs';

const vec = (...args) => new T.Vector3(...args);
const morph = t => t.name.endsWith('.morphTargetInfluences');

async function load(data, name) {
  const mgr = new T.LoadingManager(), failed = [];
  mgr.onError = () => failed.push(true);
  mgr.setURLModifier(url => {
    if (!url.startsWith('blob:') && !url.startsWith('data:')) throw Error('Упакуйте внешние файлы внутрь GLB.');
    return url;
  });
  const { scene: model, animations } = await new GLTFLoader(mgr).parseAsync(data, '');
  if (failed.length) throw Error('Не удалось прочитать встроенные текстуры.');
  const meshes = [], bones = [], indices = new Map();
  model.traverseVisible(o => {
    if (o.isLight || o.isCamera) o.visible = false;
    if (o.isBone) { indices.set(o, bones.length); bones.push(o); }
    if (!o.isMesh || !o.geometry.attributes.position?.count || !o.material.visible) return;
    o.frustumCulled = false;
    o.castShadow = o.receiveShadow = true;
    meshes.push(o);
  });
  if (!meshes.length) throw Error('В клипе только скелет. Сначала перенесите движение на персонажа с сеткой и выберите GLB.');
  const clip = name ? animations.find(a => a.name === name) : animations[0];
  if (!clip?.tracks.length) throw Error(name ? 'В GLB нет выбранного клипа.' : 'В GLB нет анимации.');
  // A file can contain different performances of the same length. Never mix them by duration.

  const face = faceInside(model);
  const direct = new Set(clip.tracks.filter(morph).map(t => t.name.slice(0, -'.morphTargetInfluences'.length)));
  const controls = [];
  if (face) {
    for (const mesh of meshes) {
      if (!mesh.morphTargetDictionary || direct.has(mesh.name) || direct.has(mesh.uuid)) continue;
      const keys = byKeys(Object.keys(mesh.morphTargetDictionary));
      face.channels.forEach((name, j) => {
        for (const key of keys.get(shapeKey(name)) || []) {
          controls.push({ values: mesh.morphTargetInfluences, index: mesh.morphTargetDictionary[key], j });
        }
      });
    }
  }
  const origin = clip.tracks.reduce((t, a) => Math.min(t, a.times[0]), Infinity);
  const mixer = new T.AnimationMixer(model), action = mixer.clipAction(clip);
  action.setLoop(T.LoopOnce, 1);
  action.clampWhenFinished = true;
  action.play();
  const rig = describeRig(bones.map(b => ({ name: b.name, parent: indices.get(b.parent) ?? -1 })));
  const head = bones.find(b => /^(?:.*[:_.])?head[._]?x?$/i.test(b.name))
    || bones.find((b, i) => rig.partOf[i] === 'head' && /head/i.test(b.name))
    || bones.find((b, i) => rig.partOf[i] === 'head');
  function seek(t) {
    action.paused = false;
    action.enabled = true;
    mixer.setTime(Math.min(t + origin, clip.duration));
    if (controls.length) {
      const t0 = Math.min(t * face.fps, face.n - 1), a = Math.floor(t0), b = Math.min(a + 1, face.n - 1);
      const n = face.channels.length;
      for (const { values, index, j } of controls) {
        values[index] = T.MathUtils.lerp(face.data[a * n + j], face.data[b * n + j], t0 - a);
      }
    }
    model.updateMatrixWorld(true);
    for (const mesh of meshes) mesh.skeleton?.update();
  }
  // Use the performer's opening direction. It can be a half-turn from the bind pose.
  // Keep the same axis even when a later segment starts with a spin or a floor pose.
  seek(0);
  const named = pattern => bones.find(b => pattern.test(b.name));
  // where the face is, by the shapes that move it: a head of any size is taken whole
  const shapes = new Map();
  for (const mesh of meshes) for (const [name, index] of Object.entries(mesh.morphTargetDictionary || {})) shapes.set(name, [...(shapes.get(name) || []), { mesh, index }]);
  const keys = byKeys([...shapes.keys()]), found = faceSpotOf(T, model, bones, key => (keys.get(shapeKey(key)) || []).flatMap(name => shapes.get(name)));
  const spot = found && { bone: bones[found.bone], at: found.at, size: found.size };
  const joints = { hip: bones[rig.hips] || named(/^root[_.]?x$/i), head };
  for (const side of ['L','R']) {
    const leg = rig.limbs['leg' + side], arm = rig.limbs['arm' + side];
    const bySide = word => named(new RegExp('^' + word + '[_.]?' + side + '$', 'i'));
    joints['foot' + side] = bones[leg?.end] || bySide('foot');
    joints['knee' + side] = bones[leg?.lower] || bySide('leg_stretch');
    joints['toe' + side] = bones[leg?.toe] || bySide('toes_01');
    joints['hand' + side] = bones[arm?.end] || bySide('hand');
  }
  const markers = Object.entries(joints).filter(([, bone]) => bone);
  const sample = inverse => Object.fromEntries(markers.map(([key, bone]) =>
    [key, bone.getWorldPosition(vec()).applyMatrix4(inverse).toArray()]));
  const { heading, facing, found: shoulders } = lookedAt(T, bones, rig);
  return { model, meshes, head, spot, seek, sample, facing, length: clip.duration - origin,
    details: { clip: clip.name, bones: bones.length, meshes: meshes.length, morph_tracks: direct.size,
      face_bindings: controls.length, face_unmapped: !!face && !controls.length && !direct.size,
      front_degrees: T.MathUtils.radToDeg(heading), head: head?.name || '', automatic_front: shoulders } };
}

// Sample actual deformed vertices, including sleeves, hair and boots, before choosing a camera.
// Work on bounds only. The original transforms, floor contacts and skin weights stay in the GLB.
function poseBounds(meshes) {
  const bounds = new T.Box3(), q = vec();
  for (const m of meshes) {
    const n = m.geometry.attributes.position.count, step = Math.max(1, Math.floor(n / 1400));
    for (let i = 0; i < n; i += step) bounds.expandByPoint(m.getVertexPosition(i, q).applyMatrix4(m.matrixWorld));
  }
  if (bounds.isEmpty() || !Number.isFinite(bounds.getSize(q).length()) || q.length() < 1e-6) throw Error('Не удалось определить размеры персонажа.');
  return bounds;
}

export async function prepare(bytes, p, w, h) {
  const actor = await load(bytes, p.clip);
  const clock = timeline(p, actor.length);
  const scene = new T.Scene(), group = new T.Group();
  scene.add(group);
  group.add(actor.model);
  // every take is looked at before the first picture: what the camera holds, and the floor
  const way = wayOf(T, clock, i => {
    actor.seek(clock.source(i));
    const box = poseBounds(actor.meshes);
    const head = actor.head?.getWorldPosition(vec()) || box.getCenter(vec()).setY(T.MathUtils.lerp(box.min.y, box.max.y, .86));
    return { box, head, face: actor.spot ? actor.spot.bone.localToWorld(actor.spot.at.clone()) : head.clone() };
  }, actor.spot?.size);
  const inverse = new T.Matrix4();
  let take = null;
  const stand = to => {
    take = to;
    putOn(group, way, take);
    inverse.copy(group.matrixWorld).invert();
  };
  stand(way.takes[0]);
  const cam = new T.PerspectiveCamera(FOV, w / h, .015, 80);
  const r = new T.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  r.setSize(w, h, false);
  r.outputColorSpace = T.SRGBColorSpace;
  r.toneMapping = T.NeutralToneMapping;
  r.toneMappingExposure = 1.03;
  r.shadowMap.enabled = true;
  r.shadowMap.type = T.PCFSoftShadowMap;
  const draw = lighting(r, scene, cam, actor.meshes, p, w, h);
  const samples = [], haze = scene.fog?.density;
  window.finish = () => {
    const result = motionMetrics(samples, p.fps);
    if (actor.details.face_unmapped) result.warnings.push('Каналы мимики не совпали с формами модели. Проверьте раздел «Лицо».');
    if (!actor.spot && clock.shots.some(s => s.camera === 'face')) result.warnings.push('У модели нет форм лица. План «лицо» снят по грудь.');
    if (!actor.head && clock.shots.some(s => s.camera === 'close' || s.camera === 'face')) result.warnings.push('Голова не определена. Крупный план рассчитан по границам сетки.');
    if (!actor.details.automatic_front) result.warnings.push('Лицевая сторона не определена по плечам. Проверьте поворот камеры.');
    return result;
  };
  window.draw = ([i, bass]) => {
    const t = clock.time(i);
    if (takeAt(way, i) !== take) stand(takeAt(way, i));
    actor.seek(clock.source(i));
    samples.push(actor.sample(inverse));
    const distance = fit(T, cam, clock, way, actor.facing, i);
    if (haze) scene.fog.density = haze * hazeAt(distance);
    const pulse = p.accents.reduce((b, a) => b + .55 * Math.exp(-(((t - a) / .20) ** 2)), p.beat * bass * .68);
    const hold = p.eyes ? Math.min(.38, p.fade_s / 3) : 0;
    const phase = p.fade_s ? T.MathUtils.smoothstep(t + 1 / p.fps, clock.duration - p.fade_s, clock.duration - hold) : 0;
    draw(t, Math.min(2, pulse), phase);
    if (r.getContext().isContextLost()) throw Error('Потеряно соединение с видеокартой.');
    return r.domElement.toDataURL('image/png').split(',')[1];
  };
  return { ...actor.details, samples: way.takes.reduce((n, t) => n + t.smoothed.length, 0), source_length: actor.length, frames: clock.count,
    duration: clock.duration, sync: clock.sync, shots: clock.shots };
}
