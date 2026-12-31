// Measurements of the final sampled movement. Heights are relative to each bone's fifth percentile,
// as in the retarget review. Frame numbers are zero-based, on the film's timeline.
const JOINTS = {
  hip: 'таз', head: 'голова', footL: 'левая стопа', footR: 'правая стопа', handL: 'левая кисть',
  handR: 'правая кисть', kneeL: 'левое колено', kneeR: 'правое колено',
};
const PLANTED_M = 0.02, AIRBORNE_M = 0.03, WATCH_SLIDE_M = 0.03;
const point = p => Array.isArray(p) && p.length === 3 && [p[0], p[1], p[2]].every(Number.isFinite) ? p : null;
const xyDistance = (a, b) => Math.hypot(b[0] - a[0], b[2] - a[2]);

function rounded(value, digits = 2) {
  return Number.isFinite(value) ? Number(value.toFixed(digits)) : null;
}
function percentile(values, ratio) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = (sorted.length - 1) * ratio, lo = Math.floor(index), hi = Math.ceil(index);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (index - lo);
}
function averagedStep(tracks, frame) {
  let x = 0, z = 0, count = 0;
  for (const track of tracks) {
    const a = track[frame - 1], b = track[frame];
    if (!a || !b) continue;
    x += b[0] - a[0]; z += b[2] - a[2]; count++;
  }
  return count ? Math.hypot(x / count, z / count) : null;
}
function foot(tracks, fps) {
  const floors = tracks.map(track => percentile(track.filter(Boolean).map(p => p[1]), 0.05));
  const low = tracks[0].map((_, i) => {
    const heights = tracks.flatMap((track, j) => track[i] ? [track[i][1] - floors[j]] : []);
    return heights.length ? Math.min(...heights) : null;
  });
  const planted = low.map(value => value !== null && value < PLANTED_M);
  const observed = low.filter(value => value !== null).length;
  if (!observed) return { low, readings: null, sus: [] };
  const runs = [];
  let distance = 0, peak = 0, peakFrame = null, run = null;
  const finish = () => {
    if (run && run.to - run.from >= 2 && run.distance > WATCH_SLIDE_M) runs.push(run);
    run = null;
  };
  for (let frame = 0; frame < planted.length; frame++) {
    if (!planted[frame]) { finish(); continue; }
    const step = frame > 0 && planted[frame - 1] ? averagedStep(tracks, frame) : null;
    if (step === null) { finish(); run = { from: frame, to: frame, distance: 0 }; continue; }
    run.to = frame; run.distance += step; distance += step;
    if (step > peak) { peak = step; peakFrame = frame; }
  }
  finish();
  return { low, sus: runs, readings: {
    observed_frames: observed,
    planted_fraction: rounded(planted.filter(Boolean).length / observed, 3),
    slide_total_cm: rounded(distance * 100, 1),
    worst_speed_cm_s: rounded(peak * 100 * fps, 1),
    worst_frame: peakFrame,
    worst_at_s: peakFrame === null ? null : rounded(peakFrame / fps, 3),
    runs_over_3cm: runs.map(({ from, to, distance }) => ({
      from_frame: from, to_frame: to, from_s: rounded(from / fps, 3), to_s: rounded(to / fps, 3),
      slide_cm: rounded(distance * 100, 1),
    })),
  } };
}

function hipTravel(track) {
  let first = null, last = null, min = Infinity, max = -Infinity, path = 0, segments = 0;
  for (const [i, p] of track.entries()) {
    if (!p) continue;
    if (!first) first = p;
    last = p; min = Math.min(min, p[1]); max = Math.max(max, p[1]);
    if (i > 0 && track[i - 1]) { path += xyDistance(track[i - 1], p); segments++; }
  }
  return first ? {
    height_min_m: rounded(min, 3), height_max_m: rounded(max, 3), height_range_m: rounded(max - min, 3),
    travel_m: rounded(xyDistance(first, last), 3), path_m: rounded(path, 3), observed_steps: segments,
  } : null;
}

