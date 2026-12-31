// Does an engine play the physics of the animation bench the way the bench shows it? A figure with a tail, a skirt of
// four chains and an arm that goes through both moves for four seconds here and there, and the two are compared.
//
//   node tools/spring-parity/parity.mjs --unity "C:/Program Files/Unity/Hub/Editor/<version>/Editor/Unity.exe"
//       the components from unity.mjs, in a project made for the run in TEMP and removed after it: the springs against
//       the bench, then a sheet of Unity's own Cloth that a hand goes through with the capsules and without them
//   node tools/spring-parity/parity.mjs --vrm <three-vrm-springbone.module.js>
//       the GLB with VRMC_springBone, read by three-vrm (npm pack @pixiv/three-vrm-springbone); the tail alone, for the
//       standard knows neither the whole bone nor the cloth between chains, so it differs where the tail hits a body
import { execFileSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url)), SRC = resolve(HERE, '../../src/buildbible');
const three = pathToFileURL(join(SRC, 'web/vendor/three/three.module.js')).href, bench = name => pathToFileURL(join(SRC, 'extensions/motion_studio/ui/bench', name)).href;
const arg = name => { const i = process.argv.indexOf(`--${name}`); return i > 0 ? process.argv[i + 1] : ''; };

const THREE = await import(three), { Performer } = await import(bench('performer.mjs')), { CHAIN, FLOOR, Rope } = await import(bench('springs.mjs'));
const { forEngine, putSprings } = await import(bench('physout.mjs')), { CLOTH_CODE, CLOTH_FILE, UNITY_CODE, UNITY_FILE } = await import(bench('unity.mjs')), { skeletonGlb } = await import(bench('glb.mjs'));

const root = new THREE.Group();
const bone = (name, parent, p, e = [0, 0, 0]) => { const b = new THREE.Bone(); b.name = name; b.position.set(...p); b.rotation.set(...e); parent.add(b); return b; };
const hips = bone('Hips', root, [0, 1, 0], [0.3, 0.2, -0.4]), thigh = bone('ThighL', hips, [0.15, -0.1, 0.02], [0.4, 0, 0.2]);
bone('ShinL', thigh, [0, -0.4, 0]);
for (let k = 1, last = hips; k <= 5; k += 1) last = bone(`Tail_0${k}`, last, k === 1 ? [0.02, -0.03, -0.12] : [0, 0.05, -0.12], [0.1 * k, 0.2, -0.1]);
// a skirt: four chains round the hips and a strip of cloth over each two of them
const around = [0, 1, 2, 3].map(k => { const a = 0.5 * Math.PI * k, x = Math.sin(a), z = Math.cos(a), up = bone(`Skirt_${k}_a`, hips, [0.16 * x, -0.02, 0.16 * z]); const low = bone(`Skirt_${k}_b`, up, [0.05 * x, -0.16, 0.05 * z]); return [up, low, bone(`Skirt_${k}_c`, low, [0.04 * x, -0.16, 0.04 * z])]; });
const arm = bone('ArmL', root, [0.42, 1.15, 0.05]);
root.updateMatrixWorld(true);
{
  const held = around.flat(), at = [], on = [], much = [], v = new THREE.Vector3();
  around.forEach((line, k) => line.forEach((b, m) => { const next = around[(k + 1) % 4][m]; for (let n = 0; n < 3; n += 1) { b.getWorldPosition(v).lerp(next.getWorldPosition(new THREE.Vector3()), (n + 1) / 4); at.push(v.x, v.y, v.z); on.push(held.indexOf(b), held.indexOf(next), 0, 0); much.push(0.5, 0.5, 0, 0); } }));
  const cloth = new THREE.SkinnedMesh(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(at, 3)).setAttribute('skinIndex', new THREE.Uint16BufferAttribute(on, 4)).setAttribute('skinWeight', new THREE.Float32BufferAttribute(much, 4)));
  root.add(cloth); cloth.bind(new THREE.Skeleton(held));
}
const perf = new Performer(THREE, root);
const physics = (limit, still, up, side, all = false) => ({ out: 'game', chains: { tail: { ...CHAIN, part: 'tail', soft: 0.55, damp: 0.3, heavy: 0.5, taper: 0.4, still, radius: 0.03, limit, up, side, roll: 20 },
    ...(all ? { skirt: { ...CHAIN, soft: 0.7, damp: 0.6, heavy: 0.6, radius: 0.01, limit: 'cone', roots: around.map(l => l[0].name) } } : {}) },
  colliders: [FLOOR, { id: 't', name: 'thigh', bone: 'ThighL', shape: 'capsule', from: [0.15, 0.85, -0.1], to: [0.15, 0.4, -0.25], radius: 0.14, on: true },
    { id: 'b', name: 'ball', bone: 'Hips', shape: 'sphere', from: [-0.1, 0.7, -0.45], radius: 0.12, on: true },
    ...(all ? [{ id: 'h', name: 'hand', bone: 'ArmL', shape: 'capsule', from: [0.42, 0.9, 0.05], to: [0.42, 0.72, 0.05], radius: 0.03, on: true },
      // made thicker by a person: at rest the tail lies in it
      { id: 'w', name: 'thick', bone: 'Hips', shape: 'sphere', from: perf.restWorld[perf.byName.get('Tail_04')].clone().add(new THREE.Vector3(0, -0.06, 0)).toArray(), base: 0.02, radius: 0.08, on: true },
      { id: 'r', name: 'on the tail', bone: 'Tail_02', shape: 'capsule', from: perf.restWorld[perf.byName.get('Tail_02')].toArray(), to: perf.restWorld[perf.byName.get('Tail_03')].toArray(), radius: 0.04, on: true }] : [])] });

