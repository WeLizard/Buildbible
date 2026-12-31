// The folds of the skin for an engine: an ordinary normal map with all of them, masks of the eight places, a map of the
// sides, the rules by which the shapes of this very face call them, and a component of Unity that does it.
import { png, topDown, zip } from './files.mjs';
import { ZONES } from './wrinkles.mjs';
import { FOLDS_CODE, FOLDS_FILE, FOLDS_SHADER, FOLDS_SHADER_FILE } from './unityfolds.mjs';

export const SCHEMA = 'face-folds/v1';
const SIDES = ['Left', 'Right'], r4 = v => Math.round(v * 1e4) / 1e4;

/** Which shapes of this model fold each place: [{ id, title, map, channel, left: [{ shape, k }], right }]. */
export const rulesOf = shapesOf => ZONES.map(({ id, title, by }, z) => ({ id, title, map: (z >> 2) + 1, channel: 'rgba'[z & 3],
  ...Object.fromEntries(SIDES.map(side => [side.toLowerCase(), Object.entries(by).flatMap(([name, k]) => { const own = shapesOf(name)[0] || shapesOf(name + side)[0]; return own ? [{ shape: own, k }] : []; })])) }));

/** Bytes of the maps in the whole square of the texture. `out`: what `Wrinkles` keeps of its drawing, `from`: its side.
 *  `down`: the first row of the picture is v = 0, as in glTF; otherwise it is v = 1. */
export function paint(out, from, down) {
  const { data, side, box, metric, deep } = out, w = box[2] - box[0], h = box[3] - box[1], size = Math.min(4096, Math.max(1024, 2 ** Math.round(Math.log2(from / Math.max(w, h))))), n = size * size;
  const wrap = Math.floor(box[0]), wrapV = Math.floor(box[1]), dig = new Float32Array(n), masks = [new Uint8Array(n * 4), new Uint8Array(n * 4)], aside = new Uint8Array(n * 3), inside = from - 9;
  for (let k = 0; k < n; k += 1) aside[k * 3] = 128;  // off the face: neither side, no fold
  const x0 = Math.max(0, Math.floor((box[0] - wrap) * size) - 1), x1 = Math.min(size - 1, Math.ceil((box[2] - wrap) * size) + 1), y0 = Math.max(0, Math.floor((box[1] - wrapV) * size) - 1), y1 = Math.min(size - 1, Math.ceil((box[3] - wrapV) * size) + 1);
  const row = y => (down ? y : size - 1 - y), W = x1 - x0 + 1, H = y1 - y0 + 1, cover = Array.from({ length: 8 }, () => new Float32Array(W * H));
  for (let y = y0; y <= y1; y += 1) for (let x = x0; x <= x1; x += 1) {
    const u = ((x + 0.5) / size + wrap - box[0]) / w * inside + 4 - 0.5, v = ((y + 0.5) / size + wrapV - box[1]) / h * inside + 4 - 0.5, a = Math.floor(u), b = Math.floor(v), p = u - a, q = v - b, at = row(y) * size + x;
    if (a < 0 || b < 0 || a >= from - 1 || b >= from - 1) continue;
    const k = b * from + a, mix = (d, i, s) => (d[k * s + i] * (1 - p) + d[(k + 1) * s + i] * p) * (1 - q) + (d[(k + from) * s + i] * (1 - p) + d[(k + from + 1) * s + i] * p) * q;
    let sum = 0;
    for (let z = 0; z < 8; z += 1) { const g = mix(data[z >> 2], z & 3, 4); sum += g; cover[z][(y - y0) * W + x - x0] = Math.min(1, Math.abs(g) * 40); }
    dig[at] = sum;
    const s = Math.min(1, Math.max(0, (side[k] / 127 + 1) / 2));
    aside[at * 3] = Math.round(255 * s * s * (3 - 2 * s)); aside[at * 3 + 1] = Math.round(255 * Math.min(1, Math.max(0, -sum))); aside[at * 3 + 2] = 0;
  }
  const soft = Math.max(3, Math.round(size / 340));
  // All the folds are in one relief, so where two places meet a point belongs to the one whose fold it is: or the end of a
  // line of the forehead would come out together with the lines between the brows.
  const wide = cover.map(m => blur(m, W, H, soft));
  for (let y = 0; y < H; y += 1) for (let x = 0; x < W; x += 1) {
    const k = y * W + x, at = (row(y + y0) * size + x + x0) * 4, all = wide.reduce((s, m) => s + m[k] ** 4, 0);
    if (all > 0) wide.forEach((m, z) => { masks[z >> 2][at + (z & 3)] = Math.round(255 * Math.min(1, m[k] * 3) * m[k] ** 4 / all); });
  }
  // the slope of the skin: green looks up the picture, as in glTF and Unity
  const normal = new Uint8Array(n * 3), step = metric / size;
  for (let y = 0; y < size; y += 1) for (let x = 0; x < size; x += 1) {
    const k = y * size + x, dx = (dig[y * size + Math.min(size - 1, x + 1)] - dig[y * size + Math.max(0, x - 1)]) * deep / (2 * step), dy = (dig[Math.max(0, y - 1) * size + x] - dig[Math.min(size - 1, y + 1) * size + x]) * deep / (2 * step), l = Math.hypot(dx, dy, 1);
    normal[k * 3] = Math.round(127.5 - 127.5 * dx / l); normal[k * 3 + 1] = Math.round(127.5 - 127.5 * dy / l); normal[k * 3 + 2] = Math.round(127.5 + 127.5 / l);
  }
  return { size, normal, masks, aside };
}

