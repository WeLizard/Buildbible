// How a living particle is painted: one small program of the video card for all of them. A particle is a square turned to the viewer,
// its picture is counted on the spot from its age and its own number, so no two smokes are alike and nothing is stretched from a file.
import { BEND_VERTEX } from './bend-look.mjs';
import { LAMP_HEAD } from './lamps.mjs';
import { VOLUME, VOLUME_HEAD, VOLUME_PAINT } from './volume.mjs';

export const LOOKS = ['glow', 'light', 'spark', 'mote', 'glint', 'smoke', 'toon', 'flame', 'bubble', 'petal',
  'star', 'shock', 'swirl', 'funnel', 'hole', 'rune', 'hex', 'crystal', 'snow', 'leaf',
  'feather', 'moth', 'slash', 'beam', 'crack', 'veil', 'wave', 'pixel', 'plus', 'blast', 'comet', 'clash', 'star5'];
export const INKED = new Set(['toon', 'flame', 'petal', 'crystal', 'leaf', 'feather', 'wave', 'plus', 'clash', 'star5', 'body']);         // what has an edge to be outlined: light and smoke have none
/** These do not start turned at random, and stand as the layer is turned. */
export const UPRIGHT = new Set(['flame', 'comet', 'glint', 'bubble', 'star', 'funnel', 'hole', 'rune', 'hex', 'crystal', 'moth', 'slash', 'beam', 'veil', 'wave', 'pixel', 'plus', 'clash']);
/** These tumble in the air as thin things do. */
export const TUMBLING = new Set(['petal', 'leaf', 'feather']);

export const SHARED = /* glsl */`
varying vec2 place;     // the place on the square, from -1 to 1
varying vec4 tint;      // colour and opacity
varying vec4 vLife;     // its own number, its age from 0 to 1, how much is eaten, how hot it is
varying vec4 shade;     // colours of the body
varying float longer;   // how much longer it is than wide
varying vec3 normal_;
varying vec3 body_;     // the place on the body itself, from -1 to 1
// how strong each node of the picture is for this very particle
#if MORE > 0
varying vec4 more0;
#endif
#if MORE > 1
varying vec4 more1;
#endif
#if MORE > 2
varying vec4 more2;
#endif
`;

/** Heaps of puffs on a shell: how high the surface stands at a place of the body. The vertices swell by it and the picture is counted from it, so that the crevices fall together. */
const PUFF = /* glsl */`float puff_(vec3 b, float own_, float age_, float s_, float flow_) {
  vec3 q = b * s_ * 0.15 + fract(vec3(own_ * 7.31, own_ * 3.77, own_ * 5.13) * 3.0) - vec3(0.0, flow_ * age_ * 0.16, 0.0); q += (textureLod(block, q * 0.5 + 0.3, 0.0).zzz - 0.5) * vec3(0.14, 0.1, 0.12);
  vec4 n = textureLod(block, q, 0.0), m = textureLod(block, q * 2.1 + 0.37, 0.0); return n.x * 0.62 + m.x * 0.3 * (0.4 + 0.6 * n.x) + m.y * 0.08; }`;
export const VERTEX = /* glsl */`
#ifdef CROWD
// the particles lie in pictures the video card has counted by itself (swarm.mjs), order says which of them is drawn when
uniform highp sampler2D crowd[CROWD]; uniform highp sampler2D order; uniform float sorted, across; uniform int held;
vec3 iPlace, iSize; vec4 iTurn, iTint, iLife, iMore0, iMore1, iMore2;
void gather_() {
  int k = gl_InstanceID; if (sorted > 0.5) k = int(texelFetch(order, ivec2(k % held, k / held), 0).y + 0.5);
  ivec2 c = ivec2(k % held, k / held); vec4 a = texelFetch(crowd[0], c, 0);
  iPlace = a.xyz; iTurn = texelFetch(crowd[1], c, 0); iTint = texelFetch(crowd[2], c, 0); iLife = texelFetch(crowd[3], c, 0); iSize = vec3(a.w * across, texelFetch(crowd[4], c, 0).x, a.w);
  #if MORE > 0
  iMore0 = texelFetch(crowd[5], c, 0);
  #endif
  #if MORE > 1
  iMore1 = texelFetch(crowd[6], c, 0);
  #endif
  #if MORE > 2
  iMore2 = texelFetch(crowd[7], c, 0);
  #endif
}
#else
attribute vec3 iPlace; attribute vec4 iTurn; attribute vec3 iSize; attribute vec4 iTint; attribute vec4 iLife;
#if MORE > 0
attribute vec4 iMore0;
#endif
#if MORE > 1
attribute vec4 iMore1;
#endif
#if MORE > 2
attribute vec4 iMore2;
#endif
#endif
uniform float grow;
${SHARED}
#ifdef LAMPS
varying vec3 eye_; varying vec4 mid_;
#endif
#ifdef BEND
varying vec4 bent_; varying float deep_;
#endif
#ifdef BODY_COLOURS
attribute vec4 color;
#endif
#ifdef RELIEF
uniform highp sampler3D block; uniform float RELIEF, RELIEF_SCALE, RELIEF_FLOW;
${PUFF}
#endif
vec3 turned(vec3 v, vec4 q) { return v + 2.0 * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
void main() {
  #ifdef CROWD
  gather_();
  #endif
  place = uv * 2.0 - 1.0;
  #if MORE > 0
  more0 = iMore0;
  #endif
  #if MORE > 1
  more1 = iMore1;
  #endif
  #if MORE > 2
  more2 = iMore2;
  #endif
  tint = iTint; vLife = iLife; longer = iSize.y / max(0.00001, iSize.x);
  #ifdef BODY_COLOURS
  shade = color;
  #else
  shade = vec4(1.0);
  #endif
  body_ = position * 2.0; vec3 at_ = position, out_ = normal;
  #ifdef RELIEF
  float high_ = puff_(body_, iLife.x, iLife.y, RELIEF_SCALE, RELIEF_FLOW), step_ = 0.07; vec3 one_ = normalize(cross(normal, abs(normal.y) < 0.9 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0))), two_ = cross(normal, one_);
  out_ = normalize(normal - RELIEF * ((puff_(body_ + one_ * step_, iLife.x, iLife.y, RELIEF_SCALE, RELIEF_FLOW) - high_) * one_ + (puff_(body_ + two_ * step_, iLife.x, iLife.y, RELIEF_SCALE, RELIEF_FLOW) - high_) * two_) / step_); at_ += normal * RELIEF * 0.5 * (high_ - 0.35);
  #endif
  normal_ = normalize(normalMatrix * turned(out_, iTurn));
  #ifdef BEND
  ${BEND_VERTEX}
  #elif defined(HALO)
  vec4 seen = modelViewMatrix * vec4(iPlace, 1.0);
  seen.xy += position.xy * (max(iSize.x, min(iSize.y, iSize.x * 3.0)) * grow) * length(modelViewMatrix[0].xyz);
  #else
  vec4 seen = modelViewMatrix * vec4(iPlace + turned(at_ * (iSize + vec3(grow * iSize.x)), iTurn), 1.0);
  #endif
  #ifdef LAMPS
  eye_ = seen.xyz; mid_ = vec4((modelViewMatrix * vec4(iPlace, 1.0)).xyz, iSize.x * 0.5 * length(modelViewMatrix[0].xyz));
  #endif
  gl_Position = projectionMatrix * seen;
}`;

