// GPU-проекция слоёв-камер в UV-атлас. Зеркало проверенного ядра proj_core.py (numpy):
// видимость по карте глубины, вес по углу нормали, край кадра, спад от точки интереса, маска-ластик,
// сведение взвешенным средним в линейном цвете, растяжка краёв (bleed).
//
// Режим «первый слой главный» (opts.protect), по рекомендации projection_layers_first_layer_wins.md:
//   слои идут по порядку списка (верхний главный), собираются снизу вверх обычным alpha-over;
//   у каждого слоя отдельно: цвет, техническая пригодность (угол, край кадра), намеренная непрозрачность (зона, маска, ползунок);
//   микродыры внутри слоя сначала добираются повторной проверкой видимости с ослабленным допуском, потом цветом соседей ЭТОГО ЖЕ слоя;
//   пиксель закрывает нижние слои на 100%, только когда у его слоя есть пригодный цвет; сглаживание края не гасит единственный пригодный источник.
import * as THREE from '/static/vendor/three/three.module.js';

const VS_UV = /* glsl */`
varying vec3 vPos; varying vec3 vNrm; varying vec2 vUv;
void main(){
  vUv = uv;
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vPos = wp.xyz;
  vNrm = normalize(mat3(modelMatrix) * normal);
  gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0);
}`;

// Огибающая проекция: цилиндр вокруг оси слоя (тату/декали на конечностях). Угол вокруг оси → u,
// высота вдоль оси → v; видимость по радиальной глубине, вес по нормали к радиусу. Окно u шире охвата
// на overlap с каждой стороны: спад кромки съедает поля, а не полезный охват.
const GLSL_CYL = /* glsl */`
uniform float uCyl; uniform vec3 uCylO; uniform vec3 uCylA; uniform vec3 uCylT1; uniform vec3 uCylT2;
uniform float uCylW; uniform float uCylH0; uniform float uCylH; uniform float uCylR; uniform float uCylFlip; uniform float uCylFar;
vec2 cylUv(vec3 p){
  vec3 q = p - uCylO; float h = dot(q, uCylA); vec3 perp = q - uCylA * h;
  float ang = atan(dot(perp, uCylT2), dot(perp, uCylT1));
  float u = (ang + uCylW * 0.5) / uCylW; if (uCylFlip > 0.5) u = 1.0 - u;
  return vec2(u, (h - uCylH0) / uCylH);
}
float cylRad(vec3 p){ vec3 q = p - uCylO; return length(q - uCylA * dot(q, uCylA)); }
vec3 cylDir(vec3 p){ vec3 q = p - uCylO; vec3 perp = q - uCylA * dot(q, uCylA); return perp / max(length(perp), 1e-6); }
vec3 cylTan(vec3 p){ return normalize(cross(uCylA, cylDir(p))); }
`;

export const GLSL_ALIGN = /* glsl */`
uniform vec4 uAlign;           // ручное/авто совмещение картинки слоя с моделью: сдвиг x, y (доля кадра, y вверх), поворот (рад), масштаб
vec2 alignUv(vec2 uv){
  vec2 q = uv - 0.5; float cs = cos(uAlign.z), sn = sin(uAlign.z);
  q = vec2(cs * q.x + sn * q.y, -sn * q.x + cs * q.y) / uAlign.w;      // содержимое повёрнуто на +rot (против часовой) и увеличено в zoom
  return q + 0.5 - uAlign.xy;                                            // и сдвинуто на +shift
}
`;

const FS_LAYER = /* glsl */`
precision highp float;
#ifdef LANDING
#define MISS { gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0); return; }
#else
#define MISS { discard; }
#endif
varying vec3 vPos; varying vec3 vNrm; varying vec2 vUv;
${GLSL_CYL}
uniform mat4 uView; uniform mat4 uProj;
uniform vec3 uCamPos; uniform vec3 uCamZ;
uniform float uOrtho; uniform float uScale; uniform float uTanHalf;
uniform sampler2D uDepth; uniform float uZres;
uniform sampler2D uImage; uniform sampler2D uMask; uniform float uHasMask; uniform float uAlphaCut;
uniform float uGain;           // непрозрачность (в режиме «первый главный»), иначе непрозрачность * приоритет
uniform float uCosLimit; uniform float uCosCore; uniform float uEdgeFade;
uniform float uUseZone; uniform vec3 uZonePoint; uniform float uZoneIn; uniform float uZoneOut; uniform float uZoneCyl;
uniform float uMode;           // 0 цвет, 1 вес
uniform float uV2;             // 1: режим «первый главный»: пишем цвет+технический вес или намеренную непрозрачность по отдельности
uniform float uOut;            // 0: цвет и вес, 1: намеренная непрозрачность (зона, маска, ползунок)
uniform float uRelax;          // допуск глубины: 1 обычный, >1 ослабленный (повторная проверка кандидатов в дыры)
uniform float uOccM; uniform float uOccGap;   // запас у края загораживающей детали: радиус по картинке и разница глубин, м
uniform float uSharp;                         // степень веса слоя при сведении средним: 1 — как было
uniform sampler2D uCand; uniform float uUseCand;
uniform vec3 uColorGain;       // выравнивание яркости слоя (1,1,1 = без изменений)
uniform vec4 uClip; uniform float uUseClip;     // плоскость сечения: оставляется то, где dot(n, p) + c >= 0 (xyz = n, w = c)
${GLSL_ALIGN}
float sstep(float e0, float e1, float x){ float t = clamp((x - e0) / max(e1 - e0, 1e-9), 0.0, 1.0); return t * t * (3.0 - 2.0 * t); }
// расстояние до точки зоны: цилиндр вдоль взгляда (по экрану, глубина не считается: затылок в профиле входит в зону) или шар
float zoneDist(){ vec3 dv = vPos - uZonePoint; if (uZoneCyl > 0.5) dv -= uCamZ * dot(dv, uCamZ); return length(dv); }
#ifdef LANDING
uniform vec4 uWindowClip; uniform float uUseWindowClip;
#endif
void main(){
#ifdef LANDING
  if (uUseWindowClip > 0.5 && dot(uWindowClip.xyz, vPos) + uWindowClip.w < 0.0) discard;      // срезанного в окне не видно
#endif
  if (uUseClip > 0.5 && dot(uClip.xyz, vPos) + uClip.w < 0.0) MISS       // срезанная часть не красится
  if (uUseCand > 0.5 && texture2D(uCand, vUv).r < 0.5) MISS
  vec4 v = uView * vec4(vPos, 1.0);
  float d = -v.z;
  vec4 c = uProj * v;
  vec2 uvp = (c.xy / c.w) * 0.5 + 0.5;
  if (uCyl > 0.5) { uvp = cylUv(vPos); d = cylRad(vPos); }
  if (d < 1e-3 || uvp.x < 0.0 || uvp.x > 1.0 || uvp.y < 0.0 || uvp.y > 1.0) MISS
  vec3 n = normalize(vNrm);
  vec3 vdir = uCyl > 0.5 ? cylDir(vPos) : (uOrtho > 0.5 ? uCamZ : normalize(uCamPos - vPos));
  float cosv = dot(n, vdir);
  // видимость: глубина текселя против минимума карты глубины 3x3 (5x5 при ослабленной проверке), допуск растёт с наклоном
  vec2 px = vec2(1.0 / uZres);
  float zmin = 1e9;
  for (int j = -2; j <= 2; j++) for (int i = -2; i <= 2; i++) {
    if (uRelax < 1.5 && (abs(i) > 1 || abs(j) > 1)) { continue; }
    zmin = min(zmin, texture2D(uDepth, uvp + vec2(float(i), float(j)) * px).r);
  }
  float cc = clamp(cosv, 0.08, 1.0);
  float slope = min(sqrt(1.0 - cc * cc) / cc, 4.0);
  float pix = uOrtho > 0.5 ? uScale / uZres : d * 2.0 * uTanHalf / uZres;
  if (uCyl > 0.5) pix = max(uCylR * uCylW, uCylH) / uZres;
  float bias = (pix * (1.5 + 1.5 * slope) + 0.0003) * uRelax;
  if (d > zmin + bias) MISS
  // запас у края загораживающей детали (L.occMargin, м; 0 — выкл.): точка видна, но рядом в кадре (до uOccM по картинке)
  // есть деталь ближе на uOccGap — генератор мог нарисовать эту деталь, её тень или сдвинутый силуэт поверх точки
  // (фантомы прядей на затылке). Вес такой точки x0.02: её забирает другой ракурс, который видит точку, а если не видит
  // никто — остаётся этот (цвет — среднее по весам), без дыры. Прежний запрет выкидывал узкие пряди чёлки целиком.
  float occF = 1.0;
  if (uOccM > 0.0) {
    float rpx = uOccM / max(pix, 1e-7);
    for (int k = 0; k < 16; k++) {
      float a = float(k) * 0.3926991; float rr = (k < 8 ? 0.5 : 1.0) * rpx;
      float zs = texture2D(uDepth, uvp + vec2(cos(a), sin(a)) * rr * px).r;
      if (zs < d - uOccGap) { occF = 0.02; break; }
    }
  }
  float wt = sstep(uCosLimit, uCosCore, cosv);
  float edge = min(min(uvp.x, 1.0 - uvp.x), min(uvp.y, 1.0 - uvp.y));
  wt *= sstep(0.0, uEdgeFade, edge);
  float wi = uGain;
  if (uUseZone > 0.5) { wi *= 1.0 - sstep(uZoneIn, uZoneOut, zoneDist()); }
  if (uHasMask > 0.5) { wi *= texture2D(uMask, vUv).r; }
#ifdef LANDING
  gl_FragColor = vec4(wi < 0.5 ? 0.0 : wt * occF * texture2D(uImage, alignUv(uvp)).a, 0.0, 0.0, 1.0);
  return;
#endif
  if (uV2 > 0.5) {
    if (wt <= 1e-5) MISS
    if (uOut > 0.5) { gl_FragColor = vec4(wi, 0.0, 0.0, 1.0); return; }
    vec4 ti2 = texture2D(uImage, alignUv(uvp));      // прозрачное в картинке слоя (фон генерации, вне маски) этот слой не красит
    if (ti2.a < uAlphaCut) MISS
    float wa = wt * ti2.a * occF;
    if (wa <= 1e-5) MISS
    vec3 col2 = ti2.rgb * uColorGain;
    if (uMode > 0.5) col2 = vec3(1.0);
    gl_FragColor = vec4(col2, wa);
    return;
  }
  float w = pow(max(wt * wi, 0.0), uSharp);     // L.sharp > 1: ракурс с лучшим весом забирает точку почти целиком (меньше размытия от среднего)
  if (w <= 1e-5) MISS
  w *= occF;
  vec4 ti = texture2D(uImage, alignUv(uvp));      // альфа картинки слоя: прозрачный фон генерации не красит края прядей серым
  if (ti.a < uAlphaCut) MISS
  w *= ti.a; if (w <= 1e-7) MISS
  vec3 col = ti.rgb * uColorGain;
  if (uMode > 0.5) col = vec3(1.0);
  gl_FragColor = vec4(col * w, w);
}`;

