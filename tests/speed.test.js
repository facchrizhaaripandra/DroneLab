// speed(v): a cap on horizontal speed for goto and move, so a script can spray within the M3 envelope.
import test from 'node:test';
import assert from 'node:assert/strict';
import { parse } from '../src/dsl.js';
import { Commander } from '../src/commander.js';
import { Autopilot } from '../src/autopilot.js';
import { Flight } from '../src/flight.js';
import { PHYS } from '../src/config.js';
import { SPRAY_ENV } from '../src/agri.js';

const msgs = (src) => parse(src).errors.map((e) => e.message).join(' | ');

test('speed(v) is accepted between 0.5 m/s and the drone maximum', () => {
  assert.equal(parse('speed(4);').ok, true);
  assert.equal(parse('speed(0.5); speed(8);').ok, true);
  assert.match(msgs('speed(0.2);'), /di luar batas/);
  assert.match(msgs(`speed(${PHYS.maxSpeed + 1});`), /di luar batas/);
  assert.match(msgs('speed();'), /harus angka|Argumen kurang/);
});

function fly(src, seconds = 90) {
  const sim = new Flight();
  const acts = [];
  const cmd = new Commander({
    autopilot: new Autopilot(), detect: () => false, battery: () => 100,
    act: (n, a) => { acts.push(`${n}:${a}`); return null; }, setGimbal: () => {},
  });
  const r = cmd.load(src);
  assert.equal(r.ok, true, JSON.stringify(r.errors));
  cmd.start();
  let maxWhileSpraying = 0, maxAll = 0, spraying = false;
  for (let i = 0; i < seconds * 60 && cmd.state === 'running'; i++) {
    cmd.step(1 / 60, sim);
    sim.step(1 / 60, []);
    if (acts.length && acts.at(-1) === 'spray:on') spraying = true;
    if (acts.length && acts.at(-1) === 'spray:off') spraying = false;
    const h = Math.hypot(sim.vel[0], sim.vel[2]);
    maxAll = Math.max(maxAll, h);
    if (spraying) maxWhileSpraying = Math.max(maxWhileSpraying, h);
  }
  return { sim, cmd, maxAll, maxWhileSpraying };
}

test('a 30 m spraying run with speed(3) stays inside the M3 spray envelope', () => {
  const run = fly('takeoff(5); speed(3); spray("on"); goto(0, -30); spray("off"); land();');
  assert.equal(run.cmd.state, 'done');
  assert.ok(run.maxWhileSpraying <= 3.05, `max ${run.maxWhileSpraying.toFixed(2)} m/s`);
  assert.ok(run.maxWhileSpraying <= SPRAY_ENV.speedMax);
  assert.ok(Math.abs(run.sim.pos[2] + 30) < 1.2, `ended at z = ${run.sim.pos[2]}`);
});

test('without speed() goto still flies fast, as before', () => {
  const run = fly('takeoff(5); goto(0, -60); land();');
  assert.ok(run.maxAll > 6, `max ${run.maxAll.toFixed(2)} m/s`);
});

test('move is capped too, also when it moves sideways and forward at once', () => {
  const run = fly('takeoff(5); speed(2); move(maju, 20); move(kanan, 15); land();');
  assert.equal(run.cmd.state, 'done');
  assert.ok(run.maxAll <= 2.05, `max ${run.maxAll.toFixed(2)} m/s`);
});

test('a new script starts again at full speed', () => {
  const sim = new Flight();
  const cmd = new Commander({ autopilot: new Autopilot(), detect: () => false, battery: () => 100, act: () => null, setGimbal: () => {} });
  cmd.load('speed(1);');
  cmd.start();
  cmd.step(1 / 60, sim);
  assert.equal(cmd.speedCap, 1);
  cmd.load('hover(1);');
  cmd.start();
  assert.equal(cmd.speedCap, null);
});
