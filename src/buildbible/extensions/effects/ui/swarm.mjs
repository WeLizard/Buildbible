// A crowd: so many particles that the processor cannot keep up with them, so the video card counts them. How each is born is told by
// particles.mjs, as for any layer; its way, its look and the order of drawing are programs made here out of the graph of the layer. They
// are the formulas of flow.mjs and cloud.mjs line by line: whoever changes one changes the other. A second opened at once shows the same
// as one that has been played up to: every particle goes from its birth by whole steps of a clock, and the rest of a step is never kept.
import { compileFlow, signal } from './flow.mjs';
import { birthOf, comesFrom, holdOf } from './particles.mjs';
import { FORMAT } from './format.mjs';
import { keyed } from './keys.mjs';

/** From so many particles on the card is quicker. What is drawn between particles needs to know them all at once, so such layers stay with the processor. */
export const crowd = { from: 500, able: null };
/** Whether the card of this device can count into numbers with a point: nearly every one can; without it only some of a crowd is shown. */
function able() {
  if (crowd.able === null) {
    const gl = globalThis.document?.createElement('canvas').getContext('webgl2');
    crowd.able = Boolean(gl?.getExtension('EXT_color_buffer_float')) && gl.getParameter(gl.MAX_DRAW_BUFFERS) >= 8; gl?.getExtension('WEBGL_lose_context')?.loseContext();
  }
  return crowd.able;
}
export const crowded = l => l.particleCount > crowd.from && able() && !(l.flow && compileFlow(l.flow).path.some(n => FORMAT.large.without.includes(n.type)));
const STEPS = 12, CLOCK = 60;   // whole steps counted in one pass; steps in a second
const FIELD = 200 * Math.PI;   // the field of whirls is the same again so far along: the card counts with few digits, so the place in it is kept near

