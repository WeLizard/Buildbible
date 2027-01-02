// Made by tools/effects_unity.mjs from the programs of the Studio. Do not edit: change looks.mjs or volume.mjs and make it anew.
#ifndef BUILDBIBLE_EFFECT_FUNCTIONS
#define BUILDBIBLE_EFFECT_FUNCTIONS
// The remainder as the Studio counts it: never below zero.
float mod_(float a, float b) { return a - b * floor(a / b); }
float2 mod_(float2 a, float2 b) { return a - b * floor(a / b); }


// Hotter than the screen can show: the colour keeps its hue and goes to white, it does not turn yellow or green.
float3 heated(float3 c, float hot) { c *= 1.0 + hot; float most = max(c.r, max(c.g, c.b)); return most > 1.0 ? lerp(c / most, ((float3)(1.0)), (1.0 - 1.0 / most) * 0.4) : c; }
float chance(float2 p) { precise float2 a = frac(p * float2(123.34, 456.21)); precise float b = dot(a, a + 45.32); precise float2 c = a + b; return frac(c.x * c.y); }
float noise_(float2 p) {
  float2 i = floor(p), f = frac(p); f = f * f * (3.0 - 2.0 * f);
  return lerp(lerp(chance(i), chance(i + float2(1.0, 0.0)), f.x), lerp(chance(i + float2(0.0, 1.0)), chance(i + float2(1.0, 1.0)), f.x), f.y);
}
float clouds(float2 p) { return noise_(p) * 0.53 + noise_(p * 2.03 + 7.1) * 0.27 + noise_(p * 4.1 + 3.7) * 0.14 + noise_(p * 8.3) * 0.06; }
/** The distance to the nearest grain of a net of cells, and how far the next one is beyond it. */
float2 cells(float2 p) { float2 i = floor(p), f = frac(p); float one = 9.0, two = 9.0; for (int y = -1; y < 2; y++) for (int x = -1; x < 2; x++) { float2 o = float2(float(x), float(y)), h = o + float2(chance(i + o), chance(i + o + 17.3)) - f; float k = dot(h, h); if (k < one) { two = one; one = k; } else two = min(two, k); } return float2(sqrt(one), sqrt(two) - sqrt(one)); }
/** Sharp crests where the noise_ turns over, the small ones stand on the large ones. */
float crests(float2 p) { float sum = 0.0, k = 0.55, last = 1.0; for (int i = 0; i < 4; i++) { float n = max(0.0, 1.0 - abs(noise_(p) * 2.0 - 1.0) * 1.5); n *= n; sum += n * k * (0.25 + 0.75 * last); last = n; k *= 0.55; p = p * 2.07 + 11.3; } return clamp(sum * 1.15, 0.0, 1.0); }
/** A net of light as on the bottom of a pool: two thin surfaces without edges (gyroids) in a place bent by waves, brightest where they meet. */
float caustics_(float3 p, float t) { for (int i = 0; i < 3; i++) { float f = 1.0 + float(i) * 0.8; p += sin(p.yzx * f + float3(t, t * 0.8 + 2.1, -t * 0.7 + 4.2)) * 0.62 / f; } float a = 1.0 - min(1.0, abs(dot(sin(p), cos(p.yzx)))), b = 1.0 - min(1.0, abs(dot(sin(p * 1.37 + 1.7), cos(p.zxy * 1.37 - t * 0.5)))); a = pow(a, 3.4); b = pow(b, 3.4); return clamp(a * 0.6 + b * 0.46 + a * b * 0.7, 0.0, 1.0); }
/** Ten waves of one length from all sides laid over each other: stripes and spots as on a fish, of one width everywhere, never with a seam. */
float maze_(float3 p, float t, float own_) { float sum = 0.0; for (int i = 0; i < 10; i++) { float f = float(i), h = 1.0 - (f + 0.5) * 0.2, a = f * 2.39996 + own_ * 6.2832; float3 to = float3(float2(cos(a), sin(a)) * sqrt(1.0 - h * h), h); sum += cos(dot(p, to) * 6.2832 + f * 7.1 + own_ * 40.0 + t * (0.6 + 0.09 * f)); } return clamp(0.48 + sum * 0.1, 0.0, 1.0); }
// Even-sided edge: as wide as a pixel, whatever the size of the particle, and no wider where the picture is torn (copies round a circle).
static float px_ = 0.01;
float even_(float d) { return clamp(fwidth(d), 0.0001, px_ * 4.0); }
/** Sharp rays from the middle, each of its own length and place: n of them, w — how wide at the root. */
float spikes(float2 p, float n, float own_, float w) {
  float r = length(p), turn_ = atan2(p.y, p.x) / 6.2832 * n + own_, i = floor(turn_), out_ = 0.0;
  for (int k = -1; k < 2; k++) { float j = mod_(i + float(k), n), c = chance(float2(j * 1.37 + own_, 4.1)), far = 0.3 + 0.7 * c * c, side = abs(turn_ - i - float(k) - 0.2 - 0.6 * chance(float2(j, own_ + 9.0))) * 6.2832 / n * r; float left = max(0.0, 1.0 - r / far); out_ = max(out_, smoothstep(w * left + 0.002, 0.0, side) * sqrt(left)); }
  return out_;
}
/** A star with straight edges: n rays, rough — how unlike each other they are, root — how far from the middle they part. Gives the distance to its edge;
 *  near — 0 at the edge, 1 in the middle, the lines of it between are the star itself made smaller. */
