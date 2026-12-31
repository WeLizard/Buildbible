// The round menu under the pointer: a press of the right button turns it out, then a sector is pressed; or hold Tab over
// the scene, move towards a tool and let go. The same menu opens by its button.
import { icon } from './icons.mjs';
const NS = 'http://www.w3.org/2000/svg';
const OUT = 118, IN = 40;

export class Pie {
  /** items(): [{ icon, title, on, run, off }] — read anew at every opening. */
  constructor(host, items) {
    this.host = host; this.items = items; this.node = null; this.pick = -1;
    this.move = ev => this.aim(ev.clientX, ev.clientY);
  }

  get isOpen() { return Boolean(this.node); }

  open(x, y, held = false) {
    this.close();
    this.list = this.items();
    if (!this.list.length) return;
    const box = this.host.getBoundingClientRect(), edge = OUT + 12;
    this.at = [Math.min(box.width - edge, Math.max(edge, x - box.left)), Math.min(box.height - edge, Math.max(edge, y - box.top))];
    this.held = held; this.pick = -1;
    const n = this.list.length, step = Math.PI * 2 / n;
    this.node = document.createElement('div');
    this.node.className = 'bn-pie';
    this.node.setAttribute('role', 'menu');
    this.node.style.transform = `translate(${this.at[0] - OUT}px, ${this.at[1] - OUT}px)`;
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', `${-OUT} ${-OUT} ${OUT * 2} ${OUT * 2}`);
    this.arcs = this.list.map((item, k) => {
      const a = -Math.PI / 2 + (k - 0.5) * step + 0.012, b = a + step - 0.024, p = (r, t) => `${(Math.cos(t) * r).toFixed(2)} ${(Math.sin(t) * r).toFixed(2)}`;
      const path = document.createElementNS(NS, 'path');
      path.setAttribute('d', `M${p(IN, a)}L${p(OUT, a)}A${OUT} ${OUT} 0 0 1 ${p(OUT, b)}L${p(IN, b)}A${IN} ${IN} 0 0 0 ${p(IN, a)}Z`);
      svg.appendChild(path);
      return path;
    });
    this.node.appendChild(svg);
    this.list.forEach((item, k) => {
      const t = -Math.PI / 2 + k * step, r = (OUT + IN) / 2 + 2, b = document.createElement('button');
      b.type = 'button'; b.setAttribute('role', 'menuitem'); b.disabled = Boolean(item.off);
      b.style.left = `${OUT + Math.cos(t) * r}px`; b.style.top = `${OUT + Math.sin(t) * r}px`;
      b.append(icon(item.icon, 20), Object.assign(document.createElement('span'), { textContent: item.title }));
      this.node.appendChild(b);
    });
    this.node.addEventListener('pointerup', ev => { if (ev.button === 2) return; this.aim(ev.clientX, ev.clientY); if (!this.held) this.take(); });
    this.host.appendChild(this.node);
    window.addEventListener('pointermove', this.move);
    this.away = ev => { if (this.node && !this.node.contains(ev.target)) this.close(); };
    setTimeout(() => window.addEventListener('pointerdown', this.away, true), 0);
    this.paint();
  }

  aim(x, y) {
    if (!this.node) return;
    const box = this.host.getBoundingClientRect(), dx = x - box.left - this.at[0], dy = y - box.top - this.at[1], n = this.list.length;
    this.pick = Math.hypot(dx, dy) < IN * 0.7 ? -1 : Math.round((Math.atan2(dy, dx) + Math.PI / 2 + Math.PI * 4) / (Math.PI * 2 / n)) % n;
    if (this.pick >= 0 && this.list[this.pick].off) this.pick = -1;
    this.paint();
  }

  paint() { this.arcs.forEach((p, k) => p.setAttribute('class', `${k === this.pick ? 'is-aim' : ''}${this.list[k].on ? ' is-on' : ''}${this.list[k].off ? ' is-off' : ''}`)); }

  take() { const item = this.list[this.pick]; this.close(); if (item) item.run(); }

  close() {
    if (!this.node) return;
    window.removeEventListener('pointermove', this.move);
    window.removeEventListener('pointerdown', this.away, true);
    this.node.remove(); this.node = null;
  }
}
