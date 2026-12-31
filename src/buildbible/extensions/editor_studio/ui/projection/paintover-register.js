export function wirePaintoverRegistration({ $, getFrame, getPaintover, fail, status }) {
  const dialog = $('#registerDialog');
  const input = $('#registerFile');
  const preview = $('#registerPreview');
  const apply = $('#registerApply');
  const back = $('#registerUndo');
  const compact = $('#registerCompact');
  const readout = $('#registerReadout');
  const overlay = $('#registerOverlay');
  const faces = {
    source: $('#registerSource'),
    target: $('#registerTarget'),
  };
  let session;

  function clearPreview() {
    if (session.previewUrl) URL.revokeObjectURL(session.previewUrl);
    session.previewUrl = null;
    overlay.hidden = true;
    overlay.removeAttribute('src');
  }

  function update() {
    const { pairs, pending, busy, previewUrl } = session;
    preview.disabled = busy || pending !== null || pairs.length < 2;
    apply.disabled = busy || !previewUrl;
    back.disabled = busy || (!pairs.length && pending === null);
    compact.disabled = busy;
    for (const [side, face] of Object.entries(faces)) {
      face.querySelectorAll('.register-mark').forEach(mark => mark.remove());
      const points = pairs.map(pair => pair[side]);
      if (side === 'source' && pending !== null) points.push(pending);
      points.forEach(([x, y], index) => {
        const marker = document.createElement('span');
        marker.className = 'register-mark';
        marker.textContent = String(index + 1);
        marker.style.left = (100 * x) + '%';
        marker.style.top = (100 * y) + '%';
        marker.setAttribute('aria-hidden', 'true');
        face.append(marker);
      });
    }
    if (!busy && !previewUrl) {
      readout.textContent = pairs.length === 4 ? 'Три ориентира и одна контрольная пара.'
        : pending !== null ? 'Укажи соответствующую точку на модели.'
        : 'Выбери точку на текстуре. Готовых пар: ' + pairs.length + '.';
    }
  }

  function pick(side, x, y) {
    if (session.busy || session.pairs.length === 4) return;
    if (side === 'source') session.pending = [x, y];
    else if (session.pending !== null) {
      session.pairs.push({ source: session.pending, target: [x,y] });
      session.pending = null;
    } else return;
    clearPreview();
    update();
  }

  for (const [side, face] of Object.entries(faces)) {
    face.addEventListener('click', event => {
      const bounds = face.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      pick(side, (event.clientX-bounds.left)/bounds.width, (event.clientY-bounds.top)/bounds.height);
    });
  }
  const coordinates = $('#registerCoordinates');
  coordinates.addEventListener('submit', event => {
    event.preventDefault();
    const fields = coordinates.elements;
    pick(fields.namedItem('side').value, fields.namedItem('x').valueAsNumber / 100,
         fields.namedItem('y').valueAsNumber / 100);
  });

  $('#paintoverRegister').addEventListener('click', () => {
    const frame = getFrame();
    if (!frame || getPaintover().current()?.id !== frame.id)
      return fail(new Error('Сначала нажми «Снять для правки».'));
    input.click();
  });
  input.addEventListener('change', () => {
    const file = input.files[0];
    input.value = '';
    if (!file) return;
    const frame = getFrame();
    if (!frame || getPaintover().current()?.id !== frame.id)
      return fail(new Error('Кадр изменился. Сними его ещё раз.'));
    session = {
      frame, file, pairs: [], pending: null, busy: false, previewUrl: null,
      source: URL.createObjectURL(file), target: URL.createObjectURL(frame.albedo),
    };
    faces.source.querySelector('img').src = session.source;
    faces.target.querySelector('img').src = session.target;
    compact.checked = false;
    update();
    dialog.showModal();
  });
  dialog.addEventListener('cancel', event => {
    if (session?.busy) event.preventDefault();
  });
  dialog.addEventListener('close', () => {
    clearPreview();
    for (const side of Object.keys(faces)) {
      faces[side].querySelector('img').removeAttribute('src');
      URL.revokeObjectURL(session[side]);
    }
    session = null;
  });
  back.addEventListener('click', () => {
    if (session.pending !== null) session.pending = null;
    else session.pairs.pop();
    clearPreview();
    update();
  });
  compact.addEventListener('change', () => {
    clearPreview();
    update();
  });

  async function run(previewOnly) {
    const { frame, file, pairs } = session;
    if (session.busy || pairs.length < 2 || session.pending !== null) return;
    if (!previewOnly && !session.previewUrl) return;
    if (previewOnly) clearPreview();
    const close = $('#registerClose');
    close.disabled = session.busy = true;
    update();
    readout.textContent = 'Готовлю проекцию…';
    try {
      const result = await getPaintover().importImage(frame.id, file, {
        name: 'Проекция по ориентирам',
        points: pairs.slice(0,3),
        checkpoints: pairs.length === 4 ? pairs.slice(3) : undefined,
        registrationTolerance: Math.min(32, Math.max(6, frame.size/128)),
        minRegistrationScale: compact.checked ? .20 : undefined,
        allowRectangularSource: true, previewOnly,
      });
      if (!previewOnly) {
        dialog.close();
        status('Совмещённая текстура добавлена отдельным слоем.');
        return;
      }
      session.previewUrl = URL.createObjectURL(result.preparedFrame);
      overlay.src = session.previewUrl;
      overlay.hidden = false;
      readout.textContent = 'Покрытие маски: ' + (100*result.sourceCoverage.coverage).toFixed(1) + '%'
        + (result.registration ? ' · контроль: ' + result.registration.maxErrorPixels.toFixed(2) + ' px' : '');
    } catch (error) {
      clearPreview();
      session.busy = false;
      update();
      readout.textContent = error.message;
      return;
    } finally {
      close.disabled = false;
      if (session && session.busy) {
        session.busy = false;
        update();
      }
    }
  }
  preview.addEventListener('click', () => run(true));
  apply.addEventListener('click', () => run(false));
}
