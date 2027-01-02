// The light an effect throws round itself: the particles of a layer with the node «Свет вокруг» shine together as one lamp. The stand is lit by
// the lamps of three.js, smoke and other bodies of the effect by the same sum written here, so that both fade alike.
import { control } from './flow.mjs';

export const LAMPS = 4;      // the brightest of an effect; more of them would cost every particle
const SOFT = 0.0144;         // of the reach, squared: a flame is not a point, what stands close to it is not burnt white
const SEEN = 0.08;           // so small a share of the particles alive at once is enough for the whole strength
const ASKED = 60;            // of a crowd counted by the video card so many are followed here

/** A quarter of the reach away a thing is seen in its full colour by a lamp of strength one. */
const force = (power, reach) => power * (reach / 4) ** 2;

/** What the particles of a layer shine together: {x, y, z, strength}, null — nothing. ``list`` — those alive, each with ``shown`` and ``lamp``, ``many`` — how many there may be,
 *  ``ends`` — where its lightnings strike: one is as bright at its end as at its beginning. */
export function together(list, many, ends = []) {
  let sum = 0, square = 0, x = 0, y = 0, z = 0;
  for (const p of list) { const w = Math.max(0, p.shown * p.lamp); sum += w; square += w * w; x += p.x * w; y += p.y * w; z += p.z * w; }
  if (sum < 1e-4) return null;
  const each = square / sum, middle = [x / sum, y / sum, z / sum];
  if (ends.length) for (let k = 0; k < 3; k += 1) middle[k] = (middle[k] + ends.reduce((all, e) => all + e[k], 0) / ends.length) / 2;
  return { x: middle[0], y: middle[1], z: middle[2], strength: each * Math.min(1, sum / each / Math.max(1, SEEN * many)) };
}
/** How strongly the node of the lamp shines for a particle. */
export const lampAt = (plan, p) => control(plan.nodes, plan.lamp.drive, p.age / p.life, p.random, p.fell);
export const stepOf = many => Math.max(1, Math.floor(many / ASKED));

/** What a particle is lit by, for the programs of looks.mjs: ``p`` — its point before the eye, ``n`` — where it faces, ``wrap`` — how far the light goes round its edge. */
export const LAMP_HEAD = /* glsl */`
#ifdef LAMPS
uniform vec4 lampAt[LAMPS]; uniform vec3 lampTone[LAMPS]; uniform int lampMany, lampOwn;
varying vec3 eye_; varying vec4 mid_;
vec3 lamps_(vec2 place_) {
  vec3 sum = vec3(0.0), p = eye_, n = normal_; float wrap = 0.55;
  #ifdef FIRM
  n = normalize(n); if (n.z < 0.0) n = -n; wrap = 0.12;
  #else
  vec2 off = (eye_.xy - mid_.xy) / max(mid_.w, 0.0001); n = vec3(off, sqrt(max(0.04, 1.0 - dot(off, off)))); n = normalize(n); p = mid_.xyz + n * mid_.w * 0.6;
  #endif
  for (int i = 0; i < LAMPS; i++) {
    if (i >= lampMany) break; if (i == lampOwn) continue;
    vec3 to = lampAt[i].xyz - p; float d2 = dot(to, to), reach2 = lampAt[i].w * lampAt[i].w, k = d2 / reach2, left = clamp(1.0 - k * k, 0.0, 1.0);
    sum += lampTone[i] * (left * left / (d2 + ${SOFT} * reach2) * clamp((dot(n, to) / sqrt(d2 + 0.0001) + wrap) / (1.0 + wrap), 0.0, 1.0));
  }
  return sum;
}
#endif
`;

export class Lamps {
  constructor(THREE) {
    const all = make => Array.from({ length: LAMPS }, make);
    Object.assign(this, { THREE, list: [], uniforms: { lampAt: { value: all(() => new THREE.Vector4()) }, lampTone: { value: all(() => new THREE.Vector3()) }, lampMany: { value: 0 } } });
  }
  /** The lamps of this moment: [{id, at — a point of the world, colour, power, reach}]; the brightest of them light the bodies seen by ``camera``. */
  set(found, camera) {
    const { lampAt, lampTone, lampMany } = this.uniforms, at = new this.THREE.Vector3();
    this.list = found.filter(l => l.power > 0.001).sort((a, b) => force(b.power, b.reach) - force(a.power, a.reach)).slice(0, LAMPS);
    lampMany.value = this.list.length; if (!this.list.length) return;
    camera.updateMatrixWorld();
    this.list.forEach((l, i) => { at.copy(l.at).applyMatrix4(camera.matrixWorldInverse); lampAt.value[i].set(at.x, at.y, at.z, l.reach); lampTone.value[i].set(...l.colour).multiplyScalar(force(l.power, l.reach)); });
  }
  /** Which of them is the layer itself: it does not light itself. */
  of(id) { return this.list.findIndex(l => l.id === id); }
}

/** The lamps of three.js for what stands around: always as many, for with another number every program would be built anew. */
export class Around {
  constructor(THREE, scene) {
    const chunk = THREE.ShaderChunk, hard = 'max( pow( lightDistance, decayExponent ), 0.01 )';   // the same softness as for the particles
    chunk.lights_pars_begin = chunk.lights_pars_begin.replace(hard, `max( pow( lightDistance, decayExponent ) + cutoffDistance * cutoffDistance * ${SOFT}, 0.01 )`);
    this.lights = Array.from({ length: LAMPS }, () => new THREE.PointLight(0xffffff, 0, 1, 2));
    scene.add(...this.lights);
  }
  set(list) {
    this.lights.forEach((light, i) => {
      const l = list[i]; light.intensity = 0; if (!l) return;
      light.position.copy(l.at); light.color.setRGB(...l.colour); light.distance = l.reach; light.intensity = force(l.power, l.reach) * Math.PI;
    });
  }
}
