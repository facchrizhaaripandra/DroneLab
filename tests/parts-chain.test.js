// A planned route in parts runs part after part by itself: nextPart() picks the next one, and the commander
// says when a script reached its end on its own (onDone), never when it was stopped or failed.
import test from 'node:test';
import assert from 'node:assert/strict';
import { nextPart, planForEditor } from '../src/gateway.js';
import { Commander } from '../src/commander.js';
import { Autopilot } from '../src/autopilot.js';
import { Flight } from '../src/flight.js';

test('nextPart: the next part while the mission runs, none after the last, for a single script or a finished run', () => {
  assert.equal(nextPart(0, 2), 1);
  assert.equal(nextPart(1, 3), 2);
  assert.equal(nextPart(1, 2), -1);
  assert.equal(nextPart(0, 1), -1);
  assert.equal(nextPart(-1, 3), -1);
  assert.equal(nextPart(0, 3, true), -1);
  assert.equal(nextPart(undefined, 3), -1);
});

test('the editor hint says the parts follow by themselves', () => {
  const r = planForEditor({ ok: true, waypoints: [], stats: { length_m: 10, est_time_s: 5 }, scripts: ['takeoff(5);', 'land();'] });
  assert.ok(r.lines.some((l) => /otomatis/.test(l.text)), JSON.stringify(r.lines));
});

const commander = () => new Commander({ autopilot: new Autopilot(), detect: () => false, battery: () => 100, act: () => null, setGimbal: () => {} });

test('onDone fires once when a script ends by itself', () => {
  const sim = new Flight(), cmd = commander();
  let done = 0;
  cmd.onDone = () => done++;
  cmd.load('hover(0.2);');
  cmd.start();
  for (let i = 0; i < 120; i++) { cmd.step(1 / 60, sim); sim.step(1 / 60, []); }
  assert.equal(cmd.state, 'done');
  assert.equal(done, 1);
});

test('onDone does not fire for a stopped script or one that failed', () => {
  const sim = new Flight(), cmd = commander();
  let done = 0;
  cmd.onDone = () => done++;
  cmd.load('hover(5);');
  cmd.start();
  for (let i = 0; i < 30; i++) cmd.step(1 / 60, sim);
  cmd.stop('Dihentikan pemain');
  for (let i = 0; i < 400; i++) cmd.step(1 / 60, sim);
  assert.equal(done, 0);
  cmd.load('goto(5, 5, 5);'); // moving while on the ground is refused: an error, not an end
  cmd.start();
  for (let i = 0; i < 60; i++) cmd.step(1 / 60, sim);
  assert.equal(cmd.state, 'error');
  assert.equal(done, 0);
});
