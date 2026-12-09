import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fieldPool, pickField, withPickedField } from '../src/fieldpick.js';
import { FIELD_POOLS } from '../src/fieldpools.js';
import { makeRunConfig } from '../src/scenarios.js';
import { createStubGateway } from '../src/gateway.js';

const meta = JSON.parse(fs.readFileSync(new URL('../public/scenes/s5_sawah/scene.json', import.meta.url), 'utf8'));

test('the stored pool is the one scene.json gives (run scripts/field_pool.mjs after a re-export)', () => {
  const m = makeRunConfig('m3_agri', 42, 'sawah').mission;
  assert.deepEqual(FIELD_POOLS.s5_sawah, fieldPool(meta.paddies, { noSpray: m.noSpray, cell: m.field.cell, y: m.field.y }));
});

test('targets lie inside petak without scarecrow or tractor, on whole dose cells', () => {
  const free = meta.paddies.filter((p) => !p.blocked.some((b) => /scarecrow|tractor/.test(b)));
  for (const c of FIELD_POOLS.s5_sawah) {
    const f = c.field;
    for (const a of [0, 1]) assert.ok(Number.isInteger((f.max[a] - f.min[a]) / f.cell));
    const inside = free.filter((p) => p.min[0] < f.max[0] && p.max[0] > f.min[0] && p.min[1] < f.max[1] && p.max[1] > f.min[1]);
    assert.equal(inside.length, c.paddies);
    for (const p of inside) assert.ok(f.min[0] >= Math.min(...inside.map((q) => q.min[0])) && f.max[0] <= Math.max(...inside.map((q) => q.max[0])));
  }
  const hut = FIELD_POOLS.s5_sawah.filter((c) => c.noSpray.length);
  assert.ok(hut.length > 0, 'petak di sekitar gubuk tetap bisa jadi target, dengan zona larangan semprot');
});

test('pickField: one petak below 0.6, two petak above (the gateway uses the same rule)', () => {
  const pool = FIELD_POOLS.s5_sawah;
  const seq = (...v) => () => v.shift();
  assert.equal(pickField(pool, seq(0.1, 0)).paddies, 1);
  assert.equal(pickField(pool, seq(0.9, 0.999)), pool.filter((c) => c.paddies === 2).at(-1));
});

test('every local run gets its own target, without the pool', async () => {
  const gw = createStubGateway();
  const seen = new Set();
  for (let i = 0; i < 12; i++) {
    const { config } = await gw.startRun({ mission_id: 'm3_agri', variant: 'sawah' });
    assert.equal(config.mission.fieldPool, undefined);
    seen.add(JSON.stringify(config.mission.field));
  }
  assert.ok(seen.size > 1);
  const lahan = makeRunConfig('m3_agri', 42, 'lahan');
  assert.equal(withPickedField(lahan), lahan, 'lahan keeps its own generated field');
});
