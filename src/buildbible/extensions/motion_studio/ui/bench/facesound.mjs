// The voice of a face track: the recording lies inside the track (`sound`, a data address) and is heard together with the
// movement of the lips. The clock is the clip's: the sound follows it, also after a jump and at another speed.

/** ctx: { bench } — the state of the bench: `sources.face`, `doc.face`, `t`, `playing`, `speed`. */
export function mountFaceSound({ bench: B }) {
  const S = { of: null, audio: null, url: '', era: 0, mute: false };

  function drop() {
    S.era += 1;
    S.audio?.pause();
    if (S.url) URL.revokeObjectURL(S.url);
    Object.assign(S, { audio: null, url: '' });
  }

  /** The page may not play an address with the data in it, so it becomes a file of the page. */
  async function take(track) {
    drop();
    S.of = track;
    if (!track?.sound) return;
    const { era } = S;
    try {
      const url = URL.createObjectURL(await (await fetch(track.sound)).blob());
      if (era !== S.era) { URL.revokeObjectURL(url); return; }
      S.url = url; S.audio = new Audio(url); S.audio.preload = 'auto'; S.audio.muted = S.mute;
    } catch (e) { console.info(`Звук дорожки не прочитан: ${e.message || e}`); }
  }

  return {
    has: () => Boolean(B.sources?.face?.sound),
    get muted() { return S.mute; },
    mute(on) { S.mute = on; if (S.audio) S.audio.muted = on; },
    /** Every drawn frame: what is heard is what is seen. */
    sync(here = true) {
      const track = here && B.doc?.face?.on !== false && B.doc?.face ? B.sources?.face : null;
      if ((track || null) !== S.of) take(track || null);
      const a = S.audio;
      if (!a) return;
      const { at, len, from = 0 } = B.doc.face, when = B.t - at + from, heard = B.playing && B.t >= at && B.t < at + len && when < (a.duration || Infinity);
      if (!heard) { if (!a.paused) a.pause(); return; }
      if (a.playbackRate !== B.speed) a.playbackRate = B.speed;
      if (Math.abs(a.currentTime - when) > (a.paused ? 0.02 : 0.12)) a.currentTime = when;
      if (a.paused) a.play().catch(() => {});  // a page nobody has pressed yet keeps silent
    },
    forget() { drop(); S.of = null; },
  };
}
