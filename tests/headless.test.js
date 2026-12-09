// Headless runner (src/headless.js, scripts/replay.mjs): a script flown without a browser gives a score.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { replay } from '../scripts/replay.mjs';
import { headlessConfig, runHeadless } from '../src/headless.js';
import { worldColliders } from '../src/colliders.js';
import { normalizeConfig, makeMissionConfig } from '../src/worldconfig.js';

const script = (name) => fs.readFileSync(new URL(`../examples/scripts/${name}.dsl`, import.meta.url), 'utf8');
const world = (id) => JSON.parse(fs.readFileSync(new URL(`../backend/worlds/${id}.json`, import.meta.url), 'utf8'));

test('M4 kota: the example script picks up and delivers inside both countdowns', () => {
  const { out } = replay('m4_delivery__kota', script('m4_kota'));
  assert.equal(out.ok, true);
  assert.equal(out.script_state, 'done');
  assert.equal(out.ended_by_player, false); // the drop finished the mission, not the end of the script
  assert.equal(out.result.completed, true);
  assert.match(out.result.breakdown.find((r) => r.name === 'Ketepatan waktu').note, /tepat waktu 2 dari 2 kaki/);
  assert.ok(out.result.score >= 95, `score ${out.result.score}`);
  assert.deepEqual(out.log.filter((e) => e.type === 'pickup' || e.type === 'drop').map((e) => e.type), ['pickup', 'drop']);
});

test('M4 acak: works on the generated city as well, also in wind', () => {
  const { out } = replay('m4_delivery/acak', script('m4_acak'), { wind: { speed: 3, dir: 45 } });
  assert.equal(out.result.completed, true);
  assert.ok(out.result.score >= 90, `score ${out.result.score}`);
});

test('M3 sawah and lahan: spraying, refills at H and a score from the spray model', () => {
  const sawah = replay('m3_agri__sawah', script('m3_sawah')).out;
  assert.equal(sawah.script_state, 'done');
  assert.ok(sawah.result.score >= 60, `sawah ${sawah.result.score}`);
  assert.ok(sawah.log.filter((e) => e.type === 'refill').length >= 2);
  const samples = sawah.log.filter((e) => e.type === 'sample' && e.spraying);
  assert.ok(samples.length > 100);
  assert.ok(samples.every((s) => Math.hypot(s.vel[0], s.vel[2]) <= 4.3), 'speed(4) keeps spraying under the envelope');
  const lahan = replay('m3_agri__lahan', script('m3_lahan'), { wind: { speed: 2, dir: 90 } }).out;
  assert.ok(lahan.result.score >= 60, `lahan ${lahan.result.score}`);
});

test('samples come every 100 ms with the fields the gateway gets', () => {
  const { out } = replay('m4_delivery__kota', script('m4_kota'));
  const s = out.log.filter((e) => e.type === 'sample');
  for (let i = 1; i < 20; i++) assert.ok(Math.abs(s[i].t_ms - s[i - 1].t_ms - 100) <= 1);
  assert.deepEqual(Object.keys(s[5]).sort(), ['battery', 'collision', 'gimbal', 'payload_kg', 'pitch', 'pos', 'roll', 'spraying', 't_ms', 'type', 'vel', 'yaw']);
});

test('the same script and wind give the same result every time', () => {
  const a = replay('m3_agri__lahan', script('m3_lahan'), { wind: { speed: 3, dir: 120 } }).out;
  const b = replay('m3_agri__lahan', script('m3_lahan'), { wind: { speed: 3, dir: 120 } }).out;
  assert.deepEqual(a.result, b.result);
  assert.equal(a.log.length, b.log.length);
});

test('a script with a syntax error is reported, not flown', () => {
  const { out } = replay('m4_delivery__kota', 'takeoff(5);\ngoto(1);');
  assert.equal(out.ok, false);
  assert.equal(out.errors[0].line, 2);
});

test('a world on a realistic map needs its scene.json', () => {
  assert.throws(() => headlessConfig(world('m3_agri__sawah'), null), /scene\.json/);
});

test('a script that stops early ends the run like the Selesai button', () => {
  const { out } = replay('m4_delivery__kota', 'takeoff(5); hover(2); land();');
  assert.equal(out.ended_by_player, true);
  assert.equal(out.finish.reason, 'completed'); // pressing Selesai counts as completed in the game too
  assert.ok(out.result.score < 70, `score ${out.result.score}`); // but nothing was delivered
});

test('worldColliders: buildings, obstacles, trees and solids, the boxes world.js uses', () => {
  const cfg = normalizeConfig(makeMissionConfig('m4_delivery', 42));
  const boxes = worldColliders(cfg);
  assert.ok(boxes.length >= cfg.buildings.length + cfg.obstacles.length);
  for (const b of boxes) assert.ok(b.min.every((v, i) => v <= b.max[i]));
  const withSolid = worldColliders({ ...cfg, solids: [{ x: 0, z: 0, w: 2, d: 2, h: 3, y0: 1, hidden: true }] });
  assert.deepEqual(withSolid.at(-1), { min: [-1, 1, -1], max: [1, 4, 1] }); // hidden solids still collide
});

test('maxSeconds stops a script that would fly forever', () => {
  const cfg = headlessConfig(world('m4_delivery__kota'), JSON.parse(fs.readFileSync(new URL('../public/scenes/s6_kota_pengiriman/scene.json', import.meta.url), 'utf8')));
  const out = runHeadless('m4_delivery', cfg, 'takeoff(5); hover(60); hover(60);', { maxSeconds: 10 });
  assert.ok(out.sim_seconds <= 10.01);
  assert.equal(out.script_state, 'running');
});
