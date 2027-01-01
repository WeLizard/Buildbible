// What a 3D window shows, kept as a list of numbers and of things: while the next list is the same the window has nothing to draw anew
// (viewer3d.js). Where a thing stands, whether it is seen, its shape, its colours and pictures count; what a shader keeps for itself does not,
// so the window still draws now and then.
const FEW = 24000;     // numbers of a set of copies read one by one; a bigger one is taken as new when it says so itself
const CLOSE = 1e-9;    // the last digit of a number that is worked out anew on every frame trembles: that is no movement
const DOUBLE = 2;      // `THREE.DoubleSide`
const MAPS = ['map', 'normalMap', 'emissiveMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'alphaMap', 'lightMap'];
const fresh = () => ({ numbers: new Float64Array(4096), things: [], many: 0, whole: false });
let now = null, was = null, n = 0, t = 0, same = true;

const number = value => {
  const x = value || 0;   // no number is nought, or it would differ from itself
  if (n === now.numbers.length) { const more = new Float64Array(n * 2); more.set(now.numbers); now.numbers = more; }
  now.numbers[n] = x;
  if (same) { const before = was.numbers[n]; if (x !== before && !(Math.abs(x - before) <= CLOSE * Math.max(1, Math.abs(x)))) same = false; }
  n += 1;
};
const thing = what => { now.things[t] = what; if (was.things[t] !== what) same = false; t += 1; };
const numbers = list => { for (let k = 0; k < list.length; k += 1) number(list[k]); };
const colour = c => { if (c?.isColor) { number(c.r); number(c.g); number(c.b); } };

function attribute(a, moves) {
  thing(a || null);
  if (!a) return;
  if (moves && a.array?.length <= FEW) numbers(a.array); else number(a.version ?? a.data?.version);
}
function material(m) {
  // glass, hair, cloth seen from both sides: three.js draws it in two goes and calls it new itself each time
  thing(m); if (!(m.transparent && m.side === DOUBLE && !m.forceSinglePass)) number(m.version);
  number(Number(m.visible)); number(m.opacity); colour(m.color); colour(m.emissive);
  for (const name of MAPS) {
    const map = m[name];
    if (!map) continue;
    thing(map); number(map.version);
    if (map.isVideoTexture) number(map.image?.currentTime);
  }
  if (m.uniforms) for (const u of Object.values(m.uniforms)) if (typeof u?.value === 'number') number(u.value); else if (u?.value?.toArray) numbers(u.value.toArray());
}
function everything(o) {
  thing(o); number(Number(o.visible));
  if (!o.visible) return;
  numbers(o.matrixWorld.elements);
  if (o.isLight) { number(o.intensity); colour(o.color); colour(o.groundColor); if (o.target) numbers(o.target.matrixWorld.elements); }
  if (o.morphTargetInfluences) numbers(o.morphTargetInfluences);
  // the lines of a skeleton say they are new every time: the bones it is drawn from tell the truth, also of a model that is hidden itself
  if (o.type === 'SkeletonHelper') for (const bone of o.bones) numbers(bone.matrixWorld.elements);
  else if (o.geometry) {
    const g = o.geometry;
    thing(g); number(g.drawRange.start); number(g.drawRange.count); attribute(g.index);
    for (const name in g.attributes) attribute(g.attributes[name]);   // also those a material of our own reads: the colours of faces, marks
  }
  if (o.isInstancedMesh) { number(o.count); attribute(o.instanceMatrix, true); attribute(o.instanceColor, true); }
  if (Array.isArray(o.material)) o.material.forEach(material); else if (o.material) material(o.material);
  for (const child of o.children) everything(child);
}

/** The looks of one window. */
export class Looks {
  constructor() { this.last = fresh(); this.next = fresh(); }

  /** The picture on the canvas is not known any more. */
  forget() { this.last.whole = false; this.last.things.length = this.next.things.length = 0; }

  /** Whether `roots`, as `cameras` see them, look different from the last time it was so; null — there is nothing to compare with.
   *  `more` — other numbers the picture depends on. */
  changed(roots, cameras, more = []) {
    now = this.next; was = this.last; n = t = 0; same = was.whole;
    for (const c of cameras) { c.updateMatrixWorld(); numbers(c.matrixWorld.elements); numbers(c.projectionMatrix.elements); }
    numbers(more);
    for (const root of roots) { root.updateMatrixWorld(); everything(root); }
    same = same && n === was.many && t === was.things.length;
    const known = was.whole;
    if (!same) { now.things.length = t; now.many = n; now.whole = true; was.things.length = 0; this.last = now; this.next = was; }   // else the older one stays: a slow drift adds up and is seen
    now = was = null;
    return known ? !same : null;
  }
}
