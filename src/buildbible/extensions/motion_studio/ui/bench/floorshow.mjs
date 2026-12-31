// The floor on the screen: it stands as in the clip, goes along with the figure, or runs under one that stays before the
// camera. A foot leaves its print on it, so a person sees where the two part, sets the speed of the floor until they
// go together and keeps it: that is the speed of the clip. Beside the figure lies a ruler with the way it has gone.
// How the floor goes is counted in floor.mjs; the bench owns the scene and the time.
import { clipKey, feetTo, floorUnder, MOST, rateFor, saidSpeed, setSpeed, tempoTo } from './floor.mjs';

const WAYS = [['', 'как в клипе', 'Пол стоит. Клип с путём уводит персонажа, клип без пути играет на одном месте'],
  ['still', 'на месте', 'Персонаж стоит перед камерой, пол не движется: видны только сами движения'],
  ['goes', 'едет', 'Пол едет под ногами со скоростью клипа. Стопа оставляет след: видно, где она проскальзывает']];
const FADES = 0.9;       // seconds a print is seen after the foot has left it
const PRINTS = 14;
const GOOD = 0x6fd3dc, LOOSE = 0xf6b64c, BAD = 0xff6b5e;
const num = (v, d = 1) => Number(v).toFixed(d).replace('.', ',');
/** The step of the numbers on the ruler: about half of the figure and round. */
const stepFor = h => [0.05, 0.1, 0.2, 0.5, 1, 2, 5].find(v => v >= 0.5 * h) || 10;

/** Where a foot trod, on a floor that goes. */
class Prints {
  constructor(T, h) {
    this.group = new T.Group(); this.h = h; this.pool = [];
    this.fill = new T.CircleGeometry(1, 28).rotateX(-Math.PI / 2); this.rim = new T.RingGeometry(0.86, 1, 36).rotateX(-Math.PI / 2);
    for (let k = 0; k < PRINTS; k += 1) {
      const paint = () => new T.MeshBasicMaterial({ transparent: true, depthWrite: false, toneMapped: false }), one = new T.Group();
      one.add(new T.Mesh(this.fill, paint()), new T.Mesh(this.rim, paint()));
      one.children.forEach(o => { o.renderOrder = 1; });
      this.pool.push(one); this.group.add(one);
    }
  }
  /** list: [{ x, z, sole, tone, clear }] — the place of the print now, how it lies, its colour and how well it is seen. */
  show(list) {
    this.pool.forEach((one, k) => {
      const p = list[k];
      one.visible = Boolean(p);
      if (!p) return;
      const [ax, az, bx, bz] = p.sole, dx = bx - ax, dz = bz - az, far = Math.hypot(dx, dz), long = Math.max(1.85 * far, 0.11 * this.h);
      one.position.set(p.x + ax + dx * 0.55, 0.002 * this.h, p.z + az + dz * 0.55);
      one.rotation.y = far > 1e-4 ? Math.atan2(dx, dz) : 0;
      one.scale.set(long * 0.21, 1, long / 2);
      one.children.forEach((o, i) => { o.material.color.setHex(p.tone); o.material.opacity = p.clear * (i ? 0.95 : 0.26); });
    });
  }
  dispose() { this.group.removeFromParent(); this.fill.dispose(); this.rim.dispose(); this.pool.forEach(one => one.children.forEach(o => o.material.dispose())); }
}

/** Words that stand in the scene and are drawn again only when they change. */
class Sign {
  constructor(T, high, ink, size) {
    const c = document.createElement('canvas'); c.width = 320; c.height = 96;
    Object.assign(this, { c, ink, size, text: null, map: new T.CanvasTexture(c) });
    this.map.colorSpace = T.SRGBColorSpace;
    this.body = new T.Sprite(new T.SpriteMaterial({ map: this.map, transparent: true, depthWrite: false, toneMapped: false }));
    this.body.scale.set(high * c.width / c.height, high, 1); this.body.renderOrder = 3;
  }
  say(text) {
    if (text === this.text) return;
    this.text = text;
    const { c } = this, g = c.getContext('2d');
    g.clearRect(0, 0, c.width, c.height);
    g.font = `600 ${this.size}px "Segoe UI", system-ui, sans-serif`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.lineJoin = 'round';
    g.lineWidth = 12; g.strokeStyle = 'rgba(13, 21, 27, .82)'; g.strokeText(text, c.width / 2, c.height / 2);
    g.fillStyle = this.ink; g.fillText(text, c.width / 2, c.height / 2);
    this.map.needsUpdate = true;
  }
  dispose() { this.map.dispose(); this.body.material.dispose(); }
}