const HEAD = /* glsl */`precision highp float; precision highp int; precision highp sampler2D;
uniform float P[VALUES]; uniform vec3 C[COLOURS];
uniform sampler2D born0, born1, born2, born3; uniform float now, drag, gravity, seed, late;
float smooth_(float v) { v = clamp(v, 0.0, 1.0); return v * v * (3.0 - 2.0 * v); }
float hash_(float n) { return fract(sin(n * 127.1) * 43758.5453); }
float unrest_(float v) { float i = floor(v), t = smooth_(v - i); return hash_(i) * (1.0 - t) + hash_(i + 1.0) * t; }
float field_(vec3 p, float k) { return sin(p.x + 1.7 * k) * cos(1.3 * p.y - 0.9 * k) + sin(0.9 * p.y + 2.1 * p.z + k) * 0.7 + cos(1.7 * p.z - 1.1 * p.x + 2.3 * k) * 0.6; }
float twice_(vec3 p, float k) { return field_(p, k) + 0.45 * field_(2.1 * p + vec3(3.1, -1.7, 0.6), k + 2.4); }
vec3 curl_(vec3 p) {
  const vec3 e = vec3(0.05, 0.0, 0.0);
  return vec3(twice_(p + e.yxy, 2.0) - twice_(p - e.yxy, 2.0) - twice_(p + e.yyx, 1.0) + twice_(p - e.yyx, 1.0),
    twice_(p + e.yyx, 0.0) - twice_(p - e.yyx, 0.0) - twice_(p + e.xyy, 2.0) + twice_(p - e.xyy, 2.0),
    twice_(p + e.xyy, 1.0) - twice_(p - e.xyy, 1.0) - twice_(p + e.yxy, 0.0) + twice_(p - e.yxy, 0.0)) * 4.0;
}
mat3 stood_(float turn, float lean) { float c = cos(turn), s = sin(turn), k = cos(lean), m = sin(lean); return mat3(c, s, 0.0, -s * k, c * k, m, s * m, -c * m, k); }
// Out of an obstacle: away — how far it is, less than nothing inside, and which way leads out. Says whether it was met.
bool met_(vec4 away, float bounce, float friction, inout vec3 at, inout vec3 go) {
  if (away.x >= 0.0) return false;
  at -= away.yzw * away.x; float into = dot(go, away.yzw); if (into >= 0.0) return false;
  vec3 along = go - away.yzw * into; float slide = length(along);
  go = along * (slide > 1e-6 ? max(0.0, 1.0 + friction * (1.0 + bounce) * into / slide) : 0.0) - away.yzw * (into * bounce);
  return true;
}
struct Born { vec3 at, go; vec2 middle; float birth, life, own, size, spin, spinY, deep; };
Born bornAt_(ivec2 c) { vec4 a = texelFetch(born0, c, 0), b = texelFetch(born1, c, 0), d = texelFetch(born2, c, 0), e = texelFetch(born3, c, 0); return Born(a.xyz, b.xyz, e.xy, a.w, b.w, d.x, d.y, d.z, d.w, e.z); }
`;
const CHAOS = {
  lorenz: 'float a = (q.x * 0.77 - q.y * 0.25) * 26.0, b = (q.x + q.y * 0.3) * 26.0, c = (q.z + 1.0) * 25.0, m = 10.0 * (b - a), n = a * (28.0 - c) - b; d = vec3((0.3 * m + 0.25 * n) / 12.506, (0.77 * n - m) / 12.506, (a * b - 8.0 / 3.0 * c) / 25.0) * 0.35;',
  aizawa: 'float a = q.x * 1.6, b = q.y * 1.6, c = q.z * 1.25 + 0.7; d = vec3(((c - 0.7) * a - 3.5 * b) / 1.6, (3.5 * a + (c - 0.7) * b) / 1.6, (0.6 + 0.95 * c - c * c * c / 3.0 - (a * a + b * b) * (1.0 + 0.25 * c) + 0.1 * c * a * a * a) / 1.25);',
  thomas: 'vec3 w = q * 4.2; d = (sin(w.yzx) - 0.19 * w) / 4.2 * 5.0;',
  halvorsen: 'vec3 w = q * 9.0 - 3.0; d = (-1.89 * w - 4.0 * w.yzx - 4.0 * w.zxy - w.yzx * w.yzx) / 9.0 * 0.45;',
};
const SIGNALS = {
  touch: p => `return fell_ < 0.0 ? 0.0 : ${p('soft')} > 0.001 ? smooth_(fell_ / ${p('soft')}) * v : v;`,
  wave: p => `return 0.5 - 0.5 * cos(6.283185307 * (${p('frequency')} * v + ${p('phase')}));`,
  kick: p => `return v < ${p('peak')} ? smooth_(v / ${p('peak')}) : exp(-${p('fall')} * (v - ${p('peak')}) / max(0.05, 1.0 - ${p('peak')})) * (1.0 - smooth_((v - 0.85) / 0.15));`,
  flicker: p => `return 1.0 - ${p('depth')} * unrest_(own_ * 97.0 + ${p('speed')} * v);`,
  bell: p => `float d = (v - ${p('peak')}) / ${p('width')}; return exp(-0.5 * d * d);`,
  spring: p => `return max(0.0, 1.0 - exp(-${p('fall')} * v) * cos(6.283185307 * ${p('times')} * v));`,
  window: p => `float e = max(0.001, ${p('edge')}); return smooth_((v - ${p('from')}) / e + 0.5) * (1.0 - smooth_((v - ${p('to')}) / e + 0.5));`,
  curve: p => `return v < 0.5 ? ${p('start')} + (${p('mid')} - ${p('start')}) * v * 2.0 : ${p('mid')} + (${p('end')} - ${p('mid')}) * (v * 2.0 - 1.0);`,
};
const MOTION = {
  wind: p => `go += vec3(${p('x')}, ${p('y')}, ${p('z')}) * h;`,
  gravity: p => `go.y -= ${p('g')} * h;`,
  vortex: p => `float c = cos(${p('speed')} * h), r = sin(${p('speed')} * h); go.xz = vec2(c * was.x - r * was.z, r * was.x + c * was.z);`,
  turbulence: p => `float phase = 6.283185307 * (${p('frequency')} * time + b.own); go += h * ${p('power')} * vec3(sin(phase), cos(phase * 1.17), sin(phase * 0.79));`,
  curl: p => `float on = (time + b.birth + late) * ${p('flow')}; go += curl_(vec3((at.x + b.at.x) * ${p('scale')} + seed, (at.y - on) * ${p('scale')}, (at.z + b.at.z) * ${p('scale')} + on * 0.6)) * ${p('power')} * h;`,
  attract: p => `vec3 d = vec3(${p('x')} - at.x - b.at.x, ${p('y')} - at.y, ${p('z')} - at.z - b.at.z); float far = length(d); go += d * (${p('power')} * h / max(0.05, far) * smooth_(far / max(0.001, ${p('near')}))); if (far < ${p('near')}) go *= exp(-8.0 * h * (1.0 - far / ${p('near')}));`,
  orbit: (p, n) => {
    const flat = n.params.axis === 'z', two = flat ? 'xy' : 'xz';
    return `vec2 r = vec2(at.x + b.at.x - b.middle.x, ${flat ? 'at.y - b.middle.y' : 'at.z + b.at.z'}); vec2 u = r / max(0.05, length(r)); vec2 g = go.${two}; float turn = (${p('speed')} - (u.x * g.y - u.y * g.x)) * (1.0 - exp(-6.0 * h)), into = -${p('pull')} * h; go.${two} = g + vec2(-u.y, u.x) * turn + u * into; go.${flat ? 'z' : 'y'} += ${p('lift')} * h;`;
  },
  chaos: (p, n) => `vec3 q = clamp(vec3(at.x + b.at.x - b.middle.x, at.z + b.at.z, at.y - b.middle.y) / max(0.01, ${p('size')}), -1.6, 1.6), d; { ${CHAOS[n.params.kind]} } go += (d.xzy * ${p('speed')} * ${p('size')} - go) * clamp(v, 0.0, 1.0);`,
  brake: p => `go *= exp(-${p('power')} * h);`,
};
/** What a particle strikes: it is put out of it and turned back, and has met it from then on. */
const STOPS = {
  floor: p => `if (at.y < ${p('level')} && go.y < 0.0 && before >= ${p('level')} - 1e-5) { hit = true; at.y = ${p('level')} + (${p('level')} - at.y) * ${p('bounce')} * v; go.y *= -${p('bounce')} * v; go.xz *= 1.0 - ${p('friction')}; }`,
  block: (p, n) => {
    const { form, side } = n.params, round = 'float long_ = length(q); q = long_ > 1e-6 ? q / long_ : vec3(1.0, 0.0, 0.0); far = long_ - half_;';
    return `mat3 r = stood_(radians(${p('turn')}), radians(${p('lean')})); vec3 q = (at + vec3(b.at.x, 0.0, b.at.z) - vec3(${p('x')}, ${p('y')}, ${p('z')})) * r; float half_ = ${p('size')} * 0.5, far; ${{
      plane: 'far = q.y; q = vec3(0.0, 1.0, 0.0);', ball: round, pillar: `float e = max(0.0, ${p('tall')} * 0.5 - half_); q.y -= clamp(q.y, -e, e); ${round}`,
      box: `vec3 e = abs(q) - vec3(half_, ${p('tall')} * 0.5, half_), s = vec3(q.x < 0.0 ? -1.0 : 1.0, q.y < 0.0 ? -1.0 : 1.0, q.z < 0.0 ? -1.0 : 1.0); far = max(e.x, max(e.y, e.z));
        if (far > 0.0) { e = max(e, 0.0); far = length(e); q = s * e / far; } else q = s * (e.x == far ? vec3(1.0, 0.0, 0.0) : e.y == far ? vec3(0.0, 1.0, 0.0) : vec3(0.0, 0.0, 1.0));`,
    }[form]} if (met_(vec4(${side === 'in' ? '-far' : 'far'} - ${p('gap')}, ${side === 'in' ? '-(r * q)' : 'r * q'}), ${p('bounce')} * v, ${p('friction')}, at, go)) hit = true;`;
  },
};
const LOOK = {
  size: p => `size = min(20.0, size * mix(${p('start')}, ${p('end')}, t));`,
  opacity: p => `alpha *= mix(${p('start')}, ${p('end')}, t);`,
  color: (p, n, c) => `colour = mix(${c('start')}, ${c('end')}, clamp(t, 0.0, 1.0));`,
  ramp: (p, n, c) => `{ float m = clamp(t, 0.0, 0.99999) * 3.0; colour = m < 1.0 ? mix(${c('a')}, ${c('b')}, m) : m < 2.0 ? mix(${c('b')}, ${c('c')}, m - 1.0) : mix(${c('c')}, ${c('d')}, m - 2.0); }`,
  glow: p => `glow = ${p('power')} * t;`,
  stretch: p => `stretch = ${p('amount')} * t; most = ${p('most')}; always = ${p('always')} * t;`,
  erode: () => 'erode = t;',
  pop: p => `size *= max(0.02, 1.0 - exp(-${p('speed')} * 1.6 * age) * cos(6.283185307 * ${p('speed')} * age) * ${p('power')} * t - (age < 0.02 ? 0.5 * ${p('power')} * t : 0.0));`,
};
const TURNS = /* glsl */`
uniform vec4 facing; uniform vec3 above, right_;
vec4 both_(vec4 a, vec4 b) { return vec4(a.w * b.xyz + b.w * a.xyz + cross(a.xyz, b.xyz), a.w * b.w - dot(a.xyz, b.xyz)); }
vec4 about_(vec3 axis, float a) { return vec4(axis * sin(a * 0.5), cos(a * 0.5)); }
vec4 euler_(vec3 a) { vec3 c = cos(a * 0.5), s = sin(a * 0.5); return vec4(s.x * c.y * c.z + c.x * s.y * s.z, c.x * s.y * c.z - s.x * c.y * s.z, c.x * c.y * s.z + s.x * s.y * c.z, c.x * c.y * c.z - s.x * s.y * s.z); }
vec4 between_(vec3 a, vec3 b) { float r = dot(a, b) + 1.0; return normalize(r < 1e-6 ? (abs(a.x) > abs(a.z) ? vec4(-a.y, a.x, 0.0, 0.0) : vec4(0.0, -a.z, a.y, 0.0)) : vec4(cross(a, b), r)); }
float onScreen_(vec3 v) { return atan(dot(v, above), dot(v, right_)) - 1.570796327; }
`;
const RAD = Math.PI / 180;

