// The words layers of particles are told in, one for the ready layers (starts.mjs) and for what is mixed into an effect (admix.mjs): how they come
// and go, how they shine, what flows over a body. Each is a step of ``chain`` (flow.mjs). Data only, no page here.
import { clamp, round } from './effect.mjs';

/** Comes and goes softly; ``blink`` — flickers meanwhile; ``gone`` — is there at once and melts; ``puffed`` — comes in, stays a while and melts for long. */
export const live = (most = 1, edge = 0.15) => ['opacity', { start: 0, end: most }, ['window', { from: 0, to: 0.92, edge }]];
export const blink = (most = 1, speed = 24, depth = 0.9) => ['opacity', { start: 0, end: most }, ['flicker', { speed, depth }, ['window', { from: 0, to: 0.95, edge: 0.06 }]]];
export const gone = (a = 1, b = 0) => ['opacity', { start: a, end: b }, 'life'];
export const puffed = (most = 0.9, start = 0.2, end = 0) => ['opacity', { start: 0, end: most }, ['curve', { start, mid: 1, end }]];
export const glow = (power = 1, halo = 0) => ['glow', { power, halo }];
/** The air before which nothing is drawn: it only bends what is seen through it. */
export const bend = (kind, power = 1, more = {}) => ['bend', { kind, power, size: 1, scale: 1.6, flow: 2, body: 0, ...more }];
export const grown = [['size', { start: 0.2, end: 1 }, ['window', { from: 0.06, to: 1, edge: 0.2 }]]];
export const stream = (kind, scale, flow, cut, more = {}) => ['stream', { kind, scale, flow, swirl: 0.4, cut, soft: 0.2, fade: 0.2, rim: 0, relief: 0, ...more }];
export const wind = (y, x = 0) => ['wind', { x, y: round(y), z: 0 }];
/** A sheet of drawings 4 × 4 of the common set: played once in a life, round and round, or each particle has its own of them. */
export const sheet = (take = 'life', times = 1) => ['sheet', { take, columns: 4, rows: 4, count: 16, smooth: take === 'own' ? 0 : 1, times, lift: 0 }, take === 'own' ? 'one' : 'life'];
/** What is seen by its own colour and not by its light; the smoke, the stones and the fire of the common set. */
export const SOLID = { blend: 'normal' }, SMOKE = { ...SOLID, asset: 'set/smoke 4x4.webp' }, STONES = { ...SOLID, asset: 'set/stones2 4x4.webp' }, FLAMES = { ...SOLID, asset: 'set/flame 4x4.webp' };
/** Particles are born on the ground and not before the viewer. */
export const lies = { tiltX: 90 };
export const sized = (from, to = from) => ({ particleSize: round(clamp(from, 0.01, 3)), sizeEnd: round(clamp(to, 0, 3)) });
export const at = (x, y) => ({ xStart: x, xEnd: x, yStart: round(y), yEnd: round(y) });
/** What every layer of particles is before its own words: it shines, hangs where it is born and does not turn. */
export const BARE = { renderMode: 'burst3d', burstShape: 'mote', blend: 'additive', gravity: 0, drag: 0, particleSpeed: 0, particleSpread: 0, emitterRadius: 0, spin: 0, asset: '' };
/** The light of the camera when what is put in shines: without it a fire is flat. */
export const LIT = { power: 0.45, reach: 0.5 };
/** From the darkest to the hottest. */
export const HEATS = { storm: ['#1c2fa8', '#5f8cff', '#cfe2ff', '#ffffff'], scourge: ['#3a0a5c', '#8a22d8', '#e06bff', '#ffe0ff'], fire: ['#5c0d04', '#e8480c', '#ffb02e', '#fff0c0'], ice: ['#0b2c66', '#3f96e0', '#a6e6ff', '#ffffff'], poison: ['#0c3a10', '#2fa32c', '#a8ff4e', '#f6ffd8'], water: ['#04303f', '#128aa3', '#7fe3e4', '#ffffff'], light: ['#6b3a06', '#e09a22', '#ffe08a', '#fffdf0'], void: ['#1b0838', '#6a26d8', '#ffab5c', '#fff0dc'], glitch: ['#1b0c6b', '#16c8ff', '#ff4fe8', '#ffffff'] };
export const heat = (id, lift = 0.1, cool = 0) => { const [a, b, c, d] = HEATS[id]; return ['heat', { a, b, c, d, lift, cool }]; };

// ---- the words of whole layers ----
export const ring = (size, out = 0, more = {}) => ['shape', { form: 'ring', size, out, around: 0, even: 0.6, ...more }];
export const disc = (size, out = 0, more = {}) => ['shape', { form: 'disc', size, out, around: 0, even: 0, ...more }];
export const ball = (size, out = 0, more = {}) => ['shape', { form: 'sphere', size, out, around: 0, even: 0.3, ...more }];
export const dome = (size, out = 0, more = {}) => ['shape', { form: 'dome', size, out, around: 0, even: 0.5, ...more }];
export const brake = power => ['brake', { power }];
export const fall = g => ['gravity', { g }];
export const curl = (power, scale = 1.2, flow = 0.6) => ['curl', { power, scale, flow }];
export const stretch = (amount, most, always = 0) => ['stretch', { amount, most, always }];
/** One colour without light and shade, as in a cartoon. */
export const flat = colour => ({ a: colour, b: colour, c: colour, d: colour, power: 1, lift: 0, shine: 0 });
/** As much of it is seen from the beginning to the end. */
export const even = most => ['opacity', { start: most, end: most }, 'life'];
export const FLAT = ['flat', { x: -90, y: 0 }];

/** A layer: [its name, its values, its nodes…]. ``from`` — when it begins, ``life`` — how long a particle lives, ``births`` — for how long they are born. */
export const burst = (name, count, from, life, size, values, ...steps) => [name, { from, particleCount: count, particleLife: life, births: 0, ...sized(...size), ...values }, ...steps];
/** One that goes on for as long as the effect does: so many particles a second; ``until`` — the last of them at this share of it. */
export const steady = (name, rate, life, size, values, ...steps) => [name, { from: 0, rate, particleLife: life, ...sized(...size), ...values }, ...steps];
/** One body from the beginning to the end; ``whole`` — does not melt at the end, so that it goes round without a jerk. */
export const standing = (name, size, values, ...steps) => [name, { from: 0, stays: true, particleCount: 1, ...sized(...size), ...values }, ...steps];
