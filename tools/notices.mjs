// The licenses of what is built into a tool's page: NOTICE.txt beside its sources.
//   node tools/notices.mjs tools/face-capture        (after npm ci in that folder)
// Every package its page is built from, without the ones only the build needs: from the lock file, the text from the package itself.
// A package without a file of its license: Apache-2.0 has one text for all, it goes to the end; another text put in by hand is kept.
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const root = process.argv[2];
if (!root || !existsSync(join(root, 'package-lock.json'))) { console.error('usage: node tools/notices.mjs <folder with package-lock.json>'); process.exit(2); }
const lock = JSON.parse(readFileSync(join(root, 'package-lock.json'), 'utf8')).packages;
const LINE = `\n${'-'.repeat(76)}\n\n`, APACHE = 'src/buildbible/extensions/motion_studio/ui/bench/draft.LICENSE.txt';
const old = existsSync(join(root, 'NOTICE.txt')) ? readFileSync(join(root, 'NOTICE.txt'), 'utf8').replace(/\r\n/g, '\n').split(LINE) : [];
const parts = [], missing = []; let apache = false;
for (const [path, meta] of Object.entries(lock)) {
  const name = path.split('node_modules/').pop();
  if (!path || meta.dev || meta.optional || meta.peer && !existsSync(join(root, path)) || name.startsWith('@types/')) continue;
  const home = join(root, path), files = existsSync(home) ? readdirSync(home) : [];
  const texts = files.filter(f => /^(licen[sc]e|copying|notice)/i.test(f)).sort().map(f => readFileSync(join(home, f), 'utf8').replace(/\r\n/g, '\n').trim());
  const title = `${name} ${meta.version}`, kept = old.find(part => part.startsWith(`${title}\n`));
  if (texts.length) parts.push([name, `${title}\n\n${texts.join('\n\n')}\n`]);
  else if (meta.license === 'Apache-2.0') { apache = true; parts.push([name, `${title}\n\nLicensed under the Apache License, Version 2.0. The text is at the end of this file.\n`]); }
  else if (kept) parts.push([name, `${kept.trim()}\n`]);
  else missing.push(`${title} (${meta.license || 'no license named'})`);
}
parts.sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0);
if (apache) parts.push(['', `${readFileSync(APACHE, 'utf8').replace(/\r\n/g, '\n').trim()}\n`]);
writeFileSync(join(root, 'NOTICE.txt'), parts.map(p => p[1]).join(LINE));
console.log(`${join(root, 'NOTICE.txt')}: ${parts.length - apache} packages`);
if (missing.length) { console.error('put the license text in by hand, the package has none:\n  ' + missing.join('\n  ')); process.exit(1); }
