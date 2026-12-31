// «Набор»: the clips of a character as the states of a game. It is played on the bench's own scene the way a game
// plays it (animator.mjs): the figure stands, goes, turns and rests, and the owner sees where a passage breaks. The
// record lives in the project (pack.mjs); the clips come from the movements that were judged on the other tabs.
import { icon } from './icons.mjs';
import { Animator } from './animator.mjs';
import { arrows, goesRound, goingOf, isPause, place, shortName, suited, turningOf } from './states.mjs';
import { bestOf, clipFrom, clipOf, keyOf, newState, stateId, takeSet, whose } from './pack.mjs';
import { bake, fileOf, lay, lengthOf } from './take.mjs';
import { withoutPictures } from './glb.mjs';
import { mountGamecheck } from './gamecheck.mjs';
import { mountTrace } from './pose-view.mjs';

const NS = 'http://www.w3.org/2000/svg', EXPORT = 'motion-export-pack', BOX = { w: 140, h: 32, gapX: 46, gapY: 8 };
const FORMATS = [['both', 'GLB с клипами и папка отдельных клипов'], ['merged_glb', 'Один GLB: персонаж и все клипы'], ['clip_folder_pack', 'Папка: персонаж и клипы отдельно']];
const num = (v, d = 1) => Number(v).toFixed(d).replace('.', ',');
const lower = s => s.charAt(0).toLowerCase() + s.slice(1);

