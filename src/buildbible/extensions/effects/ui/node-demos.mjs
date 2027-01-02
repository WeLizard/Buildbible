// What each node does, shown on a few particles: a small effect for its picture in the list. Data only, no page here.
import { readLayer } from './effect.mjs';
import { chain } from './flow.mjs';
import { at as place, BARE, FLAMES, glow, gone, heat, LIT, sheet, SMOKE, sized, stream } from './words.mjs';

const AMBER = '#ffb04a', TEAL = '#7fe3e8', ROSE = '#ff9ec4';
function layer(values, steps, id = 'demo') {
  return readLayer({ ...BARE, id, name: id, start: 0, end: 1.2, z: 0, seed: 7, particleCount: 60, particleLife: 1, emissionDuration: 0, tint: AMBER, ...sized(0.07, 0.05), ...values, flow: chain(steps) }, 1.2, 0);
}
/** Many small ones. */
const dust = (values, ...steps) => layer({ ...sized(0.1, 0.08), ...values }, [...steps, glow(1, 0.3)]);
/** The way each of them goes. */
const paths = (values, ...steps) => layer({ tint: TEAL, particleCount: 20, ...sized(0.13, 0.11), ...values }, [...steps, ['tail', { time: 0.5, width: 0.7 }], glow(0.9)]);
/** One after another from the left to the right: a life from its beginning to its end, all at once. */
const life = (values, ...steps) => layer({ burstShape: 'glow', particleCount: 9, emissionDuration: 1, ...place(-1.35, 0), ...sized(1.1), ...values }, [['throw', { x: 2.7, y: 0, z: 0 }], ...steps]);
/** One large picture. */
const one = (values, ...steps) => layer({ particleCount: 1, particleLife: 1.2, ...sized(2), ...values }, steps);
const shape = (form, size, out = 0, more = {}) => ['shape', { form, size, out, ...more }];
const LIFE = [1, 1.65], ONE = [0.5, 1.15];

