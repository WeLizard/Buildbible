// A shared orthographic view of three poses on the same performer. The scene camera stays put.
import { projectPoint, videoCamera } from './point-camera.mjs';

export function sampleFigure(perf, doc, sources, time, donor = false) {
  const autos = perf.autos;
  try {
    if (donor) perf.autos = null;
    perf.pose(time, doc, sources, false, false);
  } finally { perf.autos = autos; }
  const { bones, rig, T } = perf;
  const point = i => bones[i]?.getWorldPosition(new T.Vector3());
  const head = rig.parts.find(p => p.id === 'head')?.bones || [];
  const torso = rig.parts.find(p => p.id === 'torso')?.bones || [];
  const limbs = Object.entries(rig.limbs).filter(([, l]) => l && bones[l.upper] && bones[l.lower] && bones[l.end])
    .map(([id, l]) => ({ id, leg: l.kind === 'leg', upper: point(l.upper), lower: point(l.lower), end: point(l.end), toe: point(l.toe) }));
  const hips = point(rig.hips);
  if (!hips || !limbs.length) throw new Error('Для схемы позы нужен скелет с тазом и конечностями');
  const top = point(head[0]) || point(torso.at(-1)) || hips;
  return { hips, top, head: point(head.find(i => /^head$/i.test(bones[i].name)) ?? head[1] ?? head[0]), limbs };
}

const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
function lengthen(a, b, d) {
  const scale = d / (Math.hypot(b[0] - a[0], b[1] - a[1]) || 1);
  return [b[0] + (b[0] - a[0]) * scale, b[1] + (b[1] - a[1]) * scale];
}

/** Return the very camera used for drawing: handles and the IK solver must share one plane. */
export function drawFigure(canvas, figure, { yaw, height, ink, editable = false, marks = [] }) {
  const { width: w, height: h } = canvas, ctx = canvas.getContext('2d');
  // A horizontal kick needs the same room as a vertical one, including the toe.
  const scale = 0.80 * Math.min(1, w / h) / height;
  const camera = videoCamera(figure.hips, { x: 0.5, y: 0.53, yaw, aspect: w / h, scale });
  const px = v => [v.x * w, v.y * h], at = v => px(projectPoint(camera, v));
  const line = (a, b, thickness, color) => {
    ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b);
    ctx.strokeStyle = color; ctx.lineWidth = thickness; ctx.stroke();
  };
  const dot = (p, r, color) => {
    ctx.beginPath(); ctx.arc(...p, r, 0, Math.PI * 2); ctx.fillStyle = color; ctx.fill();
  };
  const joints = [], dark = '#111d25', shadow = '#071521c9';
  ctx.clearRect(0, 0, w, h);
  ctx.lineCap = 'round';
  const pelvis = at(figure.hips), chest = at(figure.top);
  ctx.setLineDash([6, 8]);
  line([pelvis[0], 16], [pelvis[0], h - 16], 1.5, '#accad255');
  line([12, pelvis[1]], [w - 12, pelvis[1]], 1.5, '#accad255');
  ctx.setLineDash([]);
  const depth = v => -camera.right[2] * v.x + camera.right[0] * v.z;
  const body = () => {
    const waist = mid(pelvis, chest), rib = mid(waist, chest);
    line(pelvis, chest, 53, shadow); line(pelvis, waist, 46, ink);
    line(waist, rib, 48, ink); line(rib, chest, 62, ink);
    line(pelvis, chest, 3, '#13293670');
    if (figure.head) {
      const centre = lengthen(chest, at(figure.head), 11);
      line(chest, centre, 19, ink);
      dot(centre, 30, shadow); dot(centre, 26, '#e1eaec');
    }
  };
  const drawLimb = l => {
    const a = at(l.upper), b = at(l.lower), c = at(l.end);
    const color = l.leg ? ink : '#d1dfe5', wide = l.leg ? 32 : 21;
    const hand = l.toe ? at(l.toe) : lengthen(b, c, l.leg ? 18 : 13);
    line(a, b, wide + 5, shadow); line(b, c, wide, shadow);
    line(l.leg ? pelvis : chest, a, wide, color);
    line(a, b, wide, color); line(b, c, wide - 5, color); line(c, hand, wide - 6, color);
    dot(a, 5, dark);
    for (const joint of ['lower', 'end']) {
      const pos = projectPoint(camera, l[joint]);
      joints.push({ limb: l.id, joint, ...pos });
    }
  };
  const pieces = figure.limbs.map(l => ({ z: depth(l.lower), draw: () => drawLimb(l) }));
  pieces.push({ z: depth(figure.hips), draw: body });
  pieces.sort((a, b) => a.z - b.z).forEach(item => item.draw());
  for (const j of joints) {
    dot(px(j), editable ? 10 : 6, dark);
    dot(px(j), editable ? 6 : 3, editable ? '#ffca76' : '#f7fbfa');
  }
  for (const mark of marks) {
    const joint = joints.find(j => j.limb === mark.limb && j.joint === mark.joint);
    if (!joint) continue;
    line(px(joint), px(mark), 2, '#ff997c');
    ctx.beginPath(); ctx.arc(...px(mark), 12, 0, 2 * Math.PI);
    ctx.strokeStyle = '#ff997c'; ctx.lineWidth = 3; ctx.stroke();
  }
  return { camera, joints };
}
