// The player of effects for Unity takes its pictures from the very same words as the Studio: the programs of looks.mjs are turned from GLSL into
// HLSL here, the drawn and solid bodies are written down as points, and every file gets its card for the engine (.meta). Nothing of it is
// edited by hand in the package.
//   node tools/effects_unity.mjs            writes the made files of the package anew
//   node tools/effects_unity.mjs --check    says whether they are as the Studio is now (code 1 — they are not)
//   node tools/effects_unity.mjs --to DIR   copies the whole package into the folder of packages of a game: DIR/com.buildbible.effects
import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import { bendFragment } from '../src/buildbible/extensions/effects/ui/bend-look.mjs';
import { chain, PAINT, spec } from '../src/buildbible/extensions/effects/ui/flow.mjs';
import { FLAT } from '../src/buildbible/extensions/effects/ui/flat-shapes.mjs';
import { FORMAT } from '../src/buildbible/extensions/effects/ui/format.mjs';
import { LAMPS } from '../src/buildbible/extensions/effects/ui/lamps.mjs';
import { BLOCKY, INKED, LOOKS, mainOf, paintKey, paintOf, PIECES } from '../src/buildbible/extensions/effects/ui/looks.mjs';
import { flatBody, SHELLS, solidBody } from '../src/buildbible/extensions/effects/ui/shapes.mjs';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
export const PACKAGE = join(ROOT, 'src/buildbible/extensions/effects/unity/com.buildbible.effects');

// ---- GLSL into HLSL: only the words these programs are written in ----

/** The place after the bracket that closes the one at ``from``, and the words between, split by commas of the same depth. */
function inside(text, from) {
  const parts = []; let deep = 0, at = from + 1;
  for (let i = from; i < text.length; i += 1) {
    const c = text[i];
    if (c === '(' || c === '[') deep += 1;
    else if (c === ')' || c === ']') { deep -= 1; if (!deep) { parts.push(text.slice(at, i)); return [i + 1, parts.map(p => p.trim())]; } }
    else if (c === ',' && deep === 1) { parts.push(text.slice(at, i)); at = i + 1; }
  }
  throw new Error('An open bracket: ' + text.slice(from, from + 80));
}
/** Every call of ``name`` as ``how(arguments, what stands after)`` says; the innermost ones are changed first. */
function calls(text, name, how) {
  const word = new RegExp(`(?<![\\w.])${name}\\s*\\(`, 'g'), found = [...text.matchAll(word)].reverse();
  for (const m of found) {
    const open = m.index + m[0].length - 1, [end, parts] = inside(text, open), [said, more = 0] = [how(parts, text.slice(end))].flat();
    text = text.slice(0, m.index) + said + text.slice(end + more);
  }
  return text;
}
const RENAMED = { mix: 'lerp', fract: 'frac', mod: 'mod_', noise: 'noise_', lit: 'lit_up', dFdx: 'ddx', dFdy: 'ddy' };
const TAKEN = /\b(half|point|line|triangle|sample|pass|technique|texture|matrix|vector|linear|sampler|shared|register|centroid|snorm|unorm|interface|class|compile|fixed|uint|min16float|lineadj|export|asm)\b/;
export function hlsl(glsl) {
  let s = glsl.replace(/uniform [^;]+;/g, '');
  s = s.replace(/\bconst vec3 LAMP\b/, 'static const vec3 LAMP');
  s = s.replace(/^float px_ = /m, 'static float px_ = ');   // what is not static there is a constant of the material
  s = calls(s, 'mat2', (parts, after) => {   // the matrix stands before what it turns; its columns here are its rows there
    const m = /^\s*\*\s*/.exec(after); if (!m || parts.length !== 4) throw new Error('mat2: ' + after.slice(0, 60));
    const rest = after.slice(m[0].length), word = /^\w+/.exec(rest), [end] = word ? [word[0].length] : inside(rest, 0);
    return [`mul(${rest.slice(0, end)}, mat2x2_(${parts.join(', ')}))`, m[0].length + end];
  });
  s = s.replace(/\bmat2x2_\(/g, 'float2x2(');
  s = calls(s, 'atan', parts => `${parts.length === 2 ? 'atan2' : 'atan'}(${parts.join(', ')})`);
  for (const [name, to] of [['map', '_Map'], ['motion', '_Motion']]) s = s.replace(new RegExp(`\\btexture2D\\(${name},`, 'g'), `SAMPLE_TEXTURE2D(${to}, sampler${to},`);
  s = calls(s, 'textureLod', parts => { if (parts.length !== 3 || parts[0] !== 'block') throw new Error('textureLod: ' + parts); return `SAMPLE_TEXTURE3D_LOD(_Block, sampler_Block, ${parts[1]}, ${parts[2]})`; });
  for (const n of [2, 3, 4]) { s = calls(s, `vec${n}`, parts => (parts.length === 1 ? `((float${n})(${parts[0]}))` : `float${n}(${parts.join(', ')})`)); s = s.replace(new RegExp(`\\bvec${n}\\b`, 'g'), `float${n}`); }
  for (const [from, to] of Object.entries(RENAMED)) s = s.replace(new RegExp(`(?<![\\w.])${from}\\b`, 'g'), to);
  // A chance is all in the last signs: sums put together in another order give another one, so the compiler is told to leave them as they stand.
  s = s.replace('{ p = frac(p * float2(123.34, 456.21)); p += dot(p, p + 45.32); return frac(p.x * p.y); }', '{ precise float2 a = frac(p * float2(123.34, 456.21)); precise float b = dot(a, a + 45.32); precise float2 c = a + b; return frac(c.x * c.y); }');
  s = s.replace(/\bgl_FragCoord\b/g, 'frag_').replace(/\bgl_FragColor = /g, 'return ');
  const plain = s.replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, ''), left = /\b(vec[234]|mat[234]|texture2D|textureLod|gl_\w+|varying|attribute)\b/.exec(plain) || TAKEN.exec(plain);
  if (left) throw new Error(`«${left[0]}» is not known in HLSL: ${plain.slice(Math.max(0, left.index - 60), left.index + 60)}`);
  return s;
}

