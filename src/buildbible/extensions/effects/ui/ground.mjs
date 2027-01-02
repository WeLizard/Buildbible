// What the page shows behind the canvas, once more as a picture: the air is bent in the canvas, and the page under it cannot be. The same squares and
// lines as in effects.css and layout.css, point over point, so that nobody sees where one ends and the other begins.
const TILE = 28, NET = 32;

function paint(ctx, host, w, h) {
  const look = getComputedStyle(host), ink = name => look.getPropertyValue(name).trim(), is = name => host.classList.contains(`is-${name}`), fill = (style, ...at) => { ctx.fillStyle = style; ctx.fillRect(...at); };
  if (is('checker')) {
    fill('#1a242c', 0, 0, w, h); const half = TILE / 2;
    for (let y = 0; y < h; y += TILE) for (let x = 0; x < w; x += TILE) { fill('#25313a', x + half, y, half, half); ctx.fillRect(x, y + half, half, half); }
  } else if (is('dark')) {
    ctx.save(); ctx.translate(w / 2, h * 0.55); ctx.scale(w / 2 * Math.SQRT2, h * 0.55 * Math.SQRT2);
    const round = ctx.createRadialGradient(0, 0, 0, 0, 0, 1); round.addColorStop(0, ink('--sheet')); round.addColorStop(0.85, ink('--ink-deep'));
    fill(round, -2, -2, 4, 4); ctx.restore();
  } else fill(look.backgroundColor, 0, 0, w, h);
  if (!host.closest('.has-effect-grid') || host.closest('.is-by-camera')) return;
  const from = size => ((size - NET) / 2 % NET + NET) % NET - NET; ctx.fillStyle = is('light') ? '#64788732' : ink('--line-soft');
  for (let x = from(w); x < w; x += NET) ctx.fillRect(x, 0, 1, h);
  for (let y = from(h); y < h; y += NET) ctx.fillRect(0, y, w, 1);
}

/** ``picture(width, height)`` — what lies behind ``host`` in so many points, drawn anew when the page has changed it. */
export function groundOfPage(THREE, host) {
  let map = null, said = '';
  return {
    picture(width, height) {
      const { clientWidth: w, clientHeight: h } = host, now = [width, height, w, h, host.className, Boolean(host.closest('.has-effect-grid')), Boolean(host.closest('.is-by-camera'))].join('|');
      if (said === now) return map;
      said = now; map?.dispose();
      const flat = document.createElement('canvas'); flat.width = width; flat.height = height;
      const ctx = flat.getContext('2d'); ctx.scale(width / Math.max(1, w), height / Math.max(1, h)); paint(ctx, host, w, h);
      map = new THREE.CanvasTexture(flat); map.generateMipmaps = false; map.minFilter = THREE.LinearFilter; return map;
    },
    dispose() { map?.dispose(); map = null; said = ''; },
  };
}