const HEATED = /* glsl */`
// Hotter than the screen can show: the colour keeps its hue and goes to white, it does not turn yellow or green.
vec3 heated(vec3 c, float hot) { c *= 1.0 + hot; float most = max(c.r, max(c.g, c.b)); return most > 1.0 ? mix(c / most, vec3(1.0), (1.0 - 1.0 / most) * 0.4) : c; }`;
export const NOISE = /* glsl */`
${HEATED}
float chance(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(chance(i), chance(i + vec2(1.0, 0.0)), f.x), mix(chance(i + vec2(0.0, 1.0)), chance(i + vec2(1.0, 1.0)), f.x), f.y);
}
float clouds(vec2 p) { return noise(p) * 0.53 + noise(p * 2.03 + 7.1) * 0.27 + noise(p * 4.1 + 3.7) * 0.14 + noise(p * 8.3) * 0.06; }
/** The distance to the nearest grain of a net of cells, and how far the next one is beyond it. */
vec2 cells(vec2 p) { vec2 i = floor(p), f = fract(p); float one = 9.0, two = 9.0; for (int y = -1; y < 2; y++) for (int x = -1; x < 2; x++) { vec2 o = vec2(float(x), float(y)), h = o + vec2(chance(i + o), chance(i + o + 17.3)) - f; float k = dot(h, h); if (k < one) { two = one; one = k; } else two = min(two, k); } return vec2(sqrt(one), sqrt(two) - sqrt(one)); }
/** Sharp crests where the noise turns over, the small ones stand on the large ones. */
float crests(vec2 p) { float sum = 0.0, k = 0.55, last = 1.0; for (int i = 0; i < 4; i++) { float n = max(0.0, 1.0 - abs(noise(p) * 2.0 - 1.0) * 1.5); n *= n; sum += n * k * (0.25 + 0.75 * last); last = n; k *= 0.55; p = p * 2.07 + 11.3; } return clamp(sum * 1.15, 0.0, 1.0); }
/** A net of light as on the bottom of a pool: two thin surfaces without edges (gyroids) in a place bent by waves, brightest where they meet. */
float caustics_(vec3 p, float t) { for (int i = 0; i < 3; i++) { float f = 1.0 + float(i) * 0.8; p += sin(p.yzx * f + vec3(t, t * 0.8 + 2.1, -t * 0.7 + 4.2)) * 0.62 / f; } float a = 1.0 - min(1.0, abs(dot(sin(p), cos(p.yzx)))), b = 1.0 - min(1.0, abs(dot(sin(p * 1.37 + 1.7), cos(p.zxy * 1.37 - t * 0.5)))); a = pow(a, 3.4); b = pow(b, 3.4); return clamp(a * 0.6 + b * 0.46 + a * b * 0.7, 0.0, 1.0); }
/** Ten waves of one length from all sides laid over each other: stripes and spots as on a fish, of one width everywhere, never with a seam. */
float maze_(vec3 p, float t, float own_) { float sum = 0.0; for (int i = 0; i < 10; i++) { float f = float(i), h = 1.0 - (f + 0.5) * 0.2, a = f * 2.39996 + own_ * 6.2832; vec3 to = vec3(vec2(cos(a), sin(a)) * sqrt(1.0 - h * h), h); sum += cos(dot(p, to) * 6.2832 + f * 7.1 + own_ * 40.0 + t * (0.6 + 0.09 * f)); } return clamp(0.48 + sum * 0.1, 0.0, 1.0); }
// Even-sided edge: as wide as a pixel, whatever the size of the particle, and no wider where the picture is torn (copies round a circle).
float px_ = 0.01;
float even_(float d) { return clamp(fwidth(d), 0.0001, px_ * 4.0); }
/** Sharp rays from the middle, each of its own length and place: n of them, w — how wide at the root. */
float spikes(vec2 p, float n, float own_, float w) {
  float r = length(p), turn_ = atan(p.y, p.x) / 6.2832 * n + own_, i = floor(turn_), out_ = 0.0;
  for (int k = -1; k < 2; k++) { float j = mod(i + float(k), n), c = chance(vec2(j * 1.37 + own_, 4.1)), far = 0.3 + 0.7 * c * c, side = abs(turn_ - i - float(k) - 0.2 - 0.6 * chance(vec2(j, own_ + 9.0))) * 6.2832 / n * r; float left = max(0.0, 1.0 - r / far); out_ = max(out_, smoothstep(w * left + 0.002, 0.0, side) * sqrt(left)); }
  return out_;
}
/** A star with straight edges: n rays, rough — how unlike each other they are, root — how far from the middle they part. Gives the distance to its edge;
 *  near — 0 at the edge, 1 in the middle, the lines of it between are the star itself made smaller. */
float star_(vec2 p, float n, float own_, float rough, float root, out float near) {
  float w = (atan(p.y, p.x) / 6.2832 + 0.5) * n, i = floor(w), f = (i + 0.5 + (chance(vec2(i * 1.31 + own_ * 17.0, 2.7)) - 0.5) * 0.5 * rough) / n * 6.2832 - 3.1416; float c = chance(vec2(i * 2.17 + 5.0, own_ * 23.0 + 1.3));
  vec2 tip = vec2(cos(f), sin(f)) * (1.0 - rough * 0.36 * c); bool over = (w / n * 6.2832 - 3.1416) > f; float j = over ? i + 1.0 : i, g = j / n * 6.2832 - 3.1416, r = root * (1.0 + (chance(vec2(mod(j, n) * 3.7, own_ * 11.0 + 8.1)) - 0.5) * 0.4 * rough); vec2 low = vec2(cos(g), sin(g)) * r;
  vec2 one = over ? tip : low, two = over ? low : tip, way = two - one; float side = way.x * (p.y - one.y) - way.y * (p.x - one.x), whole_ = one.x * two.y - one.y * two.x; near = clamp(side / max(whole_, 0.0001), 0.0, 1.0);
  return -side / max(length(way), 0.0001);
}
float joined(float a, float b, float k) { float h = max(0.0, k - abs(a - b)) / k; return min(a, b) - h * h * k * 0.25; }
float edge(float d) { return clamp(0.5 - d / even_(d), 0.0, 1.0); }
`;

