// What happens after the owner's «Принять»: the next step of a movement starts by itself. A human movement is taken
// off the video by the capture engine, a capture is carried onto the character here in the page; whatever needs
// another way (a creature, the game itself) is offered as such, with the reason. A step made here is written to the
// movement (review_movements.py), so it comes back as a new attempt with the same verdict and remarks.
import { emblem, tiles } from './emblem.mjs';
import { characterFor, shortTitle, splitKey, stageTab, stageAllowed } from './moves.mjs';
import { readVideo } from './views.mjs';
import { mountFrames } from './frames.mjs';
import { titleOf } from './things.mjs';
import { givenOf, movementCharacter } from './character-resources.mjs';
import { MAKERS, PROCEDURAL, assetOf, forRecipes, jobIn, makerBy, makerOf, makerOff, recipeOf } from './recipes.mjs';
import { BODIES, bodyOf, bodyPicture, bodyTiles, isCreature, readsBody, surelyCreature, unasked } from './who.mjs';

const CAPTURE = 'video-to-motion', VIDEO = 'image-to-video', MOTION = 'text-to-motion', STEADY = 'video-steady';
export const TAKEN = 'motion-generate-clip';
const DOES = { [CAPTURE]: 'Снимаю движение с ролика', [MOTION]: 'Делаю движение по описанию', [VIDEO]: 'Делаю новый ролик', [TAKEN]: 'Беру готовый клип', [STEADY]: 'Готовлю запись' };
const MADE = { [CAPTURE]: 'Захват', [MOTION]: 'По описанию', [VIDEO]: 'Ролик', [TAKEN]: 'Готовый клип', [STEADY]: 'Запись с камеры' };
// a movement by a recipe has several makers, and each of them says its own words
const does = job => (job.operation === PROCEDURAL ? makerOf(job.params?.engine).doing : DOES[job.operation]);
const made = (operation, params) => (operation === PROCEDURAL ? makerOf(params?.engine).title : MADE[operation]) || MADE[CAPTURE];
// what of a finished job is kept and how the kept file is called
const GIVES = { [VIDEO]: ['video', 'video'], [STEADY]: ['mp4', 'video'], [MOTION]: ['motion_glb', 'movement'] };
const BY_WORDS = /^По описанию/;
const QUICK = /(?<![а-яё])(?:у|вы|за|по|под|про|пере|от|при|с|раз)?бе(?:г|жи|жа)|прыг|прыж|скач|скак|галоп|\brun|jump|gallop|leap/i;
const POLL = 4000, VARIANTS = 3;

/** One result is captured once: the same file asked for again gives the same job, a retry is a new one. */
export function jobKey(code, stage, file, round = 0) {
  let h = 5381;
  for (const c of file) h = ((h * 33) ^ c.codePointAt(0)) >>> 0;
  return `mv:${stage}:${h.toString(36)}${round ? `.${round}` : ''}:${encodeURIComponent(code)}`.slice(0, 120);
}
export function readKey(key) {
  const m = /^mv:(\d+):([a-z0-9]+)(?:\.(\d+))?:(.+)$/.exec(key || '');
  if (!m) return null;
  let code = '';
  try { code = decodeURIComponent(m[4]); } catch (e) { return null; }
  return { stage: Number(m[1]), file: m[2], round: Number(m[3] || 0), code };
}

/** Engines that move the character's own rig differ in what they are good at, and say so in their title: one that is
 *  made for running and jumps is taken for such words, the plain one for the rest. */
export function rigEngineFor(own, prompt) {
  return own.find(x => QUICK.test(x.title) === QUICK.test(prompt)) || own[0];
}

const NUMBER = /^(\d{2})[a-z]?$/;  // one movement shot as two keeps its number: a11a, a11b

/** The next free code of a group: «d07» after «d06»; `busy` are codes that are being made right now. */
export function freeCode(track, codes) {
  const taken = codes.filter(c => c.startsWith(track)).map(c => NUMBER.exec(c.slice(track.length))).filter(Boolean).map(n => Number(n[1]));
  return `${track}${String(Math.max(0, ...taken) + 1).padStart(2, '0')}`;
}

/** A movement is called by the words it was asked with. */
export function titleFrom(prompt) {
  const first = (prompt || '').trim().split(/[.\n;:]/)[0].trim();
  return first.length <= 60 ? first : `${first.slice(0, 60).replace(/\s+\S*$/, '')}…`;
}

/** What an agent has to know to go on with a movement: its files, every verdict's words and the open remarks. */
export function brief(m, stages, ask, where = '') {
  const lines = [`${ask}\n`, `Движение: ${m.code}, ${shortTitle(m)}${m.group ? ` (${m.group})` : ''}.`];
  if (where) lines.push(where);
  m.steps.forEach((s, i) => s.forEach((it, k) => {
    const verdict = { like: 'принято', rework: 'на переделке', dislike: 'отклонено' }[it.verdict] || 'без оценки';
    lines.push(`${stages[i]}${s.length > 1 ? `, попытка ${k + 1}` : ''}: ${it.model || it.video}, ${verdict}.${it.comment ? ` Комментарий: ${it.comment}` : ''}`);
    (it.remarks || []).filter(r => !r.done).forEach(r => lines.push(`  — ${r.says}`));
  }));
  if (m.required) lines.push('Обязательный маршрут: ' + m.required.map(i => stages[i]).join(' → ') + '. Текущая ступень: ' + stages[m.now.stage] + ' (' + m.now.need + '). Не продвигай непринятую ступень; сначала check_movement_stage.');
  lines.push('', 'Перед работой прочитай памятку инструмента: tool_help("motion-studio"), оценки и пометки — tool_help("review-board").', 'Укажи binding с кодом движения, этапом, ролью и выходом при запуске или сохранении. Студия добавит попытку сама. Оценку ставит владелец.');
  return lines.join('\n');
}

/** The same words from other starting numbers: every variant is a movement of its own, and one picks from them. */
export function seedsFor(count, roll = Math.random) {
  const out = new Set();
  while (out.size < Math.max(1, Math.min(VARIANTS, Math.round(count) || 1))) out.add(1 + Math.floor(roll() * 2e9));
  return [...out];
}

/** Several lines are several movements one after another; the time is shared between them by the length of the words. */
export function stepsOf(text, seconds) {
  const lines = text.split('\n').map(s => s.trim()).filter(Boolean);
  if (lines.length < 2) return null;
  const all = lines.reduce((n, s) => n + s.length, 0), least = Math.min(1, seconds / lines.length), free = seconds - least * lines.length;
  return lines.map(prompt => ({ prompt, seconds: Math.round((least + free * prompt.length / all) * 100) / 100 }));
}

const CARRIED = 'Перенос из BuildBible';

