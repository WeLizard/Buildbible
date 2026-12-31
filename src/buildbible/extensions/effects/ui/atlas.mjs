// Atlas frame coordinates and sample times are shared by the PNG writer and its JSON.
export const ramps = {
  original: ['Исходные цвета'],
  fire: ['Жар', '#481638', '#a42a36', '#f35723', '#ffb431', '#ffed90', '#fffce1'],
  ice: ['Иней', '#181a49', '#30448c', '#348cbe', '#60cadd', '#bef8f2', '#f4ffff'],
  spell: ['Магия', '#241735', '#542b89', '#a255cf', '#eb88da', '#ffceb7', '#fffbe3'],
  ash: ['Дым', '#1d2130', '#384255', '#606c78', '#93a3a8', '#c4cece', '#eff3e8'],
};
export function settings(stage) {
  const p = stage?.pixel;
  if (p === undefined) return null;
  if (!p || ![32, 64, 96, 128, 256].includes(p.height) || !Object.hasOwn(ramps, p.palette) || typeof p.palette !== 'string')
    throw new Error('Проверьте размер и палитру пиксельного эффекта');
  return p;
}

const colors = Object.fromEntries(Object.entries(ramps).map(([id, [, ...hex]]) => [id, hex.map(h => parseInt(h.slice(1), 16))]));
export function applyRamp(data, palette) {
  const ramp = colors[palette];
  if (!ramp.length) return;
  for (let i = 0; i < data.length; i += 4) {
    if (!data[i + 3]) continue;
    const value = (54 * data[i] + 183 * data[i + 1] + 19 * data[i + 2]) / 65280;
    const rgb = ramp[Math.round(value * (ramp.length - 1))];
    data[i] = rgb >> 16; data[i + 1] = (rgb >> 8) & 255; data[i + 2] = rgb & 255;
  }
}

export function sheetPlan(duration, fps, width, height) {
  if (![6, 12, 24, 30, 60].includes(fps) || !(duration > 0 && duration <= 30) ||
      ![width, height].every(n => Number.isInteger(n) && n > 0 && n <= 4096)) throw new Error('Недопустимый размер или частота кадров');
  const count = Math.ceil(duration * fps - 1e-9);
  const columns = Math.min(count, Math.floor(4096 / width), Math.ceil(Math.sqrt(count * height / width)));
  const rows = Math.ceil(count / columns);
  if (rows * height > 4096 || count > 480) throw new Error('Атлас слишком большой. Уменьшите размер кадра или частоту.');
  const frames = Array.from({ length: count }, (_, i) => ({
    frame: { x: i % columns * width, y: Math.floor(i / columns) * height, w: width, h: height },
    duration: Math.round(Math.min(duration, (i + 1) / fps) * 1000) - Math.round(i / fps * 1000),
  }));
  return { frames, meta: { image: 'atlas.png', size: { w: columns * width, h: rows * height }, fps, columns, duration } };
}
