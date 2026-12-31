// The maps of a 3D model on the model itself: one map at a time in place of the whole material, and maps out of files instead of
// the model's own. The page of a thing shows with it what each map of a material does (kit/model.mjs, «Досье» → «Материалы»).
import { THREE } from './viewer3d.js';

/** ``slot`` — where a material keeps the map, ``part`` — its channel when several maps share one picture, ``colour`` — a colour and not a measure. */
export const MAPS = [
  { id: 'basecolor', slot: 'map', colour: true }, { id: 'normal', slot: 'normalMap' }, { id: 'roughness', slot: 'roughnessMap', part: 'g' }, { id: 'metallic', slot: 'metalnessMap', part: 'b' },
  { id: 'ao', slot: 'aoMap', part: 'r' }, { id: 'emission', slot: 'emissiveMap', colour: true }, { id: 'height', slot: 'displacementMap', part: 'r' },
];
/** The way the model is unfolded: a numbered board in place of the material. */
export const UNFOLDED = 'uv';
/** One picture with shading, roughness and metal in its channels lies in three places. */
const FILE_SLOTS = { orm: ['aoMap', 'roughnessMap', 'metalnessMap'], ...Object.fromEntries(MAPS.map(m => [m.id, [m.slot]])) };
const VALUES = ['roughness', 'metalness', 'emissiveIntensity', 'displacementScale'], COLOURS = ['color', 'emissive'];
const byId = id => MAPS.find(m => m.id === id), ONE = new THREE.Vector2(1, 1), NONE = new THREE.Vector2(0, 0);

/** A measure is written in the picture as it is: the screen must show the same grey, not a lighter one. */
const AS_WRITTEN = 'vec3 bbAsWritten(vec3 v) { return mix(pow((v + .055) / 1.055, vec3(2.4)), v / 12.92, vec3(lessThanEqual(v, vec3(.04045)))); }\n';

