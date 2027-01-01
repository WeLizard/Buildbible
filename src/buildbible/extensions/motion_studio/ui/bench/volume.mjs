// The volume layer is evaluated once on the final pose. Its bind-space displacements
// go into a private preview geometry and into ordinary glTF targets at export.
import { activeLayers, newLayer } from './doc.mjs';
import { clamp, evaluateZone, prepareZones } from './volume-profile.mjs';
import { preparePSD, solvePSD, poseNames } from './psd.mjs';

const defaults = { lift: 0.65, compression: 0.45, spread: 0.8, zone: 'all' };
const channels = ['Lift', 'Press', 'Spread'];
const profiles = new WeakMap(), originals = new WeakMap();
export const baseGeometry = mesh => originals.get(mesh.geometry) || mesh.geometry;
const applies = (s, z) => s.zone === 'all' || s.zone === z.limb.kind;

function skins(perf) {
  const meshes = [], bones = new Set(perf.bones);
  perf.root.traverse(m => {
    if (!m.isSkinnedMesh || m.isInstancedMesh || !m.skeleton?.bones.some(b => bones.has(b))) return;
    const g = m.geometry;
    if (g.attributes.position && g.attributes.skinWeight && g.attributes.skinIndex) meshes.push(m);
  });
  return meshes;
}

export function volumeBlocked(it) {
  if (!it.sources?.base) return 'Сначала выбери движение.';
  if (!/\.glb$/i.test(it.file?.path)) return 'Нужен персонаж GLB с сеткой и скелетом. Одни кости не сохранят эту правку.';
  if (!it.perf?.skinned || !Object.keys(it.perf.rig.limbs).length) return 'Нужна сетка с распознанными цепочками рук или ног.';
  if ([...it.perf.shapes.keys()].some(k => k.startsWith('BB_Volume_'))) return 'Объём уже запечён. Для настройки открой исходную модель.';
  return '';
}

export function volumeSettings(options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options)) throw new Error('Нужны настройки объёма.');
  for (const [k, v] of Object.entries(options)) {
    if (k === 'psd') {
      if (typeof v !== 'boolean') throw new Error('Для PSD укажи true или false.');
      continue;
    }
    if (!Object.hasOwn(defaults, k)) throw new Error('Неизвестная настройка объёма: ' + k);
    if (k === 'zone' ? !['arm', 'leg', 'all'].includes(v) : !Number.isFinite(v) || clamp(v) !== v) {
      throw new Error(k === 'zone' ? 'Зона объёма — arm, leg или all.' : k + ' должен быть числом от 0 до 1.');
    }
  }
  return { ...defaults, ...options };
}

// Drafts, saved assemblies and the CLI must agree before the first pose.
export function restoreVolumeSettings(layers = []) {
  const volumes = layers.filter(l => l.volume);
  if (volumes.length > 1) throw new Error('В движении уже есть слой объёма.');
  if (volumes.length) volumes[0].volume = volumeSettings(volumes[0].volume);
}

export function volumeReport(perf) {
  return profiles.get(perf)?.reports.map(r => ({ ...r })) ?? [];
}

export function addVolume(it, options = {}) {
  const reason = volumeBlocked(it);
  if (reason) throw new Error(reason);
  if (it.doc.layers.some(l => l.volume)) throw new Error('В движении уже есть слой объёма.');
  const layer = newLayer('Объём на сгибах');
  layer.volume = volumeSettings(options);
  const { zones } = profile(it.perf, layer.volume.psd);
  if (layer.volume.psd && !zones.some(z => z.psd && applies(layer.volume, z))) throw new Error('Для PSD нужен замкнутый участок кожи по обе стороны сустава.');
  if (!zones.some(z => applies(layer.volume, z))) throw new Error('В выбранной зоне недостаточно точек кожи по обе стороны сустава.');
  it.doc.layers.push(layer);
  return layer;
}

export function volumeOf(doc) {
  if (!doc.layers.some(l => l.volume)) return [];
  return activeLayers(doc).filter(l => l.volume).map(l => ({ ...l.volume, weight: clamp(l.weight) }));
}

function floats(a) {
  return Float32Array.from({ length: a.count * 3 }, (_, i) => a.getComponent(Math.floor(i / 3), i % 3));
}

// Differences of normals, not replacements: preserve authored split normals at rest.
function normalDeltas(T, g, base, targets) {
  const temp = new T.BufferGeometry(), p = new T.BufferAttribute(base.slice(), 3);
  temp.setIndex(g.index);
  temp.setAttribute('position', p);
  temp.computeVertexNormals();
  const rest = temp.attributes.normal.array.slice();
  for (const t of targets) {
    for (let i = 0; i < base.length; i++) p.array[i] = base[i] + t.pos[i];
    temp.computeVertexNormals();
    t.norm = temp.attributes.normal.array.map((x, i) => x - rest[i]);
  }
}

function piece(T, mesh, zones) {
  const g = mesh.geometry, pos = floats(g.attributes.position), norm = g.attributes.normal && floats(g.attributes.normal);
  const targets = new Map();
  for (const z of zones) {
    const rows = z.rows.filter(r => r.mesh === mesh);
    if (!rows.length) continue;
    z.channels.forEach((suffix, k) => {
      if (k >= channels.length && mesh !== z.psd.mesh) return;
      const field = new Float32Array(pos.length);
      for (const r of rows) r.vectors[k]?.toArray(field, 3 * r.i);
      targets.set('BB_Volume_' + z.key + '_' + suffix, { z, k, pos: field });
    });
  }
  if (!targets.size) return null;
  if (norm) normalDeltas(T, g, pos, targets.values());
  const work = g.clone();
  work.setAttribute('position', new T.BufferAttribute(pos.slice(), 3).setUsage(T.DynamicDrawUsage));
  if (norm) work.setAttribute('normal', new T.BufferAttribute(norm.slice(), 3).setUsage(T.DynamicDrawUsage));
  originals.set(work, g);
  for (const t of targets.values()) {
    const points = [];
    for (let i = 0; i < pos.length; i++) if (t.pos[i] || t.norm?.[i]) points.push(i);
    t.points = Uint32Array.from(points);
  }
  return { mesh, g, work, pos, norm, targets };
}

