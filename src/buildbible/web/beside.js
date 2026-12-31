// A file that is named inside another one: a picture or a .bin of a model, by the way from the model's folder.

/** ``rel`` — as it is written in the file, with its %20 and its ``..`` — joined to the folder; null when it leads out of the root. */
export function joinInside(dir, rel) {
  let ref = rel;
  try { ref = decodeURIComponent(rel); } catch (e) { /* keep as written */ }
  const parts = dir ? dir.split('/') : [];
  for (const part of ref.replace(/\\/g, '/').split('/')) {
    if (!part || part === '.') continue;
    if (part === '..') { if (!parts.length) return null; parts.pop(); } else parts.push(part);
  }
  return parts.join('/');
}

/** The ``resource`` of loadModel (viewer3d.js) for the model at ``path``: ``address(path)`` gives the URL of a file. The path may begin with its
 *  place («companion:…»), and then the files beside it are of the same place. What lies on another disk or on the network is left out.
 *  The model is named as well: a picture that was renamed since the file was written is found by the server beside it. */
export function besideOf(path, address) {
  const [, place = '', inner] = /^(\w{2,}:)?(.*)$/s.exec(path), dir = inner.split('/').slice(0, -1).join('/');
  return rel => {
    const at = /^[a-z]+:/i.test(rel) ? null : joinInside(dir, rel);
    if (at === null) return 'data:,';
    const url = address(place + at);
    return url.includes('?') ? `${url}&model=${encodeURIComponent(inner)}` : url;
  };
}
