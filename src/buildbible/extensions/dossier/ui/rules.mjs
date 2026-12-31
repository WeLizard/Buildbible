// What the page «Досье» works out of a card, a thing and its kit. No document here: node tests read this file as it is.

export const TOOL = 'dossier';

/** How a step stands: its words and its look (is-done, is-now, is-wait, is-bad, '' — ahead). */
export const STATE = {
  ok: ['готово', 'is-done'], made: ['готово', 'is-done'], skip: ['не нужен', 'is-skip'], wait: ['ждёт вас', 'is-wait'], redo: ['переделывается', 'is-wait'],
  chk: ['проверяется', 'is-now'], chk_bad: ['не прошёл проверку', 'is-bad'], work: ['в работе', 'is-now'], no: ['не начат', ''],
};
const PASSED = new Set(['ok', 'made', 'skip']);
export const passed = state => PASSED.has(state);

/** «Сборка персонажа», «Досье предмета»: a kind of the owner's own stands without the second word. */
const OF = { character: 'персонажа', prop: 'предмета', set: 'окружения', material: 'материала', effect: 'эффекта', sound: 'звука', voice: 'голоса', music: 'музыки',
  level: 'уровня', action: 'движения', scene: 'сцены', shot: 'кадра' };
export const titled = (word, kind) => (Object.hasOwn(OF, kind) ? `${word} ${OF[kind]}` : word);

/** The step to go to now and what is to be done there; null when all of them are passed. */
export function nextStep(steps) {
  const waits = steps.find(s => s.state === 'wait'), now = waits || steps.find(s => !passed(s.state));
  if (!now) return null;
  return { id: now.id, title: now.title, words: waits ? `Посмотреть и решить: ${now.title}` : ['work', 'redo', 'chk', 'chk_bad'].includes(now.state) ? `Продолжить: ${now.title}` : `Следующий шаг: ${now.title}` };
}

/** «Осталось: Скелет, Собрано в движке», «Комплект собран», '' for a thing that has no kit. What is ahead is not a fault. */
export const lacks = kit => (!kit || !kit.total ? '' : kit.missing.length ? `Осталось: ${kit.missing.join(', ')}` : 'Комплект собран');

export const fileName = path => String(path).split('/').pop();
export const extOf = path => (/\.[^./]+$/.exec(String(path).toLowerCase()) || [''])[0];
export const rootOf = path => (path.startsWith('companion:') ? 'companion' : 'product');
export const pathOf = path => path.replace(/^(companion|product):/, '');
/** The same file as the card takes it among «сделано из». */
export const refOf = path => `${rootOf(path)}:${pathOf(path)}`;
const OPENS = ['.glb', '.gltf', '.fbx', '.obj', '.stl', '.ply'];

/** Whether a file was handed in for something the character puts on: a cap is neither its model nor its picture. */
export const isWorn = m => Boolean(m.kept?.role.startsWith('worn.'));
/** The models of a card, the one to show first: what the card itself calls its model, then what was handed in, the light formats first;
 *  what was handed in as a dense model or a collider comes last. */
export function modelsOf(media) {
  const rank = m => (m.role === 'model' ? 0 : 10) + (OPENS.indexOf(extOf(m.path)) + 1 || 9) + (m.kept && !['mesh', 'rig'].includes(m.kept.role) ? 20 : 0);
  return media.filter(m => m.kind === 'model' && OPENS.includes(extOf(m.path)) && !isWorn(m)).sort((a, b) => rank(a) - rank(b));
}

// ---- the looks ----

/** How a thing is named to the Studio: by its place on the conveyor, else by the file of its card. */
export const nameOf = card => card.thing || card.source;
/** Where a look is (workbench/dossier.py): its words and its look. */
export const STANDS = { game: ['В игре', 'is-done'], wait: ['Ждёт вас', 'is-wait'], work: ['В работе', 'is-now'], draft: ['Черновик', ''], out: ['Не начат', ''] };
/** How much of a kit is there, in percent. */
export const ready = kit => (kit && kit.total ? Math.round(100 * kit.done / kit.total) : null);
/** The owner's marks of the review board on a picture: what the button does, what is said of the picture then. */
export const MARKS = [['like', 'Утвердить', 'Утверждено', 'done', 'is-done'], ['rework', 'На доработку', 'На доработку', 'refresh', 'is-wait']];
const TOLD = { like: ['Утверждено', 'is-done'], rework: ['На доработку', 'is-wait'], dislike: ['Брак', 'is-bad'] };
/** What is said of a picture by its mark; a picture drawn anew after his word waits for another one. */
export const markOf = file => (!file.mark?.verdict ? null : file.mark.stale ? ['Перерисовано, оцените заново', 'is-now'] : TOLD[file.mark.verdict]);
/** The rows a character puts on, of all the tables of its card. */
export const wornOf = got => (got.worn || []).flatMap(t => t.rows);
/** A thing that is put on, by its picture and its model. */
export const wornFiles = row => { const at = id => row.kit.parts.find(p => p.id === id)?.files[0] || null; return { picture: at('concept'), body: at('mesh'), colour: at('basecolor') }; };
/** The parts of a sheet by their headings, in the order of the list. */
export const byGroup = parts => [...new Set(parts.map(p => p.group))].map(g => [g, parts.filter(p => p.group === g)]);
/** The pictures there is something to look at two looks by: ``[id, words]`` of every part one of the two has. */
export const sidesOf = (a, b) => (a?.parts || []).filter(p => [a, b].some(s => s?.parts.find(x => x.id === p.id)?.files.length)).map(p => [p.id, p.title]);

