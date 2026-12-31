// A 3D model on a tool's page: the scene of the Studio (viewer3d.js) with its switches under it. A page has one such window and
// moves it where it is needed: every scene takes memory of the video card. While it is not on the screen it draws nothing.
import { button, el, icon, number, segmented, setChildren, toast } from './kit.mjs';
import { checkedResourceBytes } from './resource-input.mjs';

/** «4 998 треугольников, 0,6 × 1,0 × 0,4 м» */
export function factsOf({ triangles, size }) {
  const small = Math.max(...size) < 1, many = n => (n % 10 === 1 && n % 100 !== 11 ? 'треугольник' : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? 'треугольника' : 'треугольников');
  return `${number(triangles, 0)} ${many(triangles)}, ${size.map(v => number(small ? v * 100 : v, small ? 1 : 2)).join(' × ')} ${small ? 'см' : 'м'}`;
}

const expectedModels = new Map();
/** Register the exact response digest for a card-bound model before the view fetches it. */
export function expectModelSha(root, path, sha) {
  if (!['product', 'companion'].includes(root) || typeof path !== 'string' || !path || !/^[0-9a-f]{64}$/.test(sha || ''))
    throw new Error('Для проверки модели нужны точный путь и SHA-256');
  expectedModels.set(`${root}:${path}`, sha);
}
function expectedSha(url) {
  try {
    const parsed = new URL(url, globalThis.location?.href || 'http://localhost/');
    const direct = parsed.searchParams.get('sha256');
    if (direct && /^[0-9a-f]{64}$/.test(direct)) return direct;
    const root = parsed.searchParams.get('root'), path = parsed.searchParams.get('path');
    return expectedModels.get(`${root}:${path}`) || '';
  } catch { return ''; }
}
async function loadModel(url, ext, resource, lib) {
  const sha = expectedSha(url);
  if (!sha) return lib.loadModel(url, ext, resource);
  const { buffer, type } = await checkedResourceBytes({ url, sha });
  const local = URL.createObjectURL(new Blob([buffer], { type: type || 'model/gltf-binary' }));
  try { return await lib.loadModel(local, ext, resource); }
  finally { URL.revokeObjectURL(local); }
}

/** Triangles of everything that is drawn; a mesh drawn many times is counted many times. */
export function trianglesOf(root) {
  let n = 0;
  root.traverse(o => { if (o.isMesh && o.geometry) n += (o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position?.count || 0) / 3 * (o.isInstancedMesh ? o.count : 1); });
  return Math.round(n);
}

/** ``empty`` — words of the window without a model. ``show({url, ext, resource})`` answers with {triangles, size, clips} or null when
 *  another model was asked for meanwhile; ``tools`` is the line of switches under the window, ``extra`` — a place for the page's own switches. ``look(side)`` turns the camera to «front»,
 *  «side», «back», «top» or «head», ``shots(sides)`` gives small pictures from there, ``turned`` is told when the person takes the camera.
 *  ``maps`` — its materials taken apart (model-maps.js), there once the promise ``dressed`` of the answer has come; ``channel(id)`` shows one
 *  map over the whole model, «clay» and «wire» — its form without them, '' — the materials again; ``shown`` tells which it is now, and
 *  ``channelled(id)`` hears of it also when the person has pressed «Материалы». ``skeleton: false`` — the page draws the
 *  bones itself and needs no switch for them. ``clips``: the movements inside the file are played under
 *  the window; without it the model stands as it was made. A page that puts its own things on the model takes the
 *  ``scene`` — ``{stage, lib}``, null while there is no model in it — and lays its words over the picture in ``over``; ``ready`` — the
 *  promise of the last ``show``. */