const TONGUES = /* glsl */`
float ridge(float n) { return max(0.0, 1.0 - abs(n - 0.5) * 4.6); }
/**
 * A flame as it is drawn by hand: separate licks laid one over another, the tall dark ones behind, the short bright ones in front.
 * p — the point, the root below and the tips above; go — the time; own — its number; fly — 0 stands on its root, 1 flies with the root ahead.
 * Gives how hot the point is; body — how much of it is covered.
 */
float licks(vec2 p, float go, float own, float fly, float gone, float s, out float body) {
  vec2 o = vec2(own * 5.3, own * 2.9); float deep = 0.0; body = 0.0;
  vec2 bend = vec2(textureLod(block, vec3(p * vec2(0.42, 0.3) + o - vec2(0.0, go * 0.42), own), 0.0).z - 0.5, textureLod(block, vec3(p * vec2(0.42, 0.3) + o.yx - vec2(0.3, go * 0.42), own + 0.5), 0.0).z - 0.5);
  float rise = clamp((p.y + 0.95) * 0.55, 0.0, 1.0); p += bend * vec2(0.9, 0.35) * rise;
  vec2 heart = vec2(0.0, mix(-0.56, -0.5, fly)); float big = mix(0.36, 0.42, fly), ball = length((p - heart) * vec2(1.0, p.y > heart.y ? 0.8 : 1.0)) - big * (1.0 - gone);
  body = smoothstep(0.0, -s, ball); deep = 0.3 + 0.24 * smoothstep(0.0, -0.3, ball);
  for (int i = 0; i < 17; i++) {
    float f = float(i), rank = i < 6 ? 0.0 : i < 12 ? 1.0 : 2.0, many = rank > 1.5 ? 5.0 : 6.0, j = f - rank * 6.0, r1 = chance(vec2(f * 1.7, own * 31.0)), r2 = chance(vec2(f * 2.3 + 5.0, own * 17.0));
    float u = (mod(j * (many - 1.0 > 4.5 ? 5.0 : 2.0), many) / (many - 1.0) * 2.0 - 1.0) * 0.96 + (r1 - 0.5) * 0.2, beat = fract(go * (0.34 + 0.2 * r2) + r1), swell = sin(go * (2.2 + r2 * 1.6) + r1 * 6.28);
    float tall = (rank < 0.5 ? mix(1.72, 1.9, fly) : rank < 1.5 ? 1.24 : 0.72) * (1.0 - (0.52 - 0.2 * fly) * u * u) * (0.84 + 0.1 * swell + 0.14 * r2), root = -0.9 + 0.3 * u * u * (1.0 - 0.3 * rank), h = (p.y - root) / tall;
    if (h < -0.05 || h > 1.25) continue;
    float span = rank < 0.5 ? 0.4 : rank < 1.5 ? 0.31 : 0.2, way = u * span * (1.0 + 0.5 * sin(min(h, 1.0) * 2.6)) * (1.0 - 0.55 * smoothstep(0.35, 1.0, h)) + (0.1 * sin(h * 5.2 - go * 2.6 + r1 * 6.28) + 0.035 * sin(h * 11.0 - go * 5.0 + r2 * 6.28)) * smoothstep(0.1, 0.9, h) * (1.2 - 0.3 * rank);
    float fat = (rank < 0.5 ? 0.17 : rank < 1.5 ? 0.125 : 0.1) * (0.8 + 0.4 * r2), cut_ = 0.52 + beat * 0.75, w = fat * pow(max(0.0, 1.0 - h * mix(1.0, 0.86, smoothstep(0.3, 0.7, beat))), 0.72) * smoothstep(-0.05, 0.3, h);
    w *= 1.0 - 0.97 * exp(-pow((h - cut_) * 11.0, 2.0)) * smoothstep(0.1, 0.35, beat); w *= 1.0 - smoothstep(0.8, 1.0, beat) * smoothstep(cut_ - 0.05, cut_, h);
    float d = abs(p.x - way) - w + gone * 0.2 * (0.6 + h), over = smoothstep(0.0, -s * 0.7, d) * step(0.002, w), in_ = smoothstep(0.0, -fat * 0.8, d);
    float hot = (rank < 0.5 ? 0.24 : rank < 1.5 ? 0.42 : 0.66) + 0.24 * in_ - 0.26 * smoothstep(0.2, 1.0, h) * (1.0 - 0.3 * rank) + 0.14 * (1.0 - smoothstep(0.0, 0.5, h));
    deep = mix(deep, hot, over * (0.65 + 0.35 * in_)); body = max(body, over);
  }
  float rim = smoothstep(0.0, -0.1, ball); deep += fly * smoothstep(0.34, 0.0, length(p - vec2(0.0, -0.66))) * 0.35 * rim;
  return clamp(deep, 0.02, 1.0);
}
/** The same for a ring that is drawn into a whirl: r — how far from the middle, c — the way round, bent as the whirl is. */
float whirl(float r, vec2 c, vec3 o, float k) {
  float peak = ridge(textureLod(block, vec3(c * 0.3, r * 0.2) + o, 0.0).z), n = textureLod(block, vec3(c * 0.22, r * 0.9) + o + 0.2, 0.0).z - 0.5, hole = ridge(textureLod(block, vec3(c * 0.24, 0.5) + o, 0.0).z);
  return min(0.52 + k * (0.08 + 0.34 * peak * peak) - r, (r - 0.5 + k * (0.1 + 0.16 * hole)) * 1.3) + n * 0.28;
}
`;
// Every look gives its colour and its opacity; ``eaten`` tells it has taken the eating of the edge upon itself.
const PAINT = {
  glow: `float r = length(at); body = mix(tint.rgb, vec3(1.0), smoothstep(0.4, 0.0, r) * 0.65); a = pow(max(0.0, 1.0 - r), 2.3) + smoothstep(0.34, 0.1, r) * 0.55;`,
  light: `float r = min(1.0, length(at)), q = 1.0 - r * r; a = q * q * (0.16 / (0.16 + r * r)); body = tint.rgb;`,
  spark: `float way = clamp(at.y * 0.5 + 0.5, 0.0, 1.0), dot_ = pow(max(0.0, 1.0 - length(at)), 1.7), ray_ = pow(max(0.0, 1.0 - abs(at.x) / mix(0.25, 1.0, way)), 1.5) * pow(way, 1.4) * smoothstep(1.0, 0.9, at.y);
    float k = clamp(longer - 1.0, 0.0, 1.0); a = mix(dot_, ray_, k); body = mix(tint.rgb, vec3(1.0), smoothstep(0.5, 1.0, a) * 0.6); a = min(1.0, a * 1.5);`,
  mote: `float r = length(at), w = even_(r); a = smoothstep(1.0, 0.62 - w, r) * (0.5 + 0.5 * smoothstep(0.2, 0.72, r)) ; body = mix(tint.rgb, vec3(1.0), 0.18 * smoothstep(0.5, 0.75, r));`,
  glint: `float r = length(at), fall = pow(max(0.0, 1.0 - r), 1.4), beat = 0.75 + 0.25 * sin(life.y * 37.0 + life.x * 60.0);
    a = clamp((exp(-abs(at.x) * 26.0) + exp(-abs(at.y) * 26.0)) * fall * beat * 1.1 + exp(-r * r * 46.0) + fall * fall * 0.16, 0.0, 1.0); body = mix(tint.rgb, vec3(1.0), smoothstep(0.45, 1.0, a));`,
  toon: `float s = life.x * 6.2832, d = length(at) - 0.6, dark = length(at - vec2(-0.2, 0.26)) - 0.5;
    for (int i = 0; i < 7; i++) {
      float f = float(i), turn_ = s + f * 0.8976 + (chance(vec2(f, life.x)) - 0.5) * 0.45, big = (0.3 + 0.13 * chance(vec2(life.x * 7.0, f))) * (1.0 - life.z * 0.5); vec2 to = vec2(cos(turn_), sin(turn_));
      d = joined(d, length(at - to * (0.96 - big)) - big, 0.07); dark = joined(dark, length(at - vec2(-0.16, 0.2) - to * (0.84 - big)) - big * 0.84, 0.05);
    }
    // Eaten as it is drawn by hand: round holes grow from one side until only crumbs of the edge are left.
    for (int i = 0; i < 4; i++) { float f = float(i), turn_ = s * 3.0 + f * 1.75, hole = life.z * (1.35 - 0.12 * f) - 0.12 * f - ink; if (life.z > 0.0) d = max(d, hole - length(at - vec2(cos(turn_), sin(turn_)) * (0.18 + 0.2 * f))); }
    a = edge(d); body = mix(tint.rgb * mix(vec3(1.0), vec3(0.16, 0.13, 0.3), shadeBy), tint.rgb, edge(dark)); eaten = true; deep = clamp(-d * 1.5 + (at.y - at.x) * 0.1, 0.0, 1.0);`,
  flame: `eaten = true; deep = licks(at, life.y * 3.4, life.x, 0.0, life.z * 1.1, 0.03 + soft * 0.3, a);
    body = mix(tint.rgb * vec3(0.85, 0.5, 0.45), mix(tint.rgb, vec3(1.0), smoothstep(0.6, 1.0, deep) * 0.8), smoothstep(0.15, 0.6, deep));`,
  bubble: `float r = length(at), turn_ = atan(at.y, at.x), w = even_(r); float rim = smoothstep(0.66, 0.95, r) * smoothstep(1.0, 0.97 - w, r); a = rim * 0.85 + 0.07 * step(r, 0.97);
    float spot = smoothstep(0.2, 0.12, length((at - vec2(-0.36, 0.42)) * vec2(1.0, 1.35))), small = smoothstep(0.11, 0.05, length(at - vec2(0.42, -0.44)));
    body = tint.rgb * (0.82 + 0.3 * cos(turn_ * 2.0 + r * 5.0 + life.x * 6.0 + life.y * 5.0 + vec3(0.0, 2.1, 4.2))); body = mix(body, vec3(1.0), max(spot, small)); a = max(a, max(spot * 0.95, small * 0.7));`,
  petal: `float up = at.y * 0.5 + 0.5, wide = 0.74 * sqrt(max(0.0, 1.0 - at.y * at.y)) * mix(0.5, 1.12, up), d = max(abs(at.x) - wide, at.y - (0.97 - 0.3 * max(0.0, 1.0 - abs(at.x) * 4.5)));
    float vein = 0.5 + 0.5 * cos(at.x / max(0.05, wide) * 9.0); body = mix(tint.rgb * vec3(0.96, 0.62, 0.72), mix(tint.rgb, vec3(1.0), 0.16), smoothstep(0.02, 0.75, up)) * (0.94 + 0.06 * vein);
    body *= 0.72 + 0.34 * abs(normal_.z) + 0.08 * normal_.y; a = edge(d);`,
  picture: `vec4 c = texture2D(map, at * 0.5 + 0.5); body = c.rgb * tint.rgb; a = c.a;`,
  body: `body = tint.rgb * shade.rgb; a = shade.a;`,
  shell: `float face_ = abs(normalize(normal_).z); body = tint.rgb; deep = pow(1.0 - face_, 1.6); a = 0.1 + 0.75 * deep; lit = false;`,   // a thin glass wall: seen at its edges
  mist: `body = tint.rgb; a = pow(abs(normalize(normal_).z), 5.0);`,
  star: `float r = length(at), w = atan(at.y, at.x); a = exp(-r * r * 30.0) * 1.5 + pow(max(0.0, 1.0 - r), 4.0) * 0.5;
    a += spikes(at, 11.0, life.x * 7.0, 0.05) * 1.1 + spikes(at, 23.0, life.x * 13.0 + 3.0, 0.022) * 0.8; vec2 q = abs(at); a += exp(-q.y * 70.0 * (0.25 + q.x)) * pow(max(0.0, 1.0 - q.x), 2.0) * 0.8 + exp(-q.x * 70.0 * (0.25 + q.y)) * pow(max(0.0, 1.0 - q.y), 2.0) * 0.8;
    body = mix(tint.rgb, vec3(1.0), smoothstep(0.6, 1.5, a) * 0.7);`,
  shock: `float r = length(at); vec2 to = at / max(r, 0.001); float far = 0.76 + (clouds(to * 1.7 + life.x * 20.0 + life.y * 1.4) - 0.5) * 0.09, d = abs(r - far), teeth = pow(noise(to * 9.0 + life.x * 31.0), 5.0);
    a = exp(-d * 46.0) + exp(-d * 11.0) * (r < far ? 0.5 : 0.28) + teeth * exp(-d * 7.0) * 1.9; a *= smoothstep(1.0, 0.9, r); body = mix(tint.rgb, vec3(1.0), smoothstep(0.6, 1.2, a) * 0.8);`,
  swirl: `float r = length(at), turn_ = atan(at.y, at.x), wind_ = turn_ + 1.9 * log(r + 0.12) - life.y * 6.5 - life.x * 6.28; vec2 c = vec2(cos(wind_), sin(wind_)); vec3 o = vec3(life.x * 3.1, life.x * 5.7, life.x * 2.3); eaten = true; float gone = life.z * 0.5;
    float one = whirl(r, c, o, 1.0) - gone, two = whirl(r, c, o + 0.37, 0.66) - gone, three = whirl(r, c, o + 0.71, 0.36) - gone, s = 0.03 + soft * 0.2, thin = textureLod(block, vec3(c * 0.5, r * 1.7) + o + 0.6, 0.0).z, thread_ = smoothstep(0.25, 0.95, 1.0 - abs(thin * 2.0 - 1.0) * 2.2);
    a = smoothstep(0.0, s, one) * smoothstep(1.0, 0.94, r); deep = clamp(0.12 + 0.2 * smoothstep(0.0, 0.14, one) + 0.24 * smoothstep(0.0, s * 1.6, two) + 0.24 * thread_ * smoothstep(0.0, 0.08, two) + 0.16 * smoothstep(0.0, s * 2.5, three), 0.0, 1.0);
    body = mix(tint.rgb * 0.35, mix(tint.rgb, vec3(1.0), smoothstep(0.55, 1.0, deep) * 0.85), smoothstep(0.1, 0.55, deep));`,
  funnel: `float up = at.y * 0.5 + 0.5, sway = (sin(up * 4.0 + life.y * 11.0) * 0.09 + sin(up * 9.0 - life.y * 7.0) * 0.03) * (1.0 - up * 0.6), wide = mix(0.07, 0.86, pow(up, 1.35)), u = (at.x - sway) / wide, side = asin(clamp(u, -1.0, 1.0));
    float bend = up * 7.5 + cos(side) * 0.7, n = clouds(vec2(side * 0.8 - life.y * 15.0 + up * 3.0, bend * 2.2) + life.x * 30.0), thin = noise(vec2(side * 0.7 - life.y * 21.0, bend * 7.0) + life.x * 11.0), rim = smoothstep(0.62, 1.0, abs(u));
    a = (smoothstep(0.36, 0.72, n) * 0.75 + smoothstep(0.55, 0.9, thin) * 0.45 + rim * 0.22) * smoothstep(1.0, 0.94, abs(u)) * smoothstep(0.0, 0.08, up) * smoothstep(1.0, 0.86, up + (1.0 - cos(side)) * 0.1); body = tint.rgb * (0.55 + 0.75 * smoothstep(0.3, 0.9, n * 0.6 + thin * 0.5));`,
  hole: `float r = length(at), core = 0.4; vec2 to = at / max(r, 0.001), e = vec2(at.x * cos(0.28) + at.y * sin(0.28), (at.y * cos(0.28) - at.x * sin(0.28)) * 4.6); float disc_ = length(e), turn_ = atan(e.y, e.x);
    float ring_ = exp(-abs(r - core * 1.1) * 26.0) + exp(-max(0.0, r - core) * 5.5) * 0.45 * (0.7 + 0.6 * clouds(to * 2.0 + life.y * 3.0 + life.x * 9.0)), plate = smoothstep(0.45, 0.58, disc_) * smoothstep(0.98, 0.7, disc_) * (0.65 + 0.7 * noise(vec2(disc_ * 15.0, turn_ * 1.2 - life.y * 9.0)));
    float front = plate * step(0.0, -e.y), inside = smoothstep(core + 0.012, core - 0.012, r); a = max(inside, min(1.0, ring_)) ; body = mix(mix(tint.rgb, vec3(1.0, 0.93, 0.86), smoothstep(0.5, 1.1, ring_) * 0.85), vec3(0.0), inside);
    float over = max(front, plate * (1.0 - inside)); body = mix(body, mix(tint.rgb, vec3(1.0, 0.92, 0.84), 0.6), min(1.0, over)); a = max(a, over * 0.95) * smoothstep(1.0, 0.9, r);`,
  rune: `float r = length(at), turn_ = atan(at.y, at.x), w = 0.011 + even_(r), d = min(min(abs(r - 0.95), abs(r - 0.79)), min(abs(r - 0.43), abs(r - 0.27)));
    for (int i = 0; i < 2; i++) { vec2 p = i == 0 ? at : -at; float k = max(max(dot(p, vec2(0.866, 0.5)), dot(p, vec2(-0.866, 0.5))), -p.y); d = min(d, abs(k - 0.395)); }
    float cell = floor((turn_ + 3.1416) / 6.2832 * 30.0), in_ = fract((turn_ + 3.1416) / 6.2832 * 30.0); vec2 g = vec2(in_, (r - 0.82) / 0.1); vec2 bit = floor(g * vec2(3.0, 3.0)), part = abs(fract(g * vec2(3.0, 3.0)) - 0.5);
    float sign_ = step(0.0, g.y) * step(g.y, 1.0) * step(0.46, chance(bit + cell * 3.7 + floor(life.x * 90.0))) * step(part.x, 0.4) * step(part.y, 0.4) * step(0.12, in_) * step(in_, 0.88);
    for (int i = 0; i < 6; i++) { float s = float(i) * 1.0472 + 0.5236; d = min(d, abs(length(at - vec2(cos(s), sin(s)) * 0.61) - 0.075)); }
    float shown_ = smoothstep(0.0, 0.08, life.y * 4.5 - (turn_ + 3.1416) / 6.2832); a = (smoothstep(w, 0.0, d) + exp(-d * 24.0) * 0.42 + sign_ * 0.8 + 0.05 * step(r, 0.95)) * shown_ * step(r, 1.0); body = mix(tint.rgb, vec3(1.0), smoothstep(0.85, 1.4, a) * 0.6);`,
  hex: `float r = length(at); vec2 p = at * (1.0 + 0.55 * r * r) * 3.6, s = vec2(1.0, 1.7320508), h1 = mod(p, s) - s * 0.5, h2 = mod(p - s * 0.5, s) - s * 0.5, g = dot(h1, h1) < dot(h2, h2) ? h1 : h2, id = p - g;
    float border = 0.5 - max(abs(g.x), dot(abs(g), vec2(0.5, 0.8660254))), line_ = smoothstep(0.075, 0.02, border) + exp(-border * 11.0) * 0.35, glint_ = pow(0.5 + 0.5 * sin(chance(floor(id * vec2(2.0, 1.1547005) + 0.5) * 1.3 + 7.0) * 40.0 + life.y * 22.0), 5.0), rim = pow(min(1.0, r), 5.0);
    a = (line_ * (0.45 + rim * 0.6 + glint_ * 0.5) + glint_ * 0.22 + rim * 0.75 + 0.05) * smoothstep(1.0, 0.97, r); body = mix(tint.rgb, vec3(1.0), smoothstep(0.7, 1.4, a) * 0.7);`,
  crystal: `float up = at.y * 0.5 + 0.5, lean = (chance(vec2(life.x, 3.0)) - 0.5) * 0.16, wide = 0.36 * (up > 0.66 ? (1.0 - up) / 0.34 : mix(0.74, 1.0, up / 0.66)), x = at.x - lean * up, d = max(abs(x) - wide, -at.y - 0.98), cut = wide * (0.18 + 0.3 * chance(vec2(life.x, 9.0)));
    float side = x < -cut ? 0.0 : x < cut ? 1.0 : 2.0, n = clouds(vec2(x * 3.0, at.y * 1.3) + life.x * 20.0), rib = min(abs(x + cut), abs(x - cut)); body = tint.rgb * (side < 0.5 ? 0.78 : side < 1.5 ? 1.08 : 0.5) * (0.8 + 0.4 * n);
    body = mix(body, vec3(1.0), smoothstep(0.035, 0.0, rib) * 0.55 + smoothstep(-0.05, 0.0, d) * 0.6 + smoothstep(0.62, 1.0, up) * 0.35); a = edge(d) * mix(0.72, 0.96, n);`,
  snow: `float r = length(at), turn_ = mod(atan(at.y, at.x) + 0.5236, 1.0472) - 0.5236; vec2 p = vec2(cos(turn_), abs(sin(turn_))) * r; float d = max(p.y, p.x - 0.93);
    for (int i = 0; i < 4; i++) { float x = 0.28 + 0.17 * float(i), far = (0.34 - 0.055 * float(i)) * (0.75 + 0.5 * chance(vec2(life.x, float(i)))); vec2 q = p - vec2(x, 0.0); float k = clamp(dot(q, vec2(0.5, 0.866)), 0.0, far); d = min(d, length(q - vec2(0.5, 0.866) * k)); }
    d = min(d, abs(p.x * 0.866 + p.y * 0.5 - 0.19)); a = smoothstep(0.03 + even_(d), 0.012, d) + exp(-d * 20.0) * 0.3 * step(r, 1.0); a *= smoothstep(1.0, 0.9, r); body = mix(tint.rgb, vec3(1.0), smoothstep(0.5, 1.0, a) * 0.6);`,
  leaf: `float wide = 0.44 * (1.0 - at.y * at.y) * (1.0 - at.y * 0.22), d = abs(at.x) - wide, rib = abs(at.x), veins = smoothstep(0.16, 0.0, abs(fract((at.y - abs(at.x) * 0.9) * 4.5) - 0.5)) * smoothstep(0.0, 0.1, rib);
    body = tint.rgb * (at.x < 0.0 ? 1.06 : 0.78) * (0.72 + 0.4 * abs(normal_.z)); body = mix(body, mix(tint.rgb, vec3(1.0, 1.0, 0.8), 0.45), smoothstep(0.035, 0.0, rib) * 0.8 + veins * 0.18); a = edge(d);`,
  feather: `float up = at.y * 0.5 + 0.5, x = at.x - 0.16 * up * up, wide = 0.3 * sqrt(max(0.0, 1.0 - pow(abs(up * 1.5 - 0.72), 2.0) * 1.6)) * step(0.16, up), barb = (at.y - abs(x) * 1.1) * 15.0, split = smoothstep(0.93, 1.0, chance(vec2(floor(barb * 0.25), floor(life.x * 30.0) + step(0.0, x))));
    float d = abs(x) - wide * (1.0 - split * 0.3), quill = max(abs(x) - 0.018, -up + 0.01); body = tint.rgb * (0.8 + 0.16 * sin(barb * 6.2832) * smoothstep(0.0, 0.1, abs(x)) + 0.1 * step(0.0, -x)) * (0.78 + 0.3 * abs(normal_.z)); body = mix(body, vec3(1.0), smoothstep(0.03, 0.0, abs(x)) * 0.5); a = max(edge(d), edge(quill));`,
  moth: `float beat = 0.42 + 0.58 * abs(cos(life.y * 21.0 + life.x * 6.0)); vec2 p = vec2(abs(at.x) / beat, at.y); vec2 u = mat2(0.79, -0.61, 0.61, 0.79) * (p - vec2(0.46, 0.38)), v = mat2(0.62, 0.78, -0.78, 0.62) * (p - vec2(0.34, -0.42));
    float top = length(u / vec2(0.54, 0.3)) - 1.0 + 0.1 * sin(p.y * 7.0), low = length(v / vec2(0.43, 0.25)) - 1.0, d = min(top * 0.34, low * 0.28), turn_ = atan(p.y - 0.02, p.x), far = length(p - vec2(0.02, 0.02)), veins = smoothstep(0.82, 1.0, cos(turn_ * 15.0)) * smoothstep(0.1, 0.25, far);
    float trunk = length(vec2(at.x * 11.0, (at.y + 0.02) * 2.5)) - 1.0, horn = max(abs(p.x * beat - (at.y - 0.36) * 0.42 - 0.02 * sin(at.y * 9.0)) - 0.012, max(0.3 - at.y, at.y - 0.8)); float in_ = edge(d), rim = smoothstep(-0.075, -0.01, d) * in_;
    a = in_ * (0.34 + veins * 0.34 + (1.0 - smoothstep(0.1, 0.9, far)) * 0.3) + rim * 0.75; a = max(a, max(edge(trunk * 0.1), edge(horn) * 0.8)); body = mix(tint.rgb, vec3(1.0), clamp(rim * 0.5 + veins * 0.3 * in_ + edge(trunk * 0.1) * 0.7, 0.0, 1.0)); body = mix(body, tint.rgb * vec3(0.75, 0.6, 1.1), (1.0 - rim) * in_ * smoothstep(0.3, 0.9, far) * 0.55);`,
  slash: `vec2 c = at - vec2(-0.1, 0.0); float r = length(c), turn_ = atan(c.y, c.x), hollow = length(at - vec2(-0.36, 0.0)), d = max(r - 0.9, 0.9 - hollow), way = (turn_ + 1.35) / 2.7, run = life.y * 2.3, shown_ = smoothstep(run, run - 0.25, way) * smoothstep(run - 1.5, run - 0.75, way), streaks = noise(vec2(r * 34.0 + life.x * 20.0, turn_ * 1.6));
    a = smoothstep(0.0, -0.03, d) * (0.28 + 0.5 * streaks) + exp(-abs(r - 0.885) * 42.0) * step(0.88, hollow) + exp(-max(d, 0.0) * 22.0) * 0.18; a *= shown_ * smoothstep(1.0, 0.94, r); body = mix(tint.rgb, vec3(1.0), smoothstep(0.45, 1.0, a) * 0.85);`,
  beam: `float x = at.x, run = at.y * longer, go = life.y * 34.0, lump = 0.72 + 0.6 * noise(vec2(run * 1.9 - go * 1.5, life.x * 17.0 + 3.0)), c = x - (noise(vec2(run * 1.1 - go * 0.9, life.x * 31.0)) - 0.5) * 0.14;
    float n = clouds(vec2(c * 2.6 + life.x * 20.0, run * 0.55 - go)), thread_ = noise(vec2(c * 8.0 + sin(run * 1.7 - go * 0.9) * 1.5, run * 0.6 - go * 1.35) + life.x * 7.0), k = c / (0.1 * lump);
    a = exp(-k * k) * 1.35 + exp(-abs(c) * 6.5) * (0.2 + 1.0 * n) + smoothstep(0.58, 0.92, thread_) * exp(-abs(c) * 3.2) * 0.95; a *= (0.9 + 0.1 * sin(go * 3.0)) * smoothstep(1.0, 0.5, abs(x)) * smoothstep(longer, longer - 1.0, abs(run)); body = mix(tint.rgb, vec3(1.0), smoothstep(0.7, 1.35, a) * 0.9);`,
  crack: `float r = length(at), gap_ = cells(at * 2.6 + life.x * 40.0).y, grown = smoothstep(0.0, 0.18, life.y), w = 0.07 * (1.0 - r * 0.75);
    a = (smoothstep(w, w * 0.25, gap_) + exp(-gap_ * 14.0) * 0.4) * smoothstep(grown, grown * 0.55, r + clouds(at * 3.0 + life.x * 9.0) * 0.25); body = mix(tint.rgb, vec3(1.0), smoothstep(0.7, 1.3, a) * 0.75);`,
  veil: `float way = at.x + life.x * 20.0, base_ = -0.45 + 0.3 * sin(at.x * 2.6 + life.y * 5.0 + life.x * 6.0) + 0.13 * sin(at.x * 6.1 - life.y * 7.0), h = at.y - base_, rays = 0.35 + 0.9 * noise(vec2(way * 9.0 + sin(h * 2.0) * 0.3, life.y * 5.0)) * (0.6 + 0.6 * noise(vec2(way * 27.0, life.y * 3.0)));
    a = smoothstep(-0.03, 0.05, h) * exp(-h * 1.9) * rays * 1.25 * smoothstep(1.0, 0.62, abs(at.x)) * smoothstep(1.0, 0.7, at.y); body = mix(mix(tint.rgb, vec3(1.0), 0.3), tint.rgb.brg * 0.8 + tint.rgb * 0.25, smoothstep(0.05, 0.95, h));`,
  wave: `vec2 c = at - vec2(0.34, -0.2), o = at - vec2(-0.02, -0.08); float r = length(c), turn_ = atan(c.y, -c.x), lace = clouds(at * 5.5 + vec2(life.y * 5.0, life.x * 20.0)), lump = noise(vec2(atan(o.y, o.x) * 5.0 + life.y * 6.0, life.x * 9.0));
    float curl_ = max(length(o) - 0.83 - lump * 0.05 * smoothstep(-0.2, 0.4, at.y), 0.66 + 0.03 * sin(turn_ * 9.0 + life.y * 9.0) * smoothstep(0.9, 1.9, turn_) - r), pool = (length(vec2(at.x, (at.y + 0.8) * 4.2)) - 0.97) * 0.3, d = joined(curl_, pool, 0.22);
    float flow_ = noise(vec2(r * 17.0 + life.x * 9.0, turn_ * 1.5 + life.y * 8.0)), glass = smoothstep(0.34, 0.0, r - 0.66) * smoothstep(-0.75, 0.1, at.y); a = edge(d);
    body = mix(tint.rgb * 0.3, tint.rgb * 0.85, smoothstep(-1.0, 0.55, at.y)) * (0.8 + 0.4 * flow_); body = mix(body, mix(tint.rgb, vec3(1.0), 0.45), glass * (0.35 + 0.65 * smoothstep(0.35, 0.7, flow_)));
    float far = -d + (lace - 0.5) * 0.34, top = smoothstep(-0.35, 0.5, at.y + at.x * 0.25), foam = smoothstep(0.05 + 0.2 * top, 0.02 + 0.13 * top, far) * (0.35 + 0.65 * top) + smoothstep(0.63, 0.7, lace + 0.1 * top) * 0.5 * smoothstep(-0.9, -0.5, -at.y); body = mix(body, vec3(0.96, 0.99, 1.0), clamp(foam, 0.0, 1.0));`,
  pixel: `vec2 g = at * 3.5; float beat = floor(life.y * 20.0), row = floor(g.y); g.x += floor((chance(vec2(row, beat * 1.7 + life.x * 50.0)) - 0.5) * 5.0) * 0.5; vec2 i = floor(g), f = abs(fract(g) - 0.5); float c = chance(i * 1.7 + life.x * 70.0 + beat * 0.37), on = step(0.38 + 0.5 * length(at * vec2(0.8, 1.15)), c);
    a = on * edge(max(f.x, f.y) - 0.47) * (0.4 + 0.6 * chance(i + 3.1 + beat)); body = c > 0.94 ? vec3(1.0) : c > 0.78 ? mix(tint.brg, tint.rgb, 0.25) : tint.rgb;`,
  plus: `float d = min(max(abs(at.x) - 0.2, abs(at.y) - 0.62), max(abs(at.x) - 0.62, abs(at.y) - 0.2)) - 0.05; a = edge(d) + exp(-max(d, 0.0) * 9.0) * 0.45 * smoothstep(1.0, 0.75, length(at)); body = mix(tint.rgb, vec3(1.0), edge(d + 0.08) * 0.75);`,
  comet: `eaten = true; deep = licks(vec2(at.x, -at.y), life.y * 5.2, life.x, 1.0, life.z * 1.1, 0.03 + soft * 0.3, a);
    body = mix(tint.rgb * vec3(0.85, 0.5, 0.45), mix(tint.rgb, vec3(1.0), smoothstep(0.6, 1.0, deep) * 0.8), smoothstep(0.15, 0.6, deep));`,
  clash: `float n = 12.0 + floor(chance(vec2(life.x, 6.1)) * 4.0), d = star_(at, n, life.x, 1.0, 0.56, deep); a = edge(d); body = mix(tint.rgb * 0.8, mix(tint.rgb, vec3(1.0), 0.75), smoothstep(0.0, 0.8, deep));`,
  star5: `float d = star_(at.yx * vec2(-1.0, 1.0), 5.0, life.x, 0.12, 0.47, deep); a = edge(d); body = mix(tint.rgb * 0.86, mix(tint.rgb, vec3(1.0), 0.35), smoothstep(0.1, 0.7, deep));`,
  halo: `float r = length(at); body = tint.rgb; a = pow(max(0.0, 1.0 - r), 2.6) * 0.5;`,
};