/** The task for an artist in words: what is still to be drawn and what is to be put right; '' when nothing is. */
export function orderFor(got, base = '') {
  const { card: c, sheet } = got, draw = [], mend = [];
  for (const p of sheet?.parts || []) {
    if (!p.files.length) draw.push(`${p.title}${p.must ? '' : ' (если есть что показать)'}. ${p.say || ''}`.trim());
    for (const f of p.files) if (f.mark && !f.mark.stale && ['rework', 'dislike'].includes(f.mark.verdict)) mend.push(`${p.title}, ${fileName(f.path)}. ${f.mark.comment || 'Переделать.'}`);
  }
  if (!draw.length && !mend.length) return '';
  const row = list => list.map((t, n) => `${n + 1}. ${t}`).join('\n'), about = ['summary', 'look'].map(id => fieldOf(c, id)).filter(f => f && typeof f.value === 'string').map(f => f.value), worn = wornOf(got).map(r => r.name + (r.about ? `: ${r.about}` : ''));
  return [`${c.name}${base && base !== c.name ? `, облик вещи «${base}»` : ''}`, ...about, worn.length ? `Надето:\n${worn.map(w => `- ${w}`).join('\n')}` : '',
    draw.length ? `Нарисовать:\n${row(draw)}` : '', mend.length ? `Исправить:\n${row(mend)}` : ''].filter(Boolean).join('\n\n');
}

// ---- the materials ----

/** The map a part of the kit stands for: «roughness» of a part whose files are «maps.roughness» or three in one; '' for any other part. */
export const mapOf = part => (part.roles.find(r => r.startsWith('maps.') && r !== 'maps.orm') || '').slice(5);
/** The side of the thing a part of the kit shows: «front»; '' for any other part. */
export const viewOf = part => (part.roles.find(r => r.startsWith('view.')) || '').slice(5);
/** The files of a part that are files of their own and not something inside a model. */
export const ownFiles = part => part.files.filter(f => !f.inside);
/** The roles a thing has files for already: a new file of such a role comes in place of one. */
export const rolesHeld = kit => [...new Set((kit?.parts || []).flatMap(p => ownFiles(p).map(f => f.role).filter(Boolean)))];
/** «2048», «2048 × 1024»: pixels of a picture. */
export const pixels = px => (!px ? '' : px[0] === px[1] ? `${px[0]} px` : `${px[0]} × ${px[1]}`);
/** The files of a map, one with only this map in it before one with three; the one a person has chosen (its path), else the first. */
export const mapFiles = part => ownFiles(part).filter(f => String(f.role).startsWith('maps.')).sort((a, b) => Number(a.role === 'maps.orm') - Number(b.role === 'maps.orm'));
export const mapFile = (part, chosen = '') => { const all = mapFiles(part); return all.find(f => f.path === chosen) || all[0] || null; };
/** The maps of these parts to be put on a model: ``{files: {role: address}, down}``; ``picks`` — the files he has chosen, ``address(file)``. */
export function mapSet(parts, address, picks = {}) {
  const found = parts.filter(mapOf).map(p => mapFile(p, picks[p.id])).filter(Boolean);
  return { files: Object.fromEntries(found.map(f => [f.role.slice(5), address(f)])), down: found.some(f => f.down) };
}
/** Whether there is anything to show under «Материалы»: a sound and a movement have neither maps nor sides. */
export const hasMaterials = kit => Boolean(kit?.parts.some(p => mapOf(p) || viewOf(p)));
/** How many maps of a list of parts are there; ``own`` — those the model on the screen carries itself. */
export const mapsThere = (parts, own = {}) => parts.filter(p => p.files.length || own[mapOf(p)]).length;

/** The picture a person knows the thing by. */
export function faceOf(card) {
  const pictures = card.media.filter(m => m.kind === 'image' && !isWorn(m));
  return card.cover || (pictures.find(m => m.role === 'views') || pictures.find(m => m.role === 'concept') || pictures[0] || {}).path || '';
}

const filled = f => f.value !== null && f.value !== undefined && !(Array.isArray(f.value) && !f.value.length);
export const fieldOf = (card, id) => card.groups.flatMap(g => g.fields).find(f => f.id === id && filled(f)) || null;

/** What is known of a value of a choice; a word of the project's own is only itself. */
export const optionOf = (f, value) => (f.options || []).find(o => o.value === value) || { value, title: String(value) };
/** The field the stamp stands for: it is shown on the head of the dossier, not among the words. */
export const STAMP = 'status';
export const stampOf = card => card.groups.flatMap(g => g.fields).find(f => f.id === STAMP) || null;

