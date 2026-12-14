// "Rencanakan jalur": gateway.plan() never throws, planForEditor() turns the answer into editor parts,
// and the mock server answers /api/v1/plan like the real gateway (also when started directly on Windows).
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createGateway, planForEditor, planParams, planProgress, doseGrid } from '../src/gateway.js';
import { makeAgri } from '../src/agri.js';
import { createMockServer, mockPlan } from '../mock-server/server.js';
import { parse } from '../src/dsl.js';
import { makeRunConfig } from '../src/scenarios.js';
import { sceneFromMeta } from '../src/terrain.js';
import fs from 'node:fs';

// The editor checks goto against the map of the scene (realSceneConfig), not the raw config.bounds.
const boundsOf = (cfg) => (cfg.scene ? sceneBounds(cfg.scene) : cfg.bounds);
const sceneBounds = (id) => sceneFromMeta(JSON.parse(fs.readFileSync(new URL(`../public/scenes/${id}/scene.json`, import.meta.url), 'utf8'))).bounds;

const json = (status, body) => ({ ok: status < 400, status, json: async () => body });
const health = json(200, { status: 'ok', ai: 'ok' });
async function gatewayAnswering(planAnswer) {
  const sent = [];
  const fetchImpl = async (url, opts) => {
    if (url.endsWith('/health')) return health;
    sent.push(JSON.parse(opts.body));
    if (planAnswer instanceof Error) throw planAnswer;
    return planAnswer;
  };
  const gw = createGateway('http://gw.test', { fetchImpl, WebSocketImpl: class { close() {} } });
  await gw.check();
  return { gw, sent };
}
const PLAN = { waypoints: [{ id: 0, x: 1, y: 5, z: 2, speed: 4, action: 'fly', params: {} }], stats: { length_m: 120.4, est_time_s: 33, est_energy: 2, coverage_pct: 0, compute_ms: 5 } };

test('plan(): a planner answer comes back with ok:true and the request goes to /api/v1/plan', async () => {
  const { gw, sent } = await gatewayAnswering(json(200, { ...PLAN, script: 'takeoff(5);\nland();' }));
  const body = { scenario: 'm4_delivery', world: {}, goal: {}, params: { run_id: 'r_1' } };
  const r = await gw.plan(body);
  assert.equal(r.ok, true);
  assert.equal(r.script, 'takeoff(5);\nland();');
  assert.deepEqual(sent, [body]);
});

test('plan(): a rejection keeps the planner message, a dead planner says so, nothing throws', async () => {
  const rej = await (await gatewayAnswering(json(422, { error: { code: 'unsupported_scenario', message: 'Belum mendukung m2_foto' } }))).gw.plan({});
  assert.deepEqual(rej, { ok: false, reason: 'rejected', code: 'unsupported_scenario', message: 'Belum mendukung m2_foto' });
  const down = await (await gatewayAnswering(json(503, { error: { code: 'planner_down', message: 'Planner tidak aktif' } }))).gw.plan({});
  assert.equal(down.reason, 'planner_down');
  const broken = await (await gatewayAnswering(json(502, { error: { code: 'planner_error', message: 'Planner gagal' } }))).gw.plan({});
  assert.equal(broken.reason, 'error');
  const net = await (await gatewayAnswering(new Error('socket hang up'))).gw.plan({});
  assert.deepEqual(net, { ok: false, reason: 'offline', message: 'Gateway tidak terjangkau' });
  const late = await (await gatewayAnswering(Object.assign(new Error('aborted'), { name: 'AbortError' }))).gw.plan({});
  assert.equal(late.reason, 'planner_down');
  const offline = createGateway('http://x', { fetchImpl: async () => { throw new Error('down'); } });
  await offline.check();
  assert.equal((await offline.plan({})).reason, 'offline');
});

