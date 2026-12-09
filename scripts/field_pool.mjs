// Writes src/fieldpools.js: the spray-target candidates (1 or 2 neighbouring petak) of every realistic M3 map,
// built from the petak list in public/scenes/<id>/scene.json (scripts/blender/s5_v07.py).
//   node scripts/field_pool.mjs
// Run it again after re-exporting a sawah scene; then node scripts/export_worlds.mjs.
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { SCENARIOS } from '../src/scenarios-data.js';
import { fieldPool } from '../src/fieldpick.js';

const root = new URL('../', import.meta.url);

export function buildPools() {
  const pools = {};
  for (const entry of Object.values(SCENARIOS)) {
    const m = entry.mission;
    if (!m || !m.field || !entry.scene) continue;
    const meta = JSON.parse(readFileSync(new URL(`public/scenes/${entry.scene}/scene.json`, root), 'utf8'));
    if (!(meta.paddies || []).length) continue;
    pools[entry.scene] = fieldPool(meta.paddies, { noSpray: m.noSpray, cell: m.field.cell, y: m.field.y });
  }
  return pools;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const pools = buildPools();
  const body = Object.entries(pools).map(([id, list]) => ` ${JSON.stringify(id)}: [\n${list.map((c) => `  ${JSON.stringify(c)},`).join('\n')}\n ],`).join('\n');
  writeFileSync(new URL('src/fieldpools.js', root),
    `// Dibuat oleh scripts/field_pool.mjs dari daftar petak scene.json. Jangan diubah tangan.\n` +
    `// Calon area semprot M3 per peta: 1 petak atau 2 petak berdampingan (lihat fieldpick.js).\nexport const FIELD_POOLS = {\n${body}\n};\n`);
  console.log(Object.entries(pools).map(([id, l]) => `${id}: ${l.length} calon`).join(', '));
}
