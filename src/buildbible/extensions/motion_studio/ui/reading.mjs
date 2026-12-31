// How the page reads what takes seconds: never the same thing twice at once, and a list says what it lacks.

/** `read` is not run beside itself: two at once only slow each other. Asked for meanwhile, it is read once more after, since the first may
 *  have begun before the last change, and everyone who asked waits for that. Another `era` (another project) waits for nobody. */
export function oneAtATime(era, read) {
  let turn = null;
  const ask = () => {
    if (turn?.era === era()) { turn.again = true; return turn.done; }
    const mine = turn = { era: era(), again: false };
    mine.done = (async () => {
      try { do { mine.again = false; await read(); } while (mine.again && mine.era === era()); } finally { if (turn === mine) turn = null; }
    })();
    return mine.done;
  };
  return Object.assign(ask, { busy: () => turn?.era === era() });
}

/** The files that `ask` finds in the folders of a project. A folder that did not answer, or was not walked to its end, keeps the ones known
 *  `before` too: nothing leaves the list because the disk was busy. `unread` names such folders; `large` — those walked whole that hold more
 *  files than an answer brings. `current` false ends the search. */
export async function findFiles(sources, before, ask, current = () => true) {
  const found = new Map(), unread = [], large = [];
  for (const src of sources) {
    const key = path => `${src.id}:${path}`, name = src.name || src.id;
    let got = null;
    try { got = await ask(src); } catch (e) { unread.push(`Папка «${name}» не прочитана: ${e.message}`); }
    if (!current()) break;
    for (const f of got?.files || []) found.set(key(f.path), { source: src.id, temp: Boolean(src.temp), path: f.path, name: f.name || f.path.split('/').pop(), size: f.size, modified: f.modified });
    if (got?.stopped) unread.push(`Папка «${name}» прочитана не до конца: компьютер занят`);
    else if (got?.unread) unread.push(`В папке «${name}» не открылись вложенные папки: ${got.unread}`);
    else if (got?.truncated) large.push(`В папке «${name}» файлов очень много: здесь ${got.files.length} самых новых.`);
    if (!got || got.stopped || got.unread) for (const f of before) if (f.source === src.id && !found.has(key(f.path))) found.set(key(f.path), f);
  }
  return { files: [...found.values()], unread, large: large.join(' ') };
}
