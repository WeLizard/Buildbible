// A Markdown text as a page: the tokens of marked become nodes, so nothing of the text can act as markup or a script.
// Every block knows its line in the file (data-line): the book scrolls to a place and edits a section in place.
(function () {
  'use strict';

  const el = globalThis.BBControls.shell;

  const inert = new DOMParser();
  // «&nbsp;» in a text is a character; a document that is never shown decodes it and runs nothing.
  const decode = s => (/&[#\w]+;/.test(s) ? inert.parseFromString(s.replace(/</g, '&lt;'), 'text/html').documentElement.textContent : s);
  const slug = s => s.toLowerCase().trim().replace(/[^\p{L}\p{N}\s_-]/gu, '').replace(/\s/g, '-');
  const lineCount = s => (s.match(/\n/g) || []).length;
  // «<a id="d-12"></a>» in a text names a place for links. The names are read from an inert document and nothing else is.
  const marks = html => (/\b(?:id|name)\s*=/i.test(html) ? [...inert.parseFromString(html, 'text/html').body.querySelectorAll('[id], a[name]')] : [])
    .map(n => el('span', { class: 'md-mark', 'data-slug': n.id || n.getAttribute('name') }));
  // «release <session>» is a word in angle brackets, not markup: a tag HTML does not have is shown as it is written.
  const blank = inert.parseFromString('', 'text/html');
  const isWord = raw => { const m = /^<([a-z][\w-]*)>$/i.exec(raw.trim()); return !!m && !/^(svg|math)$/i.test(m[1]) && (m[1].includes('-') || blank.createElement(m[1]) instanceof HTMLUnknownElement); };

  function folded(path) {
    const out = [];
    for (const part of path.split('/')) {
      if (!part || part === '.') continue;
      if (part === '..') { if (!out.length) return null; out.pop(); } else out.push(part);
    }
    return out.join('/');
  }
  // A link of a document: another file of the project (from the document's folder), a place on this page, or the web.
  function target(href, from) {
    if (/^(https?:|mailto:)/i.test(href)) return { web: href };
    if (/^[a-z][a-z0-9+.-]*:/i.test(href)) return null;
    const [raw, anchor] = href.split('#');
    let path = raw.split('?')[0];
    try { path = decodeURIComponent(path); } catch (e) { /* a percent sign of its own */ }
    path = path.replace(/:\d+(-\d+)?$/, '');
    if (!path) return { anchor: anchor || '' };
    const folder = /\/$/.test(path) ? '/' : ''; // «docs/v1.2/» is a folder whatever its name looks like
    const full = folded(path.startsWith('/') ? path : `${from ? from.split('/').slice(0, -1).join('/') : ''}/${path}`);
    return full ? { path: full + folder, anchor: anchor || '' } : null;
  }

  // opts: path (the document's own), open(path, anchor), image(path) → address, known(path) → is it a document of the book,
  // section({ line, depth, title }) → a node for the corner of a heading, href(path, anchor) → the address of a page of its
  // own for a new tab, lost(anchor) → a link leads to a place this page does not have. Without lost() the text is a part of
  // its document, and such a link opens the whole. A path of open() that ends with «/» is a folder.
  function render(text, opts = {}) {
    const root = el('div', { class: 'md' });
    const heads = [], slugs = {};
    let line = 1, body = text;
    const front = /^---[ \t]*\n([\s\S]*?)\n---[ \t]*(?:\n|$)/.exec(text);
    if (front) {
      root.append(el('details', { class: 'md-front', 'data-line': 1 }, el('summary', {}, 'Свойства файла'), el('pre', {}, front[1])));
      body = text.slice(front[0].length);
      line += lineCount(front[0]);
    }

    function link(token) {
      const to = target(token.href || '', opts.path || '');
      const words = inline(token.tokens);
      if (!to) return el('span', { title: token.href }, words);
      if (to.web) return el('a', { href: to.web, target: '_blank', rel: 'noopener noreferrer', title: token.title || to.web }, words);
      return inside(to.path, to.anchor, to.path, words);
    }
    // A link to a page of the project. With Ctrl or the wheel it opens in a new tab, when the page has an address.
    function inside(path, anchor, title, words) {
      const own = path === undefined || path === opts.path;
      const href = opts.href && opts.href(own ? opts.path : path, anchor);
      return el('a', { href: href || '#', class: 'md-in', title: title || null, on: { click: ev => {
        if (href && (ev.ctrlKey || ev.metaKey || ev.shiftKey)) return;
        ev.preventDefault();
        if (own && (anchor || opts.lost) && jump(root, anchor)) return;
        if (own && opts.lost) opts.lost(anchor);
        else if (opts.open) opts.open(own ? opts.path : path, anchor); // of a card that shows a part of its document: the whole of it
      } } }, words);
    }
    const near = path => [path, folded(`${(opts.path || '').split('/').slice(0, -1).join('/')}/${path}`)].find(p => p && opts.known(p));

    function inline(tokens) {
      return (tokens || []).map(t => {
        switch (t.type) {
          case 'strong': return el('strong', {}, inline(t.tokens));
          case 'em': return el('em', {}, inline(t.tokens));
          case 'del': return el('del', {}, inline(t.tokens));
          case 'br': return el('br');
          case 'codespan': {
            const code = decode(t.text), path = opts.known && opts.open ? near(code.replace(/:\d+(-\d+)?$/, '')) : null;
            return path && path !== opts.path ? inside(path, '', `Открыть документ ${path}`, el('code', {}, code)) : el('code', {}, code);
          }
          case 'link': return link(t);
          case 'image': {
            const to = target(t.href || '', opts.path || '');
            if (!to || !to.path || !opts.image) return el('span', { class: 'md-noimg' }, `Картинка: ${t.text || t.href}`);
            const img = el('img', { src: opts.image(to.path), alt: t.text || '', title: t.title || null, loading: 'lazy' });
            img.addEventListener('error', () => img.replaceWith(el('span', { class: 'md-noimg' }, `Картинки нет: ${to.path}`)), { once: true });
            return img;
          }
          case 'html': return /^<br\s*\/?>$/i.test(t.raw.trim()) ? el('br') : isWord(t.raw) ? t.raw : marks(t.raw); // tags of the text do nothing; the words between them stay
          case 'text': return t.tokens ? inline(t.tokens) : decode(t.text);
          default: return decode(t.text || t.raw || '');
        }
      });
    }

    function list(t) {
      return el(t.ordered ? 'ol' : 'ul', { class: t.items.some(i => i.task) ? 'md-tasks' : null, start: t.ordered && t.start !== 1 && t.start !== '' ? t.start : null },
        t.items.map(i => {
          const mark = !i.task && /^\[([~!/?-])\]\s+/.exec(i.text); // the marks of BuildBible's own lists: in work, waits
          const kids = blocks(i.tokens, false);
          if (mark) stripMark(kids, mark[0].trim());
          const box = i.task || mark ? el('span', { class: `md-box${i.checked ? ' is-done' : mark ? ' is-half' : ''}`, 'aria-label': i.checked ? 'сделано' : mark ? 'в работе' : 'не сделано', role: 'img' }) : null;
          return el('li', { class: box ? (i.checked ? 'md-task is-done' : 'md-task') : null }, box, box ? el('div', { class: 'md-task-body' }, kids) : kids);
        }));
    }
    function stripMark(nodes, mark) {
      for (const node of nodes.flat(Infinity)) {
        const walker = typeof node === 'string' ? null : document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        const first = walker && walker.nextNode();
        if (first && first.data.trimStart().startsWith(mark)) { first.data = first.data.trimStart().slice(mark.length).trimStart(); return; }
      }
    }

    function block(t) {
      switch (t.type) {
        case 'heading': {
          const words = el('span', {}, inline(t.tokens)), title = words.textContent;
          const base = slug(title);
          slugs[base] = (slugs[base] || 0) + 1;
          const head = { line, depth: t.depth, title, id: slugs[base] > 1 ? `${base}-${slugs[base] - 1}` : base };
          heads.push(head);
          return (head.node = el(`h${t.depth}`, { 'data-slug': head.id }, words, opts.section ? opts.section(head) : null));
        }
        case 'paragraph': {
          const p = el('p', {}, inline(t.tokens));
          return p.childElementCount && !p.textContent.trim() && [...p.children].every(n => n.matches('.md-mark')) ? el('div', { class: 'md-marks' }, [...p.children]) : p;
        }
        case 'text': return el('span', {}, t.tokens ? inline(t.tokens) : decode(t.text));
        case 'list': return list(t);
        case 'code': return el('pre', { class: 'md-code' }, el('code', {}, t.text));
        case 'blockquote': return el('blockquote', {}, blocks(t.tokens, false));
        case 'hr': return el('hr');
        case 'table': {
          const side = n => (t.align[n] ? `md-${t.align[n]}` : null);
          const names = t.header.map(c => el('th', {}, inline(c.tokens)).textContent.trim());
          // On a narrow page a row of three columns and more reads as a card (book.css): every cell says its column.
          return el('div', { class: 'md-table' }, el('table', { class: names.length > 2 ? 'md-rows' : null },
            el('thead', {}, el('tr', {}, t.header.map((c, n) => el('th', { class: side(n) }, inline(c.tokens))))),
            el('tbody', {}, t.rows.map((row, r) => el('tr', { 'data-line': opts.lines === false ? null : line + 2 + r }, row.map((c, n) => el('td', { class: side(n), 'data-name': names[n] || null }, inline(c.tokens))))))));
        }
        case 'html': {
          const words = isWord(t.text) ? t.text.trim() : inert.parseFromString(t.text, 'text/html').body.textContent.trim(), places = marks(t.text);
          return words ? el('p', {}, places, words) : places.length ? el('div', { class: 'md-marks' }, places) : null;
        }
        default: return null; // blank lines and link definitions
      }
    }

    function blocks(tokens, top) {
      return (tokens || []).map(t => {
        const node = block(t);
        if (top) {
          if (node) node.dataset.line = line;
          line += lineCount(t.raw);
        }
        return node;
      }).filter(Boolean);
    }

    const parsed = window.marked.lexer(body, { gfm: true });
    // A loose text of a list item is a span; its neighbours are blocks.
    root.append(...blocks(parsed, true));
    return { node: root, heads };
  }

  // The place a link names: a heading by its words, or a mark of the text itself.
  function jump(root, id) {
    let want = id;
    try { want = decodeURIComponent(id); } catch (e) { /* as written */ }
    if (!want) { slide(root); return true; }
    const all = [...root.querySelectorAll('[data-slug]')], low = want.toLowerCase();
    const node = all.find(n => n.dataset.slug === want) || all.find(n => n.dataset.slug.toLowerCase() === low) || all.find(n => n.dataset.slug === slug(want));
    if (!node) return false;
    const alone = node.closest('.md-marks'); // a mark on a line of its own names what stands under it
    const place = (alone && alone.nextElementSibling) || node.closest('tr, li, p, h1, h2, h3, h4, h5, h6') || node;
    land(place);
    return true;
  }

  // To a place near by the page slides; a far one opens at once, or a long page would run past for a second.
  function slide(node) {
    const far = Math.abs(node.getBoundingClientRect().top) > 3 * window.innerHeight;
    node.scrollIntoView({ block: 'start', behavior: far ? 'instant' : 'smooth' });
  }

  // He comes to a place: it is under his eyes, lit for a moment, and the keyboard goes on from it.
  function land(node) {
    slide(node);
    light(node);
    node.tabIndex = -1;
    node.focus({ preventScroll: true });
  }

  function light(node) {
    node.classList.remove('md-lit');
    requestAnimationFrame(() => node.classList.add('md-lit'));
  }

  const lineOf = (root, wanted) => {
    let best = null;
    root.querySelectorAll('[data-line]').forEach(n => { if (Number(n.dataset.line) <= wanted) best = n; });
    return best;
  };
  // The block that holds a line of the file, lit for a moment.
  function reveal(root, wanted) {
    const best = lineOf(root, wanted);
    if (!best) return;
    best.scrollIntoView({ block: 'center' });
    light(best);
  }

  // The headings of a page as buttons that lead to them. A page with one or two headings needs no list.
  function contents(heads) {
    const shown = heads.filter(h => h.depth <= 3);
    return shown.length < 3 ? [] : shown.map(h => el.action({ class: `bk-c bk-c${h.depth}`, on: { click: () => land(h.node) } }, h.title));
  }
  // The same list folded under one button, for a page that has no room beside the text.
  function folding(cls) {
    const list = el('nav', { class: 'bk-toc-list', 'aria-label': 'Содержание страницы' });
    const box = el('details', { class: `bk-toc ${cls || ''}`, hidden: true }, el('summary', {}, 'Содержание'), list);
    list.addEventListener('click', ev => { if (ev.target.closest('.bk-c')) box.open = false; });
    box.addEventListener('keydown', ev => { if (ev.key === 'Escape' && box.open) { ev.stopPropagation(); box.open = false; box.firstChild.focus(); } });
    const away = ev => { if (!box.contains(ev.target)) box.open = false; if (!box.open || !box.isConnected) document.removeEventListener('pointerdown', away); };
    box.addEventListener('toggle', () => { if (box.open) document.addEventListener('pointerdown', away); });
    return { node: box, fill: rows => { box.open = false; box.hidden = !rows.length; list.replaceChildren(...rows); } };
  }

  const isPage = path => /\.(md|markdown)$/i.test(path || '');

  window.BBMarkdown = { render, jump, reveal, lineOf, contents, folding, isPage };
})();
