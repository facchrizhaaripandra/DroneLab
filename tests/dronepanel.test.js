// Panel drone dan panel beban di HUD (src/dronepanel.js): batas pulang, sisa waktu, baling-baling, beban per misi.
import test from 'node:test';
import assert from 'node:assert/strict';
import { drainRate, homeReserve, flightLeftS, rotorPanel, loadPanel, facadeDistance, mmss, RTH_SPEED } from '../src/dronepanel.js';
import { DEFAULT_BATTERY } from '../src/battery.js';
import { DroneDamage } from '../src/damage.js';
import { MissionRun } from '../src/missions.js';
import { makeMissionConfig } from '../src/worldconfig.js';
import { PHYS } from '../src/config.js';

test('drainRate follows the battery model, payload and damage included', () => {
  const c = DEFAULT_BATTERY;
  assert.equal(drainRate(c, 0), c.drain_idle);
  assert.ok(Math.abs(drainRate(c, 5, 2, 1.5) - (c.drain_idle + 5 * c.drain_speed + 2 * c.drain_kg) * 1.5) < 1e-12);
});

test('homeReserve: grows with distance, height and payload; never below the floor', () => {
  const c = DEFAULT_BATTERY;
  assert.equal(homeReserve([0, 0, 0], c), 5);
  const near = homeReserve([30, 10, 40], c), far = homeReserve([120, 10, 160], c);
  assert.ok(far > near);
  assert.ok(homeReserve([120, 10, 160], c, 1.5) > far, 'a parcel costs more battery');
  assert.ok(homeReserve([120, 30, 160], c) > far, 'more height to come down');
  // 200 m at 6 m/s plus 10 m down at 2 m/s, with 25% margin
  const expect = (drainRate(c, RTH_SPEED) * (200 / RTH_SPEED) + drainRate(c, 0) * 5) * 1.25;
  assert.ok(Math.abs(far - expect) < 1e-9);
  assert.ok(homeReserve([120, 10, 160], c, 0, 1, 3) > far, 'a damaged drone flies home slower');
});

test('flightLeftS and mmss', () => {
  const s = flightLeftS(50, DEFAULT_BATTERY);
  assert.ok(Math.abs(s - 50 / drainRate(DEFAULT_BATTERY, 4)) < 1e-9);
  assert.ok(flightLeftS(50, DEFAULT_BATTERY, 1.5) < s);
  assert.equal(mmss(220.4), '3:40');
  assert.equal(mmss(Infinity), '–');
});

test('rotorPanel: healthy, bent and broken propellers', () => {
  const d = new DroneDamage();
  let p = rotorPanel(d);
  assert.deepEqual(p.states, ['ok', 'ok', 'ok', 'ok']);
  assert.equal(p.level, 'ok');
  assert.equal(p.speedCap, PHYS.maxSpeed);
  assert.equal(p.pull, null);
  d.rotors[1] = 0.48; d.refresh(); // front right bent: the weaker right side lets the left push it right
  p = rotorPanel(d);
  assert.equal(p.states[1], 'damaged');
  assert.equal(p.level, 'warn');
  assert.ok(p.speedCap < PHYS.maxSpeed);
  assert.equal(p.pull, 'kanan');
  d.rotors[2] = 0; d.refresh();
  p = rotorPanel(d);
  assert.equal(p.broken, 1);
  assert.equal(p.level, 'bad');
  assert.ok(p.lift < 0.7);
});

const fakeSim = { pos: [0, 0, 0], yaw: 0, roll: 0, vel: [0, 0, 0] };

test('loadPanel M3: tank litres, flow and seconds of spray left', () => {
  const cfg = makeMissionConfig('m3_agri', 42, 'lahan');
  const run = new MissionRun('m3_agri', cfg);
  const p = loadPanel(run, [0, 5, 0], 0, 0);
  assert.equal(p.kind, 'tank');
  assert.equal(p.liters, cfg.mission.dose.capacity);
  assert.equal(p.share, 1);
  assert.equal(p.sprayLeftS, cfg.mission.dose.capacity / cfg.mission.dose.flow);
  assert.equal(p.pad, null);
});

test('loadPanel M4: one state per parcel and the payload while carrying', () => {
  const cfg = makeMissionConfig('m4_delivery', 42);
  const run = new MissionRun('m4_delivery', cfg);
  let p = loadPanel(run, [0, 0, 0], 0, 0);
  assert.equal(p.kind, 'parcel');
  assert.equal(p.carrying, false);
  assert.ok(p.states.every((s) => s === 'waiting'));
  run.carrying = true;
  p = loadPanel(run, [0, 0, 0], 0, 0);
  assert.equal(p.states[0], 'carried');
  assert.equal(p.kg, cfg.mission.payload_kg);
  assert.ok(p.dropName);
  if (run.parcels.length > 1) { run.parcelIndex = 1; run.carrying = false; assert.deepEqual(loadPanel(run, [0, 0, 0], 0, 0).states.slice(0, 2), ['done', 'waiting']); }
});

test('loadPanel M5: distance to the facade, safe band and camera sharpness', () => {
  const cfg = makeMissionConfig('m5_inspeksi', 42, 'gedung');
  const run = new MissionRun('m5_inspeksi', cfg);
  const s = cfg.mission.structure;
  const front = [s.x, 8, s.z + s.d / 2 + 5];
  assert.ok(Math.abs(facadeDistance(s, front) - 5) < 1e-9);
  let p = loadPanel(run, front, 0.2, 3);
  assert.equal(p.kind, 'facade');
  assert.equal(p.band, 'ok');
  assert.equal(p.sharp, true);
  p = loadPanel(run, [s.x, 8, s.z + s.d / 2 + 1.5], 2, 3);
  assert.equal(p.band, 'near');
  assert.equal(p.sharp, false);
  assert.equal(loadPanel(run, [s.x, 8, s.z + s.d / 2 + 20], 0, 0).band, 'far');
});

test('loadPanel: practice missions and no run show no load panel', () => {
  assert.equal(loadPanel(null, fakeSim.pos, 0, 0), null);
  assert.equal(loadPanel(new MissionRun('patroli', makeMissionConfig('patroli', 42)), [0, 0, 0], 0, 0), null);
});

test('speedCapText: combined cap and its causes, weakest first', async () => {
  const { speedCapText } = await import('../src/dronepanel.js');
  const { loadFactors, LOAD } = await import('../src/load.js');
  assert.deepEqual(speedCapText(1, null), { cap: PHYS.maxSpeed, why: [] });
  const l = loadFactors(LOAD.max_load_kg, 10);
  const r = speedCapText(0.9, l);
  assert.ok(Math.abs(r.cap - PHYS.maxSpeed * 0.9 * l.speedScale) < 1e-9);
  assert.deepEqual(r.why, ['beban', 'baterai lemah', 'baling rusak']);
  assert.deepEqual(speedCapText(1, loadFactors(1.5, 100)).why, ['beban']);
});
