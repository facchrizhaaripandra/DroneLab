// M4 gripper (src/grab.js): after P the drone comes down by itself, grips, and the event is recorded then.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Flight } from '../src/flight.js';
import { Grabber, GRAB } from '../src/grab.js';
import { MissionRun } from '../src/missions.js';
import { makeMissionConfig } from '../src/worldconfig.js';
import { runHeadless, headlessConfig } from '../src/headless.js';
import fs from 'node:fs';

const DT = 1 / 60;
function flying(x, y, z, wind = null) {
  const sim = new Flight();
  sim.pos = [x, y, z]; sim.prevPos = [x, y, z];
  sim.mode = 'flying';
  sim.wind = wind;
  return sim;
}
function fly(sim, grab, maxS = 20) {
  const track = { minY: Infinity, landed: false, t: 0 };
  for (let t = 0; t < maxS && grab.active; t += DT) {
    grab.step(DT, sim);
    sim.step(DT, []);
    track.minY = Math.min(track.minY, sim.pos[1]);
    if (sim.mode === 'landed') track.landed = true;
    track.t = t;
  }
  return track;
}

test('grab: pickup glides over the parcel, grips at claw height without touching down, climbs back', () => {
  const sim = flying(2.5, 2.4, -1.5);
  const g = new Grabber();
  let gripped = null;
  assert.equal(g.start(sim, 'pickup', 0, 0, 0, (s) => { gripped = [...s.pos]; }), true);
  assert.equal(g.claw, 1);
  const tr = fly(sim, g);
  assert.equal(g.active, false);
  assert.ok(gripped, 'the claws closed');
  assert.ok(Math.hypot(gripped[0], gripped[2]) < GRAB.alignTol + 0.05, `gripped ${gripped.map((v) => v.toFixed(2))}`);
  assert.ok(Math.abs(gripped[1] - GRAB.feet.pickup) < 0.08, `at ${gripped[1].toFixed(2)} m`);
  assert.equal(tr.landed, false, 'never lands on the pad');
  assert.ok(tr.minY > 0.1);
  assert.ok(sim.pos[1] > 2.4 - 0.4, 'back at the height it started from');
  assert.equal(g.claw, 0, 'claws stay closed on the parcel');
  assert.ok(tr.t < 8, `${tr.t.toFixed(1)} s`);
});

test('grab: drop comes straight down where the drone is, opens the claws there', () => {
  const sim = flying(10, 2, 5);
  const g = new Grabber();
  let at = null;
  g.start(sim, 'drop', 10, 5, 0.5, (s) => { at = [...s.pos]; }); // uneven ground: the zone is 0.5 m up
  assert.equal(g.claw, 0);
  fly(sim, g);
  assert.ok(Math.hypot(at[0] - 10, at[2] - 5) < 0.2);
  assert.ok(Math.abs(at[1] - (0.5 + GRAB.feet.drop)) < 0.08);
  assert.equal(g.claw, 1);
});

test('grab: holds over the parcel in a crosswind', () => {
  const sim = flying(1, 2.5, 1, { speed: 6, dir: 90, gust: 0.3, seed: 2 });
  const g = new Grabber();
  let at = null;
  g.start(sim, 'pickup', 0, 0, 0, (s) => { at = [...s.pos]; });
  fly(sim, g);
  assert.ok(at && Math.hypot(at[0], at[2]) < GRAB.alignTol + 0.1, at && at.map((v) => v.toFixed(2)).join(','));
});

test('grab: gives up and tells why when it cannot get down in time', () => {
  const sim = flying(0, 2, 0);
  const g = new Grabber();
  let fail = null, gripped = false;
  g.start(sim, 'pickup', 0, 0, 0, () => { gripped = true; }, (m) => { fail = m; });
  for (let t = 0; t < GRAB.timeoutS + 1 && g.active; t += DT) { g.step(DT, sim); sim.vel[1] = 0; sim.pos[1] = 2; } // something holds it up
  assert.equal(g.active, false);
  assert.equal(gripped, false);
  assert.match(fail, /gagal/);
});

