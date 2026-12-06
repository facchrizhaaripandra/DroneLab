// The context sent with a natural-language command (/command) must name the world being played.
import test from 'node:test';
import assert from 'node:assert/strict';
import { commandContext } from '../src/gateway.js';

const sim = { pos: [1, 5, -2], yaw: 90 };

test('a mission sends its id and its variant', () => {
  const session = { def: { id: 'm5_inspeksi' }, variant: 'jembatan', battery: { level: 81.6 } };
  assert.deepEqual(commandContext(sim, session), {
    pose: { pos: [1, 5, -2], yaw: 90 }, battery: 82, mission_id: 'm5_inspeksi', variant: 'jembatan',
  });
});

test('freeroam has no mission and no variant', () => {
  const ctx = commandContext(sim, { def: null, run: null, battery: { level: 100 } });
  assert.equal(ctx.mission_id, 'freeroam');
  assert.equal('variant' in ctx, false);
  assert.equal(commandContext(sim, null).battery, 100);
});

test('the pose is a copy, not the live simulation array', () => {
  const ctx = commandContext(sim, null);
  ctx.pose.pos[0] = 99;
  assert.equal(sim.pos[0], 1);
});

test('an official run also sends its run_id, so the gateway can add the world of that run', () => {
  const session = { def: { id: 'm4_delivery' }, variant: 'acak', runId: 'r_7', battery: { level: 50 } };
  assert.equal(commandContext(sim, session, true).run_id, 'r_7');
  assert.equal('run_id' in commandContext(sim, session, false), false); // local stub runs mean nothing to the gateway
  assert.equal('run_id' in commandContext(sim, { ...session, runId: null }, true), false);
});
