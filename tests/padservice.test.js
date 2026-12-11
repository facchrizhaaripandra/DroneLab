// R10: the pause at H in M3. Refill (5 s + pump, empty -> full 15 s) and battery swap (25 s below 60 %, all or
// nothing) run at the same time; take-off before the end keeps what got in; the scorer replays both from events.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { MissionRun } from '../src/missions.js';
import { makeMissionConfig } from '../src/worldconfig.js';
import { Flight } from '../src/flight.js';
import { DroneDamage } from '../src/damage.js';
import { replayAgri, scoreFromEvents } from '../src/scoring.js';
import { REFILL, refillSeconds, refillAdded } from '../src/agri.js';
import { BATTERY_SWAP } from '../src/battery.js';
import { headlessConfig, runHeadless } from '../src/headless.js';

const DT = 1 / 60;
const sim0 = () => { const s = new Flight(); s.damage = new DroneDamage(); s.mode = 'flying'; s.pos = [0, 5, 0]; s.prevYaw = s.yaw = 0; return s; };

// A started M3 run, the drone landed on H with `tank` litres and `level` % battery.
function onPad(tank, level) {
  const c = makeMissionConfig('m3_agri', 42);
  const run = new MissionRun('m3_agri', c);
  const swaps = [];
  run.onBatterySwap = () => swaps.push(run.t);
  const sim = sim0();
  run.step(DT, sim, level, 0, 0); // takeoff: the run starts
  run.agri.tank = tank;
  sim.mode = 'landed'; sim.pos = [0, 0, 0];
  const go = (sec) => { for (let i = 0; i < Math.round(sec / DT); i++) run.step(DT, sim, level, 0, 0); };
  const leave = () => { sim.mode = 'flying'; sim.pos = [0, 1, 0]; run.step(DT, sim, level, 0, 0); };
  return { c, run, sim, swaps, go, leave, cap: c.mission.dose.capacity };
}
const events = (run, type) => run.log.filter((e) => e.type === type);

test('refill time: 5 s to connect, then the pump; empty -> full in 15 s, half -> 10 s', () => {
  assert.equal(refillSeconds(200, 200), REFILL.full_s);
  assert.equal(refillSeconds(100, 200), 10);
  assert.equal(refillSeconds(0, 200), 0);
  assert.equal(refillAdded(4, 200, 200), 0);        // still connecting the hose
  assert.equal(refillAdded(10, 200, 200), 100);     // half way through the pump
  assert.equal(refillAdded(30, 120, 200), 120);     // never more than was missing
});

test('a full refill from empty holds the drone 15 s and logs the litres', () => {
  const p = onPad(0, 90);
  p.go(1.5);
  assert.equal(Math.round(p.run.holdLeft()), 14);
  assert.match(p.run.padText(), /^Isi air 14 s$/);
  p.go(6.5); // 8 s in: 3 s of pumping
  assert.ok(Math.abs(p.run.agri.tank - 3 * p.cap / 10) < 1, `tank ${p.run.agri.tank}`);
  p.go(7.5);
  assert.equal(p.run.holdLeft(), 0);
  assert.equal(p.run.agri.tank, p.cap);
  const [r] = events(p.run, 'refill');
  assert.deepEqual([r.added, r.duration_s], [p.cap, 15]);
  assert.equal(events(p.run, 'battery_swap').length, 0); // 90 % is above the swap threshold
  assert.equal(p.swaps.length, 0);
});

test('taking off during the refill keeps the water already in', () => {
  const p = onPad(0, 90);
  p.go(10);
  p.leave();
  const [r] = events(p.run, 'refill');
  assert.ok(Math.abs(r.added - p.cap / 2) < 1, `added ${r.added}`);
  assert.ok(Math.abs(r.duration_s - 10) < 0.1);
  assert.equal(p.run.agri.tank, r.added);
  assert.equal(p.run.holdLeft(), 0);
});

test('taking off in the first 5 s: no water, no refill event', () => {
  const p = onPad(40, 90);
  p.go(3);
  p.leave();
  assert.equal(events(p.run, 'refill').length, 0);
  assert.equal(p.run.agri.tank, 40);
});

test('below 60 % the battery is swapped in 25 s; the pause is the longer of the two, not the sum', () => {
  const p = onPad(p0cap() - 50, 40); // a little water missing: about 7.5 s of refill
  p.go(1.5);
  assert.equal(Math.round(p.run.holdLeft()), BATTERY_SWAP.swap_s - 1);
  assert.match(p.run.padText(), /^Isi air \d+ s · Ganti baterai 24 s$/);
  p.go(10);
  assert.equal(events(p.run, 'refill').length, 1);   // the water is done first
  assert.match(p.run.padText(), /^Ganti baterai 14 s$/);
  p.go(14.5);
  assert.equal(p.run.holdLeft(), 0);
  const [s] = events(p.run, 'battery_swap');
  assert.deepEqual([s.level_before, s.duration_s], [40, 25]);
  assert.equal(p.swaps.length, 1);
});
function p0cap() { return makeMissionConfig('m3_agri', 42).mission.dose.capacity; }

test('at 60 % or more there is no swap, only the refill', () => {
  const p = onPad(0, BATTERY_SWAP.below_pct);
  p.go(30);
  assert.equal(events(p.run, 'battery_swap').length, 0);
  assert.equal(events(p.run, 'refill').length, 1);
});

