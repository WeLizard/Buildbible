// The weight on the scene: the ball is the middle of the mass, the field on the floor is what the figure stands on, the
// mark on the floor — where it presses. In a jump the arc it should fly along is drawn beside the way it goes.
const COLOUR = { ball: 0xf6b64c, field: 0x57d490, bad: 0xff6b5e, way: 0xf6b64c, arc: 0x86cdf6 };

export class WeightShow {
  constructor(T, perf) {
    this.T = T; this.perf = perf; this.scales = perf.scales; this.group = new T.Group(); this.flight = null;
    const h = perf.height, flat = (color, opacity) => new T.MeshBasicMaterial({ color, transparent: true, opacity, depthTest: false, depthWrite: false, side: T.DoubleSide });
    const line = color => new T.Line(new T.BufferGeometry(), new T.LineBasicMaterial({ color, depthTest: false, transparent: true }));
    this.ball = new T.Mesh(new T.SphereGeometry(0.022 * h, 20, 14), flat(COLOUR.ball, 0.95));
    this.spot = new T.Mesh(new T.RingGeometry(0.012 * h, 0.02 * h, 28).rotateX(-Math.PI / 2), flat(COLOUR.field, 1));
    this.field = new T.Mesh(new T.BufferGeometry(), flat(COLOUR.field, 0.24));
    this.rim = line(COLOUR.field); this.drop = line(COLOUR.ball); this.way = line(COLOUR.way); this.arc = line(COLOUR.arc);
    this.parts = [this.field, this.rim, this.drop, this.way, this.arc, this.spot, this.ball];
    this.parts.forEach((o, k) => { o.renderOrder = 5 + k * 0.1; o.frustumCulled = false; });
    this.group.add(...this.parts);
  }

  /** The figure stands in its pose already; `weight` is what the check has told, `f` — the frame on the screen. */
  draw(weight, f) {
    if (!this.scales) return;
    const { T } = this, { mass, feet } = this.scales.now(), y = 0.003 * this.perf.height, row = weight?.rows[f];
    const set = (o, list) => {
      const said = list.flat();
      if (o.userData.said?.length === said.length && said.every((x, k) => x === o.userData.said[k])) return;   // a figure that stands still gives the window nothing to draw anew
      o.userData.said = said; o.geometry.dispose(); o.geometry = new T.BufferGeometry().setFromPoints(list.map(p => new T.Vector3(...p)));
    };
    const press = row?.press || (row?.flies ? null : [mass[0], mass[2]]), bad = row ? Math.hypot(...row.out) > 0.06 * this.perf.height : false;
    this.ball.position.set(...mass);
    this.spot.visible = Boolean(press) && !row?.flies;
    if (press) this.spot.position.set(press[0], y * 2, press[1]);
    set(this.drop, [mass, press && !row?.flies ? [press[0], y, press[1]] : [mass[0], y, mass[2]]]);
    this.field.visible = this.rim.visible = feet.length > 2 && !row?.flies;
    if (this.field.visible) {
      set(this.field, feet.slice(1, -1).flatMap((p, k) => [feet[0], p, feet[k + 2]]).map(p => [p[0], y, p[1]]));
      set(this.rim, [...feet, feet[0]].map(p => [p[0], y, p[1]]));
    }
    for (const m of [this.spot.material, this.field.material, this.rim.material]) m.color.setHex(bad ? COLOUR.bad : COLOUR.field);
    const flight = weight?.flights.find(x => f >= x.a && f <= x.b) || null;
    this.way.visible = this.arc.visible = Boolean(flight);
    if (flight && flight !== this.flight) {
      const { a, b, fall } = flight, { rows } = weight, long = b - a, from = rows[a].mass, to = rows[b].mass, fps = long / (flight.to - flight.from), g = flight.hangs ? 9.81 : fall;
      set(this.way, rows.slice(a, b + 1).map(r => r.mass));
      set(this.arc, Array.from({ length: long + 1 }, (_, k) => from.map((v, c) => v + (to[c] - v) * k / long + (c === 1 ? 0.5 * g * k * (long - k) / fps / fps : 0))));
    }
    this.flight = flight;
  }

  dispose() { this.group.removeFromParent(); this.parts.forEach(o => { o.geometry.dispose(); o.material.dispose(); }); }
}