/** These read the block of noise. */
export const BLOCKY = new Set(LOOKS.filter(look => VOLUME.has(look) || /block|licks|whirl/.test(PAINT[look])));

// ---- nodes that change the picture itself ----
/** The word of the program for how strong the node of the picture number ``i`` is for a particle. */
export const strengthOf = i => (i < PAINTED ? `more${Math.floor(i / 4)}.${'xyzw'[i % 4]}` : '1.0');
export const PAINTED = 12;   // so many of them have a strength of their own for every particle; those after that work in full
const KIND = {
  clouds: 'clouds(q * s + vec2(life.x * 37.0, life.x * 11.0 - go))',
  streaks: 'noise(vec2(q.x * s * 3.0 + life.x * 29.0, q.y * s * 0.4 - go * 2.0))',
  cells: '(1.0 - smoothstep(0.0, 0.75, cells(q * s + vec2(life.x * 31.0, -go)).x))',
  ridges: 'crests(q * s + vec2(life.x * 31.0, -go))',
  marble: 'pow(1.0 - abs(sin((q.y * s * 0.5 + clouds(q * s * 0.5 + life.x * 29.0) * 4.0 - go) * 3.1416)), 1.4)',
  caustics: 'caustics_(vec3(q * s * 2.2, life.x * 31.0), go * 1.5)',
  maze: 'maze_(vec3(q * s * 0.95, 0.3), go * 2.0, life.x)',
  scales: 'smoothstep(0.02, 0.2, cells(q * s + vec2(life.x * 31.0, -go)).y)',
};
/** The place on the picture as it was before the node: [what moves it]. */
const MOVES = {
  warp: (p, k) => `{ float s = ${p('scale')}, go = ${p('flow')} * life.y; vec2 q = at * s + life.x * 23.0; at += (vec2(clouds(q + vec2(0.0, -go)), clouds(q + vec2(5.2, 1.3 - go))) - 0.5) * ${p('power')} * 1.6 * ${k}; }`,
  twist: (p, k) => `{ float r = length(at), w = (${p('turns')} * 6.2832 * (1.0 - min(r, 1.0)) + ${p('spin')} * life.y * 6.2832) * ${k}; at = mat2(cos(w), -sin(w), sin(w), cos(w)) * at; }`,
  repeat: (p, k) => `{ float n = floor(${p('count')} + 0.5), part = 6.2832 / n, w = atan(at.x, at.y) + ${p('turn')} * 0.01745 * ${k}, i = floor(w / part + 0.5); w -= i * part; float r = length(at); at = (vec2(sin(w), cos(w)) * r - vec2(0.0, ${p('radius')} * ${k})) / ${p('size')}; if (max(abs(at.x), abs(at.y)) > 1.0) { off_ = true; at = clamp(at, -1.0, 1.0); } px_ /= ${p('size')}; own = fract(own + i * 0.3719); }`,
};
const WORKS = {
  texture: (p, k, n) => `{ vec2 q = at${n}; float s = ${p('scale')}, go = ${p('flow')} * life.y, v = ${'$KIND'}, w = ${p('power')} * ${k}; a *= mix(1.0, smoothstep(0.12, 0.72, v) * 1.15, w); body *= mix(1.0, 0.55 + 0.9 * v, w * 0.7); }`,
  mask: (p, k, n, { form }) => `{ vec2 q = at${n}; float v = ${{ round: 'length(q)', up: 'q.y * 0.5 + 0.5', side: 'q.x * 0.5 + 0.5', arc: 'atan(-q.x, -q.y) / 6.2832 + 0.5' }[form]}, s = ${p('soft')} * 0.5 + 0.004, to = mix(${p('from')}, ${p('to')}, ${k}); a *= smoothstep(${p('from')} - s, ${p('from')} + s, v + (${p('from')} <= 0.0 ? s * 2.0 : 0.0)) * (1.0 - smoothstep(to - s, to + s, v - (to >= 1.0 ? s * 2.0 : 0.0))); }`,
  tones: (p, k) => `{ float n = floor(${p('count')} + 0.5), s = ${p('soft')} * 0.5 + 0.01, v = clamp(a, 0.0, 1.0) * n, f = fract(v), flat_ = (floor(v) + smoothstep(0.5 - s, 0.5 + s, f)) / n, light = max(body.r, max(body.g, body.b)) + 0.0001, l = light * n, lf = (floor(l) + smoothstep(0.5 - s, 0.5 + s, fract(l))) / n; a = mix(a, flat_, ${k}); if (deep >= 0.0) { float w = deep * n; deep = mix(deep, (floor(w) + smoothstep(0.5 - s, 0.5 + s, fract(w))) / n, ${k}); } body *= mix(1.0, lf / light, ${k} * 0.8); }`,
  heat: (p, k) => `{ float v = clamp((deep < 0.0 ? a : deep) * (lit ? 1.1 : 1.0) + ${p('lift')} - ${p('cool')} * life.y, 0.0, 1.0) * 2.999; vec3 c = v < 1.0 ? mix(${p('a')}, ${p('b')}, v) : v < 2.0 ? mix(${p('b')}, ${p('c')}, v - 1.0) : mix(${p('c')}, ${p('d')}, v - 2.0); v /= 2.999; if (lit) { float w = smoothstep(0.03, 0.34, v) * ${k}; body = mix(body, c, w); warm = w * (0.15 + 1.2 * v * v); } else { body = mix(body, c, ${k}); a = mix(a, smoothstep(0.02, 0.42, a), ${k} * 0.8); warm = 0.3 + v * v; } }`,
};
WORKS.tinge = (p, k) => `{ float v = clamp(sqrt(max(dot(body, vec3(0.3, 0.59, 0.11)), 0.0)) + ${p('lift')}, 0.0, 1.0) * 2.999, w = ${p('power')} * ${k}; vec3 c = v < 1.0 ? mix(${p('a')}, ${p('b')}, v) : v < 2.0 ? mix(${p('b')}, ${p('c')}, v - 1.0) : mix(${p('c')}, ${p('d')}, v - 2.0); body = mix(body, c * (1.0 + ${p('shine')} * smoothstep(0.5, 0.95, v / 2.999)), w); }`;
/** Any picture goes round the rainbow: its light and shade stay as they were painted. */
WORKS.hue = (p, k) => `{ float w = ${p('turn')} * 0.0174533 * ${k}; vec3 grey_ = vec3(0.57735); body = max(vec3(0.0), body * cos(w) + cross(grey_, body) * sin(w) + grey_ * dot(grey_, body) * (1.0 - cos(w))); float even_ = dot(body, vec3(0.3, 0.59, 0.11)); body = max(vec3(0.0), mix(vec3(even_), body, mix(1.0, ${p('rich')}, ${k}))) * mix(1.0, ${p('bright')}, ${k}); }`;
/** The air is bent by a body of its own (bend.mjs); here it is only said how much of the particle itself is left to see. */
WORKS.bend = p => `a *= ${p('body')};`;
WORKS.flare = (p, k) => `{ float n_ = floor(${k}), lit_ = fract(${k}); vec3 b_ = body_ / ${p('size')}; if (lit_ > 0.01) { float w = smoothstep(0.42, 0.72, clouds(b_.xy * 1.3 + n_ * 3.71 + own * 13.0) * 0.5 + clouds(b_.zy * 1.3 + n_ * 5.3 + own * 7.0) * 0.5); body += ${p('color')} * (${p('power')} * lit_ * w * (0.25 + 1.2 * max(body.r, max(body.g, body.b)))); } }`;
/** A thin line along which the noise crosses its middle: the steepness is counted in, so that the line is of one width everywhere, and it is torn here and there. */
const VEIN = /* glsl */`float vein_(vec3 q, float wide) { q += (textureLod(block, q * 1.9 + 0.3, 0.0).zwz - 0.5) * 0.09; float e = 0.012, n = textureLod(block, q, 0.0).z; vec3 to = (vec3(textureLod(block, q + vec3(e, 0.0, 0.0), 0.0).z, textureLod(block, q + vec3(0.0, e, 0.0), 0.0).z, textureLod(block, q + vec3(0.0, 0.0, e), 0.0).z) - n) / e; float far = abs(n - 0.5) / max(length(to), 0.35), torn = smoothstep(0.34, 0.6, textureLod(block, q * 0.7 + 0.5, 0.0).z); return exp(-far * far / (wide * wide * 0.1)) * torn; }`;
/** Crests of the noise of the block: one large, one small on it. */
const CREST = /* glsl */`float crest_(vec3 q) { vec2 v = vec2(textureLod(block, q, 0.0).z, textureLod(block, q * 2.3 + 0.41, 0.0).z); v = max(vec2(0.0), 1.0 - abs(v * 2.0 - 1.0) * 5.0); v *= v; return clamp(v.x * 0.72 + v.y * (0.22 + 0.5 * v.x), 0.0, 1.0); }
/** The place on a shell in space, turned round with the whirl: a picture read here has no seam and no fold at the top. */
vec3 stand_(vec3 b, float turn) { return vec3(b.x * cos(turn) - b.z * sin(turn), b.y, b.x * sin(turn) + b.z * cos(turn)); }`;
/** A net of six-sided cells. On a round shell it is laid from the top down, so that the cells keep their form; on the others it goes round. */
const HEXES = /* glsl */`float hexes_(vec3 b, vec2 way, float s_, float t_, float own_, bool round_) {
  vec2 q = round_ ? b.xz / (1.0 + abs(b.y)) * s_ * 2.2 : vec2(way.x * floor(s_ * 3.0 + 0.5), way.y * s_ * 1.6), r = vec2(1.0, 1.7320508), h = r * 0.5, a = mod(q, r) - h, c = mod(q - h, r) - h, g = dot(a, a) < dot(c, c) ? a : c, id = q - g; vec2 e = abs(g); float far = 0.5 - max(dot(e, h), e.x);
  float many = fract(sin(dot(floor(id * vec2(2.0, 1.1547005) + 0.5), vec2(12.9898, 78.233)) + floor(own_ * 97.0)) * 43758.5453), lit_ = pow(0.5 + 0.5 * sin(many * 6.2832 + t_ * 3.0), 6.0); return clamp(smoothstep(0.075, 0.02, far) * 0.95 + 0.3 * lit_ * smoothstep(0.02, 0.3, 0.5 - far) + 0.34 * lit_, 0.0, 1.0); }`;