/** What is shown, the second it is seen at, half of the height of the frame and its middle. */
const DEMOS = {
  shape: [dust({ particleCount: 90 }, shape('helix', 1)), 0.5, 1.25],
  throw: [paths({ tint: AMBER, particleCount: 7, emissionDuration: 0.8, ...sized(0.34, 0.28) }, ['throw', { x: 3.9, y: 5.4, z: 0 }], ['gravity', { g: 10 }]), 0.95, 2.1, 1.8, 0.5],
  waves: [dust({ particleCount: 420, emissionDuration: 0.9, ...sized(0.07) }, shape('ring', 0.05, 1.7, { even: 0 }), ['waves', { count: 4, pause: 0.2 }]), 1, 1.75],
  born: [[paths({ tint: AMBER, particleCount: 5, ...sized(0.24) }, shape('dome', 0.1, 3.8), ['gravity', { g: 5 }]), layer({ ...SMOKE, tint: '#b5aea8', particleCount: 200, particleLife: 0.9, ...sized(0.16, 0.6) }, [['born', { layer: 'demo', when: 'along', carry: 0 }], sheet(), gone(0.7)], 'after')], 0.7, 1.7, 0, 0.6],
  frames: [layer({ burstShape: 'toon', blend: 'normal', tint: '#f3ead8', particleCount: 6, ...sized(0.7, 0.9) }, [shape('ring', 0.5), ['frames', { rate: 8 }], ['ink', { width: 0.08 }]]), 0.5, 1.15],
  wind: [paths({ particleCount: 16, ...place(-1, 0) }, shape('box', 1), ['wind', { x: 6, y: 1, z: 0 }], ['curl', { power: 5, scale: 0.8, flow: 0.4 }]), 0.7, 1.6, 0.1, 0.2],
  gravity: [paths({ particleCount: 16, particleSpeed: 4.6, particleSpread: 50, ...place(0, -0.4), ...sized(0.22) }, ['gravity', { g: 9 }]), 0.72, 1.8, 0, 0],
  curl: [paths({ particleCount: 34, ...sized(0.16) }, shape('disc', 1), ['curl', { power: 9, scale: 1.1, flow: 0.5 }]), 0.7, 2.1, 0, 0.3],
  turbulence: [paths({ particleCount: 12, ...sized(0.24) }, shape('disc', 0.3, 1.5), ['turbulence', { power: 20, frequency: 6 }]), 0.8, 2.1],
  vortex: [paths({ tiltX: 60, particleCount: 22, ...sized(0.22) }, shape('ball', 0.1, 4.5, { even: 1 }), ['vortex', { speed: 5 }]), 0.6, 2.3],
  orbit: [paths({ particleCount: 24, ...sized(0.22) }, shape('disc', 1.3), ['orbit', { axis: 'z', speed: 5, pull: 2, lift: 0 }]), 0.7, 2.7],
  attract: [paths({ particleCount: 26 }, shape('sphere', 1.5), ['attract', { x: 0, y: 0, z: 0, power: 7, near: 0.3 }]), 0.5, 1.6],
  chaos: [layer({ tint: TEAL, particleCount: 1500, ...sized(0.06) }, [shape('ball', 1), ['chaos', { kind: 'lorenz', size: 1, speed: 3.5 }], glow(1.2)]), 0.95, 1.25],
  brake: [paths({ particleCount: 18 }, shape('ring', 0.1, 8), ['brake', { power: 5 }]), 0.3, 1.5],
  floor: [paths({ tint: AMBER, particleCount: 9, emissionDuration: 0.9, ...place(-1.7, 0.8), ...sized(0.3) }, ['throw', { x: 3.5, y: 0.4, z: 0 }], ['gravity', { g: 16 }], ['floor', { level: -1, bounce: 0.75, friction: 0.05 }]), 1, 1.8, 0, -0.1],
  block: [[paths({ particleCount: 34, ...place(0, 2) }, shape('box', 1), ['gravity', { g: 9 }], ['block', { form: 'ball', x: 0, y: 0.2, z: 0, size: 1.6, bounce: 0.15, friction: 0 }]), layer({ burstShape: 'ring', tint: AMBER, particleCount: 1, ...place(0, 0.2), ...sized(1.9) }, [], 'ball')], 0.95, 1.6, 0, 0.1],
  size: [life({}, ['size', { start: 0.15, end: 1.5 }, 'life'], glow(0.3)), ...LIFE],
  pop: [life({ burstShape: 'bubble', tint: TEAL, particleCount: 8 }, ['pop', { power: 1.3, speed: 3 }]), ...LIFE],
  stretch: [layer({ burstShape: 'spark', particleCount: 34, ...sized(0.16) }, [shape('ring', 0.1, 4, { even: 0.4 }), ['stretch', { amount: 1.6, most: 30, always: 0 }]]), 0.35, 1.9],
  ramp: [life({ tint: '#ffffff' }, ['ramp', { a: '#fff6d0', b: '#ffc24a', c: '#ff4a2a', d: '#8a2be2' }, 'life'], glow(0.3)), ...LIFE],
  color: [life({ tint: '#ffffff' }, ['color', { start: '#ffca42', end: '#ff2f6a' }, 'life'], glow(0.3)), ...LIFE],
  opacity: [life({}, gone(1, 0), glow(0.3)), ...LIFE],
  glow: [one({ burstShape: 'glow', ...sized(0.8) }, glow(1.2, 0.3)), 0.5, 1.5],
  lamp: [[layer({ ...SMOKE, tint: '#a39c96', particleCount: 7, ...sized(1.3) }, [shape('ring', 0.95), sheet('own')], 'smoke'), one({ burstShape: 'light', tint: '#ff8a34', ...sized(1) }, ['lamp', { color: '#ff9a3c', power: 2.5, reach: 3 }])], 0.5, 1.6],
  bend: [[layer({ particleCount: 1, ...sized(2.8) }, [['bend', { kind: 'twist', power: 0.8, size: 1, scale: 1, flow: 0, body: 0 }]])], 0.5, 1.45],
  erode: [life({ burstShape: 'puff', blend: 'normal', tint: '#ffd9a0', particleCount: 6, ...sized(1.2) }, ['erode', { grain: 2.4, soft: 0.1 }, 'life']), ...LIFE],
  ink: [layer({ burstShape: 'toon', blend: 'normal', tint: '#f3ead8', particleCount: 7, ...sized(0.95) }, [shape('disc', 0.6), ['ink', { width: 0.12, color: '#2b1d18', shade: 0.4 }]]), 0.5, 1.15],
  tail: [paths({ tint: ROSE, particleCount: 4, ...sized(0.8) }, shape('ring', 1, 0, { around: 0, even: 1 }), ['orbit', { axis: 'z', speed: 5, pull: 0, lift: 0 }]), 0.8, 2.9],
  web: [layer({ tint: TEAL, particleCount: 30, ...sized(0.14) }, [shape('disc', 1.25), ['web', { reach: 0.95, width: 0.05, bright: 1 }], glow(1)]), 0.5, 1.45],
  bolt: [layer({ tint: '#a9c4ff', particleCount: 1, ...place(0, 1.6), ...sized(0.1) }, [['bolt', { to: 'point', x: 0, y: -3.2, z: 0, jag: 0.5, forks: 6, width: 0.1, rate: 18 }], glow(1.6, 0.4)]), 0.5, 1.6],
  flat: [one({ burstShape: 'rune', tint: '#c39bff' }, ['flat', { x: -62, y: 0 }], glow(1.2)), ...ONE],
  face: [layer({ burstShape: 'feather', blend: 'normal', tint: '#ffe9f2', particleCount: 9, ...sized(1) }, [shape('ring', 0.75, 0, { even: 1 }), ['face', { by: 'out', how: 'tip', rise: 0, roll: 0 }]]), 0.5, 1.4],
  stream: [one({ renderMode: 'mesh3d', meshShape: 'funnel' }, stream('streaks', 4, 1.5, 0.45), heat('fire')), 0.5, 1.05, 0, 0.85],
  sheet: [layer({ ...FLAMES, particleCount: 9, ...sized(1) }, [shape('sunflower', 1.05), sheet('own')]), 0.5, 1.55],
  warp: [one({ burstShape: 'rune', tint: TEAL }, ['warp', { power: 1.1, scale: 1.4, flow: 1.5 }], glow(1)), ...ONE],
  twist: [one({ burstShape: 'star', tint: ROSE }, ['repeat', { count: 7, radius: 0.5, size: 0.7, turn: 0 }], ['twist', { turns: 0.8, spin: 0 }], glow(0.8)), ...ONE],
  repeat: [one({ burstShape: 'crystal', tint: TEAL }, ['repeat', { count: 6, radius: 0.6, size: 0.36, turn: 0 }], glow(0.6)), ...ONE],
  texture: [one({ burstShape: 'glow', tint: TEAL }, ['texture', { kind: 'caustics', power: 1, scale: 3, flow: 1 }], glow(1.2)), ...ONE],
  mask: [one({ burstShape: 'rune', tint: '#c39bff' }, ['mask', { form: 'arc', from: 0, to: 0.66, soft: 0.05 }], glow(1.2)), ...ONE],
  tones: [one({ burstShape: 'puff', blend: 'normal', tint: '#ffd27a' }, ['tones', { count: 4, soft: 0.02 }]), ...ONE],
  hue: [life({ tint: '#ff5a5a' }, ['hue', { turn: 180, rich: 1.4, bright: 1 }, 'life'], glow(0.3)), ...LIFE],
  tinge: [one({ ...FLAMES }, sheet('own'), ['tinge', { power: 1, shine: 0.6 }]), ...ONE],
  flare: [one({ ...SMOKE, tint: '#6b7488', ...sized(2.4) }, sheet('own'), ['flare', { color: '#a9c8ff', power: 6, rate: 5, size: 0.8 }]), 0.58, 1.05],
  heat: [one({ burstShape: 'puff' }, heat('fire', 0.1)), ...ONE],
};
export const DEMOED = Object.keys(DEMOS);
/** The effect of its picture the second it is best seen at and the frame. */
export function demoOf(type) { const [made, seen, half, x = 0, y = 0] = DEMOS[type]; return { effect: { duration: 1.2, layers: [made].flat(), stage: { light: { ...LIT } } }, seen, view: [half, x, y] }; }
