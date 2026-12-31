// The same local three.js and rig vocabulary as the animation bench. No wall-clock playback.
import * as T from '/vendor/three/three.module.js';
import { GLTFLoader } from '/vendor/three/loaders/GLTFLoader.js';
import { describeRig } from './rig.mjs';
import { faceInside } from './faces.mjs';
import { byKeys, shapeKey } from './facelang.mjs';
import { motionMetrics } from './film-motion.mjs';
import { timeline } from './film-time.mjs';
import { lighting } from './film-light.mjs';

const vec = (...args) => new T.Vector3(...args);
const up = vec(0, 1, 0);
const rad = T.MathUtils.degToRad;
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
  const l = bones[rig.limbs.armL?.upper] || named(/^shoulder[_.]?l$/i);
  const r = bones[rig.limbs.armR?.upper] || named(/^shoulder[_.]?r$/i);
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
  const front = (l && r) ? l.getWorldPosition(vec()).sub(r.getWorldPosition(vec())).cross(up) : vec(0, 0, 1);
  // A small shoulder tilt is part of the dance, so leave a near-frontal camera straight.
  const heading = Math.atan2(front.x, front.z);
  const nearest = Math.round(heading * 2 / Math.PI) * Math.PI / 2;
  return { model, meshes, head, seek, sample, facing: Math.abs(heading - nearest) < .44 ? nearest : heading, length: clip.duration - origin,
    details: { clip: clip.name, bones: bones.length, meshes: meshes.length, morph_tracks: direct.size,
      face_bindings: controls.length, face_unmapped: !!face && !controls.length && !direct.size,
      front_degrees: T.MathUtils.radToDeg(heading), head: head?.name || '', automatic_front: !!(l && r) } };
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

function track(actor, clock, group) {
  const path = [], all = new T.Box3(), step = Math.max(1, Math.ceil(clock.count / 640), Math.floor(clock.count / (clock.duration * 10)));
  for (let i = 0; ; i = Math.min(clock.count - 1, i + step)) {
    actor.seek(clock.source(i));
    const box = poseBounds(actor.meshes);
    all.union(box);
    const head = actor.head?.getWorldPosition(vec()) || box.getCenter(vec()).setY(T.MathUtils.lerp(box.min.y, box.max.y, .86));
    path.push({ i, box, head });
    if (i === clock.count - 1) break;
  }
  const height = Math.max(...path.map(x => Math.max(...x.box.getSize(vec()).toArray())));
  const scale = 1.8 / height, center = all.getCenter(vec()).setY(all.min.y);
  group.scale.setScalar(scale);
  group.position.copy(center).multiplyScalar(-scale);
  group.updateMatrixWorld(true);
  all.applyMatrix4(group.matrixWorld);
  const sizes = all.getSize(vec());
  for (const k of path) {
    k.box.applyMatrix4(group.matrixWorld);
    k.head.applyMatrix4(group.matrixWorld);
  }
  if (Math.max(sizes.x, sizes.z) > 8) throw Error('Персонаж выходит за пределы сцены. Выберите более короткий отрезок или движение на месте.');
  // Smooth the centre, but keep the surrounding range for framing rapid kicks and arm swings.
  const smoothed = path.map((k, j) => {
    const whole = new T.Box3(), body = vec(), head = vec();
    let sum = 0;
    for (let i = Math.max(0, j - 2); i <= Math.min(j + 2, path.length - 1); i++) {
      const weight = 3 - Math.abs(j - i);
      whole.union(path[i].box);
      head.addScaledVector(path[i].head, weight);
      body.addScaledVector(path[i].box.getCenter(vec()), weight);
      sum += weight;
    }
    return { i: k.i, whole, body: body.divideScalar(sum), head: head.divideScalar(sum) };
  });
  return { all, step, smoothed };
}