/** What flows over a shell: each gives n — how strong the picture is at a point; c — the point on the noise, closed round the shell, v — the way from the foot, t — the time. */
const STREAM = {
  streaks: 'textureLod(block, vec3(c * 0.34, v * 0.16 * s - t * 0.22) + o, 0.0).z * 0.62 + textureLod(block, vec3(c * 0.9, v * 0.3 * s - t * 0.42) + o.yzx, 0.0).z * 0.38',
  tongues: '(textureLod(block, vec3(c * 0.3, v * 0.3 * s - t * 0.3) + o, 0.0).z * 0.7 + textureLod(block, vec3(c * 0.7, v * 0.55 * s - t * 0.52) + o.yzx, 0.0).z * 0.3) * 1.2 + 0.12 - v * 0.6',
  veins: 'vein_(vec3(c * 0.2, v * 0.19 * s - t * 0.1) + o, 0.016) + vein_(vec3(c * 0.42, v * 0.4 * s - t * 0.17) + o.yzx, 0.017) * 0.72',
  billows: "puff_(body_, own, life.y, s, t / max(0.001, life.y * 2.0))",
  bands: 'textureLod(block, vec3(c * 0.1, v * 0.62 * s - t * 0.3) + o, 0.0).z * 0.66 + textureLod(block, vec3(c * 0.2, v * 1.5 * s - t * 0.5) + o.yzx, 0.0).z * 0.34',
};
STREAM.ridges = 'crest_(here_ * s * 0.1 - vec3(0.0, t * 0.1, 0.0) + o)';
STREAM.marble = 'pow(1.0 - abs(sin((here_.y * s * 0.3 + textureLod(block, here_ * s * 0.07 - vec3(0.0, t * 0.03, 0.0) + o, 0.0).z * 5.0 - t * 0.5) * 3.1416)), 2.2)';
STREAM.caustics = 'caustics_(here_ * s * 1.6 - vec3(0.0, t * 0.5, 0.0) + o * 5.0, t * 1.5)';
STREAM.maze = 'maze_(here_ * s * 0.8, t * 1.6, own)';
STREAM.hexes = 'hexes_(body_, vec2(at_.x * 0.5 + 0.5, v), s, t, own, ROUND > 0)';
WORKS.stream = (p, k, n_, { kind, relief }, heaps = kind === 'billows' || kind === 'bands') => `{ float v = clamp(at${n_}.y * 0.5 + 0.5, 0.0, 1.0), s = ${p('scale')}, t = ${p('flow')} * life.y * 2.0, w = (at${n_}.x * 0.5 + 0.5 + (${p('relief')} * 0.0 + ${p('swirl')}) * (v * 0.6 - life.y * ${kind === 'bands' ? '2.0' : '0.8'})) * 6.2832; vec2 c = vec2(cos(w), sin(w)) * s * 0.34; vec3 o = vec3(own * 7.31, own * 3.77, own * 5.13);${STREAM[kind].includes('here_') ? `
    vec3 here_ = stand_(body_, ${p('swirl')} * (v * 0.6 - life.y * 0.8) * 6.2832);` : ''}
    float n = ${STREAM[kind].replace('at_.', `at${n_}.`)}, face_ = abs(normalize(normal_).z), edge_ = ${p('rim')}; n = clamp((n - 0.5) * 1.75 + 0.5, 0.0, 1.0);
    float gone = mix(1.08, ${p('cut')} * 1.08, ${k}), far_ = smoothstep(1.0 - ${p('fade')} - 0.001, 1.0, v); gone += far_ * 0.55; float q = ${p('soft')} * 0.5 + 0.01;
    a = smoothstep(gone - q, gone + q, n) * (1.0 - far_ * far_) * smoothstep(0.0, 0.05, v); deep = clamp((n - gone) / 0.58, 0.0, 1.0);
    float side_ = pow(1.0 - face_, 2.0); if (edge_ > 0.0) { a = clamp(a + side_ * edge_ * 0.7 * ${k} * (1.0 - far_), 0.0, 1.0); deep = clamp(deep + side_ * edge_, 0.0, 1.0); } else a *= mix(1.0, smoothstep(0.0, 0.75, face_), -edge_);
    ${heaps || relief ? 'vec3 up_ = normalize(normal_); float sun_ = clamp(dot(up_.z < 0.0 ? -up_ : up_, vec3(-0.45, 0.75, 0.5)), 0.0, 1.0); ' : ''}${heaps ? 'body = tint.rgb * ' + (relief ? '(0.2 + 1.05 * sun_ * sun_ + 0.12 * (1.0 - face_)) * (0.34 + 0.95 * n)' : '(0.42 + 0.62 * sun_) * (0.55 + 0.75 * n)') + ';' : 'body = tint.rgb * (0.7 + 0.5 * deep);'} warm = 0.25 + deep; ${relief ? 'lit = true; deep = mix(deep * (0.62 + 0.5 * sun_), pow(1.0 - n, 1.4) * 1.5, smoothstep(0.16, 0.5, life.y)); deep = clamp(deep, 0.0, 1.0); float eat_ = 0.03 + 0.94 * clamp(textureLod(block, body_ * 1.1 + o, 0.0).w * 1.3 - 0.45 + n * 0.3, 0.0, 1.0); a *= smoothstep(eat_ - 0.05, eat_ + 0.05, tint.a); if (a < 0.3) discard; a = smoothstep(0.3, 0.55, a) / max(tint.a, 0.02);' : ''} }`;
