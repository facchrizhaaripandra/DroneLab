// Rekaman hasil misi (src/debrief.js): jalur dari telemetri, M3 garis waktu dan dosis per sel, M4 kaki dan titik
// jatuh, M5 cacat yang difoto (yang belum ditemukan tidak membuka posisinya).
import test from 'node:test';
import assert from 'node:assert/strict';
import { flightTrack, mapFrame, agriDebrief, deliveryDebrief, inspectionDebrief, missionDebrief, clock } from '../src/debrief.js';
import { makeMissionConfig } from '../src/worldconfig.js';
import { parcelsOf, legsOf } from '../src/parcelpick.js';
import { visibleObjects } from '../src/vision.js';

const sample = (t, x, z, y = 10, spraying = false) => ({ type: 'sample', t_ms: t * 1000, pos: [x, y, z], vel: [3.5, 0, 0], spraying });
const ev = (t, type, x, z, extra = {}) => ({ type, t_ms: t * 1000, pose: { pos: [x, 5, z], yaw: 0, pitch: -10, zoom: 1, roll: 0 }, ...extra });

test('flightTrack: drops points closer than 1.5 m, keeps spray changes and the last sample', () => {
  const log = [sample(0, 0, 0), sample(0.1, 0.5, 0), sample(0.2, 2, 0), sample(0.3, 2.2, 0, 10, true), sample(0.4, 2.4, 0, 10, true), ev(0.4, 'photo', 0, 0)];
  const tr = flightTrack(log);
  assert.deepEqual(tr.map((p) => p.x), [0, 2, 2.2, 2.4]);
  assert.deepEqual(tr.map((p) => p.spray), [false, false, true, true]);
  assert.deepEqual(flightTrack([]), []);
});

test('mapFrame: holds H and every point, padded, with the asked aspect', () => {
  const f = mapFrame([{ x: 100, z: -40 }, { x: 140, z: -60 }], 1.2, 10);
  assert.ok(f.minX <= -10 && f.maxX >= 150 && f.minZ <= -70 && f.maxZ >= 10);
  assert.ok(Math.abs(f.w / f.h - 1.2) < 1e-9);
});

test('clock: minutes and seconds, never 60 seconds', () => {
  assert.equal(clock(599.4), '9:59');
  assert.equal(clock(59.6), '1:00');
  assert.equal(clock(0), '0:00');
});

test('M3: spray, refill and battery-swap spans in time order, cells by dose state', () => {
  const c = makeMissionConfig('m3_agri', 42, 'lahan');
  const f = c.mission.field, z = (f.min[1] + f.max[1]) / 2;
  const log = [ev(10, 'spray', f.min[0], z, { on: true })];
  for (let t = 10, x = f.min[0]; x <= f.max[0]; t += 0.1, x += 0.35) log.push(sample(t, x, z, 5, true));
  log.push(ev(40, 'spray', f.max[0], z, { on: false }), ev(80, 'refill', 0, 0, { added: 150, duration_s: 12 }), ev(95, 'battery_swap', 0, 0, { duration_s: 25 }));
  log.push(ev(100, 'spray', f.min[0], z, { on: true })); // still open at the end
  const d = agriDebrief(c, log, 120);
  assert.deepEqual(d.timeline.map((s) => s.kind), ['spray', 'refill', 'swap', 'spray']);
  assert.deepEqual([d.timeline[1].t0, d.timeline[1].t1], [68, 80]);
  assert.deepEqual([d.timeline[2].t0, d.timeline[2].t1], [70, 95]);
  assert.equal(d.timeline[3].t1, 120);
  assert.equal(d.grid.state.length, d.grid.nx * d.grid.nz);
  assert.ok(d.grid.state.some((s) => s > 0), 'some cells got spray');
  assert.ok(d.grid.state.some((s) => s === 0), 'most of the field is still dry');
  assert.ok(d.coverage > 0 && d.coverage < 0.5);
});

test('M4: leg times against their limits, drop points and their distance to the zone centre', () => {
  const c = makeMissionConfig('m4_delivery', 42);
  const ps = parcelsOf(c.mission), legs = legsOf(c.mission);
  const log = [ev(0, 'takeoff', 0, 0)];
  let t = 0;
  ps.forEach((p, i) => {
    t += 20; log.push(ev(t, 'pickup', p.pickup.x, p.pickup.z, { parcel: p.id }));
    t += 2 * legs[2 * i + 1].limit_s; // late on purpose
    log.push(ev(t, 'drop', p.drop.x + 0.6, p.drop.z + 0.8, { parcel: p.id }));
  });
  const d = deliveryDebrief(c, log);
  assert.equal(d.legs.length, 2 * ps.length);
  assert.equal(d.legs[0].dur_s, 20);
  assert.equal(d.legs[1].late, true);
  assert.ok(Math.abs(d.parcels[0].dist - 1) < 1e-9);
  const none = deliveryDebrief(c, [ev(0, 'takeoff', 0, 0)]);
  assert.equal(none.parcels[0].at, null);
  assert.equal(none.legs[0].dur_s, null);
});