function joint(track, fps) {
  const diffs = [], steps = [];
  let peak = -1, peakFrame = null, maxJitterFrame = null, maxJitter = -1;
  for (let i = 1; i < track.length - 1; i++) {
    const a = track[i - 1], b = track[i], c = track[i + 1];
    if (!a || !b || !c) continue;
    const delta = b.map((coordinate, j) => (c[j] - coordinate) - (coordinate - a[j]));
    const jitter = Math.hypot(...delta) * 100;
    diffs.push(jitter);
    if (jitter > maxJitter) { maxJitter = jitter; maxJitterFrame = i; }
    const speed = Math.hypot(...c.map((v, j) => v - a[j])) * 50;
    if (speed > peak) { peak = speed; peakFrame = i; }
  }
  const median = percentile(diffs, 0.5);
  for (let i = 1; i < track.length; i++) {
    const a = track[i - 1], b = track[i];
    steps[i] = a && b ? Math.hypot(...b.map((v, j) => v - a[j])) : null;
  }
  // An isolated displacement stands out against both adjacent steps. Smooth jumps and fast
  // sequences keep their raw measurements, but generate no diagnostic merely for leaving the floor.
  const spikes = [];
  for (let i = 2; i < track.length - 1; i++) {
    const [before, step, after, later] = steps.slice(i - 1, i + 3);
    const floor = Math.max(0.06, 3 / fps), reversal = after > floor && later != null && after > 3 * later;
    if (before == null || after == null || step == null) continue;
    if (step > Math.max(floor, 3 * before) && (step > 3 * after || reversal)) spikes.push([i, step]);
  }
  return { readings: {
    central_samples: diffs.length,
    jitter_median_cm_frame2: median === null ? null : rounded(median),
    jitter_p95_cm_frame2: diffs.length ? rounded(percentile(diffs, 0.95)) : null,
    max_jitter_frame: maxJitterFrame,
    peak_speed_cm_frame: peakFrame === null ? null : rounded(peak),
    peak_speed_frame: peakFrame,
    peak_speed_at_s: peakFrame === null ? null : rounded(peakFrame / fps, 3),
  }, spikes };
}

export function motionMetrics(samples, fps) {
  const rate = Number.isFinite(fps) && fps > 0 ? fps : 30;
  const tracks = Object.fromEntries([...Object.keys(JOINTS), 'toeL', 'toeR']
    .map(key => [key, samples.map(frame => point(frame?.[key]))]));
  const feet = { left: foot([tracks.footL, tracks.toeL], rate), right: foot([tracks.footR, tracks.toeR], rate) };
  const warnings = [], joints = {};
  let paired = 0, airborne = 0;
  for (let i = 0; i < samples.length; i++) {
    if (feet.left.low[i] === null || feet.right.low[i] === null) continue;
    paired++;
    if (feet.left.low[i] > AIRBORNE_M && feet.right.low[i] > AIRBORNE_M) airborne++;
  }
  for (const [side, data] of Object.entries(feet)) {
    const suspect = [...data.sus].sort((a, b) => b.distance - a.distance).slice(0, 3);
    for (const run of suspect) {
      warnings.push(`Возможное скольжение, ${side === 'left' ? 'левая стопа' : 'правая стопа'}. Кадры ${run.from}–${run.to}, путь ${rounded(run.distance * 100, 1)} см у пола. Проверь опору на видео.`);
    }
  }
  const jumps = [];
  for (const [key, title] of Object.entries(JOINTS)) {
    if (!tracks[key].some(Boolean)) continue;
    const { readings, spikes } = joint(tracks[key], rate);
    joints[key] = readings;
    for (const [frame, step] of spikes) jumps.push({ title, frame, step });
  }
  const seen = new Set();
  for (const { title, frame } of jumps.sort((a, b) => b.step - a.step)) {
    if ([frame - 1, frame, frame + 1].some(i => seen.has(i))) continue;
    warnings.push(`Резкая смена позиции, ${title}. Посмотри переход между кадрами ${frame - 1} и ${frame}.`);
    seen.add(frame);
    if (seen.size === 5) break;
  }
  return {
    frames: samples.length, fps: rate, hip: hipTravel(tracks.hip),
    feet: { left: feet.left.readings, right: feet.right.readings },
    airborne: { frames: paired ? airborne : null, observed_frames: paired }, joints, warnings,
  };
}
