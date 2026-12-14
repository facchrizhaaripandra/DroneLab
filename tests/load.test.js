// Beban dan baterai lemah memotong laju (src/load.js), di model terbang dan di perintah speed(v).
import test from 'node:test';
import assert from 'node:assert/strict';
import { LOAD, loadKg, batterySag, loadFactors } from '../src/load.js';
import { Flight } from '../src/flight.js';
import { PHYS, STEP } from '../src/config.js';
import { MissionRun } from '../src/missions.js';
import { makeMissionConfig } from '../src/worldconfig.js';

test('loadKg: parcel while carrying plus water in the tank', () => {
  assert.equal(loadKg(null), 0);
  const m4 = new MissionRun('m4_delivery', makeMissionConfig('m4_delivery', 42));
  assert.equal(loadKg(m4), 0);
  m4.carrying = true;
  assert.equal(loadKg(m4), m4.config.mission.payload_kg);
  const m3 = new MissionRun('m3_agri', makeMissionConfig('m3_agri', 42, 'lahan'));
  assert.equal(loadKg(m3), LOAD.water_kg_full);
  m3.agri.tank = m3.agri.m.dose.capacity / 4;
  assert.ok(Math.abs(loadKg(m3) - LOAD.water_kg_full / 4) < 1e-12);
});

test('batterySag: full above the threshold, down to sag_min at 0 %', () => {
  assert.equal(batterySag(100), 1);
  assert.equal(batterySag(LOAD.sag_from_pct), 1);
  assert.equal(batterySag(0), LOAD.sag_min);
  assert.ok(Math.abs(batterySag(LOAD.sag_from_pct / 2) - (1 + LOAD.sag_min) / 2) < 1e-12);
});

test('loadFactors: empty drone is untouched, design load costs speed_loss, more load does not cost more', () => {
  assert.deepEqual(loadFactors(0, 100), { speedScale: 1, climbScale: 1, kg: 0, sag: 1 });
  const full = loadFactors(LOAD.max_load_kg, 100);
  assert.ok(Math.abs(full.speedScale - (1 - LOAD.speed_loss)) < 1e-12);
  assert.ok(Math.abs(full.climbScale - (1 - LOAD.climb_loss)) < 1e-12);
  assert.equal(loadFactors(LOAD.max_load_kg * 3, 100).speedScale, full.speedScale);
  assert.ok(Math.abs(loadFactors(0, 0).speedScale - LOAD.sag_min) < 1e-12);
});

test('M4 leg limits still hold: with the parcel the drone is faster than the 5 m/s they assume', async () => {
  const { LEG_SPEED } = await import('../src/parcelpick.js');
  const cfg = makeMissionConfig('m4_delivery', 42);
  assert.ok(PHYS.maxSpeed * loadFactors(cfg.mission.payload_kg, 100).speedScale > LEG_SPEED);
});

// Full stick forward for 4 s; returns the horizontal speed reached.
function topSpeed(load) {
  const sim = new Flight();
  sim.mode = 'flying'; sim.pos = [0, 10, 0];
  if (load) sim.load = load;
  sim.applyAction({ yaw: 0, climb: 0, strafe: 0, forward: 1 });
  for (let i = 0; i < 4 / STEP; i++) sim.step(STEP, []);
  return Math.hypot(sim.vel[0], sim.vel[2]);
}

test('Flight: a loaded drone flies slower at full stick', () => {
  const free = topSpeed(null), loaded = topSpeed(loadFactors(LOAD.max_load_kg, 100));
  assert.ok(Math.abs(free - PHYS.maxSpeed) < 0.1, `free ${free}`);
  assert.ok(Math.abs(loaded - PHYS.maxSpeed * (1 - LOAD.speed_loss)) < 0.1, `loaded ${loaded}`);
});

test('headless: the same script carries the parcel more slowly than before the load model', async () => {
  const { headlessConfig, runHeadless } = await import('../src/headless.js');
  const { readFileSync } = await import('node:fs');
  const world = JSON.parse(readFileSync(new URL('../backend/worlds/m4_delivery__kota.json', import.meta.url), 'utf8'));
  const scene = JSON.parse(readFileSync(new URL(`../public/scenes/${world.config.scene}/scene.json`, import.meta.url), 'utf8'));
  const script = readFileSync(new URL('../examples/scripts/m4_kota.dsl', import.meta.url), 'utf8');
  const out = runHeadless('m4_delivery', headlessConfig(world, scene), script);
  assert.equal(out.ok, true);
  const pick = out.log.find((e) => e.type === 'pickup'), drop = out.log.find((e) => e.type === 'drop');
  const carried = out.log.filter((e) => e.type === 'sample' && e.t_ms > pick.t_ms && e.t_ms < drop.t_ms);
  const fastest = Math.max(...carried.map((e) => Math.hypot(e.vel[0], e.vel[2])));
  const cap = PHYS.maxSpeed * loadFactors(world.config.mission.payload_kg, 100).speedScale;
  assert.ok(fastest <= cap + 0.3, `fastest ${fastest} cap ${cap}`);
  assert.ok(fastest > cap - 1, 'the drone still uses most of what it has');
});