test('planForEditor: one script, parts, waypoints only, warnings and errors', () => {
  const one = planForEditor({ ok: true, ...PLAN, script: 'takeoff(5);', meta: { planner: 'classical' } });
  assert.deepEqual(one.parts, ['takeoff(5);']);
  assert.match(one.lines[0].text, /classical.*120 m.*33 s/);
  const many = planForEditor({ ok: true, ...PLAN, script: 'a', scripts: ['takeoff(5);', 'land();'], warnings: ['angin kencang'] });
  assert.deepEqual(many.parts, ['takeoff(5);', 'land();']); // the parts win over the long script
  assert.ok(many.lines.some((l) => l.kind === 'warn' && l.text.includes('angin kencang')));
  assert.ok(many.lines.some((l) => l.text.includes('Bagian 1')));
  const bare = planForEditor({ ok: true, ...PLAN });
  assert.deepEqual(bare.parts, []);
  assert.match(bare.lines[0].text, /1 waypoint tanpa skrip/);
  assert.match(planForEditor({ ok: false, reason: 'offline', message: 'Gateway tidak terjangkau' }).lines[0].text, /^Planner offline/);
  assert.match(planForEditor({ ok: false, reason: 'rejected', message: 'x' }).lines[0].text, /^Planner menolak/);
});

async function boot(opts) {
  const { server } = createMockServer(opts);
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const url = `http://127.0.0.1:${server.address().port}`;
  return { url, close: () => new Promise((r) => { server.closeAllConnections?.(); server.close(r); }) };
}

test('mock server: /api/v1/plan for a running M4 run gives a script the editor accepts', async () => {
  const s = await boot({ ai: true, planner: true });
  try {
    const gw = createGateway(s.url, { WebSocketImpl: class { constructor() { throw new Error('no ws'); } } });
    await gw.check();
    const { run_id, config } = await gw.startRun({ mission_id: 'm4_delivery', variant: 'kota', player: 'tes' });
    const r = await gw.plan({ scenario: 'm4_delivery', world: {}, goal: {}, params: { run_id } });
    assert.equal(r.ok, true);
    assert.equal(parse(r.script, { bounds: boundsOf(config) }).ok, true);
    assert.equal(r.meta.planner, 'mock');
    const m2 = await gw.plan({ scenario: 'm2_foto', world: {}, goal: {}, params: { variant: 'hotel' } });
    assert.deepEqual([m2.reason, m2.code], ['rejected', 'unsupported_scenario']);
    const lost = await gw.plan({ scenario: 'm4_delivery', world: {}, goal: {}, params: { run_id: 'r_404' } });
    assert.deepEqual([lost.reason, lost.code], ['rejected', 'unknown_run']);
  } finally { await s.close(); }
  const down = await boot({ ai: true, planner: false });
  try {
    const gw = createGateway(down.url);
    await gw.check();
    assert.equal((await gw.plan({ scenario: 'm4_delivery', params: {} })).reason, 'planner_down');
  } finally { await down.close(); }
});

test('mock planner: the M3 rows parse, long routes are split in parts of at most 60 statements', () => {
  for (const variant of ['sawah', 'lahan']) {
    const cfg = makeRunConfig('m3_agri', 42, variant);
    const p = mockPlan('m3_agri', cfg);
    for (const part of p.scripts || [p.script]) assert.equal(parse(part, { bounds: boundsOf(cfg) }).ok, true, variant);
  }
  const wide = makeRunConfig('m3_agri', 42, 'sawah');
  wide.mission = { ...wide.mission, field: { ...wide.mission.field, min: [-90, -95], max: [90, 95] } };
  const long = mockPlan('m3_agri', wide);
  assert.ok(long.scripts.length > 1);
  assert.ok(long.scripts.every((s) => s.split('\n').length <= 60));
  assert.equal(mockPlan('m1_sar', makeRunConfig('m1_sar', 42, 'gedung')), null);
});

test('mock server starts when run directly, also with a Windows path', async () => {
  const port = String(20000 + Math.floor(Math.random() * 20000));
  const child = spawn(process.execPath, [fileURLToPath(new URL('../mock-server/server.js', import.meta.url))], { env: { ...process.env, PORT: port } });
  try {
    const line = await new Promise((resolve, reject) => {
      const t = setTimeout(() => reject(new Error('mock server did not start')), 5000);
      child.stdout.on('data', (d) => { clearTimeout(t); resolve(String(d)); });
      child.on('exit', (code) => { clearTimeout(t); reject(new Error(`exited ${code}`)); });
    });
    assert.match(line, new RegExp(`localhost:${port}`));
  } finally { child.kill(); }
});

