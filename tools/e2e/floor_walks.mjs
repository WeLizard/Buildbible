// Two walks for the browser check of the floor (motion_floor_check.py): the figure of the workshop with his feet where the
// numbers put them, one on the spot and one that travels. node tools/e2e/floor_walks.mjs FOLDER
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { walker } from '../../tests/motion_man.mjs';
const { bake, fileOf } = await import('../../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');

const man = readFileSync(new URL('../../src/buildbible/extensions/motion_studio/ui/figures/man.glb', import.meta.url)), body = man.buffer.slice(man.byteOffset, man.byteOffset + man.length);
for (const [name, how] of [['on_the_spot', { inPlace: true }], ['travels', {}]]) writeFileSync(join(process.argv[2], `${name}.glb`), Buffer.from(fileOf(bake(await walker({ speed: 1.3, steps: 2, ...how }), name), body)));
