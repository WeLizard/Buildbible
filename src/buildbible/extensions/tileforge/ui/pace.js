// How finely the turning plate is drawn. A machine without a video card of its own takes seconds for a frame of it, and nothing else on
// the page moves meanwhile. So while the plate turns slowly it is drawn in fewer points, and the page gets as much time as a frame took;
// when the frames are quick again, the points come back. At rest the plate is always drawn in all of them (tileforge.js).
(function () {
'use strict';

const SMOOTH = 50, SLOW = 70, STUCK = 400, COARSEST = 0.3, QUICK = 25, CALM = 90;

/** ``fine`` — the share of the points along a side, 0.3…1. ``frame(ms)`` hears how long a frame took and answers how long to wait before
 *  the next one. ``start()`` — the plate begins to turn: its first two frames load pictures and say nothing of the machine. */
function pacer() {
  let fine = 1, top = 1, run = 0, slow = 0, quick = 0, raised = Infinity;   // ``raised``: frames since the points were added
  return {
    get fine() { return fine; },
    start() { run = slow = quick = 0; },
    frame(ms) {
      if (++run < 3) return 0;
      raised += 1;
      slow = ms > SLOW ? slow + 1 : 0;
      quick = ms <= QUICK ? quick + 1 : 0;
      if (slow >= 3 || (slow === 2 && ms > STUCK)) {     // one slow frame is a hiccup of the machine, not its strength
        if (raised < CALM) top = Math.max(COARSEST, fine * 0.8);   // so many points were too many
        fine = Math.max(COARSEST, fine * Math.max(0.5, Math.sqrt(SMOOTH / ms)));
        slow = 0;
      } else if (quick >= CALM && fine < top) {
        fine = Math.min(top, fine * 1.25); quick = 0; raised = 0;
      }
      return fine < 1 && ms > SLOW ? Math.min(ms, 1000) : 0;
    },
  };
}

globalThis.BBPace = { pacer, COARSEST, CALM };
})();
