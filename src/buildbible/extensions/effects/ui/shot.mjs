// The pictures of an effect for a file: each is drawn in the size asked, with the way things go while the shutter of a camera is open, and
// keeps in every point how much of the background is seen through it. «Атлас» and «Кадры и ролик» take their pictures here.
import { airOf } from './bend.mjs';
import { adder, lightOf, Light, screen, sheetOf } from './light.mjs';

const SHUTTER = 0.5;   // of the time of a picture: 180 degrees, as a film camera is set
const LAST = /* glsl */`
varying vec2 at; uniform sampler2D map; uniform vec4 ground; uniform float turn;
float dice(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973)); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float most(vec4 c) { return max(c.a, max(c.r, max(c.g, c.b))); }
void main() {
  vec4 c = texture2D(map, at); float a = clamp(most(c), 0.0, 1.0);
  // half a step of the 256 a picture has, at random: a slow fade does not fall into stripes
  float grain = (dice(gl_FragCoord.xy + turn * 17.0) + dice(gl_FragCoord.yx + turn * 31.0 + 7.0) - 1.0) / 255.0;
  if (ground.a > 0.5) { gl_FragColor = vec4(c.rgb + ground.rgb * (1.0 - a) + grain * step(0.0005, a), 1.0); return; }
  // where there is almost nothing the colour comes from round it: a film packs squares of points, and black ones would leave a dark edge
  vec4 near = c; float much = a;
  for (int i = 1; i < 12; i++) { if (much > 0.02) break; near = textureLod(map, at, float(i)); much = most(near); }
  gl_FragColor = vec4(clamp(near.rgb / max(much, 0.00001), 0.0, 1.0), a + grain * step(0.0005, a));
}`;

/** ``art`` — the drawing with the effect in ``world``, ``cam`` — the camera (``pose(t)`` puts it where it is at a second, when it goes), ``frameOf`` — where its layers hang. */
export class Shot {
  constructor(THREE, { art, world, cam, effect, frameOf }) {
    const output = new THREE.WebGLRenderer({ antialias: true, alpha: true, premultipliedAlpha: false, preserveDrawingBuffer: true });
    output.setClearColor(0x000000, 0);
    Object.assign(this, { THREE, art, world, kept: {}, cam, frameOf, output, light: lightOf(effect), duration: effect.duration, round: Boolean(effect.loop), sheet: sheetOf(THREE, output), add: adder(THREE), turn: 0 });
    art.hdr = Boolean(this.light);
    this.last = screen(THREE, LAST, { map: { value: null }, ground: { value: new THREE.Vector4() }, turn: { value: 0 } });
  }
  get canvas() { return this.output.domElement; }

  size(width, height) {
    if (this.picture?.width === width && this.picture.height === height) return;
    const { THREE } = this; this.#drop();
    this.output.setSize(width, height, false);
    this.picture = new THREE.WebGLRenderTarget(width, height, { type: THREE.HalfFloatType, format: THREE.RGBAFormat, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: true, depthBuffer: false });
    if (!this.light) this.copy = new THREE.FramebufferTexture(width, height);
  }

  /** The effect at the second ``t`` → the canvas. ``fps`` — how often pictures come, ``blur`` — how many moments of the open shutter are
   *  added up (1 — none), ``ground`` — {r, g, b} under it, 0…1; without it the picture is see-through. */
  frame(t, { fps = 24, blur = 1, ground = null } = {}) {
    const { THREE, output, world, cam, art, picture, last, add } = this, n = Math.max(1, blur);
    const moments = Array.from({ length: n }, (_, i) => () => { const now = n > 1 ? t + (i + 0.5) / n * SHUTTER / fps : t, at = this.round && now > this.duration ? now - this.duration : Math.min(this.duration, now); this.pose?.(at); art.draw(at, cam, { frameOf: this.frameOf }); });
    cam.updateMatrixWorld();
    const air = () => airOf(THREE, output, art.bends, this.kept);
    if (this.light) (this.kept.light ??= new Light(THREE, output)).render(world, cam, { ...this.light, moments, to: picture, air });
    else {
      // the canvas is drawn with soft edges and put into the picture once for every moment
      const auto = output.autoClear;
      output.setRenderTarget(picture); output.clear(); add.uniforms.share.value = 1 / n; add.uniforms.map.value = this.copy;
      for (const moment of moments) {
        moment(); output.autoClear = true; output.setRenderTarget(null); output.render(world, cam); air()?.canvas(world, cam); output.copyFramebufferToTexture(this.copy);
        output.autoClear = false; this.sheet.pass(add, picture);
      }
      output.autoClear = auto;
    }
    last.uniforms.map.value = picture.texture; last.uniforms.turn.value = (this.turn = (this.turn + 1) % 61);
    if (ground) last.uniforms.ground.value.set(ground.r, ground.g, ground.b, 1); else last.uniforms.ground.value.set(0, 0, 0, 0);
    this.sheet.pass(last, null);
    return this.canvas;
  }

  /** The points of the last picture, RGBA, from its lowest line up. */
  points(into) {
    const gl = this.output.getContext(), { width, height } = this.picture;
    const out = into?.length === width * height * 4 ? into : new Uint8Array(width * height * 4);
    this.output.setRenderTarget(null); gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, out);
    return out;
  }

  /** What of the picture is drawn on at any time of the effect: {left, right, top, bottom} in shares of it, null — nothing. */
  inked(aspect, looks = 24) {
    const wide = aspect > 1 ? 256 : Math.round(256 * aspect), high = Math.round(wide / aspect), flat = document.createElement('canvas');
    this.size(wide, high); flat.width = wide; flat.height = high;
    const ctx = flat.getContext('2d', { willReadFrequently: true });
    for (let i = 0; i < looks; i += 1) ctx.drawImage(this.frame((i + 0.5) / looks * this.duration), 0, 0);
    const { data } = ctx.getImageData(0, 0, wide, high); let left = wide, right = -1, top = high, bottom = -1;
    for (let y = 0; y < high; y += 1) for (let x = 0; x < wide; x += 1) if (data[(y * wide + x) * 4 + 3] > 20) { left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y); }
    return right < 0 ? null : { left: left / wide, right: (right + 1) / wide, top: top / high, bottom: (bottom + 1) / high };
  }

  #drop() { this.picture?.dispose(); this.copy?.dispose(); this.picture = this.copy = null; }
  dispose() {
    this.#drop(); this.kept.light?.dispose(); this.kept.air?.dispose(); this.sheet.dispose(); this.add.dispose(); this.last.dispose(); this.art.dispose();
    this.output.dispose(); this.output.forceContextLoss();
  }
}