test('M5: a photographed defect shows its place, the others stay hidden', () => {
  const c = makeMissionConfig('m5_inspeksi', 42, 'gedung');
  const d0 = c.mission.defects[0];
  const pos = [d0.x + d0.nx * 5, d0.y, d0.z + d0.nz * 5];
  const yaw = (Math.atan2(d0.x - pos[0], -(d0.z - pos[2])) * 180) / Math.PI;
  const pose = { pos, yaw, pitch: 0, zoom: 1, roll: 0 };
  const visible = visibleObjects(pose, c, {});
  assert.ok(visible.some((v) => v.label === 'defect' && v.id === d0.id), 'test pose sees the defect');
  const log = [{ type: 'photo', t_ms: 33000, pose, visible, speed: 0, yaw_rate: 0 }];
  const r = inspectionDebrief(c, log);
  const seen = r.defects.find((d) => d.id === d0.id), other = r.defects.find((d) => !d.photographed);
  assert.equal(seen.photo_t_ms, 33000);
  assert.ok(Number.isFinite(seen.x) && seen.face);
  assert.equal(other.x, undefined);
  assert.equal(other.photo_t_ms, null);
});

test('M5 (v0.3): the AI kind of a found defect on its card, with the share the AI got right', async () => {
  const { debriefPanelHtml } = await import('../src/debriefview.js');
  const c = makeMissionConfig('m5_inspeksi', 42, 'gedung');
  const d0 = c.mission.defects[0];
  const pos = [d0.x + d0.nx * 5, d0.y, d0.z + d0.nz * 5];
  const pose = { pos, yaw: (Math.atan2(d0.x - pos[0], -(d0.z - pos[2])) * 180) / Math.PI, pitch: 0, zoom: 1, roll: 0 };
  const visible = visibleObjects(pose, c, {});
  const box = visible.find((v) => v.id === d0.id).box;
  const wrong = d0.kind === 'retak' ? 'karat' : 'retak';
  const det = (kind, kind_score) => ({ type: 'detection', t_ms: 33400, photo_t_ms: 33000, pose, objects: [{ label: 'defect', score: 0.8, box, kind, kind_score }] });
  const photo = { type: 'photo', t_ms: 33000, pose, visible, speed: 0, yaw_rate: 0 };
  const right = inspectionDebrief(c, [photo, det(d0.kind, 0.91)]);
  assert.deepEqual(right.defects.find((d) => d.id === d0.id).ai, { kind: d0.kind, score: 0.91, right: true });
  assert.deepEqual(right.aiKinds, { right: 1, total: 1 });
  const html = debriefPanelHtml({ inspection: inspectionDebrief(c, [photo, det(wrong, 0.55)]) });
  assert.match(html, new RegExp(`AI: ${wrong} 55% ✗`));
  assert.match(html, /jenis menurut AI benar 0 dari 1/);
  assert.doesNotMatch(debriefPanelHtml({ inspection: inspectionDebrief(c, [photo]) }), /AI:|menurut AI/);
});

test('missionDebrief: the frame holds the mission objects; other missions get only track and frame', () => {
  const c = makeMissionConfig('m4_delivery', 42);
  const d = missionDebrief('m4_delivery', c, [sample(0, 0, 0), sample(1, 5, 5)], 1);
  for (const p of d.delivery.parcels) assert.ok(p.drop.x >= d.frame.minX && p.drop.x <= d.frame.maxX && p.drop.z >= d.frame.minZ && p.drop.z <= d.frame.maxZ);
  const pr = missionDebrief('patroli', makeMissionConfig('patroli', 42), [sample(0, 0, 0)], 1);
  assert.equal(pr.agri, undefined);
  assert.equal(pr.track.length, 1);
});

test('result screen: two columns with the debrief, the M5 report table gives way to photo cards', async () => {
  const { resultSpec } = await import('../src/screens.js');
  const { getMission } = await import('../src/missions.js');
  const { debriefPanelHtml } = await import('../src/debriefview.js');
  const c = makeMissionConfig('m5_inspeksi', 42, 'gedung');
  const d = missionDebrief('m5_inspeksi', c, [sample(0, 0, 0)], 12);
  d.thumbs = new Map();
  const res = { score: 10, grade: null, breakdown: [], report: { coverage: 0, panels: { covered: 0, total: 24 }, defects: [{ id: 1, kind: 'retak', severity: 'berat', photographed: false, marked: false, pos: [0, 0, 0] }] } };
  const with_ = resultSpec(getMission('m5_inspeksi'), 'completed', res, false, {}, d);
  assert.equal(with_.wide, true);
  assert.match(with_.body, /id="dbf-map"/);
  assert.doesNotMatch(with_.body, /Laporan inspeksi/);
  assert.match(with_.body, /belum ditemukan/);
  const plain = resultSpec(getMission('m5_inspeksi'), 'completed', res, false, {});
  assert.equal(plain.wide, false);
  assert.match(plain.body, /Laporan inspeksi/);
  // text from the world is escaped
  const m4 = missionDebrief('m4_delivery', makeMissionConfig('m4_delivery', 42), [], 0);
  m4.delivery.legs[0].name = '<b>x</b>';
  assert.doesNotMatch(debriefPanelHtml(m4), /<b>x<\/b>/);
});
