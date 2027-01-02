// A picture becomes layers of the drawing (V-209): a view from above or a drawn map gives water, woods, houses and roads, a heat map gives the heights.
// The colours are read at once; in a photograph the things are found by a model of this computer, when the person asks for it.
// What was found lies beside the picture itself: the line between them is pulled, and a colour taken for the wrong thing is given another name.
import { button, count, el, icon, number as said, setChildren, slider, toast } from '/static/kit/kit.mjs';
import { orders, takesDrop } from '/static/kit/work.mjs';
import { blank, fromFile, SIDE } from './heat.mjs';
import { drawer } from './heat-draw.mjs';
import { choice, number, tick } from './parts.mjs';

const FIND = 'picture-to-map', SHOWN = 1536, MOST = 2048, UNDER = 1024, KINDS = ['image/png', 'image/jpeg', 'image/webp'], clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const SLOTS = {
  layers: { title: 'Снимок сверху или рисунок', sign: 'map', note: 'Из него возьмутся вода, лес, дороги и дома', empty: 'Положи снимок или нарисованную карту' },
  heights: { title: 'Карта высот', sign: 'terrain', note: 'Каждый цвет — своя высота', empty: 'Положи цветную карту высот' },
};

/** ``take({layers, rise, scale, size, picture})`` gets what was found (``rise`` - how high the mountains are when there is no map of heights), ``back()`` shuts the page. */
export function reading({ app, heat, size, sizes, scale, take, back }) {
  const art = drawer(heat), slots = { layers: { name: 'layers', shift: .5, means: {} }, heights: { name: 'heights', shift: .5, low: scale[0], high: scale[1], kind: '', turned: false } };
  let on = 'layers', cut = .5, wanted = 0, fitted = 0;
  const canvas = el('canvas', { class: 'wp-heat-map' }), line = el('div', { class: 'wp-read-line', role: 'slider', tabindex: '0', 'aria-label': 'Граница между картинкой и найденным', 'aria-valuemin': 0, 'aria-valuemax': 100 }, el('i', {}, icon('swap', 16)));
  const stand = el('div', { class: 'wp-heat-stand wp-read-stand' }, canvas, line), room = el('div', { class: 'wp-heat-room' }, stand), left = el('aside', { class: 'k-panel wp-sk-left', 'aria-label': 'Картинки' }), right = el('aside', { class: 'k-panel wp-sk-right wp-read-right', 'aria-label': 'Что нашлось' }), head = el('header', { class: 'wp-head wp-sk-head' }), ends = el('div', { class: 'wp-read-ends' });
  const box = el('div', { class: 'wp-sk wp-read' }, left, el('section', { class: 'k-panel wp-sk-mid', 'aria-label': 'Сравнение' }, head, room, ends), right);

  // ---- a picture comes in ----
  async function put(slot, file) {
    if (!KINDS.includes(file.type)) { toast('Подойдёт картинка PNG, JPEG или WebP', true); return; }
    const url = URL.createObjectURL(file), image = new Image();
    try { image.src = url; await image.decode(); } catch { toast('Картинка не читается', true); URL.revokeObjectURL(url); return; }
    // the program looks at 512 dots: what is larger is made smaller here and goes faster
    const by = Math.min(1, MOST / Math.min(image.width, image.height), 2 * MOST / Math.max(image.width, image.height)), small = el('canvas', { width: Math.max(1, Math.round(image.width * by)), height: Math.max(1, Math.round(image.height * by)) });
    small.getContext('2d').drawImage(image, 0, 0, small.width, small.height); URL.revokeObjectURL(url);
    Object.assign(slot, { born: (slot.born || 0) + 1, file: file.name, image: small, data: slot.name === 'heights' || small.width * small.height < 1.5e6 ? small.toDataURL('image/png') : small.toDataURL('image/jpeg', .95), shift: .5, means: {}, found: '', got: null, wrong: '' });
    on = slot.name; look(slot);
  }
  async function look(slot) {
    clearTimeout(slot.later); const mark = slot.mark = (slot.mark || 0) + 1; slot.busy = true; slot.wrong = ''; app.show();
    try {
      const got = await app.act('sketch_read', { what: slot.name, picture: slot.data, shift: slot.shift, ...(slot.name === 'heights' ? { low: slot.low, high: slot.high, turned: slot.turned, ...(slot.kind ? { scale: slot.kind } : {}) } : slot.found ? { means: slot.means, picture: slot.found, marked: true } : { means: slot.means }) });
      if (mark !== slot.mark) return;
      slot.got = got; slot.seen = null;
    } catch (e) { if (mark !== slot.mark) return; slot.got = null; slot.wrong = e.message; }
    slot.busy = false; app.show(); draw();
  }
  const again = slot => { clearTimeout(slot.later); slot.busy = true; slot.later = setTimeout(() => look(slot), 250); };
  const layersOf = slot => { const d = { ...blank('', size), scale: slot.name === 'heights' ? [slot.low, slot.high] : [...scale] }, rows = Array.from({ length: SIDE }, () => Array(SIDE).fill(null)), none = Array(SIDE).fill('0'.repeat(SIDE)), [low, high] = d.scale, rise = !slots.heights.got && slot.got.high; return fromFile({ title: '', size, scale: d.scale, places: [], ...(slot.name === 'heights' ? { heights: slot.got.heights, water: none, woods: none, homes: none, roads: [] } : { ...slot.got.layers, heights: rise ? rise.map(r => r.map(v => (v === null ? null : low + v * (high - low)))) : rows }) }); };
  const squareOf = (slot, n) => { const { width: w, height: h } = slot.image, one = Math.min(w, h), out = el('canvas', { width: n, height: n }), g = out.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(slot.image, (w - one) * slot.shift, (h - one) * slot.shift, one, one, 0, 0, n, n); return out; };

  // ---- the things are found by a model ----
  const finds = el('div', { class: 'wp-read-find' }); let can = null;
  const order = orders(app.project, {
    box: finds, mode: () => 'find', mark: () => slots.layers.born,
    of: () => ({ words: 'Найти предметы', sign: 'spark', quiet: !slots.layers.got?.photo, problem: can?.problem || '', refusal: can ? '' : 'Смотрю, готова ли нейросеть…', remark: slots.layers.got?.photo ? 'Похоже на снимок: дома, дороги и речку по цветам видно плохо. Нейросеть на этом компьютере найдёт их по виду, меньше чем за минуту.' : 'Если по цветам вышло неверно: нейросеть на этом компьютере найдёт предметы по виду, меньше чем за минуту.',
      order: async () => { const file = await new Promise(done => squareOf(slots.layers, SHOWN).toBlob(done, 'image/jpeg', .95)); return { operation: FIND, inputs: { image: await app.project.ref({ file: new File([file], `${(slots.layers.file || 'карта').replace(/\.[^.]+$/, '')}.jpg`, { type: 'image/jpeg' }) }) }, params: {} }; } }),
    async done(_, job, mark) {
      const slot = slots.layers; if (!slot.image) return;
      if (mark !== slot.born) throw new Error('Пока нейросеть искала, картинку поменяли. Нажми ещё раз: найдёт на этой.');
      const made = await (await fetch(app.project.made(job, 'picture', '').url)).blob();
      slot.found = await new Promise((done, failed) => { const r = new FileReader(); r.onload = () => done(r.result); r.onerror = () => failed(new Error('Не прочитать, что нашла нейросеть')); r.readAsDataURL(made); });
      slot.means = {}; await look(slot);
    },
    moved: () => app.show(),
  });
  app.project.workbench().then(b => { can = (b.operations || []).find(o => o.id === FIND) || { problem: 'Поиска предметов в этой BuildBible нет' }; }, e => { can = { problem: e.message }; }).then(() => app.show());

  // ---- the picture and what was found in it, side by side ----
  const ratio = () => Math.min(2, devicePixelRatio || 1);
  function fit() { const at = Math.floor(Math.min(room.clientWidth, innerWidth < 720 ? 1e6 : room.clientHeight)); if (at < 80 || at === fitted) return; fitted = at; stand.style.width = stand.style.height = `${at}px`; canvas.width = canvas.height = Math.round(at * ratio()); for (const s of Object.values(slots)) s.seen = null; draw(); }
  new ResizeObserver(() => fit()).observe(room);
  function draw() { if (!wanted) wanted = requestAnimationFrame(() => { wanted = 0; render(); }); }
  function render() {
    const slot = slots[on], g = canvas.getContext('2d'), n = canvas.width; g.clearRect(0, 0, n, n); stand.hidden = !slot.image;
    if (!slot.image || !fitted) return;
    g.drawImage(squareOf(slot, n), 0, 0);
    line.hidden = !slot.got;
    if (!slot.got) return;
    if (!slot.seen) { slot.seen = el('canvas', { width: n, height: n }); art.stale(); art.paint(slot.seen, layersOf(slot), { ratio: ratio(), land: on === 'layers' }); }
    const x = Math.round(cut * n); g.drawImage(slot.seen, x, 0, n - x, n, x, 0, n - x, n);
    line.style.left = `${cut * 100}%`; line.setAttribute('aria-valuenow', Math.round(cut * 100)); line.setAttribute('aria-valuetext', `слева картинка, справа найденное: ${Math.round(cut * 100)} %`);
  }
  const pull = ev => { const b = stand.getBoundingClientRect(); cut = clamp((ev.clientX - b.left) / b.width, 0, 1); render(); };
  stand.addEventListener('pointerdown', ev => { if (ev.button || !slots[on].got) return; ev.preventDefault(); stand.setPointerCapture(ev.pointerId); stand.dataset.held = '1'; line.focus({ preventScroll: true }); pull(ev); });
  stand.addEventListener('pointermove', ev => { if (stand.dataset.held) pull(ev); });
  for (const end of ['pointerup', 'pointercancel']) stand.addEventListener(end, () => { delete stand.dataset.held; });
  line.addEventListener('keydown', ev => { const by = { ArrowLeft: -.05, ArrowRight: .05, Home: -1, End: 1 }[ev.key]; if (by) { ev.preventDefault(); cut = clamp(cut + by, 0, 1); render(); } });

  // ---- the parts of the page ----
  function slotBox(slot) {
    const about = SLOTS[slot.name], file = el.file({ accept: KINDS.join(','), hidden: true, 'aria-label': about.title, on: { change: () => { const [f] = file.files; file.value = ''; if (f) put(slot, f); } } }), small = slot.image && el('canvas', { class: 'wp-read-small', width: 96, height: 96, 'aria-hidden': 'true' });
    if (small) small.getContext('2d').drawImage(squareOf(slot, 96), 0, 0);
    const node = el('div', { class: `wp-read-slot${on === slot.name ? ' is-on' : ''}` }, el('h2', {}, about.title), slot.image
      ? el('div', { class: 'wp-read-has' }, el.action({ class: 'wp-read-pick', 'aria-pressed': String(on === slot.name), title: slot.file, on: () => { on = slot.name; app.show(); draw(); } }, small, el('span', {}, slot.file)), button('', { class: 'is-small is-sign', 'aria-label': `Другая картинка: ${about.title.toLowerCase()}`, title: 'Выбрать другую картинку', on: () => file.click() }, 'bring'), button('', { class: 'is-small is-sign is-bare', 'aria-label': `Убрать: ${about.title.toLowerCase()}`, title: 'Убрать', on: () => { clearTimeout(slot.later); slot.mark += 1; slot.born += 1; Object.assign(slot, { image: null, got: null, data: '', found: '', file: '', busy: false, wrong: '' }); app.show(); draw(); } }, 'close'))
      : el.action({ class: 'wp-read-drop', on: () => file.click() }, icon(about.sign, 30), el('b', {}, about.empty), el('small', {}, about.note)), file);
    takesDrop(node, f => f.type.startsWith('image/'), f => put(slot, f));
    return node;
  }
  function paintLeft() {
    const { heights } = slots, off = slot => { const r = slot.image.width / slot.image.height; return r > 1.02 || r < .98 ? slider('Какой квадрат взять', { min: 0, max: 100, step: 1, value: slot.shift * 100, say: v => (slot.image.width > slot.image.height ? (v < 34 ? 'левее' : v > 66 ? 'правее' : 'середина') : v < 34 ? 'выше' : v > 66 ? 'ниже' : 'середина'), change: v => { slot.shift = v / 100; slot.born += 1; slot.seen = null; slot.found = ''; slot.means = {}; draw(); again(slot); } }) : null; };
    setChildren(left, slotBox(slots.layers), slots.layers.image ? off(slots.layers) : null, slotBox(heights),
      heights.image ? [el('div', { class: 'wp-sk-ends' }, number('Самое низкое', heights.low, v => { heights.low = v; if (v < heights.high) look(heights); else app.show(); }, { step: 1, min: -50, max: 400, digits: 0, unit: 'м' }), number('Самое высокое', heights.high, v => { heights.high = v; if (v > heights.low) look(heights); else app.show(); }, { step: 1, min: -50, max: 400, digits: 0, unit: 'м' })),
        upside() ? el('p', { class: 'k-bad', role: 'alert' }, 'Самое высокое должно быть больше самого низкого.') : null,
        el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Какие на ней цвета'), choice('Какие на ней цвета', [['', heights.got && !heights.kind ? `Узнано: ${nameOf(heights.got)}` : 'Узнать по картинке'], ...(heights.got?.scales || [])], heights.kind, v => { heights.kind = v; look(heights); })),
        tick('Наоборот: низ и верх поменять местами', heights.turned, v => { heights.turned = v; look(heights); }), off(heights)] : null,
      el('h2', {}, 'Место'), el('div', { class: 'wp-sk-ends' }, number('Сторона карты', size, v => { size = Math.round(v); for (const s of Object.values(slots)) s.seen = null; app.show(); draw(); }, { step: 20, min: sizes[0], max: sizes[1], digits: 0, unit: 'м' })),
      el('p', { class: 'wp-about' }, 'Картинка ляжет на всю карту. Север — вверху.'));
  }
  const upside = () => Boolean(slots.heights.image) && slots.heights.low >= slots.heights.high;
  const nameOf = got => (got.scales.find(([id]) => id === got.scale)?.[1] || '').split(':')[0].toLowerCase();
  function paintRight() {
    const slot = slots[on], rows = [el('h2', {}, on === 'layers' ? 'Что на картинке' : 'Высоты')];
    if (slot.wrong) rows.push(el('p', { class: 'k-bad', role: 'alert' }, slot.wrong));
    else if (slot.busy && !slot.got) rows.push(el('p', { class: 'wp-note' }, 'Читаю картинку…'));
    else if (!slot.got) rows.push(el('p', { class: 'wp-about' }, 'Положи слева картинку. Можно обе: снимок даст предметы, карта высот — рельеф. Можно одну.'));
    else if (on === 'layers') {
      const { colours, meanings, layers } = slot.got;
      rows.push(el('p', { class: 'wp-about' }, slot.found ? 'Предметы нашла нейросеть. Лишнее можно убрать: поменяй, что оно значит.' : 'Картинка разобрана по цветам. Если цвет понят неверно, поменяй, что он значит.'),
        el('ul', { class: 'wp-read-colours' }, colours.map(c => el('li', {}, el('i', { style: `background:${c.colour}` }), choice(slot.found ? `Чем считать: ${(meanings.find(([id]) => id === c.means) || [])[1]}` : `Что значит цвет ${c.colour}`, meanings, c.means, v => { slot.means = { ...Object.fromEntries(colours.map(q => [q.id, q.means])), [c.id]: v }; look(slot); }), el('small', {}, `${said(c.share * 100, c.share < .01 ? 1 : 0)} %`)))),
        el('p', { class: 'wp-note' }, layers.roads.length ? `Дорог найдено: ${said(layers.roads.length, 0)}.` : 'Дорог не найдено: их можно будет провести кистью.'),
        slot.found ? button('Вернуть разбор по цветам', { class: 'is-small', on: () => { slot.found = ''; slot.means = {}; look(slot); } }, 'undo') : finds);
      order.paint();
    } else {
      const { known } = slot.got;
      rows.push(el('div', { class: 'wp-read-scale', style: `background:${heat.line('to right')}` }), el('div', { class: 'wp-read-metres' }, el('span', {}, `${said(slot.low, 0)} м`), el('span', {}, `${said(slot.high, 0)} м`)),
        el('p', { class: 'wp-about' }, known > .97 ? 'Высота понята везде.' : known > .5 ? `Высота понята на ${said(known * 100, 0)} % карты. Остальное заштриховано: его можно докрасить кистью, или рельеф продолжит программа.` : `Высота понята только на ${said(known * 100, 0)} % карты. Выбери слева другую шкалу цветов: похоже, на картинке не она.`));
    }
    setChildren(right, rows);
  }
  function page(host) {
    const ready = Object.values(slots).filter(s => s.got && !s.busy), finding = order.isLive('find'), busy = finding || Object.values(slots).some(s => s.busy);
    const has = slots.layers.got ? `вода, лес, дороги${slots.heights.got ? ', дома и высоты' : ' и дома'}` : slots.heights.got ? 'высоты' : '';
    paintLeft(); paintRight();
    setChildren(head, el('div', {}, el('h2', {}, 'Карта из картинки'), el('p', { class: 'wp-note' }, slots[on].got ? 'Слева картинка, справа то, что в ней найдено. Потяни границу.' : 'Снимок сверху, нарисованная карта или цветная карта высот.')), button('К рисунку', { class: 'is-small', on: back }, 'undo'));
    setChildren(ends, el('span', { class: 'wp-note', role: 'status' }, finding ? 'Нейросеть ищет предметы…' : busy ? 'Читаю картинку…' : has ? `На рисунок перейдут ${has}. Прежнее в этих слоях заменится.` : ''), button('Перенести на рисунок', { class: 'is-yes', disabled: !ready.length || busy || upside(), on: give }, 'done'));
    if (host.firstChild !== box || host.childNodes.length > 1) { host.replaceChildren(box); fitted = 0; fit(); }
    room.classList.toggle('is-none', !slots[on].image); draw();
  }
  function give() {
    if (Object.values(slots).some(s => s.busy)) return;      // the square has just been moved
    const layers = {}, out = { layers, size };
    if (slots.layers.got) { const d = layersOf(slots.layers); for (const name of ['water', 'woods', 'homes', 'roads']) layers[name] = d[name]; if (slots.layers.got.high && !slots.heights.got) out.rise = d.heights; }
    if (slots.heights.got) { layers.heights = layersOf(slots.heights).heights; out.scale = [slots.heights.low, slots.heights.high]; }
    const under = slots.layers.got ? slots.layers : slots.heights, pic = squareOf(under, UNDER);
    out.picture = { image: pic, data: pic.toDataURL('image/jpeg', .88) };
    take(out);
  }
  return { page, put: (name, file) => put(slots[name], file), slots, get on() { return on; } };
}