test('the swap is all or nothing: taking off at 20 s keeps the old battery', () => {
  const p = onPad(p0cap(), 30); // tank full: only the swap
  p.go(20);
  p.leave();
  assert.equal(events(p.run, 'battery_swap').length, 0);
  assert.equal(p.swaps.length, 0);
  assert.equal(events(p.run, 'refill').length, 0);
});

test('nothing to do on H (full tank, battery 60 % or more): no pause', () => {
  const p = onPad(p0cap(), 80);
  p.go(1);
  assert.equal(p.run.holdLeft(), 0);
  assert.equal(p.run.padText(), '');
});

test('the scorer replays the refill litres: tank and dose equal the live run', () => {
  const p = onPad(p0cap(), 90);
  // empty the tank by spraying (10 Hz samples, as main.js sends them), then land on H
  p.sim.mode = 'flying'; p.sim.pos = [0, 5, 0];
  for (let i = 0; p.run.agri.tank > 0 && i < 3000; i++) {
    p.run.sample({ t_ms: p.run.tMs, pos: p.sim.pos.slice(), vel: [0, 0, 0], spraying: true });
    p.run.t += 0.1;
  }
  assert.equal(p.run.agri.tank, 0);
  p.sim.mode = 'landed'; p.sim.pos = [0, 0, 0];
  p.go(10); p.leave(); // half a tank
  const a = replayAgri(p.c, p.run.log);
  assert.equal(a.tank, p.run.agri.tank);
  assert.equal(a.refills, 1);
  // an old log without `added` still fills the tank up
  const old = p.run.log.map((e) => (e.type === 'refill' ? { ...e, added: undefined } : e));
  assert.equal(replayAgri(p.c, old).tank, p.cap);
});

test('a script waits on H: takeoff() starts only after the refill and the battery swap', () => {
  const world = JSON.parse(fs.readFileSync(new URL('../backend/worlds/m3_agri__lahan.json', import.meta.url), 'utf8'));
  const config = headlessConfig(world, null, null);
  config.battery = { ...config.battery, drain_idle: 1.5 }; // drain fast: below 60 % after the first sortie
  const out = runHeadless('m3_agri', config, 'takeoff(5);\nspray("on");\nhover(20);\nspray("off");\nland();\ntakeoff(5);\nhover(2);\nland();');
  assert.equal(out.script_state, 'done');
  const swap = out.log.find((e) => e.type === 'battery_swap'), refill = out.log.find((e) => e.type === 'refill');
  assert.ok(swap && refill, 'both happened');
  assert.ok(swap.level_before < BATTERY_SWAP.below_pct);
  // the second take-off: the first sample above 0.5 m after the swap
  const landedAt = out.log.filter((e) => e.type === 'sample' && e.t_ms < swap.t_ms && e.pos[1] > 0.5).pop().t_ms;
  const up = out.log.find((e) => e.type === 'sample' && e.t_ms > landedAt + 1000 && e.pos[1] > 0.5);
  assert.ok(up.t_ms >= swap.t_ms, 'it left only after the swap');
  assert.ok(up.t_ms - landedAt >= BATTERY_SWAP.swap_s * 1000, `held ${up.t_ms - landedAt} ms`);
  assert.ok(out.messages.some((m) => /menunggu jeda di H/.test(m.text)));
  // the official score reads the same log
  const r = scoreFromEvents('m3_agri', config, out.log, out.finish);
  assert.equal(r.score, out.result.score);
});

test('M3 efficiency (R10): time full to 360 s and 0 at 660 s, each battery swap costs a quarter of the battery half', async () => {
  const { m3TimeFactor, m3BatteryFactor } = await import('../src/scoring.js');
  assert.deepEqual([m3TimeFactor(300_000), m3TimeFactor(360_000), m3TimeFactor(510_000), m3TimeFactor(660_000), m3TimeFactor(900_000)], [1, 1, 0.5, 0, 0]);
  assert.deepEqual([0, 1, 2, 4, 6].map(m3BatteryFactor), [1, 0.75, 0.5, 0, 0]);
  // the same run with one more swap scores lower; the battery left at the end no longer counts
  const c = makeMissionConfig('m3_agri', 42), f = c.mission.field;
  const log = [];
  for (let i = 0; i <= 600; i++) log.push({ t_ms: i * 100, type: 'sample', pos: [f.min[0] + (i % 60) * 0.5, 5, f.min[1] + 2 * Math.floor(i / 60)], vel: [1, 0, 0], spraying: true });
  const fin = { t_ms: 300_000, battery: 30, reason: 'completed' };
  const none = scoreFromEvents('m3_agri', c, log, fin);
  const one = scoreFromEvents('m3_agri', c, [...log, { t_ms: 30_000, type: 'battery_swap', pose: { pos: [0, 0, 0], yaw: 0 }, level_before: 45, duration_s: 25 }], fin);
  const eff = (r) => r.breakdown.find((b) => b.name === 'Efisiensi');
  assert.ok(eff(one).points < eff(none).points);
  assert.equal(one.battery_swaps, 1);
  assert.equal(scoreFromEvents('m3_agri', c, log, { ...fin, battery: 95 }).score, none.score);
});

test('the M3 run limit is 1200 s (the pauses at H take time); other missions keep twice the par', () => {
  const c = makeMissionConfig('m3_agri', 42);
  assert.equal(new MissionRun('m3_agri', c).limitS, 1200);
  assert.equal(new MissionRun('m4_delivery', makeMissionConfig('m4_delivery', 42)).limitS, 600);
});
