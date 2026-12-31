/** Conservative 2D colour evidence, not a tongue pose/3D estimator. */
export interface Point { x: number; y: number }
export interface TongueObservation {
  visible: boolean;
  /** Normalized 2D coordinates, either crop or camera as documented by producer. No depth. */
  tip: Point | null;
  /** Geometric/colour evidence score, NOT calibrated probability. */
  evidenceQuality: number;
}
export const noTongueObservation = (): TongueObservation => ({ visible: false, tip: null, evidenceQuality: 0 });
export function mouthFrame(left: Point, right: Point, upper: Point, inner: Point, outer: Point) {
  if (![left, right, upper, inner, outer].every(p => Number.isFinite(p.x) && Number.isFinite(p.y))) return null;
  const width = Math.hypot(right.x - left.x, right.y - left.y);
  if (width < 8) return null;
  const tangent = { x: (right.x - left.x) / width, y: (right.y - left.y) / width };
  let normal = { x: -tangent.y, y: tangent.x };
  if ((outer.x - upper.x) * normal.x + (outer.y - upper.y) * normal.y < 0) normal = { x: -normal.x, y: -normal.y };
  const center = { x: (left.x + right.x) / 2, y: (left.y + right.y) / 2 };
  const project = (p: Point) => (p.x - center.x) * normal.x + (p.y - center.y) * normal.y;
  const upperY = project(upper), innerY = project(inner), outerY = project(outer);
  if ((innerY - upperY) / width < .07 || outerY <= innerY || outerY - upperY > width) return null;
  const top = upperY - width * .05, height = outerY - top + width * .45;
  return { center, tangent, normal, width, top, height,
    innerY: (innerY - top) / height * 32, outerY: (outerY - top) / height * 32 };
}

function pink(r: number, g: number, b: number, skinCr: number, skinSat: number): boolean {
  if (![r, g, b].every(Number.isFinite)) return false;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), diff = max - min;
  const sat = max > 0 ? diff / max : 0;
  if (max < 52 || sat < Math.max(.20, skinSat * .95) || (r > 125 && g > 115 && b > 105 && Math.abs(r - g) < 22 && Math.abs(r - b) < 22)) return false;
  let hue = 0;
  if (diff > 0) hue = max === r ? ((g - b) / diff + (g < b ? 6 : 0)) * 60 : max === g ? ((b - r) / diff + 2) * 60 : ((r - g) / diff + 4) * 60;
  return (hue >= 334 || hue <= 24) && 128 + .5 * r - .418688 * g - .081312 * b >= Math.max(144, skinCr + 7);
}

/** Input is a roll-normalized 40x32 mouth crop. A connected central patch must
 * start inside the aperture and cross OUTER lower lip, with several full rows
 * below it. No score from mouth density alone or a deepest single pixel.
 */