const euler = e => new THREE.Quaternion().setFromEuler(new THREE.Euler(...e));
const path = travel => Array.from({ length: 240 }, (_, f) => { const t = f / 60; return {
  p: travel ? [0.4 * Math.sin(t * 2.1), 1 + 0.1 * Math.sin(t * 7), t < 2 ? t * 1.5 : 3] : [0, 1, 0],
  hips: euler([0.3 + 0.5 * Math.sin(t * 5), 0.2 + 0.9 * Math.sin(t * 3), -0.4 + 0.3 * Math.sin(t * 4)]), leg: euler([0.4 + 0.6 * Math.sin(t * 6), 0, 0.2]),
  hand: [0.42 - 0.3 * Math.sin(t * 1.9) ** 2, 1.12, 0.1 * Math.cos(t * 1.3)] }; });
const rest = () => { perf.bones.forEach((b, i) => { b.position.copy(perf.rest[i].p); b.quaternion.copy(perf.rest[i].q); }); };
const set = (h, l, f, a = null) => { h.position.set(...f.p); h.quaternion.copy(f.hips); l.quaternion.copy(f.leg); a?.position.set(f.p[0] + f.hand[0], f.p[1] + f.hand[1] - 1, f.p[2] + f.hand[2]); };

/** Unity's helpers let the folder go some seconds after it has finished. */
async function remove(dir) {
  for (let i = 0; i < 40; i += 1) { try { rmSync(dir, { recursive: true, force: true }); return; } catch (e) { await new Promise(done => { setTimeout(done, 1000); }); } }
  console.error(`could not remove ${dir}`);
}

async function unity(exe) {
  const dir = mkdtempSync(join(process.env.TEMP || tmpdir(), 'spring-parity-')), put = (name, text) => { mkdirSync(dirname(join(dir, name)), { recursive: true }); writeFileSync(join(dir, name), text); };
  try {
    const ph = physics('polar', 0.6, 50, 35, true), rope = new Rope(perf, ph), frames = path(true), tails = [];
    let met = 0;
    for (const f of frames) { rest(); set(hips, thigh, f, arm); root.updateMatrixWorld(true); rope.begin(); rope.step(); met += rope.ties.filter(t => t.near.length).length; tails.push(...rope.joints.map(j => j.at.clone())); }
    if (rope.ties.filter(t => t.at === 1).length !== 12 || !rope.ties.some(t => t.at < 1) || !rope.joints.some(j => j.late) || !met) throw new Error(`the figure does not try everything: ties ${rope.ties.length}, near a body ${met}`);
    rest(); root.updateMatrixWorld(true);
    const v = a => ({ x: a.x, y: a.y, z: a.z }), q = a => ({ ...v(a), w: a.w });
    put('Assets/Resources/tail.json', JSON.stringify(forEngine(perf, ph, 'parity')));
    put('Assets/Resources/run.json', JSON.stringify({ bones: perf.bones.map((b, i) => ({ name: perf.names[i], parent: perf.parentOf[i], p: v(perf.rest[i].p), q: q(perf.rest[i].q) })),
      frames: frames.map(f => ({ p: { x: f.p[0], y: f.p[1], z: f.p[2] }, hq: q(f.hips), lq: q(f.leg), hand: v(arm.position.clone().set(f.p[0] + f.hand[0], f.p[1] + f.hand[1] - 1, f.p[2] + f.hand[2])) })),
      ends: rope.joints.map(j => { const k = perf.parentOf.findIndex((p, i) => p === j.i && perf.restWorld[i].distanceTo(j.rest) < 1e-4); return k < 0 ? '' : perf.names[k]; }), tails: tails.map(v), n: rope.joints.length }));
    put(`Assets/${UNITY_FILE}`, UNITY_CODE); put(`Assets/${CLOTH_FILE}`, CLOTH_CODE);
    copyFileSync(join(HERE, 'ClothTrial.cs'), join(dir, 'Assets/ClothTrial.cs'));
    mkdirSync(join(dir, 'Assets/Editor')); copyFileSync(join(HERE, 'Parity.cs'), join(dir, 'Assets/Editor/Parity.cs'));
    put('Packages/manifest.json', '{"dependencies":{"com.unity.modules.jsonserialize":"1.0.0","com.unity.modules.physics":"1.0.0","com.unity.modules.cloth":"1.0.0"}}'); mkdirSync(join(dir, 'ProjectSettings'));
    try { execFileSync(exe, ['-batchmode', '-nographics', '-projectPath', dir, '-executeMethod', 'Parity.Run', '-logFile', join(dir, 'log.txt')], { stdio: 'ignore', windowsHide: true, timeout: 600000 }); } catch (e) { /* the result tells */ }
    if (!existsSync(join(dir, 'result.txt'))) throw new Error(`Unity did not finish:\n${readFileSync(join(dir, 'log.txt'), 'utf8').split('\n').filter(l => /error|exception/i.test(l)).slice(0, 12).join('\n')}`);
    process.stdout.write(readFileSync(join(dir, 'result.txt'), 'utf8'));
  } finally { await remove(dir); }
}

