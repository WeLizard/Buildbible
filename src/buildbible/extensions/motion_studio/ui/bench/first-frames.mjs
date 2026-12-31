// First frames a project keeps for its picture → video steps: one table in the project, read as it is.
//
// The table (a JSON file in the project; its path is a setting of the workplace) names looks. A look is a set
// of first frames of one subject: a picture for each camera view and variant (for a character: barefoot, in
// heels), the ratio all of them share, and sentences that tell the video generator what is in the frame.
//
//   looks.<look>: dir, ratio "3:4", images.<view>.<variant> (a file under dir), text, title?,
//                 variant_text.<variant>, variant_replace.<variant> [[from, to]], replace [[from, to]],
//                 variant_label?, variant_titles?
//   look_default, views.<view> (the camera sentence), view_titles?, view_default, views_need_why [view],
//   view_pair: text with {left} and {right}, names.<view> — two views of one subject side by side in one frame.
//   view_angles.<view>: {deg: [min, max], near?: "right"|"left"} — the turn of the subject the view's sentence
//                 promises, and which side of it is nearer to the camera;
//   looks.<look>.angles.<view>.<variant>: {deg, near} — the turn measured on that frame. A generator keeps the
//                 angle of its first frame, not the one the text names: a frame that does not show what its view
//                 promises is refused; a frame never measured is shown as not checked.
//
// A table written before these names had shoes_* for variant_* and hair_replace for replace; both are read.
// Nothing here knows a project: views, variants and sentences all come from the table.

const VIEW_TITLES = {
  front: 'спереди', back: 'сзади', q34r: '¾ справа', q34l: '¾ слева',
  profile_r: 'профиль справа', profile_l: 'профиль слева', left: 'слева', right: 'справа', side: 'сбоку',
};

function pairsOf(value) {
  return Array.isArray(value)
    ? value.filter(p => Array.isArray(p) && p.length === 2 && typeof p[0] === 'string' && typeof p[1] === 'string')
    : [];
}

function parseRatio(text) {
  const m = /^\s*(\d+)\s*:\s*(\d+)\s*$/.exec(String(text || ''));
  return m && Number(m[1]) > 0 && Number(m[2]) > 0 ? [Number(m[1]), Number(m[2])] : null;
}

// The table as the workplace uses it; an error says what is wrong with the file.
export function readCatalog(data) {
  if (!data || typeof data !== 'object' || !data.looks || typeof data.looks !== 'object') {
    throw new Error('в файле нет раздела looks');
  }
  const views = data.views && typeof data.views === 'object' ? data.views : {};
  const looks = [];
  for (const [id, raw] of Object.entries(data.looks)) {
    if (!raw || typeof raw !== 'object' || !raw.images || typeof raw.images !== 'object') continue;
    const variantText = raw.variant_text || raw.shoes_text || {};
    const variantReplace = raw.variant_replace || raw.shoes_replace || {};
    const images = {};
    const variants = [];
    for (const [view, byVariant] of Object.entries(raw.images)) {
      if (!byVariant || typeof byVariant !== 'object') continue;
      images[view] = {};
      for (const [variant, file] of Object.entries(byVariant)) {
        if (typeof file !== 'string' || !file) continue;
        images[view][variant] = file;
        if (!variants.includes(variant)) variants.push(variant);
      }
    }
    for (const variant of Object.keys(variantText)) if (!variants.includes(variant)) variants.push(variant);
    looks.push({
      id,
      title: String(raw.title || id),
      dir: String(raw.dir || '').replace(/\\/g, '/').replace(/\/+$/, ''),
      ratio: parseRatio(raw.ratio),
      text: String(raw.text || ''),
      images,
      variants,
      variantLabel: String(raw.variant_label || (raw.shoes_text ? 'Обувь' : 'Вариант')),
      variantTitles: raw.variant_titles && typeof raw.variant_titles === 'object' ? raw.variant_titles : {},
      variantText: typeof variantText === 'object' ? variantText : {},
      variantReplace: typeof variantReplace === 'object' ? variantReplace : {},
      replace: pairsOf(raw.replace || raw.hair_replace),
      angles: raw.angles && typeof raw.angles === 'object' ? raw.angles : {},
    });
  }
  if (!looks.length) throw new Error('в разделе looks нет ни одного образа с кадрами');
  const viewIds = Object.keys(views);
  for (const look of looks) for (const v of Object.keys(look.images)) if (!viewIds.includes(v)) viewIds.push(v);
  const pair = data.view_pair && typeof data.view_pair.text === 'string' ? data.view_pair : null;
  return {
    looks,
    lookDefault: looks.some(l => l.id === data.look_default) ? data.look_default : looks[0].id,
    views,
    viewIds,
    viewTitles: { ...VIEW_TITLES, ...(data.view_titles && typeof data.view_titles === 'object' ? data.view_titles : {}) },
    viewDefault: viewIds.includes(data.view_default) ? data.view_default : viewIds[0],
    needWhy: new Set(Array.isArray(data.views_need_why) ? data.views_need_why : []),
    viewAngles: data.view_angles && typeof data.view_angles === 'object' ? data.view_angles : {},
    pair,
  };
}

export function viewTitle(cat, view) {
  return String(cat.viewTitles[view] || view);
}

export function variantTitle(look, variant) {
  return String(look.variantTitles[variant] || variant);
}

const SIDE = { right: 'правый', left: 'левый' };

export function angleText(measured) {
  if (!measured || typeof measured.deg !== 'number') return '';
  return `${measured.deg}°${SIDE[measured.near] ? `, ближе ${SIDE[measured.near]} бок` : ''}`;
}

