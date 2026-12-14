// Contract v0.3: role C's detections in the simulator, and params.progress for an M4/M5 replan.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { project } from '../src/camera-model.js';
import { MissionRun } from '../src/missions.js';
import { makeRunConfig } from '../src/scenarios.js';
import { withPickedParcels } from '../src/parcelpick.js';
import {
  rayThrough, hitStructure, detectionEvent, mergedDetections, aiKinds, kindAccuracy, boxIou,
  deliveryProgress, inspectionProgress,
} from '../src/inspectai.js';

const world = (v) => JSON.parse(readFileSync(new URL(`../backend/worlds/m5_inspeksi__${v}.json`, import.meta.url), 'utf8')).config;
const facing = (d, dist, extra = {}) => ({
  pos: [d.x + d.nx * dist, d.y + 1, d.z + d.nz * dist], yaw: (Math.atan2(-d.nx, d.nz) * 180) / Math.PI, pitch: -5, zoom: 1, ...extra,
});

test('a box of the AI points back to the defect on the facade (inverse of project)', () => {
  const cfg = world('gedung');
  for (const d of cfg.mission.defects) {
    for (const pose of [facing(d, 5), facing(d, 8, { yaw: (Math.atan2(-d.nx, d.nz) * 180) / Math.PI + 12, zoom: 2 })]) {
      const p = project(pose, { x: d.x, y: d.y, z: d.z });
      const hit = hitStructure(rayThrough(pose, p.center[0], p.center[1]), cfg.mission.structure);
      assert.ok(hit, `defect ${d.id}`);
      assert.ok(Math.hypot(hit[0] - d.x, hit[1] - d.y, hit[2] - d.z) < 0.3, `defect ${d.id}: ${hit} vs ${[d.x, d.y, d.z]}`);
    }
  }
  const away = { pos: [0, 5, 20], yaw: 0 + 180, pitch: 0, zoom: 1 }; // looking away from the building
  assert.equal(hitStructure(rayThrough(away, 0.5, 0.5), cfg.mission.structure), null);
});

test('the detection event keeps defects only, with the kind and a position', () => {
  const cfg = world('gedung'), d = cfg.mission.defects[0];
  const photo = { t_ms: 5000, type: 'photo', pose: facing(d, 5) };
  const c = project(photo.pose, { x: d.x, y: d.y, z: d.z }).center;
  const box = [c[0] - 0.03, c[1] - 0.03, 0.06, 0.06];
  const e = detectionEvent(photo, [
    { label: 'defect', score: 0.776, box, kind: 'karat', kind_score: 0.913, world_pos: null },
    { label: 'defect', score: 0.5, box, kind: 'lubang', world_pos: [1, 2, 3] }, // C's own position wins
    { label: 'building', score: 0.9, box: [0, 0, 1, 1] },
  ], cfg.mission.structure);
  assert.equal(e.type, 'detection');
  assert.equal(e.photo_t_ms, 5000);
  assert.equal(e.objects.length, 2);
  const [a, b] = e.objects;
  assert.deepEqual([a.kind, a.kind_score, a.score], ['karat', 0.91, 0.78]);
  assert.ok(Math.hypot(a.world_pos[0] - d.x, a.world_pos[1] - d.y, a.world_pos[2] - d.z) < 0.3);
  assert.deepEqual([b.kind, b.world_pos], [null, [1, 2, 3]]);
  assert.equal(detectionEvent(photo, [{ label: 'building', box: [0, 0, 1, 1] }], cfg.mission.structure), null);
});

test('detections of the same defect merge; a mark right after the photo marks it', () => {
  const pose = { pos: [0, 9, -10], yaw: 180, pitch: 0, zoom: 1 };
  const det = (t, pos, kind, ks, score) => ({ type: 'detection', photo_t_ms: t, pose, objects: [{ label: 'defect', score, box: [0, 0, 0.1, 0.1], kind, kind_score: ks, world_pos: pos }] });
  const log = [
    det(1000, [0, 9, -15], 'retak', 0.6, 0.5),
    det(4000, [0.8, 9, -15], 'karat', 0.9, 0.7), // same defect, more certain kind
    { t_ms: 4500, type: 'mark', pose },
    det(9000, [6, 9, -15], null, null, 0.3),
    det(9500, null, 'retak', 0.8, 0.9), // no position: cannot be planned for
    { t_ms: 13000, type: 'mark', pose: { ...pose, pos: [20, 9, -10] } }, // too late, elsewhere
  ];
  assert.deepEqual(mergedDetections(log), [
    { world_pos: [0, 9, -15], kind: 'karat', kind_conf: 0.9, conf: 0.7, marked: true },
    { world_pos: [6, 9, -15], kind: null, kind_conf: null, conf: 0.3, marked: false },
  ]);
});

test('AI kinds on the end screen: matched by box overlap with the photo, accuracy over the classified ones', () => {
  const photo = { t_ms: 2000, type: 'photo', visible: [
    { label: 'defect', id: 3, box: [0.4, 0.4, 0.1, 0.1] },
    { label: 'defect', id: 5, box: [0.7, 0.2, 0.05, 0.08] },
  ] };
  const det = (box, kind, kind_score) => ({ type: 'detection', photo_t_ms: 2000, objects: [{ label: 'defect', box, kind, kind_score }] });
  const log = [photo, det([0.41, 0.41, 0.1, 0.1], 'retak', 0.6), det([0.4, 0.39, 0.1, 0.1], 'karat', 0.8), det([0.1, 0.8, 0.05, 0.05], 'retak', 0.99)];
  const kinds = aiKinds(log);
  assert.deepEqual([...kinds], [[3, { kind: 'karat', score: 0.8 }]]); // the box far from both is not matched
  assert.deepEqual(kindAccuracy([{ id: 3, kind: 'karat' }, { id: 5, kind: 'retak' }], kinds), { right: 1, total: 1 });
  assert.deepEqual(kindAccuracy([{ id: 3, kind: 'retak' }], kinds), { right: 0, total: 1 });
  assert.equal(boxIou([0, 0, 1, 1], [2, 2, 1, 1]), 0);
});

