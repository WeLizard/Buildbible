// The pictures of models on the cards. They are taken here, one model after another, only for the cards in sight and only on this computer:
// a second small scene opens the file, looks at it from the corner and is put away when there is nothing left to take.
import { besideOf } from '/static/kit/kit.mjs';
import * as R from './rules.mjs';

const WIDE = 480, HIGH = 360, REST = 15000, QUIET = 450;

/** ``want(file, taken)`` — the picture of this file is wanted, ``taken(pic)`` is called when it lies on the disk; ``drop(file)`` — not any more, ``forget()`` — none of them;
 *  ``after(promise)`` — the person has asked for something heavier: it goes first. ``rootOf()`` — the place the paths are of. */
export function pictureMaker(project, tool, rootOf) {
  const line = new Map(), failed = new Set();
  let busy = false, now = '', stage = null, lib = null, box = null, rest = 0, touched = 0, first = Promise.resolve();
  for (const kind of ['pointerdown', 'wheel', 'keydown', 'scroll']) addEventListener(kind, () => { touched = performance.now(); }, { passive: true, capture: true });
  const wait = ms => new Promise(done => setTimeout(done, ms));

  async function open() {
    if (stage) return;
    lib ||= await import('/static/viewer3d.js');
    box = document.createElement('div');
    box.setAttribute('aria-hidden', 'true');
    box.style.cssText = `position:fixed;left:-${WIDE * 2}px;top:0;width:${WIDE}px;height:${HIGH}px;visibility:hidden;pointer-events:none`;
    document.body.append(box);
    stage = new lib.Stage3D(box);
    stage.paused = true; stage.renderer.setPixelRatio(1); stage.fit(); stage.setLight('studio');
  }
  function put() { stage?.dispose(); box?.remove(); stage = box = null; }

  async function take(root, file) {
    const url = path => project.url(root, path, `&v=${encodeURIComponent(file.pic)}`);
    await open();
    const got = await lib.loadModel(url(file.path), R.extOf(file.path), besideOf(file.path, url));
    await Promise.race([got.ready, wait(6000)]);
    stage.put(0, got);
    const [picture] = stage.shots(['corner'], WIDE, HIGH);
    stage.clear(0);
    if (!picture?.startsWith('data:image/webp')) throw new Error('нечего снимать');
    await project.act(tool, 'picture', { root, path: file.path, stamp: file.pic, data: picture.split(',')[1] });
  }

  async function work() {
    if (busy) return;
    busy = true; clearTimeout(rest);
    while (line.size) {
      await first;
      const calm = touched + QUIET - performance.now();
      if (calm > 0 || document.hidden) { await wait(Math.max(calm, 200)); continue; }   // a large file is read in one breath: not under his hand
      const next = line.entries().next().value;
      if (!next) continue;   // the shelf was read anew while this waited: nothing is asked for now
      const [key, { root, file, taken }] = next;
      line.delete(now = key);
      try { await take(root, file); taken(key); } catch (e) { failed.add(key); }
      now = '';
      await wait(60);
    }
    busy = false; rest = setTimeout(put, REST);
  }
  return {
    want(file, taken) {
      if (!R.pictured(file) || failed.has(file.pic) || line.has(file.pic) || now === file.pic) return;
      line.set(file.pic, { root: rootOf(), file, taken }); work();
    },
    drop(file) { line.delete(file.pic); },
    forget() { line.clear(); },
    after(promise) { first = Promise.resolve(promise).catch(() => {}); },
  };
}