/** The picture is a sheet. ``own`` — every particle keeps one drawing of it; else its frames go by, two of them at once, each moved towards
 *  the other as motion.mjs has found: ``life`` — from the birth to the end, ``loop`` — round and round, every particle from a frame of its own. */
const SHEET = (p, k, take) => (take === 'own' ? `{ vec2 many = floor(vec2(${p('columns')}, ${p('rows')}) + 0.5); float n = max(1.0, min(many.x * many.y, floor(${p('count')} + 0.5))); vec4 c = texture2D(map, cell_(min(floor(life.x * n), n - 1.0), at * 0.5 + 0.5, many, 0.001)); body = c.rgb; a = c.a; }` : `{ vec2 many = floor(vec2(${p('columns')}, ${p('rows')}) + 0.5), q = at * 0.5 + 0.5; float n = max(1.0, min(many.x * many.y, floor(${p('count')} + 0.5))), times = ${p('times')}, go = clamp(${k}, 0.0, 1.0) * times${take === 'loop' ? ' + life.x' : ''}; bool again = ${take === 'loop' ? 'true' : 'times > 1.0'};
    float f = again ? fract(go) * n : clamp(go * n - 0.5, 0.0, n - 1.0), i = min(floor(f), n - 1.0), j = again ? mod(i + 1.0, n) : min(i + 1.0, n - 1.0), t = clamp((f - i - 0.5) / max(${p('smooth')}, 0.001) + 0.5, 0.0, 1.0);
    vec4 m = texture2D(motion, cell_(i, q, many, 0.0079)), one = texture2D(map, cell_(i, q - m.xy * t, many, 0.001)), two = texture2D(map, cell_(j, q - m.zw * (1.0 - t), many, 0.001)); one.rgb *= one.a; two.rgb *= two.a;
    vec4 c = mix(one, two, smoothstep(0.0, 1.0, clamp(t * t * (3.0 - 2.0 * t) * 1.6 - 0.3 + (max(two.r, max(two.g, two.b)) - 0.4) * 0.35, 0.0, 1.0))); body = c.rgb / max(c.a, 0.0001); a = c.a; }`);