float star_(float2 p, float n, float own_, float rough, float root, out float near) {
  float w = (atan2(p.y, p.x) / 6.2832 + 0.5) * n, i = floor(w), f = (i + 0.5 + (chance(float2(i * 1.31 + own_ * 17.0, 2.7)) - 0.5) * 0.5 * rough) / n * 6.2832 - 3.1416; float c = chance(float2(i * 2.17 + 5.0, own_ * 23.0 + 1.3));
  float2 tip = float2(cos(f), sin(f)) * (1.0 - rough * 0.36 * c); bool over = (w / n * 6.2832 - 3.1416) > f; float j = over ? i + 1.0 : i, g = j / n * 6.2832 - 3.1416, r = root * (1.0 + (chance(float2(mod_(j, n) * 3.7, own_ * 11.0 + 8.1)) - 0.5) * 0.4 * rough); float2 low = float2(cos(g), sin(g)) * r;
  float2 one = over ? tip : low, two = over ? low : tip, way = two - one; float side = way.x * (p.y - one.y) - way.y * (p.x - one.x), whole_ = one.x * two.y - one.y * two.x; near = clamp(side / max(whole_, 0.0001), 0.0, 1.0);
  return -side / max(length(way), 0.0001);
}
float joined(float a, float b, float k) { float h = max(0.0, k - abs(a - b)) / k; return min(a, b) - h * h * k * 0.25; }
float edge(float d) { return clamp(0.5 - d / even_(d), 0.0, 1.0); }

#ifdef EFFECT_BLOCK
TEXTURE3D(_Block); SAMPLER(sampler_Block);


static const float3 LAMP = float3(-0.5, 0.72, 0.48);
float3 own3(float n) { return frac(float3(n * 7.31, n * 3.77, n * 5.13) * 3.0); }
/** A heap of puffs: how far the point is from it; bump — how high on a puff, 0 in the crevices between them. */
float heap(float3 p, float4 life, out float bump) {
  float3 q = p * 0.44 + own3(life.x) + float3(0.0, -0.1, 0.05) * life.y;
  q += (SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q * 0.5 + 0.3, 0.0).zzz - 0.5) * float3(0.16, 0.1, 0.13);
  float4 n = SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q, 0.0), m = SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q * 2.1 + 0.37, 0.0);
  bump = n.x * 0.62 + m.x * 0.3 * (0.4 + 0.6 * n.x) + m.y * 0.08;
  float gone = life.z * (0.55 + 1.5 * (1.0 - m.z) * (1.0 - bump * 0.5));
  return length(p) - 0.36 - 0.56 * bump + gone;
}

float ridge(float n) { return max(0.0, 1.0 - abs(n - 0.5) * 4.6); }
/**
 * A flame as it is drawn by hand: separate licks laid one over another, the tall dark ones behind, the short bright ones in front.
 * p — the point, the root below and the tips above; go — the time; own — its number; fly — 0 stands on its root, 1 flies with the root ahead.
 * Gives how hot the point is; body — how much of it is covered.
 */
