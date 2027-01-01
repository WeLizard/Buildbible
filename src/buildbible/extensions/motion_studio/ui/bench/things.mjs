// The bench and the cards of things (V-140): files of packages among the files of the project, and what a clip of the
// bench was made from, by the names the Studio gives to files. No DOM: tests read it.

/** Models of packages as the lists of the bench hold files; `rows` come from /conveyor/packages. */
export const packModels = rows => (rows || []).filter(f => f.kind === 'model').map(f => ({ source: 'companion', path: f.path.replace(/^companion:/, ''), name: f.file, pack: f }));

/** «Сторож · Модель со скелетом, посылка 3» for a file of a package, its own name and folder for any other; the sum that names the
 *  folder of a kept version is cut to what tells it from its neighbours. */
export const titleOf = f => (f.pack ? `${f.pack.name} · ${wordsOf(f.pack)}` : `${f.name} (${f.path.slice(0, -f.name.length - 1).replace(/\/revs\/([0-9a-f]{6})[0-9a-f]{58}$/, ', версия $1')})`);
export const wordsOf = p => `${p.title}${p.label ? ` «${p.label}»` : ''}, посылка ${p.version}${p.state === 'waiting' ? ', ждёт решения' : ''}`;

/** A name inside the key of a job, as short as the key wants it: cut between letters, so that it is read back. */
export function keyPart(name, most) {
  const letters = [...String(name)];
  while (encodeURIComponent(letters.join('')).length > most) letters.pop();
  return encodeURIComponent(letters.join(''));
}

const KEPT = /^(assets\/[^/]+\/revs\/[^/]+\/[^/]+|jobs\/[^/]+\/.+|packages\/[^/]+\/v\d+\/[^/]+)$/;
/** The files an assembly is made from. A ready figure and a folder outside the project are left out: nothing is known of them. */
export function madeFrom(doc) {
  const files = [doc.character, doc.base, ...(doc.strips || []).map(s => s.src)].filter(f => f?.path && (f.root === 'product' || (f.root === 'companion' && KEPT.test(f.path))));
  return [...new Set(files.map(f => `${f.root}:${f.path}`))];
}