/** The programs of a graph: what goes on between two steps, and how a particle looks. ``how`` — what its body is (see cloud.mjs). */
function programsOf(plan, how) {
  const values = [], colours = [], made = new Map(), functions = [];
  const of = (list, name) => n => key => { let i = list.findIndex(v => v[0] === n.id && v[1] === key); if (i < 0) { i = list.length; list.push([n.id, key]); } return `${name}[${i}]`; };
  const number = of(values, 'P'), colour = of(colours, 'C');
  const led = id => {
    if (id === 'one') return '1.0'; if (id === 'life') return 'life_'; if (id === 'random') return 'own_';
    if (!made.has(id)) {
      const n = plan.nodes.get(id), from = led(n.drive), name = `signal${made.size}_`;
      if (n.enabled) { functions.push(`float ${name}(float life_, float own_, float fell_) { float v = ${from}; ${SIGNALS[n.type](number(n))} }`); made.set(id, `${name}(life_, own_, fell_)`); } else made.set(id, from);
    }
    return made.get(id);
  };
  const motion = plan?.motion || [], looks = plan?.looks || [];
  const moves = motion.map(n => (STOPS[n.type]
    ? `{ float v = ${led(n.drive)}; ${STOPS[n.type](number(n), n)} }`
    : `{ float v = ${led(n.drive)}, h = dt * v; vec3 was = go; ${MOTION[n.type](number(n), n)} at += (go - was) * dt * 0.5; }`)).join('\n  ');
  let painted = 0;
  const dress = looks.map(n => {
    const t = `{ float t = ${led(n.drive)};`;
    if (LOOK[n.type]) return `${t} ${LOOK[n.type](number(n), n, colour(n))} }`;
    if (!how.paints.has(n.type)) return '';
    const i = painted; painted += 1;
    if (i >= 12) return '';
    return n.type === 'flare'
      ? `${t} float beat = age * ${number(n)('rate')} + b.own * 37.0, i = floor(beat), f = beat - i, lit = hash_(i * 1.7 + b.own * 91.0) > 0.45 ? max(exp(-f * 6.0), exp(-abs(f - 0.35) * 16.0) * 0.8) : 0.0; paint[${i}] = mod(i, 64.0) + min(0.99, lit * t); }`
      : `${t} paint[${i}] = t; }`;
  }).join('\n  ');
  const head = HEAD.replace('VALUES', Math.max(1, values.length)).replace('COLOURS', Math.max(1, colours.length)) + functions.join('\n');
  const step = /* glsl */`
bool step_(inout vec3 at, inout vec3 go, float dt, float time, Born b) {
  float k = drag < 0.0001 ? dt : (1.0 - exp(-drag * dt)) / drag, before = at.y, life_ = time / b.life, own_ = b.own, fell_ = -1.0; bool hit = false;
  at += go * k; at.y -= gravity * (drag < 0.0001 ? dt * dt * 0.5 : (dt - k) / drag);
  go *= 1.0 - drag * k; go.y -= gravity * k;
  ${moves}
  return hit;
}`;
  const way = /* glsl */`${head}${step}
uniform sampler2D state0, state1; uniform float fresh;
layout(location = 0) out vec4 out0; layout(location = 1) out vec4 out1;
void main() {
  ivec2 c = ivec2(gl_FragCoord.xy); Born b = bornAt_(c); vec4 s = texelFetch(state0, c, 0), g = texelFetch(state1, c, 0);
  float whole = floor(clamp(now - b.birth, 0.0, b.life + 0.05) * ${CLOCK}.0);
  if (fresh > 0.5 || s.w > whole) { s = vec4(0.0, b.at.y, 0.0, 0.0); g = vec4(b.go, -1.0); }
  vec3 at = s.xyz, go = g.xyz; float count = s.w, hit = g.w;
  if (b.life > 0.0) for (int i = 0; i < ${STEPS}; i++) {
    if (count >= whole) break;
    bool met = step_(at, go, 1.0 / ${CLOCK}.0, (count + 0.5) / ${CLOCK}.0, b); count += 1.0;
    if (met && hit < 0.0) hit = count / ${CLOCK}.0;
  }
  out0 = vec4(at, count); out1 = vec4(go, hit);
}`;
  const { face, flat, sheet } = plan || {}, spun = '(turning.w + age * turning.x)';
  const plain = how.solid || how.tumbling ? 'q = euler_(vec3(spin, spinY, spin * 0.37));'
    : how.volume ? 'q = facing;'
      : `q = both_(facing, about_(vec3(0.0, 0.0, 1.0), ${(sheet && sheet.params.take !== 'own') || how.upright ? spun : 'spin'}));`;
  const facingBy = face ? `
  vec3 to = ${face.params.by === 'way' ? 'go' : face.params.by === 'out' ? 'vec3(at.xy - source, at.z)' : 'vec3(0.0, 1.0, 0.0)'}; to = dot(to, to) < 1e-8 ? vec3(0.0, 1.0, 0.0) : normalize(to);
  if (facing2.x > 0.0) { to = mix(to, vec3(0.0, 1.0, 0.0), facing2.x); to = dot(to, to) < 1e-8 ? vec3(0.0, 1.0, 0.0) : normalize(to); }
  float own = facing2.y + age * turning.x;
  ${face.params.how === 'plate' ? 'q = both_(between_(vec3(0.0, 0.0, 1.0), to), about_(vec3(0.0, 0.0, 1.0), own));' : how.solid ? 'q = both_(between_(vec3(0.0, 1.0, 0.0), to), about_(vec3(0.0, 1.0, 0.0), own + b.own * 6.2832));' : 'q = both_(facing, about_(vec3(0.0, 0.0, 1.0), onScreen_(to) + own));'}`
    : how.look === 'shell' ? `q = both_(euler_(turning.yzw), about_(vec3(0.0, 1.0, 0.0), ${how.open ? '' : 'b.own * 6.2832 + '}age * turning.x));`
      : flat ? `q = euler_(vec3(lying, ${how.upright ? spun : 'spin'}));`
        : `if (fast > 0.02) ${how.solid ? 'q = between_(vec3(0.0, 1.0, 0.0), normalize(go));' : 'q = both_(facing, about_(vec3(0.0, 0.0, 1.0), onScreen_(go)));'} else { ${plain} }`;
  const more = Math.min(3, Math.ceil(painted / 4));
  const look = /* glsl */`${head}${step}${TURNS}
uniform sampler2D state0, state1; uniform float end, seen, scale, lift, tall, blown; uniform vec4 turning, sizes, held; uniform vec3 tint; uniform vec2 source, lying, facing2;
layout(location = 0) out vec4 out0; layout(location = 1) out vec4 out1; layout(location = 2) out vec4 out2; layout(location = 3) out vec4 out3; layout(location = 4) out vec4 out4;
${Array.from({ length: more }, (_, i) => `layout(location = ${5 + i}) out vec4 more${i}_;`).join(' ')}
void main() {
  ivec2 c = ivec2(gl_FragCoord.xy); Born b = bornAt_(c); float age = now - b.birth;
  out0 = out1 = out2 = out3 = out4 = vec4(0.0); ${Array.from({ length: more }, (_, i) => `more${i}_ = vec4(0.0);`).join(' ')}
  if (b.life <= 0.0 || age < 0.0 || age >= b.life || now > end) return;
  vec3 at, go; float fell_ = -1.0;
  ${motion.length ? `vec4 s = texelFetch(state0, c, 0), g = texelFetch(state1, c, 0); at = s.xyz; go = g.xyz; float rest = age - s.w / ${CLOCK}.0;
  if (rest > 0.0) step_(at, go, rest, s.w / ${CLOCK}.0 + rest * 0.5, b);
  at.xz += b.at.xz; if (g.w >= 0.0 && age >= g.w) fell_ = age - g.w;`
    : `float left = exp(-drag * age), way = drag < 0.0001 ? age : (1.0 - left) / drag; at = b.at + b.go * way; at.y -= gravity * (drag < 0.0001 ? 0.5 * age * age : (age - way) / drag); go = b.go * left; go.y -= gravity * way;`}
  at += held.w * (held.xyz - vec3(b.middle, b.deep)); at.x -= blown * age;
  float life_ = age / b.life, own_ = b.own, size = mix(sizes.x, sizes.y, life_) * mix(0.75, 1.25, b.size), alpha = ${plan?.erode ? '1.0' : 'smooth_((1.0 - life_) / 0.3)'};
  float glow = 0.0, erode = 0.0, stretch = 0.0, most = 1.0, always = 0.0, paint[12]; vec3 colour = tint;
  for (int i = 0; i < 12; i++) paint[i] = 0.0;
  ${dress}
  float spin = b.spin * 6.283185307 + age * turning.x, spinY = b.spinY * 6.283185307 + age * turning.x * 0.73;
  float s_ = size * scale, fast = stretch > 0.0 ? min(most, length(go) * stretch) : 0.0, far = 1.0 + fast + always; vec4 q;
  ${facingBy}
  out0 = vec4(at + above * lift * s_, max(0.0, s_)); out1 = q; out2 = vec4(colour, alpha * seen); out3 = vec4(b.own, life_, erode, glow);
  out4 = vec4(s_ * far * (far == 1.0 ? tall : 1.0), 0.0, 0.0, 0.0);
  ${Array.from({ length: more }, (_, i) => `more${i}_ = vec4(paint[${i * 4}], paint[${i * 4 + 1}], paint[${i * 4 + 2}], paint[${i * 4 + 3}]);`).join(' ')}
}`;
  return { way: motion.length ? way : '', look, values, colours, more };
}
const QUAD = 'void main() { gl_Position = vec4(position.xy, 0.0, 1.0); }';
/** The farthest first: pairs are put in order again and again, each time all of them at once. */
const KEYS = /* glsl */`precision highp float; precision highp sampler2D; uniform sampler2D place; uniform vec3 back; uniform ivec2 held; out vec4 o;
void main() { ivec2 c = ivec2(gl_FragCoord.xy); int i = c.y * held.x + c.x; vec4 p = i < held.y ? texelFetch(place, c, 0) : vec4(0.0); o = vec4(i >= held.y ? 3e30 : p.w <= 0.0 ? 1e30 : dot(p.xyz, back), float(i), 0.0, 0.0); }`;
const ORDER = /* glsl */`precision highp float; precision highp int; precision highp sampler2D; uniform sampler2D keys; uniform ivec3 stage; out vec4 o;
void main() { ivec2 c = ivec2(gl_FragCoord.xy); int w = stage.z, i = c.y * w + c.x, j = i ^ stage.y; vec4 a = texelFetch(keys, c, 0), b = texelFetch(keys, ivec2(j % w, j / w), 0);
  bool less = a.x < b.x || (a.x == b.x && a.y < b.y), low = (i < j) == ((i & stage.x) == 0); o = low == less ? a : b; }`;

