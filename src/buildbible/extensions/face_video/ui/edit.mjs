// What a person changes in a face track, and the track with these changes: the page shows it on every move of a slider.
// What is saved is counted by the server the same way (`media_workbench/face_edit.py`, where it is told why it is so);
// one set of cases checks both (`tests/face_edit_cases.json`). No page and no scene here.

export const HEAD = ['headYaw', 'headPitch', 'headRoll'];
export const HEAD_FAR = 90;
export const USUAL_SPREAD = 0.25;
export const still = () => ({ calm: 0, gain: 1, off: [], held: [], keys: [] });
export const isStill = e => !e.calm && e.gain === 1 && !e.off.length && !e.keys.length;

export function groupOf(channel) {
  if (channel.startsWith('head')) return 'head';
  if (channel.startsWith('brow')) return 'brows';
  if (channel.startsWith('eye')) return 'eyes';
  return /^(jaw|mouth|tongue)/.test(channel) ? 'mouth' : 'cheeks';
}
const noGain = channel => /^eye(Blink|Look)/.test(channel);
const clamp = (v, low, high) => Math.min(high, Math.max(low, v));

function smooth(values, sigma) {
  const n = values.length, reach = Math.max(1, Math.trunc(3 * sigma)), bell = Array.from({ length: 2 * reach + 1 }, (_, i) => Math.exp(-0.5 * ((i - reach) / sigma) ** 2)), total = bell.reduce((a, b) => a + b, 0), out = new Float64Array(n);
  for (let i = 0; i < n; i += 1) {
    let sum = 0;
    for (let k = -reach; k <= reach; k += 1) sum += bell[k + reach] * values[clamp(i + k, 0, n - 1)];
    out[i] = sum / total;
  }
  return out;
}

function middle(values, half) {
  const n = values.length, at = i => values[clamp(i, 0, n - 1)], window = Array.from({ length: 2 * half + 1 }, (_, i) => at(i - half)).sort((a, b) => a - b), out = new Float64Array(n);
  const place = v => { let low = 0, high = window.length; while (low < high) { const mid = (low + high) >> 1; if (window[mid] < v) low = mid + 1; else high = mid; } return low; };
  out[0] = window[half];
  for (let i = 1; i < n; i += 1) {
    window.splice(place(at(i - 1 - half)), 1);
    const next = at(i + half);
    window.splice(place(next), 0, next);
    out[i] = window[half];
  }
  return out;
}

export function calmed(values, fps, calm, least) {
  if (!calm || values.length < 3) return values;
  const sigma = fps * (0.04 + 0.16 * calm), edge = least * (0.15 + 0.85 * calm), slow = smooth(middle(values, Math.ceil(2.5 * sigma)), sigma);
  return slow.map((base, i) => { const aside = values[i] - base; return base + aside * clamp((Math.abs(aside) - edge) / edge, 0, 1); });
}

const ease = x => { const k = clamp(x, 0, 1); return k * k * (3 - 2 * k); };
/** The frame a moment belongs to. */
export const frameOf = (t, fps, n) => clamp(Math.floor(t * fps + 0.5), 0, n - 1);

export function byHand(base, keys, fps, low, high) {
  const n = base.length, at = keys.map(k => frameOf(k.t, fps, n)), aside = keys.map((k, i) => k.v - base[at[i]]), reach = keys.map(k => Math.max(1, k.spread * fps)), out = Float64Array.from(base);
  let j = 0;
  for (let i = 0; i < n; i += 1) {
    while (j < at.length && at[j] < i) j += 1;
    const a = j - 1, b = j < at.length ? j : -1;
    let shift = 0;
    if (b >= 0 && at[b] === i) shift = aside[b];
    else if (a >= 0 && b >= 0 && at[b] - at[a] <= reach[a] + reach[b]) shift = aside[a] + (aside[b] - aside[a]) * ease((i - at[a]) / (at[b] - at[a]));
    else {
      if (a >= 0) shift += aside[a] * (1 - ease((i - at[a]) / reach[a]));
      if (b >= 0) shift += aside[b] * (1 - ease((at[b] - i) / reach[b]));
    }
    if (shift) out[i] = clamp(base[i] + shift, low, high);
  }
  return out;
}

const columns = (data, width) => Array.from({ length: width }, (_, j) => { const n = Math.floor(data.length / width), out = new Float64Array(n); for (let i = 0; i < n; i += 1) out[i] = data[i * width + j]; return out; });
const rows = (cols, digits) => { const n = cols[0]?.length || 0, k = 10 ** digits, out = new Array(n * cols.length); cols.forEach((c, j) => { for (let i = 0; i < n; i += 1) out[i * cols.length + j] = Math.round(c[i] * k) / k; }); return out; };

/** Keys as they count: in the order of time, one for a channel at a moment (the last one put). */
export function inOrder(keys) {
  const placed = new Map(keys.map(k => [`${k.c} ${k.t}`, k]));
  return [...placed.values()].sort((a, b) => (a.c < b.c ? -1 : a.c > b.c ? 1 : a.t - b.t));
}

/** The track with the changes `edit`. */
export function edited(track, edit) {
  const { edit: _, hand: __, ...out } = track;
  if (isStill(edit)) return out;
  const { channels, fps } = track, { calm, gain } = edit, off = new Set(edit.off), held = new Set(edit.held), keys = new Map();
  for (const k of inOrder(edit.keys)) if (!off.has(groupOf(k.c))) keys.set(k.c, [...(keys.get(k.c) || []), k]);
  const changed = (values, group, least, strong, top) => {
    if (off.has(group)) return new Float64Array(values.length);
    if (held.has(group)) return values;
    const now = calmed(values, fps, calm, least);
    return strong && gain !== 1 ? now.map(v => (top === null ? v * gain : Math.min(Math.max(top, v), v * gain))) : now;
  };
  const hand = new Map();
  out.data = rows(columns(track.data, channels.length).map((values, j) => {
    const name = channels[j], base = changed(values, groupOf(name), 0.15, !noGain(name), 1);
    if (!keys.has(name)) return base;
    const moved = byHand(base, keys.get(name), fps, 0, 1);
    hand.set(name, moved.map((v, i) => v - base[i]));
    return moved;
  }), 4);
  if (track.head?.length) {
    out.head = rows(columns(track.head, 3).map((values, j) => {
      const base = changed(values, 'head', 8, false, null);
      return keys.has(HEAD[j]) ? byHand(base, keys.get(HEAD[j]), fps, -HEAD_FAR, HEAD_FAR) : base;
    }), 2);
  }
  if (track.moves?.data?.length) {
    const { names } = track.moves;
    out.moves = { ...track.moves, data: rows(columns(track.moves.data, names.length).map((values, j) => changed(values, names[j].startsWith('brow') ? 'brows' : 'mouth', 0.015, true, null)), 4) };
  }
  if (hand.size) out.hand = { names: [...hand.keys()], data: rows([...hand.values()], 4) };
  return out;
}