// ---- the made files ----

const HEAD = '// Made by tools/effects_unity.mjs from the programs of the Studio. Do not edit: change looks.mjs or volume.mjs and make it anew.\n';
function functions() {
  return `${HEAD}#ifndef BUILDBIBLE_EFFECT_FUNCTIONS
#define BUILDBIBLE_EFFECT_FUNCTIONS
// The remainder as the Studio counts it: never below zero.
float mod_(float a, float b) { return a - b * floor(a / b); }
float2 mod_(float2 a, float2 b) { return a - b * floor(a / b); }
${hlsl(PIECES.noise)}
#ifdef EFFECT_BLOCK
TEXTURE3D(_Block); SAMPLER(sampler_Block);
${hlsl(PIECES.block)}
${hlsl(PIECES.stream)}
#endif
#ifdef EFFECT_SHEET
${hlsl(PIECES.sheet)}
#endif
#ifdef EFFECT_LAMPS
// What lights the effect from within: the place before the eye and the reach; the colour and the strength; how many there are and which of them is the layer itself.
#define LAMPS ${LAMPS}
float4 lampAt[LAMPS], lampTone[LAMPS]; float lampMany, lampOwn;
static float3 eye_; static float4 mid_;
${hlsl(PIECES.lamps.replace('#ifdef LAMPS', '').replace(/#endif\s*$/, '').replace(/^varying .*$/m, '')).replace('lampTone[i]', 'lampTone[i].xyz').trim()}
#endif
#endif
`;
}