test('M4: P only starts the manoeuvre; the pickup is recorded when the claws close, the drop ends the mission', () => {
  const cfg = makeMissionConfig('m4_delivery', 42), m = cfg.mission;
  const events = [], notices = [];
  const run = new MissionRun('m4_delivery', cfg, (t) => events.push(t));
  run.onNotice = (n) => notices.push(n);
  const sim = flying(m.pickup.x + 2, 2.5, m.pickup.z);
  run.step(DT, sim, 100, 0, 0);
  assert.match(run.beginPickupDrop(sim), /Turun/);
  assert.equal(run.carrying, false);
  assert.equal(run.beginPickupDrop(sim), 'Capit sedang bekerja');
  for (let t = 0; t < 10 && run.grab.active; t += DT) { run.grab.step(DT, sim); sim.step(DT, []); run.step(DT, sim, 100, 0, 0); }
  assert.equal(run.carrying, true);
  assert.ok(events.includes('pickup') && notices.some((n) => /^Paket diambil \(tepat waktu/.test(n)));
  const pick = run.log.find((e) => e.type === 'pickup');
  assert.ok(Math.hypot(pick.pose.pos[0] - m.pickup.x, pick.pose.pos[2] - m.pickup.z) < 0.4, 'recorded over the parcel');

  sim.pos = [m.drop.x + 1, 2, m.drop.z]; sim.prevPos = [...sim.pos];
  assert.match(run.beginPickupDrop(sim), /Turun/);
  for (let t = 0; t < 10 && !run.done; t += DT) { run.grab.step(DT, sim); sim.step(DT, []); run.step(DT, sim, 100, 0, 0); }
  assert.equal(run.reason, 'completed');
  const drop = run.log.find((e) => e.type === 'drop');
  assert.ok(Math.hypot(drop.pose.pos[0] - m.drop.x - 1, drop.pose.pos[2] - m.drop.z) < 0.3, 'set down where P was pressed');
  assert.ok(run.result(80).score >= 85);
});

test('M4: P is still refused too high or too far, and starts nothing', () => {
  const cfg = makeMissionConfig('m4_delivery', 42), m = cfg.mission;
  const run = new MissionRun('m4_delivery', cfg);
  const high = flying(m.pickup.x, 4, m.pickup.z);
  assert.match(run.beginPickupDrop(high), /di bawah 3 m/);
  const far = flying(m.pickup.x + 20, 2, m.pickup.z);
  assert.match(run.beginPickupDrop(far), /jauh/);
  assert.equal(run.grab.active, false);
});

test('M4 script: pickup() and drop() wait for the gripper, then the next command runs', () => {
  const world = JSON.parse(fs.readFileSync(new URL('../backend/worlds/m4_delivery__kota.json', import.meta.url), 'utf8'));
  const scene = JSON.parse(fs.readFileSync(new URL(`../public/scenes/${world.config.scene}/scene.json`, import.meta.url), 'utf8'));
  const cfg = headlessConfig(world, scene);
  const { pickup: p, drop: d } = cfg.mission;
  const g = (x, z) => cfg.realScene.groundAt(x, z);
  const out = runHeadless('m4_delivery', cfg, fs.readFileSync(new URL('../examples/scripts/m4_kota.dsl', import.meta.url), 'utf8'));
  assert.equal(out.ok, true, JSON.stringify(out.errors));
  assert.equal(out.result.completed, true, out.messages.map((m) => m.text).join(' | '));
  const pick = out.log.find((e) => e.type === 'pickup');
  assert.ok(pick.pose.pos[1] - g(p.x, p.z) < 0.4, `gripped low (${(pick.pose.pos[1] - g(p.x, p.z)).toFixed(2)} m)`);
  assert.ok(out.messages.some((m) => /OK {2}pickup\(\)/.test(m.text)));
  // both legs inside their countdowns; the last points of the time row are the bonus for time left
  assert.match(out.result.breakdown.find((r) => r.name === 'Ketepatan waktu').note, /tepat waktu 2 dari 2 kaki/);
  assert.ok(out.result.score >= 95, `score ${out.result.score}`);
});
