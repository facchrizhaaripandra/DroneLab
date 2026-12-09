import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pickParcels, withPickedParcels, parcelsOf, PARCELS } from '../src/parcelpick.js';
import { makeRunConfig } from '../src/scenarios.js';
import { MissionRun } from '../src/missions.js';
import { scoreFromEvents } from '../src/scoring.js';

const seq = (list) => { let i = 0; return () => list[i++ % list.length]; };
const kota = () => makeRunConfig('m4_delivery', 42, 'kota');

test('three parcels: a different depot and a different drop place each, legs within the pool limits', () => {
  for (const variant of ['kota', 'acak']) {
    const pool = makeRunConfig('m4_delivery', 42, variant).mission.spotPool;
    for (let s = 1; s <= 40; s++) {
      let a = s >>> 0; const rnd = () => ((a = (a * 1664525 + 1013904223) >>> 0) / 4294967296);
      const ps = pickParcels(pool, rnd);
      assert.equal(ps.length, PARCELS);
      assert.deepEqual(ps.map((p) => p.id), [1, 2, 3]);
      assert.equal(new Set(ps.map((p) => p.pickup.id)).size, 3, variant);
      assert.equal(new Set(ps.map((p) => p.drop.id)).size, 3, variant);
      for (const p of ps) {
        const leg = Math.hypot(p.drop.x - p.pickup.x, p.drop.z - p.pickup.z);
        assert.ok(leg >= pool.minLeg && leg <= pool.maxLeg, `${variant} leg ${leg}`);
      }
    }
  }
});

test('the draw follows a fixed rule (same as backend/app/parcelpick.py)', () => {
  const pool = kota().mission.spotPool;
  const ps = pickParcels(pool, seq([0]));
  // shuffle with 0: [a, b, c] -> [b, c, a]; then always the first unused drop whose leg fits
  assert.deepEqual(ps.map((p) => p.pickup.id), ['depo_rs', 'depo_selatan', 'depo_gudang']);
  assert.deepEqual(ps.map((p) => p.drop.id), ['rumah_sakit', 'taman', 'klinik']);
});

test('the run config keeps the parcels, drops the pool, and pickup/drop are the first parcel', () => {
  const cfg = kota();
  const out = withPickedParcels(cfg, seq([0.5]));
  assert.ok(cfg.mission.spotPool && !out.mission.spotPool);
  assert.equal(out.mission.parcels.length, 3);
  assert.deepEqual(out.mission.pickup, out.mission.parcels[0].pickup);
  assert.deepEqual(out.mission.drop, out.mission.parcels[0].drop);
  const m3 = makeRunConfig('m3_agri', 42, 'sawah');
  assert.equal(withPickedParcels(m3), m3);
  assert.deepEqual(parcelsOf({ pickup: { x: 1, z: 2, r: 3 }, drop: { x: 4, z: 5, r: 4 } }).map((p) => p.id), [1]);
});

test('every candidate spot in the city is open: no wall, roof, tree or car over it', () => {
  const pool = kota().mission.spotPool;
  const scene = JSON.parse(readFileSync(new URL('../public/scenes/s6_kota_pengiriman/scene.json', import.meta.url), 'utf8'));
  for (const s of [...pool.pickups, ...pool.drops]) {
    const y = s.y || 0, r = s.r + 1.5;
    const hit = scene.colliders.find((c) => c[4] > y + 0.3 && c[1] < y + 60 && s.x + r > c[0] && s.x - r < c[3] && s.z + r > c[2] && s.z - r < c[5]);
    assert.equal(hit, undefined, `${s.id} blocked by ${hit}`);
  }
});

