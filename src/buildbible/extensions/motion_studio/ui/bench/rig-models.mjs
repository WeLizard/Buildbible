import { el as controls } from '../dom.mjs';
// A movement group is a character. A take, an asset revision or a directory full
// of tests is not another character. Always open the exact key that was shown.
import { characterFor } from './moves.mjs';
import { characterLink, linkOf, rigGroups } from './character-resources.mjs';
import { glbSceneBytes, hasWeightedMesh } from './glb.mjs';

const lower = s => String(s || '').trim().toLowerCase();
const folder = /(?:^|\/)(?:characters?|heroes|npcs?|rigs?)\//i;
const technical = /(?:^|[/_.-])(?:animations?|clips?|mocap|performance|references?|previews?|accessories|props?|exports?|checks?|tests?|backup|bak|prev|previous|old|archive|tmp|orig|v\d+)(?=[/_.-]|$)/i;
const stem = file => lower(file.name).replace(/\.glb$/, '');
const pageSize = 12;

export function rigCatalog(models, data, current, index = {}) {
  const all = new Map(), main = [], others = [], used = new Set();
  for (const f of models) {
    if (!/\.glb$/i.test(f.path)) continue;
    const key = f.source + ':' + f.path;
    if (!all.has(key)) all.set(key, { ...f, key, name: f.name || f.path.split('/').pop() });
  }
  if (current?.skinned && current.sha256 && /\.glb$/i.test(current.path) && !all.has(current.key))
    all.set(current.key, { source: current.place, name: current.name, path: current.path, key: current.key, history: 'Открытая версия' });
  const groups = new Map(rigGroups(index, data).map(g => [g.track ?? g.thing, { ...g, names: new Set() }]));
  const attempts = new Set();
  for (const row of data?.movements || []) {
    const group = groups.get(row.track);
    if (group) for (const name of row.names || []) group.names.add(lower(name));
    for (const step of row.steps || []) for (const item of step) if (item.model) attempts.add(item.model);
  }
  const eligible = [...all.values()].filter(f => !f.temp && !f.history && !attempts.has(f.key) && !f.pack
    && f.source !== 'companion' && !technical.test(f.path));
  const links = new Map();
  const bound = new Set((index.resources || []).flatMap(r => Object.values(r.roles || {})
    .flatMap(role => Object.values(role).flat().map(f => f.path))));
  const add = (dest, title, files, assigned = false, alternatives = [], link = null) => {
    const fresh = files.filter(f => !used.has(f.key));
    const other = alternatives.filter(f => !used.has(f.key));
    if (!fresh.length && !other.length) return;
    for (const f of [...fresh, ...other]) { used.add(f.key); f.character = title; }
    if (link) for (const f of [...fresh, ...other]) links.set(f.key, link);
    dest.push({ title, files: fresh, alternatives: other, assigned, link });
  };
  // Explicit choices win, including a model from a companion asset or a custom folder.
  // Never silently substitute a namesake for an unavailable assigned model.
  for (const group of groups.values()) {
    const link = characterLink(index, data, group);
    for (const version of link.resources) {
      const file = all.get(version.path);
      if (file) { links.set(file.key, link); file.character = group.title; }
    }
    if (link.manual) {
      // a version fixed for the movements stays in sight after its copy has gone on; the newer one stands beside it
      if (link.newer && !all.has(link.manual)) {
        const path = link.manual.slice(link.manual.indexOf(':') + 1);
        all.set(link.manual, { source: 'companion', path, name: path.split('/').pop(), key: link.manual, history: 'Закреплённая версия' });
      }
      add(main, group.title, [link.manual, link.newer].map(key => all.get(key)).filter(Boolean), true, [], link);
      continue;
    }
    if (link.conflict) continue;
    if (link.approved.length) {
      add(main, group.title, link.approved.map(f => all.get(f.path)).filter(Boolean), false, [], link);
      continue;
    }
    const names = [...group.names, lower(group.title)];
    const matches = eligible.filter(f => names.includes(stem(f)));
    const best = characterFor(names, matches);
    const peers = best ? matches.filter(f => folder.test(f.path) === folder.test(best.path)) : [];
    // An imported rig can be the playable counterpart of an unrigged source.
    // Only consider exact names, and never an iteration, take or technical export.
    const imports = [...all.values()].filter(f => f.source === 'companion' && !f.history && !attempts.has(f.key) && !bound.has(f.key)
      && /^assets\/(?!review-)[^/]+\/revs\/[^/]+\/[^/]+$/i.test(f.path) && names.includes(stem(f)) && !technical.test(f.path));
    const pending = link.incoming.filter(f => f.state !== 'outdated').map(f => all.get(f.path)).filter(Boolean);
    if ((group.thing || link.incoming.length) && link.card && !pending.length) {
      main.push({ title: group.title, files: [], alternatives: [], link, empty: true });
    } else if (group.thing || pending.length) add(main, group.title, [], false, pending, link);
    else add(main, group.title, peers, false, imports.length ? imports : pending, link);
  }
  // Also support projects with no movement map. Do not rank numbered takes,
  // raw imports or arbitrary props as characters. Uncertain versions stay separate.
  const extras = new Map();
  const reserved = new Set([...groups.values()].flatMap(g => [...g.names, lower(g.title)]));
  for (const f of eligible) {
    if (used.has(f.key) || reserved.has(stem(f)) || !folder.test(f.path)) continue;
    const dirs = lower(f.path).split('/').slice(0, -1);
    if (!dirs.includes(stem(f)) && !folder.test(dirs.at(-1) + '/')) continue;
    const name = f.name.slice(0, -4).replaceAll('_', ' ');
    if (!extras.has(name)) extras.set(name, []);
    extras.get(name).push(f);
  }
  for (const f of all.values()) {
    const p = f.pack;
    if (!p || p.thing_kind !== 'character' || p.role !== 'rig' || p.state !== 'approved' || used.has(f.key)) continue;
    if (reserved.has(lower(p.name))) continue;
    if (!extras.has(p.name)) extras.set(p.name, []);
    extras.get(p.name).push(f);
  }
  for (const [title, files] of extras) add(others, title, files);
  others.sort((a, b) => a.title.localeCompare(b.title, 'ru', { numeric: true }));
  return { all, main, others, links };
}