function board() {
  const n = 8, cell = 128, c = Object.assign(document.createElement('canvas'), { width: n * cell, height: n * cell }), x = c.getContext('2d');
  x.textAlign = 'center'; x.textBaseline = 'middle'; x.font = '600 44px sans-serif';
  for (let i = 0; i < n * n; i += 1) {
    const col = i % n, row = Math.floor(i / n), dark = (col + row) % 2;
    x.fillStyle = `hsl(${row * 45} ${dark ? '42% 46%' : '46% 66%'})`; x.fillRect(col * cell, row * cell, cell, cell);
    x.fillStyle = dark ? '#ffffffd0' : '#10181dc0'; x.fillText(`${'ABCDEFGH'[col]}${row + 1}`, (col + .5) * cell, (row + .5) * cell);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8;
  return t;
}

export class ModelMaps {
  /** ``root`` — a model whose pictures have come; ``gltf`` — it counts its pictures from the top, the older kinds from the bottom. */
  constructor(root, gltf = true) {
    this.root = root; this.gltf = gltf; this.now = ''; this.flats = new Map(); this.board = this.heights = this.worn = this.kept = this.only = null; this.run = 0;
    this.surfaces = new Map();   // a material → how many triangles wear it
    this.meshes = [];
    root.traverse(o => {
      if (!o.isMesh || !o.geometry) return;
      this.meshes.push([o, o.material]);
      const all = (o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position?.count || 0) / 3, list = [].concat(o.material);
      list.forEach((m, i) => { if (m) { const g = o.geometry.groups.filter(x => x.materialIndex === i).reduce((s, x) => s + x.count / 3, 0); this.surfaces.set(m, (this.surfaces.get(m) || 0) + (list.length > 1 && g ? g : all)); } });
    });
    /** The materials, the one that covers most of the model first. */
    this.materials = [...this.surfaces.keys()].sort((a, b) => this.surfaces.get(b) - this.surfaces.get(a));
    this.unfolds = this.meshes.some(([o]) => o.geometry.getAttribute('uv'));
  }

  /** What a material has of its own: ``{id: [width, height]}``. Files that were put on do not count. */
  own(material) {
    const held = this.kept?.get(material) || material;
    return Object.fromEntries(MAPS.filter(m => held[m.slot]?.image).map(m => [m.id, [held[m.slot].image.width, held[m.slot].image.height]]));
  }
  /** The maps the model shows now, whether its own or out of files. */
  wearing() { return MAPS.filter(m => (m.id === 'height' && this.heights?.size) || this.materials.some(x => x[m.slot]?.image)).map(m => m.id); }

  /** A small picture of a map a material has of its own, the way it is written: one channel as grey. */
  picture(material, id, size = 256) {
    const map = byId(id), image = (this.kept?.get(material) || material)[map.slot]?.image;
    if (!image?.width) return '';
    const k = Math.min(1, size / Math.max(image.width, image.height)), c = Object.assign(document.createElement('canvas'), { width: Math.max(1, Math.round(image.width * k)), height: Math.max(1, Math.round(image.height * k)) }), x = c.getContext('2d', { willReadFrequently: Boolean(map.part) });
    try {
      x.drawImage(image, 0, 0, c.width, c.height);
      if (map.part) {
        const all = x.getImageData(0, 0, c.width, c.height), at = 'rgb'.indexOf(map.part);
        for (let i = 0; i < all.data.length; i += 4) { all.data[i] = all.data[i + 1] = all.data[i + 2] = all.data[i + at]; all.data[i + 3] = 255; }
        x.putImageData(all, 0, 0);
      }
      return c.toDataURL('image/webp', .86);
    } catch (e) { return ''; }   // a picture the browser does not let read is simply not shown small
  }

  /** One map over the whole model instead of its materials; '' — the materials as they are. */
  show(id = '') {
    this.now = id;
    for (const [mesh, own] of this.meshes) mesh.material = !id ? own : Array.isArray(own) ? own.map(m => this.flat(m, id)) : this.flat(own, id);
  }

  flat(m, id) {
    if (!m) return m;
    const key = `${m.uuid}:${id}`;
    if (this.flats.has(key)) return this.flats.get(key);
    let made;
    if (id === UNFOLDED) {
      made = new THREE.MeshStandardMaterial({ map: this.board ||= board(), roughness: .8, side: m.side });
    } else {
      const map = byId(id), picture = id === 'height' && this.heights?.has(m) ? this.heights.get(m) : m[map.slot]?.image ? m[map.slot] : null, cut = m.map?.image && (m.transparent || m.alphaTest > 0) ? m.map : null, grey = v => new THREE.Color().setRGB(v, v, v, THREE.SRGBColorSpace);
      // where there is no such map the material has one value for all of the surface
      const plain = { basecolor: () => m.color?.clone(), normal: () => new THREE.Color().setRGB(.5, .5, 1, THREE.SRGBColorSpace), roughness: () => grey(m.roughness ?? 1), metallic: () => grey(m.metalness ?? 0), ao: () => grey(1), height: () => grey(.5),
        emission: () => m.emissive?.clone().multiplyScalar(m.emissiveIntensity ?? 1) }[id]() || grey(0);
      made = new THREE.MeshBasicMaterial({ color: picture && !map.colour ? 0xffffff : plain, map: picture || cut, side: m.side, transparent: m.transparent, opacity: m.opacity, alphaTest: m.alphaTest, depthWrite: m.depthWrite, vertexColors: id === 'basecolor' && m.vertexColors, toneMapped: false, fog: false });
      const read = !picture ? '' : map.colour ? 'diffuseColor.rgb *= own.rgb;' : map.part ? `diffuseColor.rgb = bbAsWritten(vec3(own.${map.part}));` : 'diffuseColor.rgb = bbAsWritten(own.rgb);';
      made.onBeforeCompile = shader => {
        if (cut) shader.uniforms.bbCut = { value: cut };
        shader.fragmentShader = AS_WRITTEN + (cut ? 'uniform sampler2D bbCut;\n' : '') + shader.fragmentShader.replace('#include <map_fragment>', `#ifdef USE_MAP\nvec4 own = texture2D(map, vMapUv);\n${read}\n${cut ? 'diffuseColor.a *= texture2D(bbCut, vMapUv).a;' : ''}\n#endif`);
      };
      made.customProgramCacheKey = () => `bb-map ${read} ${Boolean(cut)}`;
    }
    this.flats.set(key, made);
    return made;
  }

  /** Dresses the model in maps out of files: ``{role: address}``, ``down`` — a map of normals of the other kind, whose green looks down,
   *  ``only`` — the one of its materials they are for; without it they go on all of them. null puts the model's own back. Answers false when another set was asked for meanwhile or a picture has not opened. */
  async wear(files, { down = false, only = null } = {}) {
    const mine = this.run += 1, asked = Object.entries(files || {}).filter(([role, url]) => FILE_SLOTS[role] && url), own = this.materials.flatMap(m => MAPS.map(x => (this.kept?.get(m) || m)[x.slot])).find(t => t?.image);
    let came = [];
    try { came = await Promise.all(asked.map(async ([role, url]) => [role, await new THREE.TextureLoader().loadAsync(url)])); } catch (e) { if (mine === this.run) throw new Error('карта не открылась: файл не читается как картинка'); return false; }
    if (mine !== this.run) { came.forEach(([, t]) => t.dispose()); return false; }
    this.undress();
    if (files) {
      this.kept = new Map(this.materials.map(m => [m, Object.fromEntries([...MAPS.map(x => x.slot), ...VALUES, ...COLOURS, 'normalScale'].map(k => [k, m[k]?.isColor || m[k]?.isVector2 ? m[k].clone() : m[k]]))]));
      this.worn = came.map(([, t]) => t); this.only = only; this.heights = new Map();
      for (const [role, t] of came) {
        t.colorSpace = byId(role)?.colour ? THREE.SRGBColorSpace : THREE.NoColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8;
        t.flipY = own ? own.flipY : !this.gltf;
        t.needsUpdate = true;
      }
      /** The picture lies on the model as the one it comes in place of: over the same unfolding, as often and turned the same way. */
      const laid = (t, m, slot) => {
        const was = this.kept.get(m), like = [was[slot], was.map, ...MAPS.map(x => was[x.slot])].find(x => x?.image);
        if (!like || (!like.channel && like.repeat.equals(ONE) && like.offset.equals(NONE) && !like.rotation && like.wrapS === t.wrapS && like.wrapT === t.wrapT)) return t;
        const lay = t.clone();   // the picture itself is shared
        lay.channel = like.channel; lay.repeat.copy(like.repeat); lay.offset.copy(like.offset); lay.center.copy(like.center); lay.rotation = like.rotation; lay.wrapS = like.wrapS; lay.wrapT = like.wrapT;
        lay.matrixAutoUpdate = like.matrixAutoUpdate; if (!like.matrixAutoUpdate) lay.matrix.copy(like.matrix);
        lay.needsUpdate = true; this.worn.push(lay);
        return lay;
      };
      for (const m of only ? [only] : this.materials) {
        for (const x of MAPS) if (x.slot in m) m[x.slot] = null;
        // a picture of its own goes over one of the three in one
        for (const [role, t] of [...came].sort((a, b) => Number(b[0] === 'orm') - Number(a[0] === 'orm'))) for (const slot of FILE_SLOTS[role]) { if (slot === 'displacementMap') this.heights.set(m, laid(t, m, slot)); else if (slot in m) m[slot] = laid(t, m, slot); }
        if (m.map) m.color?.set(0xffffff);
        if ('roughness' in m) { m.roughness = m.roughnessMap ? 1 : .8; m.metalness = m.metalnessMap ? 1 : 0; }
        m.emissive?.set(m.emissiveMap ? 0xffffff : 0); if (m.emissiveMap) m.emissiveIntensity = 1;
        m.normalScale?.set(1, down ? -1 : 1);
      }
    }
    this.refresh();
    return true;
  }

  undress() {
    if (!this.kept) return;
    for (const [m, was] of this.kept) for (const [k, v] of Object.entries(was)) { if (v?.isColor || v?.isVector2) m[k].copy(v); else if (k in m || v) m[k] = v; }
    this.worn.forEach(t => t.dispose());
    this.kept = this.worn = this.heights = this.only = null;
  }
  refresh() {
    this.materials.forEach(m => { m.needsUpdate = true; });
    this.flats.forEach(f => f.dispose()); this.flats.clear();
    this.show(this.now);
  }

  /** The model as it was loaded; to be called before it goes. */
  dispose() { this.run += 1; this.show(''); this.undress(); this.flats.forEach(f => f.dispose()); this.flats.clear(); this.board?.dispose(); }
}
