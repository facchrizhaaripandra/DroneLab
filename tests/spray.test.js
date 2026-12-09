import test from 'node:test';
import assert from 'node:assert/strict';
import { SprayPool, sprayBudget, SPRAY_MAX } from '../src/spray.js';
import { FALL_SPEED, swathWidth } from '../src/agri.js';

const seeded = (s = 7) => () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
const DT = 1 / 60;

// A drone hovering at `alt`, boom along x with three nozzles like the concept D kit.
function hover(alt, wind = null, extra = {}) {
  const nozzles = new Float32Array([-0.23, alt - 0.15, 0.38, 0, alt - 0.15, 0.38, 0.23, alt - 0.15, 0.38]);
  return { on: true, nozzles, count: 3, axis: [1, 0], alt, swath: swathWidth(alt), vel: [0, 0, 0], wind, ground: () => 0, ...extra };
}
function run(pool, s, seconds) { for (let t = 0; t < seconds; t += DT) pool.step(DT, s); }
const landings = (pool, s, seconds) => {
  const xs = [], zs = [];
  const st = { ...s, onLand: (x, z) => { xs.push(x); zs.push(z); } };
  run(pool, st, seconds);
  return { xs, zs, mean: (a) => a.reduce((p, v) => p + v, 0) / a.length };
};

test('spray: the droplet budget follows the graphics quality and is never exceeded', () => {
  assert.deepEqual([1, 0.8, 0.6, 0.5].map(sprayBudget), [2400, 1600, 900, 500]);
  const pool = new SprayPool(SPRAY_MAX, seeded());
  pool.setBudget(900);
  run(pool, hover(5), 3);
  assert.ok(pool.alive > 300 && pool.alive <= 900, `${pool.alive} droplets alive`);
  for (let i = 900; i < SPRAY_MAX; i++) assert.equal(pool.alpha[i], 0);
});

test('spray: droplets land across the swath under the boom, not outside it', () => {
  const alt = 5, pool = new SprayPool(SPRAY_MAX, seeded(3));
  run(pool, hover(alt), 2); // steady stream first
  const { xs, zs, mean } = landings(pool, hover(alt), 3);
  const half = swathWidth(alt) / 2;
  assert.ok(xs.length > 2000, `${xs.length} landed`);
  const inside = xs.filter((x) => Math.abs(x) <= half + 0.25).length / xs.length;
  assert.ok(inside > 0.97, `${(inside * 100).toFixed(1)} % inside the swath`);
  assert.ok(Math.min(...xs) < -half * 0.7 && Math.max(...xs) > half * 0.7, 'the whole width is covered');
  assert.ok(Math.abs(mean(xs)) < 0.15, `centred under the boom (${mean(xs).toFixed(2)})`);
  assert.ok(Math.abs(mean(zs) - 0.38) < 0.15, 'falls straight down below the boom without wind');
});

test('spray: the wind pushes the droplets as far as the scoring model assumes', () => {
  const alt = 5, wind = { speed: 3, dir: 90 }; // blowing towards +x (same convention as agri.js)
  const pool = new SprayPool(SPRAY_MAX, seeded(5));
  run(pool, hover(alt, wind), 2);
  const { xs, zs, mean } = landings(pool, hover(alt, wind), 3);
  const expected = (alt / FALL_SPEED) * wind.speed; // agri.js: fall time x wind speed
  assert.ok(Math.abs(mean(xs) - expected) < expected * 0.35, `drift ${mean(xs).toFixed(2)} m, model ${expected.toFixed(2)} m`);
  assert.ok(Math.abs(mean(zs) - 0.38) < 0.25);
});

test('spray: closing the valve stops new droplets at once, the ones in the air still fall', () => {
  const pool = new SprayPool(SPRAY_MAX, seeded(9));
  const s = hover(6);
  run(pool, s, 2);
  const before = pool.alive;
  s.on = false;
  run(pool, s, 0.15);
  assert.equal(pool.flow, 0);
  assert.ok(pool.alive > before * 0.5, 'droplets do not vanish when the valve closes');
  run(pool, s, 3);
  assert.equal(pool.alive, 0);
  assert.equal(pool.active, false);
});

test('spray: opening the valve builds the stream up instead of popping it in', () => {
  const pool = new SprayPool(SPRAY_MAX, seeded(11));
  const s = hover(4);
  pool.step(DT, s);
  assert.ok(pool.flow > 0 && pool.flow < 0.2);
  run(pool, s, 0.3);
  assert.equal(pool.flow, 1);
});

test('spray: a moving drone leaves the droplets behind, and nothing is allocated per frame', () => {
  const pool = new SprayPool(SPRAY_MAX, seeded(13));
  const arrays = [pool.pos, pool.fan, pool.drift, pool.vy, pool.alpha];
  const s = hover(4, null, { vel: [3, 0, 0] });
  run(pool, s, 2);
  const { xs, mean } = landings(pool, s, 1);
  assert.ok(mean(xs) > 0.3 && mean(xs) < 3 * (4 / FALL_SPEED), `carried forward ${mean(xs).toFixed(2)} m, less than the drone travels`);
  assert.deepEqual([pool.pos, pool.fan, pool.drift, pool.vy, pool.alpha], arrays);
});

test('spray: a slow frame still leaves a continuous stream behind a moving drone, not one clump per frame', () => {
  const pool = new SprayPool(SPRAY_MAX, seeded(19));
  const v = 4, dt = 0.1; // 10 FPS: the drone moves 40 cm between frames
  const s = hover(4, null, { vel: [v, 0, 0], swath: 0.01 });
  for (let t = 0; t < 3; t += dt) {
    pool.step(dt, s);
    for (let j = 0; j < 3; j++) s.nozzles[j * 3] += v * dt;
  }
  const xs = [];
  for (let i = 0; i < pool.n; i++) if (pool.alpha[i] > 0 && pool.pos[i * 3 + 1] > 1) xs.push(pool.pos[i * 3]);
  xs.sort((a, b) => a - b);
  // share of 2 cm slices along the track that hold a droplet (clumps leave empty slices between them)
  const filled = new Set(xs.map((x) => Math.floor(x / 0.02))).size / ((xs[xs.length - 1] - xs[0]) / 0.02);
  assert.ok(xs.length > 200 && filled > 0.8, `${(filled * 100).toFixed(0)} % of the track filled by ${xs.length} droplets`);
});

test('spray: droplets stop at uneven ground', () => {
  const pool = new SprayPool(SPRAY_MAX, seeded(17));
  const ground = (x) => (x > 0 ? 1.5 : 0); // a terrace on the right
  const s = hover(5, null, { ground });
  run(pool, s, 1);
  const { xs, zs } = landings(pool, s, 2);
  for (let i = 0; i < pool.n; i++) if (pool.alpha[i] > 0) assert.ok(pool.pos[i * 3 + 1] > ground(pool.pos[i * 3]) - 0.2);
  assert.ok(xs.length === zs.length && xs.some((x) => x > 0) && xs.some((x) => x < 0));
});
