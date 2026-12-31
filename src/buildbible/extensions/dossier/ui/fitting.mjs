// The fitting room of «Облики»: the things of a look are put on its model, moved by hand, and what goes into the body is told of.
// The geometry is fit-math.mjs; here are the models, the words beside them and the saving. Where a thing sits is kept by BuildBible
// (conveyor/fitting.json of the companion), the files of the project are only read.
import { button, el, icon, inside, link, number, redraw, setChildren, stem, toast, windowOf } from '/static/kit/kit.mjs';
import * as F from './fit-math.mjs';
import * as R from './rules.mjs';

const HERE = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const HEAVY = (HERE ? 200 : 16) * 1048576;
const WAYS = [['translate', 'Двигать'], ['rotate', 'Повернуть'], ['scale', 'Размер']], WIDE = 760, RAD = Math.PI / 180;
const owner = one => !one.by || one.by === 'owner', copy = one => ({ ...one, at: [...one.at], turn: [...one.turn] }), idOf = one => `${one.of || ''}\n${one.name}`;
/** Two records of a thing are the same when these words are. */
const plain = r => JSON.stringify([r.name, r.of || '', r.place, r.bone || '', r.at, r.turn, r.size, r.on, r.body ? [r.body.tall, r.body.floor] : null]);

/** ``address(file)`` — what ``view.show`` takes, ``read(name)`` — the dossier of another look, ``hand(files, got)`` puts files into a card, ``open(path)`` shows a file,
 *  ``family()`` — the looks there are, ``wrote(got)`` is told when the places of a look are saved. ``leave`` of the answer takes everything off the screen.
 *
 *  ``S.hands`` counts the changes of each thing: an answer about an older one does not touch it, also when a step back made it look the same again.
 *  A thing in ``S.items`` stands by the numbers of the model on the screen; ``kept`` — its record as it was read, while nobody has moved it: it goes
 *  back in the same words. A step of «Отменить» remembers only the things it has changed. */
