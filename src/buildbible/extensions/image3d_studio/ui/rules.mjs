// «Модель по картинке» without the document: what is sent to the operations, what stands in the way, how the results are told.
// Tested by tests/test_image3d_page.mjs.

export const PICTURE = 'text-to-image', SPLIT = 'split-views', MODEL = 'image-to-model', TEXTURES = 'model-texture-from-image';
/** The steps of the way and the operation of each. */
export const OPS = { picture: PICTURE, split: SPLIT, model: MODEL, texture: TEXTURES };
export const STEPS = [['picture', 'Картинка'], ['split', 'Разрезка 3 видов'], ['model', '3D-модель'], ['texture', 'Текстуры']];
export const stepOf = operation => Object.keys(OPS).find(s => OPS[s] === operation) || '';
export const PARTS = [['front', 'Фас'], ['side', 'Профиль'], ['back', 'Спина']];
export const PICTURE_FILE = /\.(png|jpe?g|webp)$/i, MODEL_FILE = /\.glb$/i;

// ---- the picture -----------------------------------------------------------------------------------------------------

export const SHEET = 'три вида в ряд';
/** Short words for the views of the operation, in the order a person takes them; a view unknown here keeps its own words. */
const VIEWS = { [SHEET]: '3 вида', 'спереди (фас)': 'Фас', 'сбоку (профиль)': 'Профиль', 'сзади (спина)': 'Спина', 'спереди ¾': 'Спереди ¾', 'сзади ¾': 'Сзади ¾', 'сверху': 'Сверху', 'голова спереди': 'Голова, фас', 'голова сбоку': 'Голова, профиль', 'голова сзади': 'Затылок', 'как в описании': 'По описанию' };
export function viewsOf(operation) {
  const known = Object.keys(VIEWS), all = operation?.params?.properties?.view?.enum || known;
  return [...all].sort((a, b) => (known.indexOf(a) + 1 || 99) - (known.indexOf(b) + 1 || 99)).map(v => [v, VIEWS[v] || v]);
}
export const viewWords = v => VIEWS[v] || v || '';

/** «1536x864 три вида в ряд» → its own words, the size goes into the hint. */
export function sizesOf(operation) {
  const words = { 'квадрат': 'Квадрат', 'вертикальный': 'Вертикальный', 'горизонтальный': 'Горизонтальный', 'три вида в ряд': 'Лист 3 видов', 'лист персонажа': 'Лист персонажа' };
  return (operation?.params?.properties?.size?.enum || []).map(v => { const [, size, about] = /^(\d+x\d+)\s*(.*)$/.exec(v) || [null, v, '']; return [v, words[about] || about || size, null, size.replace('x', ' × ')]; });
}
/** The frame that suits a view: three figures in a row need a wide one, a standing figure a tall one. */
export function sizeFor(view, sizes) {
  const about = view === SHEET ? 'три вида' : view === 'как в описании' || view === 'сверху' ? 'квадрат' : 'вертикальный';
  return sizes.find(s => s.includes(about)) || sizes[0];
}

/** The request for a picture. ``engine``: what is known of the chosen one (work.mjs enginesOf). */
export function pictureOrder(form, engine) {
  const params = { engine: engine.id, prompt: form.prompt.trim(), view: form.view, size: form.size, seed: form.seed };
  for (const name of engine.idle) delete params[name];
  return params;
}
export const pictureRefusal = form => (form.prompt.trim().length < 3 ? 'Опишите, что нарисовать' : '');
export const seedOf = raw => Math.min(2147483647, Math.max(0, Math.round(Number(raw)) || 0));

/** A finished job that was asked for exactly the same: the same number gives the same result, he would wait for nothing. */
export function sameJob(jobs, operation, params, refs) {
  if (params.seed === undefined) return null;  // this engine makes something new every time
  const shas = Object.values(refs).filter(Boolean);
  return jobs.find(j => j.operation === operation && j.status === 'preview' && Object.entries(params).every(([k, v]) => j.params?.[k] === v)
    && Object.keys(j.inputs || {}).length === shas.length && Object.entries(j.inputs || {}).every(([k, i]) => i.sha === refs[k])) || null;
}

// ---- three views -------------------------------------------------------------------------------------------------------------

const GAP = 0.02;  // the least width of a part, of the whole
export const thirds = width => [Math.round(width / 3), Math.round(width * 2 / 3)];
/** One of the two cuts is moved to ``x``: it stays inside the picture and does not pass the other one. */
export function moveCut(cuts, i, x, width) {
  const gap = Math.max(1, Math.round(width * GAP)), [least, most] = i ? [cuts[0] + gap, width - gap] : [gap, cuts[1] - gap];
  return cuts.map((c, n) => (n === i ? Math.round(Math.min(most, Math.max(least, x))) : c));
}