export function rigPage(files, query, page, keep = '') {
  const words = lower(query).split(/\s+/);
  const hits = files.filter(f => {
    const text = lower([f.character, f.pack?.name, f.key].join(' '));
    return words.every(w => text.includes(w));
  });
  const at = hits.findIndex(f => f.key === keep);
  const last = Math.max(0, Math.ceil(hits.length / pageSize) - 1);
  const index = at >= 0 ? Math.floor(at / pageSize) : Math.max(0, Math.min(last, page));
  const start = index * pageSize;
  return { index, last, start, total: hits.length, rows: hits.slice(start, start + pageSize) };
}

function label(f) {
  if (f.history) return f.history + ' · ' + f.name;
  if (f.pack) return f.pack.name + ' · ' + f.name + ' · v' + f.pack.version;
  const asset = /^assets\/([^/]+)\/revs\/([^/]+)\//.exec(f.path);
  if (asset) return asset[1] + ' · ' + asset[2].slice(0, 8) + ' · ' + f.name;
  return f.name;
}

// This only checks the GLB declarations. Loading the selected exact file still
// verifies the actual SkinnedMesh. Unknown is not evidence that a rig is missing.
export async function probeRig(url, signal, request = fetch) {
  let total;
  async function bytes(from, size) {
    const end = from + size - 1;
    const result = await request(url, { signal, headers: { Range: 'bytes=' + from + '-' + end } });
    const range = /^bytes (\d+)-(\d+)\/(\d+)$/i.exec(result.headers.get('content-range'));
    if (result.status !== 206 || Number(result.headers.get('content-length')) !== size ||
        !range || +range[1] !== from || +range[2] !== end || +range[3] <= end || (total && +range[3] !== total)) {
      await result.body?.cancel();
      throw Error('Нет чтения по частям');
    }
    total = +range[3];
    const buffer = await result.arrayBuffer();
    if (buffer.byteLength !== size) throw Error('Неполный ответ GLB');
    return buffer;
  }
  const header = await bytes(0, 20);
  if (new DataView(header).getUint32(8, true) !== total) return null;
  const size = glbSceneBytes(header);
  if (!size || size > 2 * 1024 * 1024) return null;
  return hasWeightedMesh(JSON.parse(new TextDecoder().decode(await bytes(20, size))));
}

function rigChecks(env) {
  const cache = new Map(), queue = [];
  const active = new Set();
  function pump() {
    while (active.size < 2 && queue.length) {
      const { url, resolve } = queue.shift();
      const request = new AbortController();
      active.add(request);
      const timer = setTimeout(() => request.abort(), 6500);
      probeRig(url, request.signal).then(resolve, () => resolve(null)).finally(() => {
        clearTimeout(timer); active.delete(request); pump();
      });
    }
  }
  function check(f) {
    const url = env.fileUrl(f.source, f.path);
    const stamp = JSON.stringify([url, f.size, f.modified]);
    if (!cache.has(stamp)) {
      cache.set(stamp, new Promise(resolve => queue.push({ url, resolve })));
      pump();
    }
    return cache.get(stamp);
  }
  function reset() {
    for (const request of active) request.abort();
    for (const item of queue.splice(0)) item.resolve(null);
    cache.clear();
  }
  return { check, reset };
}

