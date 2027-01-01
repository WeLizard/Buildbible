// Notes beside the figure with a thin line to the place they speak of. They stand in two columns to the sides of the
// body, over or under it where the sides are too narrow, never on it, and there are few of them: the chosen bone, what is held, what the check found on this frame.
const NS = 'http://www.w3.org/2000/svg';
const NARROW = 110;  // a note may grow as narrow as this to stay beside the figure

export class Calls {
  constructor(host) {
    this.host = host;
    this.box = document.createElement('div');
    this.box.className = 'bn-calls';
    this.svg = document.createElementNS(NS, 'svg');
    this.box.appendChild(this.svg);
    host.appendChild(this.box);
    this.nodes = new Map();
  }

  /** list: [{ id, at: [x, y], title, sub, tone, on }], in pixels of the host; free: { l, r, t, b } — where notes may stand. */
  show(list, free, body) {
    const seen = new Set(), sides = { L: [], R: [], over: [] }, from = free.notes ?? free.l;
    const middle = (body.l + body.r) / 2, end = y => (free.face && y > free.face.b + 6 ? free.face.r : free.r);  // under the window with the face the place is free again
    list.forEach(c => {
      seen.add(c.id);
      let n = this.nodes.get(c.id);
      if (!n) {
        const card = document.createElement(c.on ? 'button' : 'div');
        if (c.on) { card.type = 'button'; }
        card.append(document.createElement('b'), document.createElement('small'));
        const line = document.createElementNS(NS, 'polyline'), dot = document.createElementNS(NS, 'circle');
        dot.setAttribute('r', '3.5');
        this.svg.append(line, dot); this.box.appendChild(card);
        n = { card, line, dot }; this.nodes.set(c.id, n);
      }
      if (c.on) n.card.onclick = c.on;
      const key = `${c.tone}|${c.title}|${c.sub || ''}`;
      if (n.key !== key) {
        n.key = key;
        n.card.className = `bn-call is-${c.tone || 'plain'}`; n.line.setAttribute('class', `is-${c.tone || 'plain'}`); n.dot.setAttribute('class', `is-${c.tone || 'plain'}`);
        n.card.children[0].textContent = c.title; n.card.children[1].textContent = c.sub || ''; n.card.children[1].hidden = !c.sub;
        n.w = 0;
      }
      if (!n.w) { this.fit(n, 0, true); n.full = n.w; }
      // a note keeps its side until its place is clearly on the other one, or it would jump at every step
      if (!n.side || Math.abs(c.at[0] - middle) > 26) n.side = c.at[0] < middle ? 'L' : 'R';
      const room = { L: body.l - from - 34, R: end(c.at[1] - n.h / 2 - 14) - body.r - 34 }, other = n.side === 'L' ? 'R' : 'L';
      const on = room[n.side] >= n.full ? n.side : room[other] >= n.full ? other : 'over';
      if (on !== 'over') this.fit(n, 0);
      sides[on].push({ c, n, room, other });
    });
    this.nodes.forEach((n, id) => { if (!seen.has(id)) { n.card.remove(); n.line.remove(); n.dot.remove(); this.nodes.delete(id); } });
    // a heap that has no place of its own would lie on the figure: what can stand beside it in a narrower card does
    if (sides.over.reduce((s, r) => s + r.n.h + 6, 12) > Math.max(body.t - free.t, free.b - body.b)) {
      sides.over = sides.over.filter(r => {
        const on = [r.n.side, r.other].find(k => r.room[k] >= NARROW);
        if (on) { this.fit(r.n, 8 * Math.floor(r.room[on] / 8)); sides[on].push(r); }
        return !on;
      });
    }
    this.heap(sides.over, free, body);
    for (const side of ['L', 'R']) {
      const rows = sides[side].sort((a, b) => a.c.at[1] - b.c.at[1]);
      let y = free.t;
      const total = rows.reduce((s, r) => s + r.n.h + 8, 0);
      rows.forEach((r, k) => {
        const rest = rows.slice(k).reduce((s, x) => s + x.n.h + 8, 0);
        const want = Math.max(y, Math.min(r.c.at[1] - r.n.h / 2 - 14, free.b - rest));
        const x = side === 'L' ? Math.max(from, body.l - r.n.w - 34) : Math.min(end(want) - r.n.w, body.r + 34);
        // the card follows softly, its line shows the exact place
        r.n.x = r.n.x === undefined ? x : r.n.x + (x - r.n.x) * 0.25; r.n.y = r.n.y === undefined ? want : r.n.y + (want - r.n.y) * 0.25;
        r.n.card.style.transform = `translate(${r.n.x.toFixed(1)}px, ${r.n.y.toFixed(1)}px)`;
        const edge = side === 'L' ? r.n.x + r.n.w : r.n.x, mid = r.n.y + r.n.h / 2, knee = edge + (side === 'L' ? 14 : -14);
        r.n.line.setAttribute('points', `${edge.toFixed(1)},${mid.toFixed(1)} ${knee.toFixed(1)},${mid.toFixed(1)} ${r.c.at[0].toFixed(1)},${r.c.at[1].toFixed(1)}`);
        r.n.dot.setAttribute('cx', r.c.at[0].toFixed(1)); r.n.dot.setAttribute('cy', r.c.at[1].toFixed(1));
        y = want + r.n.h + 8;
      });
      if (total > free.b - free.t) rows.slice(4).forEach(r => { r.n.card.style.transform = 'translate(-999px, 0)'; });
    }
  }

