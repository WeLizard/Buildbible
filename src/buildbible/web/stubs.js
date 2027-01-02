// Stubs: tools and features BuildBible does not have yet (catalog/stubs.json, served at /api/stubs).
// A stub is drawn as a sketch sheet of the future screen: every zone in phantom (dashed) lines with a numbered
// callout, the numbered positions listed beside it, and a title block whose stage says «заглушка». Nothing on the
// sheet works: the zones are pictures, not controls. Under the sheet — how it will work, its input and output,
// what an agent will do, what exists today and the cards that will build it.
// When the catalog has pictures for it (/static/stubs/<file>), the sheet opens with them, each signed «макет» or
// «снимок работающего», and the sketch waits behind the switch «Схема».
// Data is shown as text only (el(), textContent); the layout of zones is checked by the server (onboarding/stubs.py).
// The page of future tools on the web (tools/site) draws the same sheets from its own folder: ``BBStubsAt`` says where it
// keeps the list and the pictures, ``outside`` leaves out what only makes sense inside of the Studio.
(function () {
  'use strict';

  const SVG = 'http://www.w3.org/2000/svg';
  const KIND = { tool: 'Инструмент', feature: 'Функция BuildBible' };
  let cache = null;   // the promise of /api/stubs

  const el = globalThis.BBControls.shell;
  const work = window.BBInWork;   // who already makes one of these
  const AT = { list: '/api/stubs', pictures: '/static/stubs/', ...globalThis.BBStubsAt };

  function load(again) {
    if (!cache || again) {
      cache = fetch(AT.list).then(async res => {
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Список заглушек не открылся');
        return body;
      });
      cache.catch(() => { cache = null; });
    }
    return cache;
  }

  const byId = (data, id) => (data.stubs || []).find(s => s.id === id) || null;
  const byTitle = (data, title) => (data.stubs || []).find(s => s.title === title) || null;

  // ---- glyphs: what each kind of zone will show, drawn as a faint sketch ---------------------------------

  function svg(tag, attrs) {
    const node = document.createElementNS(SVG, tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
    return node;
  }
  const line = (x1, y1, x2, y2, extra) => svg('line', { x1, y1, x2, y2, ...(extra || {}) });
  const rect = (x, y, width, height, extra) => svg('rect', { x, y, width, height, rx: 1.5, ...(extra || {}) });
  const circle = (cx, cy, r, extra) => svg('circle', { cx, cy, r, ...(extra || {}) });
  const path = (d, extra) => svg('path', { d, ...(extra || {}) });
  const words = (x, y, size, text, extra) => { const node = svg('text', { x, y, 'font-size': size, ...(extra || {}) }); node.textContent = text; return node; };
  // A figure in stride: head, body, arms and legs from the hip at ``x``; ``k`` — how far the stride is.
  const figure = (x, k, extra) => [circle(x + 2 * k, 14, 5, extra), path(`M${x + 1.5 * k} 19 L${x} 38 M${x + 1.4 * k} 23 L${x - 8 * k} 31 L${x - 3 * k} 38 M${x + 1.4 * k} 23 L${x + 9 * k} 29 L${x + 14 * k} 23`
    + ` M${x} 38 L${x + 9 * k} 47 L${x + 7 * k} 61 L${x + 12 * k} 61 M${x} 38 L${x - 5 * k} 50 L${x - 14 * k} 56`, extra)];
  const cube = (x, y, r) => path(`M${x - r} ${y - r / 2} L${x} ${y - r} L${x + r} ${y - r / 2} L${x + r} ${y + r / 2} L${x} ${y + r} L${x - r} ${y + r / 2} Z M${x - r} ${y - r / 2} L${x} ${y} L${x + r} ${y - r / 2} M${x} ${y} L${x} ${y + r}`);
  const rows = (n, y0, step, fn) => Array.from({ length: n }, (_, i) => fn(i, y0 + i * step));
  const wave = (x0, x1, mid, amp, k) => {
    let d = `M${x0} ${mid}`;
    for (let x = x0; x <= x1; x += 2) d += ` L${x} ${(mid + Math.sin(x * k) * amp * Math.abs(Math.sin(x * 0.07))).toFixed(1)}`;
    return d;
  };

  const GLYPHS = {
    list: () => rows(5, 12, 11, (i, y) => [rect(10, y - 2.5, 5, 5), line(22, y, 22 + 70 - (i % 3) * 16, y)]),
    table: () => [rect(8, 8, 104, 56), ...rows(4, 20, 11, (i, y) => line(8, y, 112, y)), line(44, 8, 44, 64), line(80, 8, 80, 64)],
    grid: () => rows(2, 10, 28, (r, y) => rows(4, 8, 27, (c, x) => [rect(x, y, 22, 22),
      ...((r + c) % 3 === 0 ? [line(x, y, x + 22, y + 22), line(x + 22, y, x, y + 22)] : [])])),
    image: () => [rect(10, 8, 100, 56), line(10, 8, 110, 64), line(110, 8, 10, 64)],
    viewport: () => [...rows(5, 40, 7, (i, y) => line(60 - (i + 2) * 12, y, 60 + (i + 2) * 12, y)),
      ...rows(7, 0, 1, i => line(60 + (i - 3) * 6, 40, 60 + (i - 3) * 20, 68)),
      path('M50 30 L60 24 L70 30 L70 42 L60 48 L50 42 Z M50 30 L60 36 L70 30 M60 36 L60 48'),
      line(12, 60, 26, 60, { class: 'sb-g-x' }), line(12, 60, 12, 46, { class: 'sb-g-y' })],
    wave: () => [line(6, 36, 114, 36, { class: 'sb-g-soft' }), path(wave(6, 114, 36, 24, 0.9)), line(70, 6, 70, 66, { class: 'sb-g-mark' })],
    curves: () => [line(8, 64, 112, 64, { class: 'sb-g-soft' }), path('M8 54 C30 10 50 60 70 30 S100 20 112 40'),
      path('M8 40 C26 44 44 20 64 50 S96 60 112 18'), path('M8 24 C40 28 60 46 86 40 S104 30 112 32')],
    timeline: () => [line(8, 12, 112, 12), ...rows(12, 8, 9, (i, x) => line(x, 12, x, i % 4 ? 15 : 18)),
      rect(10, 24, 40, 9), rect(54, 24, 50, 9), rect(20, 39, 64, 9), rect(8, 54, 22, 9), rect(36, 54, 30, 9), line(62, 8, 62, 66, { class: 'sb-g-mark' })],
    sliders: () => rows(3, 18, 18, (i, y) => [line(10, y, 110, y), circle(30 + i * 26, y, 5)]),
    toggles: () => rows(3, 16, 18, (i, y) => [rect(10, y - 6, 22, 12, { rx: 6 }), circle(i % 2 ? 26 : 16, y, 4), line(42, y, 100 - i * 12, y)]),
    form: () => rows(3, 10, 19, (i, y) => [line(10, y + 2, 38, y + 2, { class: 'sb-g-soft' }), rect(10, y + 6, 100, 9)]),
    prompt: () => [rect(8, 10, 104, 38), ...rows(2, 22, 10, (i, y) => line(16, y, 96 - i * 30, y)), line(68, 37, 68, 45, { class: 'sb-g-mark' }), rect(80, 54, 32, 12)],
    log: () => rows(6, 10, 10, (i, y) => [line(8, y, 22, y, { class: 'sb-g-soft' }), line(28, y, 28 + 80 - ((i * 37) % 50), y)]),
    code: () => [path('M14 10 L8 36 L14 62'), path('M106 10 L112 36 L106 62'),
      ...rows(6, 14, 9, (i, y) => line(20 + (i % 3) * 8, y, 20 + (i % 3) * 8 + 64 - (i * 13) % 30, y))],
    chart: () => [line(8, 64, 112, 64), ...rows(7, 14, 14, (i, x) => rect(x, 64 - (12 + ((i * 29) % 44)), 9, 12 + ((i * 29) % 44)))],
    graph: () => [rect(8, 12, 24, 14), rect(8, 46, 24, 14), rect(50, 29, 24, 14), rect(90, 12, 22, 14), rect(90, 46, 22, 14),
      path('M32 19 C42 19 40 36 50 36'), path('M32 53 C42 53 40 36 50 36'), path('M74 36 C84 36 80 19 90 19'), path('M74 36 C84 36 80 53 90 53')],
    tree: () => [line(20, 8, 20, 66), ...rows(4, 16, 14, (i, y) => [path(`M20 ${y} C30 ${y} 34 ${y + 6} 44 ${y + 6}`), line(44, y + 6, 44 + 50 - i * 8, y + 6), circle(20, y, 2.5)])],
    compare: () => [rect(8, 8, 104, 56), line(60, 8, 60, 64), circle(60, 36, 6), path('M57 36 L55 33 M57 36 L55 39 M63 36 L65 33 M63 36 L65 39'),
      ...rows(5, 16, 10, (i, y) => line(10, y, 30 + i * 6, y - 10, { class: 'sb-g-soft' }))],
    drop: () => [rect(10, 8, 100, 56, { class: 'sb-g-dash' }), line(60, 18, 60, 42), path('M50 34 L60 44 L70 34'), path('M40 50 L40 56 L80 56 L80 50')],
    cards: () => rows(3, 8, 36, (i, x) => [rect(x, 12, 30, 48), line(x, 26, x + 30, 26), line(x + 5, 34, x + 24, 34, { class: 'sb-g-soft' }), line(x + 5, 42, x + 18, 42, { class: 'sb-g-soft' })]),
    map: () => [...rows(5, 8, 14, (i, y) => line(8, y, 112, y, { class: 'sb-g-soft' })), ...rows(8, 8, 15, (i, x) => line(x, 8, x, 64, { class: 'sb-g-soft' })),
      path('M8 50 C40 50 50 20 112 24', { class: 'sb-g-road' }), circle(30, 22, 5), circle(86, 48, 5), circle(98, 50, 4), rect(52, 40, 14, 10)],
    // the tools BuildBible has (tool-cards.js)
    sculpt: () => [rect(8, 16, 40, 40), circle(38, 26, 3.5, { class: 'sb-g-soft' }), path('M8 48 L20 32 L30 44 L36 38 L48 50', { class: 'sb-g-soft' }),
      path('M54 36 L66 36 M62 32 L66 36 L62 40', { class: 'sb-g-mark' }), cube(93, 36, 21)],
    measure: () => [circle(62, 34, 21), path('M41 34 C41 42 83 42 83 34 M41 34 C41 26 83 26 83 34', { class: 'sb-g-soft' }), path('M62 13 C50 20 50 48 62 55 M62 13 C74 20 74 48 62 55', { class: 'sb-g-soft' }),
      path('M26 13 L26 55 M22 13 L30 13 M22 55 L30 55', { class: 'sb-g-mark' }), path('M41 65 L83 65 M41 62 L41 68 M83 62 L83 68', { class: 'sb-g-mark' })],
    walk: () => [line(6, 63, 114, 63, { class: 'sb-g-soft' }), figure(24, 0.5, { class: 'sb-g-soft' }), figure(56, 0.8, { class: 'sb-g-soft' }), figure(92, 1), path('M20 68 C44 72 72 72 96 68', { class: 'sb-g-mark' })],
    verdict: () => [rect(8, 8, 66, 44), path('M34 21 L50 30 L34 39 Z'), rect(8, 57, 30, 9), rect(44, 57, 30, 9), path('M16 61.5 L20 64.5 L28 59', { class: 'sb-g-mark' }),
      ...rows(4, 14, 13, (i, y) => line(84, y, 112 - (i % 2) * 10, y, { class: 'sb-g-soft' }))],
    dossier: () => [rect(8, 8, 104, 56), circle(32, 26, 8), path('M18 52 C18 40 46 40 46 52'), line(58, 20, 102, 20, { class: 'sb-g-mark' }), ...rows(4, 29, 8, (i, y) => line(58, y, 102 - (i % 2) * 14, y, { class: 'sb-g-soft' }))],
    tile: () => rows(3, 6, 20, (r, y) => rows(5, 10, 20, (c, x) => [rect(x, y, 20, 20, { rx: 0, class: 'sb-g-soft' }),
      path((r + c) % 2 ? `M${x} ${y + 10} C${x + 6} ${y + 4} ${x + 14} ${y + 16} ${x + 20} ${y + 10}` : `M${x + 10} ${y} C${x + 4} ${y + 6} ${x + 16} ${y + 14} ${x + 10} ${y + 20}`)])).concat([rect(50, 26, 20, 20, { rx: 0, class: 'sb-g-mark' })]),
    shelf: () => [line(6, 58, 114, 58), cube(26, 42, 15), path('M48 30 C48 24 72 24 72 30 L72 54 C72 60 48 60 48 54 Z M48 30 C48 36 72 36 72 30'), path('M97 22 L82 54 C82 60 112 60 112 54 Z M82 54 C82 48 112 48 112 54')],
    face: () => [path('M60 8 C42 8 38 22 39 36 C40 52 52 64 60 64 C68 64 80 52 81 36 C82 22 78 8 60 8 Z'), path('M46 30 C49 27 53 27 56 30 M64 30 C67 27 71 27 74 30 M60 32 L58 42 L62 42 M51 50 C56 54 64 54 69 50'),
      ...[[46, 30], [56, 30], [64, 30], [74, 30], [51, 50], [69, 50], [60, 53], [60, 42]].map(([x, y]) => circle(x, y, 1.6, { class: 'sb-g-mark' })), path('M8 14 L8 8 L18 8 M112 14 L112 8 L102 8 M8 58 L8 64 L18 64 M112 58 L112 64 L102 64', { class: 'sb-g-soft' })],
    frames: () => rows(4, 10, 26, (i, x) => [rect(x, 18, 22, 36), circle(x + 11, 44 - [0, 14, 18, 6][i], 4, i === 2 ? { class: 'sb-g-mark' } : {}), line(x, 48, x + 22, 48, { class: 'sb-g-soft' })]),
    burst: () => [path('M60 10 L65 27 L82 18 L72 33 L92 38 L72 43 L80 58 L64 48 L58 64 L53 47 L36 55 L46 41 L28 36 L47 31 L40 16 L54 26 Z'), circle(60, 37, 6, { class: 'sb-g-mark' }),
      ...[[16, 18], [104, 14], [100, 58], [18, 58], [108, 34], [12, 38]].map(([x, y], i) => circle(x, y, i % 2 ? 1.6 : 2.6, { class: 'sb-g-soft' })), path('M8 66 L112 66', { class: 'sb-g-soft' })],
    letters: () => [line(8, 54, 112, 54, { class: 'sb-g-soft' }), line(8, 18, 112, 18, { class: 'sb-g-soft' }), line(8, 30, 112, 30, { class: 'sb-g-mark' }), words(24, 54, 50, 'Аа'), words(88, 54, 24, 'Б')],
  };

  function glyph(kind) {
    const pic = svg('svg', { viewBox: '0 0 120 72', class: 'sb-glyph', 'aria-hidden': 'true', preserveAspectRatio: 'xMidYMid meet' });
    (GLYPHS[kind] || GLYPHS.image)().flat(4).forEach(n => pic.appendChild(n));
    return pic;
  }

  // ---- pictures: what it may look like --------------------------------------------------------------------

  const PICTURE = { mockup: 'Макет', screen: 'Снимок работающего' };
  const pictures = stub => stub.pictures || [];

  // A picture that does not open gives its place to ``instead``.
  function image(picture, small, instead) {
    const img = el('img', { src: `${AT.pictures}${small ? 'small/' : ''}${encodeURIComponent(picture.file)}`, alt: small ? '' : picture.caption,
      width: small ? 480 : 1600, height: small ? 270 : 900, loading: 'lazy', decoding: 'async' });
    img.addEventListener('error', () => img.replaceWith(instead()), { once: true });
    return img;
  }
  const lost = () => el('p', { class: 'sb-lost cx-muted' }, 'Картинка не открылась. Как устроен экран, видно на схеме.');
  // Small, for a list: the first picture, or the sketch of the largest zone when there is none.
  function thumb(stub) {
    const [first] = pictures(stub), sketch = () => glyph(largest(stub).kind);
    return el('span', { class: `sb-thumb${first ? '' : ' is-sketch'}` }, first ? image(first, true, sketch) : sketch());
  }
  function largest(stub) {
    const cells = stub.layout.join(' ').split(/\s+/);
    const area = z => cells.filter(c => c === z.id).length;
    return stub.zones.reduce((best, z) => (area(z) > area(best) ? z : best));
  }
  const signed = picture => [el('b', { class: `sb-kind is-${picture.kind}` }, PICTURE[picture.kind] || picture.kind),
    el('span', {}, picture.caption, picture.works ? el('span', { class: 'sb-works' }, `Уже работает: ${picture.works}`) : null)];

  // As large as the window allows; the arrows turn the pages when there are several.
  function look(stub, at) {
    const list = pictures(stub), figure = el('figure', {}), count = el('span', { role: 'status' });
    const show = n => {
      at = (n + list.length) % list.length;
      count.textContent = list.length > 1 ? `${stub.title}: ${at + 1} из ${list.length}` : stub.title;
      figure.replaceChildren(image(list[at], false, lost), el('figcaption', {}, signed(list[at])));
    };
    const turn = (step, title) => el.action({ class: 'secondary small', on: { click: () => show(at + step) } }, title);
    const dialog = el('dialog', { class: 'qs-look sb-look', 'aria-label': `Картинки: ${stub.title}` },
      el('div', { class: 'qs-look-head' }, count, el('span', { class: 'sb-look-acts' },
        list.length > 1 ? [turn(-1, 'Назад'), turn(1, 'Дальше')] : null,
        el.action({ class: 'secondary small', on: { click: () => dialog.close() } }, 'Закрыть'))), figure);
    dialog.addEventListener('keydown', ev => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
      if (step && list.length > 1) { ev.preventDefault(); show(at + step); }
    });
    dialog.addEventListener('click', ev => { if (ev.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => dialog.remove());
    show(at);
    document.body.appendChild(dialog);
    dialog.showModal();
  }

  // The picture on the sheet; a click opens it large. Several — a row of small ones under it.
  function gallery(stub) {
    const list = pictures(stub), figure = el('figure', { class: 'sb-pic' });
    let at = 0;
    const row = list.length > 1 ? el('div', { class: 'sb-pics', role: 'group', 'aria-label': 'Все картинки' }, list.map((p, n) => el.action({
      class: 'sb-pics-one', 'aria-label': `${PICTURE[p.kind]} ${n + 1}: ${p.caption}`, on: { click: () => show(n) } }, image(p, true, () => el('span', {}, String(n + 1)))))) : null;
    const show = n => {
      at = n;
      const gone = () => { opener.replaceWith(lost()); return ''; }; // nothing is left to open large
      const opener = el.action({ class: 'sb-pic-open', title: 'Открыть крупно', 'aria-label': `Открыть крупно: ${list[at].caption}`, on: { click: () => look(stub, at) } }, image(list[at], false, gone));
      figure.replaceChildren(opener, el('figcaption', {}, signed(list[at])));
      if (row) [...row.children].forEach((b, i) => b.setAttribute('aria-pressed', String(i === at)));
    };
    show(0);
    return el('div', { class: 'sb-gallery' }, figure, row);
  }

  // ---- the sheet ------------------------------------------------------------------------------------------

  const badge = outside => el('span', { class: 'sb-badge', title: 'Этого ещё нет: макет и описание будущей работы' }, outside === true ? 'Ещё нет' : 'Заглушка');

  // A link to another part: a stub opens its own sheet, anything else stays a word.
  function linkChips(data, titles, open) {
    if (!titles.length) return el('span', { class: 'cx-muted' }, '—');
    return titles.map(title => {
      const other = byTitle(data, title);
      return other && open
        ? el.action({ class: 'sb-chip', title: `Открыть заглушку «${title}»`, on: { click: () => open(other.id) } }, title)
        : el('span', { class: 'sb-chip sb-chip-word' }, title);
    });
  }

  function titleBlock(stub, outside) {
    const cell = (k, v, wide) => el('div', { class: `sb-tb-cell${wide ? ' wide' : ''}` }, el('span', { class: 'sb-tb-k' }, k), el('span', { class: 'sb-tb-v' }, v));
    return el('div', { class: 'sb-tb', role: 'group', 'aria-label': 'Штамп' },
      cell('Наименование', stub.title, true),
      cell('Вид', KIND[stub.kind] || stub.kind), cell('Раздел', stub.group),
      outside ? null : cell('Карточки', stub.cards.join(', ')), el('div', { class: 'sb-tb-cell stage' }, el('span', { class: 'sb-tb-k' }, 'Стадия'), badge(outside)));
  }

  function sheet(stub, options = {}) {
    const data = options.data || { stubs: [] }, outside = options.outside === true;
    const width = stub.layout[0].split(/\s+/).length;
    const legendRows = [];
    const zones = stub.zones.map((z, i) => {
      const n = String(i + 1);
      const zone = el('div', { class: 'sb-zone', 'data-kind': z.kind, 'data-n': n },
        el('span', { class: 'sb-callout', 'aria-hidden': 'true' }, n),
        el('span', { class: 'sb-zone-label' }, z.label),
        glyph(z.kind));
      zone.style.gridArea = z.id;
      const item = el('li', { 'data-n': n }, el('span', { class: 'sb-pos', 'aria-hidden': 'true' }, n),
        el('span', { class: 'sb-pos-text' }, el('b', {}, z.label), el('span', {}, z.note)));
      const lit = on => { zone.classList.toggle('lit', on); item.classList.toggle('lit', on); };
      [zone, item].forEach(node => { node.addEventListener('mouseenter', () => lit(true)); node.addEventListener('mouseleave', () => lit(false)); });
      legendRows.push(item);
      return zone;
    });
    const grid = el('div', { class: 'sb-grid', role: 'img', 'aria-label': `Макет экрана «${stub.title}»: ${stub.zones.map(z => z.label).join(', ')}` }, zones);
    grid.style.gridTemplateAreas = stub.layout.map(r => `"${r.trim().split(/\s+/).join(' ')}"`).join(' ');
    grid.style.gridTemplateColumns = `repeat(${width}, minmax(0, 1fr))`;

    // With pictures the sheet opens on them; the sketch with its numbers is one press away.
    const draw = el('div', { class: 'sb-draw' }), drawn = pictures(stub).length ? gallery(stub) : null;
    const sheetBox = el('div', { class: 'sb-sheet' }, draw, el('div', { class: 'sb-legend' }, el('h4', {}, 'Позиции'), el('ol', {}, legendRows)));
    const hint = el('p', { class: 'sb-hint cx-muted' });
    const switcher = drawn && el('div', { class: 'wz-seg sb-views', role: 'group', 'aria-label': 'Что показать' },
      [['picture', 'Картинка'], ['sketch', 'Схема']].map(([view, title]) => el.action({ 'data-view': view, on: { click: () => turn(view) } }, title)));
    draw.append(...[switcher, drawn || grid, titleBlock(stub, outside)].filter(Boolean));
    const turn = view => { // the pressed button stays where it is, the focus with it
      sheetBox.dataset.view = view;
      const [on, off] = view === 'picture' ? [drawn, grid] : [grid, drawn];
      if (off && off.parentNode) off.replaceWith(on);
      if (switcher) [...switcher.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === view)));
      hint.textContent = (view === 'picture' ? 'Кнопки на картинке не нажимаются: она показывает, каким задуман экран.' : 'Это макет: кнопок на нём нет.')
        + (outside ? '' : ' Работать он начнёт, когда будет построен по карточкам ниже.');
    };
    turn(drawn ? 'picture' : 'sketch');

    const list = (title, items) => el('div', { class: 'sb-col' }, el('h4', {}, title), el('ul', {}, items.map(t => el('li', {}, t))));
    // A tab of a project shows its sheet too, but there the person is busy with the project: GitHub is not asked from it.
    if (!outside && !options.embedded) work.begin(data);
    return el('article', { class: `sb${options.embedded ? ' sb-embedded' : ''}`, 'data-stub': stub.id },
      options.embedded ? el('header', { class: 'sb-head' }, el('h3', {}, stub.title), badge(outside)) : null,
      el('p', { class: 'sb-about' }, stub.about),
      outside || options.embedded ? null : work.place('talk', stub.id),
      sheetBox,
      hint,
      el('div', { class: 'sb-body' },
        el('div', { class: 'sb-steps' }, el('h4', {}, 'Как будет работать'), el('ol', {}, stub.steps.map(t => el('li', {}, t)))),
        el('div', { class: 'sb-cols' }, list('Вход', stub.inputs), list('Выход', stub.outputs), list('Агенту', stub.agent))),
      el('dl', { class: 'sb-facts' },
        el('dt', {}, 'Что есть сейчас'), el('dd', {}, stub.exists),
        ...(outside ? [] : [el('dt', {}, 'Откуда взялось'), el('dd', {}, stub.source)]),
        el('dt', {}, 'Получает от'), el('dd', { class: 'sb-chips' }, linkChips(data, stub.links.from, options.open)),
        el('dt', {}, 'Отдаёт в'), el('dd', { class: 'sb-chips' }, linkChips(data, stub.links.to, options.open)),
        ...(outside ? [] : [el('dt', {}, 'Карточки'), el('dd', {}, `${stub.cards.join(', ')} — в очереди TASKS.md`)])));
  }

  // An empty section drawn the same way: what will stand here in phantom lines, what it is for and the first step.
  // spec: { glyph, title, about, action, note }
  function empty(spec) {
    return el('div', { class: 'sb-empty' }, el('div', { class: 'sb-empty-pic' }, glyph(spec.glyph)),
      el('div', { class: 'sb-empty-text' }, el('h4', {}, spec.title), spec.about ? el('p', {}, spec.about) : null,
        spec.action ? el('div', { class: 'cx-actions' }, spec.action) : null, spec.note ? el('p', { class: 'cx-muted' }, spec.note) : null));
  }

  // A short note where a future part will live (a project's tools, the end of the wizard, the computer).
  function card(stub, open) {
    return el('aside', { class: `sb-card${pictures(stub).length ? ' has-pic' : ''}`, 'data-stub': stub.id },
      pictures(stub).length ? thumb(stub) : null,
      el('div', { class: 'sb-card-head' }, el('h4', {}, stub.title), badge()),
      el('p', {}, stub.about),
      el('p', { class: 'cx-muted' }, `Сейчас: ${stub.exists}`),
      el('div', { class: 'sb-card-acts' },
        open ? el.action({ class: 'secondary small', on: { click: () => open(stub.id) } }, 'Открыть макет') : null,
        el('span', { class: 'cx-muted' }, stub.cards.join(', '))));
  }

  // Every future part on one page, by section; a click opens its sheet.
  function overview(data, open, focusGroup) {
    const find = el.search({ placeholder: 'Найти по названию или описанию', 'aria-label': 'Найти заглушку' });
    const body = el('div', { class: 'sb-ov-groups' });
    function paint() {
      const q = find.value.trim().toLowerCase();
      const hit = s => !q || `${s.title} ${s.about} ${s.cards.join(' ')}`.toLowerCase().includes(q);
      const blocks = data.groups.map(g => {
        const found = data.stubs.filter(s => s.group === g && hit(s)), drawn = s => pictures(s).length > 0;
        const items = [...found.filter(drawn), ...found.filter(s => !drawn(s))];  // what can be seen comes first
        if (!items.length) return null;
        return el('section', { class: 'sb-ov-group', 'data-group': g },
          el('h3', {}, g, el('span', { class: 'cx-muted' }, String(items.length))),
          el('ul', {}, items.map(s => el('li', {}, el.action({ class: 'sb-ov-row', on: { click: () => open(s.id) } },
            thumb(s),
            el('span', { class: 'sb-ov-text' },
              el('span', { class: 'sb-ov-title' }, s.title),
              work.place('line', s.id, 'span'),
              el('span', { class: 'sb-ov-about' }, s.about),
              el('span', { class: 'sb-ov-cards' }, [KIND[s.kind] || s.kind, s.cards.join(', ')].join(', '))))))));
      }).filter(Boolean);
      body.replaceChildren(...(blocks.length ? blocks : [el('p', { class: 'cx-muted' }, 'Ничего не нашлось.')]));
    }
    find.addEventListener('input', paint);
    paint();
    work.begin(data, open);
    const page = el('div', { class: 'sb-ov' },
      el('p', { class: 'sb-about' }, `Всё, что BuildBible будет уметь, но пока не умеет: ${data.stubs.length} ${window.BBWords.plural(data.stubs.length, 'заглушка', 'заглушки', 'заглушек')}. Каждая открывается макетом экрана с описанием будущей работы, к каждой есть карточка на реализацию.`),
      work.place('board', '', 'section'),
      el('div', { class: 'tm-bar' }, el('label', { class: 'tm-find' }, 'Поиск', find)),
      body);
    if (focusGroup) requestAnimationFrame(() => {
      const target = [...body.querySelectorAll('.sb-ov-group')].find(n => n.dataset.group === focusGroup);
      if (target) target.scrollIntoView({ block: 'start' });
    });
    return page;
  }

  // A page may hold a place for future parts: <div data-stub-place="machine"> gets their short notes.
  function fillPlaces() {
    const slots = document.querySelectorAll('[data-stub-place]');
    if (!slots.length) return;
    const open = id => window.BBTools && window.BBTools.openStub(id);
    load().then(data => slots.forEach(slot => {
      const mine = data.stubs.filter(s => s.places.includes(slot.dataset.stubPlace));
      slot.replaceChildren(...mine.map(s => card(s, open)));
      slot.hidden = !mine.length;
    })).catch(() => slots.forEach(slot => { slot.hidden = true; }));
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fillPlaces); else fillPlaces();
  window.BBStubs = { load, byId, sheet, card, overview, badge, empty, glyph, thumb, pictures, kind: stub => KIND[stub.kind] || stub.kind };
})();
