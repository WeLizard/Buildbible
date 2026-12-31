// The sheet of a look as one picture: what an artist or a modeller is sent. ``layOut`` counts the places, ``drawSheet`` paints them.
const W = 2000, EDGE = 60, GAP = 24, HEAD = 58, SAID = 46;

/** The places of everything on a sheet: ``{height, heads: [{title, y}], cells: [{x, y, w, h, item}]}``. ``groups``: ``[{title, tall, items}]``;
 *  a group of the views (``tall``) stands in one row and higher than the others, those go five in a row. */
export function layOut(groups, top = 0) {
  const heads = [], cells = [];
  let y = top;
  for (const g of groups.filter(x => x.items.length)) {
    heads.push({ title: g.title, y });
    y += HEAD;
    const row = g.tall ? g.items.length : Math.max(3, Math.min(5, g.items.length)), w = (W - 2 * EDGE - GAP * (row - 1)) / row, h = g.tall ? Math.min(900, w * 1.5) : Math.min(420, w);
    g.items.forEach((item, i) => cells.push({ x: EDGE + (i % row) * (w + GAP), y: y + Math.floor(i / row) * (h + SAID + GAP), w, h, item }));
    y += Math.ceil(g.items.length / row) * (h + SAID + GAP) + GAP;
  }
  return { height: y + EDGE - GAP, heads, cells };
}

/** The text in lines no wider than ``wide``; ``measure(text)`` tells how wide it is. */
export function inLines(text, wide, measure) {
  const out = [];
  for (const word of String(text).split(/\s+/).filter(Boolean)) {
    const longer = out.length ? `${out.at(-1)} ${word}` : word;
    if (out.length && measure(longer) <= wide) out[out.length - 1] = longer; else out.push(word);
  }
  return out;
}

const picture = src => new Promise(done => { const img = new Image(); img.onload = () => done(img); img.onerror = () => done(null); img.src = src; });

/** ``{title, under, colours: [[r, g, b]], groups: [{title, tall, items: [{title, src, say, note}]}]}`` → a PNG as a file. */
export async function drawSheet({ title, under = '', colours = [], groups }) {
  const top = EDGE + 74 + (under ? 40 : 0) + 30, { height, heads, cells } = layOut(groups, top), canvas = Object.assign(document.createElement('canvas'), { width: W, height }), pen = canvas.getContext('2d');
  const font = (size, weight = 400) => { pen.font = `${weight} ${size}px ${getComputedStyle(document.body).fontFamily}`; }, wide = t => pen.measureText(t).width;
  const line = (text, x, y, most) => { let t = String(text); while (t.length > 1 && wide(t) > most) t = `${t.slice(0, -2).trimEnd()}…`; pen.fillText(t, x, y); };
  Object.assign(pen, { fillStyle: '#ffffff', textBaseline: 'top' }); pen.fillRect(0, 0, W, height);
  pen.fillStyle = '#1b2329'; font(56, 700); line(title, EDGE, EDGE, W - 2 * EDGE - colours.length * 74 - 40);
  if (under) { pen.fillStyle = '#5b6770'; font(28); line(under, EDGE, EDGE + 72, W - 2 * EDGE); }
  colours.forEach((c, i) => { pen.fillStyle = `rgb(${c.join(',')})`; pen.beginPath(); pen.arc(W - EDGE - 30 - (colours.length - 1 - i) * 74, EDGE + 32, 30, 0, 7); pen.fill(); pen.strokeStyle = '#c9d0d5'; pen.lineWidth = 2; pen.stroke(); });
  for (const h of heads) { pen.fillStyle = '#1b2329'; font(34, 600); line(h.title, EDGE, h.y, W - 2 * EDGE); }
  const shown = await Promise.all(cells.map(c => (c.item.src ? picture(c.item.src) : null)));
  cells.forEach(({ x, y, w, h, item }, i) => {
    const img = shown[i];
    pen.setLineDash(img ? [] : [12, 9]); pen.strokeStyle = '#c9d0d5'; pen.lineWidth = 2; pen.strokeRect(x, y, w, h); pen.setLineDash([]);
    if (img) { const k = Math.min(w / img.naturalWidth, h / img.naturalHeight), a = img.naturalWidth * k, b = img.naturalHeight * k; pen.drawImage(img, x + (w - a) / 2, y + (h - b) / 2, a, b); }
    else { pen.fillStyle = '#5b6770'; font(24); inLines(item.say || 'Ещё не нарисовано', w - 48, wide).slice(0, Math.floor((h - 48) / 34)).forEach((t, n) => pen.fillText(t, x + 24, y + 24 + n * 34)); }
    pen.fillStyle = '#1b2329'; font(26, 600); line(item.title, x, y + h + 10, w);
    if (item.note) { const at = Math.min(w, wide(item.title) + 16); pen.fillStyle = '#a05a00'; font(24); line(item.note, x + at, y + h + 11, w - at); }
  });
  return new Promise((done, failed) => canvas.toBlob(b => (b ? done(b) : failed(new Error('браузер не собрал картинку'))), 'image/png'));
}
