// Font viewer: a font file is read into memory and shown through the FontFace API. Nothing is sent
// anywhere, nothing is installed. The file's bytes are given to FontFace directly (not through a
// blob: address), so the page works under the Studio's content security policy.
(function () {
  'use strict';

  const PRESETS = [
    ['Заголовок', 'ПОЛЯРНАЯ ЗВЕЗДА\nДальше только чудеса\nBuildBible 2026'],
    ['Интерфейс игры', 'НЕОН-СИТИ 2026\nЭтаж № 17 / Прибытие в 23:45'],
    ['Латиница', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ\nabcdefghijklmnopqrstuvwxyz\n0123456789'],
    ['Трудные знаки', 'Ёж, йод и подъём!\nЪЫЬ ъыь • Яя / Уу / Vv Ww\nТочка. Запятая, двоеточие: и ;'],
  ];
  const PROOFS = [
    ['Заглавная кириллица', 'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ'],
    ['Строчная кириллица', 'абвгдеёжзийклмнопрстуфхцчшщъыьэюя'],
    ['Латиница', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz'],
    ['Цифры и знаки', '0123456789 . , : ; ! ? № ₽ € $ «» — ½ × ÷'],
  ];
  const FAMILY = { A: 'BuildBiblePreviewA', B: 'BuildBiblePreviewB' };
  const MAX_BYTES = 60 * 1024 * 1024;

  const $ = id => document.getElementById(id);
  const state = { A: false, B: false, kern: true, tnum: false, ss02: false, compare: false, glow: false };
  const faces = { A: null, B: null };
  const sampleA = $('sampleA'), sampleB = $('sampleB');
  let text = PRESETS[0][1];

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    node.append(...children);
    return node;
  }

  const proofs = PROOFS.map(([name, value]) => {
    const box = el('div', { class: 'fv-proof is-empty' }, 'Выберите шрифт А');
    $('proofs').append(el('div', {}, el('div', { class: 'tp-muted fv-proof-name' }, name), box));
    return [box, value];
  });
  PRESETS.forEach(([name, value]) => {
    const button = el('button', { type: 'button' }, name);
    button.addEventListener('click', () => { text = value; if (state.A) sampleA.textContent = value; apply(); });
    $('presets').append(button);
  });

  function apply() {
    const size = $('fontSize').value, tracking = $('tracking').value, leading = $('lineHeight').value;
    $('fontSizeVal').textContent = size + 'px';
    $('trackingVal').textContent = tracking + 'px';
    $('lineHeightVal').textContent = leading;
    const body = document.body.style;
    body.setProperty('--sample-bg', $('bg').value);
    body.setProperty('--sample-ink', $('fg').value);
    body.setProperty('--glow-color', $('glowColor').value);
    const features = `"kern" ${state.kern ? 1 : 0}, "tnum" ${state.tnum ? 1 : 0}, "ss02" ${state.ss02 ? 1 : 0}`;
    for (const node of [sampleA, sampleB]) {
      node.style.fontSize = size + 'px';
      node.style.letterSpacing = tracking + 'px';
      node.style.lineHeight = leading;
      node.style.fontFeatureSettings = features;
    }
    for (const [node] of proofs) {
      node.style.fontSize = Math.max(21, Math.round(size * 0.58)) + 'px';
      node.style.letterSpacing = tracking + 'px';
      node.style.lineHeight = leading;
      node.style.fontFeatureSettings = features;
    }
    document.body.classList.toggle('fv-glow', state.glow);
    $('compareBox').classList.toggle('tp-hidden', !state.compare);
    if (state.compare && state.B) sampleB.textContent = text;
  }

  function toggle(id) {
    const button = $(id);
    button.addEventListener('click', () => {
      state[id] = !state[id];
      button.classList.toggle('tp-on', state[id]);
      button.setAttribute('aria-pressed', String(state[id]));
      apply();
    });
  }
  ['glow', 'kern', 'tnum', 'ss02', 'compare'].forEach(toggle);
  ['fontSize', 'tracking', 'lineHeight', 'bg', 'fg', 'glowColor'].forEach(id => $(id).addEventListener('input', apply));
  sampleA.addEventListener('input', () => { text = sampleA.innerText; if (state.compare && state.B) sampleB.textContent = text; });

  async function load(file, which) {
    const status = $('status' + which);
    status.className = 'tp-muted';
    status.textContent = 'Читаю файл…';
    try {
      if (file.size > MAX_BYTES) throw new Error('файл больше 60 МБ');
      const face = new FontFace(FAMILY[which], await file.arrayBuffer());
      await face.load();
      if (faces[which]) document.fonts.delete(faces[which]);
      document.fonts.add(face);
      faces[which] = face;
      state[which] = true;
      status.className = 'tp-muted tp-ok';
      status.textContent = '✓ ' + file.name;
      const sample = which === 'A' ? sampleA : sampleB;
      sample.classList.remove('is-empty');
      sample.textContent = text;
      $('title' + which).textContent = `Образец ${which === 'A' ? 'А' : 'Б'} · ${file.name}`;
      if (which === 'A') {
        sampleA.setAttribute('contenteditable', 'true');
        for (const [node, value] of proofs) { node.textContent = value; node.classList.remove('is-empty'); }
      } else if (!state.compare) {
        state.compare = true;
        $('compare').classList.add('tp-on');
        $('compare').setAttribute('aria-pressed', 'true');
      }
      apply();
    } catch (err) {
      status.className = 'tp-muted tp-bad';
      status.textContent = file.size > MAX_BYTES ? 'Файл больше 60 МБ: такой шрифт здесь не открыть.'
        : `«${file.name}» не открылся как шрифт: это другой формат или файл повреждён.`;
      status.title = String(err.message || err);
    }
  }

  for (const which of ['A', 'B']) {
    const input = $('file' + which), drop = $('drop' + which);
    input.addEventListener('change', () => { if (input.files.length) load(input.files[0], which); });
    drop.addEventListener('dragover', ev => { ev.preventDefault(); drop.classList.add('is-over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('is-over'));
    drop.addEventListener('drop', ev => {
      ev.preventDefault();
      drop.classList.remove('is-over');
      if (ev.dataTransfer.files.length) load(ev.dataTransfer.files[0], which);
    });
  }

  apply();
})();