const PICTURE_HEAD = /* glsl */`uniform sampler2D motion;
vec2 cell_(float i, vec2 q, vec2 many, float rim) { return (vec2(mod(i, many.x), many.y - 1.0 - floor(i / many.x)) + clamp(q, rim, 1.0 - rim)) / many; }`;
// The light of the camera bends bright colours; a picture is bent the other way first, so that it comes out as it was painted, and its brightest spots do shine.
const PICTURE_LAST = `warm = smoothstep(0.3, 1.0, max(body.r, max(body.g, body.b))); if (hdr > 0.5) { vec3 c = body * min(a, 1.0); c = mix(c, 0.6 - 0.4 * log(max(vec3(0.02), 1.0 - (c - 0.6) / 0.4)), step(0.6, c)); body = c / max(min(a, 1.0), 0.0001); }`;
/** The nodes of the picture as pieces of the program and the values they need. Those that move the place go from the last to the first,
 *  for the program asks where a point of the screen was before; those that work on the colour go as they stand in the graph. ``only`` — the nodes of one type alone: what a halo takes of them. */
export function paintOf(nodes, only = null) {
  const values = {}, moves = [], works = []; let sheet = '';
  nodes.forEach((n, i) => {
    if (only && n.type !== only) return;
    const k = strengthOf(i), p = key => { const name = `p${i}_${key}`; values[name] = [i, key]; return name; };
    if (n.type === 'sheet') sheet = SHEET(p, k, n.params.take);
    else if (MOVES[n.type]) moves.unshift(MOVES[n.type](p, k));
    else { const code = WORKS[n.type](p, k, `_${i}`, n.params).replace('$KIND', KIND[n.params.kind] || ''); if (code.includes(`at_${i}`)) moves.unshift(`at_${i} = at;`); works.push(code); }
  });
  const kept = [...moves.join(' ').matchAll(/\b(at_\d+) = at;/g)].map(m => m[1]);
  const uniforms = Object.entries(values).map(([name, [i, key]]) => `uniform ${typeof nodes[i].params[key] === 'string' ? 'vec3' : 'float'} ${name};`).join(' ');
  return { values, uniforms, sheet, block: nodes.some(n => n.type === 'stream'), relief: nodes.findIndex(n => n.type === 'stream' && n.params.relief), before: `${kept.length ? `vec2 ${kept.join(', ')}; ` : ''}${moves.join('\n  ')}`, after: works.join('\n  ') };
}
/** What of the nodes is in the program itself: when these words change, the program is made anew. */
export const paintKey = nodes => nodes.map(n => n.type + (n.params.kind || n.params.form || n.params.take || '') + (n.params.relief ? '~' : '')).join('.');

