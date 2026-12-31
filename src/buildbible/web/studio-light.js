// Light of the 3D window as sets a photographer would name: what they are for is said in the hint. Every set is a
// backdrop, a sky, up to three lamps and a soft shadow on the floor. Lamps stand round the figure and turn with it,
// so its face is lit whichever way the file looks. three.js comes from the caller (viewer3d.js).

// dim: how dark the corners of the backdrop get. lamps: [turn from the front in degrees, height in degrees, colour, power]; the first one makes the shadow.
export const LIGHTS = [
  { id: 'plain', title: 'Обычный', hint: 'Тёмный фон, без тени', top: 0x111a21, floor: 0x111a21, tone: 'film', exposure: 1, room: 1, sky: [0xf2f5f8, 0x1b2a36, 1.1],
    lamps: [[37, 45, 0xffffff, 1.6], [225, 28, 0x9fc8ee, 0.7]], shadow: 0, grid: 1 },
  { id: 'studio', title: 'Студия', hint: 'Мягкий свет спереди, подсветка сзади, тень на полу: общий осмотр', top: 0x1b252c, floor: 0x3a474f, dim: 0.5, tone: 'true', exposure: 0.85, room: 0.95, sky: [0xffffff, 0xd0d6da, 2.4],
    lamps: [[30, 36, 0xfff4e6, 1.7], [-50, 8, 0xe6eeff, 1.1], [165, 36, 0xeaf6ff, 2.6]], shadow: 0.55, soft: 5, grid: 0.35 },
  { id: 'rake', title: 'Скользящий', hint: 'Низкий боковой свет: видны складки, вмятины и ступеньки', top: 0x20262b, floor: 0x343b41, dim: 0.4, tone: 'true', exposure: 1.1, room: 0.12, sky: [0xffffff, 0x404040, 0.22],
    lamps: [[86, 14, 0xffffff, 4.2], [190, 30, 0xbcd4ff, 0.8]], shadow: 0.55, soft: 3, grid: 0.35 },
  { id: 'edge', title: 'Контур', hint: 'Свет сзади с двух сторон: читается силуэт', top: 0x0b0f13, floor: 0x161d23, dim: 0.3, tone: 'film', exposure: 1.1, room: 0.1, sky: [0xffffff, 0x000000, 0.12],
    lamps: [[142, 34, 0xffffff, 4.5], [-142, 34, 0xcfe2ff, 4.5]], shadow: 0.5, soft: 5, grid: 0.35 },
  { id: 'day', title: 'Улица', hint: 'Солнце и небо, чёткая тень: как в игре под открытым небом', top: 0x86a9c4, floor: 0xb1b3a6, tone: 'film', exposure: 1.0, room: 0.6, sky: [0xcfe6ff, 0x7d7a5e, 1.5],
    lamps: [[52, 52, 0xffedd0, 4.2], [200, 20, 0xbcd8ff, 0.5]], shadow: 0.5, soft: 2, grid: 0.25 },
  { id: 'flat', title: 'Ровный', hint: 'Без теней и бликов: цвет таким, какой он в текстуре', top: 0x9aa1a7, floor: 0x9aa1a7, tone: 'none', exposure: 1, room: 0, sky: [0xffffff, 0xffffff, 3.1], lamps: [], shadow: 0, grid: 0.3 },
];
export const lightOf = id => LIGHTS.find(l => l.id === id) || LIGHTS[0];
const RAD = Math.PI / 180;

/** The lamps, the shadow and the floor of one scene. */
export class StudioLight {
  constructor(T, scene) {
    this.T = T; this.scene = scene;
    this.sky = new T.HemisphereLight(0xffffff, 0x000000, 1);
    this.lamps = [0, 1, 2].map(() => new T.DirectionalLight(0xffffff, 1));
    const main = this.lamps[0];
    main.shadow.mapSize.set(1024, 1024);  // together with `soft` it makes a blurred edge
    main.shadow.camera.near = 0.01;
    this.floor = new T.Mesh(new T.PlaneGeometry(1, 1), new T.ShadowMaterial({ color: 0x0a0d10, opacity: 0.4, depthWrite: false }));
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.receiveShadow = true;
    this.floor.frustumCulled = false;
    this.floor.userData.stage = true;
    scene.add(this.sky, this.floor, ...this.lamps, ...this.lamps.map(l => l.target));
    this.at = new T.Vector3(); this.reach = 1; this.front = 0;
    this.set('plain');
  }

  set(id) {
    const o = this.preset = lightOf(id);
    this.sky.color.set(o.sky[0]); this.sky.groundColor.set(o.sky[1]); this.sky.intensity = o.sky[2];
    this.lamps.forEach((lamp, i) => {
      const own = o.lamps[i];
      lamp.visible = Boolean(own);
      if (!own) return;
      lamp.color.set(own[2]); lamp.intensity = own[3];
    });
    this.lamps[0].castShadow = o.shadow > 0;
    this.lamps[0].shadow.radius = o.soft || 1;
    this.floor.visible = o.shadow > 0;
    this.floor.material.opacity = o.shadow;
    this.aim(this.at, this.reach, this.front);
  }