/** Every node of the picture in every form its program has: what moves the place, what works on the colour, which values it needs. */
function nodes() {
  const out = {};
  for (const type of PAINT) {
    const kinds = Object.entries(spec.params[type]).find(([, range]) => range.of), variants = (kinds ? kinds[1].of.map(v => ({ [kinds[0]]: v })) : [{}]).flatMap(v => (type === 'stream' ? [v, { ...v, relief: 0.5 }] : [v]));
    for (const params of variants) {
      const list = chain([[type, params]]).nodes, p = paintOf(list);
      out[paintKey(list)] = {
        keeps: /\bat_0\b/.test(p.before), moves: hlsl(p.before.replace(/^vec2 at_0; /, '').replace(/\bat_0 = at;/, '')).trim(), works: hlsl(p.after), sheet: hlsl(p.sheet), block: p.block,
        values: Object.values(p.values).map(([, key]) => ({ key, colour: typeof list[0].params[key] === 'string' })),
      };
    }
  }
  return out;
}
function programs() {
  const lamped = (glsl, outline) => (outline ? glsl : `${glsl.replace('gl_FragColor = ', 'vec4 lamped_ = ')}\n#ifdef EFFECT_LAMPS\n  ${PIECES.lamped.replace('gl_FragColor', 'lamped_')}\n#endif\n  return lamped_;`);
  const bend = kind => { const s = bendFragment(kind, 'STRENGTH', '', ''); return hlsl(s.slice(s.indexOf('void main() {') + 13, s.lastIndexOf('}'))).trim(); };
  const main = outline => { const [start, one, two, three, end] = hlsl(lamped(mainOf({ before: '$1;', look: '$2;', last: '$3;', after: '$4;', outline }), outline)).split(/\$\d;/); return outline ? [start, one, two, three] : [start, one, two, three, end]; };
  return JSON.stringify({
    said: HEAD.slice(3).trim(), main: main(false).map(s => s.replace('void main() {', '')), outline: main(true).map(s => s.replace('void main() {', '')), last: hlsl(PIECES.last), bend: Object.fromEntries(spec.params.bend.kind.of.map(kind => [kind, bend(kind)])),
    looks: Object.entries(PIECES.looks).map(([name, code]) => ({ name, code: hlsl(code), block: BLOCKY.has(name), inked: INKED.has(name) })),
    nodes: Object.entries(nodes()).map(([key, n]) => ({ key, ...n })),
  }, null, 1) + '\n';
}

/** The limits of the format for the reader of the player: the same table the Studio checks a file by. */
function limits() {
  const { limits: whole, numbers, whole: integers, choices, flow, large, keys } = FORMAT, names = ['renderMode', 'easing', 'trailPath', 'blend', 'aspectMode', 'meshShape', 'burstShape'];
  const text = JSON.stringify({ limits: whole, numbers: Object.fromEntries(Object.entries(numbers).map(([key, v]) => [key, v.slice(4)])), whole: integers, choices: Object.fromEntries(names.map(key => [key, choices[key]])), flow, keys: { most: keys.most, eases: keys.eases, layer: keys.layer }, without: large.without, lined: large.particles }, null, 1);
  return `// Made by tools/effects_unity.mjs from format.mjs of the Studio. Do not edit: change format.mjs and make it anew.
namespace BuildBible.Effects.Editor
{
    /// <summary>The limits of the format as the Studio keeps them.</summary>
    internal static class EffectLimits
    {
        public const string Text = @"${text.replaceAll('"', '""')}";
    }
}
`;
}

const short = v => Number(v.toFixed(6));
function forms() {
  const body = (name, solid, g) => {
    const take = key => (g.getAttribute(key) ? Array.from(g.getAttribute(key).array, short) : null), points = take('position'), n = points.length / 3, colours = take('color'), size = g.getAttribute('color')?.itemSize;
    return {
      name, solid, points, normals: take('normal') || Array.from({ length: n * 3 }, (_, i) => Number(i % 3 === 2)), uv: take('uv') || Array.from({ length: n }, (_, i) => [short(points[i * 3] + 0.5), short(points[i * 3 + 1] + 0.5)]).flat(),
      colours: !colours ? [] : size === 4 ? colours : Array.from({ length: n }, (_, i) => [...colours.slice(i * 3, i * 3 + 3), 1]).flat(), faces: Array.from(g.index ? g.index.array : { length: n }, (v, i) => (g.index ? v : i)),
    };
  };
  const flat = FORMAT.choices.burstShape.filter(name => name === 'soft' || (FLAT[name] && !LOOKS.includes(name)));
  return JSON.stringify({ said: HEAD.slice(3).trim(), forms: [body('square', false, new THREE.PlaneGeometry(1, 1)), ...flat.map(name => body(name, false, flatBody(THREE, name))), ...FORMAT.choices.meshShape.filter(name => !SHELLS.has(name)).map(name => body(name, true, solidBody(THREE, name)))] }) + '\n';
}