export function modelView({ empty = 'Модели пока нет', turned = null, channelled = null, clips = false, skeleton = true } = {}) {
  const look = { shading: 'pbr', light: 'studio', bones: false };
  const canvas = el('div', { class: 'k-model-canvas' }), said = el('p', { class: 'k-model-said' }, empty), facts = el('span', { class: 'k-model-facts' }), extra = el('div', { class: 'k-model-extra' });
  const turn = button('Облёт', { class: 'is-small', 'data-act': 'turn', title: 'Камера медленно обходит модель', 'aria-pressed': 'false', on: () => spin(turn.getAttribute('aria-pressed') !== 'true') }, 'turn');
  const bones = button('Кости', { class: 'is-small', title: 'Показать скелет', 'aria-pressed': 'false', hidden: true, on: () => { look.bones = !look.bones; bones.setAttribute('aria-pressed', String(look.bones)); stage.skeleton = look.bones; } });
  const lights = el('select', { class: 'k-input', 'aria-label': 'Свет', on: { change: () => { look.light = lights.value; stage.setLight(look.light); } } });
  const shades = segmented('Вид модели', [['pbr', 'Материалы', null, 'Как задумано: материалы и текстуры'], ['clay', 'Глина', null, 'Одна серая глина: видна форма'], ['wire', 'Сетка', null, 'Только рёбра треугольников']], look.shading, id => channel(id === 'pbr' ? '' : id));
  const wide = button('', { class: 'is-small is-sign', title: 'Во весь экран, назад — Esc', 'aria-label': 'Модель во весь экран', on: () => (document.fullscreenElement === node ? document.exitFullscreen() : node.requestFullscreen()).catch(() => toast('Браузер не дал открыть окно во весь экран', true)) }, 'full');
  const tools = el('div', { class: 'k-model-tools', hidden: true }, shades,
    bones, turn, el('label', { class: 'k-model-light' }, 'Свет', lights), button('Сброс', { class: 'is-small', 'data-act': 'reset', title: 'Камера встаёт, как при открытии', on: () => { stage.resetView(); turned?.(); } }),
    button('', { class: 'is-small is-sign', title: 'Сохранить снимок того, что в окне', 'aria-label': 'Сохранить снимок', on: () => snap() }, 'capture'), document.fullscreenEnabled ? wide : null, facts);
  const moves = clips ? clipLine(() => stage) : null, over = el('div', { class: 'k-model-stage' }, canvas, said, extra), node = el('div', { class: 'k-model' }, over, moves?.node || null, tools);
  let stage = null, lib = null, run = 0, pair = 0, now = '', maps = null, coming = false, told = '', standing = null, failure = '';
  const shade = id => { look.shading = id; stage.shading = id; shades.set(id); };
  const shown = () => (look.shading === 'pbr' ? maps?.now || '' : look.shading);
  const channel = (id = '') => {
    if (!stage || shown() === id) return;
    const form = id === 'clay' || id === 'wire';
    maps?.show(form ? '' : id); shade(form ? id : 'pbr'); channelled?.(shown());
  };
  const undress = () => { maps?.dispose(); maps = null; };
  function snap() {
    stage.draw();
    canvas.querySelector('canvas').toBlob(blob => {
      if (!blob) return;
      const url = URL.createObjectURL(blob);
      el('a', { href: url, download: `${decodeURIComponent(now).split(/[/=&]/).filter(x => /\.\w{2,5}$/.test(x)).pop()?.replace(/\.\w+$/, '') || 'model'}.png` }).click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    });
  }
  const alone = () => { if (stage?.compare) { stage.setCompare(false); stage.frameModels(); facts.textContent = told; } };
  const spin = on => { turn.setAttribute('aria-pressed', String(on)); stage.setTurntable(on); };
  const say = words => { said.hidden = !words; setChildren(said, words); };

  async function open() {
    if (stage) return;
    lib = await import('../viewer3d.js');
    if (stage) return;
    stage = new lib.Stage3D(canvas);
    Object.assign(stage, { near: .72, shading: look.shading, onUserTurn: () => { if (stage.controls.autoRotate) spin(false); turned?.(); } });
    stage.setTurntable(false);
    setChildren(lights, lib.LIGHTS.map(l => el('option', { value: l.id, title: l.hint, selected: l.id === look.light }, l.title)));
    stage.setLight(look.light);
    if (moves) stage.onFrame = moves.frame;
    new ResizeObserver(() => { stage.paused = !canvas.clientHeight; }).observe(canvas);
  }

  return {
    node, extra, over, tools,
    get scene() { return stage && now && !coming ? { stage, lib } : null; },
    get ready() { return standing; },
    get error() { return failure; },
    /** The address of the model that is shown or on its way. */
    get url() { return now; },
    look(side) { if (stage) { spin(false); stage.lookFrom(side); } },
    shots: (sides, width, height) => stage?.shots(sides, width, height) || [],
    /** Large pictures of the model from these sides in an even light on an even ground, as files: ``[{side, blob}]``. */
    async portraits(sides, size = 1024) {
      if (!stage) return [];
      const light = look.light, now_ = maps?.now || '', shading = stage.shading;
      maps?.show(''); stage.shading = 'pbr'; stage.setLight('flat');
      const made = stage.shots(sides, size, size, 'image/png');
      stage.setLight(light); stage.shading = shading; maps?.show(now_);
      return made.map((src, i) => ({ side: sides[i], blob: new Blob([Uint8Array.from(atob(src.split(',')[1]), c => c.charCodeAt(0))], { type: 'image/png' }) }));
    },
    get maps() { return coming ? null : maps; }, get shown() { return shown(); }, channel,
    clear(words = empty) { run += 1; now = ''; coming = false; undress(); alone(); stage?.clear(0); tools.hidden = true; moves?.set(); say(words); },
    /** A second model beside the one that is shown, under the same camera; without a word the first one stands alone again. */
    async beside(other = null) {
      const mine = run, nth = pair += 1;
      if (!other) { alone(); return; }
      try {
        await standing;   // the first one is on its way: the second is put beside it
        if (mine !== run || nth !== pair) return;
        const got = await loadModel(other.url, other.ext || '.glb', other.resource || (() => 'data:,'), lib);
        if (mine !== run || nth !== pair) { lib.disposeHierarchy(got.root); return; }   // something else is looked at by now
        if (!stage.compare) stage.setCompare(true);
        stage.put(1, got);
        const box = stage.bounds(1);
        facts.textContent = `Слева ${told}. Справа ${factsOf({ triangles: trianglesOf(got.root), size: box.getSize(box.min.clone()).toArray() })}`;
      } catch (e) { if (mine === run && nth === pair) toast(`Вторая модель не открылась: ${e.message}`, true); }
    },
    show(model) { return (standing = put(model)); },
  };

  async function put({ url, ext = '.glb', resource = () => 'data:,' }) {
    const mine = run += 1;
    failure = '';
    pair += 1; now = url; coming = true; say('Открываю модель…'); alone();
    try {
      await open();
      const got = await loadModel(url, ext, resource, lib);
      if (mine !== run) { lib.disposeHierarchy(got.root); return null; }
      undress(); coming = false;
      const triangles = trianglesOf(got.root);
      stage.put(0, got); moves?.set();
      const box = stage.bounds(0), about = { triangles, size: box.getSize(box.min.clone()).toArray(), clips: got.clips.length };
      const rigged = stage.slots[0].skeleton?.bones.length > 0;
      bones.hidden = !rigged || !skeleton; stage.skeleton = rigged && look.bones;
      facts.textContent = told = factsOf(about);
      tools.hidden = false; say('');
      about.dressed = Promise.all([import('../model-maps.js'), got.ready]).then(([{ ModelMaps }]) => { if (mine !== run) return null; maps = new ModelMaps(got.root, ['.glb', '.gltf'].includes(ext)); channelled?.(shown()); return maps; });
      return about;
    } catch (e) {
      if (mine === run) { failure = e?.message || 'Модель не открылась'; now = ''; coming = false; undress(); stage?.clear(0); tools.hidden = true; moves?.set(); say(`Модель не открылась: ${e.message}`); }
      return null;
    }
  }
}