  /** The figure stands at `at`, is `reach` metres big and looks `front` radians from +Z. */
  aim(at, reach, front = this.front) {
    const o = this.preset, main = this.lamps[0];
    if (at !== this.at) this.at.copy(at);
    this.reach = Math.max(1e-3, reach); this.front = front;
    this.lamps.forEach((lamp, i) => {
      const own = o.lamps[i];
      if (!own) return;
      const turn = front + own[0] * RAD, up = own[1] * RAD, far = this.reach * 3;
      lamp.position.set(Math.sin(turn) * Math.cos(up), Math.sin(up), Math.cos(turn) * Math.cos(up)).multiplyScalar(far).add(this.at);
      lamp.target.position.copy(this.at);
    });
    const c = main.shadow.camera, r = this.reach * 1.15;
    if (Math.abs(c.right - r) > r * 1e-3) { c.left = -r; c.right = r; c.top = r; c.bottom = -r; c.far = this.reach * 7; c.updateProjectionMatrix(); main.shadow.normalBias = r * 0.012; main.shadow.bias = -0.0006; }
    this.floor.position.set(this.at.x, 0, this.at.z);
    this.floor.scale.setScalar(this.reach * 8);
  }

  dispose() { this.floor.geometry.dispose(); this.floor.material.dispose(); this.lamps[0].shadow.dispose(); }
}

/** Lines on the floor: squares, every fifth line brighter, red along X and green along Z, melting into the backdrop. */
export class FloorLines {
  constructor(T) {
    this.material = new T.ShaderMaterial({ transparent: true, depthWrite: false, toneMapped: false, side: T.DoubleSide,
      uniforms: { cell: { value: 0.1 }, axes: { value: 1 }, mid: { value: new T.Vector2() }, far: { value: 5 }, power: { value: 0.3 }, ink: { value: new T.Color() } },
      vertexShader: 'varying vec2 own; varying vec2 world; void main() { own = position.xz; vec4 at = modelMatrix * vec4(position, 1.0); world = at.xz; gl_Position = projectionMatrix * viewMatrix * at; }',
      fragmentShader: `uniform float cell; uniform float axes; uniform vec2 mid; uniform float far; uniform float power; uniform vec3 ink; varying vec2 own; varying vec2 world;
float squares(vec2 p) { vec2 w = fwidth(p), g = abs(fract(p - 0.5) - 0.5) / max(w, 1e-6); return (1.0 - min(min(g.x, g.y), 1.0)) * (1.0 - smoothstep(0.15, 0.5, max(w.x, w.y))); }
float along(float d) { return 1.0 - smoothstep(0.6, 1.9, abs(d) / max(fwidth(d), 1e-6)); }
void main() { float a = max(squares(own / cell) * 0.34, squares(own / (cell * 5.0))) * power; vec3 c = ink;
  float x = along(world.y) * axes, z = along(world.x) * axes;
  c = mix(c, vec3(0.86, 0.24, 0.22), x); c = mix(c, vec3(0.36, 0.72, 0.30), z); a = max(a, max(x, z) * 0.62);
  gl_FragColor = vec4(c, a * (1.0 - smoothstep(far * 0.2, far, length(own - mid))));
#include <colorspace_fragment>
}` });
    this.mesh = new T.Mesh(new T.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), this.material);
    this.mesh.frustumCulled = false; this.mesh.userData.stage = true; this.mesh.renderOrder = -1;
  }
  /** `cell` — one square in metres, `span` — the size of the figure. */
  set(preset, cell, span) {
    const u = this.material.uniforms, low = preset.floor, light = ((low >> 16) + (low >> 8 & 255) + (low & 255)) / 765;
    u.cell.value = cell; u.far.value = Math.max(span * 6, 3 * cell); u.power.value = preset.grid; u.ink.value.set(light > 0.45 ? 0x1c262d : 0xa9c4d0);
    this.mesh.geometry.dispose();
    this.mesh.geometry = this.mesh.geometry.clone();
    const p = this.mesh.geometry.attributes.position, r = u.far.value + cell * 5;
    for (let i = 0; i < p.count; i += 1) p.setXYZ(i, Math.sign(p.getX(i)) * r, 0, Math.sign(p.getZ(i)) * r);
  }
  /** The lines go under a figure that stays: they fade round it, x and z from their middle, and the axes of the world are not on them. */
  goes(moves, x, z) { this.material.uniforms.axes.value = moves ? 0 : 1; this.material.uniforms.mid.value.set(x, z); }
  dispose() { this.mesh.removeFromParent(); this.mesh.geometry.dispose(); this.material.dispose(); }
}

/** What stands behind the figure: one colour above, another at the floor, no line between them. */
export class Backdrop {
  constructor(T) {
    this.scene = new T.Scene();
    this.camera = new T.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.material = new T.ShaderMaterial({ depthTest: false, depthWrite: false, toneMapped: false, uniforms: { top: { value: new T.Color() }, low: { value: new T.Color() }, dim: { value: 0 } },
      vertexShader: 'varying vec2 at; void main() { at = position.xy; gl_Position = vec4(position.xy, 0.0, 1.0); }',
      fragmentShader: `uniform vec3 top; uniform vec3 low; uniform float dim; varying vec2 at;
void main() { vec3 c = mix(low, top, smoothstep(-0.7, 0.9, at.y)) * (1.0 - dim * smoothstep(0.35, 1.35, length(at * vec2(1.0, 0.75))));
  gl_FragColor = vec4(c, 1.0);
#include <colorspace_fragment>
  gl_FragColor.rgb += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;  // no bands in the dark
}` });
    const quad = new T.Mesh(new T.PlaneGeometry(2, 2), this.material);
    quad.frustumCulled = false;
    this.scene.add(quad);
  }
  set(preset) { this.material.uniforms.top.value.set(preset.top); this.material.uniforms.low.value.set(preset.floor); this.material.uniforms.dim.value = preset.dim || 0; }
  dispose() { this.material.dispose(); }
}