// «Куда ляжет»: тот же расчёт слоя, но на экране, а не в развёртке; второй проход обводит и штрихует
const VS_LAND = /* glsl */`
varying vec3 vPos; varying vec3 vNrm; varying vec2 vUv;
void main(){
  vUv = uv; vec4 wp = modelMatrix * vec4(position, 1.0); vPos = wp.xyz; vNrm = normalize(mat3(modelMatrix) * normal);
  gl_Position = projectionMatrix * viewMatrix * wp;
}`;
const FS_LAND = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tLand; uniform vec2 uPx; uniform float uRatio; uniform float uMiss; uniform float uTint;
const float NO = 0.12, WEAK = 0.4;      // ниже NO слой при сведении стопкой не красит, до WEAK красит вскользь
void main(){
  vec4 t = texture2D(tLand, vUv);
  if (t.a < 0.5) discard;
  float hit = t.r >= NO ? 1.0 : 0.0, sum = 0.0, all = 0.0;
  // обводится пятно целиком, а не каждая складка: доля закрашенного вокруг точки, граница — там, где её половина
  for (int k = 0; k < 24; k++) {
    float a = float(k) * 2.3999632, r = sqrt((float(k) + 0.5) / 24.0) * 9.0;
    vec4 s = texture2D(tLand, vUv + vec2(cos(a), sin(a)) * uPx * uRatio * r);
    float h = s.r >= NO ? 1.0 : 0.0; sum += h * s.a; all += s.a;
  }
  float part = sum / max(all, 1.0), line = 1.0 - smoothstep(0.06, 0.13, abs(part - 0.5));
  if (line > 0.02) { gl_FragColor = vec4(1.0, 0.416, 0.533, 0.95 * line); return; }
  float stripe = step(0.5, fract((gl_FragCoord.x + gl_FragCoord.y) / (11.0 * uRatio)));
  if (hit < 0.5) gl_FragColor = vec4(0.05, 0.05, 0.07, uMiss * mix(0.45, 0.78, stripe));
  else if (t.r < WEAK) gl_FragColor = vec4(1.0, 0.72, 0.25, max(uMiss, uTint) * 0.42 * step(0.72, fract((gl_FragCoord.x - gl_FragCoord.y) / (11.0 * uRatio))));
  else gl_FragColor = vec4(1.0, 0.416, 0.533, 0.26 * uTint);
  if (gl_FragColor.a < 0.01) discard;
}`;

const VS_DEPTH = /* glsl */`
varying float vD; varying vec3 vW;
void main(){ vec4 mv = modelViewMatrix * vec4(position, 1.0); vD = -mv.z; vW = (modelMatrix * vec4(position, 1.0)).xyz; gl_Position = projectionMatrix * mv; }`;
const FS_DEPTH = /* glsl */`
varying float vD; varying vec3 vW;
uniform vec4 uClip; uniform float uUseClip;
void main(){ if (uUseClip > 0.5 && dot(uClip.xyz, vW) + uClip.w < 0.0) discard; gl_FragColor = vec4(vD, vD, vD, 1.0); }`;

// растеризация в цилиндр-пространстве: clip-координаты из цилиндр-UV, глубина = радиус от оси
const VS_CYL = /* glsl */`
varying float vD; varying vec3 vW; varying vec3 vNrm; varying vec2 vUv;
${GLSL_CYL}
void main(){
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vW = wp.xyz; vNrm = normalize(mat3(modelMatrix) * normal); vUv = uv;
  vec2 cuv = cylUv(wp.xyz); vD = cylRad(wp.xyz);
  gl_Position = vec4(cuv * 2.0 - 1.0, clamp(vD / uCylFar, 0.0, 1.0) * 2.0 - 1.0, 1.0);
}`;
const FS_CYL_COLOR = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tAtlas;
void main(){ gl_FragColor = vec4(texture2D(tAtlas, vUv).rgb, 1.0); }`;
const FS_CYL_SHADED = /* glsl */`
precision highp float;
varying vec3 vW; varying vec3 vNrm; varying vec2 vUv;
${GLSL_CYL}
uniform sampler2D tAtlas;
void main(){
  vec3 n = normalize(vNrm); vec3 rd = cylDir(vW); vec3 tu = cylTan(vW);
  vec3 ld = normalize(-tu * 0.6 + uCylA * 0.75 + rd * 0.55);
  float dif = max(dot(n, ld), 0.0);
  vec3 col = texture2D(tAtlas, vUv).rgb * (0.30 + 0.85 * dif);
  gl_FragColor = vec4(col, 1.0);
}`;
const FS_CYL_NORMAL = /* glsl */`
precision highp float;
varying vec3 vW; varying vec3 vNrm;
${GLSL_CYL}
void main(){
  vec3 n = normalize(vNrm); vec3 rd = cylDir(vW); vec3 tu = cylTan(vW);
  gl_FragColor = vec4(vec3(dot(n, tu), dot(n, uCylA), dot(n, rd)) * 0.5 + 0.5, 1.0);
}`;

const FS_POS = /* glsl */`
precision highp float;
varying vec3 vPos; varying vec3 vNrm; varying vec2 vUv;
void main(){ gl_FragColor = vec4(vPos, 1.0); }`;

const VS_QUAD = /* glsl */`
varying vec2 vUv;
void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

const FS_COMPOSE = /* glsl */`
precision highp float;
varying vec2 vUv;
uniform sampler2D tAccum; uniform sampler2D tCov; uniform sampler2D tBase; uniform sampler2D tPaint;
uniform float uHasBase; uniform float uFullAt; uniform vec3 uFallback; uniform float uMode;
uniform float uHasPaint; uniform float uHoles; uniform float uOwnView;
void main(){
  vec4 a = texture2D(tAccum, vUv);
  float cov = texture2D(tCov, vUv).r;
  vec3 base = uHasBase > 0.5 ? texture2D(tBase, vUv).rgb : uFallback;
  if (uOwnView > 0.5) base = vec3(0.13);      // «кто где»: там, где не главный ни один слой, — тёмно-серый, а не основа
  vec3 rgb = a.a > 1e-6 ? a.rgb / a.a : base;
  float k = clamp(a.a / uFullAt, 0.0, 1.0);
  vec3 col = mix(base, rgb, k);
  float pa = 0.0;
  if (uHasPaint > 0.5) {      // ручная докраска поверх всего; в «кто где» — чёрно-белой штриховкой, как метка строки «Кисть» в списке
    vec4 p = texture2D(tPaint, vUv); pa = p.a;
    vec3 pc = p.rgb;
    if (uOwnView > 0.5) pc = mix(vec3(0.97), vec3(0.06), step(0.5, fract((vUv.x + vUv.y) * 220.0)));
    col = mix(col, pc, uOwnView > 0.5 ? clamp(p.a * 1.6, 0.0, 1.0) : p.a);
  }
  if (uMode > 0.5) col = vec3(clamp(a.a, 0.0, 1.0));
  // подсветка дыр: внутри островов, где ни один слой и ни одна кисть не дали цвета
  if (uHoles > 0.5 && cov > 0.5 && k < 0.5 && pa < 0.5 && uHasBase < 0.5) col = vec3(1.0, 0.0, 1.0);
  gl_FragColor = vec4(col, cov > 0.5 ? 1.0 : 0.0);
}`;

const FS_BLEED = /* glsl */`
precision highp float;
varying vec2 vUv;
uniform sampler2D tSrc; uniform vec2 uTexel;
void main(){
  vec4 c = texture2D(tSrc, vUv);
  if (c.a > 0.5) { gl_FragColor = c; return; }
  vec3 s = vec3(0.0); float n = 0.0;
  for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
    vec4 t = texture2D(tSrc, vUv + vec2(float(i), float(j)) * uTexel);
    if (t.a > 0.5) { s += t.rgb; n += 1.0; }
  }
  gl_FragColor = n > 0.0 ? vec4(s / n, 1.0) : c;
}`;

const FS_COPY = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tSrc;
void main(){ gl_FragColor = vec4(texture2D(tSrc, vUv).rgb, 1.0); }`;

const FS_WHITE = /* glsl */`void main(){ gl_FragColor = vec4(1.0); }`;

// ---- режим «первый главный»: дыры, заливка, сведение слоя
const GLSL_VALID = /* glsl */`
uniform sampler2D tT1; uniform sampler2D tT2;
float validAt(vec2 uv){ return (texture2D(tT1, uv).a > 1e-4 && texture2D(tT2, uv).r > 1e-4) ? 1.0 : 0.0; }`;

const FS_VDIL = /* glsl */`
precision highp float;
varying vec2 vUv; uniform vec2 uTexel;
${GLSL_VALID}
void main(){
  float m = 0.0;
  for (int j = -3; j <= 3; j++) for (int i = -3; i <= 3; i++) m = max(m, validAt(vUv + vec2(float(i), float(j)) * uTexel));
  gl_FragColor = vec4(m, m, m, 1.0);
}`;

// закрытие (расширение, потом сжатие) отдаёт КАНДИДАТОВ в дыры: закрытое минус реальное покрытие, только внутри островов
const FS_VERO = /* glsl */`
precision highp float;
varying vec2 vUv; uniform vec2 uTexel; uniform sampler2D tD; uniform sampler2D tCov;
${GLSL_VALID}
void main(){
  float m = 1.0;
  for (int j = -3; j <= 3; j++) for (int i = -3; i <= 3; i++) m = min(m, texture2D(tD, vUv + vec2(float(i), float(j)) * uTexel).r);
  float v = validAt(vUv), cov = texture2D(tCov, vUv).r;
  float h = (m > 0.5 && v < 0.5 && cov > 0.5) ? 1.0 : 0.0;
  gl_FragColor = vec4(h, m, v, 1.0);
}`;

// заливка кандидатов цветом ближайших пригодных пикселей ТОГО ЖЕ слоя (взвешенно техническим весом), пишем только в маску дыр
const FS_FILL = /* glsl */`
precision highp float;
varying vec2 vUv; uniform vec2 uTexel; uniform sampler2D tH; uniform float uSel;
${GLSL_VALID}
void main(){
  vec4 a = texture2D(tT1, vUv); float wi = texture2D(tT2, vUv).r;
  bool valid = a.a > 1e-4 && wi > 1e-4;
  vec3 col = a.rgb; float wt = a.a;
  if (!valid && texture2D(tH, vUv).r > 0.5) {
    vec3 s = vec3(0.0); float sw = 0.0, si = 0.0, n = 0.0;
    for (int j = -3; j <= 3; j++) for (int i = -3; i <= 3; i++) {
      vec2 uv = vUv + vec2(float(i), float(j)) * uTexel;
      vec4 t1 = texture2D(tT1, uv); float t2 = texture2D(tT2, uv).r;
      if (t1.a > 1e-4 && t2 > 1e-4) { s += t1.rgb * t1.a; sw += t1.a; si += t2; n += 1.0; }
    }
    if (n > 0.0) { col = s / sw; wt = sw / n; wi = si / n; }
  }
  gl_FragColor = uSel < 0.5 ? vec4(col, wt) : vec4(wi, 0.0, 0.0, 1.0);
}`;

