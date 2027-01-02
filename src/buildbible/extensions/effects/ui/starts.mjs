// What a clean sheet begins with: fire, a blast, lightning, a hit… Each is one layer or several that belong together, made of the same nodes a
// person puts by hand, so every part of it can be changed after. The ground is at height 0. Data only, no page here.
import { aim, cling } from './aim.mjs';
import { BATTLE } from './battle.mjs';
import { clamp, readLayer, round, topZ, uid } from './effect.mjs';
import { FORMAT } from './format.mjs';
import { chain } from './flow.mjs';
import { bindKit, freshTitle } from './kits.mjs';
import { ring, disc, ball, dome, brake, fall, curl, stretch, flat, even, FLAT, burst, steady, standing, at, BARE, bend, blink, FLAMES, glow, gone, heat, lies, LIT, live, puffed, sheet, sized, SMOKE, SOLID, STONES, stream, wind } from './words.mjs';

/** In the order they are shown. ``long`` — seconds; ``steady`` — goes on for as long as the effect is, round and round; ``seen`` — the second of its still picture,
 *  ``view`` — half of the height it is seen in and the height of its middle;
 *  ``lit`` — it shines, so the camera needs its light; ``about`` — what it is good for, in words of a person. */
export const STARTS = [
  { id: 'fire', group: 'live', title: 'Огонь', about: 'Костёр или факел: языки, угли, дым и свет вокруг', long: 2.4, steady: true, seen: 1.3, view: [1.3, 1], lit: true, layers: [
    standing('Угли', [1.15], { whole: true, ...at(0, 0.02), burstShape: 'crack', tint: '#ff5a1c', seed: 4 }, FLAT, glow(1.2), ['opacity', { start: 0.35, end: 1 }, ['flicker', { speed: 4, depth: 0.5 }]]),
    steady('Дым', 12, 1.9, [0.45, 1.3], { ...SMOKE, ...at(0, 1.15), tint: '#3d3835', spin: 20, seed: 21, ...lies }, disc(0.14, 0.05), wind(0.8, 0.08), sheet(), puffed(0.5, 0)),
    steady('Задние языки', 6, 0.9, [1.2, 0.8], { ...FLAMES, ...at(0, 0.62), tint: '#ff9a5a', seed: 15, ...lies }, disc(0.1), wind(0.6), sheet('loop', 1.1), stretch(0, 3, 0.3), glow(0.9), puffed(0.8, 0)),
    steady('Языки', 9, 0.8, [0.95, 0.7], { ...FLAMES, ...at(0, 0.44), seed: 5, ...lies }, disc(0.16), wind(0.45), sheet('loop', 1.2), stretch(0, 3, 0.15), glow(1.3), puffed(0.95, 0)),
    steady('Малые языки', 12, 0.6, [0.5, 0.34], { ...FLAMES, ...at(0, 0.21), seed: 25, ...lies }, ring(0.42, 0, { even: 0 }), wind(0.25), sheet('loop', 1.4), glow(1.2), puffed(0.95, 0)),
    steady('Жар', 5, 0.7, [1.3, 1.6], { ...at(0, 0.4), burstShape: 'light', tint: '#ff6a1c', seed: 8, ...lies }, disc(0.1), glow(0.2), ['lamp', { color: '#ff8a34', power: 2.6, reach: 5 }, ['flicker', { speed: 7, depth: 0.35 }]], puffed(0.35, 0)),
    steady('Горячий воздух', 4, 1.3, [1.3, 2], { ...at(0, 1.1), seed: 18, ...lies }, disc(0.12), wind(1), bend('heat', 1), puffed(1, 0)),
    steady('Угольки', 42, 1.5, [0.032, 0.012], { ...at(0, 0.35), tint: '#ff9a3c', seed: 7, ...lies }, disc(0.3, 0.15), wind(1.3), curl(3, 1.3, 0.8), stretch(0.35, 6), glow(2), blink(1, 12, 0.7)),
  ] },
  { id: 'blast', group: 'live', title: 'Взрыв', about: 'Вспышка, огненные клубы стынут в сажу, обломки тянут дымные хвосты', long: 2.2, seen: 0.42, view: [1.9, 1.05], lit: true, layers: [
    burst('Пыль по земле', 90, 0.03, 1.6, [0.22, 0.95], { ...SMOKE, ...at(0, 0.14), births: 0.12, tint: '#b09a80', spin: 24, seed: 21, ...lies }, ring(0.25, 5.2, { even: 0.25 }), brake(2.9), wind(0.1), sheet(), puffed(0.42)),
    burst('Дым тает', 24, 0.5, 1.5, [0.9, 1.75], { ...SMOKE, ...at(0, 1), births: 0.25, tint: '#5d5450', spin: 14, seed: 33 }, dome(0.7, 0.3, { even: 0.8 }), wind(0.5, 0.05), sheet(), puffed(0.8)),
    burst('Огненные клубы', 34, 0.02, 1.35, [0.4, 1.2], { ...SOLID, burstShape: 'blast', ...at(0, 0.35), births: 0.06, tint: '#4a423e', spin: 24, seed: 12 }, dome(0.45, 2.7, { even: 0.1 }), brake(4.2), wind(0.55), ['heat', { a: '#160503', b: '#c22a06', c: '#ff8a1c', d: '#ffe9ac', lift: 0.36, cool: 1.05 }], ['erode', { grain: 2, soft: 0.1 }, ['window', { from: 0.66, to: 1, edge: 0.3 }]], glow(1.5), ['opacity', { start: 0, end: 1 }, ['window', { from: 0, to: 0.95, edge: 0.06 }]]),
    burst('Дымные хвосты', 420, 0.04, 0.95, [0.05, 0.3], { ...SMOKE, ...at(0, 0.4), births: 0.9, tint: '#7a6c62', spin: 30, seed: 8 }, ['born', { layer: 'Горящие обломки', when: 'along', carry: 0 }], wind(0.15), sheet(), puffed(0.55, 1)),
    burst('Горящие обломки', 11, 0.03, 0.95, [0.16, 0.07], { ...at(0, 0.4), births: 0.02, burstShape: 'glow', tint: '#ff9a3c', seed: 15 }, dome(0.25, 6.2, { even: 0.7 }), fall(4.5), brake(1), stretch(0.1, 2), glow(2.4), gone(1, 0.3)),
    burst('Искры', 190, 0.03, 0.9, [0.03, 0.012], { ...at(0, 0.4), births: 0.05, burstShape: 'spark', tint: '#ffa23c', seed: 5 }, dome(0.2, 6.8, { even: 0 }), fall(3), brake(1.4), stretch(1.3, 30, 0.2), glow(1.8), gone()),
    burst('Волна воздуха', 1, 0, 0.5, [3], { ...at(0, 0.6), seed: 2 }, ['size', { start: 0.6, end: 2.9 }, 'life'], bend('wave', 1.3), gone()),
    burst('Вспышка', 1, 0, 0.9, [3.2, 4.2], { ...at(0, 0.7), burstShape: 'light', tint: '#ff8a34' }, glow(0.3), ['lamp', { color: '#ff8a34', power: 4, reach: 7 }, ['kick', { peak: 0.06, fall: 1.8 }]], ['opacity', { start: 0, end: 0.6 }, ['kick', { peak: 0.06, fall: 4 }]]),
  ] },
  { id: 'sparks', group: 'live', title: 'Искры', about: 'Сноп искр бьёт вверх, скачет по полу и светит вокруг', long: 1.8, seen: 0.5, view: [1.35, 0.95], lit: true, layers: [
    burst('Искры', 260, 0, 1.3, [0.032, 0.012], { ...at(0, 0.06), births: 0.5, burstShape: 'spark', tint: '#ffb04a', particleSpeed: 5.4, particleSpread: 34, seed: 5 }, fall(7), brake(0.5), ['floor', { level: 0.02, bounce: 0.45, friction: 0.3 }], stretch(1, 24, 0.2), glow(2), gone()),
    burst('Огоньки', 50, 0.03, 1.5, [0.034, 0.014], { ...at(0, 0.2), births: 0.5, tint: '#ff8a34', particleSpeed: 2.2, particleSpread: 70, seed: 9 }, fall(1), brake(1.5), curl(2.2), glow(2), blink(1, 12, 0.7)),
    burst('Лёгкий дым', 9, 0.1, 1.5, [0.25, 1], { ...SMOKE, ...at(0, 0.2), births: 0.4, tint: '#6b6058', spin: 20, seed: 21 }, disc(0.1, 0.1), wind(0.9), sheet(), puffed(0.3)),
    burst('Вспышка', 5, 0, 0.35, [0.5, 0.8], { ...at(0, 0.08), births: 0.45, burstShape: 'star', tint: '#ffb45a', spin: 120, seed: 2 }, glow(0.9), ['lamp', { color: '#ffa04a', power: 2, reach: 4 }], gone(0.9)),
  ] },
  { id: 'smoke', group: 'live', title: 'Дым', about: 'Столб клубится и тает: труба, пожар, след', long: 3, steady: true, seen: 2, view: [1.7, 1.5], layers: [
    steady('Тёмный дым', 16, 2.3, [0.4, 1.9], { ...SMOKE, ...at(0, 0.1), tint: '#4d4744', spin: 20, seed: 51, ...lies }, disc(0.14, 0.1), wind(1, 0.14), curl(0.7, 0.6, 0.3), sheet(), puffed(0.8, 0.1)),
    steady('Светлые клубы', 15, 1.9, [0.3, 1.35], { ...SMOKE, ...at(0, 0.1), tint: '#a8a09a', spin: 26, seed: 21, ...lies }, disc(0.1, 0.08), wind(1.1, 0.12), curl(0.6, 0.7, 0.3), sheet(), puffed(0.7, 0.1)),
  ] },
  { id: 'lightning', group: 'live', title: 'Молния', about: 'Удар сверху, разряды по земле и раскалённые трещины', long: 1.1, seen: 0.1, view: [1.5, 1.2], lit: true, layers: [
    burst('Раскалённые трещины', 1, 0.06, 1, [1.5, 1.7], { ...at(0, 0.01), burstShape: 'crack', tint: '#ff6a2a', seed: 7 }, FLAT, glow(1.6), ['opacity', { start: 0, end: 0.9 }, ['kick', { peak: 0.06, fall: 1.4 }]]),
    burst('Разряды по земле', 7, 0.05, 0.5, [0.03, 0.03], { ...at(0, 0.05), births: 0.1, tint: '#6f8dff', seed: 11, ...lies }, ring(1.15, 0, { even: 0.8 }), ['bolt', { to: 'point', x: 0, y: 0.05, z: 0, jag: 0.55, forks: 2, width: 0.018, rate: 22 }, ['window', { from: 0, to: 0.9, edge: 0.05 }]], glow(1.4), blink(0.9, 30, 0.9)),
    burst('Тонкие разряды', 3, 0.03, 0.5, [0.03, 0.03], { ...at(0, 2.6), births: 0.06, tint: '#5f7bff', seed: 7, ...lies }, disc(0.5, 0, { even: 1 }), ['bolt', { to: 'point', x: 0, y: 0.02, z: 0, jag: 0.6, forks: 4, width: 0.014, rate: 20 }, ['window', { from: 0, to: 0.85, edge: 0.05 }]], glow(1.2), blink(0.8, 30, 0.9)),
    burst('Молния', 1, 0.03, 0.42, [0.03, 0.03], { ...at(0, 2.6), tint: '#7fa6ff', seed: 7 }, ['bolt', { to: 'point', x: 0, y: 0, z: 0, jag: 0.5, forks: 8, width: 0.034, rate: 16 }, ['window', { from: 0, to: 0.8, edge: 0.05 }]], glow(1.8), ['lamp', { color: '#7fa6ff', power: 3, reach: 6 }], blink(1, 22, 0.55)),
    burst('Искры', 90, 0.06, 0.8, [0.03, 0.012], { ...at(0, 0.05), births: 0.05, burstShape: 'spark', tint: '#ffa860', particleSpeed: 4, particleSpread: 75, seed: 5 }, fall(5), brake(1.1), stretch(0.9, 20, 0.2), glow(1.6), gone()),
    burst('Вспышка', 1, 0.05, 0.3, [1.5, 0.7], { ...at(0, 0.06), burstShape: 'star', tint: '#cfe0ff' }, glow(0.9), gone()),
  ] },
  { id: 'splash', group: 'live', title: 'Всплеск', about: 'Вода встаёт короной и расходится кругами', long: 1.6, seen: 0.42, view: [1.45, 0.62], layers: [
    burst('Круги', 5, 0.08, 1.2, [0.9, 3.9], { ...SOLID, ...at(0, 0.01), births: 0.6, asset: 'set/ripple 4x4.webp', tint: '#9fd2ea', seed: 3 }, FLAT, ['sheet', { take: 'life', columns: 4, rows: 4, count: 14, smooth: 1, times: 1, lift: 0 }, 'life'], gone(0.75, 0.05)),
    burst('Корона', 1, 0, 1.15, [2.5, 2.8], { ...SOLID, ...at(0, 0.53), asset: 'set/splash 4x4.webp', tint: '#cdeafa', seed: 1 }, sheet(), ['opacity', { start: 0, end: 1 }, ['window', { from: 0, to: 0.92, edge: 0.06 }]]),
    burst('Капли', 60, 0.14, 1, [0.15, 0.1], { ...SOLID, ...at(0, 0.2), births: 0.08, asset: 'set/drops 4x4.webp', tint: '#cdeafa', particleSpeed: 4.2, particleSpread: 40, spin: 160, seed: 7 }, fall(8), sheet('own'), live(1, 0.06)),
    burst('Мелкие брызги', 160, 0.12, 0.85, [0.032, 0.015], { ...at(0, 0.2), births: 0.1, tint: '#a9dcf2', particleSpeed: 4.6, particleSpread: 50, seed: 4 }, fall(8), stretch(0.35, 6), glow(0.6), gone()),
    burst('Водяная пыль', 12, 0.1, 0.9, [0.5, 1.2], { ...SMOKE, ...at(0, 0.3), births: 0.1, tint: '#bfe2f2', seed: 9 }, dome(0.4, 0.9), brake(2), sheet(), puffed(0.14)),
  ] },
  { id: 'shock', group: 'live', title: 'Ударная волна', about: 'Кольцо света бежит по земле, гонит пыль и камни', long: 1.3, seen: 0.2, view: [2, 0.5], lit: true, layers: [
    burst('Трещины', 1, 0, 1.25, [2, 2.1], { ...at(0, 0.01), burstShape: 'crack', tint: '#5f9dff', seed: 3 }, FLAT, glow(1.1), ['opacity', { start: 0, end: 0.9 }, ['kick', { peak: 0.06, fall: 1.6 }]]),
    burst('Волна по земле', 1, 0, 0.6, [0.5, 5.4], { ...at(0, 0.03), burstShape: 'shock', tint: '#5f9dff', seed: 7 }, FLAT, glow(1), gone()),
    burst('Пыль', 90, 0.02, 1.2, [0.2, 0.85], { ...SMOKE, ...at(0, 0.12), births: 0.06, tint: '#a39c94', spin: 24, seed: 21, ...lies }, ring(0.25, 6, { even: 0.3 }), brake(3.2), wind(0.15), sheet(), puffed(0.5)),
    burst('Камни', 26, 0.02, 1.1, [0.13, 0.11], { ...STONES, ...at(0, 0.08), births: 0.04, spin: 420, seed: 7 }, dome(0.3, 4, { even: 0.2 }), fall(8), ['floor', { level: 0.05, bounce: 0.35, friction: 0.5 }], sheet('own'), live(1, 0.05)),
    burst('Волна воздуха', 1, 0, 0.5, [3], { ...at(0, 0.3), seed: 2 }, ['size', { start: 0.3, end: 2.4 }, 'life'], bend('wave', 1.3), gone()),
    burst('Обруч', 1, 0, 0.45, [0.4, 3.6], { renderMode: 'mesh3d', meshShape: 'hoop', ...at(0, 0.14), tint: '#bfe6ff', seed: 3 }, stream('streaks', 4, 0.3, 0.25, { soft: 0.5, fade: 0 }), glow(0.8), gone(0.7)),
    burst('Искры', 80, 0, 0.6, [0.032, 0.012], { ...at(0, 0.1), births: 0.03, burstShape: 'spark', tint: '#9fd0ff', seed: 5 }, dome(0.15, 5, { even: 0 }), fall(3), brake(1.8), stretch(0.9, 20, 0.2), glow(1.6), gone()),
    burst('Вспышка', 1, 0, 0.35, [1.8, 2.6], { ...at(0, 0.2), burstShape: 'light', tint: '#8fc4ff' }, glow(0.8), ['lamp', { color: '#7fb4ff', power: 3, reach: 6 }], gone(0.9)),
  ] },
  { id: 'whirl', group: 'live', title: 'Вихрь', about: 'Смерч: туча, струи пыли по кругу и летящие обломки', long: 2.6, steady: true, seen: 1.4, view: [2.15, 1.75], lit: true, layers: [
    steady('Туча сверху', 26, 2, [1.1, 1.5], { ...SMOKE, ...at(0, 2.75), tint: '#4f4a48', spin: 10, seed: 44, ...lies }, ring(1.25, 0, { even: 0 }), ['orbit', { axis: 'y', speed: 1.5, pull: 1.5, lift: 0 }], stretch(0.25, 2), sheet(), puffed(0.5, 0)),
    steady('Тёмная середина', 90, 1.9, [0.4, 1.3], { ...SMOKE, ...at(0, 0.05), tint: '#4a4038', seed: 31, ...lies }, ring(0.16, 0, { even: 0 }), ['throw', { x: 0, y: 1.45, z: 0 }], ['orbit', { axis: 'y', speed: 2.1, pull: 20, lift: 0 }, ['curve', { start: 1, mid: 0.5, end: 0.2 }]], sheet(), puffed(0.75, 0)),
    steady('Струи пыли', 330, 1.9, [0.1, 0.34], { ...SMOKE, ...at(0, 0.05), tint: '#94806b', seed: 21, ...lies }, ring(0.2, 0, { even: 0 }), ['throw', { x: 0, y: 1.3, z: 0 }], ['orbit', { axis: 'y', speed: 3.1, pull: 20, lift: 0.15 }, ['curve', { start: 1, mid: 0.55, end: 0.24 }]], stretch(0.9, 9), sheet(), puffed(0.5, 0)),
    steady('Светлые струи', 46, 1.9, [0.08, 0.24], { ...SMOKE, ...at(0, 0.05), tint: '#e8d8c0', seed: 77, ...lies }, ring(0.22, 0, { even: 0 }), ['throw', { x: 0, y: 1.3, z: 0 }], ['orbit', { axis: 'y', speed: 3.4, pull: 20, lift: 0.15 }, ['curve', { start: 1, mid: 0.6, end: 0.28 }]], stretch(0.9, 8), sheet(), puffed(0.35, 0)),
    steady('Пыль у земли', 60, 1.2, [0.3, 1], { ...SMOKE, ...at(0, 0.12), tint: '#a08c76', spin: 30, seed: 22, ...lies }, ring(0.5, 1, { even: 0 }), ['orbit', { axis: 'y', speed: 1.8, pull: 3, lift: 0.3 }], sheet(), puffed(0.5, 0)),
    steady('Обломки', 22, 1.7, [0.13, 0.1], { ...STONES, ...at(0, 0.1), tint: '#8d8072', spin: 300, seed: 7, ...lies }, ring(0.5, 0, { around: 0.6, even: 0 }), ['throw', { x: 0, y: 1.2, z: 0 }], ['orbit', { axis: 'y', speed: 3.2, pull: 16, lift: 0 }, ['curve', { start: 1, mid: 0.5, end: 0.25 }]], sheet('own'), live(1, 0.08)),
  ] },
  { id: 'rubble', group: 'live', title: 'Обломки', about: 'Камни разлетаются, падают и тянут за собой пыль', long: 2, seen: 0.35, view: [1.6, 0.8], layers: [
    burst('Пыль', 30, 0, 1.5, [0.35, 1.25], { ...SMOKE, ...at(0, 0.2), births: 0.06, tint: '#a8967f', spin: 22, seed: 21 }, dome(0.2, 2.6), brake(3), wind(0.2), sheet(), puffed(0.65)),
    burst('Пыль за камнями', 260, 0, 0.9, [0.06, 0.34], { ...SMOKE, ...at(0, 0.1), births: 0.9, tint: '#b5a58e', spin: 30, seed: 8 }, ['born', { layer: 'Крупные камни', when: 'along', carry: 0 }], sheet(), puffed(0.4, 1)),
    burst('Крупные камни', 9, 0, 1.8, [0.36, 0.34], { ...STONES, ...at(0, 0.12), births: 0.02, spin: 260, seed: 17 }, dome(0.2, 5, { even: 0.6 }), fall(8), ['floor', { level: 0.1, bounce: 0.3, friction: 0.5 }], sheet('own'), ['opacity', { start: 0, end: 1 }, ['window', { from: 0, to: 0.9, edge: 0.05 }]]),
    burst('Камни', 24, 0, 1.6, [0.2, 0.18], { ...STONES, ...at(0, 0.12), births: 0.03, spin: 380, seed: 7 }, dome(0.22, 5, { even: 0.3 }), fall(8), ['floor', { level: 0.06, bounce: 0.35, friction: 0.5 }], sheet('own'), ['opacity', { start: 0, end: 1 }, ['window', { from: 0, to: 0.9, edge: 0.05 }]]),
    burst('Крошка', 80, 0, 1.2, [0.07, 0.055], { ...STONES, ...at(0, 0.1), births: 0.05, spin: 600, seed: 12 }, dome(0.15, 6, { even: 0 }), fall(9), ['floor', { level: 0.03, bounce: 0.4, friction: 0.4 }], sheet('own'), live(1, 0.05)),
  ] },
  { id: 'magic', group: 'live', title: 'Магия', about: 'Ленты света поднимаются спиралью над знаком', long: 2.4, steady: true, seen: 1.3, view: [1.35, 0.9], lit: true, layers: [
    standing('Знак', [2.2, 2.2], { whole: true, ...at(0, 0.02), burstShape: 'rune', tint: '#a06bff', spin: 40 }, FLAT, glow(0.9), even(0.95)),
    steady('Столб света', 7, 1.2, [1, 1.2], { ...at(0, 0.7), burstShape: 'light', tint: '#5a22d8', seed: 12, ...lies }, disc(0.3), wind(0.5), stretch(0, 4, 1.4), glow(0), ['lamp', { color: '#9a5cff', power: 1.6, reach: 4.5 }], puffed(0.16, 0)),
    steady('Ленты света', 3, 2.1, [0.2, 0.1], { ...at(0, 0.06), burstShape: 'glow', tint: '#b27bff', seed: 7, ...lies }, ring(0.95, 0, { even: 1 }), ['throw', { x: 0, y: 0.95, z: 0 }], ['orbit', { axis: 'y', speed: 3.2, pull: 11, lift: 0 }], ['tail', { time: 1.3, width: 0.75 }], glow(1.5), live(1, 0.12)),
    steady('Пыльца на лентах', 420, 0.8, [0.03, 0.008], { ...at(0, 0.1), tint: '#d9b8ff', seed: 9 }, ['born', { layer: 'Ленты света', when: 'along', carry: 0.05 }], curl(0.9, 1.4, 0.4), glow(1.6), blink(1, 12, 0.7)),
    steady('Пыльца', 60, 1.5, [0.03, 0.01], { ...at(0, 0.05), tint: '#8fb8ff', seed: 9, ...lies }, disc(1), wind(0.9), curl(1.2, 1.1, 0.5), glow(1.4), blink(1, 10, 0.7)),
    steady('Блики', 9, 0.6, [0.3, 0.2], { ...at(0, 0.95), burstShape: 'glint', tint: '#f0e4ff', seed: 3 }, ball(0.85, 0, { even: 0 }), glow(1.4), blink(1, 9, 0.7)),
  ] },
  { id: 'hole', group: 'live', title: 'Чёрная дыра', about: 'Закручивает воздух вокруг себя и втягивает свет, пыль и камни', long: 3, steady: true, seen: 1.6, view: [1.55, 1.25], lit: true, layers: [
    standing('Воронка в воздухе', [3], { whole: true, ...at(0, 1.25), seed: 5 }, bend('twist', 0.7, { size: 1.2 })),
    steady('Свет, который втягивает', 5, 1.5, [0.11, 0.03], { ...at(0, 1.25), burstShape: 'glow', tint: '#b06bff', seed: 7 }, ring(1.45, 0, { even: 0 }), ['orbit', { axis: 'z', speed: 2.6, pull: 5.2, lift: 0 }], ['tail', { time: 0.5, width: 0.7 }], glow(1.3), live(0.9, 0.2)),
    steady('Пыль', 220, 1.5, [0.045, 0.014], { ...at(0, 1.25), tint: '#c9a2ff', seed: 9 }, ring(1.6, 0, { around: 0.4, even: 0 }), ['orbit', { axis: 'z', speed: 2.4, pull: 5, lift: 0 }], stretch(0.7, 6), glow(1.2), live(0.9, 0.2)),
    steady('Камни', 9, 1.6, [0.17, 0.03], { ...STONES, ...at(0, 1.25), tint: '#8d8094', spin: 260, seed: 3 }, ring(1.5, 0, { around: 0.3, even: 0 }), ['orbit', { axis: 'z', speed: 2.1, pull: 4.4, lift: 0 }], sheet('own'), live(1, 0.12)),
    standing('Дыра', [2.1], { whole: true, ...SOLID, ...at(0, 1.25), burstShape: 'hole', tint: '#8a3dff', seed: 4 }, glow(0.7), ['lamp', { color: '#a56bff', power: 1.4, reach: 5 }], even(1)),
  ] },
  { id: 'beam', group: 'live', title: 'Луч', about: 'Поток с разрядами вокруг и взрывом искр на конце', long: 1.4, steady: true, seen: 0.7, view: [3, 0.9], lit: true, layers: [
    standing('Ореол потока', [0.62], { whole: true, renderMode: 'mesh3d', meshShape: 'tube', ...at(-2, 0.9), rotationStart: -90, rotationEnd: -90, seed: 4 }, stretch(0, 40, 6), stream('streaks', 3, 4, 0.35, { swirl: 0.8, soft: 0.5, fade: 0.05, rim: -1 }), heat('storm', 0), glow(0.3), even(0.5)),
    standing('Поток', [0.3], { whole: true, renderMode: 'mesh3d', meshShape: 'tube', ...at(-2, 0.9), rotationStart: -90, rotationEnd: -90, seed: 4 }, stretch(0, 40, 12.4), stream('streaks', 3, 5, 0.4, { swirl: 0.8, soft: 0.3, fade: 0.05, rim: -0.6 }), heat('storm', 0.05), glow(0.8), even(0.9)),
    standing('Сердцевина', [0.1], { whole: true, renderMode: 'mesh3d', meshShape: 'tube', ...at(-2, 0.9), rotationStart: -90, rotationEnd: -90, seed: 2 }, stretch(0, 40, 39), stream('streaks', 1, 3, 0, { soft: 0.6, fade: 0.02, rim: -0.5 }), ['heat', { a: '#9fd0ff', b: '#d8ecff', c: '#ffffff', d: '#ffffff', lift: 0.4, cool: 0 }], glow(2)),
    steady('Разряды вокруг', 14, 0.32, [0.03, 0.03], { ...at(-2, 0.9), tint: '#7f9dff', seed: 11 }, ball(0.24), ['bolt', { to: 'point', x: 2, y: 0.9, z: 0, jag: 0.35, forks: 2, width: 0.013, rate: 20 }], glow(1.3), blink(0.85, 26, 0.9)),
    steady('Кольца', 3, 0.7, [0.7, 1.15], { ...at(-1.6, 0.9), renderMode: 'mesh3d', meshShape: 'hoop', tint: '#9fb8ff', rotationStart: -90, rotationEnd: -90, seed: 3 }, ['throw', { x: 5, y: 0, z: 0 }], stream('streaks', 4, 0.3, 0.25, { soft: 0.5, fade: 0 }), live(0.35, 0.2)),
    steady('Искры', 190, 0.5, [0.035, 0.012], { ...at(2, 0.9), until: 0.84, burstShape: 'spark', tint: '#ffb45a', seed: 5 }, ball(0.08, 4.2, { even: 0 }), fall(3), brake(1.5), stretch(0.9, 20, 0.2), glow(1.8), gone()),
    steady('Удар', 14, 0.2, [1.9, 2.3], { ...at(2, 0.9), until: 0.84, burstShape: 'star', tint: '#ff9a4a', spin: 200, seed: 8 }, glow(0.5), blink(0.5, 20, 0.5)),
    steady('Свет удара', 10, 0.3, [1.5, 1.9], { ...at(2, 0.9), until: 0.84, burstShape: 'light', tint: '#ff7a2c', seed: 9 }, glow(0.2), ['lamp', { color: '#ff9a5a', power: 3, reach: 5 }], blink(0.5, 20, 0.5)),
  ] },
  { id: 'slash', group: 'live', title: 'Взмах', about: 'След клинка: дуга света и искры с неё', long: 0.7, seen: 0.2, view: [1.4, 0.95], lit: true, layers: [
    burst('Отсвет', 1, 0.03, 0.5, [2.3, 3.1], { ...at(0, 0.9), burstShape: 'slash', tint: '#3f7dff', rotationStart: 15, rotationEnd: -35 }, glow(0.6), gone(0.7)),
    burst('Дуга', 1, 0, 0.42, [2.5, 2.8], { ...at(0, 0.9), burstShape: 'slash', tint: '#9fe4ff', rotationStart: 25, rotationEnd: -20 }, glow(1.5), ['lamp', { color: '#7fd0ff', power: 1.5, reach: 4 }], gone()),
    burst('Искры', 46, 0.05, 0.5, [0.04, 0.012], { ...at(0.72, 0.85), births: 0.14, burstShape: 'spark', tint: '#c9f0ff', seed: 5 }, ball(0.42, 1.2, { even: 0 }), ['throw', { x: -0.6, y: 2.6, z: 0 }], brake(2.5), stretch(0.45, 10, 0.2), glow(1.3), gone()),
  ] },
  { id: 'snow', group: 'live', title: 'Снег', about: 'Снежинки кружат и падают по всей сцене', long: 4, steady: true, seen: 2.4, view: [1.8, 1.5], layers: [
    steady('Мелкий снег', 60, 3, [0.045, 0.04], { ...SOLID, ...at(0, 3.1), burstShape: 'mote', tint: '#dfeefa', seed: 11, ...lies }, disc(3.2), wind(-1.05, 0.15), curl(0.7, 0.7, 0.4), live(0.75, 0.1)),
    steady('Снежинки', 26, 3, [0.13, 0.12], { ...SOLID, ...at(0, 3.1), burstShape: 'snow', tint: '#ffffff', spin: 70, seed: 7, ...lies }, disc(2.8), wind(-1, 0.15), curl(0.9, 0.6, 0.4), live(0.95, 0.1)),
  ] },
  { id: 'rain', group: 'live', title: 'Ливень', about: 'Струи разбиваются о землю, а на стенде — о голову, плечи и стены', long: 3, steady: true, seen: 1.6, view: [1.75, 1.45], layers: [
    steady('Круги на воде', 340, 0.5, [0.04, 0.4], { ...SOLID, ...at(0, 0), burstShape: 'ring', tint: '#9fc4d8', seed: 5 }, ['born', { layer: 'Струи', when: 'hit', carry: 0 }], FLAT, gone(0.5)),
    steady('Брызги', 700, 0.34, [0.03, 0.012], { ...at(0, 0), tint: '#bfe4f7', particleSpeed: 1.5, particleSpread: 75, seed: 4 }, ['born', { layer: 'Струи', when: 'hit', carry: 0 }], fall(7), stretch(0.25, 4), glow(0.5), gone(0.9)),
    steady('Струи', 340, 0.62, [0.026, 0.026], { ...at(0, 3.3), burstShape: 'spark', tint: '#a9cfe4', seed: 11, ...lies }, disc(2.3), ['throw', { x: -0.7, y: -8.5, z: 0 }], ['block', { form: 'plane', y: 0.01, bounce: 0, friction: 1 }], stretch(0.9, 14, 0.5), ['opacity', { start: 0.9, end: 0 }, ['touch', { soft: 0.02 }]]),
  ] },
  ...BATTLE,
  { id: 'toonpuff', group: 'drawn', title: 'Клуб пыли', about: 'Рисованный клуб с обводкой: прыжок, удар, рывок', long: 0.8, seen: 0.24, view: [0.95, 0.4], layers: [
    burst('Клубы', 9, 0, 0.62, [0.42, 0.8], { ...SOLID, ...at(0, 0.25), births: 0.03, burstShape: 'toon', tint: '#f4ead8', seed: 4, ...lies }, ring(0.22, 2.6, { even: 0.9 }), brake(4.5), wind(0.35), ['pop', { power: 0.6, speed: 5 }], ['erode', { grain: 1.4, soft: 0.03 }, ['curve', { start: 0, mid: 0.1, end: 1 }]], ['ink', { width: 0.09, color: '#3a2a22', shade: 0.35 }], ['frames', { rate: 12 }]),
  ] },
  { id: 'toonhit', group: 'drawn', title: 'Удар', about: 'Рисованная вспышка удара: клубы, звёздочки, росчерки', long: 0.6, seen: 0.16, view: [1.6, 0.95], layers: [
    burst('Росчерки', 18, 0.02, 0.34, [0.08, 0.03], { ...SOLID, ...at(0, 0.95), burstShape: 'spark', tint: '#e9dcc4', seed: 3 }, ring(0.95, 4.4, { even: 0.8 }), brake(4), stretch(0, 20, 6), ['frames', { rate: 12 }], gone(1, 0.9)),
    burst('Клубы пыли', 11, 0, 0.55, [0.5, 0.42], { ...SOLID, ...at(0, 0.95), births: 0.03, burstShape: 'toon', tint: '#d8ccbc', seed: 4 }, ring(0.5, 4.6, { even: 0.8 }), brake(5), ['erode', { grain: 1.4, soft: 0.03 }, ['curve', { start: 0, mid: 0.05, end: 1 }]], ['ink', { width: 0.07, color: '#3a2a22', shade: 0.35 }], ['frames', { rate: 12 }]),
    burst('Звезда', 1, 0, 0.38, [2.5, 2.9], { ...SOLID, ...at(0, 0.95), burstShape: 'clash', rotationStart: 8, seed: 5 }, ['tones', { count: 4, soft: 0.02 }], ['heat', { a: '#d8341a', b: '#f2601a', c: '#ffb52e', d: '#fff4c0', lift: 0.05, cool: 0 }], ['size', { start: 0.2, end: 1 }, ['spring', { times: 1.6, fall: 7 }]], ['ink', { width: 0.04, color: '#3a1a10', shade: 0 }], ['frames', { rate: 12 }]),
    burst('Звёздочки', 6, 0.02, 0.55, [0.26, 0.2], { ...SOLID, ...at(0, 0.95), burstShape: 'star5', tint: '#ffc23c', spin: 200, seed: 6 }, ring(0.8, 4.8, { even: 0.9 }), brake(3.2), ['tinge', flat('#ffc23c')], ['ink', { width: 0.09, color: '#4a2410', shade: 0 }], ['frames', { rate: 12 }]),
  ] },
  { id: 'toonfire', group: 'drawn', title: 'Рисованный огонь', about: 'Плоские языки с обводкой, 12 рисунков в секунду', long: 1.8, steady: true, seen: 1, view: [0.95, 0.72], layers: [
    steady('Языки', 5, 0.7, [0.62, 0.3], { ...SOLID, ...at(0, 0.55), burstShape: 'flame', seed: 4, ...lies }, disc(0.3), wind(1), ['tinge', flat('#f2661a')], ['ink', { width: 0.07, color: '#5a1410', shade: 0 }], ['frames', { rate: 12 }], live(1, 0.02)),
    standing('Пламя', [1.5], { whole: true, ...SOLID, ...at(0, 0.66), burstShape: 'flame', seed: 4 }, ['tinge', flat('#f2661a')], ['ink', { width: 0.05, color: '#5a1410', shade: 0 }], ['frames', { rate: 12 }]),
    standing('Жаркая середина', [0.9], { whole: true, ...SOLID, ...at(0, 0.4), burstShape: 'flame', seed: 11 }, ['tinge', flat('#ffd23c')], ['frames', { rate: 12 }]),
    steady('Искорки', 6, 0.7, [0.09, 0.04], { ...SOLID, ...at(0, 0.7), burstShape: 'toon', seed: 2, ...lies }, disc(0.35), wind(1.3), ['tinge', flat('#ff9a2a')], ['frames', { rate: 12 }]),
  ] },
  { id: 'toonstars', group: 'drawn', title: 'Звёзды из глаз', about: 'Звёздочки кружат над головой: удар, падение, оглушение', long: 2, steady: true, seen: 1, view: [0.9, 1], layers: [
    standing('Звёздочки', [0.38], { whole: true, ...SOLID, ...at(0, 1), particleCount: 3, burstShape: 'star5', seed: 3, spin: 90, ...lies }, ring(0.72, 0, { even: 1 }), ['orbit', { axis: 'y', speed: 2.262, pull: 7.11, lift: 0 }], ['tinge', flat('#ffd23c')], ['ink', { width: 0.09, color: '#4a2410', shade: 0 }], ['frames', { rate: 12 }]),
  ] },
  { id: 'pixelblast', group: 'pixel', title: 'Пиксельный взрыв', about: 'Плоские клубы и искры в палитре. Включает «Пиксель-арт» у всего эффекта', long: 0.9, seen: 0.25, view: [1.2, 0.72], pixel: { height: 96, palette: 'original' }, layers: [
    burst('Дым', 9, 0.12, 0.65, [0.55, 0.75], { ...SOLID, ...at(0, 0.7), births: 0.06, burstShape: 'toon', tint: '#6a5a68', seed: 6 }, ball(0.35, 1.5, { even: 0.8 }), brake(4), wind(0.5), ['erode', { grain: 1.2, soft: 0.02 }, ['curve', { start: 0, mid: 0.2, end: 1 }]], ['frames', { rate: 12 }]),
    burst('Огненные клубы', 10, 0, 0.5, [0.5, 0.9], { ...SOLID, ...at(0, 0.6), births: 0.04, burstShape: 'toon', seed: 4 }, ball(0.2, 2.3, { even: 0.8 }), brake(4.5), ['ramp', { a: '#fffbe0', b: '#ffd23c', c: '#f2661a', d: '#8a2418' }, 'life'], ['erode', { grain: 1.2, soft: 0.02 }, ['curve', { start: 0, mid: 0, end: 1 }]], ['frames', { rate: 12 }]),
    burst('Искры', 26, 0, 0.7, [0.1, 0.07], { ...SOLID, ...at(0, 0.6), births: 0.03, renderMode: 'mesh3d', meshShape: 'chip', seed: 9 }, ball(0.15, 4.8, { even: 0 }), fall(5), brake(1), ['ramp', { a: '#ffffff', b: '#ffe27a', c: '#ff8a1e', d: '#a8280c' }, 'life'], ['frames', { rate: 12 }]),
  ] },
  { id: 'pixelstars', group: 'pixel', title: 'Пиксельный блеск', about: 'Звёздочки для монеты, награды, лечения. Включает «Пиксель-арт» у всего эффекта', long: 1.1, seen: 0.5, view: [1.1, 0.95], pixel: { height: 96, palette: 'original' }, layers: [
    burst('Блеск', 14, 0, 0.5, [0.34, 0.12], { ...SOLID, ...at(0, 0.8), births: 0.5, burstShape: 'plus', seed: 4 }, ball(0.75), wind(0.5), ['ramp', { a: '#ffffff', b: '#fff2a0', c: '#ffcc33', d: '#e8871e' }, 'life'], ['frames', { rate: 12 }]),
  ] },
  { id: 'pixelfire', group: 'pixel', title: 'Пиксельный огонь', about: 'Костёр из крупных точек. Включает «Пиксель-арт» у всего эффекта', long: 1.8, steady: true, seen: 1, view: [0.95, 0.72], pixel: { height: 96, palette: 'original' }, layers: [
    standing('Пламя', [1.55], { whole: true, ...SOLID, ...at(0, 0.68), burstShape: 'flame', seed: 4 }, ['tinge', flat('#d8401c')], ['frames', { rate: 12 }]),
    standing('Языки', [1.15], { whole: true, ...SOLID, ...at(0, 0.5), burstShape: 'flame', seed: 8 }, ['tinge', flat('#ff8a1e')], ['frames', { rate: 12 }]),
    standing('Жаркая середина', [0.75], { whole: true, ...SOLID, ...at(0, 0.34), burstShape: 'flame', seed: 11 }, ['tinge', flat('#ffe27a')], ['frames', { rate: 12 }]),
    steady('Искры', 10, 0.8, [0.07, 0.05], { ...SOLID, ...at(0, 0.7), renderMode: 'mesh3d', meshShape: 'chip', seed: 6, ...lies }, disc(0.35), wind(1.3), curl(1.5), ['ramp', { a: '#ffe27a', b: '#ff8a1e', c: '#d8401c', d: '#7a2018' }, 'life'], ['frames', { rate: 12 }]),
  ] },
];
export const GROUPS = [['live', 'Живые'], ['battle', 'Бой'], ['drawn', 'Рисованные'], ['pixel', 'Пиксели']];

