import { FORMAT } from './format.mjs';

export const spec = FORMAT.flow;
export const signal = type => spec.signals.includes(type);
export const emptyFlow = () => ({ version: 1, nodes: [], output: 'source' });
const builtins = new Set(['source', 'life', 'random', 'one']);
const object = value => value && typeof value === 'object' && !Array.isArray(value);
const requireFlow = (ok, words) => { if (!ok) throw new Error('Ноды частиц. ' + words); };

export function validateFlow(flow, mode) {
  requireFlow(['mesh3d', 'burst3d'].includes(mode), 'Выбери слой частиц.');
  requireFlow(object(flow) && Object.keys(flow).length === 3 && flow.version === 1 &&
    Array.isArray(flow.nodes) && flow.nodes.length <= spec.limit, 'Неверный граф или больше 24 нод.');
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
      requireFlow(Array.isArray(range) ? Number.isFinite(v) && range[0] <= v && v <= range[1] :
        typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v), 'Проверь параметр «' + k + '».');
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
  const motion = path.filter(n => !['color', 'size', 'opacity'].includes(n.type));
  const plan = { nodes, used, path, motion, tracks: [] };
  plans.set(flow, plan);
  return plan;
}

function control(nodes, id, life, random) {
  if (id === 'one') return 1;
  if (id === 'life') return life;
  if (id === 'random') return random;
  const n = nodes.get(id), p = n.params, v = control(nodes, n.drive, life, random);
  if (!n.enabled) return v;
  if (n.type === 'wave') return 0.5 - 0.5 * Math.cos(2 * Math.PI * (p.frequency * v + p.phase));
  return v < 0.5 ? p.start + (p.mid - p.start) * v * 2 : p.mid + (p.end - p.mid) * (v * 2 - 1);
}

// Replay from birth on a fixed clock, including the final fractional step. No dependence on FPS or scrub order.
export function applyFlow(flow, a, random, direction, speed, drag, gravity, x, y, z, index) {
  const { nodes, path, motion, tracks } = compileFlow(flow);
  for (const n of path) {
    const t = control(nodes, n.drive, a.age / a.life, random), p = n.params;
    if (n.type === 'size') a.size = Math.min(20, a.size * (p.start + (p.end - p.start) * t));
    if (n.type === 'opacity') a.alpha *= p.start + (p.end - p.start) * t;
    if (n.type === 'color') { a.gradient = p; a.mix = t; }
  }
  if (!motion.length) return;
  let vx = direction.x * speed, vy = direction.y * speed, vz = direction.z * speed;
  // Keep one particle's last whole step and 1/5 s checkpoints. Fractional samples never feed back.
  // Flow identity selects the immutable program. Re-seeding, moving or retuning invalidates the track.
  let track = tracks[index];
  if (!track || track.vx !== vx || track.vy !== vy || track.vz !== vz || track.y !== y ||
      track.random !== random || track.drag !== drag || track.gravity !== gravity || track.life !== a.life) {
    track = tracks[index] = { vx, vy, vz, y, random, drag, gravity, life:a.life, frames:[], last:0 };
  }
  const ox = x, oz = z, target = Math.floor(a.age * 60);
  x = z = 0;
  let start = Math.min(Math.floor(target / 12), track.frames.length) * 12;
  if (track.last > start && track.last <= target) start = track.last;
  if (start) [x, y, z, vx, vy, vz] = start === track.last ? track.state : track.frames[start / 12 - 1];
  for (let i = start; i < a.age * 60; i++) {
    const dt = i < target ? 1 / 60 : a.age - i / 60, time = i / 60 + dt / 2;
    const k = drag < 0.0001 ? dt : -Math.expm1(-drag * dt) / drag;
    const before = y;
    x += vx * k; z += vz * k;
    y += vy * k - gravity * (drag < 0.0001 ? dt * dt / 2 : (dt - k) / drag);
    vx *= 1 - drag * k; vz *= 1 - drag * k; vy = vy * (1 - drag * k) - gravity * k;
    for (const n of motion) {
      const v = control(nodes, n.drive, time / a.life, random), p = n.params, h = dt * v;
      const ax = vx, ay = vy, az = vz;
      if (n.type === 'wind') { vx += p.x * h; vy += p.y * h; vz += p.z * h; }
      if (n.type === 'gravity') vy -= p.g * h;
      if (n.type === 'vortex') {
        const c = Math.cos(p.speed * h), s = Math.sin(p.speed * h);
        vx = c * ax - s * az; vz = s * ax + c * az;
      }
      if (n.type === 'turbulence') {
        const phase = 2 * Math.PI * (p.frequency * time + random), f = h * p.power;
        vx += f * Math.sin(phase); vy += f * Math.cos(phase * 1.17); vz += f * Math.sin(phase * 0.79);
      }
      if (n.type === 'floor') {
        if (y < p.level && vy < 0 && before >= p.level - 1e-8) {
          y = p.level + (p.level - y) * p.bounce * v;
          vy *= -p.bounce * v; vx *= 1 - p.friction; vz *= 1 - p.friction;
        }
      } else {
        x += (vx - ax) * dt / 2; y += (vy - ay) * dt / 2; z += (vz - az) * dt / 2;
      }
    }
    if (i < target && ((i + 1) % 12 === 0 || i + 1 === target)) {
      track.last = i + 1;
      track.state = [x, y, z, vx, vy, vz];
      if (track.last % 12 === 0) track.frames[track.last / 12 - 1] = track.state;
    }
  }
  Object.assign(a, { x:x + ox, y, z:z + oz });
}