export function fittingRoom(app, view, { address, read, hand, open, family, wrote }) {
  const S = { on: false, turn: 0, got: null, items: [], rows: [], things: new Map(), failed: new Set(), unread: new Set(), marks: null, solid: null, bones: [], chosen: '', way: 'translate', was: [], hits: [], stuck: '', bad: '', wide: false, sent: Promise.resolve(), next: new Map(), hands: new Map(), body: null, unit: 1, file: '', told: '', wait: false, read: false };
  let gizmo = null, lines = [], places = [], undress = null;

  // ---- the parts that stand still ----
  const threads = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), left = el('ul', { class: 'ds-calls' }), right = el('ul', { class: 'ds-calls is-right' }), layer = el('div', { class: 'ds-lay' }, left, right);
  threads.setAttribute('class', 'ds-threads'); threads.setAttribute('aria-hidden', 'true'); layer.prepend(threads);
  const below = el('ul', { class: 'ds-calls is-below' }), strip = el('div', { class: 'ds-strip', hidden: true }), troubles = el('div', { class: 'ds-troubles', role: 'status' }), acts = el('div', { class: 'ds-look-acts' }), told = el('p', { class: 'ds-soft ds-fit-told', hidden: true }), bare = el('div', { class: 'ds-wears' });
  const node = el('div', { class: 'ds-room' }, below, troubles, strip, acts, told, bare);
  // a frame later: the words that go under the picture change the height of the page it is measured on
  new ResizeObserver(() => requestAnimationFrame(() => { const wide = view.over.clientWidth >= WIDE; if (S.on && wide !== S.wide) { S.wide = wide; paintCalls(); } else measureLines(); })).observe(view.over);

  const placeOf = id => places.find(p => p.id === id) || places.at(-1), itemOf = id => S.items.find(i => idOf(i) === id) || null, rowOf = id => S.rows.find(r => r.id === id) || null;
  const chosen = () => { const one = S.chosen && itemOf(S.chosen); return one?.on && S.things.get(S.chosen)?.group ? one : null; }, worn = () => S.items.filter(i => i.on && S.things.get(idOf(i))?.group);
  const poseOf = (one, thing) => ({ c: F.centreOf(one, thing.mid), turn: one.turn, size: one.size });
  const take = (one, thing, pose) => Object.assign(one, { at: F.originOf(pose, thing.mid), turn: pose.turn.map(v => { const a = ((v + 180) % 360 + 360) % 360 - 180; return +a.toFixed(3); }), size: pose.size });

  // ---- models ----
  /** The surface of a model as it stands on the screen: nine numbers a triangle, in metres. */
  function surfaceOf(lib, root) {
    const v = new lib.THREE.Vector3(), parts = [];
    let n = 0;
    root.updateMatrixWorld(true);
    root.traverse(o => {
      const at = o.isMesh && o.visible && o.geometry?.attributes.position;
      if (!at) return;
      const all = new Float32Array(at.count * 3), index = o.geometry.index;
      for (let i = 0; i < at.count; i += 1) { o.getVertexPosition(i, v).applyMatrix4(o.matrixWorld); all.set([v.x, v.y, v.z], i * 3); }
      const count = index ? index.count : at.count;
      parts.push([all, index, count - count % 3]); n += count - count % 3;
    });
    const out = new Float32Array(n * 3);
    let k = 0;
    for (const [all, index, count] of parts) for (let i = 0; i < count; i += 1, k += 3) { const at = (index ? index.getX(i) : i) * 3; out[k] = all[at]; out[k + 1] = all[at + 1]; out[k + 2] = all[at + 2]; }
    return out;
  }

  /** The body is measured once, when its model stands. */
  function measureBody({ stage, lib }) {
    const root = stage.slots[0].model, front = lib.frontOf(root), triangles = surfaceOf(lib, root), T = lib.THREE, all = [];
    root.traverse(o => { if (o.isBone) all.push(o); });
    const nameOf = b => b.userData?.name || b.name, where = b => b.getWorldPosition(new T.Vector3()), byName = id => { const name = F.boneFor(placeOf(id), all.map(nameOf)); return all.find(b => name && nameOf(b) === name); };
    const hand = id => { const b = byName(id); if (!b) return null; const at = where(b), next = b.children.filter(c => c.isBone).map(where); if (next.length) at.lerp(next.reduce((s, p) => s.add(p), new T.Vector3()).divideScalar(next.length), .8); return at.toArray(); };
    S.bones = all.map(nameOf).filter(Boolean);
    S.marks = F.measure(F.spread(triangles, 30000).points, { front: Math.atan2(front.x, front.z), neckAt: lib.neckAt, bones: { head: lib.headOf(root)?.toArray(), hand_l: hand('hand_l'), hand_r: hand('hand_r') } });
    S.solid = new F.Solid(triangles);
    S.body = { tall: +S.marks.tall.toFixed(5), floor: +S.marks.floor.toFixed(5) };
    S.unit = F.unitOf(S.marks.tall, Number(S.got.fitting.height) || 0);
  }

  /** Reads the model of a thing: ``{group, mid, box, points, solid}``; the group stands by the middle of the thing. */
  async function fetchThing(row, lib) {
    const file = R.wornFiles(row).body, { url, ext, resource } = address(file), got = await lib.loadModel(url, ext, resource), T = lib.THREE, root = got.root;
    root.position.set(0, 0, 0);
    const box = new T.Box3().setFromObject(root);
    const size = box.getSize(new T.Vector3()).toArray();
    if (box.isEmpty() || Math.max(...size) < 1e-7) { lib.disposeHierarchy(root); throw new Error('в файле нет ни одной поверхности'); }
    const mid = box.getCenter(new T.Vector3()).toArray(), surface = surfaceOf(lib, root), points = F.spread(surface, 5000, mid), group = new T.Group();
    root.position.fromArray(mid).negate();
    root.traverse(o => { if (o.isMesh) { o.castShadow = o.receiveShadow = true; } });
    group.add(root);
    const thing = { group, mid, box: size, points: points.points, outside: F.outside(points), surface };
    const { files, down } = R.mapSet(row.kit.parts, f => app.url(f.path, 1024, f.time));   // a thing on a body is small on the screen
    if (Object.keys(files).length) thing.dressed = Promise.all([import('/static/model-maps.js'), got.ready]).then(([{ ModelMaps }]) => {
      const maps = new ModelMaps(root, ['.glb', '.gltf'].includes(ext));
      thing.maps = maps;
      if (!maps.materials.some(m => Object.keys(maps.own(m)).length)) return maps.wear(files, { down, only: maps.materials[0] });
      return null;
    }).catch(() => toast(`Карты вещи «${row.name}» не легли на модель`, true));
    return thing;
  }
  /** The solid of a thing where it stands now: for the things that lean on each other. */
  const solidOf = (one, thing) => { const key = JSON.stringify([one.at, one.turn, one.size]); if (thing.key !== key) { const mid = thing.mid, own = thing.surface.map((v, i) => v - mid[i % 3]); thing.solid = new F.Solid(F.placed(own, poseOf(one, thing))); thing.key = key; } return thing.solid; };

  function stand(one) {
    const thing = S.things.get(idOf(one)), pose = poseOf(one, thing);
    thing.group.position.fromArray(pose.c); thing.group.rotation.set(...pose.turn.map(v => v * RAD), 'XYZ'); thing.group.scale.setScalar(pose.size);
  }

  /** The model of a thing, read once: another press while it is on its way waits for the same one. ``false`` when it did not open. */
  function bring(id) {
    const mine = S.turn, scene = view.scene, row = rowOf(id), old = S.things.get(id);
    if (!scene || !row || !S.marks) return Promise.resolve(false);
    if (old) return old.busy || Promise.resolve(true);
    S.failed.delete(id);
    const busy = (async () => {
      try {
        const thing = await fetchThing(row, scene.lib);
        // it comes in its colours: a white one flashing on the body is worse than a second more; slow maps catch up later
        await Promise.race([thing.dressed, new Promise(done => { setTimeout(done, 5000); })]);
        if (mine !== S.turn || !view.scene) { thing.maps?.dispose(); scene.lib.disposeHierarchy(thing.group); return false; }
        S.things.set(id, thing);
        return true;
      } catch (e) {
        if (mine === S.turn) { S.things.delete(id); S.failed.add(id); toast(`«${row.name}» не открылась: ${e.message}`, true); paintCalls(); }
        return false;
      }
    })();
    S.things.set(id, { busy }); paintCalls();
    return busy;
  }

  /** Puts a thing on the body; a place is found for it if nobody has given it one. */
  async function wear(id, more = null) {
    const mine = S.turn, scene = view.scene, row = rowOf(id);
    if (!await bring(id) || mine !== S.turn) return false;
    const thing = S.things.get(id);
    let one = itemOf(id);
    if (!one || more) {
      const place = placeOf(more?.place || row.sits.place), nth = S.items.filter(i => i.on && i !== one && i.place === place.id).length;
      let pose = F.first(place, thing.box, thing.mid, S.marks, { share: row.sits.share, nth });
      // what was modelled on this very body stays as it was made; a hat sits by the head, and whether the hair may show through it he decides
      if (['wrap', 'back', 'side'].includes(place.way) && !['head', 'face'].includes(place.id) && pose.size !== 1) pose = free(thing, pose, place, [S.solid], .003).pose;
      const next = { name: row.name, ...(row.of ? { of: row.of } : {}), place: place.id, bone: F.boneFor(place, S.bones), at: [0, 0, 0], turn: [0, 0, 0], size: 1, on: true };
      take(next, thing, pose);
      if (one) { Object.assign(one, next, { by: '' }); delete one.kept; } else S.items.push(one = next);
    }
    one.on = true;
    stand(one); scene.stage.guests.add(thing.group);
    return true;
  }
  /** The least change that brings a thing out of the solids; ``share`` — of the height of the body — is what may still go in. A belt lets itself out,
   *  a hat hardly: grown by a third it would no more fit the head. */
  const free = (thing, pose, place, solids, share, grows = place.way === 'wrap') => F.apart(place.way === 'wrap' ? thing.outside : thing.points, pose, solids, { grows: !grows ? 1 : ['waist', 'body'].includes(place.id) ? 1.3 : 1.12, enough: S.marks.tall * share, reach: S.marks.tall * .08, level: place.way === 'wrap' ? 2 : 1 });
  function strike(id) { S.things.get(id)?.group?.removeFromParent(); if (S.chosen === id) choose(''); }

  /** Everything that is on stands as it is written, everything else is off. */
  async function dress() {
    const mine = S.turn;
    for (const [id, thing] of S.things) if (thing.group && !itemOf(id)?.on) thing.group.removeFromParent();
    // what he took off while it was on its way stays off
    await Promise.all(S.items.filter(i => i.on && rowOf(idOf(i))).map(idOf).map(async id => { if (await bring(id) && mine === S.turn && itemOf(id)?.on) await wear(id); }));
    if (mine !== S.turn) return;
    if (S.chosen && !chosen()) S.chosen = '';
    settle();
  }

  // ---- changes ----
  /** How the things stand before a change: a step back is these things and no other. */
  const before = (...ids) => ids.map(id => [id, itemOf(id) ? copy(itemOf(id)) : null]);
  const touch = was => was.forEach(([id]) => S.hands.set(id, (S.hands.get(id) || 0) + 1));
  const step = was => { touch(was); S.was.push(was); if (S.was.length > 60) S.was.shift(); };
  /** After any change: what goes into what is counted, everything is painted and saved. ``quiet`` — the change came from a field that was left. */
  function settle(changed = false, quiet = false) {
    hold(); check();
    if (quiet) { paintNumbers(); afterPress(() => paint(true)); } else paint();
    if (changed) save();
  }
  function mine(one) { one.by = 'owner'; delete one.kept; S.stuck = ''; }
  function change(id, act, quiet = false) { step(before(id)); act(); settle(true, quiet); }
  function undo() {
    const was = S.was.pop();
    if (!was) return;
    S.stuck = ''; touch(was);
    for (const [id, old] of was) { const one = itemOf(id); if (!old) { if (one) one.on = false; } else if (one) S.items[S.items.indexOf(one)] = old; else S.items.push(old); }
    save();   // before the things are on again: an answer about the change just undone may come meanwhile
    dress();
  }

  async function put(id) {
    if (S.things.get(id)?.busy) return;   // a second press while it is on its way
    const was = before(id), shown = itemOf(id)?.on;   // one that is on and did not open is only shown
    if (!await wear(id)) return;
    S.chosen = id;
    if (!shown) { step(was); itemOf(id).by = 'owner'; S.stuck = ''; }
    settle(!shown);
  }
  function off(id) { change(id, () => { itemOf(id).on = false; strike(id); }); }
  async function all(on) {
    const turn = S.turn, was = [];
    if (on) {
      const bare = S.rows.filter(r => R.wornFiles(r).body && (!itemOf(r.id)?.on || !S.things.get(r.id)?.group));
      await Promise.all(bare.map(r => bring(r.id)));   // all at once from the disk, and on the body one after another: each sees who is there already
      for (const r of bare) { const [one] = before(r.id); if (await wear(r.id) && !one[1]?.on) { was.push(one); itemOf(r.id).by = 'owner'; } }
      if (turn !== S.turn) return;
    } else for (const i of S.items.filter(i => i.on && rowOf(idOf(i)))) { was.push(...before(idOf(i))); i.on = false; strike(idOf(i)); }
    if (was.length) step(was);
    S.chosen = '';
    settle(was.length > 0);
  }

  // ---- what is written ----
  /** A thing as it goes to be written, and as it stands when it is read: on the model of today. */
  const record = one => (one.kept ? { ...one.kept, on: one.on, body: one.kept.body || S.body }
    : { name: one.name, ...(one.of ? { of: one.of } : {}), place: one.place, ...(one.bone ? { bone: one.bone } : {}), at: one.at.map(v => +v.toFixed(5)), turn: [...one.turn], size: +one.size.toPrecision(6), on: one.on, body: S.body });
  const taken = r => ({ ...copy(S.body ? F.scaled(r, S.body) : r), kept: r });

  /** What he has changed is saved at once, one after another; of the changes that wait only the last is sent, also when he has gone on to another look. */
  function save() {
    const got = S.got;
    S.next.set(got, { all: S.items.map(record), hands: new Map(S.hands) });
    S.sent = S.sent.then(async () => {
      if (!S.next.has(got)) return;
      const { all, hands } = S.next.get(got);
      S.next.delete(got);
      const known = new Map(got.fitting.items.map(i => [idOf(i), plain(i)])), items = all.filter(i => plain(i) !== known.get(idOf(i)));
      try {
        if (items.length) await tell(got, known, { items }, hands);
        if (got === S.got) { S.bad = ''; paintTold(); }
      } catch (e) {
        if (got === S.got) { S.bad = e.message; paintTold(); return; }
        got.fitting.unsaved ||= all;
        toast(`Положения вещей (${got.card.name}) не сохранились: ${e.message}. Откройте этот облик, правки ещё здесь`, true);
      }
    });
  }
  /** Sends a change; what somebody else has done meanwhile comes onto the screen, what he has moved since stays under his hands. */
  async function tell(got, known, what, hands = new Map(S.hands)) {
    const { fitting } = await app.act('save_fitting', { name: R.nameOf(got.card), ...what });
    Object.assign(got.fitting, fitting); delete got.fitting.unsaved; wrote(got);
    if (got !== S.got || !S.body) return;
    let came = false;
    for (const r of fitting.items) {
      const one = itemOf(idOf(r)), now = one && plain(record(one));
      if (now === plain(r)) Object.assign(one, { by: r.by, kept: r });
      else if (!one || now === known.get(idOf(r)) && S.hands.get(idOf(r)) === hands.get(idOf(r))) { if (one) S.items[S.items.indexOf(one)] = taken(r); else S.items.push(taken(r)); came = true; }
    }
    if (came) dress();
  }
  /** Places of what this card does not have (a renamed thing leaves such a one). */
  const lost = () => (S.got.fitting?.from === 'own' && S.read ? S.items.filter(i => !rowOf(idOf(i)) && !S.unread.has(i.of)) : []);
  function forget(list) {
    const got = S.got;
    S.sent = S.sent.then(async () => {
      try {
        await tell(got, new Map(got.fitting.items.map(i => [idOf(i), plain(i)])), { items: [], gone: list.map(({ name, of }) => ({ name, ...(of ? { of } : {}) })) });
        if (got === S.got) { S.items = S.items.filter(i => !list.includes(i)); paintTold(); }
      } catch (e) { toast(`Не забылось: ${e.message}`, true); }
    });
  }

  // ---- what goes into what ----
  function check() {
    const list = worn(), t = S.marks?.tall || 1, hits = [];
    if (!S.solid) { S.hits = []; return; }
    const spots = list.map(one => { const thing = S.things.get(idOf(one)), way = placeOf(one.place).way; return { one, thing, way, points: F.placed(way === 'wrap' ? thing.outside : thing.points, poseOf(one, thing)) }; });
    for (const s of spots) {
      const hit = F.clipping(s.points, S.solid);
      // a hand closes round what it holds: that is no trouble until most of the thing is gone in it
      if (s.way === 'hold' ? hit.share > .5 : hit.depth > t * .005) hits.push({ id: idOf(s.one), name: s.one.name, depth: hit.depth });
    }
    spots.forEach((a, i) => spots.slice(i + 1).forEach(b => {
      const far = [0, 1, 2].some(k => { const range = s => { let lo = Infinity, hi = -Infinity; for (let n = k; n < s.points.length; n += 3) { lo = Math.min(lo, s.points[n]); hi = Math.max(hi, s.points[n]); } return [lo, hi]; }, [p, q] = [range(a), range(b)]; return p[1] < q[0] || q[1] < p[0]; });
      if (far) return;
      const depth = Math.min(...[[a, b], [b, a]].map(([x, y]) => F.clipping(x.points, solidOf(y.one, y.thing)).depth).filter(Boolean), Infinity);
      if (!Number.isFinite(depth) || depth <= t * .01) return;
      const [small, large] = [a, b].sort((x, y) => Math.max(...x.thing.box) * x.one.size - Math.max(...y.thing.box) * y.one.size);
      hits.push({ id: idOf(small.one), with: idOf(large.one), depth });
    }));
    S.hits = hits;
  }
  function part(hit) {
    const id = hit.with && S.chosen === hit.with ? hit.with : hit.id, other = hit.with && (id === hit.id ? hit.with : hit.id), one = itemOf(id), thing = S.things.get(id), place = placeOf(one.place), way = place.way, t = S.marks.tall;
    const solids = [...(way === 'hold' && other ? [] : [S.solid]), ...(other ? [solidOf(itemOf(other), S.things.get(other))] : [])], done = free(thing, poseOf(one, thing), place, solids, other ? .008 : .004, way === 'wrap' && !other);
    step(before(id)); take(one, thing, done.pose); stand(one); mine(one); S.chosen = id;
    if (done.depth > t * (other ? .01 : .005)) S.stuck = id;
    settle(true);
  }

  // ---- the handles ----
  function hold() {
    const scene = view.scene, one = chosen();
    if (!scene) return;
    if (one && !gizmo) {
      const { stage, lib } = scene;
      gizmo = new lib.TransformControls(stage.camera, stage.renderer.domElement);
      gizmo.setSize(.75);
      let from = null;
      gizmo.addEventListener('dragging-changed', ev => {
        stage.controls.enabled = !ev.value;
        if (ev.value) { from = before(S.chosen); return; }
        const now = chosen(), where = one => JSON.stringify([one.at, one.turn, one.size]);
        if (now && from?.[0][1] && where(now) !== where(from[0][1])) { step(from); mine(now); settle(true); }   // a press that moved nothing is no change
        S.pulled = Date.now();
      });
      gizmo.addEventListener('objectChange', () => {
        const now = chosen(), thing = now && S.things.get(S.chosen), g = thing?.group;
        if (!g) return;
        // a thing keeps its shape: the handle he pulls most tells the size of all of it
        const size = S.way === 'scale' ? Math.max(1e-5, Math.abs([g.scale.x, g.scale.y, g.scale.z].reduce((a, v) => (Math.abs(v - now.size) > Math.abs(a - now.size) ? v : a), now.size))) : now.size;
        g.scale.setScalar(size);
        take(now, thing, { c: g.position.toArray(), turn: F.likeTurn([g.rotation.x, g.rotation.y, g.rotation.z].map(v => v / RAD), now.turn), size });
        paintNumbers();
      });
      // its own dispose() of this three breaks off with an error (it walks itself, not the helper), so the parts are given back here
      undress = () => {
        const helper = gizmo.getHelper();
        gizmo.detach(); gizmo.disconnect(); helper.removeFromParent(); helper.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); });
        stage.controls.enabled = true; gizmo = null; undress = null;
      };
    }
    if (!gizmo) return;
    if (!one) { undress(); return; }
    scene.stage.slots[0].helpers.add(gizmo.getHelper());
    gizmo.setMode(S.way); gizmo.setSpace(S.way === 'translate' ? 'world' : 'local'); gizmo.attach(S.things.get(S.chosen).group);
  }
  function choose(id) { S.chosen = S.chosen === id ? '' : id; hold(); paintCalls(); paintStrip(); }

  /** A press on a thing itself chooses it; a turn of the camera is no press. */
  let down = null;
  view.over.addEventListener('pointerdown', ev => { down = S.on && ev.target.tagName === 'CANVAS' ? [ev.clientX, ev.clientY] : null; });
  view.over.addEventListener('pointerup', ev => {
    if (!S.on || !down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 5 || Date.now() - (S.pulled || 0) < 80 || gizmo?.dragging || !view.scene || !worn().length) return;
    const { stage, lib } = view.scene, box = stage.renderer.domElement.getBoundingClientRect(), ray = new lib.THREE.Raycaster();
    ray.setFromCamera(new lib.THREE.Vector2((ev.clientX - box.left) / box.width * 2 - 1, 1 - (ev.clientY - box.top) / box.height * 2), stage.camera);
    const hit = ray.intersectObjects([stage.slots[0].model, stage.guests], true)[0], id = hit && worn().map(idOf).find(k => { let at = hit.object; while (at && at !== S.things.get(k).group) at = at.parent; return at; });
    if ((id || '') !== S.chosen) { S.chosen = id || ''; hold(); paintCalls(); paintStrip(); }
  });

  // ---- the words beside the body ----
  function call(row) {
    const one = itemOf(row.id), on = Boolean(one?.on), thing = S.things.get(row.id), now = S.chosen === row.id, place = placeOf(one?.place || row.sits.place);
    const state = thing?.busy ? 'открываю…' : !on ? 'не надето' : S.failed.has(row.id) ? 'не открылась, нажмите ещё раз' : !thing ? 'не показано' : owner(one) ? '' : 'поставил агент';
    const from = row.of ? `из облика «${row.from}»` : '', shown = on && thing?.group;
    return el('li', { class: `ds-call${on ? ' is-on' : ''}${now ? ' is-chosen' : ''}`, 'data-name': row.name, 'data-id': row.id },
      el.action({ class: 'ds-call-main', 'aria-pressed': String(now), 'aria-label': `${shown ? 'Выбрать' : on ? 'Показать' : 'Надеть'}: ${[row.name, place.title, state, from].filter(Boolean).join(', ')}`, title: shown ? 'Выбрать: появятся ручки и размеры' : on ? 'Открыть модель вещи' : `Надеть${row.about ? `. ${row.about}` : ''}`, on: () => (shown ? choose(row.id) : put(row.id)) },
        el('small', {}, place.title), el('b', {}, row.name), state ? el('small', { class: S.failed.has(row.id) || (shown && !owner(one)) ? 'is-wait' : '' }, state) : null, from ? el('small', {}, from) : null),
      on ? button('', { class: 'is-small is-sign is-bare', title: 'Снять', 'aria-label': `Снять: ${row.name}`, on: () => off(row.id) }, 'close') : null);
  }
  function paintCalls() {
    const rows = S.rows.filter(r => R.wornFiles(r).body), held = document.activeElement?.closest?.('.ds-call')?.dataset.id;
    const { left: a, right: b } = F.columns(rows.map(r => ({ r, place: itemOf(r.id)?.place || r.sits.place })), places.map(p => p.id));
    layer.hidden = !S.wide || !S.marks; below.hidden = !layer.hidden || !S.marks || !rows.length;
    setChildren(left, layer.hidden ? null : a.map(x => call(x.r))); setChildren(right, layer.hidden ? null : b.map(x => call(x.r))); setChildren(below, below.hidden ? null : rows.map(call));
    if (held) [...layer.querySelectorAll('.ds-call'), ...below.children].find(n => n.dataset.id === held)?.firstChild.focus({ preventScroll: true });
    measureLines();
  }
  /** Where each thread begins; its other end moves with the camera. */
  function measureLines() {
    lines = [];
    if (layer.hidden || !S.on || !view.scene) { threads.replaceChildren(); return; }
    const box = layer.getBoundingClientRect(), V = view.scene.lib.THREE.Vector3;
    for (const [column, side] of [[left, 1], [right, 0]]) for (const li of column.children) {
      const row = rowOf(li.dataset.id), one = row && itemOf(row.id), thing = row && S.things.get(row.id), r = li.getBoundingClientRect(), line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      const spot = () => (one?.on && thing?.group ? thing.group.position : new V(...F.settle(placeOf(one?.place || row.sits.place), [1, 1, 1], S.marks).c));
      if (!row) continue;
      if (one?.on) line.setAttribute('class', S.chosen === row.id ? 'is-chosen' : 'is-on');
      const from = [side ? r.right - box.left : r.left - box.left, r.top + r.height / 2 - box.top];
      line.setAttribute('x1', from[0]); line.setAttribute('y1', from[1]);
      lines.push({ line, at: one?.on && thing?.group ? thing.group.position : spot() });
    }
    threads.replaceChildren(...lines.map(l => l.line));
    aim();
  }
  function aim() {
    if (!lines.length || !view.scene) return;
    const { stage, lib } = view.scene, w = layer.clientWidth, h = layer.clientHeight, v = new lib.THREE.Vector3();
    for (const { line, at } of lines) { v.copy(at).project(stage.camera); line.setAttribute('x2', (v.x + 1) / 2 * w); line.setAttribute('y2', (1 - v.y) / 2 * h); }
  }

  // ---- the thing he has chosen ----
  const face = () => S.marks.front, straight = ([x, y, z], a) => [x * Math.cos(a) + z * Math.sin(a), y, z * Math.cos(a) - x * Math.sin(a)];
  let fields = [];
  function paintNumbers() { const one = chosen(); if (one) for (const f of fields) if (f.node !== document.activeElement) f.node.value = String(f.read()); }
  function numbers() {
    const one = chosen(), thing = S.things.get(S.chosen), pose = () => poseOf(chosen(), thing), big = Math.max(...thing.box);
    const field = (words, readIt, write, step) => {
      const input = el.textBox({ type: 'number', step, value: String(readIt()), 'aria-label': words, on: { change: () => { const v = Number(input.value); if (!input.value.trim() || !Number.isFinite(v)) { input.value = String(readIt()); return; } change(S.chosen, () => { const next = write(v); take(chosen(), thing, next); stand(chosen()); mine(chosen()); }, true); } } });
      fields.push({ node: input, read: readIt });
      return el('label', { class: 'ds-num' }, el('span', {}, words), input);
    };
    const cm = v => +(v * S.unit * 100).toFixed(1), units = v => v / 100 / S.unit;
    fields = [];
    if (S.way === 'translate') return ['Вбок, см', 'Вверх, см', 'Вперёд, см'].map((w, k) => field(w, () => cm(straight(pose().c, -face())[k]), v => { const c = straight(pose().c, -face()); c[k] = units(v); return { ...pose(), c: straight(c, face()) }; }, .5));
    if (S.way === 'rotate') return ['Наклон, °', 'Разворот, °', 'Крен, °'].map((w, k) => field(w, () => +chosen().turn[k].toFixed(1), v => ({ ...pose(), turn: chosen().turn.map((x, i) => (i === k ? v : x)) }), 5));
    return [field('Наибольшая сторона, см', () => cm(big * one.size), v => ({ ...pose(), size: units(Math.max(.05, v)) / big }), .5)];
  }
  const paintStrip = () => redraw(strip, () => {
    const one = chosen();
    strip.hidden = !one;
    if (!one) { fields = []; setChildren(strip); return; }
    const id = S.chosen, row = rowOf(id), again = place => { step(before(id)); wear(id, { place }).then(() => { mine(itemOf(id)); settle(true); }); };
    const ways = el('div', { class: 'k-seg', role: 'group', 'aria-label': 'Что делают ручки' }, WAYS.map(([way, words]) => el.action({ 'aria-pressed': String(S.way === way), on: () => { S.way = way; hold(); paintStrip(); } }, words)));
    const where = el.dropdown({ 'aria-label': 'Место', title: 'Куда надеть: вещь встанет на это место заново', on: { change: ev => again(ev.target.value) } }, places.map(p => el.option({ value: p.id, selected: p.id === one.place }, p.title)));
    const bone = S.bones.length ? el.dropdown({ 'aria-label': 'Кость', title: 'За какой костью вещь пойдёт в игре', on: { change: ev => change(id, () => { one.bone = ev.target.value; mine(one); }) } }, el.option({ value: '', selected: !one.bone }, 'без кости'), [...new Set([...(one.bone ? [one.bone] : []), ...S.bones])].map(b => el.option({ value: b, selected: b === one.bone }, b))) : null;
    setChildren(strip, el('div', { class: 'ds-strip-row' }, el('b', {}, one.name), where, bone, link(R.fileName(R.wornFiles(row).body.path), () => open(R.wornFiles(row).body.path), { title: 'Открыть модель вещи' })),
      el('div', { class: 'ds-strip-row' }, ways, numbers(), button('Поставить заново', { class: 'is-small', title: 'Вещь встанет на своё место сама, как в первый раз', on: () => again(one.place) }, 'refresh')),
      owner(one) ? null : el('p', { class: 'ds-soft' }, `Поставил ${one.by.replace(/^agent:/, 'агент ')}. Подвинете — будет считаться вашим.`));
  });

  // ---- the rest of the panel ----
  const mm = v => `${number(Math.max(1, v * S.unit * 1000), 0)} мм`;
  function paintTroubles() {
    redraw(troubles, () => setChildren(troubles, S.hits.map(h => el('div', { class: 'ds-trouble' }, icon('warn', 17), el('span', {}, h.with ? `«${itemOf(h.id).name}» и «${itemOf(h.with).name}» заходят друг в друга на ${mm(h.depth)}.` : placeOf(itemOf(h.id).place).way === 'hold' ? `«${h.name}» почти вся внутри тела.` : `«${h.name}» входит в тело на ${mm(h.depth)}.`,
      [h.id, h.with].includes(S.stuck) ? ' Дальше само не разводится: подвиньте вещь ручками или измените размер.' : ''),
    [h.id, h.with].includes(S.stuck) ? null : button('Раздвинуть', { class: 'is-small', 'aria-label': `Раздвинуть: ${itemOf(h.id).name}`, on: () => part(h) })))));
  }
  function paintTold() {
    const from = S.got.fitting.from === 'base' ? 'Положения взяты у основы. Подвинете что-нибудь — у облика появятся свои.' : '';
    const away = lost(), parts = [S.bad ? el('span', { class: 'k-bad' }, `Положения не сохранились: ${S.bad}. `, link('Сохранить ещё раз', save)) : null, S.told, from,
      away.length ? el('span', {}, `Места записаны и для того, чего в этой карточке нет: ${away.map(i => `«${i.name}»`).join(', ')}. `, link('Забыть их', () => forget(away))) : null].filter(Boolean);
    told.hidden = !parts.length;
    setChildren(told, parts.flatMap((p, i) => (i ? [' ', p] : [p])));
  }
  function paintActs() {
    const rows = S.rows.filter(r => R.wornFiles(r).body), on = worn().length, others = family().filter(f => f.name !== R.nameOf(S.got.card)), sides = (S.got.sheet?.parts || []).map(R.viewOf).filter(Boolean);
    redraw(acts, () => setChildren(acts, S.marks ? [rows.length > 1 && rows.some(r => !itemOf(r.id)?.on) ? button('Надеть всё', { class: 'is-small', on: () => all(true) }) : null, on > 1 ? button('Снять всё', { class: 'is-small', on: () => all(false) }) : null,
      others.length ? button('Вещь другого облика', { class: 'is-small', title: 'Примерить то, что носит другой облик этого же персонажа', on: () => borrow(others) }, 'plus') : null,
      sides.length && inside() ? button('Снять виды облика', { class: 'is-small', title: 'Снимки модели вместе с тем, что надето. Откроется окно: что из них взять', on: ev => photograph(ev.currentTarget, sides) }, 'capture') : null,
      button('Отменить', { class: 'is-small', title: 'Вернуть, как было до последней правки', disabled: !S.was.length, on: undo }, 'back')] : null));
    acts.hidden = !acts.childElementCount;
  }
  /** What is written in the card and cannot be put on yet; without a model of the body — everything. */
  function paintBare() {
    const shut = !S.marks && !S.wait, list = S.rows.filter(r => !r.of && (shut || !R.wornFiles(r).body));
    bare.hidden = !list.length && S.rows.length > 0;
    setChildren(bare, el('h3', {}, shut || !S.rows.length ? 'Надето' : 'Пока без модели'), list.length ? el('ul', {}, list.map(row => {
      const { picture, body, colour } = R.wornFiles(row), shown = picture || colour, to = picture || body;
      return el('li', {}, el(to ? 'button' : 'span', { ...(to ? { type: 'button', on: () => open(to.path) } : {}), class: 'ds-wear', title: row.about || null }, el('span', { class: 'ds-wear-pic' }, shown ? el('img', { src: app.url(shown.path, 128, shown.time), alt: '', loading: 'lazy' }) : icon('cube', 18)), el('span', {}, row.name, body ? null : el('small', {}, 'модели нет'))));
    })) : el('p', { class: 'ds-soft' }, 'В карточке не записано ни одной вещи, которую можно снять.'));
  }
  function paint(quiet = false) { if (!S.on) return; paintCalls(); if (!quiet || !strip.querySelector('select:focus')) paintStrip(); paintTroubles(); paintActs(); paintTold(); paintBare(); }
  /** A field is left by a press on another button: that button stands still until the press has come through. */
  let pressed = null, waits = [];
  const release = () => { pressed = null; const list = waits; waits = []; if (list.length) setTimeout(() => list.forEach(act => act())); };
  document.addEventListener('pointerdown', ev => { pressed = ev.target; }, true);
  for (const end of ['pointerup', 'pointercancel']) document.addEventListener(end, release, true);
  window.addEventListener('blur', release);
  function afterPress(act) {
    if (!pressed) { act(); return; }
    waits.push(act);
    if (pressed.closest?.('select')) setTimeout(release, 700);   // a press on a list of the system never tells when it ends
  }

  async function photograph(press, sides) {
    const list = worn(), got = S.got;
    press.disabled = true; undress?.();
    try {
      const from = [S.file, ...list.map(i => R.wornFiles(rowOf(idOf(i))).body.path)].map(R.refOf), made = await view.portraits(sides), name = stem(got.card.name, 'oblik');
      hand(made.map(({ side, blob }) => ({ file: new File([blob], `${name}_${side}.png`, { type: 'image/png' }), role: `view.${side}`, made_from: from })), got);
    } catch (e) { toast(`Виды не снялись: ${e.message}`, true); }
    hold(); press.disabled = false;
  }

  /** A thing another look wears is tried on here: it is not written into this card, only into the fitting room. */
  function borrow(others) {
    const list = el('div', { class: 'ds-borrow' }), pick = el.dropdown({ 'aria-label': 'Облик', on: { change: () => fill() } }, others.map(f => el.option({ value: f.name }, f.title)));
    const dialog = windowOf('Вещь другого облика', el('div', {}, el.field('Облик', pick), list), { class: 'ds-ask' });
    async function fill() {
      const name = pick.value, title = others.find(f => f.name === name).title;
      setChildren(list, el('p', { class: 'ds-soft' }, 'Читаю облик…'));
      try {
        const got = await read(name), rows = R.wornOf(got).filter(r => R.wornFiles(r).body && !S.rows.some(x => x.name === r.name && (!x.of || x.of === name)));
        if (pick.value !== name) return;
        setChildren(list, rows.length ? el('ul', { class: 'ds-wears' }, rows.map(r => { const { picture, colour } = R.wornFiles(r), shown = picture || colour; return el('li', {}, el.action({ class: 'ds-wear', on: () => { dialog.close(); const row = guest(r, name, title); S.rows.push(row); put(row.id); } }, el('span', { class: 'ds-wear-pic' }, shown ? el('img', { src: app.url(shown.path, 128, shown.time), alt: '' }) : icon('cube', 18)), el('span', {}, r.name))); }))
          : el('p', { class: 'ds-soft' }, 'У этого облика нет вещей с моделью, которых нет здесь.'));
      } catch (e) { setChildren(list, el('p', { class: 'k-bad' }, `Облик не прочитался: ${e.message}`)); }
    }
    fill();
  }
  const guest = (row, of, from) => ({ ...row, of, from, id: `${of}\n${row.name}` });

  function clear() {
    undress?.();
    const scene = view.scene;
    for (const { group, maps } of S.things.values()) { maps?.dispose(); if (group) { group.removeFromParent(); scene?.lib.disposeHierarchy(group); } }
    if (scene) scene.stage.onFrame = null;
    if (S.dressed) { view.maps?.wear(null); S.dressed = false; }
    layer.remove(); lines = []; threads.replaceChildren();
    Object.assign(S, { things: new Map(), failed: new Set(), unread: new Set(), marks: null, solid: null, bones: [], chosen: '', was: [], hits: [], stuck: '', bad: '', body: null, unit: 1, file: '', read: false });
  }

  return {
    node,
    /** ``got`` — the look, ``model`` — the file its body is, ``seat()`` puts it into the window and answers when it stands, ``lent`` — words when the body is another look's. */
    async show(got, model, seat, lent = '') {
      clear();
      const stood = model ? seat() : null;
      const turn = S.turn += 1, unsaved = got.fitting?.unsaved;
      let items = unsaved || got.fitting?.items || [];
      places = got.fitting?.places || [];
      Object.assign(S, { on: true, got, told: got.fitting?.problem || lent, wait: Boolean(model && got.fitting && !got.fitting.problem), items: items.map(taken), rows: R.wornOf(got).map(r => ({ ...r, id: `\n${r.name}` })) });
      node.hidden = !S.rows.length && got.card.kind !== 'character';
      paint();
      if (!S.wait || node.hidden) return;
      const shown = await stood;
      if (turn !== S.turn) return;
      S.wait = false;
      items = unsaved || got.fitting.items;   // those of the base may have come while the model was opening
      if (!shown || !view.scene) { paint(); return; }
      const { stage } = view.scene;
      measureBody(view.scene);
      S.file = model.path; S.items = items.map(taken);   // another model of the same body: everything keeps its place on it
      stage.onFrame = aim; stage.lookFrom('front');
      view.over.append(layer); S.wide = view.over.clientWidth >= WIDE;
      paint();
      const own = R.mapSet(got.kit?.parts || [], f => app.url(f.path, HERE ? 0 : 1024, f.time));
      if (!lent && Object.keys(own.files).length) shown.dressed.then(maps => { if (maps && turn === S.turn && !maps.materials.some(m => Object.keys(maps.own(m)).length)) { S.dressed = true; maps.wear(own.files, { down: own.down, only: maps.materials[0] }); } });
      for (const of of new Set(items.map(i => i.of).filter(Boolean))) {
        const other = await read(of).catch(() => null);
        if (turn !== S.turn) return;
        if (!other) S.unread.add(of);
        for (const r of other ? R.wornOf(other) : []) if (items.some(i => i.of === of && i.name === r.name)) S.rows.push(guest(r, of, other.card.name));
      }
      S.read = true;
      // what is on may weigh a lot for a page that is open from afar
      const heavy = S.items.filter(i => i.on).reduce((n, i) => n + (rowOf(idOf(i)) ? R.wornFiles(rowOf(idOf(i))).body?.size || 0 : 0), 0);
      if (heavy <= HEAVY) await dress();
      else { S.told = link(`Показать то, что надето: ${number(heavy / 1048576, 0)} МБ`, () => { S.told = lent; dress(); }); paint(); }
      if (unsaved && turn === S.turn) save();
    },
    /** The places of the base have come after this look was shown: it wears them, unless something of it has been moved already. */
    anew(got) {
      if (!S.on || S.got !== got || S.was.length || S.next.has(got)) return;
      S.items = got.fitting.items.map(taken);
      if (S.wait || !S.marks) paintTold(); else dress();
    },
    leave() { if (!S.on) return; clear(); S.on = false; S.turn += 1; },
  };
}