function profile(perf, psd = false) {
  // The panel may have requested the ordinary fields before PSD was enabled.
  // Upgrade once from the original mesh. Mixed clips share the same target set.
  const current = profiles.get(perf);
  if (current && psd && !current.psd) disposeVolume(perf);
  if (!profiles.has(perf)) {
    const meshes = skins(perf), zones = prepareZones(perf, meshes);
    if (psd) preparePSD(perf, zones);
    for (const z of zones) z.channels = z.psd ? [...channels, ...poseNames] : channels;
    const pieces = meshes.map(mesh => piece(perf.T, mesh, zones)).filter(Boolean);
    profiles.set(perf, { zones, pieces, psd, reports: [] });
  }
  return profiles.get(perf);
}

// The strain overlay can change vertex colours while preview is active.
function swap(mesh, next) {
  if (mesh.geometry === next) return;
  const color = mesh.geometry.attributes.color;
  if (color) next.setAttribute('color', color);
  else next.deleteAttribute('color');
  mesh.geometry = next;
}

export function volumeZones(perf, psd = false) {
  return new Set(profile(perf, psd).zones.filter(z => !psd || z.psd).map(z => z.limb.kind));
}

export function disposeVolume(perf) {
  const state = profiles.get(perf);
  if (!state) return;
  for (const p of state.pieces) {
    if (p.mesh.geometry === p.work) swap(p.mesh, p.g);
    p.work.dispose();
  }
  profiles.delete(perf);
}

export function resetVolume(perf, doc) {
  const state = profiles.get(perf);
  if (!state) return;
  state.reports.length = 0;
  for (const p of state.pieces) if (p.mesh.geometry === p.work) swap(p.mesh, p.g);
  if (doc && !doc.layers.some(l => l.volume)) disposeVolume(perf);
}

export function applyVolume(perf, settings) {
  if (!settings?.length) return;
  const { zones, pieces, reports } = profile(perf, settings.some(s => s.psd));
  reports.length = 0;
  for (const z of zones) {
    z.values = z.channels.map(() => 0);
    let lift = 0, measure = false;
    for (const s of settings) {
      if (!applies(s, z)) continue;
      const { values } = evaluateZone(perf, z, s);
      if (s.psd) {
        measure = Boolean(z.psd);
        lift += s.lift * s.weight;
        values[0] = 0;
      }
      values.forEach((v, i) => { z.values[i] += v * s.weight; });
    }
    if (measure) reports.push(solvePSD(perf, z, clamp(lift)));
  }
  for (const p of pieces) {
    const on = [...p.targets.values()].filter(t => t.z.values[t.k] > 0);
    if (!on.length) continue;
    const told = on.map(t => `${t.z.key} ${t.k} ${t.z.values[t.k]}`).join();
    if (told === p.told) { swap(p.mesh, p.work); continue; }   // the same pose: the skin stands right already
    p.told = told;
    const { position, normal } = p.work.attributes;
    position.array.set(p.pos);
    if (normal) normal.array.set(p.norm);
    for (const t of on) {
      const w = t.z.values[t.k];
      for (const i of t.points) {
        position.array[i] += w * t.pos[i];
        if (normal) normal.array[i] += w * t.norm[i];
      }
    }
    position.needsUpdate = true;
    if (normal) normal.needsUpdate = true;
    swap(p.mesh, p.work);
  }
}

export function volumeTrack(perf, doc, n, nodeOf) {
  const settings = volumeOf(doc);
  if (!settings.length) return null;
  resetVolume(perf);
  const { zones, pieces } = profile(perf, settings.some(s => s.psd));
  if (!zones.some(z => settings.some(s => applies(s, z) && (!s.psd || z.psd)))) throw new Error('Не удалось сопоставить слой объёма с сеткой.');
  const frames = new Map(zones.map(z => [z, z.channels.map(() => new Float32Array(n))]));
  return {
    read(f) { for (const z of zones) z.values.forEach((v, k) => { frames.get(z)[k][f] = v; }); },
    finish() {
      const groups = new Map(), out = [];
      for (const p of pieces) {
        const node = nodeOf(p.mesh), key = p.mesh.userData.glbNodeIndex ?? node;
        if (!groups.has(key)) groups.set(key, { node, parts: [], used: new Map() });
        const { parts, used } = groups.get(key);
        parts.push(p);
        for (const [name, t] of p.targets) {
          const values = frames.get(t.z)[t.k];
          if (values.some(Boolean) && t.pos.some(Boolean)) used.set(name, values);
        }
      }
      for (const { node, parts, used } of groups.values()) {
        if (!used.size) continue;
        const names = [...used.keys()], weights = new Float32Array(n * names.length);
        names.forEach((name, k) => used.get(name).forEach((value, i) => { weights[i * names.length + k] = value; }));
        for (const p of parts) {
          const fields = attr => names.map(name => p.targets.get(name)?.[attr] ?? new Float32Array(p.pos.length));
          out.push({ node, nodeIndex: p.mesh.userData.glbNodeIndex, primitive: p.mesh.userData.place?.[1] ?? 0, names, weights,
            positions: fields('pos'), normals: p.norm ? fields('norm') : null });
        }
      }
      return out;
    },
  };
}
