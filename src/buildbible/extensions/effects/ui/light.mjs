// The light of the camera: what is brighter than the screen can show spills round itself, and the brightest goes to white. The scene is drawn
// into a picture that remembers any brightness, then its bright places are spread wide and laid over it.
import { FORMAT } from './format.mjs';

const STEPS = 6;
const PLAIN = /* glsl */`varying vec2 at; void main() { at = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;
const DOWN = /* glsl */`
varying vec2 at; uniform sampler2D map; uniform vec2 one; uniform float from;
vec3 bright(vec2 p) { vec3 c = min(texture2D(map, p).rgb, vec3(24.0)); if (from <= 0.0) return c; float most = max(c.r, max(c.g, c.b)), over = max(0.0, most - from); return c * over * over / (over + 0.35) / max(most, 0.0001); }
void main() {
  vec3 c = bright(at) * 0.25;
  for (int i = 0; i < 4; i++) { float x = i < 2 ? -1.0 : 1.0, y = i == 0 || i == 2 ? -1.0 : 1.0; c += bright(at + vec2(x, y) * one) * 0.125; c += bright(at + (i < 2 ? vec2(x * (i == 0 ? 1.0 : -1.0), 0.0) : vec2(0.0, i == 2 ? 1.0 : -1.0)) * one * 1.6) * 0.0625; }
  gl_FragColor = vec4(c, 1.0);
}`;
const UP = /* glsl */`
varying vec2 at; uniform sampler2D map; uniform vec2 one; uniform float share;
void main() {
  vec3 c = texture2D(map, at).rgb * 4.0;
  c += (texture2D(map, at + vec2(one.x, 0.0)).rgb + texture2D(map, at - vec2(one.x, 0.0)).rgb + texture2D(map, at + vec2(0.0, one.y)).rgb + texture2D(map, at - vec2(0.0, one.y)).rgb) * 2.0;
  c += texture2D(map, at + one).rgb + texture2D(map, at - one).rgb + texture2D(map, at + vec2(one.x, -one.y)).rgb + texture2D(map, at - vec2(one.x, -one.y)).rgb;
  gl_FragColor = vec4(c / 16.0 * share, 1.0);
}`;
const LAST = /* glsl */`
varying vec2 at; uniform sampler2D map, spilt; uniform float power; uniform vec4 ground;
// Each colour comes to its end by itself, as on a film: a hot orange goes through yellow to white and not to pink.
vec3 shown(vec3 c) { float m = max(c.r, max(c.g, c.b)); c = mix(c, vec3(m), smoothstep(2.0, 16.0, m) * 0.35); return mix(c, 0.6 + 0.4 * (1.0 - exp(-(c - 0.6) / 0.4)), step(0.6, c)); }
void main() {
  vec4 c = texture2D(map, at); c.rgb += texture2D(spilt, at).rgb * power; c.rgb = shown(c.rgb); c.a = min(1.0, c.a);
  c.rgb += ground.rgb * ground.a * (1.0 - c.a); c.a = max(ground.a, max(c.a, max(c.r, max(c.g, c.b))));
  // the page lays pictures over each other by what the eye sees, not by light
  vec3 whole = c.rgb / max(c.a, 0.0001); whole = mix(whole * 12.92, 1.055 * pow(max(whole, vec3(0.0)), vec3(1.0 / 2.4)) - 0.055, step(0.0031308, whole));
  gl_FragColor = vec4(whole * c.a, c.a);
}`;

/** The light an effect asks for, null — it is drawn as it always was. */
export const lightOf = effect => { const l = effect?.stage?.light; return l?.power > 0 ? { power: l.power, reach: l.reach ?? FORMAT.light.reach[2] } : null; };
/** Draws a scene with the light of its effect or without; ``kept`` — where the light of this renderer is held between the pictures. */
export function shine(THREE, renderer, scene, camera, light, kept, ground = null) {
  if (!light) { renderer.render(scene, camera); return; }
  (kept.light ??= new Light(THREE, renderer)).render(scene, camera, { ...light, ground });
}

export class Light {
  constructor(THREE, renderer) {
    Object.assign(this, { THREE, renderer, size: new THREE.Vector2(), scene: new THREE.Scene(), eye: new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1), old: new THREE.Vector4(), steps: [] });
    this.sheet = new THREE.Mesh(new THREE.PlaneGeometry(2, 2)); this.sheet.frustumCulled = false; this.scene.add(this.sheet);
    const make = (fragmentShader, uniforms, how = {}) => new THREE.ShaderMaterial({ vertexShader: PLAIN, fragmentShader, uniforms, depthTest: false, depthWrite: false, toneMapped: false, blending: THREE.NoBlending, ...how });
    this.down = make(DOWN, { map: { value: null }, one: { value: new THREE.Vector2() }, from: { value: 0 } });
    this.up = make(UP, { map: { value: null }, one: { value: new THREE.Vector2() }, share: { value: 1 } }, { blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, transparent: true });
    this.last = make(LAST, { map: { value: null }, spilt: { value: null }, power: { value: 1 }, ground: { value: new THREE.Vector4() } });
  }

  #fit() {
    const { THREE, size } = this; this.renderer.getDrawingBufferSize(size);
    if (this.whole && this.whole.width === size.x && this.whole.height === size.y) return;
    this.#drop();
    const how = { type: THREE.HalfFloatType, format: THREE.RGBAFormat, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: false };
    this.whole = new THREE.WebGLRenderTarget(size.x, size.y, { ...how, samples: 4, depthBuffer: true });
    let w = size.x, h = size.y;
    for (let i = 0; i < STEPS && Math.min(w, h) > 8; i += 1) { w = Math.max(2, w >> 1); h = Math.max(2, h >> 1); this.steps.push(new THREE.WebGLRenderTarget(w, h, { ...how, depthBuffer: false })); }
  }
  #pass(material, to) { this.sheet.material = material; this.renderer.setRenderTarget(to); this.renderer.render(this.scene, this.eye); }

  /** Draws the scene with its light: ``power`` — how much is spilt, ``reach`` — how far, 0…1, ``from`` — the brightness it begins with. */
  render(scene, camera, { power = 1, reach = 0.6, from = 0.85, ground = null } = {}) {
    this.#fit();
    const { renderer, steps, down, up, last } = this, auto = renderer.autoClear;
    renderer.autoClear = true; renderer.setRenderTarget(this.whole); renderer.render(scene, camera);
    renderer.autoClear = false;
    steps.forEach((to, i) => { const was = i ? steps[i - 1] : this.whole; down.uniforms.map.value = was.texture; down.uniforms.one.value.set(1 / was.width, 1 / was.height); down.uniforms.from.value = i ? 0 : from; this.#pass(down, to); });
    for (let i = steps.length - 1; i > 0; i -= 1) { up.uniforms.map.value = steps[i].texture; up.uniforms.one.value.set(1 / steps[i].width, 1 / steps[i].height); up.uniforms.share.value = 0.35 + 0.75 * reach; this.#pass(up, steps[i - 1]); }
    last.uniforms.map.value = this.whole.texture; last.uniforms.spilt.value = steps[0]?.texture || null; last.uniforms.power.value = power * 0.55;
    if (ground) last.uniforms.ground.value.set(ground.r, ground.g, ground.b, 1); else last.uniforms.ground.value.set(0, 0, 0, 0);
    this.#pass(last, null);
    renderer.autoClear = auto;
  }
  #drop() { this.whole?.dispose(); for (const one of this.steps) one.dispose(); this.whole = null; this.steps = []; }
  dispose() { this.#drop(); this.sheet.geometry.dispose(); for (const m of [this.down, this.up, this.last]) m.dispose(); }
}
