// How a tool is shown to the owner, in the menu and as a card of the project page: what it is for (its group), its
// icon, a drawing and one plain sentence. The whole card is the button. A tool this table does not know (a plugin of
// the owner) gets its place by what it works with and its own words; a program of the owner is described in his registry.
// Data is shown as text only (el(), textContent); the drawings are the same set the sketches of future parts use (stubs.js).
(function () {
  'use strict';

  // What a tool is for, in the order of work: id, title, icon. The one without a title stands first, on its own.
  const GROUPS = [['first', '', 'review'], ['characters', 'Персонажи', 'walk'], ['models', 'Модели', 'cube'], ['textures', 'Текстуры', 'tiles'],
    ['effects', 'Эффекты', 'spark'], ['sound', 'Звук', 'note'], ['media', 'Видео и картинки', 'film'], ['world', 'Мир', 'map'], ['other', 'Другое', 'tools']];
  // id: drawing, group, icon, sentence
  const KNOWN = {
    'review-board': ['verdict', 'first', 'review', 'Всё сделанное на одном экране: посмотреть, оценить и написать, что исправить.'],
    'image-3d': ['sculpt', 'models', 'make', 'Из картинки или описания получается объёмная модель с текстурами.'],
    'mesh-check': ['measure', 'models', 'check', 'Считает полигоны и размеры моделей и показывает, что выходит за правила проекта.'],
    dossier: ['dossier', 'characters', 'dossier', 'Всё о персонаже или предмете на одной странице: модель, этапы, история и чего не хватает.'],
    'motion-studio': ['walk', 'characters', 'walk', 'Оживляет персонажа: движение из видео или по описанию, правка и проверка.'],
    effects: ['burst', 'effects', 'spark', 'Вспышки, дым, искры и брызги: готовые рецепты, слои по времени и файл для движка игры.'],
    'sound-fx': ['wave', 'sound', 'note', 'Звук или мелодия по описанию: послушать варианты и оставить лучший.'],
    'speech-text': ['wave', 'sound', 'words', 'Текст записи по времени: щелчок по слову проигрывает это место, текст правится и сохраняется с субтитрами.'],
    projection: ['tile', 'textures', 'material', 'Перенести рисунок с ракурса модели на текстуру.'],
    texturelab: ['tile', 'textures', 'material', 'Править текстуру кистью и маской на модели и развёртке.'],
    tilelab: ['tile', 'textures', 'tiles', 'Нарисовать рельеф плитки и сохранить карту высот.'],
    tileforge: ['tile', 'textures', 'tiles', 'Выбрать раскладку и собрать карты материала.'],
    textures: ['tile', 'textures', 'material', 'Материалы без швов: собрать плитку из картинки, поправить и хранить с подписями.'],
    'video-gif': ['frames', 'media', 'film', 'Сжимает ролик, вырезает отрезок, разбирает на кадры и собирает GIF.'],
    models: ['shelf', 'models', 'shelf', 'Все модели проекта в одном списке: покрутить, посмотреть движение, сравнить две.'],
    face: ['face', 'characters', 'face', 'Мимика из видео или с камеры: переносится на персонажа и проигрывается рядом.'],
    world: ['map', 'world', 'map', 'Карта мира сверху по настоящей сцене: дома, дороги и предметы можно двигать.'],
    'font-viewer': ['letters', 'media', 'letters', 'Разделить лист на знаки, выгрузить SVG и сравнить шрифты на своём тексте.'],
  };
  // What an unknown tool works with, by the kinds of its results and inputs: drawing, group.
  const BY_ROLE = [[/clip|rig|video/, 'walk', 'characters'], [/sound/, 'wave', 'sound'], [/maps/, 'tile', 'textures'], [/mesh/, 'sculpt', 'models'],
    [/image|concept|view/, 'image', 'media']];

  // The first entry owns the menu row. Project plugins keep their own rows even if an id matches.
  const sections = [
    [['textures', 'Материалы'], ['tileforge', 'Раскладка'], ['tilelab', 'Рельеф']],
    [['projection', 'Проекция'], ['texturelab', 'Кисть и маска']],
  ];
  const known = tool => (Object.hasOwn(KNOWN, tool.id) ? KNOWN[tool.id] : null);
  function byRole(tool) {
    const words = (tool.offers || []).flatMap(o => [...Object.values(o.roles || {}), ...(o.inputs || [])]).join(' ');
    return BY_ROLE.find(([look]) => look.test(words)) || [0, 'sliders', 'other'];
  }
  const drawing = tool => (known(tool) || [byRole(tool)[1]])[0];
  const line = tool => (known(tool) ? known(tool)[3] : tool.about || '');
  const iconOf = (group, name) => (window.BBIcons.has(name) ? name : (GROUPS.find(g => g[0] === group) || GROUPS[GROUPS.length - 1])[2]);

  // Which tool groups belong to each project track. Without a project (Home) or without a chosen track, every group is shown.
  const ALL_GROUPS = GROUPS.map(g => g[0]);
  const GROUPS_FOR = {
    game: ALL_GROUPS,
    film: ALL_GROUPS,
    cad: ['first', 'models', 'textures', 'media', 'other'],
    print: ['first', 'models', 'textures', 'media', 'other'],
    software: ['first', 'media', 'other'],
    plugin: ['first', 'media', 'other'],
    firmware: ['first', 'media', 'other'],
    buildbible_dev: ['first', 'media', 'other'],
  };
  function allows(tracks, group) {
    if (!Array.isArray(tracks) || !tracks.length) return true;
    return tracks.some(t => !Object.hasOwn(GROUPS_FOR, t) || GROUPS_FOR[t].includes(group));
  }

  /** Where a tool stands: { group, icon }. The words of the owner's registry come first. */
  function place(tool) {
    const own = known(tool), group = [tool.group, own ? own[1] : byRole(tool)[2]].find(g => GROUPS.some(x => x[0] === g)) || 'other';
    return { group, icon: iconOf(group, tool.icon || (own ? own[2] : '')) };
  }

  // A tool of the Studio has its emblem in tools/<id>.webp; any other gets its icon or the drawing of its kind.
  // Those whose emblem is not drawn yet are named here: it is not asked for, and the card stays the same when it is painted anew. One that turns out to be missing joins them.
  const bare = new Set();
  function picture(tool) {
    if (tool.icon) return window.BBIcons.icon(tool.icon, 72);
    if (!known(tool) || bare.has(tool.id)) return window.BBStubs.glyph(drawing(tool));
    const img = new Image(112, 112);
    img.className = 'tc-emblem';
    img.alt = '';
    img.decoding = 'async';
    img.addEventListener('error', () => { bare.add(tool.id); img.replaceWith(window.BBStubs.glyph(drawing(tool))); }, { once: true });
    img.src = `/static/tools/${encodeURIComponent(tool.id)}.webp`;
    return img;
  }

  /** ``tool``: { id, title, about, offers, problem }, and ``icon`` when it is a program of the owner; ``open``: what a click does. */
  function card(tool, open) {
    const node = document.createElement('button'), pic = document.createElement('span'), text = document.createElement('span');
    node.type = 'button';
    node.className = 'tc-card' + (tool.problem ? ' is-blocked' : '');
    node.dataset.tool = tool.id;
    pic.className = 'tc-pic';
    pic.append(picture(tool));
    text.className = 'tt-text';
    const say = (cls, words) => { const s = document.createElement('span'); s.className = cls; s.textContent = words; text.append(s); };
    say('tc-name', tool.outside ? `${tool.title} ↗` : tool.title);
    if (line(tool)) say('tc-line', line(tool));
    if (tool.problem) say('tc-problem', `Сейчас не запустить: ${tool.problem}`);
    node.append(pic, text);
    node.addEventListener('click', () => node.act());
    return Object.assign(node, { known: tool.id, act: open });
  }

  function grid(cards) {
    const box = document.createElement('div');
    box.className = 'tc-grid';
    box.append(...cards);
    return box;
  }

  window.BBToolCards = { card, grid, line, place, allows, sections, groups: GROUPS, emblems: () => Object.keys(KNOWN).filter(id => !bare.has(id)), bare: () => [...bare] };
})();
