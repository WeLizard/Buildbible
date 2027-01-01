// The picture of a film at a moment. A browser says «seeked» when it has found the place; the picture of it may come later,
// and who draws the film at once gets the one it showed before. So the frame itself is waited for.

const NEAR = 0.25;  // s: a frame that is shown at a moment began no earlier; films of a few frames a second have long ones
let told = true;    // a page that is not on a screen is told of no pictures: after the first silence they are not waited for long, till the next word

/** Winds a film to a moment and waits for its picture: after it the film can be drawn.
 *  @param longest  ms for the place to be found; `patience` — ms more for its picture: a page nobody looks at is told of none
 *  @returns whether the place was found: false when it takes too long or the film cannot be read */
export function frameAt(video, at, options) {
  const sight = watch(video);  // before the winding: a short one is over sooner than a later word would be heard
  video.currentTime = at;      // even when it is there already: the picture of a film just opened may not have come either
  return found(video, sight, options);
}

/** The same for a film somebody else winds. One that stands is ready at once. */
export async function settled(video, options) { return !video.seeking || found(video, watch(video), options); }

/** Looks out for the picture of the place the film is at. */
function watch(video) {
  const sight = { come: !video.requestVideoFrameCallback, tell() {}, drop() { if (!sight.come) video.cancelVideoFrameCallback?.(call); } };
  const ask = () => video.requestVideoFrameCallback((now, { mediaTime }) => {
    told = true;
    if (Math.abs(mediaTime - video.currentTime) < NEAR) { sight.come = true; sight.tell(); } else call = ask();
  });
  let call = sight.come ? 0 : ask();
  return sight;
}

async function found(video, sight, { longest = 6000, patience = told ? 1000 : 100 } = {}) {
  const is = await new Promise(yes => {
    const end = is => { clearTimeout(wait); video.removeEventListener('seeked', good); video.removeEventListener('error', bad); yes(is); };
    const good = () => { if (!video.seeking) end(true); }, bad = () => end(false), wait = setTimeout(bad, longest);
    video.addEventListener('seeked', good); video.addEventListener('error', bad);
  });
  if (is && !sight.come) await new Promise(yes => { const wait = setTimeout(() => { told = false; yes(); }, patience); sight.tell = () => { clearTimeout(wait); yes(); }; });
  sight.drop();
  return is;
}
