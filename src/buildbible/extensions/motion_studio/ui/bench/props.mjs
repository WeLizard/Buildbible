// The things of the project a figure may hold: which files are things and what each is called. No DOM: tests read it.

const THING = /(^|[^a-zа-я])(props?|items?|weapons?|предмет[а-я]*)([^a-zа-я]|$)/i, READS = /\.(glb|gltf|fbx)$/i;
const TOOLS = /[^/]\/([^/]*[^a-z/])?tools?([^a-z]|$)/i;  // a rake in art/tools is a thing; the tools folder of the project itself holds its programs
const PAST = /^tools\/|(^|\/)(\.|([^/]*[^a-zа-я/])?(archive|архив)[^/]*\/)/i;  // programs, caches and archives: only what is in work is offered
const RANK = { glb: 0, gltf: 1, fbx: 2 };  // of one thing saved twice the page opens the lightest to read
const stem = path => path.replace(/\.[^.]+$/, ''), ext = path => path.split('.').pop().toLowerCase();

/** What the owner typed → the one thing meant, or the few it may be. */
export function findProp(props, words) {
  const said = words.trim().toLowerCase(), named = props.filter(p => p.title.toLowerCase() === said);
  if (!said || named.length === 1) return { prop: named[0] || null, close: [] };
  const close = props.filter(p => p.title.toLowerCase().includes(said));
  return { prop: close.length === 1 ? close[0] : null, close };
}

/** `files`: [{ name, path, source, temp, pack }] → one entry per thing with a `title` of its own, by title. A model from
 *  the card of an object is that object, called as its card is. */
export function propFiles(files) {
  const things = new Map();
  for (const f of files) {
    if (f.pack) { if (f.pack.role === 'mesh' && f.pack.thing_kind === 'prop' && READS.test(f.path)) things.set(`${f.pack.thing}@${f.pack.version}`, f); continue; }
    if (f.temp || !READS.test(f.path) || PAST.test(f.path) || !(THING.test(f.path) || TOOLS.test(f.path))) continue;
    const key = `${f.source || ''}:${stem(f.path).toLowerCase()}`, known = things.get(key);
    if (!known || RANK[ext(f.path)] < RANK[ext(known.path)]) things.set(key, f);
  }
  const all = [...things.values()], short = f => f.pack?.name || stem(f.path).split('/').pop(), seen = new Map(), names = new Map();
  all.forEach(f => names.set(short(f), (names.get(short(f)) || 0) + 1));
  return all.map(f => {
    let title = names.get(short(f)) > 1 ? `${short(f)} (${f.path.split('/').slice(-3, -1).join('/')})` : short(f);
    const n = (seen.get(title) || 0) + 1;
    seen.set(title, n);
    if (n > 1) title += ` · ${n}`;
    return { ...f, title };
  }).sort((a, b) => a.title.localeCompare(b.title, 'ru'));
}

/** Resolve a prop-card launch only against its accepted mesh rows. A supplied revision
 * must match exactly; without one, only a single accepted mesh for the card is safe. */
export function propFileForCard(files, request) {
  if (!request?.thing || (request.role && request.role !== 'mesh')) return null;
  const rows = (files || []).filter(f => READS.test(f.path || '') && f.pack?.thing === request.thing
    && f.pack?.thing_kind === 'prop' && f.pack?.role === 'mesh'
    && ['acc', 'approved', 'accepted'].includes(String(f.pack?.state || '').toLowerCase()));
  const exact = rows.filter(f => {
    if (request.root && request.root !== 'companion') return false;
    if (request.path && f.path !== request.path) return false;
    if (request.sha256 && (f.pack.sha256 || f.pack.sha) !== request.sha256) return false;
    return true;
  });
  return exact.length === 1 ? exact[0] : null;
}

const FINGERS = new Set(['thumb', 'index', 'middle', 'ring', 'little']);
const MODES = new Set(['hand', 'both', 'paw', 'mouth']);
const vector = v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);

/** Use physics only when its reviewed identity is the exact mesh opened from the card. */
export function propPhysicsForCard(card, file, sourcePhysics = null) {
  const physics = sourcePhysics || card?.physics;
  if (!physics) return { state: 'missing' };
  if (file?.state === 'source' && file?.root === 'product') {
    const ref = new RegExp(`^card:${file.thing}/${file.sha256}/[a-f0-9]{16}$`);
    if (physics.source !== file.source || physics.version !== null || physics.sha !== file.sha256 || physics.ref !== file.ref || !ref.test(file.ref || '')) {
      return { state: 'stale' };
    }
  } else {
    const pack = file?.pack, ref = pack?.ref || file?.ref || (pack && file?.path
      ? `pack:${pack.thing}@${pack.version}/${String(file.path).split('/').pop()}` : '');
    if (!pack || physics.sha !== (pack.sha256 || pack.sha) || physics.version !== pack.version || physics.ref !== ref) {
      return { state: 'stale' };
    }
  }
  const grip = physics.grip;
  const validSize = vector(physics.size) && physics.size.every(n => n > 0);
  const validMass = Number.isFinite(physics.mass_kg) && physics.mass_kg > 0;
  const validGrip = grip && vector(grip.point) && vector(grip.axis) && Math.hypot(...grip.axis) > 1e-8
    && vector(grip.flat) && Math.hypot(...grip.flat) > 1e-8 && Number.isFinite(grip.width) && grip.width > 0
    && Number.isFinite(grip.depth) && grip.depth > 0 && MODES.has(grip.mode)
    && Array.isArray(grip.fingers) && grip.fingers.every(name => FINGERS.has(name));
  if (!validSize || !validMass || !validGrip) return { state: 'invalid' };
  return { state: 'accepted', value: physics };
}

/** The current hand solver has no mouth attachment. Refuse modes that cannot be represented faithfully. */
export function propGripProblem(physics, perf, side) {
  const mode = physics?.grip?.mode;
  if (mode === 'mouth') return 'Хват ртом пока не поддерживается в «Анимации персонажа».';
  if (!perf?.rig?.limbs?.[`arm${side}`]) return `У персонажа нет управляемой ${side === 'L' ? 'левой' : 'правой'} руки для этого хвата.`;
  if (mode === 'both' && (!perf.rig.limbs.armL || !perf.rig.limbs.armR)) return 'Для хвата двумя руками у персонажа должны быть управляемы обе руки.';
  return '';
}

export function propGripSummary(grip) {
  return ({ hand: 'одной рукой', both: 'двумя руками', paw: 'лапой', mouth: 'ртом' })[grip?.mode] || 'по форме';
}
