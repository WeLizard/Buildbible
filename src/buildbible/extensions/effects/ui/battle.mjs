// What is thrown and shot: a cast, a flight and a blow in one thing (aim.mjs). Every layer says by its beat which of the three it belongs to, and a layer
// of the flight — how much what it leaves ``holds`` on to it: 1 is the body itself, 0 stays in the air. ``for`` — a layer is there for so long and no
// longer. Data only, no page here; the words are those of starts.mjs.
import { at, ball, bend, blink, brake, burst, curl, disc, dome, even, fall, FLAMES, FLAT, flat, glow, gone, heat, lies, live, puffed, ring, sheet, SMOKE, SOLID, STONES, stream, stretch, wind } from './words.mjs';

const CAST = { phase: 'anticipation' }, FLY = { phase: 'flight' }, HIT = { phase: 'contact' }, AFTER = { phase: 'consequence' }, LEFT = { phase: 'residue' };
/** A part of the flight that gives birth all the way: so many a second. */
const trail = (name, [from, long], rate, life, size, holds, values, ...steps) => burst(name, Math.max(2, Math.round(rate * long)), from, life, size, { ...FLY, births: long - 0.02, holds, ...values }, ...steps);
/** The body that flies. */
const body = (name, [from, long], size, values, ...steps) => burst(name, 1, from, long * 2.5, size, { ...FLY, for: long, holds: 1, ...values }, ...steps);
const swell = (from, to) => ['size', { start: from, end: to }, 'life'];
const thrown = (x, y = 0, z = 0) => ['throw', { x, y, z }], AHEAD = [thrown(0.05), ['face', { by: 'way', how: 'tip', rise: 0, roll: 0 }]];   // a body that looks where it flies
const flash = (colour, power, reach, fall_ = 2) => ['lamp', { color: colour, power, reach }, ['kick', { peak: 0.06, fall: fall_ }]], flare = (most, fall_ = 4) => ['opacity', { start: 0, end: most }, ['kick', { peak: 0.06, fall: fall_ }]];
const drawn = ['frames', { rate: 12 }], inked = (width = 0.06, color = '#4a1410') => ['ink', { width, color, shade: 0 }];
const between = (x, y, far) => ({ from: { x: -x, y, z: 0 }, to: { x, y: far ?? y, z: 0 }, arc: 0 });