export async function usableModels(item, check) {
  const valid = async files => {
    const values = await Promise.all(files.map(check));
    return files.filter((f, i) => values[i] !== false);
  };
  const main = await valid(item.files);
  return main.length ? main : valid(item.alternatives || []);
}

export function rigPicker({ env, B, press, moves }, on, candidate = false) {
  const { el, setChildren } = env;
  // Review candidates always use the exact-file list, with no background requests.
  const checks = candidate ? null : rigChecks(env);
  let generation = 0;
  function release() { generation++; checks?.reset(); }
  const group = (...items) => el('div', { class: 'rb-picker' }, items);
  let mode = candidate ? 'files' : 'people', subset = null, page = 0, catalogue;
  const search = controls.search({ placeholder: 'Имя или файл GLB', 'aria-label': 'Найти GLB' });
  const list = el('select', { 'aria-label': candidate ? 'Новая версия модели' : 'Модель проекта' });
  const where = el('small', { class: 'rb-file-location' });
  const pick = press(candidate ? 'Добавить кандидата' : 'Открыть модель', () => list.value && on(list.value), { cls: 'is-main' });
  const previous = press('Назад', () => { page--; filter(); });
  const next = press('Далее', () => { page++; filter(); });
  const count = el('span', { class: 'rb-muted' });
  const pages = el('div', { class: 'rb-pages' }, previous, count, next);
  const fileBox = group(list, where, pages, pick);
  const people = press('Персонажи', () => switchTo('people'));
  const allFiles = press('Все GLB', () => switchTo('files'));
  const tabs = el('div', { class: 'rb-pair' }, people, allFiles);
  const quick = el('div', { class: 'rb-cast' }), extra = el('div', { class: 'rb-cast' });
  const moreTitle = press('', () => {
    extra.hidden = !extra.hidden;
    filter(true);
    moreTitle.setAttribute('aria-expanded', String(!extra.hidden));
  }, { cls: 'is-low' });
  extra.hidden = true;
  moreTitle.setAttribute('aria-expanded', 'false');
  const more = group(moreTitle, extra);
  const busy = el('p', { class: 'rb-muted', role: 'status' });
  const node = group(candidate ? null : tabs, search, busy, quick, more, fileBox);
  function switchTo(value, files = null) {
    mode = value; subset = files?.map(f => f.key) || null; page = 0;
    search.value = ''; filter();
    if (subset) list.focus();
  }
  function showFile() {
    const f = catalogue.all.get(list.value);
    where.textContent = f?.key || '';
    list.title = f?.key || '';
    pick.disabled = !f;
  }
  function tile(item, focused) {
    const { title, assigned } = item;
    if (item.empty) {
      const card = item.link.card;
      const step = env.files().templates?.find(t => t.kind === card.kind)?.role_steps?.rig;
      const empty = press(el('span', {}, title), () => env.openThing(card.thing, step),
        { icon: 'body', hint: 'Открыть карточку персонажа' });
      empty.append(el('small', {}, step ? 'Добавить риг' : 'Открыть карточку'));
      return empty;
    }
    let choices = [];
    const button = press(el('span', {}, title), () => {
      if (choices.length === 1) on(choices[0].key);
      else if (choices.length) switchTo('files', choices);
    }, { icon: 'body', disabled: true, hint: 'Проверяю наличие рига' });
    button.dataset.model = item.files[0]?.key || item.alternatives[0].key;
    const mine = generation;
    usableModels(item, f => mine === generation ? checks.check(f) : null).then(files => {
      if (mine !== generation || !node.contains(button)) return;
      if (item.link && item.link.track !== null) env.files().rigChoices?.set(item.link.track,
        files.filter(f => !item.link.incoming.some(v => v.path === f.key)));
      choices = files;
      button.disabled = !files.length;
      const one = files.length === 1;
      const note = assigned ? 'Назначено в движениях' : item.link?.approved.length ? 'Принято в карточке' :
        item.link?.incoming.some(v => files.some(f => f.key === v.path)) ? 'Кандидат' : 'Подобрано по имени';
      button.title = one ? files[0].key : files.length ? 'Выберите точную модель' : 'В GLB нет сетки с весами';
      button.setAttribute('aria-description', note + ' · ' + button.title);
      button.setAttribute('aria-pressed', String(files.some(f => f.key === B.file?.key)));
      const fresh = item.link?.incoming.filter(v => v.state !== 'outdated').length;
      if (one && fresh) button.append(el('small', {}, 'На проверку · ' + fresh));
      if (!one) button.append(el('small', {}, files.length ? 'Версий · ' + files.length : 'Без рига'));
      if (focused === button.dataset.model && document.activeElement === document.body)
        button.focus({ preventScroll: true });
    });
    return button;
  }
  function filter(keep = false) {
    const index = env.files();
    catalogue = rigCatalog(index.models, moves.state.data, candidate ? null : B.file, index);
    const { main, others, all } = catalogue;
    const q = lower(search.value);
    const matches = item => !q || lower(item.title).includes(q) || [...item.files, ...item.alternatives].some(f => lower(f.path).includes(q));
    const named = main.filter(matches), extras = others.filter(matches);
    const browse = candidate || mode === 'files' || (!named.length && !extras.length) || q.endsWith('.glb');
    const pending = index.searching || (!moves.state.data && moves.state.loading);
    people.setAttribute('aria-pressed', String(mode === 'people' || Boolean(subset)));
    allFiles.setAttribute('aria-pressed', String(mode === 'files' && !subset));
    const focused = node.contains(document.activeElement) && document.activeElement?.dataset.model;
    if (!candidate && mode === 'people' && !q && pending) {
      quick.hidden = more.hidden = fileBox.hidden = true;
      busy.hidden = false; busy.textContent = 'Ищу персонажей…';
      return;
    }
    const showMore = !browse && named.length && extras.length && !q;
    if (browse && !quick.hidden) release();
    quick.hidden = browse;
    more.hidden = !showMore;
    moreTitle.textContent = 'Ещё персонажи · ' + extras.length;
    if (!browse) {
      const render = item => tile(item, focused);
      setChildren(quick, (showMore ? named : [...named, ...extras]).map(render));
      setChildren(extra, showMore && !extra.hidden ? extras.map(render) : []);
    }
    fileBox.hidden = !browse;
    busy.hidden = true;
    if (!browse) {
      if (named.length && !q) {
        busy.hidden = false;
        busy.textContent = index.resourceError || (named.some(item => item.link?.card) ? 'Персонажи проекта' :
          named.every(item => item.assigned) ? 'Назначены в движениях' : 'По именам из движений');
      }
      return;
    }
    const files = subset ? subset.map(k => all.get(k)).filter(Boolean) : [...all.values()];
    const prior = keep ? list.value : '';
    const p = rigPage(files, q, page, prior);
    page = p.index;
    const labels = p.rows.map(label);
    const rows = p.rows.map((f, i) => el('option', { value: f.key, title: f.key },
      labels.indexOf(labels[i]) === labels.lastIndexOf(labels[i]) ? labels[i] : f.key));
    setChildren(list, rows.length ? rows : el('option', { value: '' }, index.searching ? 'Ищу модели…' : 'Нет подходящего GLB'));
    if (prior && p.rows.some(f => f.key === prior)) list.value = prior;
    else if (p.rows.length > 1 || (p.rows.length && (candidate || prior))) list.selectedIndex = -1;
    if (list.selectedIndex < 0) {
      list.prepend(el('option', { value: '' }, 'Выбери файл GLB'));
      list.selectedIndex = 0;
    }
    pages.hidden = p.last === 0;
    count.textContent = (p.start + 1) + '–' + (p.start + p.rows.length) + ' из ' + p.total;
    previous.disabled = !page; next.disabled = page === p.last;
    if (subset) {
      busy.hidden = false;
      busy.textContent = files.length ? files[0].character + ' · выбери версию' : 'Версии больше недоступны';
    } else if (!candidate && mode === 'people' && !q) {
      busy.hidden = false;
      fileBox.hidden = pending;
      busy.textContent = pending ? 'Ищу персонажей…' : 'Нет привязанных персонажей. Выбери GLB из проекта.';
    }
    showFile();
  }
  list.onchange = showFile;
  search.oninput = () => { page = 0; subset = null; filter(); };
  if (candidate) filter();
  return { node, filter, focusCard: name => { mode = 'people'; subset = null; search.value = name; filter(); },
    reset: () => { mode = 'people'; subset = null; page = 0; search.value = ''; extra.hidden = true; moreTitle.setAttribute('aria-expanded', 'false'); },
    release, title: key => catalogue?.all.get(key)?.character,
    link: key => catalogue?.links.get(key) || linkOf(env.files(), moves.state.data, key) };
}