/** What of a graph makes another program of it, and what only other numbers. */
const shapeOf = plan => JSON.stringify(plan ? [[...plan.nodes.values()].map(n => [n.id, n.type, n.enabled, n.from, n.drive, ...Object.values(n.params).filter(v => typeof v === 'string' && v[0] !== '#')]), plan.path.map(n => n.id)] : 0);
const BIRTHS = ['start', 'end', 'particleCount', 'particleLife', 'emissionDuration', 'emitterRadius', 'particleSpeed', 'particleSpread', 'strength', 'seed', 'tiltX', 'tiltY', 'rotationStart', 'xStart', 'xEnd', 'yStart', 'yEnd', 'renderMode', 'trailPath', 'trailCurve'];
/** All that says how the particles of a layer are born; of a layer they are born from — all that says where its particles go. */
function birthsOf(l, plan, find, deep = 0) {
  const nodes = plan ? [...plan.shapes, ...plan.throws, plan.waves, plan.born].filter(Boolean) : [], parent = plan?.born && deep < 4 ? find?.(plan.born.params.layer) : null;
  return JSON.stringify([BIRTHS.map(key => l[key]), l.swell, l.keys ? (l.behind ? l.keys : ['x', 'y', 'z'].map(c => keyed(l.keys, c))) : 0, nodes, plan?.throws.length ? [...plan.nodes.values()].filter(n => signal(n.type)) : 0, parent ? [birthsOf(parent, parent.flow ? compileFlow(parent.flow) : null, find, deep + 1), parent.flow, parent.drag, parent.gravity, parent.keys] : 0]);
}