const FIRE = { a: '#3a0a04', b: '#e0420a', c: '#ffa22e', d: '#fff3c4' };
const fireball = [0.7, 0.55];
const ice = [0.74, 0.33], storm = [0.7, 0.6], magic = [0.55, 0.8], fallen = [0.1, 0.8], toon = [0.45, 0.5];
// ---- a gun: the same flash, tracer and blow for one shot and for many ----
const HOT = '#ffd9a0', waves = (many, pause) => (many > 1 ? [['waves', { count: many, pause }]] : []), rounds = (many, pause) => Math.round(pause * (many - 1) * 1000) / 1000;
/** What is at the barrel, ``many`` times with a ``pause`` between. */
const muzzle = (many, pause) => [
  burst('Дым из ствола', 7 * many, 0.05, 0.9, [0.12, 0.5], { ...CAST, ...SMOKE, ...at(-2.5, 1.2), births: 0.08 + rounds(many, pause), tint: '#b8b4ae', spin: 26, seed: 21 }, ball(0.04, 0.2), thrown(1.6), brake(3.4), wind(0.3), sheet(), puffed(0.34, 0.4)),
  burst('Гильзы', many, 0.05, 1.1, [0.05, 0.05], { ...CAST, ...SOLID, ...at(-2.7, 1.25), births: rounds(many, pause), renderMode: 'mesh3d', meshShape: 'chip', tint: '#e0a83c', spin: 900, seed: 8 }, ball(0.02, 0.5), ['wind', { x: -0.6, y: 0, z: 1 }], ['throw', { x: -1.1, y: 2.9, z: 0.8 }], fall(9), stretch(0, 1, 1.2), glow(0.25), live(1, 0.04)),
  burst('Искры из ствола', 16 * many, 0.05, 0.16, [0.026, 0.012], { ...CAST, ...at(-2.45, 1.2), births: 0.01, burstShape: 'spark', tint: '#ffc26a', seed: 5 }, ...waves(many, pause), ball(0.03, 2.4), thrown(7), brake(4), stretch(0.8, 16, 0.2), glow(1.8), gone()),
  burst('Пламя у ствола', 5 * many, 0.05, 0.075, [0.16, 0.34], { ...CAST, ...at(-2.45, 1.2), burstShape: 'glow', tint: '#ff9a3c', seed: 12 }, ...waves(many, pause), ball(0.02, 0.9), thrown(6.5), stretch(0.3, 2.4), glow(1.8), gone(1, 0.3)),
  burst('Вспышка у ствола', many, 0.05, 0.07, [0.85, 1.25], { ...CAST, ...at(-2.42, 1.2), burstShape: 'star', tint: HOT, seed: 3 }, ...waves(many, pause), glow(1.5), ['lamp', { color: '#ffb25a', power: 4, reach: 5 }], gone(1, 0.3)),
];
/** One bullet: a bright line with a thin thread of air behind it. */
const bullet = (name, from, x, thread = true) => [
  ...(thread ? [trail('След в воздухе', [from, 0.12], 1500, 0.35, [0.04, 0.1], 0, { ...at(-x, 1.2), tint: '#8f9db4', seed: 21 }, gone(0.07))] : []),
  burst(name, 1, from, 0.4, [0.05], { ...FLY, ...at(-x, 1.2), for: 0.12, holds: 1, burstShape: 'spark', tint: '#ffe2a8', seed: 4 }, thrown(0.05), stretch(3, 1, 26), glow(2.4), even(1)),
];
/** Where it strikes: sparks and dust fly back to where it came from. */
const strike = (mark, from, x, share = 1) => [
  burst(`Пыль${mark}`, Math.round(13 * share), from, 0.95, [0.14, 0.72 * (share < 1 ? 0.75 : 1)], { ...AFTER, ...SMOKE, ...at(x, 1.2), births: 0.03, tint: '#9a9084', spin: 30, seed: 33 }, ball(0.06, 0.9), thrown(-1.7), brake(3.6), wind(0.2), sheet(), puffed(0.55, 0.5)),
  burst(`Крошка${mark}`, Math.round(16 * share), from, 0.8, [0.09, 0.06], { ...HIT, ...STONES, ...at(x, 1.2), births: 0.01, tint: '#a89c8e', spin: 700, seed: 17 }, ball(0.05, 2), thrown(-2.4), fall(8), sheet('own'), live(1, 0.05)),
  burst(`Искры${mark}`, Math.round(60 * share), from, 0.42, [0.026, 0.01], { ...HIT, ...at(x, 1.2), births: 0.015, burstShape: 'spark', tint: '#ffb85a', seed: 15 }, ball(0.03, 3.4, { even: 0 }), thrown(-3.2), fall(6), brake(1.6), stretch(1, 22, 0.2), glow(2), gone()),
  burst(`Вспышка удара${mark}`, 1, from, 0.09, [0.8, 1.1], { ...HIT, ...at(x, 1.2), burstShape: 'star', tint: HOT, seed: 6 }, glow(1.4), ['lamp', { color: '#ffb25a', power: 3, reach: 4 }], gone(1, 0.2)),
];
export const BATTLE = [
  { id: 'fireball', group: 'battle', title: 'Файрбол', about: 'Каст в ладони, полёт с огненным хвостом и взрыв там, куда целишься', long: 3, seen: 1.06, view: [1.75, 1.2, 0.1], lit: true, flight: between(2.2, 1.2), layers: [
    burst('Дым тает', 16, 1.45, 1.3, [0.6, 1.25], { ...AFTER, ...SMOKE, ...at(2.2, 1.35), births: 0.2, tint: '#4d4440', spin: 14, seed: 33 }, ball(0.4, 0.5, { even: 0.8 }), wind(0.45, 0.05), sheet(), puffed(0.7)),
    trail('Дым', fireball, 46, 0.85, [0.3, 0.85], 0, { ...SMOKE, ...at(-2.2, 1.2), tint: '#3a322f', spin: 30, seed: 21 }, ball(0.1, 0.25), wind(0.35), sheet(), puffed(0.4, 0.3)),
    burst('Искры летят в ладонь', 70, 0, 0.5, [0.03, 0.016], { ...CAST, ...at(-2.2, 1.2), births: 0.42, tint: '#ffb04a', seed: 9 }, ring(0.95, 0, { around: 0.4, even: 0 }), ['orbit', { axis: 'z', speed: 3, pull: 11, lift: 0 }], stretch(0.5, 8), glow(1.8), live(1, 0.2)),
    burst('Пламя в ладони', 18, 0.06, 0.42, [0.4, 0.78], { ...CAST, ...FLAMES, ...at(-2.2, 1.3), births: 0.5, seed: 5 }, disc(0.07), wind(0.35), sheet('loop', 1), glow(1.5), puffed(1, 0)),
    burst('Ядро растёт', 1, 0.08, 1, [0.95], { ...CAST, ...at(-2.2, 1.2), for: 0.62, burstShape: 'light', tint: '#ff7a24', seed: 2 }, swell(0.1, 1.5), glow(0.6), ['lamp', { color: '#ff8a34', power: 2.2, reach: 4.5 }, ['flicker', { speed: 9, depth: 0.3 }]], even(0.9)),
    burst('Бросок', 1, 0.68, 0.24, [1.5, 2.1], { ...CAST, ...at(-2.2, 1.2), burstShape: 'star', tint: '#ffb25a', seed: 3 }, glow(0.9), gone(0.9)),
    body('Марево', fireball, [1.9], { ...at(-2.2, 1.2), seed: 6 }, bend('heat', 1.1), even(1)),
    trail('Хвост пламени', fireball, 140, 0.44, [0.72, 0.06], 0.15, { ...SOLID, burstShape: 'blast', ...at(-2.2, 1.2), tint: '#4a423e', spin: 60, seed: 12 }, ball(0.13, 0.4), ['heat', { ...FIRE, lift: 0.34, cool: 0.9 }], ['erode', { grain: 1.8, soft: 0.14 }, ['window', { from: 0.5, to: 1, edge: 0.4 }]], glow(1.5), live(1, 0.05)),
    body('Ядро', fireball, [0.62], { ...SOLID, burstShape: 'blast', ...at(-2.2, 1.2), tint: '#ffcf8a', spin: 260, seed: 4 }, ['heat', { a: '#e0420a', b: '#ff8a1c', c: '#ffd46a', d: '#fff6dc', lift: 0.4, cool: 0 }], glow(1.1), even(1)),
    body('Сияние', fireball, [2.1], { ...at(-2.2, 1.2), burstShape: 'light', tint: '#ff7a24', seed: 8 }, glow(0.3), ['lamp', { color: '#ff8a34', power: 3, reach: 5 }], even(0.75)),
    trail('Искры хвоста', fireball, 190, 0.6, [0.034, 0.012], 0, { ...at(-2.2, 1.2), tint: '#ffb04a', seed: 7 }, ball(0.14, 1), fall(1.2), curl(2.6, 1.2, 0.8), stretch(0.5, 8), glow(2), blink(1, 14, 0.6)),
    burst('Огненные клубы', 26, 1.25, 0.85, [0.34, 0.98], { ...HIT, ...SOLID, burstShape: 'blast', ...at(2.2, 1.2), births: 0.05, tint: '#4a423e', spin: 24, seed: 12 }, ball(0.22, 2.3, { even: 0.2 }), brake(4.4), wind(0.5), ['heat', { a: '#160503', b: '#c22a06', c: '#ff8a1c', d: '#ffe9ac', lift: 0.36, cool: 1.05 }], ['erode', { grain: 2, soft: 0.1 }, ['window', { from: 0.6, to: 1, edge: 0.35 }]], glow(1.5), live(1, 0.06)),
    burst('Горящие брызги', 15, 1.26, 0.8, [0.12, 0.05], { ...HIT, ...at(2.2, 1.2), births: 0.02, burstShape: 'glow', tint: '#ff9a3c', seed: 15 }, ball(0.1, 5, { even: 0.7 }), fall(5), brake(1), ['tail', { time: 0.16, width: 0.7 }], glow(2.2), gone(1, 0.2)),
    burst('Искры взрыва', 150, 1.25, 0.75, [0.03, 0.012], { ...HIT, ...at(2.2, 1.2), births: 0.04, burstShape: 'spark', tint: '#ffb04a', seed: 5 }, ball(0.1, 5.6, { even: 0 }), fall(3), brake(1.7), stretch(1.1, 26, 0.2), glow(1.8), gone()),
    burst('Волна воздуха', 1, 1.25, 0.42, [2.4], { ...HIT, ...at(2.2, 1.2), seed: 2 }, swell(0.4, 2.2), bend('wave', 1.2), gone()),
    burst('Вспышка', 1, 1.25, 0.6, [2.4, 3.2], { ...HIT, ...at(2.2, 1.2), burstShape: 'light', tint: '#ff8a34' }, glow(0.4), ['lamp', { color: '#ff8a34', power: 4, reach: 6 }, ['kick', { peak: 0.06, fall: 2 }]], ['opacity', { start: 0, end: 0.75 }, ['kick', { peak: 0.06, fall: 4 }]]),
    burst('Угли падают', 46, 1.4, 1.4, [0.034, 0.012], { ...LEFT, ...at(2.2, 1.3), births: 0.25, tint: '#ff8a34', seed: 19 }, ball(0.5, 0.6), fall(1.1), curl(1.8, 1.2, 0.7), glow(2), blink(1, 12, 0.7)),
  ] },
  { id: 'icelance', group: 'battle', title: 'Ледяное копьё', about: 'Копьё вырастает в ладони, летит с инеем и разбивается на осколки', long: 2.9, seen: 1.0, view: [1.75, 1.2, 0.3], lit: true, flight: between(2.2, 1.2), layers: [
    burst('Морозное облако', 18, 1.1, 1.3, [0.4, 1.15], { ...AFTER, ...SMOKE, ...at(2.2, 1.2), births: 0.06, tint: '#cfe8f7', spin: 14, seed: 33 }, ball(0.25, 1.7, { even: 0.4 }), brake(3.6), sheet(), puffed(0.5)),
    burst('Иней летит в ладонь', 60, 0, 0.55, [0.07, 0.03], { ...CAST, ...at(-2.2, 1.2), births: 0.42, burstShape: 'snow', tint: '#a8dcff', spin: 120, seed: 9 }, ring(0.95, 0, { around: 0.4, even: 0 }), ['orbit', { axis: 'z', speed: 3, pull: 11, lift: 0 }], glow(1.2), live(1, 0.2)),
    burst('Холод стекает', 12, 0.08, 0.9, [0.16, 0.5], { ...CAST, ...SMOKE, ...at(-2.2, 1.15), births: 0.5, tint: '#cfe8f7', spin: 20, seed: 11 }, ball(0.14), wind(-0.45), sheet(), puffed(0.4)),
    burst('Копьё растёт', 1, 0.14, 1.4, [0.46], { ...CAST, ...SOLID, ...at(-2.2, 1.2), for: 0.6, burstShape: 'crystal', tint: '#9fdcff', seed: 4 }, ...AHEAD, ['size', { start: 0, end: 1 }, ['window', { from: 0, to: 1, edge: 0.3 }]], stretch(0, 1, 2.2), glow(0.4), even(1)),
    burst('Сияние холода', 1, 0.05, 1, [1.1], { ...CAST, ...at(-2.2, 1.2), for: 0.68, burstShape: 'light', tint: '#4fa8ff', seed: 2 }, swell(0.1, 1.5), glow(0.5), ['lamp', { color: '#6fbcff', power: 2, reach: 4.5 }], even(0.7)),
    burst('Бросок', 1, 0.72, 0.22, [1.3, 1.9], { ...CAST, ...at(-2.2, 1.2), burstShape: 'star', tint: '#a8dcff', seed: 3 }, glow(0.9), gone(0.9)),
    trail('Морозный след', ice, 90, 0.75, [0.2, 0.62], 0, { ...SMOKE, ...at(-2.2, 1.2), tint: '#b9dcf0', spin: 30, seed: 21 }, ball(0.06, 0.2), sheet(), puffed(0.34, 0.3)),
    body('Копьё', ice, [0.46], { ...SOLID, ...at(-2.2, 1.2), burstShape: 'crystal', tint: '#9fdcff', seed: 4 }, ...AHEAD, stretch(0, 1, 2.2), glow(0.4), even(1)),
    body('Малые осколки', ice, [0.17, 0.17], { ...SOLID, ...at(-2.75, 1.2), particleCount: 6, burstShape: 'crystal', tint: '#c4ecff', seed: 14 }, ball(0.36, 0, { even: 0.9 }), ...AHEAD, stretch(0, 1, 1.6), glow(0.4), even(1)),
    body('Сияние копья', ice, [1.5], { ...at(-2.2, 1.2), burstShape: 'light', tint: '#4fa8ff', seed: 8 }, glow(0.3), ['lamp', { color: '#6fbcff', power: 2.4, reach: 5 }], even(0.6)),
    trail('Снежинки', ice, 170, 0.8, [0.07, 0.03], 0, { ...at(-2.2, 1.2), burstShape: 'snow', tint: '#dff4ff', spin: 160, seed: 7 }, ball(0.12, 0.7), fall(0.7), curl(1.6, 1.2, 0.6), glow(0.4), blink(0.8, 10, 0.5)),
    trail('Блёстки', ice, 60, 0.45, [0.2, 0.08], 0.1, { ...at(-2.2, 1.2), burstShape: 'glint', tint: '#ffffff', seed: 17 }, ball(0.18, 0.2), glow(1.3), blink(1, 12, 0.7)),
    burst('Шипы', 19, 1.08, 1.45, [0.52, 0.48], { ...AFTER, ...SOLID, ...at(2.2, 1.2), births: 0.03, burstShape: 'crystal', tint: '#8fd2ff', seed: 6 }, ball(0.52, 0, { even: 0.8 }), ['face', { by: 'out', how: 'tip', rise: 0, roll: 0 }], ['size', { start: 0, end: 1 }, ['window', { from: 0, to: 0.9, edge: 0.07 }]], stretch(0, 1, 0.9), glow(0.3), ['opacity', { start: 0, end: 1 }, ['window', { from: 0, to: 1, edge: 0.3 }]]),
    burst('Осколки', 46, 1.07, 1, [0.15, 0.07], { ...HIT, ...SOLID, ...at(2.2, 1.2), births: 0.02, renderMode: 'mesh3d', meshShape: 'shard', tint: '#b4e6ff', spin: 620, seed: 12 }, ball(0.12, 4.8, { even: 0.1 }), fall(6.5), brake(0.9), glow(0.3), live(1, 0.05)),
    burst('Ледяные искры', 120, 1.07, 0.6, [0.03, 0.012], { ...HIT, ...at(2.2, 1.2), births: 0.03, burstShape: 'spark', tint: '#a8e0ff', seed: 5 }, ball(0.1, 5.6, { even: 0 }), fall(2), brake(1.9), stretch(1, 24, 0.2), glow(1.6), gone()),
    burst('Кольцо холода', 1, 1.07, 0.4, [0.5, 3], { ...HIT, ...at(2.2, 1.2), burstShape: 'shock', tint: '#7cc8ff', seed: 7 }, glow(0.9), gone(0.9)),
    burst('Вспышка', 1, 1.07, 0.55, [2.2, 3], { ...HIT, ...at(2.2, 1.2), burstShape: 'light', tint: '#6fbcff' }, glow(0.5), flash('#7cc8ff', 4, 6), flare(0.8)),
    burst('Снег оседает', 60, 1.2, 1.5, [0.08, 0.05], { ...LEFT, ...at(2.2, 1.3), births: 0.2, burstShape: 'snow', tint: '#e6f6ff', spin: 90, seed: 19 }, ball(0.7, 0.5), fall(0.7), curl(1.1, 1, 0.5), glow(0.7), live(0.9, 0.2)),
  ] },
  { id: 'stormball', group: 'battle', title: 'Шар молний', about: 'Разряды сходятся в шар, он летит и рвётся сетью молний', long: 2.6, seen: 1.42, view: [2, 1.2, 2], lit: true, flight: between(2.2, 1.2), layers: [
    burst('Разряды сходятся', 26, 0, 0.16, [0.03, 0.03], { ...CAST, ...at(-2.2, 1.2), births: 0.52, tint: '#7f9dff', seed: 11 }, ball(0.75, 0, { even: 0.15 }), ['bolt', { to: 'middle', x: 0, y: 0, z: 0, jag: 0.5, forks: 2, width: 0.016, rate: 26 }], glow(1.5), blink(1, 30, 0.8)),
    burst('Искры летят в ладонь', 50, 0, 0.45, [0.03, 0.014], { ...CAST, ...at(-2.2, 1.2), births: 0.45, tint: '#a8c4ff', seed: 9 }, ring(0.9, 0, { around: -0.4, even: 0 }), ['orbit', { axis: 'z', speed: -4, pull: 12, lift: 0 }], stretch(0.5, 8), glow(1.8), live(1, 0.2)),
    burst('Шар растёт', 1, 0.1, 1.4, [0.56], { ...CAST, ...at(-2.2, 1.2), for: 0.6, renderMode: 'mesh3d', meshShape: 'globe', seed: 4, spin: 120 }, swell(0.1, 2), stream('veins', 3, 1.6, 0.3, { soft: 0.3, fade: 0, rim: 0.4 }), heat('storm', 0.05), glow(1), even(1)),
    burst('Свет в ладони', 1, 0.05, 1, [1.2], { ...CAST, ...at(-2.2, 1.2), for: 0.66, burstShape: 'light', tint: '#5f7bff', seed: 2 }, swell(0.1, 1.6), glow(0.7), ['lamp', { color: '#7fa6ff', power: 2.4, reach: 5 }, ['flicker', { speed: 18, depth: 0.5 }]], even(0.9)),
    body('Шар', storm, [0.56], { ...at(-2.2, 1.2), renderMode: 'mesh3d', meshShape: 'globe', seed: 4, spin: 240 }, stream('veins', 3, 2.4, 0.3, { soft: 0.3, fade: 0, rim: 0.4 }), heat('storm', 0.05), glow(1), even(1)),
    body('Сердце', storm, [0.5], { ...at(-2.2, 1.2), burstShape: 'glow', tint: '#bcd0ff', seed: 5 }, glow(1.2), blink(1, 20, 0.4)),
    body('Сияние', storm, [2], { ...at(-2.2, 1.2), burstShape: 'light', tint: '#4f6bff', seed: 8 }, glow(0.3), ['lamp', { color: '#7fa6ff', power: 3, reach: 5.5 }, ['flicker', { speed: 20, depth: 0.4 }]], even(0.7)),
    trail('Разряды вокруг', storm, 70, 0.11, [0.03, 0.03], 1, { ...at(-2.2, 1.2), tint: '#8fabff', seed: 13 }, ball(0.62, 0, { even: 0.1 }), ['bolt', { to: 'middle', x: 0, y: 0, z: 0, jag: 0.6, forks: 2, width: 0.014, rate: 30 }], glow(1.5), blink(1, 30, 0.8)),
    trail('След', storm, 300, 0.42, [0.5, 0.05], 0.05, { ...at(-2.2, 1.2), burstShape: 'glow', tint: '#3a55e8', seed: 12 }, ball(0.05, 0.1), glow(0.3), gone(0.3)),
    trail('Искры следа', storm, 170, 0.55, [0.032, 0.012], 0, { ...at(-2.2, 1.2), tint: '#a8c4ff', seed: 7 }, ball(0.2, 1.2), curl(4, 1.4, 1), stretch(0.5, 8), glow(2), blink(1, 20, 0.8)),
    burst('Молнии во все стороны', 22, 1.3, 0.2, [0.03, 0.03], { ...HIT, ...at(2.2, 1.2), births: 0.34, tint: '#7f9dff', seed: 23 }, ball(1.55, 0, { even: 0.2 }), ['bolt', { to: 'middle', x: 0, y: 0, z: 0, jag: 0.5, forks: 4, width: 0.03, rate: 22 }], glow(1.7), blink(1, 30, 0.7)),
    burst('Плазма', 18, 1.3, 0.6, [0.3, 0.8], { ...HIT, ...at(2.2, 1.2), births: 0.04, burstShape: 'blast', tint: '#4f6bff', spin: 30, seed: 12 }, ball(0.2, 2.2, { even: 0.3 }), brake(4.4), heat('storm', 0.05, 0.8), ['erode', { grain: 2, soft: 0.12 }, ['window', { from: 0.4, to: 1, edge: 0.4 }]], glow(0.8), live(0.8, 0.06)),
    burst('Кольцо', 1, 1.3, 0.45, [0.5, 3.6], { ...HIT, ...at(2.2, 1.2), burstShape: 'shock', tint: '#7f9dff', seed: 7 }, glow(1), gone()),
    burst('Искры взрыва', 150, 1.3, 0.8, [0.03, 0.012], { ...HIT, ...at(2.2, 1.2), births: 0.06, burstShape: 'spark', tint: '#a8c4ff', seed: 5 }, ball(0.1, 5.8, { even: 0 }), fall(2.4), brake(1.7), stretch(1.1, 26, 0.2), glow(1.8), gone()),
    burst('Вспышка', 1, 1.3, 0.7, [2.8, 3.6], { ...HIT, ...at(2.2, 1.2), burstShape: 'light', tint: '#6f8dff' }, glow(0.5), flash('#8fabff', 5, 7, 1.6), flare(0.8)),
    burst('Остаточные разряды', 26, 1.6, 0.12, [0.03, 0.03], { ...LEFT, ...at(2.2, 1.2), births: 0.85, tint: '#7f9dff', seed: 31 }, ball(0.7, 0, { even: 0.4 }), ['bolt', { to: 'near', x: 0, y: 0, z: 0, jag: 0.6, forks: 1, width: 0.012, rate: 26 }], glow(1.3), blink(0.9, 30, 0.9)),
  ] },
  { id: 'arcane', group: 'battle', title: 'Магический снаряд', about: 'Знак под рукой, светлый снаряд по дуге и вспышка знака на цели', long: 2.8, seen: 1.05, view: [1.9, 1.7, 0.1], lit: true, flight: { ...between(2.2, 1.1), arc: 1.1 }, layers: [
    burst('Знак', 1, 0, 1.4, [1.5], { ...CAST, ...at(-2.2, 1.1), for: 0.85, burstShape: 'rune', tint: '#b06bff', spin: 130, seed: 3 }, ['size', { start: 0.3, end: 1 }, ['window', { from: 0, to: 0.58, edge: 0.12 }]], glow(1.3), ['opacity', { start: 0, end: 1 }, ['window', { from: 0, to: 0.58, edge: 0.14 }]]),
    burst('Пыльца летит в ладонь', 80, 0, 0.5, [0.034, 0.014], { ...CAST, ...at(-2.2, 1.1), births: 0.4, tint: '#e0b0ff', seed: 9 }, ring(0.9, 0, { around: 0.4, even: 0 }), ['orbit', { axis: 'z', speed: 3, pull: 11, lift: 0 }], glow(1.8), live(1, 0.2)),
    burst('Свет в ладони', 1, 0.05, 1, [1], { ...CAST, ...at(-2.2, 1.1), for: 0.62, burstShape: 'light', tint: '#c04bff', seed: 2 }, swell(0.1, 1.5), glow(1), ['lamp', { color: '#c47bff', power: 2, reach: 4.5 }], even(0.9)),
    trail('Шлейф', magic, 200, 0.5, [0.44, 0.05], 0, { ...at(-2.2, 1.1), burstShape: 'glow', tint: '#8a2be8', seed: 12 }, ball(0.03, 0.1), glow(0.5), gone(0.34)),
    trail('Светлая нить', magic, 200, 0.34, [0.2, 0.03], 0, { ...at(-2.2, 1.1), burstShape: 'glow', tint: '#ffb0f0', seed: 13 }, glow(1), gone(0.55)),
    trail('Пыльца', magic, 190, 0.95, [0.036, 0.01], 0, { ...at(-2.2, 1.1), tint: '#e6b8ff', seed: 7 }, ball(0.1, 0.5), fall(0.5), curl(2, 1.2, 0.6), glow(1.8), blink(1, 12, 0.7)),
    trail('Звёздочки', magic, 34, 0.6, [0.26, 0.08], 0, { ...at(-2.2, 1.1), burstShape: 'glint', tint: '#ffffff', seed: 17 }, ball(0.2, 0.3), glow(1.3), blink(1, 12, 0.7)),
    body('Снаряд', magic, [0.62], { ...at(-2.2, 1.1), burstShape: 'glow', tint: '#ffd0fb', seed: 5 }, glow(1.8), ['pop', { power: 0.25, speed: 6 }], even(1)),
    body('Сияние', magic, [1.8], { ...at(-2.2, 1.1), burstShape: 'light', tint: '#a03bff', seed: 8 }, glow(0.4), ['lamp', { color: '#c47bff', power: 2.6, reach: 5 }], even(0.8)),
    burst('Знак на цели', 1, 1.35, 0.9, [1.9, 2.4], { ...HIT, ...at(2.2, 1.1), burstShape: 'rune', tint: '#b06bff', spin: -60, seed: 3 }, glow(1.4), ['opacity', { start: 0, end: 1 }, ['kick', { peak: 0.08, fall: 2 }]]),
    burst('Лучи', 1, 1.35, 0.3, [1.6, 2.8], { ...HIT, ...at(2.2, 1.1), burstShape: 'star', tint: '#f0c0ff', seed: 3 }, glow(1), gone()),
    burst('Кольцо', 1, 1.35, 0.5, [0.4, 3.2], { ...HIT, ...at(2.2, 1.1), burstShape: 'shock', tint: '#c47bff', seed: 7 }, glow(0.9), gone()),
    burst('Брызги света', 16, 1.35, 0.8, [0.14, 0.04], { ...HIT, ...at(2.2, 1.1), births: 0.02, burstShape: 'glow', tint: '#d88bff', seed: 15 }, ball(0.1, 4.4, { even: 0.8 }), brake(2.2), fall(1.4), ['tail', { time: 0.2, width: 0.7 }], glow(2), gone(1, 0.2)),
    burst('Вспышка', 1, 1.35, 0.6, [2.4, 3.2], { ...HIT, ...at(2.2, 1.1), burstShape: 'light', tint: '#a84bff' }, glow(0.5), flash('#c47bff', 4, 6), flare(0.8)),
    burst('Пыльца оседает', 110, 1.4, 1.3, [0.036, 0.01], { ...LEFT, ...at(2.2, 1.1), births: 0.1, tint: '#e6b8ff', seed: 19 }, ball(0.3, 1.9, { even: 0 }), brake(2), fall(0.5), curl(1.6, 1.2, 0.6), glow(1.8), blink(1, 11, 0.7)),
  ] },
  { id: 'gunshot', group: 'battle', title: 'Выстрел', about: 'Вспышка у ствола, гильза, трассер, искры и пыль от попадания', long: 1.5, seen: 0.085, view: [1.25, 1.2, -1.75], lit: true, flight: between(2.6, 1.2), layers: [
    ...muzzle(1, 0),
    ...bullet('Трассер', 0.05, 2.6),
    ...strike('', 0.17, 2.6),
    burst('Дырка тлеет', 1, 0.18, 1.1, [0.2, 0.12], { ...LEFT, ...at(2.6, 1.2), burstShape: 'glow', tint: '#ff6a1e', seed: 2 }, glow(1), gone(0.9)),
  ] },
  { id: 'volley', group: 'battle', title: 'Очередь', about: 'Шесть выстрелов подряд с разбросом, гильзы сыплются', long: 1.9, seen: 0.52, view: [1.5, 1.1, 1.9], lit: true, flight: { ...between(2.6, 1.2), shots: 6, pause: 0.085, spread: 0.3 }, layers: [
    ...muzzle(6, 0.085),
    ...Array.from({ length: 6 }, (_, i) => bullet(`Трассер ${i + 1}`, 0.05 + i * 0.085, 2.6, false)).flat(),
    ...Array.from({ length: 6 }, (_, i) => strike(` ${i + 1}`, 0.17 + i * 0.085, 2.6, 0.55)).flat(),
  ] },
  { id: 'meteor', group: 'battle', title: 'Метеор', about: 'Горящий камень падает с неба, земля трескается и летят обломки', long: 3.2, seen: 0.62, view: [2.3, 2.1, 0.1], lit: true, flight: { from: { x: -1.8, y: 5, z: 0 }, to: { x: 1, y: 0.35, z: 0 }, arc: 0 }, layers: [
    burst('Пыль по земле', 80, 0.92, 1.6, [0.24, 1], { ...AFTER, ...SMOKE, ...at(1, 0.14), births: 0.1, tint: '#a8927a', spin: 24, seed: 21, ...lies }, ring(0.25, 5.4, { even: 0.25 }), brake(2.9), wind(0.12), sheet(), puffed(0.45)),
    burst('Дым тает', 20, 1.3, 1.6, [0.9, 1.7], { ...AFTER, ...SMOKE, ...at(1, 0.9), births: 0.2, tint: '#544b47', spin: 14, seed: 33 }, dome(0.7, 0.3, { even: 0.8 }), wind(0.5, 0.05), sheet(), puffed(0.75)),
    burst('Вспышка в небе', 1, 0, 0.3, [1.4, 2.2], { ...CAST, ...at(-1.8, 5), burstShape: 'star', tint: '#ffb25a', seed: 3 }, glow(1), gone(0.9)),
    trail('Дымный след', fallen, 60, 1.3, [0.5, 1.25], 0, { ...SMOKE, ...at(-1.8, 5), tint: '#4a403b', spin: 26, seed: 24 }, ball(0.18, 0.3), wind(0.25), sheet(), puffed(0.6, 0.3)),
    trail('Пламя', fallen, 130, 0.5, [1, 0.2], 0.15, { ...SOLID, burstShape: 'blast', ...at(-1.8, 5), tint: '#4a423e', spin: 50, seed: 12 }, ball(0.24, 0.5), ['heat', { ...FIRE, lift: 0.34, cool: 0.9 }], ['erode', { grain: 1.8, soft: 0.14 }, ['window', { from: 0.5, to: 1, edge: 0.4 }]], glow(1.5), live(1, 0.05)),
    body('Камень', fallen, [0.95], { ...STONES, ...at(-1.8, 5), tint: '#8a5a44', spin: 200, seed: 7 }, sheet('own'), even(1)),
    body('Сияние', fallen, [3], { ...at(-1.8, 5), burstShape: 'light', tint: '#ff7a24', seed: 8 }, glow(0.3), ['lamp', { color: '#ff8a34', power: 4, reach: 7 }], even(0.75)),
    trail('Искры хвоста', fallen, 200, 0.8, [0.04, 0.014], 0, { ...at(-1.8, 5), tint: '#ffb04a', seed: 17 }, ball(0.25, 1.4), curl(3, 1.2, 0.8), stretch(0.5, 8), glow(2), blink(1, 14, 0.6)),
    burst('Раскалённые трещины', 1, 0.9, 2.2, [2.6, 2.7], { ...LEFT, ...at(1, 0.01), burstShape: 'crack', tint: '#ff6a1e', seed: 3 }, FLAT, glow(1.6), ['opacity', { start: 0, end: 1 }, ['kick', { peak: 0.03, fall: 1.4 }]]),
    burst('Волна по земле', 1, 0.9, 0.55, [0.5, 5.6], { ...HIT, ...at(1, 0.03), burstShape: 'shock', tint: '#ffb26a', seed: 7 }, FLAT, glow(0.9), gone()),
    burst('Огненные клубы', 34, 0.9, 1.2, [0.44, 1.25], { ...HIT, ...SOLID, burstShape: 'blast', ...at(1, 0.35), births: 0.06, tint: '#4a423e', spin: 24, seed: 12 }, dome(0.45, 2.9, { even: 0.1 }), brake(4.2), wind(0.55), ['heat', { a: '#160503', b: '#c22a06', c: '#ff8a1c', d: '#ffe9ac', lift: 0.36, cool: 1.05 }], ['erode', { grain: 2, soft: 0.1 }, ['window', { from: 0.62, to: 1, edge: 0.3 }]], glow(1.5), live(1, 0.06)),
    burst('Камни', 24, 0.9, 1.5, [0.3, 0.26], { ...HIT, ...STONES, ...at(1, 0.15), births: 0.03, tint: '#9a7c6a', spin: 380, seed: 17 }, dome(0.25, 5.6, { even: 0.3 }), fall(8), ['floor', { level: 0.08, bounce: 0.35, friction: 0.5 }], sheet('own'), live(1, 0.05)),
    burst('Горящие брызги', 16, 0.9, 1, [0.16, 0.07], { ...HIT, ...at(1, 0.4), births: 0.02, burstShape: 'glow', tint: '#ff9a3c', seed: 15 }, dome(0.25, 6.4, { even: 0.7 }), fall(4.5), brake(0.9), ['tail', { time: 0.2, width: 0.7 }], glow(2.2), gone(1, 0.3)),
    burst('Искры', 190, 0.9, 0.9, [0.034, 0.012], { ...HIT, ...at(1, 0.4), births: 0.05, burstShape: 'spark', tint: '#ffa23c', seed: 5 }, dome(0.2, 7, { even: 0 }), fall(3), brake(1.4), stretch(1.3, 30, 0.2), glow(1.8), gone()),
    burst('Волна воздуха', 1, 0.9, 0.5, [3.2], { ...HIT, ...at(1, 0.6), seed: 2 }, swell(0.5, 2.9), bend('wave', 1.4), gone()),
    burst('Вспышка', 1, 0.9, 0.9, [3.4, 4.4], { ...HIT, ...at(1, 0.7), burstShape: 'light', tint: '#ff8a34' }, glow(0.3), flash('#ff8a34', 5, 8, 1.8), flare(0.65)),
  ] },
  { id: 'toonshot', group: 'battle', title: 'Рисованный файрбол', about: 'Плоский огненный шар с обводкой, клубы и звезда удара', long: 1.7, seen: 0.78, view: [1.5, 1.1, 0.1], flight: between(2.2, 1.1), layers: [
    burst('Искры в ладонь', 10, 0, 0.36, [0.14, 0.05], { ...CAST, ...SOLID, ...at(-2.2, 1.1), births: 0.24, burstShape: 'toon', seed: 9 }, ring(0.8, 0, { around: 0.4, even: 0.7 }), ['orbit', { axis: 'z', speed: 3, pull: 14, lift: 0 }], ['tinge', flat('#ffb52e')], inked(0.09), drawn),
    burst('Шар растёт', 1, 0.05, 1, [0.66], { ...CAST, ...SOLID, ...at(-2.2, 1.1), for: 0.4, burstShape: 'toon', seed: 4, spin: 200 }, swell(0.1, 2), ['tinge', flat('#f2661a')], inked(0.06), drawn, even(1)),
    burst('Жар в шаре', 1, 0.05, 1, [0.36], { ...CAST, ...SOLID, ...at(-2.2, 1.1), for: 0.4, burstShape: 'toon', seed: 5, spin: -200 }, swell(0.1, 2), ['tinge', flat('#ffe27a')], drawn, even(1)),
    trail('Хвост', toon, 40, 0.32, [0.62, 0.1], 0.25, { ...SOLID, ...at(-2.2, 1.1), burstShape: 'toon', spin: 120, seed: 12 }, ball(0.1, 0.5), ['tinge', flat('#d8401c')], inked(0.07)),
    trail('Жаркий хвост', toon, 40, 0.24, [0.46, 0.08], 0.35, { ...SOLID, ...at(-2.2, 1.1), burstShape: 'toon', spin: 120, seed: 13 }, ball(0.06, 0.3), ['tinge', flat('#ff9a2a')]),
    body('Шар', toon, [0.72], { ...SOLID, ...at(-2.2, 1.1), burstShape: 'toon', spin: 300, seed: 4 }, ['tinge', flat('#f2661a')], inked(0.055), drawn, even(1)),
    body('Жар', toon, [0.44], { ...SOLID, ...at(-2.12, 1.1), burstShape: 'toon', spin: -300, seed: 5 }, ['tinge', flat('#ffe27a')], drawn, even(1)),
    burst('Дымные клубы', 9, 1.02, 0.6, [0.5, 0.7], { ...AFTER, ...SOLID, ...at(2.2, 1.1), births: 0.05, burstShape: 'toon', tint: '#8a7a74', seed: 6 }, ball(0.4, 2.2, { even: 0.8 }), brake(4), wind(0.5), ['erode', { grain: 1.4, soft: 0.03 }, ['curve', { start: 0, mid: 0.1, end: 1 }]], ['ink', { width: 0.07, color: '#3a2a22', shade: 0.3 }], drawn),
    burst('Огненные клубы', 11, 0.95, 0.5, [0.56, 0.5], { ...HIT, ...SOLID, ...at(2.2, 1.1), births: 0.03, burstShape: 'toon', seed: 4 }, ring(0.4, 4.4, { even: 0.8 }), brake(5), ['ramp', { a: '#fff4c0', b: '#ffb52e', c: '#f2601a', d: '#a8280c' }, 'life'], ['erode', { grain: 1.4, soft: 0.03 }, ['curve', { start: 0, mid: 0.05, end: 1 }]], ['ink', { width: 0.07, color: '#4a1410', shade: 0 }], drawn),
    burst('Звезда удара', 1, 0.95, 0.34, [2.3, 2.7], { ...HIT, ...SOLID, ...at(2.2, 1.1), burstShape: 'clash', rotationStart: 8, seed: 5 }, ['tones', { count: 4, soft: 0.02 }], ['heat', { a: '#d8341a', b: '#f2601a', c: '#ffb52e', d: '#fff4c0', lift: 0.05, cool: 0 }], ['size', { start: 0.2, end: 1 }, ['spring', { times: 1.6, fall: 7 }]], inked(0.04, '#3a1a10'), drawn),
    burst('Искры', 9, 0.97, 0.5, [0.2, 0.08], { ...HIT, ...SOLID, ...at(2.2, 1.1), burstShape: 'toon', seed: 16 }, ring(0.5, 5, { even: 0.7 }), brake(2.4), fall(3), ['tinge', flat('#ffb52e')], inked(0.09), drawn),
  ] },
  { id: 'pixelshot', group: 'battle', title: 'Пиксельный снаряд', about: 'Огонёк из крупных точек летит и рвётся. Включает «Пиксель-арт» у всего эффекта', long: 1.5, seen: 0.78, view: [1.5, 1, 0.1], pixel: { height: 96, palette: 'original' }, flight: between(2.2, 1), layers: [
    burst('Точки в ладонь', 14, 0, 0.34, [0.09, 0.07], { ...CAST, ...SOLID, ...at(-2.2, 1), births: 0.24, renderMode: 'mesh3d', meshShape: 'chip', seed: 9 }, ring(0.8, 0, { around: 0.4, even: 0.6 }), ['orbit', { axis: 'z', speed: 3, pull: 14, lift: 0 }], ['ramp', { a: '#d8401c', b: '#ff8a1e', c: '#ffe27a', d: '#ffffff' }, 'life'], drawn),
    burst('Огонёк растёт', 1, 0.05, 1, [0.6], { ...CAST, ...SOLID, ...at(-2.2, 1), for: 0.4, burstShape: 'toon', seed: 4, spin: 200 }, swell(0.1, 2), ['tinge', flat('#ff8a1e')], drawn, even(1)),
    trail('Хвост', toon, 44, 0.34, [0.56, 0.12], 0.2, { ...SOLID, ...at(-2.2, 1), burstShape: 'toon', spin: 120, seed: 12 }, ball(0.08, 0.3), ['ramp', { a: '#ffd23c', b: '#f2661a', c: '#a8280c', d: '#4a1c20' }, 'life']),
    trail('Искры', toon, 40, 0.5, [0.08, 0.06], 0, { ...SOLID, ...at(-2.2, 1), renderMode: 'mesh3d', meshShape: 'chip', seed: 7 }, ball(0.15, 1.4), fall(2), ['ramp', { a: '#ffffff', b: '#ffe27a', c: '#ff8a1e', d: '#a8280c' }, 'life']),
    body('Огонёк', toon, [0.66], { ...SOLID, ...at(-2.2, 1), burstShape: 'toon', spin: 300, seed: 4 }, ['tinge', flat('#ff8a1e')], drawn, even(1)),
    body('Жар', toon, [0.4], { ...SOLID, ...at(-2.14, 1), burstShape: 'toon', spin: -300, seed: 5 }, ['tinge', flat('#fff2a0')], drawn, even(1)),
    burst('Дым', 8, 1.02, 0.45, [0.45, 0.6], { ...AFTER, ...SOLID, ...at(2.2, 1.05), births: 0.05, burstShape: 'toon', tint: '#6a5a68', seed: 6 }, ball(0.35, 1.5, { even: 0.8 }), brake(4), wind(0.5), ['erode', { grain: 1.2, soft: 0.02 }, ['curve', { start: 0, mid: 0.2, end: 1 }]], drawn),
    burst('Огненные клубы', 9, 0.95, 0.42, [0.46, 0.8], { ...HIT, ...SOLID, ...at(2.2, 1), births: 0.04, burstShape: 'toon', seed: 4 }, ball(0.2, 2.3, { even: 0.8 }), brake(4.5), ['ramp', { a: '#fffbe0', b: '#ffd23c', c: '#f2661a', d: '#8a2418' }, 'life'], ['erode', { grain: 1.2, soft: 0.02 }, ['curve', { start: 0, mid: 0, end: 1 }]], drawn),
    burst('Точки', 24, 0.95, 0.5, [0.1, 0.07], { ...HIT, ...SOLID, ...at(2.2, 1), births: 0.03, renderMode: 'mesh3d', meshShape: 'chip', seed: 9 }, ball(0.15, 4.6, { even: 0 }), fall(5), brake(1), ['ramp', { a: '#ffffff', b: '#ffe27a', c: '#ff8a1e', d: '#a8280c' }, 'life'], drawn),
  ] },
];
