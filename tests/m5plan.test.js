// Contract v0.3: M5 plans (mock planner B), replan for M4 and M5, and detect("defect") within mark range.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { canSee, visibleObjects } from '../src/vision.js';
import { INSPECT, inspectionState } from '../src/scoring.js';
import { parse } from '../src/dsl.js';
import { headlessConfig, runHeadless } from '../src/headless.js';
import { createMockServer, mockPlan } from '../mock-server/server.js';
import { makeRunConfig } from '../src/scenarios.js';
import { withPickedParcels } from '../src/parcelpick.js';

const world = (v) => JSON.parse(readFileSync(new URL(`../backend/worlds/m5_inspeksi__${v}.json`, import.meta.url), 'utf8'));
const withoutDefects = (config) => { const { defects, ...mission } = config.mission; return { ...config, mission }; };

test('detect("defect") only sees defects within mark range, like mark() in the score', () => {
  const cfg = world('gedung').config;
  const d = cfg.mission.defects[0];
  const yaw = (Math.atan2(-d.nx, d.nz) * 180) / Math.PI;
  const at = (dist) => [d.x + d.nx * dist, d.y, d.z + d.nz * dist];
  assert.equal(canSee('defect', at(5), yaw, cfg, [], { pitch: 0 }), true);
  const far = at(INSPECT.mark_range + 4);
  const seen = visibleObjects({ pos: far, yaw, pitch: 0, zoom: 1 }, cfg).filter((v) => v.label === 'defect');
  assert.ok(seen.some((v) => v.id === d.id), 'the camera still shows it');
  assert.ok(seen.every((v) => v.dist > INSPECT.mark_range));
  assert.equal(canSee('defect', far, yaw, cfg, [], { pitch: 0 }), false);
});

test('mock M5 plan: panels only, parts of at most 60 statements', () => {
  const cfg = world('gedung').config;
  const plan = mockPlan('m5_inspeksi', cfg);
  assert.deepEqual(plan, mockPlan('m5_inspeksi', withoutDefects(cfg)), 'the defects are not used');
  assert.equal(plan.meta.method, 'inspect');
  assert.equal(plan.waypoints.length, cfg.mission.panels.length);
  for (const src of plan.scripts) {
    const r = parse(src);
    assert.ok(r.ok, JSON.stringify(r.errors));
    assert.ok(r.count <= 60);
  }
});

test('mock M5 plan flown headless: every panel, every defect, no wrong mark, no collision', () => {
  const wf = world('gedung-acak');
  const cfg = headlessConfig(wf);
  const plan = mockPlan('m5_inspeksi', withoutDefects(wf.config));
  const r = runHeadless('m5_inspeksi', cfg, plan.scripts);
  assert.equal(r.parts_run, plan.scripts.length);
  const st = inspectionState(cfg, r.log);
  assert.equal(st.panels.size, wf.config.mission.panels.length);
  assert.equal(st.marked.size, wf.config.mission.defects.length);
  assert.equal(st.wrong, 0);
  assert.equal(r.log.filter((e) => e.type === 'collision').length, 0);
});

test('mock replan M5 leaves out the panels already photographed', () => {
  const cfg = world('gedung').config;
  const plan = mockPlan('m5_inspeksi', cfg, { part_done: 1, panels_done: [1, 2, 3, 4], detections: [] });
  assert.equal(plan.meta.method, 'replan');
  assert.deepEqual(plan.waypoints.map((w) => w.params.panel).sort((a, b) => a - b), cfg.mission.panels.map((p) => p.id).filter((id) => id > 4));
});

test('mock replan M4 leaves out delivered parcels and drops the one being carried', () => {
  const cfg = withPickedParcels(makeRunConfig('m4_delivery', 42, 'acak'));
  const [p1, p2, p3] = cfg.mission.parcels;
  const plan = mockPlan('m4_delivery', cfg, { parcels_done: [p1.id], carrying: true, parcel_index: 1 });
  assert.equal(plan.meta.method, 'replan');
  const acts = plan.script.split('\n').filter((l) => /^(pickup|drop)\(/.test(l));
  assert.deepEqual(acts, ['drop();', 'pickup();', 'drop();']); // p2 is on board, then p3
  assert.ok(plan.script.includes(`goto(${Math.round(p2.drop.x * 10) / 10}, ${Math.round(p2.drop.z * 10) / 10}`));
  assert.ok(plan.script.includes(`goto(${Math.round(p3.pickup.x * 10) / 10}, ${Math.round(p3.pickup.z * 10) / 10}`));
});

test('mock detector with MOCK_DEFECTS: a defect with its kind (v0.3)', async () => {
  const { server } = createMockServer({ ai: true, defects: true });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const url = `http://127.0.0.1:${server.address().port}/api/v1/detect`;
  const ask = () => fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{"image":"a"}' }).then((r) => r.json());
  const [a, b] = [await ask(), await ask()];
  assert.deepEqual([a.objects[0].kind, b.objects[0].kind], ['retak', 'karat']);
  assert.equal(a.objects[0].label, 'defect');
  assert.equal(a.objects[0].kind_score, 0.9);
  await new Promise((r) => { server.closeAllConnections?.(); server.close(r); });
});
