// On a phone the Studio can sit on the home screen as an app. While it is opened in the browser, a strip at the foot
// of the page offers that: on Android with the browser's own install button, on iPhone with the steps in Safari.
(() => {
  'use strict';

  const HIDDEN = 'bb-phone-install-hidden';
  const standalone = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const apple = /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  let offer = null;
  let bar = null;

  const remembered = () => {
    try { return localStorage.getItem(HIDDEN) === '1'; } catch { return false; }
  };

  function hide(forGood) {
    if (bar) bar.remove();
    bar = null;
    if (forGood) try { localStorage.setItem(HIDDEN, '1'); } catch { /* private mode keeps nothing */ }
  }

  function button(text, cls, onClick) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = text;
    if (cls) b.className = cls;
    b.addEventListener('click', onClick);
    return b;
  }

  function render() {
    if (document.documentElement.dataset.mobileDevice !== 'true' || standalone() || remembered()) return hide(false);
    if (!bar) {
      bar = document.createElement('section');
      bar.className = 'pa-installbar';
      bar.setAttribute('aria-label', 'Студия на экране телефона');
      document.body.append(bar);
    }
    const text = document.createElement('p');
    const buttons = document.createElement('div');
    buttons.className = 'pa-installbtns';
    if (offer) {
      text.textContent = 'Поставьте Студию на экран телефона: она будет открываться как приложение, без строки адреса.';
      buttons.append(button('Установить', 'primary', async () => {
        const asked = offer;
        offer = null;
        asked.prompt();
        const choice = await asked.userChoice.catch(() => null);
        if (choice && choice.outcome === 'accepted') hide(true); else render();
      }));
    } else if (apple) {
      text.textContent = 'Чтобы Студия открывалась как приложение: нажмите «Поделиться» внизу Safari, затем '
        + '«На экран „Домой“». Приложение на iPhone входит отдельно от Safari: откройте его с экрана и введите '
        + 'короткий код из окна «Доступ с телефона» на ПК.';
    } else {
      text.textContent = 'Чтобы Студия открывалась как приложение, откройте меню браузера (⋮) и выберите '
        + '«Установить приложение» или «Добавить на главный экран».';
    }
    buttons.append(button('Скрыть', '', () => hide(true)));
    bar.replaceChildren(text, buttons);
  }

  addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    offer = event;
    render();
  });
  addEventListener('appinstalled', () => hide(true));
  matchMedia('(display-mode: standalone)').addEventListener?.('change', () => render());
  // studio.js marks the page as a phone's once it knows the session.
  new MutationObserver(render).observe(document.documentElement, { attributes: true, attributeFilter: ['data-mobile-device'] });
  render();
})();