test('M4 progress: parcels done, the one on board and the running leg', () => {
  const cfg = withPickedParcels(makeRunConfig('m4_delivery', 42, 'acak'));
  const run = new MissionRun('m4_delivery', cfg);
  const sim = { mode: 'flying', pos: [0, 1.5, 0], vel: [0, 0, 0], yaw: 0, collisionCount: 0 };
  run.step(1 / 60, sim, 100, 0, 0);
  const [p1, p2] = cfg.mission.parcels;
  for (const [t, steps] of [[p1.pickup, 1], [p1.drop, 1], [p2.pickup, 1]]) {
    sim.pos = [t.x, (t.y || 0) + 1.5, t.z];
    run.t += 20; run.step(1 / 60, sim, 90, 0, 0);
    for (let i = 0; i < steps; i++) run.pickupDrop(sim);
  }
  const pr = deliveryProgress(run, 1, 61.6, [1.234, 20, -3.456]);
  assert.deepEqual(pr.parcels_done, [p1.id]);
  assert.equal(pr.carrying, true);
  assert.equal(pr.parcel_index, 1);
  assert.deepEqual([pr.leg.kind, pr.leg.parcel], ['drop', p2.id]);
  assert.ok(Number.isFinite(pr.leg.left_s));
  assert.deepEqual([pr.part_done, pr.battery, pr.pos], [1, 62, [1.23, 20, -3.46]]);
});

test('M5 progress: panels by the scorer, AI detections, never the hidden defects', () => {
  const cfg = world('gedung'), d = cfg.mission.defects[0];
  const run = new MissionRun('m5_inspeksi', cfg);
  const sim = { mode: 'flying', pos: facing(d, 5).pos, vel: [0, 0, 0], yaw: facing(d, 5).yaw, collisionCount: 0, prevYaw: facing(d, 5).yaw };
  run.gimbal = -5;
  run.step(1 / 60, sim, 100, 0, 0);
  run.photo(sim);
  const photo = run.log.findLast((e) => e.type === 'photo');
  const c = project(photo.pose, { x: d.x, y: d.y, z: d.z }).center;
  run.log.push(detectionEvent(photo, [{ label: 'defect', score: 0.8, box: [c[0] - 0.02, c[1] - 0.02, 0.04, 0.04], kind: d.kind, kind_score: 0.9 }], cfg.mission.structure));
  const pr = inspectionProgress(run, 0, 88, sim.pos);
  assert.ok(pr.panels_done.length >= 1);
  assert.equal(pr.detections.length, 1);
  assert.equal(pr.detections[0].kind, d.kind);
  const text = JSON.stringify(pr);
  assert.ok(!text.includes('"id"') && !text.includes('"size"'), 'no ground truth of the defects');
});

test('inspection report: the same AI kinds and accuracy as backend m5_inspection.py (test_m5_hand.py)', async () => {
  const { inspectionReport } = await import('../src/scoring.js');
  const cfg = { mission: {
    structure: { x: 0, z: -20, w: 10, d: 10, y0: 0, y1: 10 },
    panels: [-2, 2].map((x, i) => ({ id: i + 1, x, y: 5, z: -14.9, nx: 0, nz: 1 })),
    defects: [
      { id: 1, kind: 'retak', face: 'S', x: -2, y: 5, z: -15, size: 1.6 },
      { id: 2, kind: 'karat', face: 'S', x: 2, y: 5, z: -15, size: 0.5 },
    ],
    safe: { min: 3, max: 8 },
  } };
  const pose = { pos: [0, 5, -9.9], yaw: 0, pitch: 0, zoom: 1 };
  const det = (box, kind, kind_score, t) => ({ t_ms: t, type: 'detection', pose, photo_t_ms: 1000, objects: [{ label: 'defect', score: 0.8, box, kind, kind_score }] });
  const log = [
    { t_ms: 1000, type: 'photo', pose, speed: 0, yaw_rate: 0, visible: [
      { label: 'defect', id: 1, dist: 5, area: 0.01, box: [0.4, 0.4, 0.1, 0.1] },
      { label: 'defect', id: 2, dist: 5, area: 0.004, box: [0.7, 0.2, 0.05, 0.08] },
    ] },
    det([0.41, 0.41, 0.1, 0.1], 'karat', 0.6, 1500),
    det([0.4, 0.39, 0.1, 0.1], 'retak', 0.9, 1600),
    det([0.7, 0.2, 0.05, 0.08], 'karat', 0.7, 1700),
    det([0.1, 0.8, 0.05, 0.05], 'retak', 0.99, 1800),
    det([0.7, 0.2, 0.05, 0.08], null, null, 1900),
  ];
  const rep = inspectionReport(cfg, log);
  assert.deepEqual(rep.defects.map((d) => [d.ai_kind, d.ai_kind_score]), [['retak', 0.9], ['karat', 0.7]]);
  assert.deepEqual(rep.ai_kinds, { right: 2, total: 2 });
});
