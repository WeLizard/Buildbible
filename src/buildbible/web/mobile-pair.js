// A phone that is not linked yet lands here. It is linked by the QR code from the Studio on the computer (the code
// rides in the address after #) or, in an app on an iPhone's home screen that cannot open the QR, by the short code
// shown under it. Either way the owner confirms the phone on the computer afterwards.
(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  const description = $('pair-description');
  const verify = $('pair-verify');
  const status = $('pair-status');
  const byLink = $('pair-by-link');
  const confirmButton = $('pair-confirm');
  const byShort = $('pair-by-short');
  const shortInput = $('pair-short');
  const appleTip = $('pair-apple');
  if (!description || !status || !byLink || !byShort) return;

  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const apple = /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

  const LOST = 'Студия на ПК сейчас не отвечает. Проверьте, что доступ с телефона включён, и попробуйте снова.';
  let code = '';
  const fragment = location.hash.slice(1);
  if (/^[A-Za-z0-9_-]{43}$/.test(fragment)) code = fragment;
  history.replaceState(null, '', `${location.pathname}${location.search}`);

  function askShort(message) {
    byLink.hidden = true;
    byShort.hidden = false;
    appleTip.hidden = !(apple && !standalone);
    status.textContent = message || '';
  }

  async function send(body) {
    const response = await fetch('/pair', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    if (response.ok) return null;
    const data = await response.json().catch(() => ({}));
    return typeof data.detail === 'string' ? data.detail : 'Привязка не удалась.';
  }

  async function waitForApproval() {
    const response = await fetch('/pair/status');
    if (!response.ok) throw new Error('Pairing unavailable');
    const data = await response.json();
    if (data.state === 'approved') {
      location.replace('/');
      return;
    }
    if (data.state === 'pending') {
      byLink.hidden = byShort.hidden = appleTip.hidden = true;
      description.textContent = 'Осталось подтвердить телефон на ПК. Код этого телефона:';
      verify.textContent = data.verification;
      verify.hidden = false;
      status.textContent = 'В Студии на ПК, в окне «Доступ с телефона», сверьте код и нажмите «Подтвердить доступ».';
      window.setTimeout(() => waitForApproval().catch(() => askShort(LOST)), 1800);
      return;
    }
    askShort();
  }

  byShort.addEventListener('submit', async event => {
    event.preventDefault();
    const short = shortInput.value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (short.length !== 8 || /[^A-HJ-NP-Z2-9]/.test(short)) {
      // Checked here so that a slip of the finger does not count as one of the five wrong tries.
      status.textContent = 'В коде восемь знаков, например ABCD-EFGH. Букв I и O и цифр 0 и 1 в нём не бывает.';
      shortInput.focus();
      return;
    }
    const submit = byShort.querySelector('button[type="submit"]');
    submit.disabled = true;
    status.textContent = 'Проверяем код…';
    try {
      const problem = await send({ short });
      if (problem) {
        status.textContent = problem;
        shortInput.select();
      } else {
        shortInput.value = '';
        await waitForApproval();
      }
    } catch {
      status.textContent = LOST;
    } finally {
      submit.disabled = false;
    }
  });

  confirmButton.addEventListener('click', async () => {
    if (!code) return;
    confirmButton.disabled = true;
    status.textContent = 'Привязываем телефон…';
    try {
      const problem = await send({ code });
      code = '';
      if (problem) askShort(problem + ' Или введите короткий код с ПК.');
      else await waitForApproval();
    } catch {
      code = '';
      askShort(LOST);
    }
  });

  if (code) {
    byLink.hidden = false;
  } else {
    waitForApproval().catch(() => askShort(LOST));
  }
})();
