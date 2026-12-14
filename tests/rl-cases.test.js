// Contract v0.3 stage 4: replan in the headless runner (cutAtS, after, detector) and the reference flights
// for planner B in backend/contracts/rl-cases/ (scripts/make_rl_cases.mjs).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { headlessConfig, runHeadless } from '../src/headless.js';
import { mockPlan } from '../mock-server/server.js';
import { buildRlCases } from '../scripts/make_rl_cases.mjs';

const world = (name) => JSON.parse(readFileSync(new URL(`../backend/worlds/${name}.json`, import.meta.url), 'utf8'));
const withoutDefects = (config) => { const { defects, ...mission } = config.mission; return { ...config, mission }; };

test('cutAtS stops like "Rencanakan ulang" and gives the progress the simulator would send', () => {
  const wf = world('m5_inspeksi__gedung-acak');
  const cfg = headlessConfig(wf);
  const parts = mockPlan('m5_inspeksi', withoutDefects(wf.config)).scripts;
  const r = runHeadless('m5_inspeksi', cfg, parts, { cutAtS: 120, detector: 'oracle' });
  assert.ok(r.ok);
  assert.ok(r.cut.t_s >= 120 && r.cut.t_s < 120.1);
  assert.ok(r.sim_seconds < 121, 'stopped at the cut');
  const p = r.cut.progress;
  assert.equal(p.part_done, r.cut.parts_started);
  assert.ok(p.panels_done.length > 0 && p.panels_done.length < 24);
  assert.ok(p.detections.length > 0, 'the oracle detector recorded detections');
  for (const d of p.detections) {
    const near = Math.min(...wf.config.mission.defects.map((x) => Math.hypot(x.x - d.world_pos[0], x.y - d.world_pos[1], x.z - d.world_pos[2])));
    assert.ok(near < 0.5, `estimated position ${near.toFixed(2)} m from a real defect`);
  }
  assert.ok(!JSON.stringify(p).includes('"id"'), 'no ground truth in the progress');
  // without the oracle there are no detections (the headless runner has no YOLO)
  assert.deepEqual(runHeadless('m5_inspeksi', cfg, parts, { cutAtS: 120 }).cut.progress.detections, []);
  assert.equal(runHeadless('m5_inspeksi', cfg, parts, { cutAtS: 99999 }).cut, null, 'the run ended first');
});

test('after: the replan is flown on in the same run, from where the drone was cut', () => {
  const wf = world('m5_inspeksi__gedung-acak');
  const cfg = headlessConfig(wf);
  const plan = withoutDefects(wf.config);
  const parts = mockPlan('m5_inspeksi', plan).scripts;
  const first = runHeadless('m5_inspeksi', cfg, parts, { cutAtS: 120 });
  const after = mockPlan('m5_inspeksi', plan, first.cut.progress).scripts;
  const r = runHeadless('m5_inspeksi', cfg, parts, { cutAtS: 120, after });
  assert.deepEqual(r.cut, first.cut, 'the flight up to the cut is the same (deterministic)');
  assert.equal(r.finish.reason, 'completed');
  assert.ok(r.sim_seconds > 120);
  const photos = r.log.filter((e) => e.type === 'photo').map((e) => e.t_ms);
  assert.ok(photos.some((t) => t < 120000) && photos.some((t) => t > 120000), 'one log across the cut');
  const bad = runHeadless('m5_inspeksi', cfg, parts, { cutAtS: 120, after: ['takeoff(5);\nterbang();'] });
  assert.equal(bad.ok, false);
  assert.equal(bad.errors[0].part, 'rencana ulang 1');
});

test('backend/contracts/rl-cases is what scripts/make_rl_cases.mjs builds', () => {
  const built = buildRlCases();
  for (const [file, data] of Object.entries(built)) {
    const stored = JSON.parse(readFileSync(new URL(`../backend/contracts/rl-cases/${file}.json`, import.meta.url), 'utf8'));
    assert.deepEqual(stored, JSON.parse(JSON.stringify(data)), `${file}: run node scripts/make_rl_cases.mjs`);
  }
  // what the cases show: every mock route and replan finishes the mission without a collision
  for (const c of Object.values(built).flatMap((d) => d.worlds.flatMap((w) => w.cases))) {
    assert.equal(c.sim.reason, 'completed', c.name);
    assert.equal(c.sim.collisions, 0, c.name);
    if (c.sim.panels) assert.equal(c.sim.panels.covered, c.sim.panels.total, c.name);
    if (c.sim.parcels) assert.equal(c.sim.delivered, c.sim.parcels, c.name);
    if (c.kind === 'replan') assert.ok(c.cut && c.cut.progress, c.name);
  }
});