/** A square mean of the radius `r`, along the rows and then along the columns. */
function blur(m, W, H, r) {
  const pass = (from, across, along, step, over) => {
    const to = new Float32Array(from.length);
    for (let j = 0; j < across; j += 1) { let s = 0; const at = i => from[j * over + i * step]; for (let i = -r; i < along; i += 1) { if (i + r < along) s += at(i + r); if (i - r - 1 >= 0) s -= at(i - r - 1); if (i >= 0) to[j * over + i * step] = s / (2 * r + 1); } }
    return to;
  };
  return pass(pass(m, H, W, 1, W), W, H, W, 1);
}

/** Everything in one archive. A figure whose folds are not drawn yet gets them drawn for this. `file`: the name of the
 *  model's file — by it, and not by a picture that may be missing, the maps know which way is up. */
export async function foldFiles(perf, file, stem) {
  if (!perf.wrinkles?.ok) throw new Error('на этом лице морщины не нарисовать');
  const skins = [...new Map(perf.wrinkles.patched.map(p => [p.mesh, p])).values()], list = [], rules = rulesOf(name => perf.shapesOf(name).map(s => Object.keys(s.mesh.morphTargetDictionary).find(k => s.mesh.morphTargetDictionary[k] === s.index)));
  for (const [i, { mesh, m, out }] of skins.entries()) {
    const at = skins.length > 1 ? `${stem}-${i + 1}` : stem, from = Math.sqrt(out.side.length), { size, normal, masks, aside } = paint(out, from, topDown(file));
    const [a, b, c, d] = await Promise.all([png(normal, size, size, 3), png(masks[0], size, size, 4), png(masks[1], size, size, 4), png(aside, size, size, 3)]);
    list.push({ name: `${at}-folds-normal.png`, body: a }, { name: `${at}-folds-places-1.png`, body: b }, { name: `${at}-folds-places-2.png`, body: c }, { name: `${at}-folds-side.png`, body: d },
      { name: `${at}.folds.json`, body: JSON.stringify({ schema: SCHEMA, mesh: mesh.name, material: m.name, size, mirrored: out.mirrored, from: 0.08, width: r4(out.metric), places: rules }, null, 1) });
  }
  list.push({ name: FOLDS_FILE, body: FOLDS_CODE }, { name: FOLDS_SHADER_FILE, body: FOLDS_SHADER }, { name: 'ПРОЧТИ.txt', body: HOW });
  return [new File([await zip(list)], `${stem}-folds.zip`, { type: 'application/zip' })];
}

const HOW = `Морщины лица для игры

normal    карта нормалей со всеми складками сразу (зелёный канал вверх, как в Unity и glTF)
places-1  маски мест: R лоб, G между бровей, B спинка носа, A углы глаз
places-2  маски мест: R складка щеки, G вокруг губ, B подбородок, A под углами рта
side      R: левая половина лица белая, правая чёрная; G: дно складок, чтобы притемнить кожу
folds.json  какие формы лица включают каждое место и насколько

Сила места: сумма (форма × k), от неё отнять from, разделить на (1 − from), сгладить smoothstep. Левая и правая половина считаются отдельно.
Если в folds.json стоит "mirrored": true, половины лица лежат в развёртке друг на друге: складки пойдут по обеим сразу.

Unity (Built-in и URP)
1. Положите все файлы в одну папку проекта.
2. У карт places и side снимите sRGB, у normal поставьте тип Normal map.
3. Добавьте ${FOLDS_FILE} на объект лица (Skinned Mesh Renderer) и дайте ему folds.json и четыре карты.
Складки лягут поверх вашего материала, сам материал не меняется.
`;
