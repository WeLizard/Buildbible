// Weak perspective. Both the solver and the overlay work in full video coordinates (0..1).
function dot(p, axis) { return p.x * axis[0] + p.y * axis[1] + p.z * axis[2]; }

export function projectPoint(camera, xyz) {
  return {
    x: camera.cx + dot(xyz, camera.right) * camera.scale / camera.aspect,
    y: camera.cy - dot(xyz, camera.up) * camera.scale,
  };
}

// Rotate and scale around the pelvis, independent of the orbit camera in the stage.
export function videoCamera(origin, { x, y, yaw, scale, aspect }) {
  const phi = yaw * Math.PI / 180;
  const right = [Math.cos(phi), 0, -Math.sin(phi)], up = [0, 1, 0];
  return { right, up, scale, aspect,
    cx: x - dot(origin, right) * scale / aspect, cy: y + dot(origin, up) * scale };
}