async function vrm(lib) {
  const dir = mkdtempSync(join(process.env.TEMP || tmpdir(), 'spring-parity-'));
  try {
    const text = readFileSync(lib, 'utf8').replace(/from "three"/g, `from "${three}"`);
    writeFileSync(join(dir, 'lib.mjs'), text);
    const { VRMSpringBoneLoaderPlugin } = await import(pathToFileURL(join(dir, 'lib.mjs')).href), { GLTFLoader } = await import(pathToFileURL(join(SRC, 'web/vendor/three/loaders/GLTFLoader.js')).href);
    globalThis.self = globalThis;
    for (const limit of ['none', 'cone', 'hinge', 'polar']) for (const still of [0, 1]) {
      const ph = physics(limit, still, 15, 8), frames = path(!still);
      rest(); root.updateMatrixWorld(true);
      const out = putSprings(skeletonGlb(perf.bones.map((_, i) => ({ name: perf.names[i], parent: perf.parentOf[i], p: perf.rest[i].p.toArray(), q: perf.rest[i].q.toArray(), s: [1, 1, 1], bone: true }))), perf, ph);
      const loader = new GLTFLoader().register(parser => new VRMSpringBoneLoaderPlugin(parser)), bytes = new Uint8Array(out).slice().buffer;
      const gltf = await new Promise((ok, no) => { loader.parse(bytes, '', ok, no); }), manager = gltf.userData.vrmSpringBoneManager, there = n => gltf.scene.getObjectByName(n);
      gltf.scene.updateMatrixWorld(true); manager.setInitState(); manager.reset();
      const rope = new Rope(perf, ph), a = new THREE.Quaternion(), b = new THREE.Quaternion();
      let worst = 0, sum = 0, n = 0;
      for (const f of frames) {
        rest(); set(hips, thigh, f); set(there('Hips'), there('ThighL'), f);
        root.updateMatrixWorld(true); gltf.scene.updateMatrixWorld(true);
        rope.begin(); rope.step(); manager.update(1 / 60);
        root.updateMatrixWorld(true); gltf.scene.updateMatrixWorld(true);
        for (const j of rope.joints) { const d = perf.bones[j.i].getWorldQuaternion(a).angleTo(there(perf.names[j.i]).getWorldQuaternion(b)) * 180 / Math.PI; worst = Math.max(worst, d); sum += d; n += 1; }
      }
      console.log(`${limit}, still ${still}: joints ${manager.joints.size}, colliders ${manager.colliders.length}, mean ${(sum / n).toFixed(3)} deg, worst ${worst.toFixed(1)} deg (where it hits a body)`);
    }
  } finally { rmSync(dir, { recursive: true, force: true }); }
}

if (arg('unity')) await unity(arg('unity'));
if (arg('vrm')) await vrm(arg('vrm'));
if (!arg('unity') && !arg('vrm')) { console.error('--unity <Unity.exe> or --vrm <three-vrm-springbone.module.js>'); process.exit(2); }