  /** No wider than the place it stands in; 0 is as wide as it likes. */
  fit(n, most, anew = false) {
    if (!anew && n.most === most) return;
    n.most = most; n.card.style.maxWidth = most ? `${Math.round(most)}px` : '';
    n.w = n.card.offsetWidth; n.h = n.card.offsetHeight;
  }

  /** Where the sides leave no room: a heap over the figure, or under it when there is more place. */
  heap(rows, free, body) {
    const beside = free.face ? free.face.l - 6 - free.l : 0;  // what the window with the face leaves of the row
    rows.forEach(({ n }) => this.fit(n, beside >= 130 && n.full > beside ? beside : n.full > free.r - free.l ? free.r - free.l : 0));
    const high = rows.reduce((s, r) => s + r.n.h + 6, 0), above = body.t - free.t >= Math.min(high, free.b - body.b);
    let y = above ? Math.max(free.t, body.t - high - 12) : Math.min(free.b - high, body.b + 12);
    rows.sort((a, b) => a.c.at[1] - b.c.at[1]).forEach(({ c, n }) => {
      const last = free.face && y < free.face.b ? free.face.l - 6 : free.r;  // the window with the face stands there
      n.x = Math.min(Math.max(free.l, c.at[0] - n.w / 2), last - n.w); n.y = y;
      n.card.style.transform = `translate(${n.x.toFixed(1)}px, ${n.y.toFixed(1)}px)`;
      n.line.setAttribute('points', `${(n.x + n.w / 2).toFixed(1)},${(above ? y + n.h : y).toFixed(1)} ${c.at[0].toFixed(1)},${c.at[1].toFixed(1)}`);
      n.dot.setAttribute('cx', c.at[0].toFixed(1)); n.dot.setAttribute('cy', c.at[1].toFixed(1));
      y += n.h + 6;
    });
  }

  clear() { this.show([], { l: 0, r: 0, t: 0, b: 0 }, { l: 0, r: 0, t: 0, b: 0 }); }
}

/** Where a card of the size {w, h} stands beside a place {l, r, t, b} without covering it: to its right, to its left, over
 *  or under it. `parts` are the parts of the screen it may take, the first is the best one: only where the card would
 *  cover the place there it goes into the next. Where nothing fits it covers as little as it can. */
export function beside(place, { w, h }, parts, gap = 14) {
  const keep = (v, low, high) => Math.min(Math.max(low, v), Math.max(low, high));
  const ways = parts.flatMap(free => {
    const x = v => keep(v, free.l, free.r - w), y = v => keep(v, free.t, free.b - h), middle = (place.l + place.r - w) / 2;
    return [[x(place.r + gap), y(place.t - 10)], [x(place.l - gap - w), y(place.t - 10)], [x(middle), y(place.t - gap - h)], [x(middle), y(place.b + gap)]];
  });
  const over = ([a, b]) => Math.max(0, Math.min(a + w, place.r + 4) - Math.max(a, place.l - 4)) * Math.max(0, Math.min(b + h, place.b + 4) - Math.max(b, place.t - 4));
  const best = ways.reduce((one, two) => (over(two) < over(one) ? two : one));
  return { x: best[0], y: best[1] };
}
