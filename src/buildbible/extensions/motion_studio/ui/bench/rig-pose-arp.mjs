// An exported Auto-Rig Pro mechanism contains the controls and the skin joints,
// but glTF does not run its constraints. Match the topology before offering a
// portable binding. These mappings describe the exported FK hierarchy, not the
// host's IK switches or the native joint-driver curves.
const SIDES = ['l', 'r'];
const SEGMENTS = {
  arm: [['arm', 'arm_stretch', 'upperarm'], ['forearm', 'forearm_stretch', 'forearm']],
  leg: [['thigh', 'thigh_stretch', 'thigh'], ['leg', 'leg_stretch', 'calf']],
};
const HELPERS = {
  arm: [['armpit', 'shoulder', 0], ['delt_front', 'shoulder', 0], ['delt_back', 'shoulder', 0],
    ['elbow_in', 0, 1], ['elbow_out', 0, 1], ['wrist', 1, 2]],
  leg: [['knee_in', 0, 1], ['knee_out', 0, 1]],
};

// Calibration transcribed from the native constraint inventory of one exact
// export. These are constraint influences, not ARP family defaults. The rig
// tag covers the hierarchy, local rest transforms and inverse bind matrices.
const CALIBRATION = {
  id: 'exported-arp-constraint-map-1',
  sha256: '35795f34ac6e85e48ec438fcf1c46ecdb47329a8b2a4b716239aaf1a55ff43d9',
  rig: 'rig-pose-1-d47e093703000393',
  twist: [0.1666666716337204, 0.5, 0.8333333134651184], // t035_twist
  helper: 0.5, // t035_half
  glute: 0.4000000059604645, // LD_GluteFollowThigh
};

function verifiedCalibration(rig, assetSha256, referenceSha256) {
  if (rig !== CALIBRATION.rig) return null;
  if (assetSha256 === CALIBRATION.sha256) return { ...CALIBRATION, source: 'asset' };
  // Only a restored snapshot with server-verified binding supplies a
  // reference. The candidate must still match the calibrated skeleton.
  if (/^[0-9a-f]{64}$/.test(assetSha256) && referenceSha256 === CALIBRATION.sha256) return { ...CALIBRATION, source: 'reference' };
  return null;
}

export function arpBinding(perf, descends, rig, { assetSha256, referenceSha256 }) {
  const bone = name => perf.byName.get(name) ?? -1;
  const hips = bone('c_root_master.x'), head = bone('c_head.x');
  const headBase = bone('head_scale_fix.x'), neck = bone('c_neck.x');
  if ([hips, head, headBase, neck].some(i => i < 0) || !descends(headBase, head)) return null;

  const limbs = {}, follows = [], fingers = { L: {}, R: {} };
  const calibration = verifiedCalibration(rig, assetSha256, referenceSha256);
  for (const side of SIDES) for (const kind of ['arm', 'leg']) {
    const of = name => bone(`${name}.${side}`), arm = kind === 'arm';
    const [upper, lower, end] = (arm ? ['arm', 'forearm', 'hand'] : ['c_thigh_fk', 'c_leg_fk', 'foot']).map(of);
    const control = of(arm ? 'c_hand_ik' : 'c_foot_ik');
    const pole = of(arm ? 'c_arms_pole' : 'c_leg_pole');
    if ([upper, lower, end, control, pole].some(i => i < 0) || !descends(upper, lower) || !descends(lower, end)) return null;
    const indices = [upper, lower, end], shoulder = of('c_shoulder');
    const twist = calibration ? SEGMENTS[kind].map(([, stretch, group], i) => ({ a: indices[i], b: indices[i + 1],
      carrier: of(stretch), swing: of(`cc_mch_swing_${group}`),
      joints: ['01', '02', '03'].map((n, k) => ({ index: of(`cc_twist_${group}_${n}`), share: calibration.twist[k] })),
    })) : [];
    const helpers = calibration ? HELPERS[kind].map(([name, a, b]) => ({ index: of(`cc_mch_hlp_${name}`),
      pivot: indices[b], a: a === 'shoulder' ? shoulder : indices[a], b: indices[b], share: calibration.helper })) : [];
    if (!arm) {
      follows.push([of('thigh'), upper], [of('leg'), lower]);
      if (calibration) helpers.push({ index: of('cc_butt_01'), pivot: of('root'), a: of('root'), b: upper, share: calibration.glute });
    }
    limbs[kind + side.toUpperCase()] = { kind, side: side.toUpperCase(), upper, lower, end,
      control, pole, stands: !arm, toe: arm ? -1 : of('toes_01'), twist, helpers };
    if (arm) for (const digit of ['thumb', 'index', 'middle', 'ring', 'pinky']) {
      const joints = [1, 2, 3].map(n => of(`c_${digit}${n}`));
      if (joints.every(i => i >= 0) && descends(end, joints[0]) && descends(joints[0], joints[1]) && descends(joints[1], joints[2])) {
        fingers[side.toUpperCase()][digit] = joints;
      }
    }
  }
  return { hips, head, headBase, neck, limbs, follows, fingers, calibration, kind: 'auto-rig-pro' };
}

export function applyArpBody(T, perf, profile, pose, calibrated) {
  const { follows, limbs } = profile;
  for (const [bone, source] of follows) if (bone >= 0) pose.follow(bone, source);
  if (!calibrated) return;
  for (const limb of Object.values(limbs)) {
    for (const { a, b, carrier, swing, joints } of limb.twist) {
      if (carrier >= 0) pose.follow(carrier, a);
      const sourceTurn = pose.delta(a);
      // Track the actual segment direction. Keep axial twist out of the
      // swing branch, then distribute it at the authored joint influences.
      const before = perf.restWorld[b].clone().sub(perf.restWorld[a]).normalize();
      const after = pose.at(b).sub(pose.at(a)).normalize();
      const upstream = pose.delta(perf.parentOf[a]);
      const turn = new T.Quaternion().setFromUnitVectors(before.applyQuaternion(upstream), after).multiply(upstream);
      if (swing >= 0) pose.follow(swing, a, turn, sourceTurn);
      for (const { index, share } of joints) if (index >= 0) pose.follow(index, a, turn.clone().slerp(sourceTurn, share), sourceTurn);
    }
    // Transport the authored helper planes. Native pose-driven translation
    // curves remain unavailable unless character rules supply them.
    for (const { index, pivot, a, b, share } of limb.helpers) if (index >= 0 && pivot >= 0 && a >= 0 && b >= 0) {
      pose.follow(index, pivot, pose.delta(a).slerp(pose.delta(b), share), pose.delta(a));
    }
  }
}
