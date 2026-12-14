// backend/contracts/sim-params.json is the one place other teams read the simulator's numbers from.
// This test fails when a number in the simulator code and the file drift apart.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { PHYS } from '../src/config.js';
import { MAX_STATEMENTS } from '../src/dsl.js';
import { NEAR_ALT, ZONE_MARGIN } from '../src/missions.js';
import { SPRAY_ENV, SWATH, swathWidth, FALL_SPEED, SPRAY_RADIUS_CELLS, MAX_SPRAY_STEP, REFILL } from '../src/agri.js';
import { DEFAULT_BATTERY, BATTERY_SWAP } from '../src/battery.js';
import { REFILL_RADIUS, M3_SCORE, INSPECT } from '../src/scoring.js';
import { getMission } from '../src/catalog.js';
import { LOAD } from '../src/load.js';

const P = JSON.parse(readFileSync(new URL('../backend/contracts/sim-params.json', import.meta.url), 'utf8'));

test('flight numbers match the flight model', () => {
  assert.equal(P.flight.max_speed, PHYS.maxSpeed);
  assert.equal(P.flight.max_climb, PHYS.maxClimb);
  assert.equal(P.flight.max_alt, PHYS.maxAlt);
  assert.deepEqual(P.flight.speed_command, { min: 0.5, max: PHYS.maxSpeed });
});

test('delivery and DSL numbers match the mission code and the parser', () => {
  assert.equal(P.delivery.near_alt, NEAR_ALT);
  assert.equal(P.delivery.zone_margin, ZONE_MARGIN);
  assert.equal(P.dsl.max_statements, MAX_STATEMENTS);
});

test('spray numbers match the M3 spray model', () => {
  assert.deepEqual(P.spray.env, { alt_min: SPRAY_ENV.altMin, alt_max: SPRAY_ENV.altMax, speed_max: SPRAY_ENV.speedMax });
  assert.deepEqual(P.spray.swath_width, SWATH);
  for (const alt of [1, 2.5, 5, 9, 20]) {
    const { factor, min, max } = P.spray.swath_width;
    assert.equal(swathWidth(alt), Math.min(Math.max(alt * factor, min), max));
  }
  assert.equal(P.spray.fall_speed, FALL_SPEED);
  assert.equal(P.spray.radius_extra_cells, SPRAY_RADIUS_CELLS);
  assert.equal(P.spray.max_step_s, MAX_SPRAY_STEP);
  assert.equal(P.spray.refill_radius, REFILL_RADIUS);
});

test('battery defaults match the battery model', () => {
  assert.deepEqual(P.battery_default, DEFAULT_BATTERY);
});

test('pad service numbers (refill and battery swap at H, R10) match the simulator', () => {
  assert.deepEqual(P.pad_service, {
    refill_base_s: REFILL.base_s, refill_full_s: REFILL.full_s,
    battery_swap_s: BATTERY_SWAP.swap_s, battery_swap_below: BATTERY_SWAP.below_pct,
  });
});

test('M3 score numbers (R10) match the scorer and the mission par time', () => {
  assert.deepEqual(P.m3_score, M3_SCORE);
  assert.equal(getMission('m3_agri').par_time_s, P.m3_score.par_time_s);
  assert.equal(getMission('m3_agri').limit_s, P.m3_score.run_limit_s);
});

test('load model numbers (0.2.3) match load.js', () => {
  assert.deepEqual(P.load, LOAD);
});

test('M5 inspection numbers (0.3) match the scorer', () => {
  assert.deepEqual(P.inspection, INSPECT);
});