// слой в результат (alpha-over, premultiplied): в ядре alpha = 1; в полосе перехода плавно; если ниже нет пригодного слоя, сглаживание края не гасит цвет
const FS_LAYERCOMP = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tBelow; uniform float uCore;
${GLSL_VALID}
float sstep(float e0, float e1, float x){ float t = clamp((x - e0) / max(e1 - e0, 1e-9), 0.0, 1.0); return t * t * (3.0 - 2.0 * t); }
void main(){
  vec4 a = texture2D(tT1, vUv); float wi = texture2D(tT2, vUv).r;
  if (!(a.a > 1e-4 && wi > 1e-4)) { discard; }
  float below = texture2D(tBelow, vUv).r;
  float tech = below > 0.5 ? sstep(0.0, uCore, a.a) : 1.0;
  float alpha = clamp(tech * min(wi, 1.0), 0.0, 1.0);
  gl_FragColor = vec4(a.rgb * alpha, alpha);
}`;

const FS_BELOW = /* glsl */`
precision highp float;
varying vec2 vUv;
${GLSL_VALID}
void main(){ if (validAt(vUv) < 0.5) { discard; } gl_FragColor = vec4(1.0); }`;

// ---- режим «стопка» (opts.blend === 'stack'): каждая точка у ОДНОГО слоя, детали не смешиваются.
// Владелец точки — самый верхний слой списка, который видит её не намного хуже лучшего (uDelta); при «прядях целиком»
// остров UV (прядь) целиком отдаётся одному слою. На стыке плавно сводится только тон (низкие частоты, ширина uR),
// рисунок (высокие частоты) переключается почти жёстко (uRn ≈ 1–3 текселя) — по образцу multiband-сшивки панорам.
const GLSL_ID = /* glsl */`
float idAt(sampler2D t, vec2 uv){ vec4 c = texture2D(t, uv); return floor(c.r * 255.0 + 0.5) + floor(c.g * 255.0 + 0.5) * 256.0 + floor(c.b * 255.0 + 0.5) * 65536.0; }`;

const VS_ISL = /* glsl */`
attribute float aIsl; varying float vIsl;
void main(){ vIsl = aIsl; gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0); }`;
const FS_ISL = /* glsl */`
precision highp float;
varying float vIsl;
void main(){ float id = floor(vIsl + 0.5); gl_FragColor = vec4(mod(id, 256.0) / 255.0, mod(floor(id / 256.0), 256.0) / 255.0, floor(id / 65536.0) / 255.0, 1.0); }`;

// слой в хранилище стопки: rgb = цвет слоя, a = пригодность u = технический вес (угол, край кадра, альфа картинки).
// Намеренная непрозрачность (зона, ластик, ползунок) — да/нет по половине: стёртое больше чем наполовину слой не красит вовсе,
// иначе мазок ластика ничего не меняет, пока не сотрёт почти всё (при строгом «верхний главнее»)
const FS_STORE = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tT1; uniform sampler2D tT2; uniform float uGate;
void main(){
  vec4 a = texture2D(tT1, vUv); float wi = texture2D(tT2, vUv).r;
  float u = (a.a > 1e-4 && wi >= uGate) ? a.a : 0.0;
  gl_FragColor = vec4(u > 0.0 ? a.rgb : vec3(0.0), u);
}`;
// намеренная непрозрачность слоя (спад зоны × маска × непрозрачность) — отдельно, для мягкого сведения стопки
const FS_WSTORE = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tT2;
void main(){ gl_FragColor = vec4(clamp(texture2D(tT2, vUv).r, 0.0, 1.0), 0.0, 0.0, 1.0); }`;
// вес владельца точки: там, где точку красит слой uIdx, — его намеренная непрозрачность
const FS_WOWN = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tOwn; uniform sampler2D tW; uniform float uIdx;
void main(){
  float o = floor(texture2D(tOwn, vUv).r * 255.0 + 0.5);
  if (abs(o - (uIdx + 1.0)) > 0.5) { discard; }
  gl_FragColor = vec4(texture2D(tW, vUv).r, 0.0, 0.0, 1.0);
}`;
// мягкое сведение: tA — стопка, где слой красит везде, где у него есть вес; tB — только там, где вес почти полный
// (то, что под краем слоя). Итог — B, поверх него A с прозрачностью веса владельца. Где под краем нет ничего,
// альфа уменьшается так, что при сведении с основой (k = a / uFullAt) слой ляжет поверх основы с той же долей.
const FS_SOFTMIX = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tA; uniform sampler2D tB; uniform sampler2D tW; uniform float uFullAt;
void main(){
  vec4 a = texture2D(tA, vUv), b = texture2D(tB, vUv);
  if (a.a <= 1e-6) { gl_FragColor = b; return; }
  float w = clamp(texture2D(tW, vUv).r, 0.0, 1.0);
  vec3 ca = a.rgb / a.a;
  if (b.a > 1e-6) { vec3 cb = b.rgb / b.a; gl_FragColor = vec4(mix(cb, ca, w), 1.0); return; }
  float al = w * uFullAt; gl_FragColor = vec4(ca * al, al);
}`;
const FS_MAXU = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tL;
void main(){ gl_FragColor = vec4(texture2D(tL, vUv).a, 0.0, 0.0, 1.0); }`;
// биты «слой годится» и «слой вообще видит» для подсчёта по островам (до 16 слоёв: 8 в r/g, 8 в b/a), сложение
const FS_ELIG = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tL; uniform sampler2D tMax;
uniform float uBit; uniform float uHi; uniform float uMin; uniform float uDelta; uniform vec2 uOff;
void main(){
  vec2 uv = vUv + uOff; float u = texture2D(tL, uv).a, m = texture2D(tMax, uv).r;
  float usable = u > uMin ? uBit : 0.0, elig = (u > uMin && u >= m - uDelta) ? uBit : 0.0;
  gl_FragColor = uHi > 0.5 ? vec4(0.0, 0.0, elig, usable) : vec4(elig, usable, 0.0, 0.0);
}`;
// владелец точки: r = (индекс слоя + 1) / 255, g = пригодность владельца. Слои пишутся снизу вверх, верхний перезаписывает.
// uIslMode = 1: остров целиком у слоя из таблицы островов (только там, где этот слой вообще видит точку)
const FS_OWNER = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tL; uniform sampler2D tMax; uniform sampler2D tId; uniform sampler2D tIsl;
uniform float uIdx; uniform float uMin; uniform float uDelta; uniform float uIslMode; uniform vec2 uIslSize;
${GLSL_ID}
void main(){
  float u = texture2D(tL, vUv).a;
  if (u <= uMin) { discard; }
  if (uIslMode < 0.5) {
    if (u < texture2D(tMax, vUv).r - uDelta) { discard; }
  } else {
    float id = idAt(tId, vUv); if (id < 0.5) { discard; }
    float k = id - 1.0; vec2 p = vec2(mod(k, uIslSize.x), floor(k / uIslSize.x));
    float own = floor(texture2D(tIsl, (p + 0.5) / uIslSize).r * 255.0 + 0.5);
    if (abs(own - (uIdx + 1.0)) > 0.5) { discard; }
  }
  gl_FragColor = vec4((uIdx + 1.0) / 255.0, u, 0.0, 1.0);
}`;
const FS_PREM = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tL; uniform float uMin;
void main(){ vec4 l = texture2D(tL, vUv); gl_FragColor = l.a > uMin ? vec4(l.rgb * l.a, l.a) : vec4(0.0); }`;
const FS_IND = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tOwn; uniform float uIdx;
void main(){ float o = floor(texture2D(tOwn, vUv).r * 255.0 + 0.5); float v = abs(o - (uIdx + 1.0)) < 0.5 ? 1.0 : 0.0; gl_FragColor = vec4(v, v, 0.0, 1.0); }`;
// размытие внутри острова (соседние острова атласа — чужие места модели, их цвет не берём), раздельное по осям, с нормировкой.
// uDual = 0: все 4 канала широким ядром; uDual = 1: r — широким ядром, g — узким (шов рисунка)
const FS_IBLUR = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tSrc; uniform sampler2D tId; uniform vec2 uDir;
uniform float uR; uniform float uStride; uniform float uRn; uniform float uDual;
${GLSL_ID}
void main(){
  float idc = idAt(tId, vUv);
  if (idc < 0.5) { gl_FragColor = vec4(0.0); return; }
  vec4 acc = vec4(0.0); float sw = 0.0; float sig = max(uR * 0.5, 0.5);
  for (int k = -12; k <= 12; k++) {
    float d = float(k) * uStride; if (abs(d) > uR + 0.5) { continue; }
    vec2 uv = vUv + uDir * d; if (abs(idAt(tId, uv) - idc) > 0.5) { continue; }
    float w = exp(-0.5 * d * d / (sig * sig)); acc += texture2D(tSrc, uv) * w; sw += w;
  }
  if (uDual < 0.5) { gl_FragColor = sw > 0.0 ? acc / sw : vec4(0.0); return; }
  float an = 0.0, wn = 0.0, sn = max(uRn * 0.6, 0.3);
  for (int k = -4; k <= 4; k++) {
    float d = float(k); if (abs(d) > uRn + 0.01) { continue; }
    vec2 uv = vUv + uDir * d; if (abs(idAt(tId, uv) - idc) > 0.5) { continue; }
    float w = exp(-0.5 * d * d / (sn * sn)); an += texture2D(tSrc, uv).g * w; wn += w;
  }
  gl_FragColor = vec4(sw > 0.0 ? acc.r / sw : 0.0, wn > 0.0 ? an / wn : texture2D(tSrc, vUv).g, 0.0, 1.0);
}`;
// накопление: uWhich = 0 тон (широкое ядро владения × низкие частоты слоя), 1 рисунок (узкое ядро × высокие частоты)
const FS_SACC = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tL; uniform sampler2D tLow; uniform sampler2D tInd; uniform float uMin; uniform float uWhich;
void main(){
  vec4 l = texture2D(tL, vUv); if (l.a <= uMin) { discard; }
  vec4 lo = texture2D(tLow, vUv); if (lo.a <= 1e-6) { discard; }
  vec3 low = lo.rgb / lo.a; vec2 b = texture2D(tInd, vUv).rg;
  float w = uWhich < 0.5 ? b.r : b.g; if (w <= 1e-5) { discard; }
  gl_FragColor = uWhich < 0.5 ? vec4(low * w, w) : vec4((l.rgb - low) * w, w);
}`;
// итог стопки в буфер накопления: (цвет, 1) там, где есть владелец; uView = 1 — раскраска по владельцам («кто где»)
const FS_SFINAL = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tT; uniform sampler2D tD; uniform sampler2D tOwn; uniform float uMode; uniform float uView; uniform vec3 uPal[16];
void main(){
  vec4 o = texture2D(tOwn, vUv); float k = floor(o.r * 255.0 + 0.5);
  if (k < 0.5) { gl_FragColor = vec4(0.0); return; }
  vec4 t = texture2D(tT, vUv), d = texture2D(tD, vUv);
  vec3 col = (t.a > 1e-6 ? t.rgb / t.a : vec3(0.0)) + (d.a > 1e-6 ? d.rgb / d.a : vec3(0.0));
  col = max(col, vec3(0.0));
  if (uView > 0.5) {
    int idx = int(k) - 1; vec3 p = vec3(0.6);
    for (int i = 0; i < 16; i++) { if (i == idx) p = uPal[i]; }
    float lum = dot(col, vec3(0.2126, 0.7152, 0.0722));
    col = p * (0.45 + 0.75 * sqrt(clamp(lum, 0.0, 1.0)));
  }
  float a = uMode > 0.5 ? o.g : 1.0;
  gl_FragColor = vec4(col * a, a);
}`;
// уменьшенная карта владельцев для счёта долей (r = индекс владельца + 1)
const FS_OWNSMALL = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tOwn; uniform sampler2D tCov;
void main(){ float k = floor(texture2D(tOwn, vUv).r * 255.0 + 0.5); float c = texture2D(tCov, vUv).r; gl_FragColor = vec4(k / 255.0, c, 0.0, 1.0); }`;

