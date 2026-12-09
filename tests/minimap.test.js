// Minimap goal: what the header and the route line point at, per mission state (minimap.js mapTarget).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mapTarget, mapZoom } from '../src/minimap.js';

const run = (id, extra = {}) => ({ def: { id }, done: false, carrying: false, delivered: false, found: new Set(), phase: 0, ...extra });

test('M4: pickup first, then the drop zone, then home', () => {
  const cfg = { mission: { pickup: { x: 10, z: 0 }, drop: { x: 0, z: -50 } } };
  let g = mapTarget(run('m4_delivery'), cfg, [], [0, 5, 0]);
  assert.equal(g.kind, 'pickup'); assert.equal(g.dist, 10);
  g = mapTarget(run('m4_delivery', { carrying: true }), cfg, [], [0, 5, 0]);
  assert.equal(g.kind, 'drop'); assert.equal(g.dist, 50);
  g = mapTarget(run('m4_delivery', { delivered: true }), cfg, [], [3, 5, 4]);
  assert.equal(g.kind, 'home'); assert.equal(g.dist, 5);
});

test('M3: the field (distance 0 inside it), home when the tank is empty', () => {
  const cfg = { mission: { field: { min: [10, -20], max: [30, 0], cell: 2 } } };
  let g = mapTarget(run('m3_agri', { agri: { tank: 5 }, sum: { coverage: 0.4 } }), cfg, [], [0, 5, -10]);
  assert.equal(g.kind, 'field'); assert.equal(g.dist, 10); assert.equal(g.x, 10); assert.match(g.label, /40%/);
  g = mapTarget(run('m3_agri', { agri: { tank: 5 }, sum: { coverage: 0.4 } }), cfg, [], [20, 5, -10]);
  assert.equal(g.dist, 0);
  g = mapTarget(run('m3_agri', { agri: { tank: 0 } }), cfg, [], [20, 5, -10]);
  assert.equal(g.kind, 'home');
});

test('rings: next ring not passed, then home', () => {
  const rings = [{ x: 0, z: -10, passed: true }, { x: 0, z: -30, passed: false }];
  assert.equal(mapTarget(run('patroli'), {}, rings, [0, 5, 0]).dist, 30);
  rings[1].passed = true;
  assert.equal(mapTarget(run('patroli'), {}, rings, [0, 5, 0]).kind, 'home');
});

test('no goal in free flight, after the end, or while still climbing in training', () => {
  assert.equal(mapTarget(null, {}, [], [0, 0, 0]), null);
  assert.equal(mapTarget(run('m4_delivery', { done: true }), { mission: {} }, [], [0, 0, 0]), null);
  assert.equal(mapTarget(run('latihan_terbang'), {}, [], [0, 0, 0]), null);
});

test('mapZoom: closer view over and near the M3 field, normal elsewhere', () => {
  const cfg = { mission: { field: { min: [-74, -52], max: [-16, -24], cell: 2 } } };
  assert.ok(mapZoom(cfg, [-40, 6, -40]) > 2, 'above the field');
  assert.ok(mapZoom(cfg, [-10, 6, -30]) > 2, '6 m beside it');
  assert.equal(mapZoom(cfg, [0, 20, 0]), 1, 'at H, about 29 m away');
  assert.equal(mapZoom({ mission: {} }, [0, 0, 0]), 1, 'missions without a field');
  assert.equal(mapZoom(null, [0, 0, 0]), 1);
});
