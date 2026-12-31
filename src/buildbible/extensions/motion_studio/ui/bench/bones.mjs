// The skeleton as light inside the body: a thin tube for every bone, a bead for every joint, brighter at the rim.
// It shows through the skin, so the figure stays readable and a bone can still be found by eye.
// three.js comes from the caller.
const TONES = { body: 0x86cdf6, extra: 0xb9a2ff, part: 0xd6f1ff, chosen: 0xf6b64c };

const material = T => new T.ShaderMaterial({ transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
  uniforms: { strength: { value: 1 } },
  vertexShader: `varying vec3 vN; varying vec3 vV; varying vec3 vC;
void main() { vec4 at = modelViewMatrix * instanceMatrix * vec4(position, 1.0);
  vN = normalize(mat3(modelViewMatrix) * mat3(instanceMatrix) * normal); vV = normalize(-at.xyz); vC = instanceColor; gl_Position = projectionMatrix * at; }`,
  fragmentShader: `uniform float strength; varying vec3 vN; varying vec3 vV; varying vec3 vC;
void main() { float rim = 1.0 - abs(dot(normalize(vN), normalize(vV)));
  gl_FragColor = vec4(mix(vC, vec3(1.0), rim * 0.35), (0.34 + 0.62 * rim * rim) * strength); }` });

export class GlowBones {
  constructor(T, perf) {
    this.T = T; this.perf = perf;
    const h = perf.height || 1, extra = new Set(perf.rig.parts.filter(p => p.group === 'extra').flatMap(p => p.bones));
    this.extra = extra;
    this.hidden = new Set();   // bones that are not drawn now: their places stay, only the light is out
    perf.bones.forEach(b => b.updateWorldMatrix(true, false));
    const at = perf.bones.map(b => b.getWorldPosition(new T.Vector3()));
    this.links = [];
    perf.bones.forEach((_, i) => {
      const p = perf.parentOf[i];
      if (p < 0) return;
      const long = at[i].distanceTo(at[p]);
      if (long < h * 0.004 || long > h * 0.6) return;  // helpers lie on their parent; a far child is a handle, not a bone
      this.links.push({ i, p, r: Math.min(h * 0.0085, Math.max(h * 0.0016, long * 0.055)) });
    });
    this.beads = [...new Set(this.links.flatMap(l => [l.i, l.p]))].map(i => ({ i, r: Math.max(...this.links.filter(l => l.i === i || l.p === i).map(l => l.r)) * 1.7 }));
    this.material = material(T);
    const tube = new T.CylinderGeometry(0.62, 1, 1, 10, 1, true).translate(0, 0.5, 0), bead = new T.SphereGeometry(1, 14, 10);
    this.tubes = new T.InstancedMesh(tube, this.material, Math.max(1, this.links.length));
    this.balls = new T.InstancedMesh(bead, this.material, Math.max(1, this.beads.length));
    this.group = new T.Group();
    for (const m of [this.tubes, this.balls]) { m.frustumCulled = false; m.renderOrder = 6; m.setColorAt(0, new T.Color(1, 1, 1)); this.group.add(m); }
    this.tubes.count = this.links.length; this.balls.count = this.beads.length;
    Object.assign(this, { a: new T.Vector3(), b: new T.Vector3(), q: new T.Quaternion(), s: new T.Vector3(), m: new T.Matrix4(), up: new T.Vector3(0, 1, 0), c: new T.Color() });
    this.tint(-1, '');
  }

  /** The chosen bone burns, its part of the body is brighter than the rest. */
  tint(sel, part) {
    const own = new Set(this.perf.rig.parts.find(p => p.id === part)?.bones || []);
    const tone = i => (i === sel ? TONES.chosen : own.has(i) ? TONES.part : this.extra.has(i) ? TONES.extra : TONES.body);
    this.links.forEach((l, k) => this.tubes.setColorAt(k, this.c.setHex(tone(l.p === sel ? sel : l.i))));
    this.beads.forEach((b, k) => this.balls.setColorAt(k, this.c.setHex(tone(b.i))));
    this.tubes.instanceColor.needsUpdate = true; this.balls.instanceColor.needsUpdate = true;
  }

  /** After the figure took its pose. */
  follow() {
    const { a, b, q, s, m, up } = this, bones = this.perf.bones;
    this.links.forEach((l, k) => {
      a.setFromMatrixPosition(bones[l.p].matrixWorld); b.setFromMatrixPosition(bones[l.i].matrixWorld).sub(a);
      const long = b.length();
      q.setFromUnitVectors(up, long > 1e-9 ? b.divideScalar(long) : up);
      this.tubes.setMatrixAt(k, m.compose(a, q, this.hidden.has(l.i) ? s.setScalar(0) : s.set(l.r, long, l.r)));
    });
    q.identity();
    this.beads.forEach((d, k) => this.balls.setMatrixAt(k, m.compose(a.setFromMatrixPosition(bones[d.i].matrixWorld), q, s.setScalar(this.hidden.has(d.i) ? 0 : d.r))));
    this.tubes.instanceMatrix.needsUpdate = true; this.balls.instanceMatrix.needsUpdate = true;
  }

  dispose() { this.group.removeFromParent(); this.tubes.geometry.dispose(); this.balls.geometry.dispose(); this.tubes.dispose(); this.balls.dispose(); this.material.dispose(); }
}

/** A second figure as a hologram: only its outline is seen, so it never hides the first one. */
export function hologram(T, colour = 0x4fe08a) {
  const m = new T.MeshLambertMaterial({ color: colour, transparent: true, side: T.FrontSide, toneMapped: false });
  m.onBeforeCompile = s => {
    s.fragmentShader = s.fragmentShader.replace('#include <opaque_fragment>', `float rim = 1.0 - abs(dot(normalize(vNormal), normalize(vViewPosition)));
outgoingLight = diffuse * (0.45 + 0.75 * rim); diffuseColor.a = 0.10 + 0.72 * pow(rim, 1.7);
#include <opaque_fragment>`);
  };
  return m;
}