/** What every look goes through, from the place on the square to the colour. The pieces come as words: an engine puts the same ones into a program of its own. */
export const mainOf = ({ before, look, last, after, outline }) => /* glsl */`void main() {
  bool lit = false; float warm = 1.0;   // lit — the body has light of its own, heat lies over it; warm — what share of the glow this point takes
  px_ = max(fwidth(place.x), fwidth(place.y)); bool off_ = false; float deep = -1.0;   // off_ — outside of every copy; deep — how far in the form the point is, when the look knows it
  vec2 at = place; vec3 body = tint.rgb; float a = 1.0, own = vLife.x; bool eaten = false; vec4 life = vLife;
  ${before}
  life.x = own;
  ${look}
  ${last}
  life.x = vLife.x; a = min(a, 1.6);
  ${outline ? 'body = inkColour; a = smoothstep(0.3, 0.6, a);' : after}
  if (!eaten && life.z > 0.0) {
    float n = clouds(at * grain + life.x * 53.0), gone = mix(-soft, 1.0 + soft, life.z - ink * 0.4) * 0.86 + 0.07, left = smoothstep(gone - soft * 0.5, gone + soft * 0.5, n);
    a *= left; body *= 1.0 + life.w * (1.0 - left) * 2.0;    // the edge that is being eaten burns brighter
  }
  a *= off_ ? 0.0 : tint.a;
  if (a < 0.002) discard;
  gl_FragColor = vec4(${outline ? 'body' : 'hdr > 0.5 ? body * (1.0 + life.w * warm) : heated(body, life.w * warm)'}, min(1.0, a));`;
/** What the lamps of the effect add to a body; what shines by itself needs none. */
const LAMPED = 'if (lampMany > 0 && lampOwn > -2) gl_FragColor.rgb += body * lamps_(place) * clamp(1.0 - life.w * warm, 0.0, 1.0);';
/** The program of a look: one of LOOKS, ``picture`` (a file), ``body`` (a drawn or solid form with its own colours), ``mist``, ``halo``;
 *  ``outline`` — the larger body behind it, all of one colour; ``paint`` — what paintOf gives. */
export const fragment = (look, outline = false, paint = null) => /* glsl */`
${SHARED}
uniform float grain, soft, ink, shadeBy, hdr; uniform vec3 inkColour; uniform sampler2D map;
${paint?.uniforms || ''}
${look === 'picture' ? PICTURE_HEAD : ''}
${NOISE}
${LAMP_HEAD}
${BLOCKY.has(look) || paint?.block ? VOLUME_HEAD + TONGUES : ''}${paint?.block ? VEIN + PUFF + CREST + HEXES : ''}
${mainOf({ before: paint?.before || '', look: look === 'picture' && paint?.sheet ? paint.sheet + ' body *= tint.rgb;' : VOLUME_PAINT[look] || PAINT[look], last: look === 'picture' ? PICTURE_LAST : '', after: paint?.after || '', outline })}
  #ifdef LAMPS
  ${LAMPED}
  #endif
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;
/** The same pieces for a player in an engine: it has no page and puts its programs together when an effect is taken in (tools/effects_unity.mjs). */
export const PIECES = { noise: NOISE, block: VOLUME_HEAD + TONGUES, stream: VEIN + PUFF + CREST + HEXES, sheet: PICTURE_HEAD, last: PICTURE_LAST, lamps: LAMP_HEAD, lamped: LAMPED, looks: { ...PAINT, ...VOLUME_PAINT }, heated: HEATED };

export const THREAD_VERTEX = /* glsl */`
attribute vec4 tone; attribute float across, heat; varying vec4 tint; varying float aside, hot;
void main() { tint = tone; hot = heat; aside = across; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
export const THREAD_FRAGMENT = /* glsl */`
uniform float hdr; varying vec4 tint; varying float aside, hot;
${HEATED}
void main() {
  float a = tint.a * max(0.0, 1.0 - aside * aside);
  if (a < 0.002) discard;
  gl_FragColor = vec4(hdr > 0.5 ? tint.rgb * (1.0 + hot) : heated(tint.rgb, hot), min(1.0, a));
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;
/** A lightning: white and thin in the middle, its colour around. */
export const BOLT_FRAGMENT = /* glsl */`
uniform float hdr; varying vec4 tint; varying float aside, hot;
${HEATED}
void main() {
  float x = min(1.0, abs(aside)), core = smoothstep(0.24, 0.07, x), near = smoothstep(0.5, 0.1, x), a = tint.a * min(1.0, core + near * 0.5 + pow(1.0 - x, 2.2) * 0.42);
  if (a < 0.002) discard;
  gl_FragColor = vec4(hdr > 0.5 ? mix(tint.rgb, vec3(1.0), core * 0.6) * (1.0 + hot) : mix(heated(tint.rgb, hot), vec3(1.0), core * 0.88), a);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;