float licks(float2 p, float go, float own, float fly, float gone, float s, out float body) {
  float2 o = float2(own * 5.3, own * 2.9); float deep = 0.0; body = 0.0;
  float2 bend = float2(SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, float3(p * float2(0.42, 0.3) + o - float2(0.0, go * 0.42), own), 0.0).z - 0.5, SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, float3(p * float2(0.42, 0.3) + o.yx - float2(0.3, go * 0.42), own + 0.5), 0.0).z - 0.5);
  float rise = clamp((p.y + 0.95) * 0.55, 0.0, 1.0); p += bend * float2(0.9, 0.35) * rise;
  float2 heart = float2(0.0, lerp(-0.56, -0.5, fly)); float big = lerp(0.36, 0.42, fly), ball = length((p - heart) * float2(1.0, p.y > heart.y ? 0.8 : 1.0)) - big * (1.0 - gone);
  body = smoothstep(0.0, -s, ball); deep = 0.3 + 0.24 * smoothstep(0.0, -0.3, ball);
  for (int i = 0; i < 17; i++) {
    float f = float(i), rank = i < 6 ? 0.0 : i < 12 ? 1.0 : 2.0, many = rank > 1.5 ? 5.0 : 6.0, j = f - rank * 6.0, r1 = chance(float2(f * 1.7, own * 31.0)), r2 = chance(float2(f * 2.3 + 5.0, own * 17.0));
    float u = (mod_(j * (many - 1.0 > 4.5 ? 5.0 : 2.0), many) / (many - 1.0) * 2.0 - 1.0) * 0.96 + (r1 - 0.5) * 0.2, beat = frac(go * (0.34 + 0.2 * r2) + r1), swell = sin(go * (2.2 + r2 * 1.6) + r1 * 6.28);
    float tall = (rank < 0.5 ? lerp(1.72, 1.9, fly) : rank < 1.5 ? 1.24 : 0.72) * (1.0 - (0.52 - 0.2 * fly) * u * u) * (0.84 + 0.1 * swell + 0.14 * r2), root = -0.9 + 0.3 * u * u * (1.0 - 0.3 * rank), h = (p.y - root) / tall;
    if (h < -0.05 || h > 1.25) continue;
    float span = rank < 0.5 ? 0.4 : rank < 1.5 ? 0.31 : 0.2, way = u * span * (1.0 + 0.5 * sin(min(h, 1.0) * 2.6)) * (1.0 - 0.55 * smoothstep(0.35, 1.0, h)) + (0.1 * sin(h * 5.2 - go * 2.6 + r1 * 6.28) + 0.035 * sin(h * 11.0 - go * 5.0 + r2 * 6.28)) * smoothstep(0.1, 0.9, h) * (1.2 - 0.3 * rank);
    float fat = (rank < 0.5 ? 0.17 : rank < 1.5 ? 0.125 : 0.1) * (0.8 + 0.4 * r2), cut_ = 0.52 + beat * 0.75, w = fat * pow(max(0.0, 1.0 - h * lerp(1.0, 0.86, smoothstep(0.3, 0.7, beat))), 0.72) * smoothstep(-0.05, 0.3, h);
    w *= 1.0 - 0.97 * exp(-pow((h - cut_) * 11.0, 2.0)) * smoothstep(0.1, 0.35, beat); w *= 1.0 - smoothstep(0.8, 1.0, beat) * smoothstep(cut_ - 0.05, cut_, h);
    float d = abs(p.x - way) - w + gone * 0.2 * (0.6 + h), over = smoothstep(0.0, -s * 0.7, d) * step(0.002, w), in_ = smoothstep(0.0, -fat * 0.8, d);
    float hot = (rank < 0.5 ? 0.24 : rank < 1.5 ? 0.42 : 0.66) + 0.24 * in_ - 0.26 * smoothstep(0.2, 1.0, h) * (1.0 - 0.3 * rank) + 0.14 * (1.0 - smoothstep(0.0, 0.5, h));
    deep = lerp(deep, hot, over * (0.65 + 0.35 * in_)); body = max(body, over);
  }
  float rim = smoothstep(0.0, -0.1, ball); deep += fly * smoothstep(0.34, 0.0, length(p - float2(0.0, -0.66))) * 0.35 * rim;
  return clamp(deep, 0.02, 1.0);
}
/** The same for a ring that is drawn into a whirl: r — how far from the middle, c — the way round, bent as the whirl is. */
float whirl(float r, float2 c, float3 o, float k) {
  float peak = ridge(SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, float3(c * 0.3, r * 0.2) + o, 0.0).z), n = SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, float3(c * 0.22, r * 0.9) + o + 0.2, 0.0).z - 0.5, hole = ridge(SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, float3(c * 0.24, 0.5) + o, 0.0).z);
  return min(0.52 + k * (0.08 + 0.34 * peak * peak) - r, (r - 0.5 + k * (0.1 + 0.16 * hole)) * 1.3) + n * 0.28;
}

