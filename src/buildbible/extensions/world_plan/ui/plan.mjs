// The plan of a house as the page reads it: the measured one with the changes over it, and what stands where. No page here, node tests import it.
import { boxOf, footprint, fromLine, inPolygon, round, turned, whole } from './geometry.mjs';
import { sides } from './rooms.mjs';

export const LISTS = ['levels', 'areas', 'links', 'windows', 'stairs', 'guards', 'paths', 'zones', 'points', 'bodies', 'blocks'];
export const LINKS = { door: 'Дверь', double: 'Двустворчатая дверь', sliding: 'Раздвижная дверь', arch: 'Проём без двери', gate: 'Калитка', roller: 'Подъёмные ворота', crawl: 'Лаз', climb_window: 'Окно, в которое лезут', open_zone: 'Переход без стены' };
export const ZONES = { keepclear: 'Держать свободным', hide: 'Укрытие', home: 'Чей-то дом', void: 'Пола нет', solid: 'Сплошное', path: 'Дорожка', landing: 'Площадка', steps: 'Ступени', ramp: 'Пандус', landscape: 'Зелень', shaft: 'Шахта', overhead: 'Высокий потолок', pit: 'Приямок', roof_low: 'Низкая крыша', dormer: 'Надстройка', bridge: 'Мостик' };
export const PATHS = { ordinary: 'Обычный путь', human: 'Путь человека', shaft: 'По шахте', climb: 'Лазание', roof: 'По крыше' };

/** What a record cannot do without: the same as ``plan.NEEDS`` of the server. A change of what the project has measured away lacks these and waits in the file. */
const NEEDS = { levels: ['name'], areas: ['level', 'polygon'], links: ['level', 'between', 'axis', 'at', 'along', 'width'], windows: ['level', 'axis', 'at', 'along', 'width'], stairs: ['levels', 'path'], guards: ['level', 'points'],
  paths: ['level', 'points'], zones: ['level', 'polygon'], bodies: ['height', 'width'], points: ['level', 'at'], blocks: ['size'] };
const CALLED = ['areas', 'bodies', 'points'];

/** The same as ``plan.merged`` of the server. */
export function merged(plan, changes) {
  const out = { ...plan };
  for (const name of LISTS) {
    const over = changes[name];
    if (!over) continue;
    const have = new Set((plan[name] || []).map(r => r.id));
    out[name] = (plan[name] || []).filter(r => !(r.id in over) || over[r.id]).map(r => (over[r.id] ? { ...r, ...over[r.id] } : r))
      .concat(Object.entries(over).filter(([id, v]) => v && !have.has(id) && NEEDS[name].every(k => k in v)).map(([id, v]) => ({ id, ...(CALLED.includes(name) ? { name: id } : {}), ...v })));
  }
  if (changes.levels) out.levels.sort((a, b) => (a.y === undefined) - (b.y === undefined) || (a.y ?? 0) - (b.y ?? 0));
  return out;
}

/** A changed field of a record goes over the measured one; what is the same as measured is not kept, and a record with nothing changed is none. */
export function patched(plan, changes, name, id, fields) {
  const own = plan[name]?.find(r => r.id === id), now = { ...(changes[name]?.[id] || {}), ...fields };
  if (own) for (const [k, v] of Object.entries(now)) if (JSON.stringify(v) === JSON.stringify(own[k])) delete now[k];
  return own && !Object.keys(now).length ? undefined : now;
}
export function freshId(plan, changes, name, start) {
  const used = new Set([...(plan[name] || []).map(r => r.id), ...Object.keys(changes[name] || {})]);
  let n = 1; while (used.has(`${start}${n}`)) n++;
  return `${start}${n}`;
}

// ---- where things are ----------------------------------------------------------------------------------------

export const levelOf = (plan, id) => plan.levels.find(l => l.id === id) || null;
export const roomsOf = (plan, level) => plan.areas.filter(r => r.level === level);
export const roomAt = (plan, level, x, z) => plan.areas.find(r => r.level === level && inPolygon(x, z, r.polygon)) || null;
export const floorAt = (plan, level, x, z) => roomAt(plan, level, x, z)?.y ?? levelOf(plan, level)?.y ?? 0;

/** The floor a height belongs to: the highest one not above it that has a room under the point, or simply the highest one. */
export function levelAt(plan, y, x, z) {
  const under = plan.levels.filter(l => (roomAt(plan, l.id, x, z)?.y ?? l.y ?? Infinity) <= y + .3), with_ = under.filter(l => roomAt(plan, l.id, x, z)), high = (a, b) => ((b.y ?? 1e9) > (a.y ?? 1e9) ? b : a);
  return (with_.length ? with_ : under).reduce((a, b) => (a ? high(a, b) : b), null)?.id || plan.levels[0]?.id || '';
}

/** The rooms an opening leads to; the ones of a yard by its door are of another floor, and a name that is no room stays as it was told. */
export function between(plan, o) {
  const level = levelOf(plan, o.level), wall = plan.wall, own = sides(roomsOf(plan, o.level), o, wall), near = plan.areas.filter(r => r.level !== o.level && level && Math.abs((r.y ?? levelOf(plan, r.level)?.y ?? 1e9) - level.y) < .6), other = sides(near, o, wall);
  return [0, 1].map(n => own[n] || other[n]);
}

export const centreOf = (thing, pose) => { const [dx, dz] = turned([thing.middle[0], thing.middle[2]], pose.yaw); return [pose.x + dx, pose.z + dz]; };
/** The outline of a thing of the plan at a pose. */
export const outlineOf = (thing, pose = thing) => footprint(...centreOf(thing, pose), thing.size[0], thing.size[2], pose.yaw);
export const topOf = (thing, pose = thing) => round(pose.y + thing.middle[1] + thing.size[1] / 2, 3);
export const overlaps = (a, b) => { const p = boxOf(a), q = boxOf(b); return p[0] < q[2] && q[0] < p[2] && p[1] < q[3] && q[1] < p[3]; };

/** What stands on a thing, and on that in its turn: it goes where the thing goes. */
export function carried(things, id) {
  const out = [], queue = [id];
  while (queue.length) { const on = queue.pop(); for (const t of things) if (t.on === on && !out.includes(t)) { out.push(t); queue.push(t.id); } }
  return out;
}
/** Where what stands on a thing comes to when the thing goes from one pose to another. */
export function along(pose, was, now) {
  const by = now.yaw - was.yaw, [dx, dz] = turned([pose.x - was.x, pose.z - was.z], by);
  return { x: round(now.x + dx, 3), y: round(pose.y + now.y - was.y, 3), z: round(now.z + dz, 3), yaw: round(whole(pose.yaw + by), 1) };
}

/** The lines of the steps of a stair, and its way up: from the points of its axis with their heights. */
export function stepsOf(stair) {
  const lines = [], { path } = stair, half = (stair.width || 1) / 2;
  for (let i = 0; i + 1 < path.length; i++) {
    const [ax, ay, az] = path[i], [bx, by, bz] = path[i + 1], far = Math.hypot(bx - ax, bz - az), rise = Math.abs(by - ay);
    if (rise < .05 || far < .05) continue;
    const n = Math.max(1, Math.round(rise / (stair.riser || .17))), nx = -(bz - az) / far * half, nz = (bx - ax) / far * half;
    for (let k = 0; k <= n; k++) { const t = k / n, x = ax + (bx - ax) * t, z = az + (bz - az) * t; lines.push([[x - nx, z - nz], [x + nx, z + nz]]); }
  }
  return lines;
}
export const nearLine = (points, x, z, reach) => fromLine(points, x, z) < reach;
