import test from 'node:test';
import assert from 'node:assert/strict';
import { markerTargets, nearFade, beaconShape, createDeliveryMarkers } from '../src/beacon.js';

test('only the next target shows: pickup first, then drop, then nothing', () => {
  assert.deepEqual(markerTargets(null), { pickup: 'active', drop: 'hidden' });
  assert.deepEqual(markerTargets({ carrying: false, delivered: false }), { pickup: 'active', drop: 'hidden' });
  assert.deepEqual(markerTargets({ carrying: true, delivered: false }), { pickup: 'done', drop: 'active' });
  assert.deepEqual(markerTargets({ carrying: false, delivered: true }), { pickup: 'done', drop: 'done' });
});

test('the beam fades near the target so the landing spot stays visible', () => {
  assert.equal(nearFade(1000, 3), 1);
  assert.equal(nearFade(18, 3), 1);
  assert.equal(nearFade(6, 3), 0.25);
  assert.equal(nearFade(0, 3), 0.25);
  const mid = nearFade(12, 3);
  assert.ok(mid > 0.25 && mid < 1);
});

test('a target rises when it appears and collapses into the ground when done', () => {
  assert.deepEqual(beaconShape('hidden', 5), { height: 0, ring: 0 });
  assert.equal(beaconShape('active', 0).height, 0);
  assert.equal(beaconShape('active', 2).height, 1);
  assert.equal(beaconShape('done', 0).height, 1);
  assert.equal(beaconShape('done', 5).height, 0);
  assert.equal(beaconShape('done', 5).ring, 0);
});

test('markers follow the run: pickup beam gone after the claws close, drop beam gone after delivery', () => {
  const mission = { pickup: { x: -29, z: 2, r: 3 }, drop: { x: -57, z: -125, r: 4 } };
  const mk = createDeliveryMarkers(mission, (x) => (x < -40 ? 1.5 : 0.2));
  assert.equal(mk.pickup.group.position.y, 0.2);
  assert.equal(mk.drop.group.position.y, 1.5);
  const far = { x: 0, y: 30, z: 0 };
  const run = { carrying: false, delivered: false };
  mk.update(0, far, run); mk.update(1, far, run);
  assert.equal(mk.pickup.group.visible, true);
  assert.equal(mk.drop.group.visible, false);
  run.carrying = true;
  mk.update(2, far, run); mk.update(4, far, run);
  assert.equal(mk.pickup.group.visible, false);
  assert.equal(mk.drop.group.visible, true);
  run.carrying = false; run.delivered = true;
  mk.update(5, far, run); mk.update(7, far, run);
  assert.equal(mk.pickup.group.visible, false);
  assert.equal(mk.drop.group.visible, false);
  // a new run in the same world brings the pickup back
  run.delivered = false;
  mk.update(8, far, run); mk.update(9, far, run);
  assert.equal(mk.pickup.group.visible, true);
});