// Flies the three parcels with the instant pickup/drop (same rule and events as the P key).
function flyAll(cfg) {
  const run = new MissionRun('m4_delivery', cfg);
  const sim = { pos: [0, 2, 0], mode: 'flying', yaw: 0 };
  run.step(0.1, sim, 100, 0, 0);
  for (const p of cfg.mission.parcels) {
    assert.match(run.pickupDrop({ ...sim, pos: [p.drop.x, 2, p.drop.z] }), /Terlalu jauh/); // the pickup comes first
    assert.match(run.pickupDrop({ ...sim, pos: [p.pickup.x, 2, p.pickup.z] }), /diambil/);
    run.step(0.1, sim, 100, 0, 0);
    assert.match(run.pickupDrop({ ...sim, pos: [p.drop.x + 1, (p.drop.y || 0) + 2, p.drop.z] }), /diantar/);
  }
  return run;
}

test('parcels are flown in order and the run completes after the third drop', () => {
  const cfg = withPickedParcels(kota(), seq([0.3, 0.9, 0.1, 0.6]));
  const run = new MissionRun('m4_delivery', cfg);
  const sim = { pos: [0, 2, 0], mode: 'flying', yaw: 0 };
  run.step(0.1, sim, 100, 0, 0);
  const [p1, p2] = cfg.mission.parcels;
  assert.match(run.pickupDrop({ ...sim, pos: [p2.pickup.x, 2, p2.pickup.z] }), /Terlalu jauh/); // not this one yet
  run.pickupDrop({ ...sim, pos: [p1.pickup.x, 2, p1.pickup.z] });
  run.pickupDrop({ ...sim, pos: [p1.drop.x, (p1.drop.y || 0) + 2, p1.drop.z] });
  assert.equal(run.parcelIndex, 1);
  assert.equal(run.done, false);
  const done = flyAll(withPickedParcels(kota(), seq([0.3, 0.9, 0.1, 0.6])));
  assert.equal(done.done, true);
  assert.equal(done.reason, 'completed');
  assert.deepEqual(done.log.filter((e) => e.type === 'drop').map((e) => e.parcel), [1, 2, 3]);
});

test('the helipad is reached from 2 m above the roof, not from the street', () => {
  const pool = kota().mission.spotPool;
  const heli = pool.drops.find((d) => d.id === 'helipad');
  const cfg = { ...kota(), mission: { ...kota().mission, parcels: [{ id: 1, pickup: pool.pickups[0], drop: heli }] } };
  delete cfg.mission.spotPool;
  const run = new MissionRun('m4_delivery', cfg);
  const sim = { pos: [0, 2, 0], mode: 'flying', yaw: 0 };
  run.step(0.1, sim, 100, 0, 0);
  run.pickupDrop({ ...sim, pos: [pool.pickups[0].x, 2, pool.pickups[0].z] });
  assert.equal(run.pickupDrop({ ...sim, pos: [heli.x, 50, heli.z] }), 'Terbang rendah (di bawah 3 m) dulu');
  assert.match(run.pickupDrop({ ...sim, pos: [heli.x, 42, heli.z] }), /dilepas|diantar/);
});

test('score: accuracy per parcel, full marks only when all three are delivered', () => {
  const cfg = withPickedParcels(kota(), seq([0.2, 0.7]));
  const run = flyAll(cfg);
  const fin = { reason: 'completed', t_ms: 200000, battery: 70, progress: 1 };
  const all = scoreFromEvents('m4_delivery', cfg, run.log, fin);
  const acc = all.breakdown.find((b) => b.name === 'Ketepatan');
  assert.equal(acc.points, acc.max); // 1 m from the centre counts as exact
  assert.match(acc.note, /3\/3 paket/);
  const two = run.log.filter((e) => !(e.type === 'drop' && e.parcel === 3));
  const part = scoreFromEvents('m4_delivery', cfg, two, { ...fin, reason: 'timeout' });
  const acc2 = part.breakdown.find((b) => b.name === 'Ketepatan');
  assert.ok(Math.abs(acc2.points - acc.max * 2 / 3) < 0.11);
  assert.equal(part.breakdown.find((b) => b.name === 'Waktu').points, 0);
});