/** The headings of the text, in its order: the sections of a group, or the group itself when it has none. */
export function sectionsOf(card) {
  return card.groups.flatMap(g => {
    const shown = g.fields.filter(f => f.id !== STAMP && (filled(f) || f.from === 'studio')), own = [...new Set(shown.map(f => f.section).filter(Boolean))];
    if (!shown.length) return [];
    return own.length ? own.map(s => ({ group: g.id, section: s, title: s })) : [{ group: g.id, section: '', title: g.title }];
  });
}

/** What the look of the thing is told by: the line «Черты» of its passport, else the first lines of the passport. */
export function traitsOf(card) {
  const passport = fieldOf(card, 'passport');
  if (!passport) return [];
  const said = (row, key = row.key) => (passport.words || {})[`${key}.${row.value}`] || row.value;
  const line = passport.value.find(r => r.key === 'traits' || /^черты$/i.test((passport.titles || {})[r.key] || r.key || ''));
  if (line) return line.value.split(/;\s*|\n+/).map(t => t.trim().replace(/[.,]$/, '')).filter(Boolean).slice(0, 6);
  return passport.value.filter(r => r.value && r.value.length < 90).slice(0, 4).map(r => `${(passport.titles || {})[r.key] || r.key}: ${said(r)}`);
}

/** The short facts of a thing: numbers, sizes and choices of its fields, but for the note on the card itself. */
export function factsOf(card) {
  const ru = v => String(v).replace('.', ',');
  return card.groups.flatMap(g => g.fields).filter(f => f.id !== STAMP && filled(f) && ['number', 'size3', 'choice'].includes(f.type)).slice(0, 5).map(f => [f.title,
    f.type === 'choice' ? optionOf(f, f.value).title
      : `${f.type === 'size3' ? f.value.map(ru).join(' × ') : ru(f.value)}${f.unit ? ` ${f.unit}` : ''}`]);
}

/** The colours a picture is painted with: up to ``n`` of [r, g, b], the most used first. ``pixels`` — rgba of a small copy. What the
 *  picture stands on — clear, or one even colour in all four corners — is not counted. After the main colour every next one is the
 *  one that tells most: much used or unlike those taken already, so that the eyes are not lost among five shades of the fur. */
export function palette(pixels, width, height, n = 5) {
  const at = i => [pixels[i * 4], pixels[i * 4 + 1], pixels[i * 4 + 2]], clear = i => pixels[i * 4 + 3] < 128;
  // light and two hues apart: a hue is seen sooner than a shade
  const seen = ([r, g, b]) => [(r + g + b) / 3 * .8, (r - g) * 1.5, ((r + g) / 2 - b) * 1.2];
  const far = (a, b) => (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2;
  const corners = [0, width - 1, (height - 1) * width, height * width - 1].filter(i => !clear(i)).map(at);
  const ground = corners.length === 4 && corners.every(c => far(c, corners[0]) < 30 ** 2) ? corners[0] : null;
  const dots = [];
  for (let i = 0; i < width * height; i += 1) if (!clear(i) && !(ground && far(at(i), ground) < 34 ** 2)) dots.push([at(i), seen(at(i))]);
  if (!dots.length) return ground ? [ground] : [];
  const mean = (list, k) => [0, 1, 2].map(j => list.reduce((s, d) => s + d[k][j], 0) / list.length);
  // the first centre is the middle of everything, every next one is the colour farthest from those there are
  const centres = [mean(dots, 1)], near = c => centres.reduce((best, x, k) => (far(c, x) < far(c, centres[best]) ? k : best), 0);
  while (centres.length < n + 11) {
    const next = dots.reduce((best, d) => { const away = far(d[1], centres[near(d[1])]); return away > best[0] ? [away, d[1]] : best; }, [18 ** 2, null])[1];
    if (!next) break;
    centres.push(next);
  }
  let groups = [];
  for (let turn = 0; turn < 6; turn += 1) {
    groups = centres.map(() => []);
    for (const d of dots) groups[near(d[1])].push(d);
    groups.forEach((g, k) => { if (g.length) centres[k] = mean(g, 1); });
  }
  const left = groups.map((g, k) => ({ g, seen: centres[k], share: g.length / dots.length })).filter(x => x.share > .001).sort((a, b) => b.share - a.share), taken = left.splice(0, 1);
  while (taken.length < n && left.length) {
    const tells = x => { const away = Math.sqrt(Math.min(...taken.map(t => far(t.seen, x.seen)))); return away < 34 ? 0 : away * x.share ** .22; };
    const best = left.reduce((a, x) => (tells(x) > tells(a) ? x : a));
    if (!tells(best)) break;
    taken.push(...left.splice(left.indexOf(best), 1));
  }
  return taken.sort((a, b) => b.share - a.share).map(x => mean(x.g, 0).map(Math.round));
}
export const hex = c => `#${c.map(v => v.toString(16).padStart(2, '0')).join('')}`;
