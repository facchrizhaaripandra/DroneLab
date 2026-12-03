// backend/contracts/sim-params.json is the one place other teams read the simulator's numbers from.
// This test fails when a number in the simulator code and the file drift apart.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { PHYS } from '../src/config.js';
import { MAX_STATEMENTS } from '../src/dsl.js';
import { NEAR_ALT, ZONE_MARGIN } from '../src/missions.js';
import { SPRAY_ENV, SWATH, swathWidth, FALL_SPEED, SPRAY_RADIUS_CELLS, MAX_SPRAY_STEP } from '../src/agri.js';
import { DEFAULT_BATTERY } from '../src/battery.js';
import { REFILL_RADIUS } from '../src/scoring.js';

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