// Does the frame show the turn its view promises? ok, bad (with the reason) or unchecked (nothing to compare).
export function angleCheck(cat, look, view, variant) {
  const promise = cat.viewAngles[view];
  const measured = look.angles?.[view]?.[variant];
  if (!promise || !Array.isArray(promise.deg) || promise.deg.length !== 2) {
    return { state: 'unchecked', why: 'вид не обещает угла', measured: measured || null };
  }
  if (!measured || typeof measured.deg !== 'number') {
    return { state: 'unchecked', why: 'угол кадра не измерен', measured: null };
  }
  const [lo, hi] = promise.deg;
  if (measured.deg < lo || measured.deg > hi) {
    return { state: 'bad', why: `кадр повёрнут на ${measured.deg}°, а вид обещает ${lo}–${hi}°`, measured };
  }
  if (promise.near && measured.near !== promise.near) {
    const got = SIDE[measured.near] ? `ближе ${SIDE[measured.near]} бок` : 'ни один бок не ближе';
    return { state: 'bad', why: `${got}, а вид обещает ближе ${SIDE[promise.near] || promise.near} бок`, measured };
  }
  return { state: 'ok', why: '', measured };
}

// The choice of a slot made whole against the table: a look, a variant and one view or two (a pair).
export function normalizeChoice(cat, choice) {
  const look = cat.looks.find(l => l.id === choice?.look) || cat.looks.find(l => l.id === cat.lookDefault);
  const variant = look.variants.includes(choice?.variant) ? choice.variant : look.variants[0];
  let views = Array.isArray(choice?.views) ? choice.views.filter(v => cat.viewIds.includes(v)).slice(0, 2) : [];
  if (!views.length) views = [cat.viewDefault];
  if (views.length === 2 && !cat.pair) views = views.slice(0, 1);
  return { look: look.id, variant, views };
}

// What in a saved choice the table no longer has (a renamed look, view or variant): the run must not guess.
export function staleChoice(cat, choice) {
  const look = cat.looks.find(l => l.id === choice?.look);
  if (choice?.look && !look) return `образа «${choice.look}» в таблице больше нет`;
  if (choice?.variant && look && !look.variants.includes(choice.variant)) {
    return `варианта «${choice.variant}» у образа «${look.title}» больше нет`;
  }
  const lost = (Array.isArray(choice?.views) ? choice.views : []).filter(v => v && !cat.viewIds.includes(v));
  if (lost.length) return `вида ${lost.join(', ')} в таблице больше нет`;
  if (Array.isArray(choice?.views) && choice.views.length === 2 && !cat.pair) return 'в таблице нет текста для двух видов рядом';
  return '';
}

// What the choice needs from the project: files, the missing ones named, the shape of the frame it gives.
export function resolveChoice(cat, choice) {
  const c = normalizeChoice(cat, choice);
  const look = cat.looks.find(l => l.id === c.look);
  const files = [];
  const missing = [];
  const wrongAngle = [];  // [{ view, why }]: the frame is there but shows another turn than its view promises
  for (const view of c.views) {
    const file = look.images[view]?.[c.variant];
    if (file) files.push(look.dir ? `${look.dir}/${file}` : file);
    else missing.push(view);
    const check = file ? angleCheck(cat, look, view, c.variant) : null;
    if (check?.state === 'bad') wrongAngle.push({ view, why: check.why });
  }
  let shape = null;
  if (look.ratio) {
    const w = look.ratio[0] * c.views.length;
    const gcd = (a, b) => (b ? gcd(b, a % b) : a);
    const g = gcd(w, look.ratio[1]);
    shape = [w / g, look.ratio[1] / g];
  }
  return { ...c, lookObj: look, files, missing, wrongAngle, shape };
}

// The sentences the video generator gets before the motion: what is in the frame, the variant, the camera.
export function frameSentences(cat, resolved) {
  const look = resolved.lookObj;
  let camera = '';
  if (resolved.views.length === 2 && cat.pair) {
    const names = cat.pair.names || {};
    const [left, right] = resolved.views;
    camera = cat.pair.text.replace('{left}', names[left] || viewTitle(cat, left))
      .replace('{right}', names[right] || viewTitle(cat, right));
  } else {
    camera = String(cat.views[resolved.views[0]] || '');
  }
  return [look.text, String(look.variantText[resolved.variant] || ''), camera]
    .map(s => s.trim()).filter(Boolean).join(' ');
}

// The look's own replacements (its hair, its variant's sounds) over the whole text the slot sends.
export function applyReplacements(resolved, text) {
  let out = String(text || '');
  const look = resolved.lookObj;
  for (const [from, to] of [...look.replace, ...pairsOf(look.variantReplace[resolved.variant])]) {
    out = out.split(from).join(to);
  }
  return out;
}

// Two (or more) pictures side by side at one height: a frame with several views of one subject.
export async function glueSideBySide(urls, quality = 0.95) {
  const images = await Promise.all(urls.map(url => new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`кадр не загрузился: ${decodeURIComponent(url.split('path=')[1] || url)}`));
    img.src = url;
  })));
  const height = Math.max(...images.map(i => i.naturalHeight));
  const widths = images.map(i => Math.round(i.naturalWidth * height / i.naturalHeight));
  const canvas = document.createElement('canvas');
  canvas.width = widths.reduce((a, b) => a + b, 0);
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ffffff';  // JPEG has no transparency: a cut-out picture keeps a white ground, not black
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  let x = 0;
  images.forEach((img, i) => {
    ctx.drawImage(img, x, 0, widths[i], height);
    x += widths[i];
  });
  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', quality));
  if (!blob) throw new Error('не удалось склеить кадры');
  return { blob, width: canvas.width, height };
}
