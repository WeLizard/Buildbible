// The first frame of a video that is ordered: a generator keeps the figure, the place and the camera of the picture it
// begins with. The picture is a file, the frame that is on the screen now (so one movement starts where another ends),
// a view from the project's own table of frames, or a shot of the character for a video recipe.
import { angleCheck, angleText, applyReplacements, frameSentences, glueSideBySide, normalizeChoice, readCatalog, resolveChoice, staleChoice, variantTitle, viewTitle } from './first-frames.mjs';
import { sha256Hex } from '../dom.mjs';
import { mountRecipes } from './recipe.mjs';

const KINDS = [['', 'Из настроек движка'], ['file', 'Картинка или кадр ролика'], ['table', 'Из таблицы кадров проекта'], ['recipe', 'По видеорецепту проекта']];

/** ctx: { env, el, press, toast, rigRef(who), player() — the video on the screen or null, repaint() } */
export function mountFrames(ctx) {
  const { env, el, press, toast } = ctx, recipes = mountRecipes(ctx);
  const F = { key: '', table: null, problem: '' };
  const path = () => env.pack()?.framesCatalog || '';
  const fresh = () => ({ kind: '', file: null, seen: '', look: null, recipe: { options: {}, frame: null } });

  function give(first, file) {
    if (first.seen) URL.revokeObjectURL(first.seen);
    Object.assign(first, { file, seen: file ? URL.createObjectURL(file) : '' });
    ctx.repaint();
  }

  /** The frame the owner looks at, in the full size of the video. */
  async function grab(first) {
    const v = ctx.player();
    if (!v) return;
    const c = document.createElement('canvas');
    c.width = v.videoWidth; c.height = v.videoHeight;
    c.getContext('2d').drawImage(v, 0, 0);
    const blob = await new Promise(r => { c.toBlob(r, 'image/png'); });
    if (blob) give(first, new File([blob], `frame-${v.currentTime.toFixed(2).replace('.', '-')}.png`, { type: 'image/png' })); else toast('Кадр ролика не взялся.', 'bad');
  }

  // ---- the project's table ------------------------------------------------------------------------------------------
  async function read(again = false) {
    const key = `${env.pid()}|${path()}`;
    if (!path() || (F.key === key && !again)) return;
    Object.assign(F, { key, table: null, problem: '' });
    try {
      const res = await fetch(env.fileUrl('product', path()), { cache: 'no-store' });
      if (!res.ok) throw new Error(res.status === 404 ? 'такого файла в проекте нет' : `файл не читается (${res.status})`);
      const table = readCatalog(await res.json().catch(() => { throw new Error('файл не похож на таблицу кадров'); }));
      if (F.key === key) F.table = table;
    } catch (e) { if (F.key === key) F.problem = e.message; }
    ctx.repaint();
  }

  function tableBox(first) {
    const where = el('details', { class: 'bn-more', open: !path() || F.problem ? true : null }, el('summary', {}, 'Таблица кадров проекта'),
      el('label', { class: 'bn-stack' }, 'Файл таблицы', el('input', { type: 'text', value: path(), placeholder: 'Путь в проекте, файл .json', 'data-focus': 'frames-path', on: { change: ev => { env.pack().framesCatalog = ev.target.value.trim(); env.savePack().catch(e => toast(e.message, 'bad')); read(); ctx.repaint(); } } })),
      path() ? press('Перечитать', () => read(true)) : null);
    if (!path()) return [where];
    read();
    if (F.problem) return [el('p', { class: 'bn-warn' }, `Таблица не прочитана: ${F.problem}.`), where];
    if (!F.table) return [el('p', { class: 'bn-muted' }, 'Читаю таблицу…')];
    const cat = F.table, lost = first.look && staleChoice(cat, first.look), choice = normalizeChoice(cat, first.look), got = resolveChoice(cat, choice), look = got.lookObj, pair = choice.views.length === 2;
    const set = change => { first.look = { ...choice, ...change }; ctx.repaint(); };
    const other = v => (v === choice.views[0] ? cat.viewIds.find(x => x !== v) : choice.views[0]);
    const select = (title, rows, value, on) => el('label', { class: 'bn-stack' }, title, el('select', { on: { change: ev => on(ev.target.value) } }, rows.map(([v, t]) => el('option', { value: v, selected: v === value }, t))));
    return [
      lost ? el('p', { class: 'bn-warn' }, `Выбор устарел: ${lost}. Выберите кадр заново.`) : null,
      el('div', { class: 'bn-pair' }, select('Образ', cat.looks.map(l => [l.id, l.title]), look.id, v => set({ look: v, variant: '' })),
        look.variants.length > 1 ? select(look.variantLabel, look.variants.map(v => [v, variantTitle(look, v)]), choice.variant, v => set({ variant: v })) : null),
      cat.pair ? el('label', { class: 'bn-check-line' }, el('input', { type: 'checkbox', checked: pair, on: { change: ev => set({ views: ev.target.checked ? [choice.views[0], other(choice.views[0])] : [choice.views[0]] }) } }), 'Два вида рядом в одном кадре') : null,
      el('div', { class: 'bn-frames', role: 'group', 'aria-label': 'Вид' }, cat.viewIds.map(view => {
        const file = look.images[view]?.[choice.variant], check = file ? angleCheck(cat, look, view, choice.variant) : null, at = choice.views.indexOf(view), bad = check?.state === 'bad';
        const says = !file ? 'нет кадра' : bad ? `не тот ракурс: ${angleText(check.measured)}` : pair && at >= 0 ? (at ? 'справа' : 'слева') : '';
        return el('button', { type: 'button', class: `bn-frame${bad ? ' is-bad' : ''}`, 'aria-pressed': String(at >= 0), disabled: !file || bad, title: bad ? check.why : viewTitle(cat, view), on: { click: () => set({ views: pair ? (at >= 0 ? [...choice.views].reverse() : [choice.views[1], view]) : [view] }) } },
          file ? el('img', { src: env.fileUrl('product', look.dir ? `${look.dir}/${file}` : file), alt: '', loading: 'lazy' }) : null, el('span', {}, viewTitle(cat, view)), says ? el('small', {}, says) : null);
      })),
      el('details', { class: 'bn-more' }, el('summary', {}, 'Что таблица добавит к описанию'), el('p', { class: 'bn-muted' }, frameSentences(cat, got) || 'Ничего: для этого кадра в таблице нет текста.')),
      where];
  }

  /** The picture of the table in the companion: one file as it is, two glued side by side. */
  async function tableRef(got) {
    const name = `frame-${got.look}-${got.views.join('-')}-${got.variant}`;
    if (got.files.length === 1) return env.importFile('product', got.files[0], name);
    const urls = got.files.map(f => env.fileUrl('product', f));
    // a browser does not make the same JPEG twice: a glued frame is known by the contents of its halves
    const parts = await Promise.all(urls.map(async u => sha256Hex(await (await fetch(u)).arrayBuffer()))), key = parts.every(Boolean) ? (await sha256Hex(new TextEncoder().encode(parts.join('|')))).slice(0, 12) : '';
    const was = key && env.files().assets.find(a => a.asset.startsWith('frame-') && a.asset.includes(key));
    if (was) return `${was.asset}@${was.sha}`;
    const made = await glueSideBySide(urls);
    return env.uploadRef(new File([made.blob], `${key || made.width}.jpg`, { type: 'image/jpeg' }), name.slice(0, 44));
  }

  async function fromTable(first, prompt) {
    if (!F.table) throw new Error(F.problem ? `таблица кадров не прочитана: ${F.problem}` : 'таблица кадров ещё не прочитана');
    const lost = first.look && staleChoice(F.table, first.look), got = resolveChoice(F.table, first.look);
    if (lost) throw new Error(`выбор кадра устарел: ${lost}`);
    if (got.missing.length) throw new Error(`в таблице нет кадра: ${got.missing.map(v => viewTitle(F.table, v)).join(', ')}`);
    if (got.wrongAngle.length) throw new Error(`кадр показывает не свой ракурс: ${got.wrongAngle.map(w => w.why).join('; ')}`);
    // the sentences of the table are written for the generator; only the owner's own words are translated
    const own = /[а-яё]/i.test(prompt) ? (await env.studio('translate', { text: prompt })).translated : prompt;
    return { prompt: applyReplacements(got, [frameSentences(F.table, got), own].filter(Boolean).join(' ')), inputs: { image: await tableRef(got) } };
  }

  // ---- for the form ------------------------------------------------------------------------------------------------------
  function box(first, who) {
    const v = ctx.player();
    return [
      el('label', { class: 'bn-stack' }, 'Первый кадр', el('select', { on: { change: ev => { first.kind = ev.target.value; ctx.repaint(); } } }, KINDS.map(([id, title]) => el('option', { value: id, selected: id === first.kind }, title)))),
      first.kind === 'file' ? [
        el('div', { class: 'bn-line' }, el('input', { type: 'file', accept: 'image/*', 'aria-label': 'Файл первого кадра', on: { change: ev => give(first, ev.target.files[0] || null) } }), v ? press('Взять кадр с экрана', () => grab(first), { hint: 'Кадр ролика, на котором вы стоите: новый ролик начнётся с него' }) : null),
        first.seen ? el('img', { class: 'bn-frame-seen', src: first.seen, alt: 'Первый кадр' }) : null] : null,
      first.kind === 'table' ? tableBox(first) : null,
      first.kind === 'recipe' ? recipes.box(first.recipe, who) : null];
  }

  /** What the order is sent with: { prompt, inputs, seconds?, params? }. */
  async function prepare(first, prompt, who) {
    if (first.kind === 'recipe') return recipes.prepare(first.recipe, who);
    if (first.kind === 'table') return fromTable(first, prompt);
    if (first.kind === 'file' && !first.file) throw new Error('выберите картинку первого кадра');
    return { prompt, inputs: first.kind === 'file' ? { image: await env.uploadRef(first.file, 'frame') } : {} };
  }

  return { fresh, box, prepare, forget() { Object.assign(F, { key: '', table: null, problem: '' }); recipes.forget(); } };
}