float vein_(float3 q, float wide) { q += (SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q * 1.9 + 0.3, 0.0).zwz - 0.5) * 0.09; float e = 0.012, n = SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q, 0.0).z; float3 to = (float3(SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q + float3(e, 0.0, 0.0), 0.0).z, SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q + float3(0.0, e, 0.0), 0.0).z, SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q + float3(0.0, 0.0, e), 0.0).z) - n) / e; float far = abs(n - 0.5) / max(length(to), 0.35), torn = smoothstep(0.34, 0.6, SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q * 0.7 + 0.5, 0.0).z); return exp(-far * far / (wide * wide * 0.1)) * torn; }float puff_(float3 b, float own_, float age_, float s_, float flow_) {
  float3 q = b * s_ * 0.15 + frac(float3(own_ * 7.31, own_ * 3.77, own_ * 5.13) * 3.0) - float3(0.0, flow_ * age_ * 0.16, 0.0); q += (SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q * 0.5 + 0.3, 0.0).zzz - 0.5) * float3(0.14, 0.1, 0.12);
  float4 n = SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q, 0.0), m = SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q * 2.1 + 0.37, 0.0); return n.x * 0.62 + m.x * 0.3 * (0.4 + 0.6 * n.x) + m.y * 0.08; }float crest_(float3 q) { float2 v = float2(SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q, 0.0).z, SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, q * 2.3 + 0.41, 0.0).z); v = max(((float2)(0.0)), 1.0 - abs(v * 2.0 - 1.0) * 5.0); v *= v; return clamp(v.x * 0.72 + v.y * (0.22 + 0.5 * v.x), 0.0, 1.0); }
/** The place on a shell in space, turned round with the whirl: a picture read here has no seam and no fold at the top. */
float3 stand_(float3 b, float turn) { return float3(b.x * cos(turn) - b.z * sin(turn), b.y, b.x * sin(turn) + b.z * cos(turn)); }float hexes_(float3 b, float2 way, float s_, float t_, float own_, bool round_) {
  float2 q = round_ ? b.xz / (1.0 + abs(b.y)) * s_ * 2.2 : float2(way.x * floor(s_ * 3.0 + 0.5), way.y * s_ * 1.6), r = float2(1.0, 1.7320508), h = r * 0.5, a = mod_(q, r) - h, c = mod_(q - h, r) - h, g = dot(a, a) < dot(c, c) ? a : c, id = q - g; float2 e = abs(g); float far = 0.5 - max(dot(e, h), e.x);
  float many = frac(sin(dot(floor(id * float2(2.0, 1.1547005) + 0.5), float2(12.9898, 78.233)) + floor(own_ * 97.0)) * 43758.5453), lit_ = pow(0.5 + 0.5 * sin(many * 6.2832 + t_ * 3.0), 6.0); return clamp(smoothstep(0.075, 0.02, far) * 0.95 + 0.3 * lit_ * smoothstep(0.02, 0.3, 0.5 - far) + 0.34 * lit_, 0.0, 1.0); }
#endif
#ifdef EFFECT_SHEET

float2 cell_(float i, float2 q, float2 many, float rim) { return (float2(mod_(i, many.x), many.y - 1.0 - floor(i / many.x)) + clamp(q, rim, 1.0 - rim)) / many; }
#endif
#ifdef EFFECT_LAMPS
// What lights the effect from within: the place before the eye and the reach; the colour and the strength; how many there are and which of them is the layer itself.
#define LAMPS 4
float4 lampAt[LAMPS], lampTone[LAMPS]; float lampMany, lampOwn;
static float3 eye_; static float4 mid_;
float3 lamps_(float2 place_) {
  float3 sum = ((float3)(0.0)), p = eye_, n = normal_; float wrap = 0.55;
  #ifdef FIRM
  n = normalize(n); if (n.z < 0.0) n = -n; wrap = 0.12;
  #else
  float2 off = (eye_.xy - mid_.xy) / max(mid_.w, 0.0001); n = float3(off, sqrt(max(0.04, 1.0 - dot(off, off)))); n = normalize(n); p = mid_.xyz + n * mid_.w * 0.6;
  #endif
  for (int i = 0; i < LAMPS; i++) {
    if (i >= lampMany) break; if (i == lampOwn) continue;
    float3 to = lampAt[i].xyz - p; float d2 = dot(to, to), reach2 = lampAt[i].w * lampAt[i].w, k = d2 / reach2, left = clamp(1.0 - k * k, 0.0, 1.0);
    sum += lampTone[i].xyz * (left * left / (d2 + 0.0144 * reach2) * clamp((dot(n, to) / sqrt(d2 + 0.0001) + wrap) / (1.0 + wrap), 0.0, 1.0));
  }
  return sum;
}
#endif
#endif
