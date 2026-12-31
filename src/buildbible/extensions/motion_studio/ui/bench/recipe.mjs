// Video recipes of the project: its own catalog says how a movement is asked of a video generator so that it can be
// taken off the video later — two strict views at once, the marks on the joints, the sound. The server reads the
// catalog in place (motion_studio/video_recipes.py); the source picture is shot from the character («Кадр для
// видеорецепта»), so what the generator starts with is the very figure that will move.
const FRAME = 'motion-video-frame', DONE = ['preview', 'applied'], LONGEST = 10;
const wait = ms => new Promise(r => { setTimeout(r, ms); });

/** ctx: { env, el, press, toast, rigRef(who), repaint() } */
export function mountRecipes(ctx) {
  const { env, el, press, toast } = ctx;
  const R = { key: '', list: null, problem: '', shooting: false, prompt: '' };
  const paths = () => ({ catalog: '', atlas: '', ...(env.pack()?.videoRecipes || {}) });
  const keyOf = who => (who ? `${who.root}:${who.path}` : '');

  async function read(again = false) {
    const { catalog, atlas } = paths(), key = `${env.pid()}|${catalog}|${atlas}`;
    if (!catalog || (R.key === key && !again)) return;
    Object.assign(R, { key, list: null, problem: '' });
    try {
      const list = await env.studio('video_recipes', { project: env.pid(), catalog, atlas });
      if (R.key === key) R.list = list;
    } catch (e) { if (R.key === key) R.problem = e.message; }
    ctx.repaint();
  }

  /** What is asked for, with everything the owner did not choose taken from the catalog. */
  function chosen(r) {
    const cat = R.list, o = { ...cat.defaults, ...r.options };
    const action = cat.templates.find(t => t.id === (o.actionId || cat.defaults.action)) || cat.templates[0];
    const by = (list, id) => list.find(x => x.id === id) || list[0];
    return { o, action, layout: by(cat.layouts, o.layoutId || action.default_layout || cat.default_layout), guide: by(cat.guides, o.guide),
      style: action.styles.includes(o.style) ? o.style : action.default_style, mode: o.recipeMode || cat.defaults.recipe_mode, seconds: Number(o.duration ?? Math.min(LONGEST, action.default_duration_s || 4)) };
  }
  /** Why the shot picture does not suit any more, or ''. */
  function stale(r, who) {
    const { layout, guide } = chosen(r), f = r.frame;
    return !f ? 'Снимите исходный кадр с персонажа.' : f.who !== keyOf(who) ? 'Кадр снят с другого персонажа: снимите заново.'
      : f.layout !== layout.id ? 'Кадр снят в других ракурсах: снимите заново.' : f.guide !== (guide.capture_guide || 'off') ? 'У кадра другая разметка суставов: снимите заново.' : '';
  }
  const asked = async r => {
    const { seconds } = chosen(r), options = { ...r.options, duration: seconds };
    if (/[а-яё]/i.test(options.detail || '')) options.detail = (await env.studio('translate', { text: options.detail })).translated;
    return env.studio('video_recipe_prompt', { project: env.pid(), ...paths(), options });
  };

  async function shoot(r, who) {
    const { layout, guide } = chosen(r), pid = env.pid(), still = () => { if (pid !== env.pid()) throw new Error('пока снимался кадр, вы открыли другой проект'); };
    R.shooting = true; ctx.repaint();
    try {
      const marks = guide.capture_guide || 'off', character = await ctx.rigRef(who);
      still();
      const { id } = await env.jobs.start(FRAME, { character }, { views: layout.views.join(','), columns: layout.columns, width: layout.width, height: layout.height, guide: marks });
      let job = null;
      for (let i = 0; i < 400 && !job?.finished; i += 1) { await wait(1000); still(); job = await env.request(env.connected(`/jobs/${encodeURIComponent(id)}`)); }
      if (!DONE.includes(job?.status)) throw new Error(job?.error || 'кадр снимается слишком долго');
      const kept = await env.jobs.keep(id, 'frame', `recipe-frame-${id.slice(2, 14)}`);
      still();
      r.frame = { ref: `${kept.asset}@${kept.sha}`, file: kept.file, who: keyOf(who), layout: layout.id, guide: marks };
    } catch (e) { toast(`Кадр не снят: ${e.message}`, 'bad'); } finally { R.shooting = false; ctx.repaint(); }
  }

  /** The run's prompt, length and picture. */
  async function prepare(r, who) {
    if (!R.list) throw new Error(R.problem || 'каталог видеорецептов ещё не прочитан');
    const no = stale(r, who);
    if (no) throw new Error(no.charAt(0).toLowerCase() + no.slice(1).replace(/\.$/, ''));
    const made = await asked(r);
    if (made.settings.duration > LONGEST) throw new Error(`ролик бывает до ${LONGEST} с, а в рецепте ${made.settings.duration} с`);
    return { prompt: made.prompt, seconds: made.settings.duration, inputs: { image: r.frame.ref }, params: { own_framing: true } };
  }

  function box(r, who) {
    const p = paths(), setPath = (key, title, hint) => el('label', { class: 'bn-stack' }, title, el('input', { type: 'text', value: p[key], placeholder: hint, 'data-focus': `recipe-${key}`,
      on: { change: ev => { env.pack().videoRecipes = { ...p, [key]: ev.target.value.trim() }; env.savePack().catch(e => toast(e.message, 'bad')); read(); ctx.repaint(); } } }));
    const where = el('details', { class: 'bn-more', open: !p.catalog || R.problem ? true : null }, el('summary', {}, 'Каталог рецептов проекта'),
      setPath('catalog', 'Каталог', 'Путь в проекте, файл .json'), setPath('atlas', 'Атлас движений, если есть', 'Путь в проекте, файл .json'), p.catalog ? press('Перечитать', () => read(true)) : null);
    if (!p.catalog) return [where];
    read();
    if (R.problem) return [el('p', { class: 'bn-warn' }, `Каталог не прочитан: ${R.problem}`), where];
    if (!R.list) return [el('p', { class: 'bn-muted' }, 'Читаю каталог рецептов…')];
    const cat = R.list, { o, action, layout, guide, style, mode, seconds } = chosen(r);
    const set = change => { r.options = { ...r.options, ...change }; R.prompt = ''; ctx.repaint(); };
    const pick = (title, rows, value, key, more = () => ({})) => el('label', { class: 'bn-stack' }, title, el('select', { on: { change: ev => set({ [key]: ev.target.value, ...more(ev.target.value) }) } }, rows.map(x => el('option', { value: x.id, selected: x.id === value }, x.title_ru || x.name_ru || x.id))));
    const groups = cat.groups.length ? cat.groups : [{ id: null, title_ru: 'Движения' }], of = g => cat.templates.filter(t => g.id === null || t.group === g.id);
    const { atlas } = cat, families = atlas?.families?.length ? atlas.families : [{ id: null, name_ru: 'Рецепты' }], no = stale(r, who);
    return [
      el('label', { class: 'bn-stack' }, 'Движение из каталога', el('select', { on: { change: ev => { const t = cat.templates.find(x => x.id === ev.target.value); set({ actionId: t.id, style: t.default_style, duration: Math.min(LONGEST, t.default_duration_s || 4), layoutId: t.default_layout || cat.default_layout }); } } },
        groups.map(g => el('optgroup', { label: g.title_ru }, of(g).map(t => el('option', { value: t.id, selected: t.id === action.id }, t.title_ru || t.id)))))),
      !action.uses_recipe ? null : atlas?.status !== 'available' ? el('p', { class: 'bn-warn' }, atlas?.message || 'Это движение берёт рецепт из атласа: укажите его ниже.') : [
        el('label', { class: 'bn-stack' }, 'Рецепт из атласа', el('select', { on: { change: ev => set({ recipeId: ev.target.value }) } }, el('option', { value: '', selected: !o.recipeId }, 'Выберите'),
          families.map(f => el('optgroup', { label: f.name_ru }, atlas.entries.filter(e => f.id === null || e.family_id === f.id).map(e => el('option', { value: e.id, selected: e.id === o.recipeId }, e.name_ru || e.id)))))),
        pick('Какая часть рецепта', cat.recipe_modes, mode, 'recipeMode')],
      el('label', { class: 'bn-stack' }, 'Уточнение, если нужно', el('input', { type: 'text', value: o.detail || '', maxlength: 2000, 'data-focus': 'recipe-detail', on: { change: ev => set({ detail: ev.target.value.trim() }) } })),
      el('div', { class: 'bn-pair' }, pick('Ракурсы', cat.layouts, layout.id, 'layoutId'), pick('Подача', cat.styles.filter(s => action.styles.includes(s.id)), style, 'style'),
        pick('Разметка суставов', cat.guides, guide.id, 'guide'), pick('Начало', cat.start, o.start, 'start'),
        pick('Звук', cat.audio, o.audio, 'audio', v => (v === 'silent' ? { voice: 'off' } : {})), o.audio === 'silent' ? null : pick('Голос', cat.voice, o.voice, 'voice'),
        action.uses_idle || (action.uses_recipe && mode === 'held_loop') ? pick('Характер покоя', cat.idle, o.idle, 'idle') : null,
        el('label', { class: 'bn-stack' }, 'Секунд', el('input', { type: 'number', min: 1, max: LONGEST, step: 0.5, value: seconds, on: { change: ev => set({ duration: Math.min(LONGEST, Math.max(1, Number(ev.target.value) || 4)) }) } }))),
      [action.source_pose_ru, action.notes_ru].filter(Boolean).map(t => el('p', { class: 'bn-muted' }, t)),
      action.actors > 1 || action.interaction_object || action.fixture ? el('p', { class: 'bn-warn' }, 'Этому движению нужен второй персонаж или предмет, а кадр покажет только персонажа.') : null,
      r.frame ? el('img', { class: 'bn-frame-seen', src: env.fileUrl('companion', r.frame.file), alt: 'Исходный кадр рецепта' }) : null,
      no && r.frame ? el('p', { class: 'bn-warn' }, no) : null,
      el('div', { class: 'bn-acts' }, press(R.shooting ? 'Снимаю кадр…' : r.frame && !no ? 'Снять кадр заново' : 'Снять кадр с персонажа', () => shoot(r, who), { cls: no ? 'is-main' : '', disabled: R.shooting || !who, hint: who ? 'Персонаж в тех же ракурсах, что и ролик' : 'Сначала выберите движение: по нему найдётся персонаж' }),
        press('Показать описание для генератора', async () => { try { R.prompt = (await asked(r)).prompt; } catch (e) { toast(`Описание не собрано: ${e.message}`, 'bad'); } ctx.repaint(); })),
      R.prompt ? el('textarea', { rows: 8, readonly: true, value: R.prompt, 'aria-label': 'Описание для генератора' }) : null,
      where];
  }

  return { box, prepare, forget() { Object.assign(R, { key: '', list: null, problem: '', prompt: '' }); } };
}
