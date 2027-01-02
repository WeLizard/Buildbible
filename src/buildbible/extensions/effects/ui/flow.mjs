import { FORMAT } from './format.mjs';

export const spec = FORMAT.flow;
export const signal = type => spec.signals.includes(type);
/** The least and the most a number of a node may be. Its slider goes over the first two numbers of the range; where there is more room, the last two say how much. */
export const edgesOf = ([from, to, , least = from, most = to]) => [least, most];
export const emptyFlow = () => ({ version: 1, nodes: [], output: 'source' });
const builtins = new Set(['source', 'life', 'random', 'one']);
const object = value => value && typeof value === 'object' && !Array.isArray(value);
const requireFlow = (ok, words) => { if (!ok) throw new Error('Ноды частиц. ' + words); };

export function validateFlow(flow, mode) {
  requireFlow(['mesh3d', 'burst3d'].includes(mode), 'Выбери слой частиц.');
  requireFlow(object(flow) && Object.keys(flow).length === 3 && flow.version === 1 &&
    Array.isArray(flow.nodes) && flow.nodes.length <= spec.limit, `Неверный граф или больше ${spec.limit} нод.`);
  const types = new Map([['source', false], ['life', true], ['random', true], ['one', true]]);
  for (const n of flow.nodes) {
    requireFlow(object(n) && typeof n.id === 'string' && /^[a-zA-Z0-9_-]{1,64}$/.test(n.id) && n.id !== 'sink' && !types.has(n.id), 'Неверный или повторный идентификатор.');
    requireFlow(typeof n.type === 'string' && Object.hasOwn(spec.params, n.type) && typeof n.enabled === 'boolean' &&
      object(n.params) && Object.keys(n).length === (signal(n.type) ? 5 : 6) && (!signal(n.type) || !Object.hasOwn(n, 'from')), 'Неизвестный тип или поля.');
    types.set(n.id, signal(n.type));
    const fields = spec.params[n.type];
    requireFlow(Object.keys(n.params).length === Object.keys(fields).length, 'Неизвестные параметры.');
    for (const [k, range] of Object.entries(fields)) {
      const v = n.params[k];
      requireFlow(Array.isArray(range) ? Number.isFinite(v) && edgesOf(range)[0] <= v && v <= edgesOf(range)[1] : typeof v === 'string' &&
        (range.of ? range.of.includes(v) : range.layer ? /^[^\x00-\x1f]{0,200}$/.test(v) : /^#[0-9a-f]{6}$/i.test(v)), 'Проверь параметр «' + k + '».');
    }
  }
  requireFlow(types.get(flow.output) === false, 'Выходу нужен поток частиц.');
  const nodes = new Map(flow.nodes.map(n => [n.id, n]));
  for (const n of flow.nodes) {
    requireFlow(types.get(n.drive) === true && (signal(n.type) || types.get(n.from) === false), 'Соедини порты одного типа.');
    for (const port of signal(n.type) ? ['drive'] : ['from']) {
      let id = n.id;
      for (let i = 0; !builtins.has(id); i++) {
        requireFlow(i < nodes.size && nodes.has(id), 'Связь образует цикл или ведёт в пустой порт.');
        id = nodes.get(id)[port];
      }
    }
  }
  return flow;
}

/** What a parameter of a node is at first. */
export const normalOf = range => (Array.isArray(range) ? range[2] : range.of ? range.of[0] : range.layer ? '' : range);
/** Nodes one after another: [type, values that differ from the usual ones, what leads it — its name, or a signal written the same way]. */
export function chain(steps, name = 'n') {
  const nodes = []; let last = 'source';
  const put = (type, values, ports) => { const id = `${name}${nodes.length + 1}`; nodes.push({ id, type, enabled: true, params: { ...Object.fromEntries(Object.entries(spec.params[type]).map(([key, range]) => [key, normalOf(range)])), ...values }, ...ports }); return id; };
  const led = drive => (Array.isArray(drive) ? put(drive[0], drive[1], { drive: led(drive[2] ?? 'life') }) : drive);
  for (const [type, values, drive = 'one'] of steps) { const by = led(drive); last = put(type, values, { drive: by, from: last }); }
  return { version: 1, nodes, output: last };
}

const isCloud = l => l?.renderMode === 'mesh3d' || l?.renderMode === 'burst3d';
/** Particles born of another layer: that layer is there, has particles too, and the way back to it makes no circle. */
export function validateBirths(effect) {
  const clouds = new Map(effect.layers.filter(isCloud).map(l => [l.id, l])), parents = l => (l.flow?.nodes || []).filter(n => n.type === 'born').map(n => n.params.layer);
  for (const [id, l] of clouds) {
    requireFlow(parents(l).length < 2, 'Частицы рождаются только из одного слоя.');
    for (let at = id, seen = new Set([id]); parents(clouds.get(at))[0];) {
      at = parents(clouds.get(at))[0];
      requireFlow(clouds.has(at) && !seen.has(at), 'Слой, из которого рождаются частицы, пропал или они рождаются по кругу.');
      seen.add(at);
    }
  }
}

// What a node is for: where a particle is born, how it goes, how it looks, and what is drawn of the whole layer.
const BIRTH = new Set(['shape', 'waves', 'born', 'frames', 'throw']);
/** What changes the picture of a particle itself, in the order of the graph: paint.mjs makes a program of it. */
export const PAINT = new Set(['warp', 'twist', 'repeat', 'texture', 'mask', 'tones', 'hue', 'heat', 'sheet', 'stream', 'tinge', 'flare', 'bend']);
const LOOK = new Set(['size', 'color', 'opacity', 'ramp', 'glow', 'stretch', 'pop', 'erode', 'ink', 'tail', 'web', 'flat', 'face', 'bolt', 'lamp', ...PAINT]);

// Editing replaces the graph atomically. Cache topology only, never per-frame state.
const plans = new WeakMap();
export function compileFlow(flow) {
  if (plans.has(flow)) return plans.get(flow);
  const nodes = new Map(flow.nodes.map(n => [n.id, n])), used = new Set(), path = [];
  for (let id = flow.output; id !== 'source'; id = nodes.get(id).from) {
    const n = nodes.get(id);
    used.add(id);
    for (let s = n.drive; nodes.has(s); s = nodes.get(s).drive) used.add(s);
    if (n.enabled) path.unshift(n);
  }
  const last = type => path.findLast(n => n.type === type) || null;   // one of a kind: the last of them counts
  const plan = { nodes, used, path, motion: path.filter(n => !BIRTH.has(n.type) && !LOOK.has(n.type)), looks: path.filter(n => LOOK.has(n.type)), shapes: path.filter(n => n.type === 'shape'), throws: path.filter(n => n.type === 'throw'),
    waves: last('waves'), born: last('born'), frames: last('frames'), tail: last('tail'), web: last('web'), bolt: last('bolt'), lamp: last('lamp'), bend: last('bend'), sheet: last('sheet'), flat: last('flat'), face: last('face'), paint: path.filter(n => PAINT.has(n.type)), dyes: path.filter(n => PAINT.has(n.type)).flatMap((n, i) => (n.type === 'tinge' ? [[n.params, i]] : [])), erode: last('erode'), ink: last('ink'), glow: last('glow'), tracks: [] };
  plan.touched = [...used].some(id => nodes.get(id).type === 'touch' && nodes.get(id).enabled);
  if (plan.born && !plan.born.params.layer) plan.born = null;
  plans.set(flow, plan);
  return plan;
}

/** A layer that only bends the air is not drawn itself. */
export const onlyAir = l => Boolean(l.flow && compileFlow(l.flow).bend?.params.body === 0);
/** Those of the layers by which the size of a thing is judged: the air round it does not count, unless there is nothing else. */
export const judged = layers => { const seen = layers.filter(l => !onlyAir(l)); return seen.length ? seen : layers; };

const clamp01 = v => Math.max(0, Math.min(1, v)), smooth = v => { const t = clamp01(v); return t * t * (3 - 2 * t); };
const hash = n => { const s = Math.sin(n * 127.1) * 43758.5453; return s - Math.floor(s); };
/** An even unrest from 0 to 1 along a line. */
const unrest = v => { const i = Math.floor(v), t = smooth(v - i); return hash(i) * (1 - t) + hash(i + 1) * t; };

export function control(nodes, id, life, random, fell = Infinity) {
  if (id === 'one') return 1;
  if (id === 'life') return life;
  if (id === 'random') return random;
  const n = nodes.get(id), p = n.params, v = control(nodes, n.drive, life, random, fell);
  if (!n.enabled) return v;
  if (n.type === 'touch') return fell === Infinity ? 0 : p.soft > 0.001 ? smooth(fell / p.soft) * v : v;
  if (n.type === 'wave') return 0.5 - 0.5 * Math.cos(2 * Math.PI * (p.frequency * v + p.phase));
  if (n.type === 'kick') return v < p.peak ? smooth(v / p.peak) : Math.exp(-p.fall * (v - p.peak) / Math.max(0.05, 1 - p.peak)) * (1 - smooth((v - 0.85) / 0.15));
  if (n.type === 'flicker') return 1 - p.depth * unrest(random * 97 + p.speed * v);
  if (n.type === 'bell') return Math.exp(-0.5 * ((v - p.peak) / p.width) ** 2);
  if (n.type === 'spring') return Math.max(0, 1 - Math.exp(-p.fall * v) * Math.cos(2 * Math.PI * p.times * v));
  if (n.type === 'window') return smooth((v - p.from) / Math.max(0.001, p.edge) + 0.5) * (1 - smooth((v - p.to) / Math.max(0.001, p.edge) + 0.5));
  return v < 0.5 ? p.start + (p.mid - p.start) * v * 2 : p.mid + (p.end - p.mid) * (v * 2 - 1);
}

// ---- a whirl without sources: the curl of a smooth field, so particles go round each other and never gather in heaps ----
const field = (x, y, z, k) => Math.sin(x + 1.7 * k) * Math.cos(1.3 * y - 0.9 * k) + Math.sin(0.9 * y + 2.1 * z + k) * 0.7 + Math.cos(1.7 * z - 1.1 * x + 2.3 * k) * 0.6;
const twice = (x, y, z, k) => field(x, y, z, k) + 0.45 * field(2.1 * x + 3.1, 2.1 * y - 1.7, 2.1 * z + 0.6, k + 2.4);
export function curl(x, y, z, out) {
  const e = 0.05, d = 1 / (2 * e);
  out[0] = (twice(x, y + e, z, 2) - twice(x, y - e, z, 2) - twice(x, y, z + e, 1) + twice(x, y, z - e, 1)) * d * 0.4;
  out[1] = (twice(x, y, z + e, 0) - twice(x, y, z - e, 0) - twice(x + e, y, z, 2) + twice(x - e, y, z, 2)) * d * 0.4;
  out[2] = (twice(x + e, y, z, 1) - twice(x - e, y, z, 1) - twice(x, y + e, z, 0) + twice(x, y - e, z, 0)) * d * 0.4;
  return out;
}

/** Strange attractors: where a point of each goes next, in a box from -1 to 1. A particle never comes the same way twice and never leaves the figure. */
export const CHAOS = {
  lorenz: (x, y, z) => { const a = (x * 0.77 - y * 0.25) * 26, b = (x + y * 0.3) * 26, c = (z + 1) * 25, p = 10 * (b - a), q = a * (28 - c) - b; return [(0.3 * p + 0.25 * q) / 12.506, (0.77 * q - p) / 12.506, (a * b - 8 / 3 * c) / 25].map(v => v * 0.35); },   // the wings are turned to the face
  aizawa: (x, y, z) => { const a = x * 1.6, b = y * 1.6, c = z * 1.25 + 0.7; return [((c - 0.7) * a - 3.5 * b) / 1.6, (3.5 * a + (c - 0.7) * b) / 1.6, (0.6 + 0.95 * c - c ** 3 / 3 - (a * a + b * b) * (1 + 0.25 * c) + 0.1 * c * a ** 3) / 1.25]; },
  thomas: (x, y, z) => { const [a, b, c] = [x, y, z].map(v => v * 4.2); return [Math.sin(b) - 0.19 * a, Math.sin(c) - 0.19 * b, Math.sin(a) - 0.19 * c].map(v => v / 4.2 * 5); },
  halvorsen: (x, y, z) => { const [a, b, c] = [x, y, z].map(v => v * 9 - 3); return [-1.89 * a - 4 * b - 4 * c - b * b, -1.89 * b - 4 * c - 4 * a - c * c, -1.89 * c - 4 * a - 4 * b - a * a].map(v => v / 9 * 0.45); },
};

/** An obstacle: how far a point is from it and which way leads out, [far, x, y, z] in ``out``; less than nothing — the point has got into it. ``in`` turns it
 *  inside out: particles are kept within. Its own upright axis is turned in the picture, then leant towards the viewer. */
const RAD = Math.PI / 180;
export function awayFrom(p, x, y, z, out) {
  const c = Math.cos(p.turn * RAD), s = Math.sin(p.turn * RAD), k = Math.cos(p.lean * RAD), m = Math.sin(p.lean * RAD), dx = x - p.x, dy = y - p.y, dz = z - p.z, half = p.size / 2, up = c * dy - s * dx;
  let a = c * dx + s * dy, b = k * up + m * dz, d = k * dz - m * up, far = b;
  if (p.form === 'plane') { a = d = 0; b = 1; } else {
    let e = 0;
    if (p.form === 'pillar') { e = Math.max(0, p.tall / 2 - half); b -= Math.max(-e, Math.min(e, b)); }
    if (p.form === 'box') {
      const ea = Math.abs(a) - half, eb = Math.abs(b) - p.tall / 2, ed = Math.abs(d) - half, most = Math.max(ea, eb, ed), into = most <= 0, sign = v => (v < 0 ? -1 : 1);
      a = sign(a) * (into ? Number(ea === most) : Math.max(0, ea)); b = sign(b) * (into ? Number(eb === most && ea !== most) : Math.max(0, eb)); d = sign(d) * (into ? Number(ed === most && ea !== most && eb !== most) : Math.max(0, ed)); far = most;
    }
    const long = Math.hypot(a, b, d);
    if (p.form !== 'box') far = long - half; else if (far > 0) far = long;
    if (long > 1e-6) { a /= long; b /= long; d /= long; } else { a = 1; b = d = 0; }
  }
  const turned = k * b - m * d, way = p.side === 'in' ? -1 : 1;
  out[0] = far * way - p.gap; out[1] = (c * a - s * turned) * way; out[2] = (s * a + c * turned) * way; out[3] = (m * b + k * d) * way;
  return out;
}

// Replay from birth on a fixed clock, including the final fractional step. No dependence on FPS or scrub order.
// A track keeps every whole step: [x, y, z, vx, vy, vz]. Fractional samples never feed back.
const WIDE = 6, whirl = [0, 0, 0], met = [0, 0, 0, 0];
function step(s, dt, time, b, plan) {
  const { drag, gravity, life, random } = b;
  let [x, y, z, vx, vy, vz] = s, hit = false;
  const k = drag < 0.0001 ? dt : -Math.expm1(-drag * dt) / drag, before = y;
  x += vx * k; z += vz * k;
  y += vy * k - gravity * (drag < 0.0001 ? dt * dt / 2 : (dt - k) / drag);
  vx *= 1 - drag * k; vz *= 1 - drag * k; vy = vy * (1 - drag * k) - gravity * k;
  for (const n of plan.motion) {
    const v = control(plan.nodes, n.drive, time / life, random), p = n.params, h = dt * v;
    const ax = vx, ay = vy, az = vz;
    if (n.type === 'wind') { vx += p.x * h; vy += p.y * h; vz += p.z * h; } else if (n.type === 'gravity') vy -= p.g * h;
    else if (n.type === 'vortex') {
      const c = Math.cos(p.speed * h), r = Math.sin(p.speed * h);
      vx = c * ax - r * az; vz = r * ax + c * az;
    } else if (n.type === 'turbulence') {
      const phase = 2 * Math.PI * (p.frequency * time + random), f = h * p.power;
      vx += f * Math.sin(phase); vy += f * Math.cos(phase * 1.17); vz += f * Math.sin(phase * 0.79);
    } else if (n.type === 'curl') {
      const at = (time + b.birth + (b.late || 0)) * p.flow;   // the field itself goes on, the same for all the particles of the layer
      curl((x + b.ox) * p.scale + b.seed * 0.37, (y - at) * p.scale, (z + b.oz) * p.scale + at * 0.6, whirl);
      vx += whirl[0] * p.power * h; vy += whirl[1] * p.power * h; vz += whirl[2] * p.power * h;
    } else if (n.type === 'attract') {
      const dx = p.x - x - b.ox, dy = p.y - y, dz = p.z - z - b.oz, far = Math.hypot(dx, dy, dz), pull = p.power * h / Math.max(0.05, far) * smooth(far / Math.max(0.001, p.near));
      vx += dx * pull; vy += dy * pull; vz += dz * pull;
      if (far < p.near) { const calm = Math.exp(-8 * h * (1 - far / p.near)); vx *= calm; vy *= calm; vz *= calm; }
    } else if (n.type === 'orbit') {
      // round the middle of the source: across the picture (z) or about the upright axis (y)
      const flat = p.axis === 'z', rx = x + b.ox - b.cx, ry = flat ? y - b.cy : z + b.oz, r = Math.max(0.05, Math.hypot(rx, ry)), ux = rx / r, uy = ry / r;
      const va = vx, vb = flat ? vy : vz, round = (-uy * va + ux * vb), turn = (p.speed - round) * (1 - Math.exp(-6 * h)), into = -p.pull * h;
      vx = va - uy * turn + ux * into;
      if (flat) { vy = vb + ux * turn + uy * into; vz += p.lift * h; } else { vz = vb + ux * turn + uy * into; vy += p.lift * h; }
    } else if (n.type === 'chaos') {   // led along the figure: z of the formula is up, so that the figures stand
      const k = 1 / Math.max(0.01, p.size), round_ = u => Math.max(-1.6, Math.min(1.6, u)), [a, c, d] = CHAOS[p.kind](round_((x + b.ox - b.cx) * k), round_((z + b.oz) * k), round_((y - b.cy) * k)), keep = clamp01(v), fast = p.speed * p.size;
      vx += (a * fast - vx) * keep; vz += (c * fast - vz) * keep; vy += (d * fast - vy) * keep;   // the signal says how firmly it is led
    } else if (n.type === 'brake') { const calm = Math.exp(-p.power * h); vx *= calm; vy *= calm; vz *= calm; }
    if (n.type === 'floor') {
      if (y < p.level && vy < 0 && before >= p.level - 1e-8) {
        hit = true;
        y = p.level + (p.level - y) * p.bounce * v;
        vy *= -p.bounce * v; vx *= 1 - p.friction; vz *= 1 - p.friction;
      }
    } else if (n.type === 'block') {
      const [deep, nx, ny, nz] = awayFrom(p, x + b.ox, y, z + b.oz, met);
      if (deep < 0) {
        x -= nx * deep; y -= ny * deep; z -= nz * deep;
        const into = vx * nx + vy * ny + vz * nz;
        if (into < 0) {   // what goes along it is held back by how hard it is pressed, so that on a slope it slides
          const back = p.bounce * v, sx = vx - nx * into, sy = vy - ny * into, sz = vz - nz * into, slide = Math.hypot(sx, sy, sz), keep = slide > 1e-6 ? Math.max(0, 1 + p.friction * (1 + back) * into / slide) : 0;
          hit = true; vx = sx * keep - nx * into * back; vy = sy * keep - ny * into * back; vz = sz * keep - nz * into * back;
        }
      }
    } else { x += (vx - ax) * dt / 2; y += (vy - ay) * dt / 2; z += (vz - az) * dt / 2; }
  }
  s[0] = x; s[1] = y; s[2] = z; s[3] = vx; s[4] = vy; s[5] = vz;
  return hit;
}
const marks = b => [b.v.x, b.v.y, b.v.z, b.ox, b.oy, b.oz, b.cx, b.cy, b.birth + (b.late || 0), b.random, b.drag, b.gravity, b.life, b.seed];

/** The track of a particle counted up to a whole step; ``b`` — how it was born. */
function trackOf(plan, b, whole) {
  let track = plan.tracks[b.index];
  const mark = marks(b);
  if (!track || track.mark.some((v, i) => v !== mark[i])) {
    track = plan.tracks[b.index] = { mark, steps: new Float64Array((Math.ceil(b.life * 60) + 2) * WIDE), last: 0, hit: -1 };
    track.steps.set([0, b.oy, 0, b.v.x, b.v.y, b.v.z]);
  }
  const s = whole > track.last ? [...track.steps.subarray(track.last * WIDE, track.last * WIDE + WIDE)] : null;
  while (track.last < whole) {
    const i = track.last;
    if (step(s, 1 / 60, i / 60 + 1 / 120, b, plan) && track.hit < 0) track.hit = (i + 1) / 60;
    track.last = i + 1;
    track.steps.set(s, track.last * WIDE);
  }
  return track;
}
/** Where a particle is at an age, in ``out``: [x, y, z, vx, vy, vz] in the place of the layer. */
export function moved(plan, b, age, out) {
  const whole = Math.floor(age * 60), track = trackOf(plan, b, whole), rest = age - whole / 60;
  for (let i = 0; i < WIDE; i += 1) out[i] = track.steps[whole * WIDE + i];
  if (rest > 0) step(out, rest, whole / 60 + rest / 2, b, plan);
  out[0] += b.ox; out[2] += b.oz;
  return out;
}
const STOPS = new Set(['floor', 'block']);
/** The age at which a particle first meets a floor or an obstacle; −1 when it never does. */
export const firstHit = (plan, b) => (plan.motion.some(n => STOPS.has(n.type)) ? trackOf(plan, b, Math.floor(b.life * 60)).hit : -1);

/** A flash inside at a beat of its clock: the whole part is the number of the flash (the place of it is counted from that), the rest is how bright it is. */
export function flared(beat, own, strength) {
  const i = Math.floor(beat), f = beat - i, lit = hash(i * 1.7 + own * 91) > 0.45 ? Math.max(Math.exp(-f * 6), Math.exp(-Math.abs(f - 0.35) * 16) * 0.8) : 0;
  return (i % 64) + Math.min(0.99, lit * strength);
}
/** A colour (red, green, blue from 0 to 1, as light adds up) dyed by a matter: its brightness says which of the four colours it takes. */
export function dyed([r, g, b], { power, lift, shine }, [one, two, three, four], k = 1) {
  const v = clamp01(Math.sqrt(Math.max(0, r * 0.3 + g * 0.59 + b * 0.11)) + lift) * 2.999, [from, to] = v < 1 ? [one, two] : v < 2 ? [two, three] : [three, four], f = v - Math.floor(v), w = power * k, more = 1 + shine * smooth((v / 2.999 - 0.5) / 0.45);
  return [r, g, b].map((c, i) => c + ((from[i] + (to[i] - from[i]) * f) * more - c) * w);
}
/** How a particle looks at its age. */
export function dressed(plan, a, random) {
  for (const n of plan.looks) {
    const t = control(plan.nodes, n.drive, a.age / a.life, random, a.fell), p = n.params;
    if (n.type === 'size') a.size = Math.min(20, a.size * (p.start + (p.end - p.start) * t));
    else if (n.type === 'opacity') a.alpha *= p.start + (p.end - p.start) * t;
    else if (n.type === 'color') { a.gradient = [p.start, p.end]; a.mix = t; } else if (n.type === 'ramp') { a.gradient = [p.a, p.b, p.c, p.d]; a.mix = t; }
    else if (n.type === 'glow') a.glow = p.power * t;
    else if (n.type === 'stretch') { a.stretch = p.amount * t; a.most = p.most; a.always = p.always * t; } else if (n.type === 'bolt') a.bolt = t; else if (PAINT.has(n.type)) (a.paint ||= []).push(n.type === 'flare' ? flared(a.age * p.rate + random * 37, random, t) : t); else if (n.type === 'erode') a.erode = t;
    else if (n.type === 'pop') a.size *= Math.max(0.02, 1 - Math.exp(-p.speed * 1.6 * a.age) * Math.cos(2 * Math.PI * p.speed * a.age) * p.power * t - (a.age < 0.02 ? 0.5 * p.power * t : 0));
  }
}