/** A tape on the floor along the way of the figure: ten marks to a number, and where the figure is on it. */
class Ruler {
  constructor(T, h) {
    this.T = T; this.h = h; this.step = stepFor(h); this.wide = 0.07 * h; this.group = new T.Group(); this.side = 1;
    const c = document.createElement('canvas'), g = c.getContext('2d'); c.width = 1024; c.height = 64;
    g.fillStyle = 'rgba(17, 26, 33, .62)'; g.fillRect(0, 0, c.width, c.height);
    for (let k = 0; k <= 10; k += 1) { const tall = k % 10 === 0 ? 64 : k === 5 ? 40 : 22, x = k * c.width / 10, w = k % 10 === 0 ? 14 : 7; g.fillStyle = k % 10 === 0 ? '#f0b24a' : 'rgba(226, 238, 244, .92)'; g.fillRect(x - w / 2, 0, w, tall); }
    this.map = new T.CanvasTexture(c); this.map.colorSpace = T.SRGBColorSpace; this.map.wrapS = T.RepeatWrapping; this.map.anisotropy = 8;
    const flat = new T.PlaneGeometry(1, 1, 8, 1).rotateX(-Math.PI / 2), at = flat.attributes.position;  // it melts away at both ends
    flat.setAttribute('color', new T.BufferAttribute(Float32Array.from({ length: at.count * 4 }, (_, i) => (i % 4 < 3 ? 1 : Math.min(1, (0.5 - Math.abs(at.getX(i >> 2))) * 5))), 4));
    this.tape = new T.Mesh(flat, new T.MeshBasicMaterial({ map: this.map, vertexColors: true, transparent: true, depthWrite: false, toneMapped: false, side: T.DoubleSide }));
    this.mark = new T.Mesh(new T.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), new T.MeshBasicMaterial({ color: 0xf6b64c, transparent: true, depthWrite: false, toneMapped: false, side: T.DoubleSide }));
    this.tape.renderOrder = 1; this.mark.renderOrder = 2; this.mark.scale.set(0.012 * h, 1, 1.7 * this.wide);
    this.line = new T.Group(); this.line.add(this.tape, this.mark);
    this.now = new Sign(T, 0.115 * h, '#ffd38a', 60);
    this.signs = Array.from({ length: 9 }, () => new Sign(T, 0.09 * h, '#e8f2f6', 54));
    this.group.add(this.line, this.now.body, ...this.signs.map(s => s.body));
  }
  /** `at` — where the figure is, [x, z], `ahead` — where it goes, `gone` — metres it has gone, `eye` — the camera. */
  show(at, ahead, gone, eye) {
    const { h, step } = this, across = [ahead[1], -ahead[0]], seen = (eye.x - at[0]) * across[0] + (eye.z - at[1]) * across[1];
    if (Math.abs(seen) > 0.12 * Math.hypot(eye.x - at[0], eye.z - at[1])) this.side = Math.sign(seen);  // on the side of the camera, and it does not flicker from one to the other
    const off = 0.4 * h * this.side, half = 1.9 * h, from = Math.max(-0.04 * h, gone - half), to = gone + half, place = u => [at[0] + ahead[0] * (u - gone) + across[0] * off, at[1] + ahead[1] * (u - gone) + across[1] * off];
    const mid = place((from + to) / 2), turn = Math.atan2(-ahead[1], ahead[0]) + (this.side > 0 ? 0 : Math.PI), way = this.side > 0 ? 1 : -1;
    this.line.rotation.y = turn; this.line.position.set(...[mid[0], 0.0015 * h, mid[1]]);
    this.tape.scale.set(to - from, 1, this.wide);
    // the marks go with the floor; on the other side the tape is turned round, so that they always look at the figure
    this.map.repeat.set((to - from) / step * way, 1); this.map.offset.x = (((way > 0 ? from : to) / step * 1) % 1 + 1) % 1;
    this.mark.position.x = (gone - (from + to) / 2) * way;
    const own = place(gone), words = (v, d) => `${num(v, d)} м`;
    this.now.say(words(gone, gone < 100 ? (step < 0.5 ? 2 : 1) : 0)); this.now.body.position.set(own[0] + across[0] * 0.1 * h * this.side, 0.1 * h, own[1] + across[1] * 0.1 * h * this.side);
    let k = Math.max(0, Math.ceil(from / step));
    for (const s of this.signs) {
      const u = k * step, [x, z] = place(u);
      s.body.visible = u < to - 0.15 * half;
      if (s.body.visible) { s.say(words(u, step >= 1 ? 0 : step < 0.1 ? 2 : 1)); s.body.position.set(x, 0.052 * h, z); s.body.material.opacity = Math.min(1, Math.max(0, Math.abs(u - gone) / (0.22 * h) - 0.5), (half - Math.abs(u - gone)) / (0.35 * half)); }  // it gives way to the number of the figure
      k += 1;
    }
  }
  dispose() { this.group.removeFromParent(); [this.tape, this.mark].forEach(o => { o.geometry.dispose(); o.material.dispose(); }); this.map.dispose(); [this.now, ...this.signs].forEach(s => s.dispose()); }
}

