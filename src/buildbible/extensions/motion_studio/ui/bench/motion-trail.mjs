// The same joint as the yellow handle, sampled on the clock of the editable clip.
// Picking is in screen pixels so it works just as well in a distant or orthographic view.
export class MotionTrail {
  constructor(T) {
    this.T = T;
    this.group = new T.Group();
    this.group.visible = false;
    const style = { transparent: true, depthTest: false, depthWrite: false };
    const stroke = (color, opacity) => new T.Line(new T.BufferGeometry(), new T.LineBasicMaterial({ ...style, color, opacity }));
    this.line = stroke(0xffbf55, 0.9);
    this.focus = stroke(0x68f5e1, 1);
    this.dots = new T.Points(new T.BufferGeometry(), new T.PointsMaterial({ ...style, color: 0xffe6a8, size: 4, sizeAttenuation: false }));
    this.ends = new T.Points(new T.BufferGeometry(), new T.PointsMaterial({ ...style, color: 0x61e5d6, size: 8, sizeAttenuation: false }));
    [this.line, this.focus, this.dots, this.ends].forEach((part, i) => {
      part.renderOrder = 8 + i / 10;
      part.frustumCulled = false;
      this.group.add(part);
    });
  }

  sample(points, fps) {
    this.fps = fps;
    this.points = points;
    this.group.visible = points.length > 0;
    this.limits = '';
    for (const part of [this.line, this.dots, this.focus]) {
      part.geometry.dispose();
      part.geometry = new this.T.BufferGeometry().setFromPoints(points);
    }
    this.range(null);
  }

  range(span) {
    if (!this.group.visible) return;
    const first = span ? Math.max(0, Math.round(span[0] * this.fps)) : 0;
    const last = span ? Math.min(this.points.length - 1, Math.round(span[1] * this.fps)) : 0;
    const key = first + '/' + last;
    if (key === this.limits) return;
    this.limits = key;
    const selected = last > first;
    this.focus.visible = this.ends.visible = selected;
    this.line.material.opacity = selected ? 0.14 : 0.9;
    this.dots.material.color.setHex(selected ? 0xbafff3 : 0xffe6a8);
    this.dots.geometry.setDrawRange(selected ? first : 0, selected ? last - first + 1 : this.points.length);
    if (!selected) return;
    this.focus.geometry.setDrawRange(first, last - first + 1);
    this.ends.geometry.dispose();
    this.ends.geometry = new this.T.BufferGeometry().setFromPoints([this.points[first], this.points[last]]);
  }

  pick(camera, p, rect, now) {
    if (!this.group.visible) return null;
    const spot = new this.T.Vector3();
    let best = null, distance = 8;
    const { start, count } = this.dots.geometry.drawRange;
    for (let frame = start; frame < start + count; frame += 1) {
      spot.copy(this.points[frame]).project(camera);
      if (Math.abs(spot.z) > 1 || Math.abs(spot.x) > 1 || Math.abs(spot.y) > 1) continue;
      const d = Math.hypot((spot.x - p.x) * rect.width / 2, (spot.y - p.y) * rect.height / 2);
      const time = frame / this.fps;
      if (d < distance || (d === distance && best !== null && Math.abs(time - now) < Math.abs(best - now))) {
        distance = d;
        best = time;
      }
    }
    return best;
  }

  dispose() {
    this.group.removeFromParent();
    for (const part of this.group.children) { part.geometry.dispose(); part.material.dispose(); }
  }
}