export const boxOf = (a, b) => [[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]];
/** A drawn outline without the points that add nothing: the operation takes up to 4000. */
export function thin(points, least = 3) {
  const out = [];
  for (const p of points) { const last = out[out.length - 1]; if (!last || Math.hypot(p[0] - last[0], p[1] - last[1]) >= least) out.push(p.map(v => Math.round(v))); }
  return out.length > 3000 ? thin(points, least * 2) : out;
}
/** Whether an outline holds anything: a press without a move does not. */
export function holds(points, width) {
  if (points.length < 3) return false;
  const area = Math.abs(points.reduce((sum, [x, y], i) => { const [u, v] = points[(i + 1) % points.length]; return sum + x * v - u * y; }, 0)) / 2;
  return area > (width * GAP) ** 2;
}

export function splitOrder({ how, cuts, areas }) {
  if (how === 'areas') return { regions: JSON.stringify(Object.fromEntries(PARTS.map(([id]) => [id, areas[id]]))) };
  return cuts ? { cuts: cuts.join(',') } : {};
}
export function splitRefusal({ how, areas }) {
  const left = how === 'areas' ? PARTS.filter(([id]) => !areas[id]).map(([, words]) => words.toLowerCase()) : [];
  return left.length ? `Обведите ещё: ${left.join(', ')}` : '';
}
/** How it was cut, for the line under the three views. */
export function splitSaid(report, params = {}) {
  if (!report) return '';
  const how = !report.cuts ? 'По вашим областям' : params.cuts ? 'По вашим линиям' : report.auto ? 'Линии нашлись сами' : 'Пустых промежутков между видами нет, разрезано на трети: проверьте линии';
  return `${how}. Холст ${report.canvas.join(' × ')}${report.alpha ? '' : ', фон картинки остался: прозрачности в ней нет'}.`;
}

// ---- the model and its textures --------------------------------------------------------------------------------------------------

export function modelOrder(form, engine) {
  const params = { engine: engine.id, faces: form.faces, texture: form.texture, seed: form.seed };
  for (const name of engine.idle) delete params[name];
  return params;
}
/** The steps of the slider «Граней»: close ones for a game, far ones for a film. */
export const FACES = [500, 1000, 1500, 2000, 3000, 4000, 5000, 6000, 8000, 10000, 12000, 15000, 20000, 25000, 30000, 40000, 50000];
export const nearFaces = n => FACES.reduce((best, f, i) => (Math.abs(f - n) < Math.abs(FACES[best] - n) ? i : best), 0);

// ---- what was made -------------------------------------------------------------------------------------------------------------------

/** The file an old job was given, if it is still known: {title, path, sha, ref}. */
export function givenTo(job, name, jobs, assets) {
  const given = job.inputs?.[name];
  if (!given) return null;
  if (given.job) {
    const from = jobs.find(j => j.id === given.job), o = from?.outputs?.[given.output];
    return o ? { title: titleOf(from, given.output, jobs), path: `jobs/${from.id}/${o.file}`, sha: o.sha, ref: `job:${from.id}/${given.output}@${o.sha}` } : null;
  }
  const a = assets.find(x => x.asset === given.asset && x.sha === given.sha);
  return a ? { title: a.asset, path: a.file, sha: a.sha, ref: `${a.asset}@${a.sha}` } : null;
}

const bare = title => title.replace(/^[^:]{1,20}: /, '');  // without the word of the view or of the step
/** What a result is called, in his own words where he has said any. */
export function titleOf(job, output = '', jobs = []) {
  const p = job.params || {};
  if (job.operation === PICTURE) return p.view && p.view !== 'как в описании' ? `${viewWords(p.view)}: ${p.prompt}` : p.prompt || 'Картинка';
  const made = name => { const given = job.inputs?.[name], from = given?.job && jobs.find(j => j.id === given.job && j !== job); return from ? bare(titleOf(from, given.output, jobs.filter(j => j !== job))) : given?.asset || ''; };
  const of = (what, whose) => (whose ? `${what}: ${whose}` : what);
  if (job.operation === SPLIT) return of(PARTS.find(([id]) => id === output)?.[1] || 'Три вида', made('image'));
  if (job.operation === MODEL) return of(output === 'high_poly' ? 'Детальная модель' : '3D-модель', made('image'));
  return of({ basecolor: 'Цвет', orm: 'ORM' }[output] || 'Текстуры', made('model'));
}
/** The name a kept result gets: short words of the person, without the word of the view. */
export const nameOf = (job, output, jobs) => bare(titleOf(job, output, jobs)).slice(0, 44) + ({ front: '-front', side: '-side', back: '-back', model: '-model', high_poly: '-high', basecolor: '-basecolor', orm: '-orm', preview: '-textured' }[output] || '');

/** Everything the four operations have made, newest first: [{job, step, title, at, picture, sign}]. ``picture``: a path in the companion. */
export function madeHere(jobs, assets) {
  return jobs.filter(j => j.status === 'preview' && stepOf(j.operation)).map(job => {
    const step = stepOf(job.operation), out = { picture: 'picture', split: 'front', texture: 'basecolor' }[step];
    const picture = out ? job.outputs[out] && `jobs/${job.id}/${job.outputs[out].file}` : givenTo(job, 'image', jobs, assets)?.path;
    return { job, step, title: titleOf(job, '', jobs), at: job.at, picture: picture || '', sign: { picture: 'make', split: 'scissors', model: 'cube', texture: 'material' }[step] };
  });
}