/**
 * ctx: { env, el, setChildren, press, toast, bench: B, three, stage(), host (the panel under the figure), duration(), apart() — something
 * else than one clip is on the stage, busy() — the figure is tried in the wind, changed(), kept(key) — the speed kept for a clip,
 * keep(key, speed, here) — it is kept now, written(key) — which writing of the file he looks at, keepLook(), repaint(), layout() }
 */
export function mountFloor(ctx) {
  const { env, el, setChildren, press, toast, bench: B, stage, host } = ctx;
  // `past`, `gone`: how far the rounds before this one have carried it — the floor and the count go on when the clip begins again
  const F = { under: null, of: null, clip: 0, trial: 0, past: [0, 0], gone: 0, prints: null, ruler: null, perf: null, laid: false, top: 0, saving: false, told: '' };

  /** What the floor does under the clip on the screen; null while there is nothing to stand on it. */
  function under() {
    if (!B.looked || !B.sources.base || B.watch || ctx.apart() || !B.route) return null;
    const [from, to] = B.range || [0, ctx.duration()], now = [B.grounds, from, to, F.trial];
    if (F.of && now.every((x, i) => x === F.of[i])) return F.under;
    const was = F.under, goesOn = was && F.clip === B.turn && from === F.of[1] && to === F.of[2];
    F.under = floorUnder(B, { from, to, speed: F.trial });
    // another speed begins from here: what has been gone stays behind it
    if (goesOn && F.under) { const a = was.way(B.t), b = F.under.way(B.t); F.past = F.past.map((v, c) => v + a[c] - b[c]); F.gone += was.gone(B.t) - F.under.gone(B.t); } else { F.past = [0, 0]; F.gone = 0; }
    if (F.clip !== B.turn || !F.top) F.top = F.under ? Math.min(MOST, Math.max(2, Math.ceil(5 * Math.max(F.under.tells, F.under.speed)) / 2)) : 0;
    Object.assign(F, { of: now, clip: B.turn });
    tell();
    return F.under;
  }

  const still = () => ctx.busy();  // the figure is tried in the wind: it is not at its place of the clip
  const on = () => (B.ground && !still() ? under() : null);
  const rules = u => Boolean(B.ruler && u && !still() && (B.ground === 'goes' || !B.ground && !u.stays));

  /** Where the camera looks: at the figure, and not at the sway of its hips. null — the floor says nothing of it. */
  function place() { const u = on(); return u ? u.place(B.t) : null; }

  /** The clip begins again. */
  function round() { const u = F.under; if (u) { F.past = F.past.map((v, c) => v + u.round[c]); F.gone += u.lap; } }
  function begin() { F.past = [0, 0]; F.gone = 0; }

  function take(kind, Of) {
    if (F.perf !== B.perf) drop();
    F.perf = B.perf;
    if (!F[kind]) { F[kind] = new Of(ctx.three, B.perf.height); stage().slots[0].helpers.add(F[kind].group); }
    F[kind].group.visible = true;
    return F[kind];
  }
  function drop() { for (const k of ['prints', 'ruler']) { F[k]?.dispose(); F[k] = null; } F.perf = null; }

  /** The figure stands in the pose of the moment already. */
  function draw() {
    const u = on() || (B.ruler ? under() : null), goes = u && B.ground === 'goes' && !still(), t = B.t;
    for (const k of ['prints', 'ruler']) if (F[k]) F[k].group.visible = false;
    if (!u) { if (!host.hidden) tell(); lay([0, 0], here(), false); return; }
    const own = u.floor(t), at = u.place(t), shift = goes ? own.map((v, c) => v - F.past[c]) : B.ground === 'still' && !still() ? u.lead(t) : [0, 0];
    lay(shift, at, goes || B.ground === 'still');
    if (goes) take('prints', Prints).show(prints(u, t, own));
    if (rules(u)) take('ruler', Ruler).show(at, u.ahead, F.gone + u.gone(t), B.main.camera.position);
    if (goes) count(u);
  }
  const here = () => { const b = B.perf.bones[B.perf.rig.hips]; return b ? [b.matrixWorld.elements[12], b.matrixWorld.elements[14]] : [0, 0]; };
  function lay([x, z], near, moves) { F.laid = moves; stage().layFloor(x, z, near, moves); }
  /** Something else is on the stage now. */
  function rest() {
    if (F.laid) lay([0, 0], [0, 0], false);
    for (const k of ['prints', 'ruler']) if (F[k]) F[k].group.visible = false;
    if (!host.hidden) { host.hidden = true; ctx.layout(); }
  }

  /** The prints that are seen at `t`: of the feet that stand and of those that have just left, of this round and the one before. */
  function prints(u, t, own) {
    const long = F.of[2] - F.of[1], list = [];
    for (const s of u.slips) for (const before of B.perf.cyclic || F.gone > 0 ? [0, 1] : [0]) {
      const since = t - s.from + before * long, left = since - (s.to - s.from);
      if (since < -1e-6 || left > FADES || before && s.from < F.of[1]) continue;
      const at = u.floor(s.from), [x, z] = own.map((v, c) => v - at[c] - before * u.round[c]);
      list.push({ x, z, sole: s.sole, tone: s.by <= u.limit ? GOOD : s.by <= 2 * u.limit ? LOOSE : BAD, clear: Math.min(1, 1 - left / FADES), left });
    }
    return list.sort((a, b) => a.left - b.left).slice(0, PRINTS);
  }

  // ---- the panel under the figure -------------------------------------------------------------------------------
  const P = {};
  function build() {
    const at = ev => Number(String(ev.target.value).replace(',', '.'));
    P.slide = el('input', { type: 'range', min: 0, step: 0.01, 'aria-label': 'Скорость пола', on: { input: ev => attempt(at(ev)), change: ev => commit(at(ev)) } });
    P.exact = el('input', { type: 'number', min: 0, max: MOST, step: 0.05, 'aria-label': 'Скорость пола, метров в секунду', on: { change: ev => commit(at(ev)) } });
    P.says = el('span', { class: 'bn-floor-says', role: 'status' }); P.count = el('span', { class: 'bn-muted' }); P.acts = el('div', { class: 'bn-floor-acts' });
    setChildren(host, el('label', { class: 'bn-floor-speed' }, el('span', {}, 'Скорость пола'), P.slide), el('span', { class: 'bn-floor-exact' }, P.exact, 'м/с'), P.says, P.count, P.acts);
  }

  const least = u => (u.stays && !u.tells ? 0 : 0.05);
  function attempt(v) { const u = under(); if (!u || !Number.isFinite(v)) return; F.trial = Math.min(MOST, Math.max(0.01, v)); under(); }
  /** The speed is of the clip from now on, a step that can be taken back. */
  function commit(v) {
    const u = under();
    if (!u || !Number.isFinite(v)) { tell(); return; }
    const speed = Math.min(MOST, Math.max(least(u), Math.round(v * 1000) / 1000));
    if (F.trial) { F.trial = 0; under(); }
    if (Math.abs(speed - F.under.speed) < 0.002) { tell(); return; }
    act(() => setSpeed(B, speed));
  }
  function act(what) { F.trial = 0; what(); B.perf.pose(B.t, B.doc, B.sources); ctx.changed(); under(); tell(); }

  function count(u) {
    const text = u.lap > 0.02 ? `Пройдено ${num(F.gone + u.gone(B.t), 1)} м, за круг ${num(u.lap, 2)} м` : '';
    if (P.count.textContent !== text) P.count.textContent = text;
  }

  /** The file the speed is kept for. A clip carried over from another skeleton has another speed on these legs: it goes out with the new clip. */
  const keyOf = () => (B.baseFile && !B.sources.base?.carried && ['product', 'companion'].includes(B.baseFile.place) && env.pid() ? clipKey(B.baseFile, B.clipName) : '');

  /** What the feet say of this speed, and what may be done about it. */
  function tell() {
    const u = B.ground === 'goes' && !still() ? F.under : null, was = host.hidden;
    host.hidden = !u || !B.looked;
    if (was !== host.hidden) ctx.layout();
    if (host.hidden) return;
    const v = F.trial || u.speed, cm = Math.round(u.worst * 100), loose = u.worst > u.limit, said = saidSpeed(B.doc, u), kept = (keyOf() ? ctx.kept(keyOf()) : undefined) ?? B.ownSpeed ?? 0, own = u.stays && !said && !F.trial || Math.abs(v - u.tells) < (loose ? 0.006 : 0.03);
    F.top = Math.max(F.top, v);
    P.slide.max = String(F.top); P.slide.min = String(least(u));
    if (Math.abs(Number(P.slide.value) - v) > 0.004) P.slide.value = String(v);
    if (document.activeElement !== P.exact) P.exact.value = v.toFixed(2);
    P.says.textContent = !u.slips.length ? 'Стопы в этом клипе не стоят на полу' : !u.tells && !v ? 'Стопы стоят на месте' : loose ? `Стопа уходит от следа на ${cm} см` : 'Стопы держатся за пол';
    P.says.className = `bn-floor-says ${loose ? u.worst > 2 * u.limit ? 'is-bad' : 'is-loose' : 'is-good'}`;
    count(u);
    const fresh = keyOf() && Math.abs(said - kept) > 0.006, rate = loose && u.tells > 0 && !own ? rateFor(B, v) : null, key = `${F.trial ? 1 : 0}|${loose}|${own}|${said}|${kept}|${rate}|${F.saving}|${u.tells}|${B.turn}`;
    if (key === F.told) return;
    F.told = key;
    const acts = [
      loose && !F.trial ? press('Подогнать ноги', () => act(() => feetTo(B, v)), { icon: 'body', hint: 'Скорость останется, шаги станут длиннее или короче: каждая стопа встанет на свой след' }) : null,
      rate && !F.trial ? press('Подогнать темп', () => act(() => tempoTo(B, v)), { icon: 'play', hint: `Скорость останется, весь клип пойдёт ${rate > 1 ? `быстрее в ${num(rate, 2)}` : `медленнее в ${num(1 / rate, 2)}`} раза, длина шага не изменится` }) : null,
      u.tells > 0 && !own ? press(`Как у стоп: ${num(u.tells, 2)}`, () => act(() => setSpeed(B, u.stays ? 0 : u.tells)), { cls: 'is-quiet', hint: 'Скорость, с которой стопы уходят от следов меньше всего' }) : null,
      fresh ? press(said ? 'Сохранить скорость' : 'Забыть сохранённую', save, { cls: 'is-main', icon: 'save', disabled: F.saving || Boolean(F.trial), hint: !said ? `При клипе сохранено ${num(kept, 2)} м/с` : u.stays ? 'Число останется при этом клипе: с ним он откроется снова, по нему считают стопы проверка аниматора и агенты' : 'Число останется при этом клипе: с ним он откроется снова, агенты переделают под него путь. Сам файл пока идёт по-старому' }) : kept ? el('span', { class: 'bn-muted' }, `Сохранено: ${num(kept, 2)} м/с`)
        : said && B.sources.base.carried ? el('span', { class: 'bn-muted' }, 'Скорость уйдёт вместе с клипом персонажа') : null].filter(Boolean);
    setChildren(P.acts, ...(acts.length ? acts : [el('span', { class: 'bn-muted is-hint' }, u.slips.length ? 'Подвиньте ползунок: след покажет, где стопа расходится с полом' : '')]));
  }

  async function save() {
    const key = keyOf(), pid = env.pid(), speed = Math.round(saidSpeed(B.doc, F.under) * 1000) / 1000, { turn, baseFile: file, clipName } = B, said = Math.abs(speed - (B.ownSpeed || 0)) > 0.006 ? speed : undefined;  // what the file tells itself needs no word
    if (!key || F.saving) return;
    F.saving = true; tell();
    try {
      await env.board('set_clip_speed', { project_id: pid, item_key: file.key, clip: key === file.key ? '' : clipName, m_s: said ?? null, seen_modified: ctx.written(file.key) });
      if (env.pid() === pid) ctx.keep(key, said, turn === B.turn);
    } catch (e) { toast(`Скорость не сохранена: ${e.message}`, 'bad'); } finally { F.saving = false; tell(); }
  }

  /** In the line at the top, beside the light. */
  const field = has => el('label', { class: 'bn-field' }, 'Пол', el('select', { 'aria-label': 'Пол', disabled: !has, on: { change: ev => choose(ev.target.value) } }, WAYS.map(([v, title, hint]) => el('option', { value: v, selected: v === B.ground, title: hint }, title))));
  function choose(way) { B.ground = way; F.trial = 0; begin(); ctx.keepLook(); on(); tell(); ctx.repaint(); }
  /** The ruler has something to measure only on a floor the figure goes over. */
  function flip() {
    const now = rules(under());
    B.ruler = !now;
    if (B.ruler && (B.ground === 'still' || !B.ground && under()?.stays)) B.ground = 'goes';
    ctx.keepLook(); on(); tell(); ctx.repaint();
  }

  build(); host.hidden = true;
  return { draw, rest, drop, place, round, begin, field, flip, tell, get ruled() { return rules(F.under); }, state: F };
}