export function mountRelay(ctx) {
  const { env, el, press, section, toast, moves, bench: B } = ctx;
  const R = { jobs: new Map(), baking: '', queue: null, form: null, order: { to: '', prompt: '', seconds: 5, engine: '', own: null, first: null }, text: { to: '', prompt: '', seconds: 4, engine: '', loop: false, count: 1 }, rigs: new Map(), timer: 0, wayOpen: false, seen: new Map(), engine: new Map(), engineOpen: false, how: null, awaited: new Set(), taking: new Set(), recipes: new Map(), recipeStarting: null };

  const frames = mountFrames({ env, el, press, toast, rigRef: who => rigRef(who), player: () => (B.watch && ctx.player()?.videoWidth ? ctx.player() : null), repaint: () => ctx.repaint() });
  R.order.first = frames.fresh();

  const data = () => moves.state.data;
  const wayOf = m => ({ character: '', kind: '', auto: true, ...(data()?.ways[m.track || 'all'] || {}) });
  const tabs = m => m.steps.map((_, i) => stageTab(i, m.steps.length));
  const bodyStage = m => { const i = tabs(m).indexOf('body'); return i < 0 ? 1 : i; };
  const working = j => j && !j.finished;

  function characterOf(m) {
    return movementCharacter(env.files(), data(), m, characterFor);
  }

  /** The height of the hips of the character of this movement, 0 while he is not in the scene. */
  const standOf = code => { const who = characterOf(meant(code)); return (who && ctx.standOf?.(who)) || 0; };

  /** What is begun in a project is finished in it: the owner may open another one while a file is on its way. */
  const still = pid => { if (env.pid() !== pid) throw new Error('пока это делалось, вы открыли другой проект'); };

  async function setRoute(code, first, reason) {
    const required = (data()?.stages || []).map((_, i) => i).filter(i => i >= first);
    if (!required.length) throw new Error('В проекте нет этой ступени');
    const pid = env.pid(), res = await env.board('set_movement_route', { project_id: pid, code, required, reason });
    still(pid);
    data().routes = { ...(data().routes || {}), [code]: res.route };
    return required;
  }
  async function ensureRoute(m, first, reason) {
    if (m.fresh && !Object.keys(data()?.routes || {}).some(code => code.toLowerCase() === m.code.toLowerCase()))
      await setRoute(m.code, first, reason);
  }
  async function checkStage(code, stage) {
    const pid = env.pid();
    await env.board('check_movement_stage', { project_id: pid, code, stage });
    still(pid);
  }

  async function setWay(m, change) {
    const prior = wayOf(m), way = { ...prior, ...change }, pid = env.pid();
    if (way.character !== prior.character && !change.character_sha256) delete way.character_sha256;
    try {
      const res = await env.board('set_movement_way', { project_id: env.pid(), track: m.track || 'all', character: way.character, kind: way.kind, auto: way.auto,
        previous_character: prior.character, ...(way.character_sha256 ? { character_sha256: way.character_sha256 } : {}) });
      if (pid === env.pid()) data().ways[m.track || 'all'] = res.way;
    } catch (e) { toast(`Не сохранено: ${e.message}`, 'bad'); return false; }
    ctx.repaint();
    return pid === env.pid() && wayOf(m).character === way.character;
  }

  // ---- jobs ------------------------------------------------------------------------------------------------
  /** The request that speaks for a movement: one that is still being made goes before those that are over. */
  const jobOf = (code, stage) => [...R.jobs.values()].filter(j => j.at.code === code && j.at.stage === stage).sort((a, b) => Boolean(working(a)) - Boolean(working(b)) || a.at.round - b.at.round).pop() || null;

  /** Jobs of movements outlive the page: finished ones are taken into their movements, running ones are followed. */
  async function sync() {
    clearTimeout(R.timer);
    const pid = env.pid();
    if (!pid || !data()) return;
    let list = [];
    try { list = await env.jobs.list(120); } catch (e) { return; }
    if (pid !== env.pid() || !data()) return;
    for (const job of list) {
      const at = readKey(job.key);
      if (at) R.jobs.set(job.id, { ...job, created: job.at, at });
    }
    let fresh = false, mine = null;
    for (const job of R.jobs.values()) {
      if (pid !== env.pid()) return;
      if (job.status !== 'preview' || job.taken || R.taking.has(job.id)) continue;
      R.taking.add(job.id);
      let item;
      try { item = await take(job); } finally { R.taking.delete(job.id); }
      if (!item) continue;
      fresh = true;
      if (R.awaited.delete(job.id)) mine = { job, item };
    }
    if (pid !== env.pid()) return;
    if (fresh) await moves.load(true);
    if (pid !== env.pid()) return;
    // Open the new procedural take specifically, even when an older take is approved.
    if (mine) {
      const { job, item } = mine;
      if (job.operation === PROCEDURAL) moves.open(job.at.code, job.at.stage, item);
      else moves.open(job.at.code, 0);
    }
    if (makerBy(R.how?.way)) ctx.repaint();
    else ctx.repaintRight();
    if ([...R.jobs.values()].some(working)) R.timer = setTimeout(sync, POLL);
  }

  /** The result of a finished job becomes an attempt of its movement. */
  async function take(job) {
    job.taken = true;
    const m = moves.state.data.movements.find(x => x.code === job.at.code);
    if (m?.steps.some(s => s.some(i => i.note.includes(job.id)))) return false;
    const [output, called] = GIVES[job.operation] || ['motion_glb', 'capture'], words = job.params?.prompt_ru || job.params?.prompt || job.params?.library_clip, pid = env.pid();
    const maker = job.operation === PROCEDURAL ? makerOf(job.params?.engine) : null;
    if (!job.outputs?.[output]) return false;
    try {
      let kept;
      // Current jobs carry this in their manifest. Older mv: jobs can supply
      // their existing movement context on the very same keep request.
      const binding = job.binding || { code: job.at.code, stage: job.at.stage, role: 'attempt', output,
        note: made(job.operation, job.params), ...(!m && words ? { title: titleFrom(words).slice(0, 120) } : {}) };
      if (maker) {
        const keep = async key => {
          still(pid);
          const file = job.outputs[key], name = assetOf(maker, job.id, key);
          if (!file) throw new Error(`В задании отсутствует файл «${maker.files[key] || key}»`);
          const exists = env.jobs.kept(name);
          return exists?.sha === file.sha && exists.file ? exists : env.jobs.keep(job.id, key, name, key === output ? binding : undefined);
        };
        for (const key of Object.keys(maker.files)) await keep(key);
        kept = await keep(output);
      } else {
        kept = await env.jobs.keep(job.id, output, `${called}-${job.at.code}`, binding);
      }
      still(pid);
      return `companion:${kept.file}`;
    } catch (e) { job.problem = e.message; return false; }
  }

  async function startJob(operation, code, stage, file, inputs, params) {
    if ([MOTION, TAKEN, PROCEDURAL].includes(operation)) await ensureRoute(meant(code), stage, operation === PROCEDURAL ? 'Процедурная анимация' : operation === MOTION ? 'Движение по описанию' : 'Готовое движение / библиотека');
    await checkStage(code, stage);
    const failed = [...R.jobs.values()].filter(j => j.at.code === code && j.at.stage === stage && j.at.file === readKey(jobKey(code, stage, file)).file && j.finished);
    const key = jobKey(code, stage, file, failed.length);
    const output = GIVES[operation]?.[0] || 'motion_glb';
    const words = operation === PROCEDURAL ? JSON.parse(params.recipe_json).label : params.prompt_ru || params.prompt || params.library_clip;
    const binding = { code, stage, role: 'attempt', output, note: made(operation, params),
      ...(words ? { title: titleFrom(words).slice(0, 120) } : {}) };
    const pid = env.pid(), job = await env.jobs.start(operation, inputs, params, key, binding);
    still(pid);
    R.jobs.set(job.id, { ...job, created: job.at, at: readKey(key) });
    clearTimeout(R.timer);
    R.timer = setTimeout(sync, 1500);
    return job;
  }

  // ---- which engine takes the movement off a video ------------------------------------------------------------
  /** What is known of a video: null while it is being looked at. A video changed on the disk is looked at anew. */
  function seenVideo(it) {
    const key = `${it.video}@${it.modified}`;
    if (!R.seen.has(key)) {
      R.seen.set(key, null);
      const [root, path] = splitKey(it.video);
      readVideo(env.fileUrl(root, path)).then(r => R.seen.set(key, r), e => R.seen.set(key, { problem: e.message, two: false, seconds: 0 })).then(() => ctx.repaintRight());
    }
    return R.seen.get(key);
  }
  /** The engines that know the body of this movement: a human one is of no use to a beast, and the other way round. */
  const takers = m => env.engines(CAPTURE).filter(x => readsBody(x, wayOf(m).kind));
  const canTake = (m, id) => takers(m).some(x => x.id === id && !x.off);
  /** A figure seen twice is measured, one seen once is guessed; what the owner chose for this movement goes first. */
  function fitting(m, it) {
    if (isCreature(wayOf(m).kind)) { const list = takers(m); return (list.find(x => !x.off) || list[0])?.id || ''; }
    return it && seenVideo(it)?.two && canTake(m, 'two-view') ? 'two-view' : env.engineOf(CAPTURE, 'rgbmocap');
  }
  function engineFor(m, it) {
    const own = R.engine.get(m.code);
    return own && canTake(m, own) ? own : fitting(m, it);
  }
  /** The calm face is remembered for a character of a project, not for a name that another project may have too. */
  const whoIs = m => `${env.pid()} ${(characterOf(m)?.path.split('/').pop() || m.track || '').replace(/\.\w+$/, '')}`.slice(0, 60);

  /** Every engine that takes a movement off a video, the fitting one first; those that do not work here say why. */
  function engineTiles(m, it) {
    const best = fitting(m, it), now = engineFor(m, it);
    return tiles(el, 'Чем снять движение', takers(m).sort((a, b) => (b.id === best) - (a.id === best) || Boolean(a.off) - Boolean(b.off)).map(x => ({ ...x, title: x.title.replace(/ \(.*\)$/, '') })), now, id => { R.engine.set(m.code, id); ctx.repaint(); });
  }
  function engineWhy(m, it) {
    const seen = seenVideo(it);
    return !seen ? 'Смотрю, сколько раз видна фигура…' : engineFor(m, it) === 'two-view' ? 'Фигура видна спереди и сбоку: место каждого сустава, кисти, стопы и лицо измеряются по двум видам.' : seen.two ? 'Фигура видна дважды: «Два вида» измерил бы её точнее.' : 'Фигура видна один раз: глубину движок угадывает.';
  }
  function engineBox(m, it) {
    const now = engineFor(m, it), title = (env.engines(CAPTURE).find(x => x.id === now)?.title || now).replace(/ \(.*\)$/, '');
    return el('details', { class: 'bn-box', open: R.engineOpen || null, on: { toggle: ev => { R.engineOpen = ev.target.open; } } }, el('summary', {}, `Чем снимать: ${title}`), el('p', { class: 'bn-muted' }, engineWhy(m, it)), engineTiles(m, it));
  }

  /** The board takes an attempt of a stage only after the ones before it are accepted: a press it would refuse waits and says for what. */
  const waits = (m, stage) => (stageAllowed(m, stage) ? '' : (m.required || m.steps.map((_, i) => i)).includes(stage) ? `Сначала нажмите «Принять» на этапе «${data().stages[m.now.stage]}».` : 'Этот этап не входит в маршрут приёмки движения.');
  const waitLine = why => (why ? el('p', { class: 'bn-muted' }, why) : null);
  function takePress(m, film, word, { cls = 'is-main', off = false } = {}) {
    const why = waits(m, 1);
    return press(R.starting === m.code ? 'Запускаю…' : word, () => capture(m, film), { cls: why ? '' : cls, hint: why, disabled: Boolean(off || why) || !film || R.starting === m.code });
  }
  const takeWord = m => (m.steps[1].length ? 'Снять движение ещё раз' : 'Снять движение с ролика');

  async function capture(m, it, quiet = false) {
    const pid = env.pid();
    R.starting = m.code; ctx.repaintRight();
    try {
      const [root, path] = splitKey(it.video);
      const [seen] = await Promise.all([readVideo(env.fileUrl(root, path)), env.knowing()]), { seconds } = seen;
      R.seen.set(`${it.video}@${it.modified}`, seen);
      if (seconds > 60) throw new Error('ролик длиннее минуты: снимите движение с его отрезка во вкладке «Захват», «Сделать»');
      still(pid);
      const ref = await env.importFile(root, path, 'video');
      still(pid);
      await startJob(CAPTURE, m.code, 1, `${it.video}@${it.modified}`, { video: ref }, { engine: engineFor(m, it), who: whoIs(m), seconds: Math.max(1, Math.min(60, Math.round(seconds * 100) / 100)), clip_start_s: 0, camera_mode: isCreature(wayOf(m).kind) ? 'background' : 'static', slot: m.code.slice(0, 80) });
    } catch (e) { if (quiet) throw e; toast(`Захват не запущен: ${e.message}`, 'bad'); } finally { R.starting = ''; ctx.repaintRight(); }
  }

  // ---- onto the character ------------------------------------------------------------------------------------
  /** The movement as it stands in the scene goes out as the next attempt on the character. Carried and not corrected by
   *  hand, it gets its sliding feet held on the way. */
  async function give(m, note) {
    const pid = env.pid(), title = m.fresh ? B.doc.title : '';  // taken now: another clip may be opened while the file is written
    await ensureRoute(m, bodyStage(m), "Готовое движение на персонаже / ручная анимация");
    await checkStage(m.code, bodyStage(m));
    const { file, held, speed } = await ctx.bake(m.code, note === CARRIED);
    still(pid);
    const kept = await env.keepFile(file, `on-character-${m.code}`);
    await env.board('add_movement_step', { project_id: pid, code: m.code, stage: bodyStage(m), enforce: true, item_key: `companion:${kept}`, note: held ? `${note}, стопы удержаны на месте: ${held}` : note, ...(title && title !== m.code ? { title: title.slice(0, 200) } : {}) });
    // the file tells its speed to whoever opens it; whoever only reads the list of movements learns it from there
    if (speed) await env.board('set_clip_speed', { project_id: pid, item_key: `companion:${kept}`, m_s: speed }).catch(() => {});
    return env.pid() === pid;
  }

  async function carry(m, note = CARRIED) {
    if (R.baking) return;
    R.baking = m.code; ctx.repaintRight();
    try {
      const here = await give(m, note);
      R.baking = '';
      if (!here) return;
      await moves.load(true);
      moves.open(m.code, bodyStage(m));
    } catch (e) { toast(`На персонажа не перенесено: ${e.message}`, 'bad'); } finally { R.baking = ''; ctx.repaintRight(); }
  }

  const keyOf = who => (who ? `${who.root}:${who.path}` : '');
  /** The scene holds this very movement and nothing is on its way there: its result `it` on its own character, or, without
   *  `it`, any of its results. The name chosen in the list says nothing yet: a file may be long to read, or not open. */
  function ready(m, it = null) {
    if (B.opening || B.at?.code !== m.code || !B.sources.base || !B.file?.skinned) return false;
    const here = B.baseFile.key, who = keyOf(characterOf(m));
    if (m.fresh) return B.clipName === m.code && here === who;  // begun by hand from the pose he stands in
    return it ? it.model === here && (!who || who === B.file.key) : m.steps.some(s => s.some(i => i.model === here));
  }
  function lacks(m) {
    const who = characterOf(m);
    if (!who) return env.files().searching ? 'Ищу модель персонажа в проекте…' : 'Не нашла модель персонажа: укажите её ниже, в «Как делать».';
    if (B.file && !B.file.skinned) return 'В сцене только скелет без персонажа.';
    if (B.file && !B.opening && B.file.key !== keyOf(who)) return `В сцене другой персонаж, ${B.file.name}. Нажмите движение в списке: оно откроется на своём.`;
    return '';
  }

  /** What was taken here is laid onto the character here; what an agent brought for a creature is on its own rig already. */
  const layable = (m, it) => !isCreature(wayOf(m).kind) || BY_WORDS.test(it?.note) || Boolean(jobIn(it?.note));

  // A beast is captured by a press only: its engine reads a gait on four legs, and what is on the video a person sees.
  function approved(m, stage, it) {
    const way = wayOf(m), tab = tabs(m)[stage];
    if (!way.auto || m.now?.need !== "make" || !stageAllowed(m, m.now.stage)) return;
    if (tab === 'video' && m.now.stage === 1 && way.kind && !isCreature(way.kind) && it.video && !m.steps[1]?.length && !working(jobOf(m.code, 1))) capture(m, it);
    if (tab === 'capture' && m.now.stage === bodyStage(m) && layable(m, it) && ready(m, it) && !m.steps[bodyStage(m)].length) carry(m);
  }

  // ---- many at once --------------------------------------------------------------------------------------------
  // ---- what a movement is begun with -------------------------------------------------------------------------------
  /** Whose movements there are: the characters of the project's own map, those begun here and the series of the rest. */
  function groups() {
    const out = new Map((data()?.groups || []).map(g => [g.track, { track: g.track, group: g.title, title: g.title, names: [g.title] }]));
    for (const m of data()?.movements || []) if (m.track) out.set(m.track, { track: m.track, group: m.group || m.track, title: m.group || m.track, names: m.names });
    return [...out.values()];
  }
  function addGroup(group) { data().groups = [...(data().groups || []), { track: group.track, title: group.title }]; data().ways[group.track] = group.way; }
  const busyCodes = () => [...R.jobs.values()].filter(working).map(j => j.at.code);
  const nextCode = track => (track ? freeCode(track, [...(data()?.movements || []).map(x => x.code), ...Object.keys(data()?.routes || {}), ...busyCodes()]) : '');

  /** The movement meant by a code: a known one, or a new one of the group the code belongs to. */
  function meant(code) {
    const known = (data()?.movements || []).find(m => m.code === code);
    if (known) return known;
    const kin = groups().find(g => code.startsWith(g.track) && NUMBER.test(code.slice(g.track.length)));
    const steps = (data()?.stages || []).map(() => []), route = Object.entries(data()?.routes || {}).find(([k]) => k.toLowerCase() === code.toLowerCase())?.[1], required = route?.required || steps.map((_, i) => i);
    return { code, title: '', track: kin?.track || '', group: kin?.group || '', names: kin?.names || [], steps, required, now: { stage: required[0] ?? 0, need: 'make' }, fresh: true };
  }

  /** The request opened over a movement is about that movement, until another name is written. */
  function follow(o, stage) {
    const now = moves.current();
    if (!now || o.seen === now.code) return;
    o.seen = now.code; o.to = now.code;
    recall(o, now, stage);
  }
  /** What the last attempt was asked with, if it was asked here. */
  function recall(o, m, stage) {
    const id = jobIn(m.steps[stage].at(-1)?.note)?.[1], was = id && R.jobs.get(id)?.params;
    if (was?.prompt) Object.assign(o, { prompt: was.prompt_ru || was.prompt, seconds: was.seconds, engine: was.engine, ...('auto_loop' in was ? { loop: was.auto_loop } : {}) });
  }

  /** Whose movement and which one: the same head for a video, a movement by words and a ready clip. */
  function moveFields(o, stage) {
    const m = meant(o.to.trim()), all = groups(), own = (data()?.movements || []).filter(x => x.track === m.track), last = m.steps[stage]?.at(-1), kind = wayOf(m).kind, who = m.code && characterOf(m);
    const said = last ? [last.comment, ...(last.remarks || []).filter(r => !r.done && r.what !== 'keep').map(r => r.text)].filter(Boolean) : [];
    const next = m.track ? (m.fresh ? m.code : nextCode(m.track)) : '';
    return [
      all.length || !own.length ? el('div', { class: 'bn-who-line' }, bodyPicture(el, m.track ? kind : '', 40), el('span', {}, el('b', {}, m.group || 'Кто двигается?'),
        el('small', {}, m.track ? [bodyOf(kind)?.word || 'тело не указано', who ? who.path.split('/').pop() : 'модель не выбрана'].join(', ') : 'Персонаж и способ выбираются в начале')), press(m.track ? 'Сменить' : 'Выбрать', () => ctx.begin(m.track ? { track: m.track } : {}), { cls: m.track ? 'is-low' : 'is-main' })) : null,
      m.track ? el('label', { class: 'bn-stack' }, 'Какое движение', el('select', { on: { change: ev => { o.to = ev.target.value; ctx.repaint(); } } }, el('option', { value: next, selected: m.fresh }, `Новое (${next})`), own.map(x => el('option', { value: x.code, selected: x.code === m.code }, `Ещё одна попытка: ${shortTitle(x)} (${x.code})`))))
        : all.length ? null : [el('label', { class: 'bn-stack' }, 'Движение', el('input', { type: 'text', list: 'bn-codes', value: o.to, 'data-focus': 'order-to', placeholder: 'Имя нового движения или код из списка', on: { input: ev => { o.to = ev.target.value; }, change: () => ctx.repaint() } }),
          m.code ? el('small', { class: 'bn-muted' }, m.fresh ? 'Новое движение' : `Ещё одна попытка: ${shortTitle(m)}`) : null), el('datalist', { id: 'bn-codes' }, own.map(x => el('option', { value: x.code }, shortTitle(x))))],
      said.length ? el('div', { class: 'bn-said' }, el('small', {}, 'Вы просили исправить:'), said.map(t => el('p', {}, t))) : null,
    ];
  }
  const toolsLine = kind => el('div', { class: 'bn-acts' }, press('Все инструменты', () => ctx.toolbox(kind), { icon: 'tools', cls: 'is-low', hint: 'Каждый способ сделать и поправить движение и что из этого готово на этом компьютере' }));

  /** Requests of one kind that are on their way, and those that did not come out. */
  function underway(...operations) {
    return [...R.jobs.values()].filter(j => operations.includes(j.operation) && (working(j) || j.error)).slice(-4)
      .map(j => el('div', { class: 'bn-layer' }, el('span', { class: 'bn-layer-name' }, `${j.at.code}: ${j.error ? 'не вышло' : j.status === 'queued' ? 'в очереди' : 'делается'}`), el('small', { class: 'bn-muted' }, j.error || j.progress?.text || ''), working(j) ? press('Остановить', () => env.jobs.cancel(j.id).then(sync, e => toast(e.message, 'bad'))) : null));
  }

  // ---- a movement by words -------------------------------------------------------------------------------------------
  /** Whoever is no human is moved on his own rig; a run and a jump go better with the way that slides less. */
  function bestByWords(m, list, prompt) {
    const free = list.filter(x => !x.off), own = free.filter(x => x.needs.includes('character')).map(x => ({ ...x, title: x.full || x.title }));
    const pick = isCreature(wayOf(m).kind) ? rigEngineFor(own, prompt) : free.find(x => !x.needs.includes('character'));
    return (pick || free[0] || list[0])?.id || '';
  }

  /** The character's own file for an engine that moves his rig; a ready figure of the workshop is handed over once. */
  async function rigRef({ root, path, expectedSha }) {
    if (root !== 'figures') {
      const ref = await env.importFile(root, path, 'character');
      if (expectedSha && !ref.endsWith('@' + expectedSha)) throw Error('Изменилась версия модели. Перечитай файлы проекта.');
      return ref;
    }
    if (!R.rigs.has(path)) {
      const res = await fetch(env.fileUrl(root, path));
      if (!res.ok) throw new Error('готовая фигура не прочитана');
      R.rigs.set(path, await env.uploadRef(new File([await res.blob()], path), 'character'));
    }
    return R.rigs.get(path);
  }

  function describe(m) {
    Object.assign(R.text, { to: m.code, seen: m.code });
    recall(R.text, m, 1);
    R.how = { code: m.code, way: 'words' };
    env.makeIn('capture');
  }

  // ---- a movement begun from the start sheet: the fields are filled with what is known ----------------------------------
  const opened_ = () => moves.current()?.code || '';  // so that the open movement does not take the fields back
  function goFilm(code, idea) { Object.assign(R.order, { to: code, seen: opened_(), prompt: idea?.words || '' }); env.makeIn('video'); }
  function goWords(code, idea, way = 'words') { Object.assign(R.text, { to: code, seen: opened_(), prompt: idea?.words || '' }); R.how = { code, way }; env.makeIn('capture'); }

  /** A recording of the browser gets even frames first: a capture counts time by them. */
  async function filmed(code, file) {
    const pid = env.pid();
    try {
      const video = await env.uploadRef(file, 'camera');
      still(pid);
      R.awaited.add((await startJob(STEADY, code, 0, `${file.name}|${file.size}|${Date.now()}`, { video }, {})).id);
      goFilm(code, { words: R.order.to === code ? R.order.prompt : '' });
    } catch (e) { toast(`Запись не взята: ${e.message}`, 'bad'); }
  }

  const waysByWords = m => env.engines(MOTION).map(x => ({ ...x, full: x.title, title: x.title.replace(/ \(.*\)$/, ''), off: x.off || (x.needs.includes('character') && !characterOf(m) ? 'Двигает риг персонажа: укажите его модель выше.' : '') }));

  async function sendText() {
    const o = R.text, m = meant(o.to.trim()), prompt = o.prompt.trim();
    if (!m.code) { toast('Назовите движение: по имени оно попадёт в список.', 'bad'); return; }
    if (prompt.length < 3) { toast('Опишите движение: кто и что делает.', 'bad'); return; }
    const pid = env.pid();
    let sent = 0;
    R.starting = 'text'; ctx.repaint();
    try {
      await env.knowing();  // till then it is not known which of them needs the character
      still(pid);
      const list = waysByWords(m), way = list.find(x => x.id === o.engine && !x.off) || list.find(x => x.id === bestByWords(m, list, prompt));
      if (!way || way.off) throw new Error(way?.off || 'движки не подключены');
      const inputs = way.needs.includes('character') ? { character: await rigRef(characterOf(m)) } : {};
      still(pid);
      const seconds = Math.max(1, Math.min(10, Number(o.seconds) || 4)), steps = stepsOf(prompt, seconds), when = Date.now();
      for (const seed of seedsFor(o.count)) {
        await startJob(MOTION, m.code, 1, `${prompt}|${o.seconds}|${way.id}|${when}|${seed}`, inputs, { engine: way.id, prompt: prompt.slice(0, 1000), ...(steps ? { steps_json: JSON.stringify(steps) } : {}), seconds, seed, auto_translate: true, auto_loop: Boolean(o.loop) && !steps, slot: m.code.slice(0, 80) });
        sent += 1;
      }
    } catch (e) { toast(sent ? `Заказано вариантов: ${sent} из ${o.count}. Дальше не вышло: ${e.message}` : `Движение не заказано: ${e.message}`, 'bad'); } finally { R.starting = ''; ctx.repaint(); }
  }

  const byRecipe = (maker, item) => recipeOf(item)?.maker === maker;
  const latestBy = (m, maker) => m.steps[1]?.findLast(it => byRecipe(maker, it));

  function selectedBy(m, maker) {
    const { code, stage, key } = moves.state;
    return code === m.code && stage === 1 ? m.steps[1]?.find(it => it.key === key && byRecipe(maker, it)) : null;
  }

  function recipeDraft(maker, code, item, selected) {
    const source = recipeOf(item)?.job, slot = `${maker.way} ${code}`, prior = R.recipes.get(slot);
    if (prior && prior.source === source && !prior.error) { prior.selected = selected; return prior; }
    const draft = { source, selected, recipe: maker.fresh(standOf(code)), nextKind: 'shift', poseFile: '', loading: Boolean(source), error: '' };
    R.recipes.set(slot, draft);
    if (source) {
      const asset = env.jobs.kept(assetOf(maker, source, 'recipe_json'));
      (async () => {
        try {
          const raw = asset ? await env.request(env.fileUrl('companion', asset.file)) : JSON.parse(R.jobs.get(source)?.params?.recipe_json || 'null');
          if (!raw) throw new Error('файл рецепта недоступен');
          draft.recipe = raw;
        } catch (e) { draft.error = `Рецепт не прочитан: ${e.message}`; }
        finally { draft.loading = false; if (R.recipes.get(slot) === draft) ctx.repaint(); }
      })();
    }
    return draft;
  }

  /** The recipe of this take, of the one in sight or of the last one made so; a new recipe when there is none. */
  function goRecipe(way, code, item) {
    const maker = makerBy(way), m = meant(code), selected = selectedBy(m, maker);
    recipeDraft(maker, code, byRecipe(maker, item) ? item : selected || latestBy(m, maker), selected?.key);
    goWords(code, null, way);
  }

  async function sendRecipe(maker, m, draft) {
    if (R.recipeStarting || draft.loading || draft.error || !forRecipes(wayOf(m).kind)) return;
    const problem = makerOff(env, maker) || maker.check(draft.recipe);
    if (problem) { toast(problem, 'bad'); return; }
    const recipe = JSON.stringify(draft.recipe);
    if (recipe.length > 950_000) { toast('Рецепт слишком большой. Возьмите файл с меньшим числом исходных поз.', 'bad'); return; }
    const starting = R.recipeStarting = {};
    ctx.repaint();
    try {
      const job = await startJob(PROCEDURAL, m.code, 1, `${recipe}|${Date.now()}`, {}, { engine: maker.id, recipe_json: recipe });
      R.awaited.add(job.id);
    } catch (e) { toast(`Движение не заказано: ${e.message}`, 'bad'); }
    finally { if (R.recipeStarting === starting) { R.recipeStarting = null; ctx.repaint(); } }
  }

  function recipeForm(maker, m) {
    const off = makerOff(env, maker);
    const selected = selectedBy(m, maker), prior = R.recipes.get(`${maker.way} ${m.code}`);
    const draft = !prior || (selected && prior.selected !== selected.key)
      ? recipeDraft(maker, m.code, selected || latestBy(m, maker), selected?.key) : prior;
    const jobs = [...R.jobs.values()].filter(j => j.operation === PROCEDURAL && j.at.code === m.code && makerOf(j.params?.engine) === maker);
    const job = jobs.find(working) || jobs.sort((a, b) => String(b.created).localeCompare(String(a.created)))[0];
    const existing = m.steps[1]?.length, who = maker.measured && characterOf(m), stand = standOf(m.code);
    if (who && !stand) ctx.standIn?.(who);
    const place = who ? ctx.whereIs?.(who) || 'away' : 'none', waits = place === 'coming' && !draft.source && !draft.ownHips;
    return [
      off ? el('p', { class: 'bn-warn' }, off) : null,
      draft.loading ? el('p', { class: 'bn-muted', role: 'status' }, 'Открываю рецепт…') : draft.error ? [
        el('p', { class: 'bn-warn' }, draft.error),
        press('Создать новый рецепт', () => { recipeDraft(maker, m.code, null, selected?.key); ctx.repaint(); }),
      ] : el('form', { class: 'bn-form', on: { submit: ev => { ev.preventDefault(); sendRecipe(maker, m, draft); } } },
        maker.fields(ctx, draft, { stand, place, bring: ctx.standIn && (() => ctx.standIn(who, true)) }),
        el('button', { type: 'submit', class: 'bn-btn is-main', disabled: Boolean(off || waits || R.recipeStarting || working(job)) },
          R.recipeStarting ? 'Отправляю…' : waits ? 'Жду персонажа…' : existing ? 'Сделать новый дубль' : 'Сделать движение')),
      working(job) ? progress(job, maker.doing) : null,
      job?.problem ? [el('p', { class: 'bn-warn' }, job.problem), press('Повторить сохранение дубля', sync)] : null,
      job && ['failed', 'cancelled', 'interrupted', 'uncertain'].includes(job.status) ? el('p', { class: 'bn-warn' }, job.error || (job.status === 'cancelled' ? 'Задание остановлено.' : 'Запуск не закончился.')) : null,
    ];
  }

  function recipeFiles(m, it, { maker, job }) {
    const links = Object.entries(maker.files).flatMap(([key, title]) => {
      const asset = env.jobs.kept(assetOf(maker, job, key));
      return asset ? [el('a', { class: 'bn-href', href: env.fileUrl('companion', asset.file), download: true }, title)] : [];
    });
    return section(maker.title,
      press('Изменить рецепт', () => goRecipe(maker.way, m.code, it), { cls: 'is-low' }),
      links.length ? el('div', { class: 'bn-acts' }, links) : null);
  }

  const HERE = [{ id: 'film', picture: 'two-view', title: 'С ролика' }, { id: 'words', picture: 'kimodo', title: 'По описанию' }, { id: 'ready', picture: 'file', title: 'Готовый клип' }];
  const filmOf = m => m.steps[0]?.filter(i => i.video).at(-1) || null;

  /** What a movement is taken from, on the tab where it appears: every way in sight, the fields of the chosen one below. */
  function captureForm() {
    const o = R.text;
    follow(o, 1);
    const m = meant(o.to.trim()), kind = wayOf(m).kind, film = filmOf(m);
    const makers = forRecipes(kind) ? MAKERS : [], ways = [...HERE, ...makers.map(x => ({ id: x.way, picture: x.id, title: x.title }))];
    const last = makers.length ? recipeOf(m.steps[1]?.findLast(recipeOf)) : null;
    const wanted = R.how?.code === m.code ? R.how.way : last ? last.maker.way : film && !m.steps[1].length && (!isCreature(kind) || takers(m).some(x => !x.off)) ? 'film' : 'words';
    const maker = makers.find(x => x.way === wanted), way = makerBy(wanted) && !maker ? 'words' : wanted;
    if (!m.code) return el('div', { class: 'bn-form' }, moveFields(o, 1), toolsLine(''));
    return el('div', { class: 'bn-form' }, moveFields(o, 1),
      el('div', { class: `bn-hows${makers.length ? ' has-recipes' : ''}`, role: 'radiogroup', 'aria-label': 'Откуда взять движение' }, ways.map(x => el('button', { type: 'button', role: 'radio', 'aria-checked': String(x.id === way), on: { click: () => { R.how = { code: m.code, way: x.id }; ctx.repaint(); } } }, emblem(x.id === 'film' && isCreature(kind) ? 'creature' : x.picture, 34), x.title))),
      way !== 'ready' && unasked(kind) ? [kindWords(m, 'чем делать движение'), kindTiles(m)] : way === 'film' ? filmPart(m, film) : way === 'words' ? motionForm(m) : maker ? recipeForm(maker, m) : ctx.readyForm(m.code),
      toolsLine(kind));
  }

  function filmPart(m, film) {
    const job = jobOf(m.code, 1);
    if (isCreature(wayOf(m).kind)) return job && working(job) ? progress(job, does(job) || DOES[CAPTURE]) : creatureBox(m, film);
    const next = el('div', { class: 'bn-acts' }, press('Заказать или положить ролик', () => orderFor(m), { cls: film ? '' : 'is-main' }), press('Записать себя', () => ctx.record(m.code)));
    if (!film) return [el('p', {}, 'Ролика у этого движения ещё нет.'), next, el('h3', {}, 'Чем снимется движение'), engineTiles(m, null)];
    return [el('p', { class: 'bn-muted' }, `Ролик: ${film.video.split('/').pop()}. ${engineWhy(m, film)}`), engineTiles(m, film),
      job && working(job) ? progress(job, does(job) || DOES[CAPTURE]) : [waitLine(waits(m, 1)), takePress(m, film, takeWord(m))], next];
  }

  function motionForm(m) {
    const o = R.text, list = waysByWords(m), best = bestByWords(m, list, o.prompt), now = list.some(x => x.id === o.engine && !x.off) ? o.engine : best, needs = list.some(x => x.needs.includes('character'));
    if (!list.length) return el('p', { class: 'bn-muted' }, 'Движки, которые делают движение по описанию, не подключены.');
    return el('form', { class: 'bn-form', on: { submit: ev => { ev.preventDefault(); sendText(); } } },
      needs && !characterOf(m) ? characterSelect(m) : null,
      el('label', { class: 'bn-stack' }, 'Что происходит', el('textarea', { rows: 3, value: o.prompt, 'data-focus': 'text-prompt', placeholder: 'Одно движение одной фразой: «Кот крадётся вперёд, пригнувшись»', on: { input: ev => { o.prompt = ev.target.value; }, change: () => ctx.repaint() } }),
        el('small', { class: 'bn-muted' }, stepsOf(o.prompt, 4) ? `Движений подряд: ${stepsOf(o.prompt, 4).length}, по одному в строке` : 'Несколько строк станут движениями подряд')),
      el('div', { class: 'bn-xyz' }, el('label', { class: 'bn-field' }, 'Секунд', el('input', { type: 'number', min: 1, max: 10, step: 0.5, value: o.seconds, on: { change: ev => { o.seconds = Number(ev.target.value) || 4; } } })),
        stepsOf(o.prompt, 4) ? null : el('label', { class: 'bn-check-line', title: 'Из движения вырежется отрезок, который повторяется без шва' }, el('input', { type: 'checkbox', checked: Boolean(o.loop), on: { change: ev => { o.loop = ev.target.checked; } } }), 'По кругу')),
      el('div', { class: 'bn-stack' }, el('span', { id: 'bn-variants' }, 'Вариантов на выбор'),
        el('div', { class: 'bn-seg', role: 'group', 'aria-labelledby': 'bn-variants' }, Array.from({ length: VARIANTS }, (_, i) => i + 1).map(n => el('button', { type: 'button', 'aria-pressed': String(o.count === n), on: { click: () => { o.count = n; ctx.repaint(); } } }, String(n)))),
        o.count > 1 ? el('small', { class: 'bn-muted' }, 'По тем же словам выйдут разные движения. Делаются по очереди и появятся рядом, попытками в «Захвате».') : null),
      tiles(el, 'Чем сделать движение', list.sort((a, b) => (b.id === best) - (a.id === best)), now, id => { o.engine = id; ctx.repaint(); }),
      el('button', { type: 'submit', class: 'bn-btn is-main', disabled: R.starting === 'text' }, R.starting === 'text' ? 'Отправляю…' : o.count > 1 ? `Сделать вариантов: ${o.count}` : 'Сделать движение'),
      underway(MOTION));
  }

  const toCapture = () => (data()?.movements || []).filter(m => m.now.need === 'make' && tabs(m)[m.now.stage] === 'capture' && wayOf(m).kind && !isCreature(wayOf(m).kind) && !jobOf(m.code, 1));
  const toCarry = () => (data()?.movements || []).filter(m => m.now.need === 'make' && tabs(m)[m.now.stage] === 'body' && m.steps[1].at(-1)?.model && layable(m, m.steps[1].at(-1)) && characterOf(m));

  async function captureAll() {
    const list = toCapture(), q = R.queue = { title: 'Ставлю в очередь захвата', done: 0, of: list.length, bad: [] };
    for (const m of list) {
      if (R.queue !== q || q.stop) break;
      try { await capture(m, m.steps[0].filter(i => i.verdict === 'like').at(-1) || m.steps[0].at(-1), true); } catch (e) { q.bad.push(`${m.code}: ${e.message}`); }
      q.done += 1; ctx.repaint();
    }
    finish(q);
  }

  async function carryAll() {
    const list = toCarry(), q = R.queue = { title: 'Переношу на персонажа', done: 0, of: list.length, bad: [] };
    for (const m of list) {
      if (R.queue !== q || q.stop) break;
      try {
        await moves.openAnd(m.code, 1);
        if (!ready(m, m.steps[1].at(-1))) throw new Error(lacks(m) || 'движение не легло на персонажа');
        await give(m, CARRIED);
      } catch (e) { q.bad.push(`${m.code}: ${e.message}`); }
      q.done += 1; ctx.repaint();
    }
    if (R.queue === q) await moves.load(true);
    finish(q);
  }

  function finish(q) { q.over = true; ctx.repaint(); }

  /** Above the list of movements: what can be done for all of them with one press. */
  function batch() {
    const q = R.queue;
    if (q) return el('div', { class: 'bn-pad bn-batch' }, el('p', {}, q.over ? `Готово: ${q.done - q.bad.length} из ${q.of}.` : `${q.title}: ${q.done} из ${q.of}`),
      q.over ? null : el('progress', { max: String(q.of), value: q.done }), q.bad.length ? el('details', {}, el('summary', {}, `Не вышло: ${q.bad.length}`), q.bad.map(t => el('p', { class: 'bn-muted' }, t))) : null,
      q.over ? press('Понятно', () => { R.queue = null; ctx.repaint(); }) : press('Остановить', () => { q.stop = true; }));
    const a = toCapture().length, b = toCarry().length;
    if (!a && !b) return null;
    return el('div', { class: 'bn-pad bn-batch' },
      b ? press(`Перенести на персонажа все принятые: ${b}`, carryAll, { hint: 'По очереди, здесь же. Каждое движение придёт к вам на оценку' }) : null,
      a ? press(`Снять движение со всех принятых роликов: ${a}`, captureAll, { hint: 'Встанут в очередь видеокарты и пойдут по одному' }) : null);
  }

  // ---- «Дальше» --------------------------------------------------------------------------------------------------
  function progress(job, title) {
    const p = job.progress || {};
    return section(title, el('progress', { max: '1', value: p.fraction || null }), el('p', { class: 'bn-muted' }, p.text || (job.status === 'queued' ? 'В очереди за видеокартой' : 'Идёт')),
      env.jobs.waitsForRoom(job) ? press('Не ждать', async () => { try { await env.jobs.hurry(job.id); } catch (e) { toast(e.message, 'bad'); } sync(); }, { hint: 'Запустить, хотя компьютер занят' }) : null, press('Остановить', async () => { try { await env.jobs.cancel(job.id); } catch (e) { toast(e.message, 'bad'); } sync(); }));
  }

  /** The movement of a video on the character at once, by guess: to look at while the capture takes its minutes. */
  function draftBox(busy = false) {
    const on = ctx.draft.on();
    if (ctx.draft.strange()) return section('Черновик на персонаже', el('p', { class: 'bn-muted' }, 'Для этого ролика черновика нет: он узнаёт людей и тех, кто сложен как человек, а эту фигуру путает.'));
    return section('Черновик на персонаже', el('p', { class: 'bn-muted' }, on ? 'Персонаж повторяет ролик сразу, на глаз: глубина и кисти приблизительные. Черновик никуда не сохраняется.' : busy ? 'Пока идёт захват, посмотрите движение на персонаже вчерне.' : 'Посмотреть движение на персонаже сразу, до захвата.'),
      press(ctx.draft.busy() ? 'Готовлю…' : on ? 'Убрать черновик' : 'Показать черновик', () => ctx.draft.flip(), { disabled: ctx.draft.busy() }));
  }
  async function draftOf(m) { await moves.open(m.code, 0); await ctx.draft.start(); }

  const kindTiles = m => bodyTiles(el, '', id => setWay(m, { kind: id }));
  const kindWords = (m, why) => el('p', {}, `Кто движется${m.group ? ` в группе «${m.group}»` : ''}? От этого зависит, ${why}. Спрошу один раз.`);
  const kindAsk = m => section('Дальше', kindWords(m, 'чем снимать движение'), kindTiles(m));

  function auto(m) {
    return el('label', { class: 'bn-check-line' }, el('input', { type: 'checkbox', checked: wayOf(m).auto, on: { change: ev => setWay(m, { auto: ev.target.checked }) } }), 'Следующий шаг начинается сам');
  }

  async function askAgent(m, ask, where) {
    // the agent works by the project's documents: it is told the project's own names of the stages too
    const { stages, own } = data(), text = brief(m, stages.map((s, i) => (own[i] === s ? s : `${s} («${own[i]}»)`)), ask, where);
    if (await env.askAgent(text)) return;
    const field = el('textarea', { rows: 14, readonly: true, 'aria-label': 'Поручение агенту' });
    field.value = text;
    const box = el('dialog', { class: 'bn-errand', 'aria-label': 'Поручение агенту' }, el('p', {}, 'Скопируйте поручение и вставьте его агенту.'), field, el('div', { class: 'bn-acts' }, press('Закрыть', () => box.close())));
    box.addEventListener('close', () => box.remove());
    ctx.host.appendChild(box); box.showModal(); field.focus(); field.select();
  }

  function box(m, stage, it) {
    const covered = m.steps.findIndex(list => list.at(-1)?.review_covered_by === stage);
    if (covered >= 0 && !stageAllowed(m, stage)) return [section('Приёмка',
      el('p', { class: 'bn-muted' }, `Этап принят. Для новой попытки нужна перепроверка «${data().stages[covered]}».`),
      press('К текущей ступени', () => moves.open(m.code, m.now.stage)),
      press('К перепроверке', () => moves.open(m.code, covered))), wayBox(m)];
    if (!stageAllowed(m, stage)) return [section('Приёмка', el('p', { class: 'bn-warn' }, (m.required || []).includes(stage) ? 'Следующая ступень заблокирована: сначала примите обязательную предыдущую.' : 'Эта ступень не входит в выбранный маршрут.'), press('К текущей ступени', () => moves.open(m.code, m.now.stage))), wayBox(m)];
    const tab = tabs(m)[stage], way = wayOf(m), job = jobOf(m.code, 1), video = jobOf(m.code, 0), liked = it?.verdict === 'like';
    const failed = job && ['failed', 'cancelled', 'interrupted', 'uncertain'].includes(job.status) ? el('p', { class: 'bn-warn' }, job.error || 'Прошлый запуск не закончился.') : job?.problem ? el('p', { class: 'bn-warn' }, job.problem) : null;
    const redo = it && ['rework', 'dislike'].includes(it.verdict);
    let main = null;
    if (tab === 'video') {
      if (working(video)) main = progress(video, DOES[video.operation]);
      else if (!it || redo) main = section('Дальше', el('p', {}, it ? 'Нужен новый ролик: комментарий и замечания уже перед вами.' : 'Нужен ролик.'), press('Заказать ролик', () => orderFor(m), { cls: 'is-main' }));
      else if (m.steps[1].length) main = section('Дальше', press('Посмотреть захват', () => moves.open(m.code, 1)));
      else if (unasked(way.kind)) main = kindAsk(m);
      else if (working(job)) main = progress(job, does(job) || DOES[CAPTURE]);
      else if (isCreature(way.kind)) main = [failed, creatureBox(m, it)];
      else main = section('Дальше', failed, liked ? null : el('p', { class: 'bn-muted' }, way.auto ? 'После «Принять» захват движения начнётся сам.' : 'После оценки можно снять движение с ролика.'),
        takePress(m, it, failed ? 'Снять движение снова' : 'Снять движение с ролика'), engineBox(m, it), auto(m));
    } else if (tab === 'capture') {
      const film = m.steps[0].at(-1);
      if (working(job)) main = [progress(job, does(job) || DOES[CAPTURE]), film && !surelyCreature(way.kind) ? el('div', { class: 'bn-acts' }, press('Черновик на персонаже', () => draftOf(m), { hint: 'Движение ролика на персонаже сразу, пока идёт захват' })) : null];
      else if (!it) main = section('Дальше', failed || el('p', {}, 'Движения ещё нет: его снимают с ролика или делают по описанию.'), el('div', { class: 'bn-acts' }, press('К ролику', () => moves.open(m.code, 0), { cls: film ? 'is-main' : '', disabled: !film }), press('По описанию', () => describe(m), { cls: film ? '' : 'is-main' })));
      else if (redo && recipeOf(it)) main = section('Дальше', failed, press('Править клип', () => env.goTab('edit')));
      else if (redo && BY_WORDS.test(it.note)) main = section('Дальше', failed, el('p', {}, 'Сделать заново другими словами или другим движком, поправить руками.'), el('div', { class: 'bn-acts' }, press('Сделать заново', () => describe(m), { cls: 'is-main' }), press('Править', () => env.goTab('edit')), film ? press('К ролику', () => moves.open(m.code, 0)) : null));
      else if (redo && unasked(way.kind)) main = [failed, kindAsk(m)];
      else if (redo && isCreature(way.kind)) main = [failed, creatureBox(m, film)];
      else if (redo) main = section('Дальше', failed, el('p', {}, 'Снять заново с того же ролика, поправить руками или взять другой ролик.'), film ? waitLine(waits(m, 1)) : null, el('div', { class: 'bn-acts' }, takePress(m, film, 'Снять заново', { cls: '' }), press('Править', () => env.goTab('edit')), press('По описанию', () => describe(m)), press('К ролику', () => moves.open(m.code, 0))), film ? engineBox(m, film) : null);
      else if (m.steps[bodyStage(m)].length) main = section('Дальше', press('Посмотреть на персонаже', () => moves.open(m.code, bodyStage(m))));
      else {
        const why = lacks(m), later = waits(m, bodyStage(m)), itself = way.auto && !liked && layable(m, it) && m.now.stage === 1;
        main = [ready(m, it) ? ctx.frozen() : null, section('Дальше', why ? el('p', { class: 'bn-warn' }, why) : el('p', { class: 'bn-muted' }, 'В сцене движение уже на персонаже.', itself ? ' После «Принять» оно само перейдёт на следующий этап.' : later && ` ${later}`),
          press(R.baking === m.code ? 'Переношу…' : 'Перенести на персонажа', () => carry(m), { cls: liked && !later ? 'is-main' : '', hint: later, disabled: Boolean(R.baking || later) || !ready(m, it) }), auto(m))];
      }
    } else if (tab === 'body') {
      if (!it) main = section('Дальше', el('p', {}, 'На персонажа ещё не перенесено.'), m.steps[1].length ? press('К захвату', () => moves.open(m.code, 1), { cls: 'is-main' }) : null);
      else if (redo) main = section('Дальше', el('div', { class: 'bn-acts' }, it.model ? press('Править самому', () => env.goTab('edit'), { cls: 'is-main' }) : null, it.model ? null : press('Перенести заново из захвата', () => moves.open(m.code, 1), { cls: 'is-main', disabled: !m.steps[1].length }),
        press('Поручить агенту', () => askAgent(m, 'Переделай движение по комментарию и замечаниям владельца.'))));
      else main = section('Дальше', el('p', { class: 'bn-muted' }, 'В саму игру клип ставит агент: BuildBible файлы игры не меняет.'), press('Поручить агенту', () => askAgent(m, 'Поставь принятое движение в игру и сними короткую запись из неё для оценки.'), { cls: liked ? 'is-main' : '', disabled: !stageAllowed(m, m.steps.length - 1) }));
    } else if (tab === 'game' && (redo || !it)) main = section('Дальше', press('Поручить агенту', () => askAgent(m, it ? 'Исправь движение в игре по комментарию и замечаниям владельца.' : 'Поставь принятое движение в игру и сними короткую запись из неё для оценки.'), { cls: 'is-main' }));
    const recipe = tab === 'capture' && recipeOf(it);
    return [recipe ? recipeFiles(m, it, recipe) : null, main, tab === 'video' && it && !surelyCreature(way.kind) ? draftBox(working(job)) : null, wayBox(m)];
  }

  // An engine of human bodies is not offered for a creature at all (the owner's word of 2026-12-20: turned-out legs, a
  // body pulled forward); what a creature has instead, and what it costs. `film` — the video its movement is taken from.
  function creatureBox(m, film) {
    const own = env.engines(MOTION).find(x => x.needs.includes('character')), beasts = takers(m), best = beasts.find(x => x.id === engineFor(m, film));
    return section('Дальше', el('p', {}, best ? 'Захват человека зверю не подходит: у него свои пути.' : 'Захват человека выворачивает животному ноги и тянет тело вперёд, поэтому для существа другие пути:'),
      el('ul', { class: 'bn-ways' },
        best ? el('li', {}, emblem(best.id, 40), el('strong', {}, 'Снять движение с ролика'), el('span', { class: 'bn-muted' }, best.off || best.about),
          film && !best.off ? el('span', { class: 'bn-muted' }, 'Годится ролик, где зверь виден целиком, лучше сбоку, и стоит, идёт или бежит на четырёх лапах. Прыжок на задние лапы, сидение и лежание выйдут неверно.') : null,
          film && !best.off ? waitLine(waits(m, 1)) : null,
          film ? takePress(m, film, takeWord(m), best.off ? { cls: '', off: true } : {})
            : press('Заказать или положить ролик', () => orderFor(m), { cls: 'is-main' })) : null,
        el('li', {}, emblem(own?.id || 'make', 40), el('strong', {}, 'Движение по описанию на его же риге'), el('span', { class: 'bn-muted' }, 'Прямо здесь: одна фраза, около минуты.'), press('Описать движение', () => describe(m))),
        el('li', {}, emblem('creature', 40), el('strong', {}, best ? 'Прочитать с ролика любое движение' : 'Прочитать движение с ролика'), el('span', { class: 'bn-muted' }, 'Video2Rig сперва учится на этом персонаже, около 40 минут видеокарты на каждого. Подготовку ведёт агент.'), press('Поручить агенту', () => askAgent(m, 'Сними движение существа с принятого ролика через Video2Rig: подготовь персонажа, если он ещё не подготовлен, прочитай ролик и проверь результат на кадрах.')))));
  }

  function kindSelect(m) {
    return el('label', { class: 'bn-stack' }, 'Кто движется', el('select', { on: { change: ev => setWay(m, { kind: ev.target.value }) } }, [['', 'не указано'], ...BODIES.map(b => [b.id, b.title]), ...(wayOf(m).kind === 'animal' ? [['animal', bodyOf('animal').title]] : [])].map(([v, t]) => el('option', { value: v, selected: wayOf(m).kind === v }, t))));
  }

  /** Models to choose a character from: the project's own ones, then the ready figures. `none` — what is said while nothing is chosen. */
  /** A model that is not offered any more, said for a person: a copy in work by its name, not by the number of its version. */
  const placeName = key => { const path = splitKey(key)[1], [, copy, name] = /^assets\/([^/]+)\/revs\/[^/]+\/(.+)$/.exec(path) || []; return copy ? `${name}, рабочая копия «${copy}»` : path; };
  function modelSelect({ names, chosen, none, on }) {
    const words = names.map(n => n.toLowerCase()), files = env.files().models.filter(f => !f.temp && /\.(glb|gltf|fbx)$/i.test(f.path)), figures = env.figures().map(f => ({ key: `figures:${f.file.split('/').pop()}`, title: `Готовая фигура: ${f.title}` }));
    // characters lie in folders of characters or are called like the group; clips and props are not offered
    // a model with a skeleton from the card of a thing is nearer than any: somebody has put it there as the thing itself
    const like = f => { const dir = f.path.slice(0, -f.name.length); if (f.pack) return f.pack.role !== 'rig' ? 9 : words.includes(f.pack.name.toLowerCase()) ? -1 : 0.2; return f.source === 'companion' && /^assets\/(rig-|hero-|pl-[^/]*rigged-glb)/.test(f.path) ? 0.5 : /anim|clip|mocap/i.test(f.path) ? 9 : words.some(w => f.name.toLowerCase().startsWith(w)) ? 0 : /(^|\/)(characters?|heroes|npcs?|rigs?)\//i.test(dir) ? 1 : 9; };
    const list = files.filter(f => like(f) < 9).sort((a, b) => like(a) - like(b) || a.path.localeCompare(b.path)).slice(0, 80).map(f => ({ key: `${f.source}:${f.path}`, title: titleOf(f) }));
    const known = [...list, ...figures], option = x => el('option', { value: x.key, selected: x.key === chosen }, x.title);
    return el('label', { class: 'bn-stack' }, 'Персонаж', el('select', { on: { change: ev => on(ev.target.value) } }, el('option', { value: '', selected: !chosen }, none),
      chosen && !known.some(x => x.key === chosen) ? option({ key: chosen, title: placeName(chosen) }) : null, list.map(option), figures.map(option)));
  }

  /** `found`: the model that stands for him while none is chosen; `after`: what is done with another choice. */
  function characterSelect(m, found = null, after = null) {
    const way = wayOf(m), who = (!way.character && found) || characterOf(m);
    return modelSelect({ names: m.names, chosen: givenOf(env.files(), way).key, none: way.character ? 'По карточке или имени' : who ? `${found ? 'Как было в наборе' : who.expectedSha ? 'Из карточки' : 'Найден по имени'}: ${who.path.split('/').pop()}` : 'Не выбран', on: async character => { await setWay(m, { character }); after?.(); } });
  }

  /** How the whole group is made: its character and kind. */
  function wayBox(m) {
    const way = wayOf(m), who = characterOf(m);
    const about = [who ? who.path.split('/').pop() : 'персонаж не найден', bodyOf(way.kind)?.word || '', who?.newer ? 'есть модель новее' : ''].filter(Boolean).join(', ');
    return el('details', { class: 'bn-box', open: R.wayOpen || null, on: { toggle: ev => { R.wayOpen = ev.target.open; } } }, el('summary', {}, `Как делать: ${about}`),
      el('p', { class: 'bn-muted' }, m.group ? `Для всей группы «${m.group}».` : 'Для всех движений проекта.'),
      characterSelect(m),
      ...(who?.newer ? [el('p', { class: 'bn-muted' }, 'За движениями закреплена прежняя версия модели.'), press('Взять новую', () => setWay(m, { character: who.newer }), { hint: 'Готовые движения и оценки не изменятся' })] : []),
      kindSelect(m));
  }

  /** In «Правка»: the corrected clip goes back to the movement as a new attempt. */
  function editBox() {
    const m = moves.current();
    if (!m || B.at?.code !== m.code || !B.sources.base) return null;
    const own = ready(m), later = m.fresh ? '' : waits(m, bodyStage(m));  // another clip may be given to a movement too, but not by mistake
    return el('div', { class: 'bn-give' }, waitLine(later), press(R.baking ? 'Сохраняю…' : own ? `Отдать на оценку: ${m.code}` : `Отдать этот клип попыткой ${m.code}`, () => carry(m, 'Правка в BuildBible'), { cls: own && !later ? 'is-main' : '', disabled: Boolean(R.baking || B.opening || later) || !B.file?.skinned, hint: 'Станет новой попыткой на этапе «На персонаже». Прежние попытки останутся' }));
  }

  // ---- ordering a video --------------------------------------------------------------------------------------------
  function orderFor(m) {
    Object.assign(R.order, { to: m.code, seen: m.code });
    recall(R.order, m, 0);
    env.makeIn('video');
  }

  async function sendOrder() {
    const o = R.order, code = o.to.trim();
    if (!code) { toast('Назовите движение: по имени ролик попадёт в список.', 'bad'); return; }
    const pid = env.pid();
    R.starting = 'video'; ctx.repaint();
    try {
      if (o.own && /\.webm$/i.test(o.own.name)) { const { own } = o; o.own = null; await filmed(code, own); } else if (o.own) {
        const kept = await env.keepFile(o.own, `video-${code}`);
        await env.board('add_movement_step', { project_id: pid, code, stage: 0, item_key: `companion:${kept}`, note: 'Свой ролик', ...(meant(code).fresh && o.prompt.trim() ? { title: titleFrom(o.prompt) } : {}) });
        o.own = null;
        if (pid !== env.pid()) return;
        await moves.load(true);
        moves.show('moves'); moves.open(code, 0);
      } else {
        if (o.first.kind !== 'recipe' && o.prompt.trim().length < 3) throw new Error('опишите, что происходит в кадре');
        const engine = o.engine || env.engineOf(VIDEO, 'freevideo'), { prompt, inputs, seconds, params } = await frames.prepare(o.first, o.prompt.trim(), characterOf(meant(code)));
        still(pid);
        await startJob(VIDEO, code, 0, `${prompt}|${seconds || o.seconds}|${engine}|${Date.now()}`, inputs, { engine, prompt, seconds: seconds || Number(o.seconds) || 5, seed: 1 + Math.floor(Math.random() * 2e9), ...params });
      }
    } catch (e) { toast(`Ролик не заказан: ${e.message}`, 'bad'); } finally { R.starting = ''; ctx.repaint(); }
  }

  function videoForm() {
    const o = R.order;
    follow(o, 0);
    const engines = env.engines(VIDEO), m = meant(o.to.trim()), who = m.code ? characterOf(m) : null, recipe = o.first.kind === 'recipe', kind = m.code ? wayOf(m).kind : '';
    if (!m.code && (groups().length || !data()?.movements.length)) return el('div', { class: 'bn-form' }, moveFields(o, 0), toolsLine(''));
    const file = (title, key, accept) => el('label', { class: 'bn-stack' }, title, el('input', { type: 'file', accept, on: { change: ev => { o[key] = ev.target.files[0] || null; ctx.repaint(); } } }), o[key] ? el('small', {}, o[key].name) : null);
    return el('form', { class: 'bn-form', on: { submit: ev => { ev.preventDefault(); sendOrder(); } } },
      moveFields(o, 0),
      engines.length ? [
        frames.box(o.first, who),
        recipe ? null : el('label', { class: 'bn-stack' }, 'Что происходит в кадре', el('textarea', { rows: 5, value: o.prompt, 'data-focus': 'order-prompt', placeholder: 'Кто, что делает, откуда смотрит камера. Для захвата лучше: всё тело в кадре, камера стоит', on: { input: ev => { o.prompt = ev.target.value; } } })),
        engines.length > 1 ? tiles(el, 'Чем сделать ролик', engines.map(x => ({ ...x, title: x.title.replace(/ \(.*\)$/, '') })), o.engine || engines[0].id, id => { o.engine = id; ctx.repaint(); }) : null,
        recipe ? null : el('div', { class: 'bn-xyz' }, el('label', { class: 'bn-field' }, 'Секунд', el('input', { type: 'number', min: 1, max: 10, step: 0.5, value: o.seconds, on: { change: ev => { o.seconds = Number(ev.target.value) || 5; } } }))),
      ] : el('p', { class: 'bn-muted' }, 'Генератор видео не подключён: можно положить свой ролик.'),
      file('Или свой готовый ролик', 'own', 'video/*'),
      m.code && !isCreature(kind) ? el('div', { class: 'bn-acts' }, press('Или записать себя с камеры', () => ctx.record(m.code), { icon: 'camera' })) : null,
      el('button', { type: 'submit', class: 'bn-btn is-main', disabled: R.starting === 'video' }, R.starting === 'video' ? 'Отправляю…' : o.own ? 'Положить ролик' : 'Сделать ролик'),
      underway(VIDEO, STEADY), toolsLine(kind));
  }

  return { groups, addGroup, nextCode, setRoute, ensureRoute, checkStage, goFilm, goWords, goRecipe, filmed, modelSelect, characterOf, characterSelect, rigRef, wayOf, setWay, bodyStage, meant, follow, moveFields, underway, startJob, still, approved, box, batch, editBox, videoForm, captureForm, askAgent, sync, state: R, forget() { clearTimeout(R.timer); R.jobs.clear(); R.rigs.clear(); R.queue = null; frames.forget(); Object.assign(R.order, { to: '', seen: '', first: frames.fresh() }); Object.assign(R.text, { to: '', seen: '' }); R.engine.clear(); R.how = null; R.awaited.clear(); R.recipes.clear(); R.taking.clear(); R.recipeStarting = null; } };
}