function fit(camera, clock, path, facing, i) {
  const v = clock.view(i), az = facing + rad(v.yaw), el = rad(v.elevation);
  const dir = vec(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el));
  const right = vec(Math.cos(az), 0, -Math.sin(az)), vertical = dir.clone().cross(right);
  const f = Math.tan(rad(camera.fov) / 2);
  function frame(k, mode) {
    if (mode === 'close') {
      return { aim: k.head.clone().lerp(k.body, .18), distance: .45 / f / Math.min(1, camera.aspect * 1.55) };
    }
    const wide = mode === 'wide', box = wide ? path.all : k.whole;
    const aim = wide ? box.getCenter(vec()) : k.body;
    let distance = 0;
    for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
      const off = vec(x, y, z).sub(aim);
      distance = Math.max(distance, dir.dot(off) + Math.max(Math.abs(right.dot(off)) / camera.aspect, Math.abs(vertical.dot(off))) / (.88 * f));
    }
    return { aim: aim.clone(), distance };
  }
  // Anticipate a kick, then ease back. Never zoom closer than the pose permits.
  // Both ends use the current viewing angle so hard cuts and authored zooms stay exact.
  function planned(k, mode) {
    const view = frame(k, mode);
    if (mode === 'follow') {
      for (const other of path.smoothed) {
        const dt = Math.abs(clock.time(other.i) - clock.time(k.i));
        if (dt > 1.8 || other === k) continue;
        view.distance = Math.max(view.distance, frame(other, mode).distance * Math.exp(-.32 * dt * dt));
      }
    }
    return view;
  }
  const sample = k => {
    const a = planned(k, v.camera);
    if (!v.blend || v.next === v.camera) return a;
    const b = planned(k, v.next);
    return { aim: a.aim.lerp(b.aim, v.blend), distance: T.MathUtils.lerp(a.distance, b.distance, v.blend) };
  };
  const n = Math.min(Math.floor(i / path.step), path.smoothed.length - 2);
  const k = path.smoothed[n], next = path.smoothed[n + 1], a = sample(k), b = sample(next);
  const t = (i - k.i) / (next.i - k.i), aim = a.aim.lerp(b.aim, t);
  camera.up.copy(vertical);
  camera.position.copy(aim).addScaledVector(dir, T.MathUtils.lerp(a.distance, b.distance, t) / v.framing);
  camera.lookAt(aim);
  camera.updateMatrixWorld(true);
}

export async function prepare(bytes, p, w, h) {
  const actor = await load(bytes, p.clip);
  const clock = timeline(p, actor.length);
  const scene = new T.Scene(), group = new T.Group();
  scene.add(group);
  group.add(actor.model);
  const path = track(actor, clock, group);
  const cam = new T.PerspectiveCamera(33, w / h, .015, 80);
  const r = new T.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  r.setSize(w, h, false);
  r.outputColorSpace = T.SRGBColorSpace;
  r.toneMapping = T.NeutralToneMapping;
  r.toneMappingExposure = 1.03;
  r.shadowMap.enabled = true;
  r.shadowMap.type = T.PCFSoftShadowMap;
  const draw = lighting(r, scene, cam, actor.meshes, p, w, h);
  const samples = [], inverse = group.matrixWorld.clone().invert();
  window.finish = () => {
    const result = motionMetrics(samples, p.fps);
    if (actor.details.face_unmapped) result.warnings.push('Каналы мимики не совпали с формами модели. Проверьте раздел «Лицо».');
    if (!actor.head && clock.shots.some(s => s.camera === 'close')) result.warnings.push('Голова не определена. Крупный план рассчитан по границам сетки.');
    if (!actor.details.automatic_front) result.warnings.push('Лицевая сторона не определена по плечам. Проверьте поворот камеры.');
    return result;
  };
  window.draw = ([i, bass]) => {
    const t = clock.time(i);
    actor.seek(clock.source(i));
    samples.push(actor.sample(inverse));
    fit(cam, clock, path, actor.facing, i);
    const pulse = p.accents.reduce((b, a) => b + .55 * Math.exp(-(((t - a) / .20) ** 2)), p.beat * bass * .68);
    const hold = p.eyes ? Math.min(.38, p.fade_s / 3) : 0;
    const phase = p.fade_s ? T.MathUtils.smoothstep(t + 1 / p.fps, clock.duration - p.fade_s, clock.duration - hold) : 0;
    draw(t, Math.min(2, pulse), phase);
    if (r.getContext().isContextLost()) throw Error('Потеряно соединение с видеокартой.');
    return r.domElement.toDataURL('image/png').split(',')[1];
  };
  return { ...actor.details, samples: path.smoothed.length, source_length: actor.length, frames: clock.count,
    duration: clock.duration, sync: clock.sync, shots: clock.shots };
}