/** ctx: { env, el, setChildren, press, section, toast, bench: B, three, stage(), moves, relay, open(what), leaveWatch(), readModel(url, ext, root, path), settings() — the physics of the character, play(on), here() — the set is on the screen, repaint() } */
export function mountGameset(ctx) {
  const { env, el, setChildren, press, section, toast, bench: B, three: T, moves, relay } = ctx;
  const G = { anim: null, laid: new Map(), read: new Map(), bad: new Map(), reading: '', run: 0, chosen: '', track: null, mix: null, name: '', building: '', timer: 0, keys: { go: false, fast: false }, lit: '', place: null, guest: false, coming: null, adding: false };

  // ---- the record ------------------------------------------------------------------------------------------------
  const first = () => env.presets()[0]?.slots || [{ id: 'idle', title: 'Покой' }];
  const pack = () => env.pack();
  const states = () => pack()?.slots || [];
  const all = () => moves.state.data?.movements || [];
  const groups = () => [...new Map(all().filter(m => m.track).map(m => [m.track, { track: m.track, title: m.group || m.track, names: m.names }])).values()];
  // the character by its name: its copy may have been renewed since the set was made
  const rigFile = () => env.files().assets.find(a => a.asset === String(pack()?.riggedCharRef || '').split('@')[0]);
  const track = () => (G.track ??= whose(pack(), groups(), pack()?.riggedCharRef || '', moves.current()?.track || ''));
  const own = () => all().filter(m => !track() || m.track === track());
  /** A set of a group has the group's character; one made before the groups — the character it was made for. */
  const someone = () => groups().find(g => g.track === track()) || { track: '', title: '', names: [] };
  const kin = () => { const g = someone(); return { track: g.track, group: g.title, names: g.names }; };
  function character() {
    const said = relay.wayOf(kin()).character, rig = !track() && !said && rigFile();
    return rig ? { root: 'companion', path: rig.file } : relay.characterOf(kin());
  }
  const playSet = () => ({ fade: 0.2, chain: true, pauses: true, ...(pack()?.play || {}) });

  function save(now = false) {
    clearTimeout(G.saving);
    const pid = env.pid(), go = () => { if (pid === env.pid()) env.savePack().catch(e => toast(`Набор не сохранён: ${e.message}`, 'bad')); };
    if (pack().setOf === undefined || pack().setOf !== track()) pack().setOf = track();
    if (now) go(); else G.saving = setTimeout(go, 400);
  }

  /** A group without a set begins with the states of the first list. The list comes with what the tools of this computer can do,
   *  and that is found out for a while: a set made before it would be kept with one state. */
  async function listed(to) {
    if (to === track() || pack().sets?.[to] || env.presets().length) return;
    const pid = env.pid();
    G.reading = 'Узнаю, из каких состояний собирается набор…'; ctx.repaint();
    await env.knowing();
    if (pid !== env.pid()) throw new Error('вы открыли другой проект');
    G.reading = '';
    if (!env.presets().length) throw new Error('список состояний не прочитан, нажмите «Перечитать файлы проекта»');
  }
  async function another(to) {
    try { await listed(to); } catch (e) { toast(`Набор не открыт: ${e.message}`, 'bad'); ctx.repaint(); return; }
    takeSet(pack(), track(), to, first());
    G.track = to; G.chosen = ''; G.mix = null; G.name = '';
    save();
    open();
  }

  // ---- the figure and its clips --------------------------------------------------------------------------------------
  const live = () => Boolean(G.anim && G.anim.perf === B.perf && ctx.here());

  /** The set comes on the screen: its character stands in the scene and every state gets its clip. */
  async function open() {
    if (!pack() || !ctx.here()) return;
    if (G.coming) away();
    check.sync();
    G.waits = !moves.state.data;
    if (G.waits) { G.reading = 'Читаю движения проекта…'; ctx.repaint(); return; }  // the list comes and opens it again
    G.reading = '';
    const who = character();
    // the project's own model comes with the end of the search; a copy found on the way may be the wrong one
    G.waits = env.files().searching && !relay.wayOf(kin()).character && (!who || who.root !== 'companion');
    if (!who || G.waits) { rest(); if (G.waits) G.reading = 'Ищу модель персонажа…'; ctx.repaint(); return; }
    if (B.file?.key !== `${who.root}:${who.path}` || !B.file.skinned) {
      rest();
      G.reading = 'Открываю персонажа…'; ctx.repaint();
      const ok = await ctx.open(who);
      G.reading = '';
      if (!ctx.here()) return;
      if (!ok || !B.file?.skinned) { ctx.repaint(); return; }
    } else if (B.watch) ctx.leaveWatch();
    if (G.anim?.perf !== B.perf) { loose(); G.anim = new Animator(T, B.perf); }
    ctx.begin();
    G.anim.setPhysics(ctx.settings());
    await dress();
    follow();
  }

  /** The scene goes back to the bench: the figure stands where it stood. */
  function rest() {
    away();
    G.run += 1; G.reading = ''; G.waits = false; G.mix = null; G.lit = ''; G.keys = { go: false, fast: false };
    if (G.anim?.perf === B.perf) G.anim.stop();
    ctx.stage()?.layFloor();
  }
  /** Another figure stands in the scene: what was read was read for the one before it. */
  function loose() { if (!G.coming) away(); strip(); }
  function strip() { G.run += 1; G.reading = ''; G.anim = null; G.lit = ''; G.laid.clear(); G.read.clear(); G.bad.clear(); }

  async function read(c) {
    const key = keyOf(c);
    if (G.read.has(key)) return G.read.get(key);
    const file = `${c.root}:${c.path}` === B.file.key ? B.file : await fetchClips(c), clip = file.clips.find(x => x.name === c.clip) || file.clips[0];
    if (!clip) throw new Error('в файле нет движения');
    const it = { file: B.file, perf: B.perf };
    lay(T, it, file, clip, ctx.settings());
    it.alone = file.clips.length === 1;
    G.read.set(key, it);
    return it;
  }
  async function fetchClips(c) {
    const ext = c.path.slice(c.path.lastIndexOf('.')).toLowerCase(), url = env.fileUrl(c.root, c.path);
    if (ext !== '.glb') return ctx.readModel(url, ext, c.root, c.path);
    const res = await fetch(url);
    if (!res.ok) throw new Error(res.status === 404 ? 'файла больше нет' : `файл не прочитан (${res.status})`);
    const light = URL.createObjectURL(new Blob([withoutPictures(await res.arrayBuffer())]));
    try { return await ctx.readModel(light, ext, c.root, c.path); } finally { URL.revokeObjectURL(light); }
  }

  /** Every state learns its clip; those that know it already are left alone, so a change of one costs one reading. */
  async function dress() {
    const mine = ++G.run, { anim } = G, list = states(), given = list.filter(clipOf);
    anim.states = list;
    Object.assign(anim, playSet());
    [...anim.clips.keys()].filter(id => !given.some(s => s.id === id)).forEach(id => { anim.forget(id); G.laid.delete(id); });
    let n = 0;
    for (const s of given) {
      n += 1;
      const c = clipOf(s), key = `${keyOf(c)}|${goesRound(s)}`;
      if (G.laid.get(s.id) === key) continue;
      G.reading = `Читаю клипы: ${n} из ${given.length}`; ctx.repaint();
      await new Promise(r => { setTimeout(r); });
      try {
        const it = await read(c);
        if (mine !== G.run || G.anim !== anim || !live()) return;
        anim.learn(s, it); G.laid.set(s.id, key); G.bad.delete(s.id);
      } catch (e) {
        if (mine !== G.run) return;
        anim.forget(s.id); G.laid.delete(s.id); G.bad.set(s.id, e.message || String(e));
      }
      if (!G.guest && !anim.layers.length && anim.ready.size) { start(); ctx.play(true); }
    }
    G.reading = '';
    if (!anim.layers.length) start();
    if (!anim.ready.size) calm();
    ctx.repaint();
  }
  /** Nothing to play: the figure stands as it was made, and nothing is said under it. */
  function calm() { if (G.guest) return; B.perf.pose(0, { ...B.doc, layers: [], strips: [], pins: [] }, { base: null, strips: new Map() }); G.lit = ''; ctx.said(''); }
  function start() { if (G.guest) return; const { anim } = G, id = ['idle', G.chosen, ...anim.ready].find(x => anim.ready.has(x)); if (id) anim.go(id); }

  function ask(id) {
    if (!live()) return;
    G.mix = null; leave();
    if (!G.anim.ask(id)) { choose(id); return; }
    if (!B.playing) ctx.play(true);
    choose(id);
  }
  function choose(id) { G.chosen = id; ctx.repaint(); }

  /** The time goes on by `dt`; the pose is set to the present moment. Returns false when there is nothing to play. */
  function draw(dt) {
    if (!live() || !(G.place || G.anim.layers.length)) return false;
    if (G.place) {
      const { it } = G.place;
      if (dt > 0) { G.place.t = (G.place.t + dt) % G.place.seconds; check.tick(G.place.t); }
      Object.assign(B.perf, { springs: null, autos: null });
      B.perf.pose(G.place.t, it.doc, it.sources, false);
    } else {
      if (dt > 0) G.anim.step(dt);
      G.anim.pose();
    }
    const at = B.perf.bones[B.perf.rig.hips].getWorldPosition(T3());
    ctx.stage().layFloor(0, 0, [at.x, at.z]);
    light();
    return true;
  }

  /** The figure a check was made on stands in the scene, whatever character the set has. */
  async function stand(who) {
    G.guest = true;
    if (B.file?.key !== `${who.root}:${who.path}` || !B.file.skinned) {
      const mine = G.coming = {};
      G.place = null;
      if (G.anim?.perf === B.perf) G.anim.stop();
      const came = await ctx.open(who);
      if (G.coming !== mine) return false;  // called off, or another one is on its way
      G.coming = null;
      if (!came || !ctx.here() || !B.file?.skinned) return false;
    } else if (B.watch) ctx.leaveWatch();
    if (G.anim?.perf !== B.perf) { strip(); G.anim = new Animator(T, B.perf); ctx.begin(); G.anim.setPhysics(ctx.settings()); }
    return live();
  }

  /** A place the check has found plays instead of the set: the same clip again and again, till the set is asked for. */
  function showPlace(file, name) {
    const clip = file.clips.find(c => c.name === name);
    if (!live() || !clip) return null;
    const it = { file: B.file, perf: B.perf };
    G.anim.stop(); G.mix = null; G.keys = { go: false, fast: false };
    lay(T, it, file, clip);
    G.place = { it, t: 0, seconds: lengthOf(it) }; G.lit = '';
    ctx.fresh();
    if (!B.playing) ctx.play(true);
    return G.place;
  }
  /** The place is over, or the figure on its way to it is not waited for; `leave` gives the scene back to the set. */
  function away() {
    if (!G.guest) return false;
    if (G.coming) { G.coming = null; ctx.halt(); }
    G.place = null; G.guest = false;
    check.left();
    return true;
  }
  function leave() {
    if (!away() || !ctx.here()) return;
    const who = character();
    if (!G.anim || (who && B.file?.key !== `${who.root}:${who.path}`)) { open(); return; }  // the character of the set comes back
    G.anim.stop(); start(); ctx.fresh();
    dress().then(follow);  // the place may have been asked for before every state had its clip
  }
  const goTo = t => { if (!G.place) return; if (B.playing) ctx.play(false); G.place.t = Math.min(G.place.seconds, Math.max(0, t)); check.tick(G.place.t); };
  const trace = mountTrace(ctx);
  const check = mountGamecheck({ env, el, press, section, toast, relay, character, track, pack, states: () => states().filter(clipOf).length, laying: () => Boolean(G.laying), readModel: ctx.readModel, repaint: () => { if (ctx.here()) ctx.repaint(); },
    save: async now => { if (now) { clearTimeout(G.saving); pack().setOf = track(); await env.savePack(); } else save(); },
    stand, said: ctx.said, clear: ctx.clear, show: showPlace, shown: () => G.place, leave, at: goTo });

  let v3 = null;
  const T3 = () => (v3 ||= new T.Vector3());

  // ---- what is changed ---------------------------------------------------------------------------------------------------
  function put(s, c) {
    if (c) {
      const asset = c.root === 'companion' && env.files().assets.find(a => a.file === c.path);
      s.accepted = { ...(asset ? { asset: asset.asset, sha: asset.sha, ref: `${asset.asset}@${asset.sha}`, file: c.path } : {}), root: c.root, path: c.path, clipName: c.clip, from: c.from, at: new Date().toISOString() };
    } else s.accepted = null;
    G.bad.delete(s.id);
  }
  const changed = async () => { save(); if (live()) await dress(); else await open(); };

  const offers = s => suited(s, own().map(m => ({ code: m.code, title: m.title, liked: bestOf(m)?.liked, m })).filter(x => bestOf(x.m)));
  /** Empty states and the movements that suit them by name; one movement goes to one state. */
  function pairs() {
    const taken = new Set(states().map(clipOf).filter(Boolean).map(c => c.from)), out = [];
    states().filter(s => !clipOf(s)).forEach(s => { const x = offers(s).find(o => !taken.has(o.movement.code)); if (x) { taken.add(x.movement.code); out.push([s, x.movement.m]); } });
    return out;
  }
  function fill() { pairs().forEach(([s, m]) => put(s, clipFrom(m))); changed(); }

  /** A clip taken in the scene goes straight into a state. */
  async function give(whom, id, path, title) {
    if (whom !== null) await listed(whom);
    if (whom !== null && whom !== track()) { takeSet(pack(), track(), whom, first()); G.track = whom; G.mix = null; }
    const s = states().find(x => x.id === id);
    if (!s) return;
    put(s, { root: 'companion', path, clip: title, from: '' });
    G.chosen = id;
    save(true);
  }

  function add(list) {
    const known = new Set(states().map(s => s.id)), fresh = list.map(newState).filter(s => s.id && !known.has(s.id) && known.add(s.id));
    if (!fresh.length) { toast('Такое состояние в наборе уже есть.'); return; }
    pack().slots.push(...fresh);
    G.name = '';
    G.chosen = fresh[0].id;
    changed();
  }
  /** A state named after a movement of the atlas: it waits in the set for its clip. */
  function addState(title) {
    if (!pack() || states().some(s => shortName(s).toLowerCase() === title.toLowerCase())) { toast(pack() ? 'Такое состояние в наборе уже есть.' : 'Набор ещё не прочитан.'); return false; }
    add([{ id: stateId(env.stem(title)), title }]);
    return true;
  }
  function drop(s) {
    const i = states().indexOf(s);
    pack().slots.splice(i, 1);
    if (G.chosen === s.id) G.chosen = states()[Math.min(i, states().length - 1)]?.id || '';
    if (G.mix && [G.mix.a, G.mix.b].includes(s.id)) G.mix = null;
    changed();
  }

  // ---- the left card: whose set and which states -------------------------------------------------------------------------------
  function left() {
    if (!env.pid()) return el('p', { class: 'bn-muted bn-pad' }, 'Выберите проект.');
    if (!pack()) return el('p', { class: 'bn-muted bn-pad' }, 'Читаю набор проекта…');
    const list = groups(), old = track() === '' || pack().sets?.[''], found = pairs(), rig = rigFile();
    const whoSet = list.length && (list.length > 1 || old) ? el('label', { class: 'bn-stack' }, 'Чей набор', el('select', { on: { change: ev => another(ev.target.value) } },
      list.map(g => el('option', { value: g.track, selected: g.track === track() }, g.title)), old ? el('option', { value: '', selected: track() === '' }, 'Прежний набор проекта') : null)) : null;
    return el('div', { class: 'bn-pack' },
      el('div', { class: 'bn-pad' }, whoSet, relay.characterSelect(kin(), !track() && rig ? { root: 'companion', path: rig.file } : null, () => { G.track = track(); open(); }),
        !character() ? el('p', { class: 'bn-warn' }, env.files().searching ? 'Ищу модели проекта…' : 'Набор играет на персонаже: выберите его модель.') : null,
        G.reading ? el('p', { class: 'bn-muted', 'aria-live': 'polite' }, G.reading) : null,
        found.length ? press(`Подобрать движения по именам: ${found.length}`, fill, { cls: 'is-main', hint: found.map(([s, m]) => `${shortName(s)}: ${moves.titleOf(m)}`).join('\n') }) : null),
      el('div', { class: 'bn-states' }, states().map(row)),
      el('div', { class: 'bn-pad' }, adder()));
  }

  function row(s) {
    const c = clipOf(s), m = c?.from && all().find(x => x.code === c.from), clip = G.anim?.clips.get(s.id), bad = G.bad.get(s.id), open_ = G.chosen === s.id;
    const says = bad ? bad : c ? [m ? moves.titleOf(m) : 'свой клип', clip ? `${num(clip.length)} с` : ''].filter(Boolean).join(', ') : 'движение не выбрано';
    return el('div', { class: `bn-state${open_ ? ' is-open' : ''}${!c ? ' is-empty' : ''}${bad ? ' is-bad' : ''}`, 'data-state': s.id },
      el('div', { class: 'bn-state-head' },
        el('button', { type: 'button', class: 'bn-state-play', disabled: !clip, 'aria-label': `Перейти в состояние «${shortName(s)}»`, title: 'Перейти в это состояние', on: { click: () => ask(s.id) } }, icon(goesRound(s) ? 'loop' : 'play', 15)),
        el('button', { type: 'button', class: 'bn-state-name', 'aria-expanded': String(open_), on: { click: () => choose(open_ ? '' : s.id) } }, el('span', {}, shortName(s)), el('small', {}, says))),
      open_ ? details(s, c, m) : null);
  }

  function details(s, c, m) {
    const best = m && clipFrom(m), newer = best && keyOf(best) !== keyOf(c), good = offers(s).map(o => o.movement.m), rest = own().filter(x => !good.includes(x) && bestOf(x));
    const past = [...(s.accepted && !m ? [{ clip: c, title: c.from ? c.from : 'Клип, который стоит сейчас' }] : []),
      ...s.candidates.map((x, i) => ({ clip: (x.oncharFile || x.motionFile) && { root: 'companion', path: x.oncharFile || x.motionFile, clip: s.id, from: '' }, title: `Прежний вариант ${i + 1}${x.createdAt ? ` от ${new Date(x.createdAt).toLocaleDateString('ru', { day: 'numeric', month: 'short' })}` : ''}` })).filter(x => x.clip && keyOf(x.clip) !== keyOf(c))];
    const option = x => { const b = bestOf(x); return el('option', { value: `m:${x.code}`, selected: x === m }, `${moves.titleOf(x)} (${x.code})${b.liked ? '' : ', не оценено'}`); };
    const take = v => { put(s, v.startsWith('m:') ? clipFrom(all().find(x => x.code === v.slice(2))) : v.startsWith('p:') ? past[Number(v.slice(2))].clip : null); changed(); };
    return el('div', { class: 'bn-state-body' },
      el('label', { class: 'bn-stack' }, 'Движение', el('select', { on: { change: ev => take(ev.target.value) } }, el('option', { value: '', selected: !c }, 'Не выбрано'),
        good.length ? el('optgroup', { label: 'Подходят по имени' }, good.map(option)) : null, rest.length ? el('optgroup', { label: good.length ? 'Остальные' : 'Движения персонажа' }, rest.map(option)) : null,
        past.length ? el('optgroup', { label: 'Из набора' }, past.map((x, i) => el('option', { value: `p:${i}`, selected: Boolean(c) && keyOf(x.clip) === keyOf(c) }, x.title))) : null)),
      !good.length && !rest.length && !past.length ? el('p', { class: 'bn-muted' }, 'Готовых движений у этого персонажа пока нет: они приходят из «Захвата» и «На персонаже».') : null,
      newer ? el('div', { class: 'bn-acts' }, el('span', { class: 'bn-warn' }, 'У движения есть новая попытка.'), press('Взять её', () => { put(s, best); changed(); })) : null,
      el('label', { class: 'bn-check-line' }, el('input', { type: 'checkbox', checked: goesRound(s), on: { change: ev => { s.loop = ev.target.checked; changed(); } } }), 'Повторяется по кругу'),
      el('div', { class: 'bn-acts' }, m ? press('К движению', () => moves.openAnd(m.code, bestOf(m)?.stage ?? null), { hint: 'Оценка, замечания и правка этого движения' }) : null, press('Убрать состояние', () => drop(s))));
  }

  function adder() {
    const known = new Set(states().map(s => s.id)), lists = env.presets().map(p => ({ ...p, fresh: (p.slots || []).filter(s => !known.has(stateId(s.id))) })).filter(p => p.fresh.length), ready = lists.flatMap(p => p.fresh);
    const send = () => { const name = G.name.trim(), own_ = ready.find(s => [s.title, s.id].some(x => x.toLowerCase() === name.toLowerCase())); if (!name) return; add([own_ || { id: stateId(env.stem(name)), title: name }]); };
    return el('details', { class: 'bn-more', open: G.adding || null, on: { toggle: ev => { G.adding = ev.target.open; } } }, el('summary', {}, 'Добавить состояние'),
      el('form', { class: 'bn-line', on: { submit: ev => { ev.preventDefault(); send(); } } }, el('input', { type: 'text', list: 'bn-state-names', value: G.name, placeholder: 'Например, «Крадётся»', 'aria-label': 'Название состояния', 'data-focus': 'state-name', on: { input: ev => { G.name = ev.target.value; } } }), el('button', { type: 'submit', class: 'bn-btn' }, 'Добавить')),
      el('datalist', { id: 'bn-state-names' }, ready.map(s => el('option', { value: s.title }))),
      lists.length ? el('div', { class: 'bn-acts' }, lists.map(p => press(`${p.title}: ${p.fresh.length}`, () => add(p.fresh), { hint: p.fresh.map(s => shortName(s)).join(', ') }))) : null);
  }

  // ---- the right card: how they pass, two at once, the way out ----------------------------------------------------------------------
  function right() {
    if (!pack()) return null;
    return [trace.panel(), passages(), mixing(), check.panel(), wayOut()];
  }

  function passages() {
    const p = playSet(), set = change => { pack().play = { ...p, ...change }; if (G.anim) Object.assign(G.anim, change); save(); }, ready = [...(G.anim?.ready || [])];
    const check = (key, title, hint) => el('label', { class: 'bn-check-line', title: hint }, el('input', { type: 'checkbox', checked: p[key], on: { change: ev => set({ [key]: ev.target.checked }) } }), title);
    const says = el('output', {}, `${num(p.fade, 2)} с`);
    return section('Переходы', el('label', { class: 'bn-weight' }, el('span', {}, 'Длительность'), el('input', { type: 'range', min: 0.05, max: 0.6, step: 0.05, value: p.fade, 'aria-label': 'Длительность перехода, секунд', on: { input: ev => { says.textContent = `${num(ev.target.value, 2)} с`; if (G.anim) G.anim.fade = Number(ev.target.value); }, change: ev => set({ fade: Number(ev.target.value) }) } }), says),
      ready.some(id => /_(start|stop)$/.test(id)) ? check('chain', 'Через начало и остановку', 'Перед шагом играется «начинает идти», после него — «останавливается»') : null,
      ready.some(isPause) ? check('pauses', 'Живые паузы в покое', 'Раз в несколько секунд персонаж сам потягивается или осматривается') : null);
  }

  function mixing() {
    const list = states().filter(s => G.anim?.ready.has(s.id));
    if (list.length < 2) return null;
    const step = list.find(s => s.id === 'walk') || list[0], fast = list.find(s => s !== step && ['run', 'jog', 'sprint'].includes(s.id)) || list.find(s => s !== step);
    const x = G.mix || { a: step.id, b: fast.id, w: 0.5 };
    const apply = change => { leave(); G.mix = { ...x, ...change }; G.anim.mix(G.mix.a, G.mix.b, G.mix.w); if (!B.playing) ctx.play(true); ctx.repaint(); };
    const pick = (key, title) => el('select', { 'aria-label': title, on: { change: ev => apply({ [key]: ev.target.value }) } }, list.map(s => el('option', { value: s.id, selected: s.id === x[key] }, shortName(s))));
    const name = id => shortName(states().find(s => s.id === id) || { id }), says = el('p', { class: 'bn-muted' }), tell = w => { says.textContent = G.mix ? `${name(x.a)} ${Math.round((1 - w) * 100)} %, ${lower(name(x.b))} ${Math.round(w * 100)} %` : 'Как два движения сливаются по скорости или по наклону: ползунок держит долю второго.'; };
    tell(x.w);
    return section('Смешать два состояния', el('div', { class: 'bn-pair' }, pick('a', 'Первое состояние'), pick('b', 'Второе состояние')),
      el('input', { type: 'range', min: 0, max: 1, step: 0.05, value: x.w, 'aria-label': 'Доля второго состояния', on: { input: ev => { const w = Number(ev.target.value); if (!G.mix) apply({ w }); else { G.mix.w = w; G.anim.mix(G.mix.a, G.mix.b, w); } tell(w); } } }), says,
      G.mix ? press('Закончить', () => { G.mix = null; ask(x.w > 0.5 ? x.b : x.a); }) : null);
  }

  function wayOut() {
    const given = states().filter(clipOf), who = character(), o = { format: 'both', ...(pack().exportOpts || {}) }, last = pack().lastExport, set = change => { pack().exportOpts = { ...o, ...change }; save(); };
    const link = (path, title) => (path ? el('a', { class: 'bn-btn', href: env.fileUrl('companion', path), download: path.split('/').pop() }, title) : null);
    return section('Отдать в игру', !who || !given.length ? el('p', { class: 'bn-muted' }, 'Когда у состояний будут клипы, они соберутся здесь в файл для движка.')
      : !/\.glb$/i.test(who.path) ? el('p', { class: 'bn-muted' }, `Набор собирается на персонаже в GLB, а здесь ${who.path.split('.').pop().toUpperCase()}. Клипы можно скачать по одному: «Правка», «Готовый клип».`) : [
        el('label', { class: 'bn-stack' }, 'Имя набора', el('input', { type: 'text', value: o.pack_name || '', placeholder: packName(), 'data-focus': 'pack-name', on: { change: ev => set({ pack_name: env.stem(ev.target.value.trim()) }) } })),
        el('label', { class: 'bn-stack' }, 'Что собрать', el('select', { on: { change: ev => set({ format: ev.target.value }) } }, FORMATS.map(([v, t]) => el('option', { value: v, selected: v === o.format }, t)))),
        press(G.building || `Собрать: ${given.length} ${plural(given.length)}`, build, { cls: 'is-main', disabled: Boolean(G.building) })],
      last ? el('div', { class: 'bn-made' }, el('p', { class: 'bn-muted' }, `Собран ${last.packName}${last.at ? `, ${new Date(last.at).toLocaleDateString('ru', { day: 'numeric', month: 'short' })}` : ''}`), el('div', { class: 'bn-acts' }, link(last.merged_glb, 'Скачать GLB'), link(last.pack_zip, 'Скачать папку'), link(last.manifest_json, 'Описание'))) : null);
  }
  const plural = n => (n % 10 === 1 && n % 100 !== 11 ? 'клип' : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? 'клипа' : 'клипов');
  const packName = () => pack().exportOpts?.pack_name || env.stem(`${someone().title || character()?.path.split('/').pop().replace(/\.[^.]+$/, '') || 'set'}-set`);

  /** A clip of another skeleton or one of many in its file is first written onto the character, the rest go as they are. */
  async function outFile(s, who, body, still) {
    const c = clipOf(s), key = `${keyOf(c)}|${who.root}:${who.path}@${B.file.stamp}`;
    if (s.accepted.out?.key === key && env.files().assets.some(a => `${a.asset}@${a.sha}` === s.accepted.out.ref)) return s.accepted.out.ref;
    const it = await read(c);
    still();
    let ref;
    if (it.alone && !it.sources.base.carried && /\.glb$/i.test(c.path) && c.root !== 'figures') ref = await env.importFile(c.root, c.path, 'clip');
    else {
      const kept = { springs: B.perf.springs, autos: B.perf.autos }, held = G.anim;
      held?.stop();
      let made;
      try { made = bake(it, s.id); } finally { Object.assign(B.perf, kept); start(); }
      ref = await env.uploadRef(new File([fileOf(made, body)], `${env.stem(s.id)}.glb`, { type: 'model/gltf-binary' }), `set-${s.id}`);
    }
    s.accepted.out = { key, ref };
    return ref;
  }

  async function build() {
    if (G.building || !live()) return;
    const pid = env.pid(), who = character(), given = states().filter(clipOf), name = packName(), say = t => { G.building = t; ctx.repaint(); };
    const same = () => { if (pid !== env.pid()) throw new Error('пока набор собирался, вы открыли другой проект'); }, still = () => {
      same();
      if (B.file?.key !== `${who.root}:${who.path}`) throw new Error('пока набор собирался, в сцене встал другой персонаж');
    };
    G.laying = true;  // the clips are written on the figure in the scene: till then it is the character of the set and no other
    try {
      say('Готовлю клипы…');
      if (G.guest) { away(); await open(); }
      still();
      const body = await (await fetch(env.fileUrl(who.root, who.path))).arrayBuffer(), clips = [];
      for (const s of given) { still(); say(`Готовлю клипы: ${clips.length + 1} из ${given.length}`); clips.push({ slot: s.id, title: s.title, asset: await outFile(s, who, body, still), loop: goesRound(s), ...(s.prompt ? { prompt: s.prompt } : {}) }); still(); }
      G.laying = false;
      const rig = await relay.rigRef(who);
      same();
      const spec = await env.saveJson('pack-spec', 'pack-spec.json', { schema: 'motion-studio-pack-spec/v1', pack_name: name, character: rig, preset: 'custom', play: playSet(), clips });
      const job = await env.jobs.start(EXPORT, { character: rig, pack_spec: `${spec.asset}@${spec.sha}` }, { provider: pack().exportOpts?.format || 'both', pack_name: name });
      pack().exportRun = { job: job.id, name };
      await env.savePack();
      say('Собираю набор…');
      follow();
    } catch (e) { G.laying = false; say(''); toast(`Набор не собран: ${e.message}`, 'bad'); }
  }

  /** The assembly goes on without the page: what is finished is taken when the set is opened again. */
  async function follow() {
    clearTimeout(G.timer);
    const pid = env.pid(), run = pack()?.exportRun;
    if (!run?.job) return;
    let job = null;
    try { job = (await env.jobs.list(120)).find(j => j.id === run.job); } catch (e) { /* the next look will tell */ }
    if (pid !== env.pid() || pack()?.exportRun !== run) return;
    if (job && !job.finished) { G.building = job.progress?.text || 'Собираю набор…'; ctx.repaint(); }
    if (!job?.finished) { if (job) G.timer = setTimeout(follow, 1500); return; }
    try {
      if (!['preview', 'applied'].includes(job.status)) throw new Error(job.error || 'сборка не закончилась');
      const made = { jobId: job.id, packName: run.name, format: job.params?.provider, at: new Date().toISOString() };
      for (const out of ['merged_glb', 'pack_zip', 'manifest_json']) if (job.outputs?.[out]) made[out] = (await env.jobs.keep(job.id, out, `${env.stem(run.name)}-${out.split('_')[0]}`)).file;
      if (pid !== env.pid()) return;
      pack().lastExport = made;
    } catch (e) { toast(`Набор не собран: ${e.message}`, 'bad'); }
    delete pack().exportRun;
    G.building = '';
    save(true); ctx.repaint();
  }

  // ---- the scheme of the states ---------------------------------------------------------------------------------------------------------
  const svg = (tag, attrs, ...kids) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) n.setAttribute(k, v); n.append(...kids.filter(k => k !== null)); return n; };
  function line(a, b) {
    if (b.id === 'pauses') return `M${a.x + a.w / 2} ${a.y + a.h}L${a.x + a.w / 2} ${b.y}`;
    if (a.x === b.x) { const down = b.y > a.y; return `M${a.x + a.w / 2} ${down ? a.y + a.h : a.y}L${b.x + b.w / 2} ${down ? b.y : b.y + b.h}`; }
    const right_ = b.x > a.x, x1 = right_ ? a.x + a.w : a.x, x2 = right_ ? b.x : b.x + b.w, y1 = a.y + a.h / 2, y2 = b.y + b.h / 2, k = Math.max(14, Math.abs(x2 - x1) * 0.45) * (right_ ? 1 : -1);
    return `M${x1} ${y1}C${x1 + k} ${y1} ${x2 - k} ${y2} ${x2} ${y2}`;
  }

  function scheme(host) {
    const list = states(), p = place(list, BOX), links = arrows(list), frames = new Map(p.frames.map(f => [f.id, f])), end = id => p.at.get(id).frame || id, seen = new Map();
    // what stands in a frame is reached by the arrow of the frame
    links.forEach(l => { const a = end(l.from), b = end(l.to), back = seen.get(`${b}>${a}`); if (back) back.both = true; else if (a !== b && !seen.has(`${a}>${b}`)) seen.set(`${a}>${b}`, { a, b, both: false }); });
    const lines = [...seen.values()].map(l => svg('path', { d: line(frames.get(l.a) || p.at.get(l.a), frames.get(l.b) || p.at.get(l.b)), class: 'bn-link', 'data-a': l.a, 'data-b': l.b, 'marker-end': 'url(#bn-tip)', 'marker-start': l.both ? 'url(#bn-tip-back)' : null }));
    const rooms = p.frames.map(f => svg('rect', { class: 'bn-frame-of', x: f.x, y: f.y, width: f.w, height: f.h, rx: 10 }));
    const tip = (id, flip) => svg('marker', { id, viewBox: '0 0 8 8', refX: flip ? 1.5 : 6.5, refY: 4, markerWidth: 6, markerHeight: 6, orient: 'auto' }, svg('path', { d: flip ? 'M8 0L1 4l7 4z' : 'M0 0l7 4-7 4z' }));
    G.nodes = new Map();
    const boxes = [...p.at.values()].map(b => {
      const s = b.state, key = links.find(l => l.to === s.id && l.key)?.key, name = shortName(s).replace(/\s*\d+\s*°$/, ''), bar = svg('rect', { class: 'bn-node-time', x: b.x + 1, y: b.y + b.h - 3, width: 0, height: 2 });
      const text = svg('text', { x: b.x + (key ? 9 : b.w / 2), y: b.y + b.h / 2 + 1, 'text-anchor': key ? 'start' : 'middle' }, name.length > (key ? 15 : 19) ? `${name.slice(0, key ? 14 : 18)}…` : name);
      const g = svg('g', { class: `bn-node${clipOf(s) ? '' : ' is-empty'}${G.bad.has(s.id) ? ' is-bad' : ''}`, role: 'button', tabindex: 0, 'aria-label': clipOf(s) ? `Перейти: ${name}` : `${name}: движение не выбрано` },
        svg('title', {}, clipOf(s) ? s.title : `${s.title}: движение не выбрано`), svg('rect', { x: b.x, y: b.y, width: b.w, height: b.h, rx: 7 }), bar, text, key ? svg('text', { class: 'bn-node-key', x: b.x + b.w - 8, y: b.y + b.h / 2 + 1, 'text-anchor': 'end' }, key.replace('Shift', '⇧')) : null);
      const press_ = () => (G.anim?.ready.has(s.id) ? ask(s.id) : (choose(s.id), ctx.showLeft()));
      g.addEventListener('click', press_);
      g.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.code === 'Space') { ev.preventDefault(); ev.stopPropagation(); press_(); } });
      G.nodes.set(s.id, { g, bar, w: b.w - 2 });
      return g;
    });
    const picture = svg('svg', { viewBox: `0 0 ${p.width} ${p.height}`, width: p.width, height: p.height, class: 'bn-scheme-picture' }, svg('defs', {}, tip('bn-tip'), tip('bn-tip-back', true)), ...lines, ...rooms, ...boxes);
    const at = host.scrollLeft;
    setChildren(host, picture);
    host.scrollLeft = at;
    G.links = lines; G.placed = p.at; G.lit = '';
    light(); requestAnimationFrame(() => bringUp(host));
  }

  /** A scheme wider than its place turns to the state that is played, or to the standing figure. */
  function bringUp(host = document.querySelector('.bn-scheme')) {
    const b = G.placed?.get(G.anim?.next || G.anim?.now) || G.placed?.get('idle'), free = host && host.clientWidth;
    if (!b || !free || host.scrollWidth <= free) return;
    const shift = Math.max(0, (free - host.scrollWidth) / 2), x = b.x + shift;
    if (x < host.scrollLeft + 10 || x + b.w > host.scrollLeft + free - 10) host.scrollTo({ left: x + b.w / 2 - free / 2, behavior: 'smooth' });
  }

  /** What is played now is lit on the scheme; the line under its name is its time. */
  function light() {
    if (!G.nodes || !G.anim) return;
    if (G.place) { if (G.lit !== 'place') { G.lit = 'place'; G.nodes.forEach(({ g, bar }) => { g.classList.remove('is-now', 'is-next'); bar.setAttribute('width', 0); }); G.links.forEach(n => n.classList.remove('is-now')); document.querySelectorAll('.bn-state').forEach(n => n.classList.remove('is-now')); ctx.said(check.says()); } return; }
    const { anim } = G, held = anim.held ? anim.layers.map(l => l.id) : [], key = `${anim.now}|${anim.next}|${held}`;
    if (key !== G.lit) {
      G.lit = key;
      bringUp();
      G.nodes.forEach(({ g }, id) => { g.classList.toggle('is-now', id === anim.now || held.includes(id)); g.classList.toggle('is-next', id === anim.next); });
      const ends = [anim.now, anim.next].map(id => G.placed.get(id)?.frame || id);
      G.links.forEach(n => n.classList.toggle('is-now', ends[0] !== ends[1] && ends.includes(n.dataset.a) && ends.includes(n.dataset.b)));
      document.querySelectorAll('.bn-state').forEach(n => n.classList.toggle('is-now', n.dataset.state === anim.now || held.includes(n.dataset.state)));
      ctx.said(anim.says && anim.next ? anim.says : held.length ? 'Два состояния вместе' : shortName(states().find(s => s.id === anim.now) || {}));
    }
    G.nodes.forEach(({ bar, w }, id) => { const l = anim.layers.findLast(x => x.id === id); bar.setAttribute('width', l ? (w * l.t / Math.max(1e-3, l.clip.length)).toFixed(1) : 0); });
  }

  // ---- keys of a player: W goes, Shift hurries, Q and E turn --------------------------------------------------------------------------------
  /** While a place of the check is open the keys are its own: a frame back and on, and out of it. */
  function keyOfPlace(ev) {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[ev.code];
    if (ev.code === 'Escape' && !B.pie?.isOpen) check.close(); else if (step && G.place) goTo((Math.round(G.place.t * 30) + step * (ev.shiftKey ? 10 : 1)) / 30); else return false;
    return true;
  }
  function key(ev, down) {
    if (G.guest) return down && keyOfPlace(ev);
    if (!live() || !(G.place || G.anim.layers.length)) return false;
    const { keys, anim } = G, go = ['KeyW', 'ArrowUp'].includes(ev.code), fast = ['ShiftLeft', 'ShiftRight'].includes(ev.code), side = { KeyQ: 'l', ArrowLeft: 'l', KeyE: 'r', ArrowRight: 'r' }[ev.code];
    if (!go && !fast && !side) return false;
    if (down && ev.repeat) return true;
    if (down) leave();
    if (side) { if (down) { const id = turningOf(states(), anim.ready, side); if (id) { G.mix = null; anim.ask(id); if (keys.go) anim.next = goingOf(anim.ready, keys.fast) || anim.next; if (!B.playing) ctx.play(true); } } return true; }
    if (go) keys.go = down; else keys.fast = down;
    if (fast && !keys.go) return true;
    const to = keys.go ? goingOf(anim.ready, keys.fast) : anim.ready.has('idle') ? 'idle' : '';
    if (to && (to !== anim.now || anim.next) && anim.next !== to) { G.mix = null; anim.ask(to); if (!B.playing) ctx.play(true); }
    return true;
  }

  return {
    open, rest, loose, draw, stand, left, right, scheme, bringUp, key, give, ask, choose, addState,
    get live() { return live(); }, get moving() { return Boolean(G.place || G.anim?.layers.length); }, get busy() { return G.reading; }, get state() { return G; },
    /** The states a clip of the scene may be given to: of the character's own set, or of the open one. */
    statesOf: whom => (!pack() ? [] : whom === null || whom === track() ? states() : pack().sets?.[whom]?.slots || first().map(newState)),
    says: () => { if (G.place) return '← и → — по кадру, Esc — закрыть место'; const r = G.anim?.ready || new Set(), t = turningOf(states(), r, 'l') || turningOf(states(), r, 'r'); return [goingOf(r, false) && 'W — идти', goingOf(r, true) && goingOf(r, true) !== goingOf(r, false) && 'Shift — быстрее', t && 'Q и E — повороты'].filter(Boolean).join(', '); },
    back() { if (G.place) { G.place.t = 0; check.tick(0); } else G.anim?.back(); },
    /** The record was read anew: another project, or an agent has changed the set. */
    took() { G.track = null; check.sync(); if (ctx.here()) open(); },
    /** The files of the project are read again, the animators of the game with them; and what the page hears of its jobs. */
    reread: () => check.sync(true), heard: check.heard,
    /** The list of movements has come: groups and their characters are known by now. */
    known() { if (G.waits && ctx.here() && moves.state.data && !(env.files().searching && !character())) open(); },
    /** «План действий» asks for a state by its name. */
    show(id) { if (!states().some(s => s.id === id)) return false; G.chosen = id; return true; },
    forget() { loose(); check.forget(); trace.reset(); G.reading = ''; G.waits = false; G.mix = null; clearTimeout(G.timer); clearTimeout(G.saving); G.track = null; G.chosen = ''; G.building = ''; G.laying = false; G.nodes = null; },
  };
}
