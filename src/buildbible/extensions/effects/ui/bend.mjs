// The air an effect bends: heat trembles over a fire, a blast pushes the picture away, a hole winds it round. What is seen through such a particle is
// taken from a place aside. The particles say how far aside into a picture of their own, then what the scene has drawn is read by it.
import { AIR, SOLID } from './bend-look.mjs';
import { screen, sheetOf } from './light.mjs';

const MOST = 0.22;   // of the picture: many particles over each other would tear it

// what stands before the air is not seen through it: ``deep`` — how far everything solid is, the third number of ``bent`` — how far the air is
const ASIDE = `varying vec2 at; uniform sampler2D map, bent, deep; uniform vec4 eye;
float stands(vec2 p) { float d = texture2D(deep, p).r * 2.0 - 1.0; return -(eye.y - d * eye.w) / (d * eye.z - eye.x); }
vec2 aside() {
  vec4 air = texture2D(bent, at); vec2 off = air.xy; float far = length(off); if (far > ${MOST}) off *= ${MOST} / far;
  return air.a > 0.0 && stands(at + off) < air.z / air.a - 0.02 ? vec2(0.0) : off;
}`;
// glass and hot air part the colours a little, at most by a thousandth of the picture
const BENT = /* glsl */`${ASIDE}
void main() {
  vec2 off = aside(); vec4 c = texture2D(map, at + off); float far = length(off); if (far < 3e-5) { gl_FragColor = c; return; }
  vec2 part = off * min(0.07, 0.001 / far); gl_FragColor = vec4(texture2D(map, at + off - part).r, c.g, texture2D(map, at + off + part).b, c.a);
}`;
const UNDER = /* glsl */`${ASIDE}
void main() { vec2 off = aside(); if (dot(off, off) < 1e-8) discard; gl_FragColor = vec4(texture2D(map, at + off).rgb, 1.0); }`;

/** What bends the air of a renderer, kept between its pictures; null — nothing does (``asked``). ``solid`` — something in the scene may hide the air behind it. */
export function airOf(THREE, renderer, asked, kept, solid = false) { if (!asked) return null; const air = kept.air ??= new Air(THREE, renderer); air.solid = solid; return air; }

export class Air {
  constructor(THREE, renderer) {
    const eye = new THREE.Vector4(), both = () => ({ map: { value: null }, bent: { value: null }, deep: { value: null }, eye: { value: eye } });
    Object.assign(this, { THREE, renderer, eye, solid: false, size: new THREE.Vector2(), sheet: sheetOf(THREE, renderer), clear: new THREE.Color(), dark: new THREE.MeshBasicMaterial({ colorWrite: false }), last: screen(THREE, BENT, both()),
      under: screen(THREE, UNDER, both(), { transparent: true, blending: THREE.CustomBlending, blendSrc: THREE.OneMinusDstAlphaFactor, blendDst: THREE.OneFactor }) });
  }
  /** The picture of how far aside every point looks; the size of what is drawn. */
  into() {
    const { THREE, renderer, size } = this; renderer.getDrawingBufferSize(size);
    if (this.far?.width !== size.x || this.far.height !== size.y) { this.#drop(); this.far = new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, format: THREE.RGBAFormat, generateMipmaps: false, depthTexture: new THREE.DepthTexture(size.x, size.y) }); }
    return this.far;
  }
  #measure(scene, camera) {
    const { renderer, clear, dark, solid } = this, far = this.into(), { autoClear } = renderer, { mask } = camera.layers, { overrideMaterial, background, matrixWorldAutoUpdate } = scene, alpha = renderer.getClearAlpha();
    renderer.getClearColor(clear); renderer.setClearColor(0, 0); renderer.setRenderTarget(far); renderer.autoClear = true; scene.background = null; scene.matrixWorldAutoUpdate = false;
    if (solid) { scene.overrideMaterial = dark; camera.layers.set(SOLID); renderer.render(scene, camera); renderer.autoClear = false; }
    scene.overrideMaterial = null; camera.layers.set(AIR); renderer.render(scene, camera);
    camera.layers.mask = mask; Object.assign(scene, { overrideMaterial, background, matrixWorldAutoUpdate }); renderer.setClearColor(clear, alpha); renderer.autoClear = autoClear;
    const p = camera.projectionMatrix.elements; this.eye.set(p[10], p[14], p[11], p[15]);
    for (const { uniforms } of [this.last, this.under]) { uniforms.bent.value = far.texture; uniforms.deep.value = far.depthTexture; }
  }
  /** What the scene has drawn into ``from`` is drawn into ``to`` as it is seen through the air. */
  bend(scene, camera, from, to) {
    const { last } = this; this.#measure(scene, camera); last.uniforms.map.value = from; this.sheet.pass(last, to);
  }
  /** The same for what stands on the canvas. */
  canvas(scene, camera) {
    const { THREE, renderer } = this; this.into();
    if (this.copy?.image.width !== this.size.x || this.copy.image.height !== this.size.y) { this.copy?.dispose(); this.copy = new THREE.FramebufferTexture(this.size.x, this.size.y); }
    renderer.setRenderTarget(null); renderer.copyFramebufferToTexture(this.copy); this.bend(scene, camera, this.copy, null);
  }
  /** What lies behind the canvas on the page is drawn under the effect where the air is bent: ``picture`` — a texture of it. */
  page(picture) { const { under } = this; under.uniforms.map.value = picture; const auto = this.renderer.autoClear; this.renderer.autoClear = false; this.sheet.pass(under, null); this.renderer.autoClear = auto; }
  #drop() { this.far?.depthTexture.dispose(); this.far?.dispose(); this.far = null; }
  dispose() { this.#drop(); this.copy?.dispose(); this.sheet.dispose(); for (const m of [this.last, this.under, this.dark]) m.dispose(); }
}