/** Puts a start into an effect from the second ``from``: an empty one takes its length, one that is too short for it grows. The answer is what to hold: the group, or the layer if there is only one. */
export function putStart(effect, id, from = 0) {
  const one = STARTS.find(s => s.id === id), most = FORMAT.limits.duration[1];
  if (!one) throw new Error(`Незнакомая заготовка: ${id}`);
  const empty = !effect.layers.length, begin = empty ? 0 : round(clamp(from, 0, most - 0.1)), base = topZ(effect), mark = uid();
  const long = one.steady && !empty ? Math.max(Math.min(one.long, 1), effect.duration - begin) : one.long;
  effect.duration = round(Math.min(most, empty ? one.long : Math.max(effect.duration, begin + long)));
  const named = name => `${mark}-${one.layers.findIndex(l => l[0] === name) + 1}`, title = freshTitle(effect, one.title), made = one.layers.map(([name, { from: later, rate = 0, births = 0, until = 1, stays = false, whole: lasts = false, holds, for: own = 0, ...values }, ...steps], i) => {
    const whole = Math.min(long, effect.duration - begin), life = stays ? clamp(lasts ? Math.min(whole * 2, Math.max(whole, FORMAT.large.life)) : whole, 0.05, 30) : values.particleLife, born = rate ? Math.max(0, whole * until - life * 0.6) : births;
    const start = round(Math.min(begin + later, effect.duration - 0.05)), end = own ? Math.min(effect.duration, start + own) : rate || stays ? effect.duration : Math.min(effect.duration, start + born + life);
    return readLayer({ ...BARE, seed: 17 + i * 29, ...values, ...(rate ? { particleCount: clamp(Math.round(rate * Math.max(born, life * 0.5)), 2, 2000) } : {}), particleLife: round(life), emissionDuration: steps.some(s => s[0] === 'born') ? 0 : round(born),   // born of another layer: at the very moment
     
      id: `${mark}-${i + 1}`, name: one.layers.length > 1 ? `${title}: ${name.toLowerCase()}` : one.title, start, end: round(end), z: base + i, flow: chain(steps.map(s => (s[0] === 'born' ? [s[0], { ...s[1], layer: named(s[1].layer) }, ...s.slice(2)] : s))) }, effect.duration, 0);
  });
  effect.layers.push(...made);
  if (one.steady && empty) effect.loop = true;
  if (one.lit && !effect.stage?.light) effect.stage = { ...effect.stage, light: { ...LIT } };
  if (one.pixel && !effect.stage?.pixel) effect.stage = { ...effect.stage, pixel: { ...one.pixel } };
  if (made.length < 2) return made[0].id;
  const kit = bindKit(effect, made, title, one.flight ? { ...one.flight.from, flight: { ...one.flight, spread: 0 } } : {});
  if (one.flight) { aim(effect, kit, { spread: one.flight.spread || 0 }); made.forEach((l, i) => { const { holds } = one.layers[i][1]; if (holds !== undefined) cling(l, holds); }); }
  return kit;
}