// маска «что дорисовать» для генерации с учётом закрашенного: кадр слоя, белое = здесь ещё нет хорошего цвета
// (никакой другой слой не видит точку) или этот ракурс видит точку заметно лучше (uDelta). Детали из L.skip — чёрные.
const VS_CAMPOS = /* glsl */`
varying vec3 vPos; varying vec3 vNrm; varying vec2 vUv;
void main(){ vUv = uv; vec4 wp = modelMatrix * vec4(position, 1.0); vPos = wp.xyz; vNrm = normalize(mat3(modelMatrix) * normal); gl_Position = projectionMatrix * viewMatrix * wp; }`;
const FS_GENMASK = /* glsl */`
precision highp float;
varying vec3 vPos; varying vec3 vNrm; varying vec2 vUv;
uniform sampler2D tQ; uniform vec3 uCamPos; uniform vec3 uCamZ; uniform float uOrtho; uniform float uCosLimit; uniform float uCosCore; uniform float uDelta; uniform float uNew;
float sstep(float e0, float e1, float x){ float t = clamp((x - e0) / max(e1 - e0, 1e-9), 0.0, 1.0); return t * t * (3.0 - 2.0 * t); }
void main(){
  vec3 n = normalize(vNrm); vec3 vd = uOrtho > 0.5 ? uCamZ : normalize(uCamPos - vPos);
  float c = dot(n, vd); if (c < 0.0) { n = -n; c = -c; }
  float own = sstep(uCosLimit, uCosCore, c), q = texture2D(tQ, vUv).r;
  float m = own > 0.02 && (q < uNew || own > q + uDelta) ? 1.0 : 0.0;
  gl_FragColor = vec4(m, own, q, 1.0);
}`;
const FS_BLACK = /* glsl */`void main(){ gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0); }`;
// упаковка данных «Авто-стыка» в 8 бит: uKind 0 — слой (rgb в гамме ≈ sqrt, a = пригодность u),
// uKind 1 — стопка под слоем (rgb итога, a = пригодность владельца, 0 — владельца нет)
const FS_SEAMPACK = /* glsl */`
precision highp float;
varying vec2 vUv; uniform sampler2D tA; uniform sampler2D tB; uniform float uKind;
void main(){
  vec4 c = texture2D(tA, vUv);
  if (uKind < 0.5) { gl_FragColor = vec4(sqrt(clamp(c.rgb, 0.0, 1.0)), clamp(c.a, 0.0, 1.0)); return; }
  float g = texture2D(tB, vUv).g;
  gl_FragColor = vec4(sqrt(clamp(c.rgb, 0.0, 1.0)), c.a > 0.5 ? max(g, 2.0 / 255.0) : 0.0);
}`;
const VS_CAMBLACK = /* glsl */`void main(){ vec4 wp = modelMatrix * vec4(position, 1.0); gl_Position = projectionMatrix * viewMatrix * wp; }`;

function rtOpts(type, filter = THREE.NearestFilter) {
  return { type, format: THREE.RGBAFormat, minFilter: filter, magFilter: filter, depthBuffer: false, generateMipmaps: false };
}

const V2_KEYS = ['layT1', 'layW', 'layWb', 'hRT', 'dRT', 'belowRT'];