/** The movements inside a file: which one, «Играть», the line of its time. A movement that has been chosen goes on in the next model that has it. */
function clipLine(stageOf) {
  const REST = '', choice = el('select', { class: 'k-input', 'aria-label': 'Движение', on: { change: () => pick(choice.value) } }), said = el('span', { class: 'k-model-time' });
  const play = button('', { class: 'is-small is-sign', on: () => run(!stageOf().playing) }), time = el('input', { type: 'range', min: 0, step: .01, value: 0, 'aria-label': 'Время движения', on: { input: () => { run(false); stageOf().seek(Number(time.value)); frame(); } } });
  const node = el('div', { class: 'k-model-clips', hidden: true }, play, choice, el('span', { class: 'k-slider' }, time), said), sec = t => t.toLocaleString('ru-RU', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  let wanted = null;
  function run(on) {
    stageOf().playing = on;
    setChildren(play, icon(on ? 'pause' : 'play')); play.title = on ? 'Пауза' : 'Играть'; play.setAttribute('aria-label', play.title);
  }
  function pick(name, on = true) {
    const stage = stageOf();
    wanted = choice.value = name; stage.setClip(name || null); time.max = String(stage.duration() || 0);
    play.disabled = time.disabled = !name; run(on && Boolean(name)); frame();
  }
  function frame() {
    const stage = stageOf();
    if (node.hidden || !stage) return;
    const t = stage.time(), long = stage.duration(), words = stage.clip ? `${sec(t)} из ${sec(long)} с` : 'стоит';
    if (said.textContent !== words) said.textContent = words;
    if (document.activeElement !== time || stage.playing) time.value = String(t);
    time.style.setProperty('--b', `${long ? t / long * 100 : 0}%`);
  }
  return { node, frame,
    /** Another model stands in the window, or none. */
    set() {
      const names = stageOf()?.slots[0].clips.map(c => c.name) || [];
      node.hidden = !names.length;
      if (!names.length) return;
      setChildren(choice, el('option', { value: REST }, 'Без движения'), names.map(n => el('option', { value: n }, n)));
      const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
      pick(wanted === REST || names.includes(wanted) ? wanted : names[0], !still);
    } };
}
