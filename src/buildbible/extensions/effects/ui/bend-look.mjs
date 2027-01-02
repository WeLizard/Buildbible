// How the particles bend the air: the square of each says how far aside the picture is taken. Put together with the rest of the program in looks.mjs and cloud.mjs, drawn by bend.mjs.

/** The layers of three.js: what bends the air is never drawn with the rest, what stands solid hides the air behind it. */
export const AIR = 1, SOLID = 2;

/** How far aside each kind takes the picture: ``way`` in the halves of the particle. */
const KINDS = {
  heat: 'vec2 q = place * bendScale + own * 23.0; float go = bendFlow * vLife.y; way = (vec2(clouds(q + vec2(0.0, -go)), clouds(q * 1.07 + vec2(5.2, 1.3 - go * 1.2))) - 0.5) * 0.42 * near * near * much;',
  lens: 'way = -place * near * near * 0.75 * much;',
  wave: 'float ring = (r - 0.76) / 0.12; way = -place / max(r, 0.0001) * exp(-ring * ring) * 0.13 * smoothstep(1.0, 0.9, r) * much;',
  twist: 'float w = 2.6 * near * near * much, c = cos(w), s = sin(w); way = mat2(c, -s, s, c) * place - place;',
};
/** Where the square lies, how far it is from the eye and how far a step on it goes on the screen. Goes into the program of the particles (looks.mjs) in place of their own way. */
export const BEND_VERTEX = /* glsl */`
#ifdef BEND_LIES
  vec4 seen = modelViewMatrix * vec4(iPlace + turned(vec3(position.xy * iSize.x * grow, 0.0), iTurn), 1.0);
  vec2 x_ = (modelViewMatrix * vec4(turned(vec3(1.0, 0.0, 0.0), iTurn), 0.0)).xy, y_ = (modelViewMatrix * vec4(turned(vec3(0.0, 1.0, 0.0), iTurn), 0.0)).xy; float half_ = iSize.x * grow * 0.5;
#else
  vec4 seen = modelViewMatrix * vec4(iPlace, 1.0); float half_ = max(iSize.x, min(iSize.y, iSize.x * 3.0)) * grow * 0.5; vec2 x_ = vec2(length(modelViewMatrix[0].xyz), 0.0), y_ = vec2(0.0, x_.x);
  seen.xy += (position.x * x_ + position.y * y_) * half_ * 2.0;
#endif
  deep_ = -seen.z; vec2 lens_ = vec2(projectionMatrix[0][0], projectionMatrix[1][1]) * half_ * 0.5 / (projectionMatrix * seen).w; bent_ = vec4(x_ * lens_, y_ * lens_);`;
/** ``strength`` — the word of the program for how strong the node is for this particle. */
export const bendFragment = (kind, strength, shared, noise) => /* glsl */`
${shared}
varying vec4 bent_; varying float deep_; uniform float bendPower, bendScale, bendFlow;
${noise}
void main() {
  float r = length(place), near = max(0.0, 1.0 - r * r), much = bendPower * ${strength} * min(1.0, tint.a), own = vLife.x; if (near <= 0.0 || much == 0.0) discard;
  vec2 way = vec2(0.0); ${KINDS[kind]}
  gl_FragColor = vec4(way.x * bent_.xy + way.y * bent_.zw, deep_, 1.0);
}`;