// ---- R10: the run's wind and the dose already on the field (params.wind, params.progress) ----
test('planParams: the run (or variant) and the wind as { speed, dir } only', () => {
  const wind = { speed: 3.4, dir: 90, gust: 0.3, seed: 7.5 };
  assert.deepEqual(planParams({ runId: 'r_1', variant: 'sawah' }, true, wind), { run_id: 'r_1', wind: { speed: 3.4, dir: 90 } });
  assert.deepEqual(planParams({ runId: 'r_1', variant: 'sawah' }, false, wind), { variant: 'sawah', wind: { speed: 3.4, dir: 90 } });
  assert.deepEqual(planParams({ runId: null, variant: 'lahan' }, true, null), { variant: 'lahan' }); // no wind: none sent
});

test('doseGrid: the field grid of src/agri.js, index i * rows + j, origin at the min corner', () => {
  const m = makeRunConfig('m3_agri', 42).mission;
  const a = makeAgri(m);
  a.dose[1 * a.nz + 2] = 1.23456; // cell i = 1, j = 2
  const g = doseGrid(a);
  assert.deepEqual([g.cell, g.origin, g.cols, g.rows], [m.field.cell, [m.field.min[0], m.field.min[1]], a.nx, a.nz]);
  assert.equal(g.values.length, g.cols * g.rows);
  assert.equal(g.values[1 * g.rows + 2], 1.235); // rounded to 1 mL
  assert.equal(g.values.filter((v) => v !== 0).length, 1);
  assert.ok(JSON.stringify(g).length < 1_000_000 / 4, 'far below the gateway body limit');
});

test('planProgress: parts done, run time, battery and the dose grid', () => {
  const run = { t: 123.456, agri: makeAgri(makeRunConfig('m3_agri', 42).mission) };
  const p = planProgress(run, 2, 34.6);
  assert.deepEqual([p.part_done, p.elapsed_s, p.battery], [2, 123.5, 35]);
  assert.equal(p.dose_grid.cols, run.agri.nx);
});

test('planForEditor: a patch answer is labelled as such, an empty patch is not a warning', () => {
  const stats = { length_m: 80, est_time_s: 40 };
  const one = planForEditor({ ok: true, waypoints: [], stats, scripts: ['takeoff(5)'], meta: { method: 'patch' } });
  assert.match(one.lines[0].text, /^Tambalan: 80 m/);
  const none = planForEditor({ ok: true, waypoints: [], stats, scripts: [], warnings: ['tidak ada sel kurang'], meta: { method: 'patch' } });
  assert.deepEqual(none.parts, []);
  assert.equal(none.lines[0].kind, 'ok');
  assert.match(none.lines[0].text, /tidak ada tambalan/);
});

test('commandParts: a /command reply with several scripts loads as parts, else the single script (request C)', async () => {
  const { commandParts } = await import('../src/gateway.js');
  assert.deepEqual(commandParts({ ok: true, script: 'a', scripts: ['p1', 'p2', 'p3'] }), ['p1', 'p2', 'p3']);
  assert.deepEqual(commandParts({ ok: true, script: 'a', scripts: ['p1'] }), ['a']);
  assert.deepEqual(commandParts({ ok: true, scripts: ['p1'] }), ['p1']);
  assert.deepEqual(commandParts({ ok: true, script: 'a' }), ['a']);
  assert.deepEqual(commandParts({ ok: true, script: 'a', scripts: ['p1', '  ', 7] }), ['a']);
  assert.deepEqual(commandParts({ ok: true, script: '', scripts: [] }), []);
  assert.deepEqual(commandParts(null), []);
});

test('replan (contract v0.3): button label per mission, editor lines for meta.method = "replan"', async () => {
  const { replanLabel, planForEditor: show } = await import('../src/gateway.js');
  assert.equal(replanLabel('m3_agri'), 'Tambal');
  assert.equal(replanLabel('m4_delivery'), 'Rencanakan ulang');
  assert.equal(replanLabel('m5_inspeksi'), 'Rencanakan ulang');
  assert.equal(replanLabel('m1_sar'), null);
  const meta = { planner: 'classical', method: 'replan' };
  const some = show({ ok: true, script: 'takeoff(10);', stats: { length_m: 120, est_time_s: 60 }, meta });
  assert.match(some.lines[0].text, /^Rencana ulang \(classical\): 120 m/);
  const none = show({ ok: true, scripts: [], warnings: ['semua panel sudah terfoto'], meta });
  assert.deepEqual(none.parts, []);
  assert.match(none.lines[0].text, /tidak ada yang perlu diterbangkan lagi/);
  assert.match(none.lines[1].text, /semua panel sudah terfoto/);
});