export function observeTonguePatch(data: ArrayLike<number>, innerY: number, outerY: number, skinCr = 142, skinSat = .28): TongueObservation {
  const width = 40, height = 32;
  if (data.length !== width * height * 4 || ![innerY, outerY, skinCr, skinSat].every(Number.isFinite) || innerY < 1 || outerY <= innerY || outerY > 27) return noTongueObservation();
  const mask = new Uint8Array(width * height);
  // Exclude corner lips and cheek skin; protrusion must have a central origin.
  for (let y = 0; y < height; y++) for (let x = 8; x < 32; x++) {
    const p = y * width + x, i = p * 4;
    if (data[i + 3] >= 128 && pink(data[i], data[i + 1], data[i + 2], skinCr, skinSat)) mask[p] = 1;
  }
  let best = noTongueObservation();
  const boundary = Math.ceil(outerY + Math.max(1.5, (outerY - innerY) * .35));
  for (let seed = 0; seed < mask.length; seed++) {
    if (!mask[seed]) continue;
    mask[seed] = 0;
    const queue = [seed], rows = new Uint8Array(height);
    let aperture = 0, below = 0, sumX = 0;
    for (let k = 0; k < queue.length; k++) {
      const p = queue[k], x = p % width, y = Math.floor(p / width);
      sumX += x;
      if (y <= innerY - 1 && Math.abs(x - 19.5) <= 8) aperture++;
      if (y >= boundary) { below++; rows[y]++; }
      // 4-neighbour connectivity excludes diagonal speckle bridges.
      for (const n of [x > 0 ? p - 1 : -1, x < width - 1 ? p + 1 : -1, p - width, p + width]) {
        if (n >= 0 && n < mask.length && mask[n]) { mask[n] = 0; queue.push(n); }
      }
    }
    if (aperture < 6 || below < 12 || Math.abs(sumX / queue.length - 19.5) > 8) continue;
    // Require sustained width/depth, rather than maximum extent of any pixel.
    let run = 0, longest = 0, broadArea = 0;
    for (let y = boundary; y < height; y++) {
      run = rows[y] >= 4 ? run + 1 : 0;
      if (rows[y] >= 4) broadArea += rows[y];
      longest = Math.max(longest, run);
    }
    if (longest < 3) continue;
    const depth = Math.min(1, longest / 9), area = Math.min(1, broadArea / 65);
    const quality = depth * area;
    if (quality > best.evidenceQuality) {
      // Find the distal end of a sustained broad run. A one-pixel extension
      // cannot move the marker; average centres of its last three broad rows.
      let distal = boundary, sustained = 0;
      for (let y = boundary; y < height; y++) {
        sustained = rows[y] >= 4 ? sustained + 1 : 0;
        if (sustained >= 3) distal = y;
      }
      const rowCentres: number[] = [];
      for (let y = distal - 2; y <= distal; y++) {
        const xs = queue.filter(p => Math.floor(p / width) === y).map(p => p % width).sort((a, b) => a - b);
        // Median protects against sparse side whiskers attached to the blob.
        const mid = Math.floor(xs.length / 2);
        rowCentres.push(xs.length % 2 ? xs[mid] : (xs[mid - 1] + xs[mid]) / 2);
      }
      best = { visible: true, tip: { x: (rowCentres.reduce((a, b) => a + b, 0) / 3 + .5) / width,
        y: (distal - .5) / height }, evidenceQuality: quality };
    }
  }
  return best;
}

/** Backwards-compatible scalar: same evidence thresholds and amplitude. */
export function tongueProtrusionScore(data: ArrayLike<number>, innerY: number, outerY: number, skinCr = 142, skinSat = .28): number {
  return observeTonguePatch(data, innerY, outerY, skinCr, skinSat).evidenceQuality;
}

/** Undo the roll-normalized crop transform; camera coordinates are unmirrored. */
export function tongueObservationToCamera(observation: TongueObservation, frame: NonNullable<ReturnType<typeof mouthFrame>>, videoWidth: number, videoHeight: number): TongueObservation {
  if (!observation.visible || !observation.tip || ![videoWidth, videoHeight].every(v => Number.isFinite(v) && v > 0)) return noTongueObservation();
  const localX = (observation.tip.x - .5) * frame.width * 1.24;
  const localY = observation.tip.y * frame.height + frame.top;
  const x = (frame.center.x + frame.tangent.x * localX + frame.normal.x * localY) / videoWidth;
  const y = (frame.center.y + frame.tangent.y * localX + frame.normal.y * localY) / videoHeight;
  if (![x, y].every(v => Number.isFinite(v) && v >= 0 && v <= 1)) return noTongueObservation();
  return { ...observation, tip: { x, y } };
}

/** Preview mirror happens once here; output gain/pose lock never moves this point. */
export function tonguePreviewPoint(observation: TongueObservation | undefined, mirror: boolean): Point | null {
  const tip = observation?.visible ? observation.tip : null;
  if (!tip || ![tip.x, tip.y].every(v => Number.isFinite(v) && v >= 0 && v <= 1)) return null;
  return { x: mirror ? 1 - tip.x : tip.x, y: tip.y };
}

/** Release must continue even with missing landmarks/canvas or failed capture. */
export function updateTongueScore(previous: number, evidence: number, native: number, sensitivity: number): number {
  const clamp = (v: number) => Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0;
  const optical = clamp(evidence);
  const gain = Number.isFinite(sensitivity) ? Math.max(0, Math.min(1.5, sensitivity)) : 1;
  // Native estimates never bypass missing optical protrusion evidence.
  const target = optical > 0 ? clamp(Math.max(optical, Math.min(clamp(native), optical * 1.25)) * gain) : 0;
  const old = clamp(previous), alpha = target > old ? .75 : .55;
  const next = old + (target - old) * alpha;
  return next < .02 ? 0 : clamp(next);
}
