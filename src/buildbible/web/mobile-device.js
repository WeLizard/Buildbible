// «Доступ с телефона»: choose a way out (catalog/remote_ways.json), switch it on, pair a phone, put the Studio on
// the phone's home screen. Opened by the «Телефон» button of the header and by the address «#phone» (the tray icon
// and the installer use it). The phone entrance is a separate listener: this window only drives it.
(() => {
  'use strict';

  const HEADER = document.querySelector('.header-controls');
  if (!HEADER || document.getElementById('mobile-device-open')) return;

  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat()) if (child !== null && child !== undefined && child !== false) node.append(child);
    return node;
  };

  const button = el('button', { id: 'mobile-device-open', type: 'button', class: 'secondary', hidden: true,
    title: 'Открыть Студию с телефона вне дома' }, 'Телефон');
  HEADER.append(button);

  async function request(url, options = {}) {
    const response = await fetch(url, { credentials: 'same-origin', ...options });
    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try { const body = await response.json(); if (typeof body.detail === 'string') detail = body.detail; } catch { /* no body */ }
      const error = new Error(detail);
      error.status = response.status;
      throw error;
    }
    return response.status === 204 ? null : response.json();
  }
  const post = (url, body) => request(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body) });

  // ---- the window ------------------------------------------------------------------------------------
  const status = el('p', { class: 'pa-state', role: 'status', 'aria-live': 'polite' });
  const stateBox = el('section', { class: 'pa-statebox' }, status);
  const waysList = el('div', { class: 'pa-ways', role: 'radiogroup', 'aria-labelledby': 'pa-way-title' });
  const wayDetail = el('div', { class: 'pa-detail' });
  // Once access is on, the ways fold under one line, so that the QR code is right under the state.
  const waySummary = el('summary', { class: 'pa-change' });
  const wayFold = el('details', { class: 'pa-fold', open: true }, waySummary,
    el('p', { class: 'mb-dlg-note' }, 'Наружу смотрит только отдельный вход для телефона: он показывает проекты и принимает ответы на вопросы, но не даёт управлять компьютером.'),
    waysList, wayDetail);
  const waySection = el('section', { class: 'pa-sec' },
    el('h4', { id: 'pa-way-title' }, '1. Как телефон попадёт в Студию'), wayFold);
  let foldedFor = null;  // the phase the fold was last set for: the owner's own opening stays until the phase changes

  const labelInput = el('input', { id: 'mobile-device-label', name: 'label', type: 'text', autocomplete: 'off', maxlength: '60',
    placeholder: 'Например, мой телефон', required: true });
  const create = el('button', { class: 'primary', type: 'submit' }, 'Показать QR-код');
  const pairForm = el('form', { class: 'pa-pairform' },
    el('label', { for: 'mobile-device-label' }, 'Название телефона'), el('div', { class: 'pa-row' }, labelInput, create));
  const qrImage = el('img', { alt: 'QR-код для привязки телефона', width: '220', height: '220', class: 'pa-qr' });
  const shortCode = el('strong', { class: 'pa-short' });
  const expiry = el('p', { class: 'mb-dlg-note' });
  const qrSection = el('div', { class: 'pa-qrbox', hidden: true }, qrImage,
    el('div', { class: 'pa-qrtext' },
      el('p', {}, 'Отсканируйте QR камерой телефона и нажмите на телефоне «Привязать телефон».'),
      el('p', {}, 'Нет камеры или Студия уже поставлена на экран iPhone? Введите в ней код: ', shortCode),
      expiry,
      el('p', { class: 'mb-dlg-note' }, 'Затем сверьте шестизначный код на телефоне с кодом в списке ниже и подтвердите доступ.')));
  const pairStatus = el('p', { class: 'mb-dlg-note', role: 'status' });
  const devicesList = el('ul', { class: 'pa-devices' });
  const reload = el('button', { class: 'secondary', type: 'button' }, 'Обновить список');
  const pairSection = el('section', { class: 'pa-sec' },
    el('h4', {}, '2. Привязать телефон'), pairForm, qrSection, pairStatus,
    el('div', { class: 'pa-devhead' }, el('h4', {}, 'Привязанные телефоны'), reload), devicesList);

  const installSection = el('section', { class: 'pa-sec' },
    el('h4', {}, '3. Поставить Студию на экран телефона'),
    el('div', { class: 'pa-install' },
      el('div', {}, el('h5', {}, 'Android'),
        el('ol', {}, el('li', {}, 'Откройте Студию на телефоне в Chrome после привязки.'),
          el('li', {}, 'Нажмите «Установить» в подсказке Студии или в меню ⋮ выберите «Добавить на главный экран».'),
          el('li', {}, 'Значок BuildBible появится среди приложений; вход сохранится.'))),
      el('div', {}, el('h5', {}, 'iPhone и iPad'),
        el('ol', {}, el('li', {}, 'Откройте адрес Студии в Safari.'),
          el('li', {}, 'Нажмите «Поделиться» ⬆ и выберите «На экран „Домой“».'),
          el('li', {}, 'Откройте значок BuildBible: приложение на экране «Домой» не видит вход из Safari, поэтому введите в нём короткий код с этого окна и подтвердите телефон здесь.')))));

  const close = el('button', { class: 'secondary', type: 'button' }, 'Закрыть');
  const title = el('h3', { id: 'mobile-device-title', tabindex: '-1' }, 'Доступ с телефона');
  const dialog = el('dialog', { class: 'mb-dialog pa-dialog', 'aria-labelledby': 'mobile-device-title' },
    title,
    el('div', { class: 'pa-body' }, stateBox, waySection, pairSection, installSection),
    el('div', { class: 'mb-dlg-actions' }, close));
  document.body.append(dialog);
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });

  // ---- state -----------------------------------------------------------------------------------------
  let access = null;          // /api/remote-access, or null where this Studio has no switch (a public gateway)
  let chosen = null;          // the way picked in the list
  let expectedOrigin = null;  // the phone entrance's address: a QR must lead there and nowhere else
  let poll = null;
  const typed = {};           // what the owner typed in the fields of each way, kept while the window lives

  const WORDS = { off: 'Доступ с телефона выключен.', starting: 'Доступ включается…', on: 'Доступ включён', failed: 'Доступ остановился' };

  function renderState() {
    stateBox.className = 'pa-statebox';
    const parts = [];
    if (!access) {
      status.textContent = expectedOrigin ? `Вход для телефона: ${expectedOrigin}` : 'Вход для телефона выключен.';
      stateBox.replaceChildren(status);
      return;
    }
    const state = access.state || { phase: 'off' };
    stateBox.classList.add(`is-${state.phase}`);
    if (state.phase === 'on') {
      status.replaceChildren(document.createTextNode(`${WORDS.on}: `), el('a', { href: state.address, target: '_blank', rel: 'noopener' }, state.address));
      parts.push(el('button', { class: 'secondary', type: 'button', onclick: switchOff }, 'Выключить'));
    } else if (state.phase === 'starting') {
      status.textContent = state.message || WORDS.starting;
      parts.push(el('button', { class: 'secondary', type: 'button', onclick: switchOff }, 'Отменить'));
    } else if (state.phase === 'failed') {
      status.textContent = `${WORDS.failed}. ${state.message || ''}`;
    } else if (access.started_with) {
      status.textContent = `Вход для телефона задан при запуске Студии: ${access.started_with}`;
    } else {
      status.textContent = WORDS.off;
    }
    const auto = el('label', { class: 'mb-tick pa-auto' },
      el('input', { type: 'checkbox', checked: access.autostart, onchange: event => saveAutostart(event.target.checked) }),
      'Включать вместе со Студией');
    const row = el('div', { class: 'pa-staterow' }, status, ...parts);
    const children = [row];
    if (access.enabled || access.autostart) children.push(auto);
    if (state.phase === 'failed' && Array.isArray(access.output) && access.output.length) {
      children.push(el('details', { class: 'pa-output' }, el('summary', {}, 'Последние строки программ'),
        el('pre', {}, access.output.join('\n'))));
    }
    stateBox.replaceChildren(...children);
  }

  function fact(label, text) {
    return text ? el('p', { class: 'pa-fact' }, el('span', { class: 'pa-fact-k' }, label), ' ', text) : null;
  }

  function renderWays() {
    if (!access) { waySection.hidden = true; return; }
    waySection.hidden = false;
    const current = access.choice && access.choice.way;
    const live = access.enabled && ['on', 'starting'].includes(access.state && access.state.phase);
    const way = live && access.ways.find(w => w.id === current);
    waySummary.textContent = way ? `Способ: ${way.title}. Сменить способ` : '';
    waySummary.hidden = !way;  // while access is off the list is simply open
    if (foldedFor !== String(live)) { wayFold.open = !live; foldedFor = String(live); }
    if (!chosen) chosen = current || null;
    waysList.replaceChildren(...access.ways.map(way => {
      const picked = way.id === chosen;
      const mark = way.installed ? el('span', { class: 'pa-mark is-ok' }, way.needs_program ? '✓ стоит на компьютере' : '✓ ставить ничего не нужно')
        : el('span', { class: 'pa-mark' }, 'программа не найдена');
      return el('button', { type: 'button', role: 'radio', 'aria-checked': picked ? 'true' : 'false',
        class: 'pa-way' + (picked ? ' is-chosen' : '') + (way.id === current && access.enabled ? ' is-current' : ''),
        onclick: () => { chosen = way.id; renderWays(); } },
        el('span', { class: 'pa-way-head' }, el('strong', {}, way.title), mark),
        el('span', { class: 'pa-way-about' }, way.about),
        el('span', { class: 'pa-way-facts' }, [way.steady ? 'Адрес постоянный' : 'Адрес меняется', way.price.split('.')[0]].filter(t => t && t !== '—').join(' · ')));
    }));
    renderDetail();
  }

  function fill(text, values) {
    return String(text || '').replace(/\{([a-z_]+)\}/g, (all, name) => values[name] || `‹${name}›`);
  }

  function renderDetail() {
    const way = access && access.ways.find(w => w.id === chosen);
    if (!way) {
      wayDetail.replaceChildren(el('p', { class: 'mb-dlg-note' }, 'Выберите способ: под ним появится, что понадобится и сколько это стоит.'));
      return;
    }
    const values = typed[way.id] || (typed[way.id] = { ...((access.choice && access.choice.way === way.id && access.choice.fields) || {}) });
    const port = access.port ? String(access.port) : null;
    const fields = (way.fields || []).map(field => {
      const id = `pa-f-${way.id}-${field.id}`;
      const input = el('input', { id, type: 'text', autocomplete: 'off', spellcheck: 'false', placeholder: field.placeholder || '',
        value: values[field.id] || '', oninput: event => { values[field.id] = event.target.value.trim(); renderSetup(); } });
      return el('div', { class: 'pa-field' }, el('label', { for: id }, field.label), input,
        field.hint ? el('span', { class: 'mb-dlg-note' }, field.hint) : null);
    });
    const setup = el('div', { class: 'pa-setup' });
    function renderSetup() {
      if (!way.server_setup) return;
      setup.replaceChildren(el('p', {}, way.server_setup.about),
        el('pre', {}, fill(way.server_setup.text, { ...values, port: port || '' })));
    }
    renderSetup();
    const isOn = access.enabled && access.choice && access.choice.way === way.id && access.state.phase !== 'failed';
    const go = el('button', { class: 'primary', type: 'button', disabled: !way.installed || undefined,
      onclick: () => switchOn(way, values) }, isOn ? 'Включить заново' : 'Включить');
    const auto = el('input', { type: 'checkbox', id: 'pa-auto-new', checked: access.autostart });
    const site = way.site ? el('a', { href: way.site, target: '_blank', rel: 'noopener' }, 'страница программы') : null;
    const terms = way.terms ? el('a', { href: way.terms, target: '_blank', rel: 'noopener' }, 'условия на сайте автора') : null;
    wayDetail.replaceChildren(...[
      fact('Кто увидит адрес:', way.who_sees),
      fact('Адрес:', way.address),
      fact('Что поставить:', way.install),
      fact('На телефоне:', way.phone_needs),
      fact('Цена:', way.price),
      fact('Лицензия:', way.license),
      way.id === 'address-ready' && port ? fact('Вход для телефона на этом компьютере:', `http://127.0.0.1:${port}`) : null,
      (way.limits || []).length ? el('ul', { class: 'pa-limits' }, way.limits.map(text => el('li', {}, text))) : null,
      site || terms ? el('p', { class: 'pa-links' }, site, site && terms ? ' · ' : null, terms) : null,
      ...fields, setup,
      !way.installed ? el('p', { class: 'pa-warn' }, 'Программа для этого способа не найдена на компьютере. Поставьте её со страницы программы и откройте это окно снова.') : null,
      el('div', { class: 'pa-go' }, el('label', { class: 'mb-tick' }, auto, 'Включать вместе со Студией'), go),
    ].filter(Boolean));  // replaceChildren would write an absent part as the word «null»
  }

  // ---- devices ---------------------------------------------------------------------------------------
  function renderDevices(devices) {
    devicesList.replaceChildren();
    if (!Array.isArray(devices) || devices.length === 0) {
      devicesList.append(el('li', { class: 'mb-dlg-note' }, 'Пока нет привязанных телефонов.'));
      return false;
    }
    let waiting = false;
    for (const device of devices) {
      if (!device || typeof device.id !== 'string') continue;
      const when = new Date(device.created_at);
      const details = el('span', { class: 'mb-li-main' }, String(device.label || 'Телефон'),
        Number.isNaN(when.getTime()) ? '' : ` · ${when.toLocaleString('ru-RU')}`);
      const row = el('li', {}, details);
      if (device.verification) {
        waiting = true;
        details.append(` · код ${device.verification}`);
        const approve = el('button', { class: 'primary', type: 'button' }, 'Подтвердить доступ');
        approve.addEventListener('click', async () => {
          approve.disabled = true;
          try {
            await request(`/api/mobile-device/${encodeURIComponent(device.id)}/approve`, { method: 'POST' });
            qrSection.hidden = true;
            await refreshDevices();
            setPair('Телефон привязан.');
          } catch {
            approve.disabled = false;
            setPair('Не удалось подтвердить: запрос истёк. Покажите новый код.', true);
          }
        });
        row.append(approve);
      }
      const revoke = el('button', { class: 'secondary', type: 'button' }, 'Отвязать');
      revoke.addEventListener('click', async () => {
        if (!window.confirm(`Отвязать «${String(device.label || 'Телефон')}»? Он потеряет доступ к Студии.`)) return;
        revoke.disabled = true;
        try {
          await request(`/api/mobile-device/${encodeURIComponent(device.id)}`, { method: 'DELETE' });
          await refreshDevices();
        } catch {
          revoke.disabled = false;
          setPair('Не удалось отвязать телефон. Попробуйте ещё раз.', true);
        }
      });
      row.append(revoke);
      devicesList.append(row);
    }
    return waiting;
  }

  function setPair(message, error = false) {
    pairStatus.textContent = message;
    pairStatus.classList.toggle('pa-warn', error);
  }

  async function refreshDevices() {
    const state = await request('/api/mobile-device/status');
    expectedOrigin = state && state.enabled && typeof state.origin === 'string' ? new URL(state.origin).origin : null;
    pairForm.hidden = !expectedOrigin;
    if (!expectedOrigin) qrSection.hidden = true;
    if (!expectedOrigin && !pairStatus.textContent) setPair('Сначала включите доступ: QR-код ведёт на адрес, который даст выбранный способ.');
    if (expectedOrigin && pairStatus.textContent.startsWith('Сначала')) setPair('');
    return renderDevices(state && state.devices);
  }

  // ---- actions ---------------------------------------------------------------------------------------
  async function load() {
    try {
      access = await request('/api/remote-access');
    } catch (error) {
      if (error.status !== 404) throw error;
      access = null;
    }
    const waiting = await refreshDevices();
    renderState();
    // A field being typed in is not rebuilt under the cursor by the next poll.
    if (!wayDetail.contains(document.activeElement)) renderWays();
    schedule(waiting);
  }

  function schedule(waitingPhone) {
    clearTimeout(poll);
    const busy = access && access.state && access.state.phase === 'starting';
    if (dialog.open && (busy || waitingPhone || !qrSection.hidden)) {
      poll = setTimeout(() => load().catch(() => {}), busy ? 1000 : 3000);
    }
  }

  async function switchOn(way, values) {
    const auto = document.getElementById('pa-auto-new');
    const fields = {};
    for (const field of way.fields || []) fields[field.id] = values[field.id] || '';
    try {
      access = await post('/api/remote-access/enable', { way: way.id, fields, autostart: auto ? auto.checked : undefined });
      renderState();
      renderWays();
      schedule(false);
    } catch (error) {
      access = { ...access, state: { phase: 'failed', message: error.message } };
      renderState();
    }
  }

  async function switchOff() {
    try {
      access = await post('/api/remote-access/disable');
      await refreshDevices();
    } catch (error) {
      setPair(error.message, true);
    }
    renderState();
    renderWays();
  }

  async function saveAutostart(on) {
    try { access = await post('/api/remote-access/autostart', { on }); } catch { /* the box shows the saved value next time */ }
    renderState();
    renderDetail();
  }

  pairForm.addEventListener('submit', async event => {
    event.preventDefault();
    if (!pairForm.reportValidity()) return;
    const label = labelInput.value.trim();
    if (!label) { labelInput.focus(); return; }
    create.disabled = true;
    qrSection.hidden = true;
    setPair('Создаётся одноразовый код…');
    try {
      const pairing = await post('/api/mobile-device/pairings', { label });
      if (!pairing || typeof pairing.qr !== 'string' || !/^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(pairing.qr)) throw new Error('QR');
      const url = new URL(pairing.url, location.origin);
      if (url.origin !== expectedOrigin || url.pathname !== '/pair' || url.search || url.username || url.password || !url.hash) throw new Error('URL');
      qrImage.src = pairing.qr;
      shortCode.textContent = typeof pairing.short === 'string' ? pairing.short : '';
      const minutes = Math.ceil(Number(pairing.expires_in) / 60);
      expiry.textContent = Number.isFinite(minutes) && minutes > 0 ? `QR и код действуют ${minutes} мин и только один раз.` : 'Код одноразовый.';
      qrSection.hidden = false;
      setPair('');
      schedule(true);
    } catch {
      setPair('Не удалось создать код. Проверьте, что доступ включён, и попробуйте ещё раз.', true);
    } finally {
      create.disabled = false;
    }
  });

  reload.addEventListener('click', () => refreshDevices().then(renderState).catch(() => setPair('Не удалось загрузить список.', true)));
  dialog.addEventListener('close', () => clearTimeout(poll));

  async function open() {
    qrSection.hidden = true;
    labelInput.value = '';
    setPair('');
    if (!dialog.open) { dialog.showModal(); title.focus(); }
    try { await load(); } catch { setPair('Не удалось загрузить состояние. Обновите страницу Студии.', true); }
  }
  button.addEventListener('click', open);

  // The button is there wherever this Studio can switch access on or already has an entrance for phones.
  (async () => {
    let can = false;
    try { await request('/api/remote-access'); can = true; } catch {
      try { const state = await request('/api/mobile-device/status'); can = !!(state && state.enabled); } catch { can = false; }
    }
    button.hidden = !can;
    // «#phone» opens the window on a fresh page and in a Studio tab that is already open (only the address changes).
    const fromAddress = () => {
      if (!can || location.hash !== '#phone') return;
      history.replaceState(null, '', location.pathname + location.search);
      open();
    };
    window.addEventListener('hashchange', fromAddress);
    fromAddress();
  })();
})();