export class Swarm {
  /** ``how`` — what the body of a particle is: {look, solid, open, upright, tumbling, volume, paints}. */
  constructor(THREE, l, how) {
    Object.assign(this, { THREE, how, many: l.particleCount, shape: null, births: null, ways: null, last: null, ready: '', by: null, own: [] });
    this.wide = 2 ** Math.ceil(Math.log2(Math.sqrt(this.many))); this.high = Math.ceil(this.many / this.wide);
    const birth = () => { const t = new THREE.DataTexture(new Float32Array(this.wide * this.high * 4), this.wide, this.high, THREE.RGBAFormat, THREE.FloatType); this.own.push(t); return t; };
    this.born = [birth(), birth(), birth(), birth()];
    this.shared = Object.fromEntries([['now', 0], ['drag', 0], ['gravity', 0], ['seed', 0], ['late', 0], ['P', null], ['C', null], ...this.born.map((t, i) => [`born${i}`, t]), ['state0', null], ['state1', null]].map(([name, value]) => [name, { value }]));
    this.looks = Object.fromEntries([['end', 0], ['seen', 1], ['scale', 1], ['lift', 0], ['tall', 1], ['blown', 0], ['turning', new THREE.Vector4()], ['sizes', new THREE.Vector4()], ['held', new THREE.Vector4()], ['tint', new THREE.Vector3()], ['source', new THREE.Vector2()], ['lying', new THREE.Vector2()], ['facing2', new THREE.Vector2()], ['facing', new THREE.Vector4()], ['above', new THREE.Vector3()], ['right_', new THREE.Vector3()]].map(([name, value]) => [name, { value }]));
    this.scene = new THREE.Scene(); this.eye = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3)); this.own.push(g);
    this.quad = new THREE.Mesh(g); this.quad.frustumCulled = false; this.scene.add(this.quad);
    this.outputs = { crowd: { value: [] }, order: { value: null }, sorted: { value: 0 }, held: { value: this.wide }, across: { value: 1 } };
    this.again = () => { this.ready = ''; this.last = null; this.by = null; };
  }

  /** What a body asks the crowd for: the same boxes for every mesh of the layer. */
  seenBy() { return this.outputs; }

  #program(fragmentShader, uniforms) { const m = new this.THREE.ShaderMaterial({ glslVersion: this.THREE.GLSL3, vertexShader: QUAD, fragmentShader, uniforms, depthTest: false, depthWrite: false, blending: this.THREE.NoBlending }); this.own.push(m); return m; }
  #target(count, high = this.high) { const { THREE } = this, t = new THREE.WebGLRenderTarget(this.wide, high, { count, type: THREE.FloatType, format: THREE.RGBAFormat, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthBuffer: false, stencilBuffer: false, generateMipmaps: false }); this.own.push(t); return t; }
  #drop(...list) { for (const one of list.flat()) if (one) { one.dispose(); this.own.splice(this.own.indexOf(one), 1); } }

  /** What is to be seen at the second ``t``; the card counts it when the layer is drawn. ``colour(hex)`` — a colour as light adds up. */
  put(l, t, { seen, scale, across, tall, sorted, facing, above, right, back, source, find, colour }) {
    const plan = l.flow ? compileFlow(l.flow) : null, shape = shapeOf(plan);
    if (shape !== this.shape) {
      this.#drop(this.way, this.look, this.states, this.dressed);
      const made = this.made = programsOf(plan, this.how);
      this.shared.P.value = new Float32Array(Math.max(1, made.values.length)); this.shared.C.value = Array.from({ length: Math.max(1, made.colours.length) }, () => new this.THREE.Vector3());
      this.way = made.way ? this.#program(made.way, { ...this.shared, fresh: { value: 0 } }) : null; this.look = this.#program(made.look, { ...this.shared, ...this.looks });
      this.states = made.way ? [this.#target(2), this.#target(2)] : null; this.dressed = this.#target(5 + made.more);
      this.outputs.crowd.value = this.dressed.textures;
      this.shape = shape; this.ways = null; this.again();
    }
    const births = birthsOf(l, plan, find);
    if (births !== this.births) { this.#bear(l, plan, find); this.births = births; this.again(); }
    const { shared: s, looks: k } = this, P = s.P.value;
    this.made.values.forEach(([id, key], i) => { P[i] = plan.nodes.get(id).params[key]; });
    this.made.colours.forEach(([id, key], i) => { s.C.value[i].set(...colour(plan.nodes.get(id).params[key])); });
    const ways = this.way ? JSON.stringify([l.drag, l.gravity, l.late, plan.motion.map(n => n.params), [...plan.nodes.values()].filter(n => signal(n.type)).map(n => n.params)]) : '';
    if (ways !== this.ways) { this.ways = ways; this.again(); }
    if (plan?.frames) { const { rate } = plan.frames.params; t = l.start + Math.floor((t - l.start) * rate + 1e-6) / rate; }
    s.now.value = t; s.drag.value = l.drag; s.gravity.value = l.gravity; s.seed.value = l.seed * 0.37 % FIELD; s.late.value = l.late || 0;
    const hold = holdOf(l, plan), from = hold ? comesFrom(l, t) : { x: 0, y: 0, z: 0 }; k.held.value.set(from.x, from.y, from.z, hold); k.blown.value = l.blow || 0;
    k.end.value = l.end; k.seen.value = seen; k.scale.value = scale; k.lift.value = plan?.sheet?.params.lift || 0; k.tall.value = tall;
    k.turning.value.set(l.spin, l.tiltX, l.tiltY, l.rotationStart).multiplyScalar(RAD); k.sizes.value.set(l.particleSize, l.sizeEnd, 0, 0); k.tint.value.set(...colour(l.tint)); k.source.value.set(...source);
    if (plan?.flat) k.lying.value.set(plan.flat.params.x * RAD, plan.flat.params.y * RAD); if (plan?.face) k.facing2.value.set(plan.face.params.rise, plan.face.params.roll * RAD);
    k.facing.value.copy(facing); k.above.value.set(...above); k.right_.value.set(...right);
    this.outputs.across.value = across; this.outputs.sorted.value = Number(sorted);
    Object.assign(this, { time: t, back, life: l.particleLife * 1.2, from: l.start, wants: {} });   // another picture is wanted, whatever has changed
  }

  #bear(l, plan, find) {
    const [a, b, c, d] = this.born.map(t => t.image.data);
    for (let i = 0; i < this.many; i += 1) {
      const one = birthOf(l, plan, i, find), k = i * 4;
      if (!one) { b[k + 3] = 0; continue; }
      a[k] = one.ox; a[k + 1] = one.oy; a[k + 2] = one.oz; a[k + 3] = one.birth; b[k] = one.v.x; b[k + 1] = one.v.y; b[k + 2] = one.v.z; b[k + 3] = one.life;
      c[k] = one.random; c[k + 1] = one.sizeBy; c[k + 2] = one.spinBy; c[k + 3] = one.spinYBy; d[k] = one.cx; d[k + 1] = one.cy; d[k + 2] = one.cz;
    }
    for (const t of this.born) t.needsUpdate = true;
  }

  /** Counts what ``put`` has asked for; told by every mesh of the layer before it is drawn, done once. */
  run(renderer) {
    if (this.wants === this.ready && renderer === this.by) return;
    if (renderer !== this.by) { this.last = null; this.by = renderer; }
    const before = renderer.getRenderTarget(), clears = renderer.autoClear; renderer.autoClear = false;
    const pass = (material, target) => { this.quad.material = material; renderer.setRenderTarget(target); renderer.render(this.scene, this.eye); };
    if (this.way) {
      const fresh = this.last === null || this.time < this.last - 1e-6, steps = Math.ceil((fresh ? Math.min(this.life + 0.05, Math.max(0, this.time - this.from)) : Math.min(this.life + 0.05, this.time - this.last)) * CLOCK) + 1;
      for (let i = 0; i < Math.ceil(steps / STEPS); i += 1) {
        const [now, next] = this.states; this.shared.state0.value = now.textures[0]; this.shared.state1.value = now.textures[1]; this.way.uniforms.fresh.value = Number(fresh && i === 0);
        pass(this.way, next); this.states.reverse();
      }
      this.shared.state0.value = this.states[0].textures[0]; this.shared.state1.value = this.states[0].textures[1]; this.last = this.time;
    }
    pass(this.look, this.dressed);
    if (this.outputs.sorted.value) this.#sort(pass);
    renderer.setRenderTarget(before); renderer.autoClear = clears; this.ready = this.wants;
  }

  #sort(pass) {
    const { THREE } = this, tall = 2 ** Math.ceil(Math.log2(this.high)), all = this.wide * tall;
    this.keys ??= [this.#target(1, tall), this.#target(1, tall)];
    this.keyed ??= this.#program(KEYS, { place: { value: null }, back: { value: new THREE.Vector3() }, held: { value: new THREE.Vector2() } });
    this.pairs ??= this.#program(ORDER, { keys: { value: null }, stage: { value: new THREE.Vector3() } });
    this.keyed.uniforms.place.value = this.dressed.textures[0]; this.keyed.uniforms.back.value.copy(this.back); this.keyed.uniforms.held.value.set(this.wide, this.many);
    pass(this.keyed, this.keys[0]);
    for (let size = 2; size <= all; size *= 2) for (let half = size / 2; half >= 1; half /= 2) {
      this.pairs.uniforms.keys.value = this.keys[0].texture; this.pairs.uniforms.stage.value.set(size, half, this.wide); this.pairs.uniformsNeedUpdate = true;
      pass(this.pairs, this.keys[1]); this.keys.reverse();
    }
    this.outputs.order.value = this.keys[0].texture;
  }

  dispose() { for (const one of this.own) one.dispose(); this.own.length = 0; }
}