export class Baker {
  constructor(renderer, modelScene, meshes) {
    this.r = renderer;
    this.scene = modelScene;
    this.meshes = meshes;
    this.noPaint = new Set();                                // части, которые запекание не красит (обход выбранных частей)
    this._cur = null;
    this.res = 2048;
    this.zres = 2048;
    this.fallback = new THREE.Vector3(0.55, 0.38, 0.32);   // линейный цвет там, куда не дотянулась ни одна камера
    this.fullAt = 0.03;
    this.coreT = 0.35;                                      // технический вес, с которого слой в режиме «первый главный» закрывает нижние на 100%
    this.bleedIters = 8;
    this.base = null;                                       // THREE.Texture подложки (необязательно)
    this.paint = null;                                      // THREE.Texture ручной докраски (UV-канвас с альфой), поверх всего
    this.quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial());
    this.quadScene = new THREE.Scene();
    this.quadScene.add(this.quad);
    this.dummyCam = new THREE.Camera();
    this.cylU = {
      uCyl: { value: 0 }, uCylO: { value: new THREE.Vector3() }, uCylA: { value: new THREE.Vector3(0, 1, 0) },
      uCylT1: { value: new THREE.Vector3(1, 0, 0) }, uCylT2: { value: new THREE.Vector3(0, 0, 1) },
      uCylW: { value: Math.PI }, uCylH0: { value: -0.5 }, uCylH: { value: 1 }, uCylR: { value: 0.2 },
      uCylFlip: { value: 0 }, uCylFar: { value: 10 },
    };
    const uniforms = {
      uView: { value: new THREE.Matrix4() }, uProj: { value: new THREE.Matrix4() },
      uCamPos: { value: new THREE.Vector3() }, uCamZ: { value: new THREE.Vector3() },
      uOrtho: { value: 0 }, uScale: { value: 1 }, uTanHalf: { value: 0.5 },
      uDepth: { value: null }, uZres: { value: 2048 }, uImage: { value: null }, uMask: { value: null }, uHasMask: { value: 0 }, uAlphaCut: { value: 0 },
      uGain: { value: 1 }, uCosLimit: { value: 0.17 }, uCosCore: { value: 0.82 }, uEdgeFade: { value: 0.04 },
      uClip: { value: new THREE.Vector4() }, uUseClip: { value: 0 }, uUseZone: { value: 0 }, uZonePoint: { value: new THREE.Vector3() }, uZoneIn: { value: 0.1 }, uZoneOut: { value: 0.2 }, uZoneCyl: { value: 1 },
      uMode: { value: 0 }, uV2: { value: 0 }, uOut: { value: 0 }, uRelax: { value: 1 }, uOccM: { value: 0 }, uOccGap: { value: 0.01 }, uSharp: { value: 1 }, uCand: { value: null }, uUseCand: { value: 0 }, uColorGain: { value: new THREE.Vector3(1, 1, 1) }, uAlign: { value: new THREE.Vector4(0, 0, 0, 1) },
    };
    Object.assign(uniforms, this.cylU);
    this.uvLayerMat = new THREE.ShaderMaterial({
      vertexShader: VS_UV, fragmentShader: FS_LAYER, side: THREE.DoubleSide, depthTest: false, depthWrite: false,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor,
      blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor, transparent: true, uniforms,
    });
    // тот же шейдер без смешивания: слой «первого главного» пишется в свой буфер как есть
    this.uvLayerMat2 = new THREE.ShaderMaterial({
      vertexShader: VS_UV, fragmentShader: FS_LAYER, side: THREE.DoubleSide, depthTest: false, depthWrite: false,
      blending: THREE.NoBlending, uniforms,
    });
    this.depthMat = new THREE.ShaderMaterial({ vertexShader: VS_DEPTH, fragmentShader: FS_DEPTH, side: THREE.DoubleSide, uniforms: { uClip: { value: new THREE.Vector4() }, uUseClip: { value: 0 } } });
    this.cylDepthMat = new THREE.ShaderMaterial({ vertexShader: VS_CYL, fragmentShader: FS_DEPTH, side: THREE.DoubleSide, depthTest: true, depthWrite: true,
      uniforms: Object.assign({ uClip: this.depthMat.uniforms.uClip, uUseClip: this.depthMat.uniforms.uUseClip }, this.cylU) });
    this.covMat = new THREE.ShaderMaterial({ vertexShader: VS_UV, fragmentShader: FS_WHITE, side: THREE.DoubleSide, depthTest: false, depthWrite: false });
    this.composeMat = new THREE.ShaderMaterial({ vertexShader: VS_QUAD, fragmentShader: FS_COMPOSE, depthTest: false, depthWrite: false,
      uniforms: { tAccum: { value: null }, tCov: { value: null }, tBase: { value: null }, tPaint: { value: null }, uHasBase: { value: 0 }, uFullAt: { value: 0.03 },
                  uFallback: { value: this.fallback }, uMode: { value: 0 }, uHasPaint: { value: 0 }, uHoles: { value: 0 }, uOwnView: { value: 0 } } });
    this.bleedMat = new THREE.ShaderMaterial({ vertexShader: VS_QUAD, fragmentShader: FS_BLEED, depthTest: false, depthWrite: false,
      uniforms: { tSrc: { value: null }, uTexel: { value: new THREE.Vector2() } } });
    this.copyMat = new THREE.ShaderMaterial({ vertexShader: VS_QUAD, fragmentShader: FS_COPY, depthTest: false, depthWrite: false,
      uniforms: { tSrc: { value: null } } });
    const q = (frag, u) => new THREE.ShaderMaterial({ vertexShader: VS_QUAD, fragmentShader: frag, depthTest: false, depthWrite: false, uniforms: u });
    this.vDilMat = q(FS_VDIL, { tT1: { value: null }, tT2: { value: null }, uTexel: { value: new THREE.Vector2() } });
    this.vEroMat = q(FS_VERO, { tT1: { value: null }, tT2: { value: null }, tD: { value: null }, tCov: { value: null }, uTexel: { value: new THREE.Vector2() } });
    this.fillMat = q(FS_FILL, { tT1: { value: null }, tT2: { value: null }, tH: { value: null }, uSel: { value: 0 }, uTexel: { value: new THREE.Vector2() } });
    this.belowMat = q(FS_BELOW, { tT1: { value: null }, tT2: { value: null } });
    this.layerCompMat = new THREE.ShaderMaterial({ vertexShader: VS_QUAD, fragmentShader: FS_LAYERCOMP, depthTest: false, depthWrite: false,
      transparent: true, blending: THREE.CustomBlending, blendEquation: THREE.AddEquation,
      blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
      uniforms: { tT1: { value: null }, tT2: { value: null }, tBelow: { value: null }, uCore: { value: 0.35 } } });
    this.cams = { persp: new THREE.PerspectiveCamera(40, 1, 0.01, 30), ortho: new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 30) };
    // ---- стопка
    const add1 = { transparent: true, blending: THREE.CustomBlending, blendEquation: THREE.AddEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor };
    const qs = (frag, u, extra = {}) => new THREE.ShaderMaterial(Object.assign({ vertexShader: VS_QUAD, fragmentShader: frag, depthTest: false, depthWrite: false, uniforms: u }, extra));
    this.sMat = {
      store: qs(FS_STORE, { tT1: { value: null }, tT2: { value: null }, uGate: { value: 0.5 } }),
      wstore: qs(FS_WSTORE, { tT2: { value: null } }),
      wown: qs(FS_WOWN, { tOwn: { value: null }, tW: { value: null }, uIdx: { value: 0 } }),
      copya: qs(`precision highp float; varying vec2 vUv; uniform sampler2D tSrc; void main(){ gl_FragColor = texture2D(tSrc, vUv); }`, { tSrc: { value: null } }),
      softmix: qs(FS_SOFTMIX, { tA: { value: null }, tB: { value: null }, tW: { value: null }, uFullAt: { value: 0.03 } }),
      max: qs(FS_MAXU, { tL: { value: null } }, { transparent: true, blending: THREE.CustomBlending, blendEquation: THREE.MaxEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendEquationAlpha: THREE.MaxEquation, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor }),
      elig: qs(FS_ELIG, { tL: { value: null }, tMax: { value: null }, uBit: { value: 0 }, uHi: { value: 0 }, uMin: { value: 0.02 }, uDelta: { value: 0.35 }, uOff: { value: new THREE.Vector2() } }, add1),
      owner: qs(FS_OWNER, { tL: { value: null }, tMax: { value: null }, tId: { value: null }, tIsl: { value: null }, uIdx: { value: 0 }, uMin: { value: 0.02 }, uDelta: { value: 0.35 }, uIslMode: { value: 0 }, uIslSize: { value: new THREE.Vector2(1, 1) } }),
      prem: qs(FS_PREM, { tL: { value: null }, uMin: { value: 0.02 } }),
      ind: qs(FS_IND, { tOwn: { value: null }, uIdx: { value: 0 } }),
      blur: qs(FS_IBLUR, { tSrc: { value: null }, tId: { value: null }, uDir: { value: new THREE.Vector2() }, uR: { value: 24 }, uStride: { value: 2 }, uRn: { value: 2 }, uDual: { value: 0 } }),
      acc: qs(FS_SACC, { tL: { value: null }, tLow: { value: null }, tInd: { value: null }, uMin: { value: 0.02 }, uWhich: { value: 0 } }, add1),
      final: qs(FS_SFINAL, { tT: { value: null }, tD: { value: null }, tOwn: { value: null }, uMode: { value: 0 }, uView: { value: 0 }, uPal: { value: Array.from({ length: 16 }, () => new THREE.Vector3(0.6, 0.6, 0.6)) } }),
      small: qs(FS_OWNSMALL, { tOwn: { value: null }, tCov: { value: null } }),
    };
    this.islMat = new THREE.ShaderMaterial({ vertexShader: VS_ISL, fragmentShader: FS_ISL, side: THREE.DoubleSide, depthTest: false, depthWrite: false, blending: THREE.NoBlending });
    this.stk = [];
    this.allocate();
  }

  allocate() {
    for (const k of ['depthRT', 'accumRT', 'rtA', 'rtB', 'covRT', 'displayRT', ...V2_KEYS]) if (this[k]) { this[k].dispose(); if (V2_KEYS.includes(k)) this[k] = null; }
    this._disposeStack();
    this.v2Ready = false;
    const N = this.res, Z = this.zres;
    this.depthRT = new THREE.WebGLRenderTarget(Z, Z, { ...rtOpts(THREE.FloatType), depthBuffer: true });
    this.accumRT = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.HalfFloatType));
    this.rtA = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.HalfFloatType));
    this.rtB = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.HalfFloatType));
    this.covRT = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.UnsignedByteType));
    this.displayRT = new THREE.WebGLRenderTarget(N, N, { type: THREE.UnsignedByteType, format: THREE.RGBAFormat, depthBuffer: false,
      generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter });
    this.displayRT.texture.colorSpace = THREE.SRGBColorSpace;       // линейный цвет на записи кодируется в sRGB железом
    this.displayRT.texture.anisotropy = this.r.capabilities.getMaxAnisotropy();
    this.covDone = false;
  }

  _ensureV2() {       // буферы режима «первый главный» выделяются при первом использовании
    if (this.v2Ready) return;
    const N = this.res;
    this.layT1 = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.HalfFloatType));      // rgb = цвет слоя, a = технический вес
    this.layW = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.HalfFloatType));       // r = намеренная непрозрачность (зона, маска, ползунок)
    this.layWb = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.HalfFloatType));
    this.hRT = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.UnsignedByteType));     // кандидаты в дыры
    this.dRT = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.UnsignedByteType));
    this.belowRT = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.UnsignedByteType)); // где у нижних слоёв есть пригодный цвет
    this.v2Ready = true;
  }

  setSize(res, zres) {
    if (res === this.res && zres === this.zres) return;
    this.res = res; this.zres = zres; this.allocate();
  }

  // ---------------------------------------------------------------- стопка: буферы
  _disposeStack() {
    for (const rt of this.stk || []) rt.dispose();
    for (const rt of this.stkW || []) rt.dispose();
    this.stk = []; this.stkW = [];
    for (const k of ['maxRT', 'ownRT', 'sbA', 'sbB', 'siA', 'siB', 'accT', 'accD', 'idRT', 'eligRT', 'ownSmallRT', 'accSoft', 'wOwnRT']) if (this[k]) { this[k].dispose(); this[k] = null; }
    this.idKey = ''; this.idCPU = null; this.stackReady = false;
  }
  _ensureStack(n) {
    const N = this.res, hf = () => new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.HalfFloatType));
    while (this.stk.length < n) this.stk.push(hf());
    if (!this.stkW) this.stkW = [];
    while (this.stkW.length < n) this.stkW.push(new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.UnsignedByteType)));
    if (this.stackReady) return;
    this.accSoft = hf(); this.wOwnRT = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.UnsignedByteType));
    this.maxRT = hf(); this.ownRT = hf(); this.sbA = hf(); this.sbB = hf(); this.siA = hf(); this.siB = hf(); this.accT = hf(); this.accD = hf();
    this.idRT = new THREE.WebGLRenderTarget(N, N, rtOpts(THREE.UnsignedByteType));
    const E = Math.max(256, N >> 1);
    this.eligRT = new THREE.WebGLRenderTarget(E, E, rtOpts(THREE.UnsignedByteType));
    this.ownSmallRT = new THREE.WebGLRenderTarget(256, 256, rtOpts(THREE.UnsignedByteType));
    this.stackReady = true;
  }

  // острова UV: связные куски сетки с общими вершинами (вершины, совпадающие по позиции и UV, считаются общими).
  // Номер острова — атрибут aIsl (1..n), считается один раз на модель.
  _ensureIslandAttr() {
    if (this.islCount && this.meshes.every((m) => m.geometry.getAttribute('aIsl'))) return;
    let next = 1;
    for (const m of this.meshes) {
      const g = m.geometry, pos = g.getAttribute('position'), uv = g.getAttribute('uv');
      const nv = pos.count, parent = new Int32Array(nv);
      for (let i = 0; i < nv; i++) parent[i] = i;
      const find = (x) => { while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; } return x; };
      const join = (a, b) => { a = find(a); b = find(b); if (a !== b) parent[b] = a; };
      const key = new Map();
      for (let i = 0; i < nv; i++) {
        const k = uv ? `${Math.round(pos.getX(i) * 1e5)},${Math.round(pos.getY(i) * 1e5)},${Math.round(pos.getZ(i) * 1e5)},${Math.round(uv.getX(i) * 1e5)},${Math.round(uv.getY(i) * 1e5)}` : String(i);
        const j = key.get(k); if (j === undefined) key.set(k, i); else join(j, i);
      }
      const idx = g.index ? g.index.array : null, nt = idx ? idx.length / 3 : nv / 3;
      for (let t = 0; t < nt; t++) {
        const a = idx ? idx[t * 3] : t * 3, b = idx ? idx[t * 3 + 1] : t * 3 + 1, c = idx ? idx[t * 3 + 2] : t * 3 + 2;
        join(a, b); join(a, c);
      }
      const num = new Map(), arr = new Float32Array(nv);
      for (let i = 0; i < nv; i++) { const r = find(i); let v = num.get(r); if (v === undefined) { v = next++; num.set(r, v); } arr[i] = v; }
      g.setAttribute('aIsl', new THREE.BufferAttribute(arr, 1));
    }
    this.islCount = next - 1;
  }
  // карта номеров островов в атласе (idRT) и её копия на процессоре в разрешении карты годности (для счёта по островам)
  _ensureIdMap() {
    this._ensureIslandAttr();
    const key = `${this.res}|${this.islCount}|${this.meshes.map((m) => (this.noPaint.has(m) ? 0 : 1)).join('')}`;
    if (this.idKey === key) return;
    const r = this.r;
    this._clear(this.idRT);
    this._withBakeVis(() => this._withOverride(this.islMat, () => r.render(this.scene, this.dummyCam)));
    const N = this.res, E = this.eligRT.width, f = N / E, full = new Uint8Array(N * N * 4);
    r.readRenderTargetPixels(this.idRT, 0, 0, N, N, full);
    const ids = new Int32Array(E * E);
    for (let y = 0; y < E; y++) for (let x = 0; x < E; x++) {
      const sx = Math.min(N - 1, Math.floor((x + 0.75) * f)), sy = Math.min(N - 1, Math.floor((y + 0.75) * f)), o = (sy * N + sx) * 4;
      ids[y * E + x] = full[o] + full[o + 1] * 256 + full[o + 2] * 65536;
    }
    this.idCPU = ids; this.idKey = key;
  }

  // острова целиком: для каждого острова — самый верхний слой, который видит его почти весь (usable ≥ thU)
  // и годится как владелец на большей части (elig ≥ thE). Возвращает текстуру «остров → слой + 1» или null.
  _islandOwners(order, opts) {
    const r = this.r, E = this.eligRT.width, K = Math.min(order.length, 16), M = this.sMat.elig.uniforms;
    this._clear(this.eligRT);
    M.tMax.value = this.maxRT.texture; M.uMin.value = opts.uMin; M.uDelta.value = opts.delta; M.uOff.value.set(0.25 / E, 0.25 / E);
    for (let k = 0; k < K; k++) {
      M.tL.value = this.stk[order[k]].texture; M.uBit.value = (1 << (k % 8)) / 255; M.uHi.value = k >= 8 ? 1 : 0;
      this._quad(this.sMat.elig, this.eligRT);
    }
    const px = new Uint8Array(E * E * 4); r.readRenderTargetPixels(this.eligRT, 0, 0, E, E, px);
    const n = this.islCount, ids = this.idCPU, tot = new Int32Array(n + 1), cE = new Int32Array((n + 1) * K), cU = new Int32Array((n + 1) * K);
    for (let p = 0; p < E * E; p++) {
      const id = ids[p]; if (!id || id > n) continue; tot[id]++;
      const o = p * 4, el = px[o] | (px[o + 2] << 8), us = px[o + 1] | (px[o + 3] << 8);
      if (!us) continue;
      for (let k = 0; k < K; k++) { const b = 1 << ((k % 8) + (k >= 8 ? 8 : 0)); if (us & b) cU[id * K + k]++; if (el & b) cE[id * K + k]++; }
    }
    const W = 1024, H = Math.max(1, Math.ceil(n / W)), data = new Uint8Array(W * H * 4);
    let whole = 0;
    for (let id = 1; id <= n; id++) {
      const t = tot[id]; if (t < 4) continue;
      for (let k = 0; k < K; k++) {
        if (cU[id * K + k] >= opts.thU * t && cE[id * K + k] >= opts.thE * t) { data[(id - 1) * 4] = order[k] + 1; whole++; break; }
      }
    }
    if (!this.islTex || this.islTex.image.width !== W || this.islTex.image.height !== H) {
      if (this.islTex) this.islTex.dispose();
      this.islTex = new THREE.DataTexture(data, W, H, THREE.RGBAFormat, THREE.UnsignedByteType);
      this.islTex.minFilter = this.islTex.magFilter = THREE.NearestFilter;
    } else this.islTex.image.data.set(data);
    this.islTex.needsUpdate = true;
    this.islStats = { islands: n, whole };
    return this.islTex;
  }

  // проекция одного слоя «как в первом главном»: строгая проекция, повторная проверка кандидатов в дыры, заливка
  // микродыр цветом этого же слоя. Итог — в T1 (цвет, технический вес × альфа), T2 (намеренная непрозрачность).
  _projectClean(L, mode) {
    const r = this.r, U = this.uvLayerMat.uniforms, texel = new THREE.Vector2(1 / this.res, 1 / this.res);
    let T1 = this.layT1, T1b = this.rtA, T2 = this.layW, T2b = this.layWb;
    const project = () => {
      const hv = this._vh(this._cur, true);
      U.uOut.value = 0; r.setRenderTarget(T1); this._withOverride(this.uvLayerMat2, () => r.render(this.scene, this.dummyCam), hv);
      U.uOut.value = 1; r.setRenderTarget(T2); this._withOverride(this.uvLayerMat2, () => r.render(this.scene, this.dummyCam), hv);
    };
    this._setupLayer(L, mode, true);
    this._clear(T1); this._clear(T2);
    project();
    this._holes(T1, T2);
    U.uRelax.value = 4; U.uUseCand.value = 1; U.uCand.value = this.hRT.texture;
    project();
    U.uRelax.value = 1; U.uUseCand.value = 0; U.uCand.value = null;
    this._holes(T1, T2);
    const F = this.fillMat.uniforms;
    F.tT1.value = T1.texture; F.tT2.value = T2.texture; F.tH.value = this.hRT.texture; F.uTexel.value.copy(texel);
    F.uSel.value = 0; this._quad(this.fillMat, T1b);
    F.uSel.value = 1; this._quad(this.fillMat, T2b);
    U.uOut.value = 0;
    return { T1: T1b, T2: T2b };
  }

  // ---------------------------------------------------------------- стопка: сведение
  // layers — сверху вниз (как в списке). opts: { islands, tone, seam, ownerView, palette:[[r,g,b]...], uOwn, thU }
  // Правило (docs/superpowers/specs/2026-11-15-projection-studio-layer-model.md, П3–П4): точку красит самый верхний слой,
  // который её видит (пригодность ≥ uOwn: передняя грань, угол заметно меньше предела, не у края кадра, не стёрт).
  // Где так не видит никто, точку берёт лучший ракурс из видящих хоть как-то (u > uMin). Прядь целиком — верхний слой,
  // который видит ≥ thU её текселей. opts.delta (старый «главенство») — только для сценариев: задан — прежнее правило.
  // Мягкие края (спад зоны, мягкая маска, непрозрачность слоя < 1): правило «верхний видящий красит» резало их по порогу
  // 0.5 — край зоны выходил резким и посередине между кольцами. Теперь стопка сводится дважды: B — слои красят только там,
  // где их вес почти полный (что лежит под краем), A — везде, где вес есть; итог — B, поверх него A с весом владельца.
  _bakeStack(layers, mode, opts) {
    const soft = opts.soft && mode === 0 && !opts.ownerView && layers.some((L) => L.image && (L.zone || L.mask || (L.opacity ?? 1) < 0.999));
    if (!soft) return this._bakeStackPass(layers, mode, opts, 0.5);
    const S = this.sMat;
    try {
      this._bakeStackPass(layers, mode, opts, 0.98);
      S.copya.uniforms.tSrc.value = this.accumRT.texture; this._quad(S.copya, this.accSoft);
      this._bakeStackPass(layers, mode, opts, 0.02, true);
      const M = S.softmix.uniforms;
      M.tA.value = this.accumRT.texture; M.tB.value = this.accSoft.texture; M.tW.value = this.wOwnRT.texture; M.uFullAt.value = this.fullAt;
      this._quad(S.softmix, this.accT);
      S.copya.uniforms.tSrc.value = this.accT.texture; this._quad(S.copya, this.accumRT);
    } finally { S.store.uniforms.uGate.value = 0.5; }
  }
  _bakeStackPass(layers, mode, opts, gate, wantW = false) {
    const r = this.r, S = this.sMat;
    this._ensureV2(); this._ensureStack(layers.length);
    S.store.uniforms.uGate.value = gate;
    const uMin = 0.02, legacy = typeof opts.delta === 'number', delta = legacy ? opts.delta : 1, uOwn = legacy ? uMin : (opts.uOwn ?? 0.12);
    const order = [];
    for (let i = 0; i < layers.length; i++) {
      const L = layers[i]; if (!L.image) continue;
      const { T1, T2 } = this._projectClean(L, mode);
      S.store.uniforms.tT1.value = T1.texture; S.store.uniforms.tT2.value = T2.texture;
      this._quad(S.store, this.stk[i]);
      if (wantW) { S.wstore.uniforms.tT2.value = T2.texture; this._quad(S.wstore, this.stkW[i]); }
      order.push(i);
    }
    this.lastStats = { stack: true, order: order.slice(), owned: [], holes: 0, islands: null };
    this._clear(this.accumRT);
    if (!order.length) return;
    // лучшая пригодность в точке
    this._clear(this.maxRT);
    for (const i of order) { S.max.uniforms.tL.value = this.stk[i].texture; this._quad(S.max, this.maxRT); }
    // владельцы по точкам: снизу вверх, верхний перезаписывает
    this._ensureIdMap();
    const O = S.owner.uniforms;
    this._clear(this.ownRT);
    O.tMax.value = this.maxRT.texture; O.uIslMode.value = 0; O.tId.value = this.idRT.texture;
    const ownPass = (mn, dl) => { O.uMin.value = mn; O.uDelta.value = dl; for (let k = order.length - 1; k >= 0; k--) { O.tL.value = this.stk[order[k]].texture; O.uIdx.value = order[k]; this._quad(S.owner, this.ownRT); } };
    if (!legacy) ownPass(uMin, 0);      // запасной: лучший ракурс там, где никто не видит уверенно
    ownPass(uOwn, delta);               // основной: снизу вверх, верхний видящий перезаписывает
    // пряди целиком
    if (opts.islands && order.length > 1 && this.islCount) {
      const tex = this._islandOwners(order, legacy ? { uMin, delta, thU: opts.thU ?? 0.97, thE: opts.thE ?? 0.6 } : { uMin: uOwn, delta: 1, thU: opts.thU ?? 0.9, thE: 0 });
      O.uMin.value = uMin;
      O.uIslMode.value = 1; O.tIsl.value = tex; O.uIslSize.value.set(tex.image.width, tex.image.height);
      for (const i of order) { O.tL.value = this.stk[i].texture; O.uIdx.value = i; this._quad(S.owner, this.ownRT); }
      O.uIslMode.value = 0;
      this.lastStats.islands = this.islStats;
    }
    // тон и рисунок
    const N = this.res, sc = N / 2048;
    const R = Math.max(1, Math.round((opts.tone ?? 24) * sc)), stride = Math.max(1, Math.ceil(R / 12)), Rn = Math.max(0, Math.min(4, (opts.seam ?? 2) * sc));
    const B = S.blur.uniforms, tx = 1 / N;
    B.tId.value = this.idRT.texture; B.uR.value = R; B.uStride.value = stride; B.uRn.value = Rn;
    const blur2 = (a, b, dual) => {
      B.uDual.value = dual ? 1 : 0;
      B.tSrc.value = a.texture; B.uDir.value.set(tx, 0); this._quad(S.blur, b);
      B.tSrc.value = b.texture; B.uDir.value.set(0, tx); this._quad(S.blur, a);
    };
    this._clear(this.accT); this._clear(this.accD);
    const A = S.acc.uniforms; A.uMin.value = uMin;
    for (const i of order) {
      S.prem.uniforms.tL.value = this.stk[i].texture; S.prem.uniforms.uMin.value = uMin; this._quad(S.prem, this.sbA);
      blur2(this.sbA, this.sbB, false);
      S.ind.uniforms.tOwn.value = this.ownRT.texture; S.ind.uniforms.uIdx.value = i; this._quad(S.ind, this.siA);
      blur2(this.siA, this.siB, true);
      A.tL.value = this.stk[i].texture; A.tLow.value = this.sbA.texture; A.tInd.value = this.siA.texture;
      A.uWhich.value = 0; this._quad(S.acc, this.accT);
      A.uWhich.value = 1; this._quad(S.acc, this.accD);
    }
    const Fu = S.final.uniforms;
    Fu.tT.value = this.accT.texture; Fu.tD.value = this.accD.texture; Fu.tOwn.value = this.ownRT.texture; Fu.uMode.value = mode; Fu.uView.value = opts.ownerView ? 1 : 0;
    (opts.palette || []).slice(0, 16).forEach((c, k) => { if (c) Fu.uPal.value[k].set(c[0], c[1], c[2]); });
    this._quad(S.final, this.accumRT);
    if (wantW) {      // вес владельца точки — для мягкого сведения (_bakeStack)
      this._clear(this.wOwnRT);
      const W = S.wown.uniforms; W.tOwn.value = this.ownRT.texture;
      for (const i of order) { W.tW.value = this.stkW[i].texture; W.uIdx.value = i; this._quad(S.wown, this.wOwnRT); }
    }
    // доли владения (по уменьшенной карте): для списка слоёв
    if (!this.covDone) this._coverage();
    S.small.uniforms.tOwn.value = this.ownRT.texture; S.small.uniforms.tCov.value = this.covRT.texture; this._quad(S.small, this.ownSmallRT);
    const px = new Uint8Array(256 * 256 * 4); r.readRenderTargetPixels(this.ownSmallRT, 0, 0, 256, 256, px);
    const cnt = new Array(layers.length).fill(0); let cov = 0, holes = 0;
    if (!this.cov256) this.cov256 = new Uint8Array(256 * 256);      // где в атласе есть модель (256²): для доли докраски в списке слоёв
    for (let p = 0; p < 256 * 256; p++) { this.cov256[p] = px[p * 4 + 1] >= 128 ? 1 : 0; if (!this.cov256[p]) continue; cov++; const k = px[p * 4]; if (k > 0 && k <= layers.length) cnt[k - 1]++; else holes++; }
    this.lastStats.owned = cnt.map((c) => (cov ? c / cov : 0)); this.lastStats.holes = cov ? holes / cov : 0;
  }

  // покрытие «лучшая пригодность среди слоёв» в атласе (для маски генерации): быстрая проекция без заливки дыр
  _coverageMax(layers) {
    this._ensureV2(); this._ensureStack(1);
    const S = this.sMat;
    this._clear(this.maxRT);
    for (const L of layers) {
      if (!L.image) continue;
      const { T1, T2 } = this._projectClean(L, 0);
      S.store.uniforms.tT1.value = T1.texture; S.store.uniforms.tT2.value = T2.texture; this._quad(S.store, this.stk[0]);
      S.max.uniforms.tL.value = this.stk[0].texture; this._quad(S.max, this.maxRT);
    }
    return this.maxRT;
  }

  // маска «что дорисовать» в кадре слоя L (N×N, строка 0 = низ): r = 255 там, где другие слои (others) ещё не дали
  // хорошего цвета (пригодность < newTh) или L видит точку лучше на delta. g = пригодность L, b = покрытие другими.
  genMask(L, others, N, opts = {}) {
    const r = this.r, saved = { rt: r.getRenderTarget(), ac: r.autoClear, cc: r.getClearColor(new THREE.Color()).clone(), ca: r.getClearAlpha() };
    const buf = new Uint8Array(N * N * 4);
    try {
      r.autoClear = false;
      const Q = this._withBakeVis(() => this._coverageMax(others));
      if (!this._gmMat) {
        this._gmMat = new THREE.ShaderMaterial({ vertexShader: VS_CAMPOS, fragmentShader: FS_GENMASK, side: THREE.DoubleSide,
          uniforms: { tQ: { value: null }, uCamPos: { value: new THREE.Vector3() }, uCamZ: { value: new THREE.Vector3() }, uOrtho: { value: 1 }, uCosLimit: { value: 0.4 }, uCosCore: { value: 0.99 }, uDelta: { value: 0.3 }, uNew: { value: 0.08 } } });
        // чёрный проход чуть отодвинут: маска по тем же граням проходит тест глубины, а детали из skip перед ними — загораживают
        this._blackMat = new THREE.ShaderMaterial({ vertexShader: VS_CAMBLACK, fragmentShader: FS_BLACK, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 2 });
      }
      const cam = this._layerCamera(L), G = this._gmMat.uniforms;
      G.tQ.value = Q.texture; G.uCamPos.value.copy(cam.position); G.uCamZ.value.set(0, 0, 1).applyQuaternion(cam.quaternion); G.uOrtho.value = L.ortho ? 1 : 0;
      G.uCosLimit.value = Math.cos(THREE.MathUtils.degToRad(L.angleLimit ?? 80)); G.uCosCore.value = Math.cos(THREE.MathUtils.degToRad(L.angleCore ?? 35));
      G.uDelta.value = opts.delta ?? 0.3; G.uNew.value = opts.newTh ?? 0.08;
      const rt = new THREE.WebGLRenderTarget(N, N, { type: THREE.UnsignedByteType, format: THREE.RGBAFormat, depthBuffer: true });
      try {
        r.setRenderTarget(rt); r.setClearColor(0x000000, 0); r.clear(true, true, true);
        const skip = new Set(L.skip || []), skipMeshes = this.meshes.filter((m) => skip.has(m.userData.partKey));
        this._withLayerVis(L, () => {
          // сначала всё чёрным (детали из skip загораживают, но не красятся), потом поверх — маска по деталям, которые слой красит
          this._withOverride(this._blackMat, () => r.render(this.scene, cam), this._vh(L, false));
          this._withOverride(this._gmMat, () => r.render(this.scene, cam), [...this._vh(L, false), ...skipMeshes, ...this.meshes.filter((m) => this.noPaint.has(m))]);
        });
        r.readRenderTargetPixels(rt, 0, 0, N, N, buf);
      } finally { rt.dispose(); }
    } finally { r.setRenderTarget(saved.rt); r.autoClear = saved.ac; r.setClearColor(saved.cc, saved.ca); this.uvLayerMat.uniforms.uV2.value = 0; }
    return buf;
  }

  // данные для «Авто-стыка» (seam.js) в сетке W×W атласа, строка 0 = v 0. L — слой без маски (решение считается заново),
  // below — слои под ним сверху вниз. A: слой сам по себе (rgb, a = пригодность), B: стопка нижних слоёв (rgb, a = пригодность
  // владельца, 0 — никого), ids: номер острова UV (0 — модели нет). opts: настройки стопки (islands, tone, seam).
  seamInputs(L, below, W, opts = {}) {
    const r = this.r, saved = { rt: r.getRenderTarget(), ac: r.autoClear, cc: r.getClearColor(new THREE.Color()).clone(), ca: r.getClearAlpha() };
    const A = new Uint8Array(W * W * 4), B = new Uint8Array(W * W * 4);
    try {
      r.autoClear = false;
      this._withBakeVis(() => {
        if (!this.covDone) this._coverage();
        this._ensureV2(); this._ensureStack(Math.max(1, below.length)); this._ensureIdMap();
        if (!this._packMat) this._packMat = new THREE.ShaderMaterial({ vertexShader: VS_QUAD, fragmentShader: FS_SEAMPACK, depthTest: false, depthWrite: false, uniforms: { tA: { value: null }, tB: { value: null }, uKind: { value: 0 } } });
        if (!this._packRT || this._packRT.width !== W) { if (this._packRT) this._packRT.dispose(); this._packRT = new THREE.WebGLRenderTarget(W, W, rtOpts(THREE.UnsignedByteType)); }
        const P = this._packMat.uniforms;
        this._clear(this.accumRT); this._clear(this.ownRT);
        if (below.length) this._bakeStack(below, 0, { ...opts, ownerView: false });
        P.uKind.value = 1; P.tA.value = this.accumRT.texture; P.tB.value = this.ownRT.texture; this._quad(this._packMat, this._packRT);
        r.readRenderTargetPixels(this._packRT, 0, 0, W, W, B);
        const { T1, T2 } = this._projectClean(L, 0);
        this.sMat.store.uniforms.tT1.value = T1.texture; this.sMat.store.uniforms.tT2.value = T2.texture; this._quad(this.sMat.store, this.stk[0]);
        P.uKind.value = 0; P.tA.value = this.stk[0].texture; this._quad(this._packMat, this._packRT);
        r.readRenderTargetPixels(this._packRT, 0, 0, W, W, A);
      });
    } finally { r.setRenderTarget(saved.rt); r.autoClear = saved.ac; r.setClearColor(saved.cc, saved.ca); this.uvLayerMat.uniforms.uV2.value = 0; }
    const E = this.eligRT.width, ids = new Int32Array(W * W), f = E / W;
    for (let y = 0; y < W; y++) for (let x = 0; x < W; x++) ids[y * W + x] = this.idCPU[Math.min(E - 1, Math.floor((y + 0.5) * f)) * E + Math.min(E - 1, Math.floor((x + 0.5) * f))];
    return { W, A, B, ids };
  }

  // части модели: слой может «не видеть» часть (L.hidden = имена: часть не загораживает и не красится этим слоем), а запекание целиком может обойти части (noPaint)
  // L.skip = имена: часть загораживает (есть в карте глубины), но этим слоем не красится — общий ракурс не перекрашивает
  // детали, у которых есть свой слой, и при этом не пускает их нарисованный цвет на то, что за ними
  _vh(L, uv) {
    const names = L && L.hidden && L.hidden.length ? new Set(L.hidden) : null, out = [];
    const skip = uv && L && L.skip && L.skip.length ? new Set(L.skip) : null;
    for (const m of this.meshes) if ((names && names.has(m.userData.partKey)) || (skip && skip.has(m.userData.partKey)) || (uv && this.noPaint.has(m))) out.push(m);
    return out;
  }
  _withOverride(mat, fn, hide = []) {
    const vis = hide.map((m) => m.visible); hide.forEach((m) => { m.visible = false; });
    const sc = this.scene, old = sc.overrideMaterial, bg = sc.background, env = sc.environment;
    const fc = this.meshes.map((m) => m.frustumCulled);
    this.meshes.forEach((m) => { m.frustumCulled = false; });
    sc.overrideMaterial = mat;
    sc.background = null;          // цвет фона принудительно очищает цель и затирает накопление
    sc.environment = null;
    try { fn(); } finally {
      sc.overrideMaterial = old; sc.background = bg; sc.environment = env;
      this.meshes.forEach((m, i) => { m.frustumCulled = fc[i]; });
      hide.forEach((m, i) => { m.visible = vis[i]; });
    }
  }

  // атлас и выгрузка зависят только от «красить» (noPaint): временное скрытие части в окне не должно стирать её цвет
  _withBakeVis(fn) {
    const was = this.meshes.map((m) => m.visible);
    this.meshes.forEach((m) => { m.visible = !this.noPaint.has(m); });
    try { return fn(); } finally { this.meshes.forEach((m, i) => { m.visible = was[i]; }); }
  }

  // кадр слоя существует независимо от текущего просмотра: видимость берётся из скрытых частей самого слоя (как в withLayerView окна)
  _withLayerVis(L, fn) {
    const hid = L && L.hidden && L.hidden.length ? new Set(L.hidden) : null;
    const was = this.meshes.map((m) => m.visible);
    this.meshes.forEach((m) => { m.visible = !(hid && hid.has(m.userData.partKey)); });
    try { return fn(); } finally { this.meshes.forEach((m, i) => { m.visible = was[i]; }); }
  }

  _quad(mat, target) {
    this.quad.material = mat;
    this.r.setRenderTarget(target);
    this.r.render(this.quadScene, this.quadCam);
  }

  _clear(target) {
    this.r.setRenderTarget(target);
    this.r.setClearColor(0x000000, 0); this.r.clear(true, true, true);
  }

  _coverage() {
    const r = this.r;
    r.setRenderTarget(this.covRT);
    r.setClearColor(0x000000, 0); r.clear(true, true, true);
    this._withOverride(this.covMat, () => r.render(this.scene, this.dummyCam));
    this.covDone = true;
  }

  _layerCamera(L) {
    const cam = L.ortho ? this.cams.ortho : this.cams.persp;
    const m = new THREE.Matrix4().fromArray(L.m);
    m.decompose(cam.position, cam.quaternion, cam.scale);
    if (L.ortho) {
      const h = L.scale / 2;
      cam.left = -h; cam.right = h; cam.top = h; cam.bottom = -h;
    } else {
      cam.fov = L.fov; cam.aspect = 1;
    }
    const dd = Math.max(L.dist || 2, 0.3);
    cam.near = Math.max(0.01, dd * 0.1); cam.far = dd * 3 + 5;       // точность глубины не падает на длинных объективах
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);
    return cam;
  }

  // сечение слоя: срезанная часть не попадает ни в карту глубины (не загораживает), ни в проекцию (не красится)
  _applyClip(L, U = this.uvLayerMat.uniforms) {
    const c = L && L.clip;
    for (const u of [this.depthMat.uniforms, U]) { if (c) { u.uClip.value.set(c.n[0], c.n[1], c.n[2], c.c); u.uUseClip.value = 1; } else u.uUseClip.value = 0; }
  }
  // общая подготовка шейдера слоя: карта глубины и все uniform-ы слоя
  _setCyl(c) {
    const U = this.cylU;
    U.uCyl.value = c ? 1 : 0;
    if (!c) return;
    U.uCylO.value.fromArray(c.o); U.uCylA.value.fromArray(c.a); U.uCylT1.value.fromArray(c.t1); U.uCylT2.value.fromArray(c.t2);
    U.uCylW.value = c.w; U.uCylH0.value = c.h0; U.uCylH.value = c.h; U.uCylR.value = c.r; U.uCylFlip.value = c.flip ? 1 : 0;
    U.uCylFar.value = Math.max(c.r * 8, c.h * 2, 1);
  }
  _setupLayer(L, mode, protect, U = this.uvLayerMat.uniforms, depth = this.depthRT) {
    const r = this.r, cam = this._layerCamera(L);
    const cyl = L.proj === 'cyl' && L.cyl ? L.cyl : null;
    this._setCyl(cyl);
    this._applyClip(L, U);
    r.setRenderTarget(depth);
    r.setClearColor(new THREE.Color(1e9, 1e9, 1e9), 1); r.clear(true, true, true);
    this._withOverride(cyl ? this.cylDepthMat : this.depthMat, () => r.render(this.scene, cyl ? this.dummyCam : cam), this._vh(L, false));
    this._cur = L;
    U.uView.value.copy(cam.matrixWorldInverse); U.uProj.value.copy(cam.projectionMatrix);
    U.uCamPos.value.copy(cam.position);
    U.uCamZ.value.set(0, 0, 1).applyQuaternion(cam.quaternion);
    U.uOrtho.value = L.ortho ? 1 : 0; U.uScale.value = L.scale || 1;
    U.uTanHalf.value = L.ortho ? 0.5 : Math.tan(THREE.MathUtils.degToRad(L.fov) / 2);
    U.uDepth.value = depth.texture; U.uZres.value = depth.width;
    U.uImage.value = L.image; U.uAlphaCut.value = L.paintoverAlpha ? 0.995 : 0; U.uMask.value = L.mask || null; U.uHasMask.value = L.mask ? 1 : 0;
    U.uGain.value = protect ? (L.opacity ?? 1) : (L.opacity ?? 1) * (L.priority ?? 1);
    U.uCosLimit.value = Math.cos(THREE.MathUtils.degToRad(L.angleLimit ?? 80));
    U.uCosCore.value = Math.cos(THREE.MathUtils.degToRad(L.angleCore ?? 35));
    U.uEdgeFade.value = L.edgeFade ?? 0.04;
    if (L.zone) { U.uUseZone.value = 1; U.uZonePoint.value.copy(L.zone.point); U.uZoneIn.value = L.zone.rIn; U.uZoneOut.value = L.zone.rOut; U.uZoneCyl.value = L.zone.cyl === false ? 0 : 1; }
    else U.uUseZone.value = 0;
    U.uMode.value = mode;
    if (L.colorGain) U.uColorGain.value.set(L.colorGain[0], L.colorGain[1], L.colorGain[2]); else U.uColorGain.value.set(1, 1, 1);
    U.uAlign.value.set(L.alignX || 0, L.alignY || 0, THREE.MathUtils.degToRad(L.alignRot || 0), L.alignZoom || 1);
    U.uV2.value = protect ? 1 : 0; U.uRelax.value = 1; U.uUseCand.value = 0; U.uCand.value = null;
    U.uOccM.value = L.occMargin || 0; U.uOccGap.value = L.occGap ?? 0.01; U.uSharp.value = L.sharp || 1;
  }

  // layers: [{m:[16], ortho, scale, fov, image:Texture, mask:Texture|null, opacity, priority, angleLimit, angleCore, zone:{point,rIn,rOut}|null}]
  // mode: 0 результат, 1 вес. opts: { protect, holes }. Возвращает текстуру атласа (sRGB RT).
  bake(layers, mode = 0, opts = {}) {
    const r = this.r, protect = !!opts.protect;
    const saved = { rt: r.getRenderTarget(), ac: r.autoClear, cc: r.getClearColor(new THREE.Color()).clone(), ca: r.getClearAlpha() };
    r.autoClear = false;
    this.lastStats = null;
    try {
      const U = this.uvLayerMat.uniforms;
      this._withBakeVis(() => {
        if (!this.covDone) this._coverage();
        r.setRenderTarget(this.accumRT);
        r.setClearColor(0x000000, 0); r.clear(true, true, true);
        if (opts.blend === 'stack') this._bakeStack(layers, mode, opts.stack || {});
        else if (protect) this._bakeFirstWins(layers, mode);
        else for (const L of layers) {
          if (!L.image) continue;
          this._setupLayer(L, mode, false);
          r.setRenderTarget(this.accumRT);
          this._withOverride(this.uvLayerMat, () => r.render(this.scene, this.dummyCam), this._vh(L, true));
        }
      });
      U.uV2.value = 0;
      // сведение
      const C = this.composeMat.uniforms;
      C.tAccum.value = this.accumRT.texture; C.tCov.value = this.covRT.texture;
      C.tBase.value = this.base; C.uHasBase.value = this.base ? 1 : 0; C.uFullAt.value = this.fullAt; C.uMode.value = mode;
      C.tPaint.value = this.paint; C.uHasPaint.value = this.paint ? 1 : 0; C.uHoles.value = opts.holes ? 1 : 0;
      C.uOwnView.value = opts.blend === 'stack' && opts.stack && opts.stack.ownerView ? 1 : 0;
      this._quad(this.composeMat, this.rtA);
      // растяжка краёв
      this.bleedMat.uniforms.uTexel.value.set(1 / this.res, 1 / this.res);
      let src = this.rtA, dst = this.rtB;
      for (let i = 0; i < this.bleedIters; i++) {
        this.bleedMat.uniforms.tSrc.value = src.texture;
        this._quad(this.bleedMat, dst);
        [src, dst] = [dst, src];
      }
      this.copyMat.uniforms.tSrc.value = src.texture;
      this._quad(this.copyMat, this.displayRT);
    } finally {
      r.setRenderTarget(saved.rt); r.autoClear = saved.ac; r.setClearColor(saved.cc, saved.ca);
    }
    return this.displayRT.texture;
  }

  // кандидаты в дыры слоя: закрытие покрытия минус само покрытие, внутри островов → hRT
  _holes(T1, T2) {
    const texel = new THREE.Vector2(1 / this.res, 1 / this.res);
    const D = this.vDilMat.uniforms, E = this.vEroMat.uniforms;
    D.tT1.value = T1.texture; D.tT2.value = T2.texture; D.uTexel.value.copy(texel);
    this._quad(this.vDilMat, this.dRT);
    E.tT1.value = T1.texture; E.tT2.value = T2.texture; E.tD.value = this.dRT.texture; E.tCov.value = this.covRT.texture; E.uTexel.value.copy(texel);
    this._quad(this.vEroMat, this.hRT);
  }

  // слои снизу вверх (список: верхний главный); каждый: проекция → повторная проверка кандидатов → заливка соседями → alpha-over
  _bakeFirstWins(layers, mode) {
    const r = this.r, U = this.uvLayerMat.uniforms;
    this._ensureV2();
    this._clear(this.belowRT);
    let T1 = this.layT1, T1b = this.rtA, T2 = this.layW, T2b = this.layWb;
    const texel = new THREE.Vector2(1 / this.res, 1 / this.res);
    const project = () => {
      const hv = this._vh(this._cur, true);
      U.uOut.value = 0; r.setRenderTarget(T1); this._withOverride(this.uvLayerMat2, () => r.render(this.scene, this.dummyCam), hv);
      U.uOut.value = 1; r.setRenderTarget(T2); this._withOverride(this.uvLayerMat2, () => r.render(this.scene, this.dummyCam), hv);
    };
    for (let idx = layers.length - 1; idx >= 0; idx--) {
      const L = layers[idx];
      if (!L.image) continue;
      this._setupLayer(L, mode, true);
      this._clear(T1); this._clear(T2);
      project();                                                        // 1. строгая проекция
      this._holes(T1, T2);                                              // 2. кандидаты в дыры
      U.uRelax.value = 4; U.uUseCand.value = 1; U.uCand.value = this.hRT.texture;
      project();                                                        //    повторная проверка видимости только для кандидатов
      U.uRelax.value = 1; U.uUseCand.value = 0; U.uCand.value = null;
      this._holes(T1, T2);                                              // 3. что осталось: цвет соседей этого же слоя
      const F = this.fillMat.uniforms;
      F.tT1.value = T1.texture; F.tT2.value = T2.texture; F.tH.value = this.hRT.texture; F.uTexel.value.copy(texel);
      F.uSel.value = 0; this._quad(this.fillMat, T1b);
      F.uSel.value = 1; this._quad(this.fillMat, T2b);
      [T1, T1b] = [T1b, T1]; [T2, T2b] = [T2b, T2];
      const LC = this.layerCompMat.uniforms;                            // 4. слой в результат
      LC.tT1.value = T1.texture; LC.tT2.value = T2.texture; LC.tBelow.value = this.belowRT.texture; LC.uCore.value = this.coreT;
      this._quad(this.layerCompMat, this.accumRT);
      const B = this.belowMat.uniforms;                                 // 5. у слоя есть пригодный цвет: для вышележащих это «нижний источник»
      B.tT1.value = T1.texture; B.tT2.value = T2.texture;
      this._quad(this.belowMat, this.belowRT);
    }
    U.uOut.value = 0;
  }

  // карта мировых позиций поверхности в пространстве UV (для симметрии): RGB = позиция, A = 1 там, где есть поверхность
  renderPositionMap(N) {
    const r = this.r;
    if (!this.posMat) this.posMat = new THREE.ShaderMaterial({ vertexShader: VS_UV, fragmentShader: FS_POS, side: THREE.DoubleSide, depthTest: false, depthWrite: false, blending: THREE.NoBlending });
    const rt = new THREE.WebGLRenderTarget(N, N, { ...rtOpts(THREE.FloatType), depthBuffer: false });
    const saved = { rt: r.getRenderTarget(), cc: r.getClearColor(new THREE.Color()).clone(), ca: r.getClearAlpha(), ac: r.autoClear };
    const buf = new Float32Array(N * N * 4);
    try {
      r.autoClear = false; r.setRenderTarget(rt); r.setClearColor(0x000000, 0); r.clear(true, true, true);
      this._withBakeVis(() => this._withOverride(this.posMat, () => r.render(this.scene, this.dummyCam)));
      r.readRenderTargetPixels(rt, 0, 0, N, N, buf);
    } finally { r.setRenderTarget(saved.rt); r.autoClear = saved.ac; r.setClearColor(saved.cc, saved.ca); rt.dispose(); }
    return buf;
  }

  // Куда попадёт слой L, если смотреть на модель камерой окна view; рисуется поверх уже готового кадра окна.
  // miss — заштриховать то, что не закрасится, tint — подсветить то, что закрасится; обводка есть всегда.
  landing(L, view, { miss = 0, tint = 0, clip = null, size, ratio = 1 }) {
    const r = this.r, saved = { rt: r.getRenderTarget(), ac: r.autoClear, cc: r.getClearColor(new THREE.Color()).clone(), ca: r.getClearAlpha(), planes: r.clippingPlanes };
    if (!this.land) {
      const uniforms = THREE.UniformsUtils.clone(this.uvLayerMat.uniforms);
      Object.assign(uniforms, this.cylU, { uWindowClip: { value: new THREE.Vector4() }, uUseWindowClip: { value: 0 } });
      this.land = {
        depth: new THREE.WebGLRenderTarget(1024, 1024, { ...rtOpts(THREE.FloatType), depthBuffer: true }), view: new THREE.WebGLRenderTarget(4, 4, { ...rtOpts(THREE.UnsignedByteType), depthBuffer: true }),
        mat: new THREE.ShaderMaterial({ vertexShader: VS_LAND, fragmentShader: FS_LAYER, defines: { LANDING: 1 }, side: THREE.DoubleSide, uniforms }),
        show: new THREE.ShaderMaterial({ vertexShader: VS_QUAD, fragmentShader: FS_LAND, transparent: true, depthTest: false, depthWrite: false,
          uniforms: { tLand: { value: null }, uPx: { value: new THREE.Vector2() }, uRatio: { value: 1 }, uMiss: { value: 0 }, uTint: { value: 0 } } }),
      };
    }
    const { depth, view: rt, mat, show } = this.land, U = mat.uniforms, V = show.uniforms;
    if (rt.width !== size.x || rt.height !== size.y) rt.setSize(size.x, size.y);
    try {
      r.autoClear = false; r.clippingPlanes = [];
      this._withLayerVis(L, () => this._setupLayer(L, 0, false, U, depth));
      U.uGain.value = 1; U.uUseWindowClip.value = clip ? 1 : 0; if (clip) U.uWindowClip.value.set(clip.n[0], clip.n[1], clip.n[2], clip.c);
      this._clear(rt);
      this._withOverride(mat, () => r.render(this.scene, view));
      V.tLand.value = rt.texture; V.uPx.value.set(1 / size.x, 1 / size.y); V.uRatio.value = ratio; V.uMiss.value = miss; V.uTint.value = tint;
      this._quad(show, null);
    } finally { r.setRenderTarget(saved.rt); r.autoClear = saved.ac; r.setClearColor(saved.cc, saved.ca); r.clippingPlanes = saved.planes; }
  }

  // карта глубины вида слоя: Float32Array N*N*4, канал R = расстояние вдоль оси камеры в метрах, фон = 1e9, строка 0 = низ
  renderDepthMap(L, N) {
    const cyl = L.proj === 'cyl' && L.cyl ? L.cyl : null;
    this._setCyl(cyl);
    const r = this.r, cam = cyl ? this.dummyCam : this._layerCamera(L);
    const rt = new THREE.WebGLRenderTarget(N, N, { ...rtOpts(THREE.FloatType), depthBuffer: true });
    const saved = { rt: r.getRenderTarget(), cc: r.getClearColor(new THREE.Color()).clone(), ca: r.getClearAlpha(), ac: r.autoClear };
    const buf = new Float32Array(N * N * 4);
    this._applyClip(L);
    try {
      r.autoClear = false;
      r.setRenderTarget(rt);
      r.setClearColor(new THREE.Color(1e9, 1e9, 1e9), 1); r.clear(true, true, true);
      this._withLayerVis(L, () => this._withOverride(cyl ? this.cylDepthMat : this.depthMat, () => r.render(this.scene, cam), this._vh(L, false)));
      r.readRenderTargetPixels(rt, 0, 0, N, N, buf);
    } finally {
      r.setRenderTarget(saved.rt); r.autoClear = saved.ac; r.setClearColor(saved.cc, saved.ca); rt.dispose();
    }
    return buf;
  }

  // кадр слоя в цилиндр-пространстве: полоска охвата для генератора (цвет/объём/нормали), строка 0 = низ
  renderCyl(L, kind, N) {
    const r = this.r;
    this._setCyl(L.cyl); this._applyClip(L);
    if (!this._cylMats) {
      const mk = (fs) => new THREE.ShaderMaterial({ vertexShader: VS_CYL, fragmentShader: fs, side: THREE.DoubleSide, depthTest: true, depthWrite: true,
        uniforms: Object.assign({ tAtlas: { value: null } }, this.cylU) });
      this._cylMats = { color: mk(FS_CYL_COLOR), shaded: mk(FS_CYL_SHADED), normal: mk(FS_CYL_NORMAL) };
    }
    const mat = this._cylMats[kind] || this._cylMats.shaded;
    mat.uniforms.tAtlas.value = this.displayRT.texture;
    const rt = new THREE.WebGLRenderTarget(N, N, { type: THREE.UnsignedByteType, format: THREE.RGBAFormat, depthBuffer: true });
    if (kind !== 'normal') rt.texture.colorSpace = THREE.SRGBColorSpace;
    const saved = { rt: r.getRenderTarget(), cc: r.getClearColor(new THREE.Color()).clone(), ca: r.getClearAlpha(), ac: r.autoClear };
    const buf = new Uint8Array(N * N * 4);
    try {
      r.autoClear = false;
      r.setRenderTarget(rt);
      r.setClearColor(kind === 'normal' ? new THREE.Color(0.5, 0.5, 1.0) : new THREE.Color(0.5, 0.5, 0.5), 1); r.clear(true, true, true);
      this._withLayerVis(L, () => this._withOverride(mat, () => r.render(this.scene, this.dummyCam), this._vh(L, false)));
      r.readRenderTargetPixels(rt, 0, 0, N, N, buf);
    } finally {
      r.setRenderTarget(saved.rt); r.autoClear = saved.ac; r.setClearColor(saved.cc, saved.ca); rt.dispose();
    }
    return buf;
  }

  // байты атласа как в PNG: строка 0 = v_gltf 0 (верх атласа в Blender)
  readPixels() {
    const N = this.res, buf = new Uint8Array(N * N * 4);
    this.r.readRenderTargetPixels(this.displayRT, 0, 0, N, N, buf);
    return buf;
  }
}