const every = (dir, from = dir) => readdirSync(dir).flatMap(name => { const path = join(dir, name); return statSync(path).isDirectory() ? every(path, from) : [relative(from, path).replaceAll('\\', '/')]; });

// ---- the cards the engine keeps beside files: a file goes by the number in its card, so the number has to be the same in every game ----

const CARDS = {
  cs: 'MonoImporter:\n  externalObjects: {}\n  serializedVersion: 2\n  defaultReferences: []\n  executionOrder: 0\n  icon: {instanceID: 0}\n', asmdef: 'AssemblyDefinitionImporter:\n  externalObjects: {}\n',
  shader: 'ShaderImporter:\n  externalObjects: {}\n  defaultTextures: []\n  nonModifiableTextures: []\n', hlsl: 'ShaderIncludeImporter:\n  externalObjects: {}\n', json: 'TextScriptImporter:\n  externalObjects: {}\n',
};
function cards(files) {
  const folders = new Set(files.flatMap(name => name.split('/').slice(0, -1).map((_, i, all) => all.slice(0, i + 1).join('/'))));
  const card = (name, words) => [`${name}.meta`, `fileFormatVersion: 2\nguid: ${createHash('md5').update(`com.buildbible.effects/${name}`).digest('hex')}\n${words}  userData: \n  assetBundleName: \n  assetBundleVariant: \n`];
  return Object.fromEntries([...[...folders].map(name => card(name, 'folderAsset: yes\nDefaultImporter:\n  externalObjects: {}\n')),
    ...files.map(name => card(name, name === 'package.json' ? 'PackageManifestImporter:\n  externalObjects: {}\n' : CARDS[name.split('.').pop()]))]);
}

export function made() {
  const files = { 'Shaders/EffectFunctions.hlsl': functions(), 'Editor/Generated/EffectPrograms.json': programs(), 'Editor/Generated/EffectForms.json': forms(), 'Editor/Generated/EffectLimits.cs': limits() };
  return { ...files, ...cards([...new Set([...every(PACKAGE).filter(name => !name.endsWith('.meta')), ...Object.keys(files)])]) };
}
if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const [how, where] = process.argv.slice(2), same = (a, b) => a.replaceAll('\r\n', '\n') === b.replaceAll('\r\n', '\n');
  if (how === '--check') {
    const old = Object.entries(made()).filter(([name, text]) => !existsSync(join(PACKAGE, name)) || !same(readFileSync(join(PACKAGE, name), 'utf8'), text)).map(([name]) => name);
    old.push(...every(PACKAGE).filter(name => name.endsWith('.meta') && !existsSync(join(PACKAGE, name.slice(0, -5)))));   // a card whose file is gone
    if (old.length) { console.error(`Не совпадает со Студией: ${old.join(', ')}. Запусти node tools/effects_unity.mjs`); process.exit(1); }
  } else if (how === '--to') {
    const to = join(where, 'com.buildbible.effects'); mkdirSync(to, { recursive: true });
    for (const name of every(to)) if (!existsSync(join(PACKAGE, name))) rmSync(join(to, name));
    for (const name of every(PACKAGE)) cpSync(join(PACKAGE, name), join(to, name));
    console.log(`${every(PACKAGE).length} файлов: ${to}`);
  } else for (const [name, text] of Object.entries(made())) { mkdirSync(dirname(join(PACKAGE, name)), { recursive: true }); writeFileSync(join(PACKAGE, name), text); if (!name.endsWith('.meta')) console.log(name, text.length); }
}
