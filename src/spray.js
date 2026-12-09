// Spray droplets for the M3 drone (visual only, pure: no THREE, so it runs in Node tests and the bench).
// A fixed pool of droplets is reused frame after frame; nothing is allocated per frame.
// The droplets follow the same numbers as the scoring model in agri.js: they fall at about FALL_SPEED,
// so the wind pushes them as far as the score assumes, and they spread to the swath width at that height.
import { FALL_SPEED } from './agri.js';

export const SPRAY_MAX = 2400;
// Droplet budget for the render scale of the chosen graphics quality (quality.js LADDER).
export const sprayBudget = (renderScale) => (renderScale >= 0.95 ? 2400 : renderScale >= 0.75 ? 1600 : renderScale >= 0.55 ? 900 : 500);

const OPEN_S = 0.25;   // valve opening: the stream builds up over this time
const CLOSE_S = 0.12;  // valve closing: no new droplets after this; the ones in the air keep falling
const DRIFT_TAU = 0.45; // s, how fast a droplet forgets the drone's speed (it starts in the wind already)
const FALL_TAU = 0.15;  // s, how fast the downwash push settles to the falling speed
const MAX_AGE = 6;

// Wind velocity on the ground plane, same convention as agri.js (dir: where it blows to, clockwise from -z).
const WIND = [0, 0];
function windVec(w) {
  if (w && w.speed) { const d = (w.dir * Math.PI) / 180; WIND[0] = Math.sin(d) * w.speed; WIND[1] = -Math.cos(d) * w.speed; } else WIND[0] = WIND[1] = 0;
  return WIND;
}

export class SprayPool {
  constructor(max = SPRAY_MAX, rand = Math.random) {
    this.max = max;
    this.n = max;           // slots in use (the budget)
    this.rand = rand;
    this.pos = new Float32Array(max * 3);
    this.fan = new Float32Array(max * 2);   // horizontal spread speed, fixed for the droplet's life
    this.drift = new Float32Array(max * 2); // horizontal speed that relaxes to the wind
    this.vy = new Float32Array(max);
    this.age = new Float32Array(max);
    this.size = new Float32Array(max);
    this.base = new Float32Array(max);
    this.alpha = new Float32Array(max);     // 0 = free slot (also what the renderer draws)
    this.flow = 0;     // 0..1 valve opening
    this.carry = 0;    // fractional droplets owed to the next frame
    this.cursor = 0;
    this.alive = 0;
  }

  setBudget(n) {
    const m = Math.max(0, Math.min(this.max, n | 0));
    for (let i = m; i < this.n; i++) this.alpha[i] = 0; // slots no longer drawn
    this.n = m;
    if (this.cursor >= m) this.cursor = 0;
  }

  get active() { return this.flow > 0 || this.alive > 0; }

  // s: { on, nozzles: Float32Array [x,y,z,...], count, axis: [x,z] boom direction, alt, swath,
  //      vel: drone velocity [x,y,z], wind: {speed, dir} | null, ground: (x,z) => y | null, onLand(x,z)? }
  step(dt, s) {
    if (dt <= 0) return;
    const target = s.on ? 1 : 0;
    if (target > this.flow) this.flow = Math.min(1, this.flow + dt / OPEN_S);
    else if (target < this.flow) this.flow = Math.max(0, this.flow - dt / CLOSE_S);
    if (this.flow > 0 && s.count > 0 && this.n > 0) this.emit(dt, s);
    else this.carry = 0;
    this.move(dt, s);
  }

  emit(dt, s) {
    const tFall = Math.max(0.25, s.alt / FALL_SPEED);
    const life = tFall + 0.25;
    this.carry += ((this.n * 0.85) / life) * this.flow * dt; // keeps the pool about 85 % full while spraying
    let k = Math.floor(this.carry);
    this.carry -= k;
    if (k > this.n) k = this.n;
    const half = s.swath / 2, ax = s.axis[0], az = s.axis[1];
    const nz = s.nozzles, c = s.count;
    // the middle of the boom: the spray pattern is centred under it
    let mx = 0, mz = 0;
    for (let j = 0; j < c; j++) { mx += nz[j * 3]; mz += nz[j * 3 + 2]; }
    mx /= c; mz /= c;
    const vx = s.vel ? s.vel[0] : 0, vz = s.vel ? s.vel[2] : 0;
    const w = windVec(s.wind), wx = w[0], wz = w[1];
    const r = this.rand;
    for (let e = 0; e < k; e++) {
      const i = this.cursor;
      this.cursor = (this.cursor + 1) % this.n;
      if (this.alpha[i] <= 0) this.alive++;
      const j = Math.floor(r() * c) % c;
      const px = nz[j * 3], py = nz[j * 3 + 1], pz = nz[j * 3 + 2];
      this.pos[i * 3] = px + (r() - 0.5) * 0.04;
      this.pos[i * 3 + 1] = py - r() * 0.05;
      this.pos[i * 3 + 2] = pz + (r() - 0.5) * 0.04;
      // where along the boom this droplet should land: spread over the whole swath, a little denser in the middle
      const u = (r() + r() + r()) / 1.5 - 1; // -1..1
      const along = u * half - ((px - mx) * ax + (pz - mz) * az);
      const across = (r() - 0.5) * 0.35 * half;
      this.fan[i * 2] = (along * ax - across * az) / tFall;
      this.fan[i * 2 + 1] = (along * az + across * ax) / tFall;
      // in the moving air from the start, plus most of the drone's own speed, which it then loses
      this.drift[i * 2] = wx + vx * 0.8;
      this.drift[i * 2 + 1] = wz + vz * 0.8;
      this.vy[i] = -FALL_SPEED * (1.15 + r() * 0.2); // pushed down by the rotors at first
      // born at a random moment inside this frame: where the drone was then, already that far along,
      // so a slow frame gives a continuous stream instead of one clump per frame
      const tau = r() * dt;
      this.pos[i * 3] += (this.fan[i * 2] + this.drift[i * 2] - vx) * tau;
      this.pos[i * 3 + 1] += this.vy[i] * tau;
      this.pos[i * 3 + 2] += (this.fan[i * 2 + 1] + this.drift[i * 2 + 1] - vz) * tau;
      this.age[i] = tau;
      this.size[i] = 0.035 + r() * 0.05;
      this.base[i] = 0.45 + r() * 0.45;
      this.alpha[i] = 1e-3; // alive; the real value is set in move()
    }
  }

  move(dt, s) {
    const w = windVec(s.wind), wx = w[0], wz = w[1];
    const kd = 1 - Math.exp(-dt / DRIFT_TAU), kf = 1 - Math.exp(-dt / FALL_TAU);
    const ground = s.ground;
    let alive = 0;
    for (let i = 0; i < this.n; i++) {
      if (this.alpha[i] <= 0) continue;
      const i2 = i * 2, i3 = i * 3;
      this.drift[i2] += (wx - this.drift[i2]) * kd;
      this.drift[i2 + 1] += (wz - this.drift[i2 + 1]) * kd;
      this.vy[i] += (-FALL_SPEED - this.vy[i]) * kf;
      const x = (this.pos[i3] += (this.fan[i2] + this.drift[i2]) * dt);
      const y = (this.pos[i3 + 1] += this.vy[i] * dt);
      const z = (this.pos[i3 + 2] += (this.fan[i2 + 1] + this.drift[i2 + 1]) * dt);
      const age = (this.age[i] += dt);
      const h = y - (ground ? ground(x, z) : 0);
      if (h <= 0.02 || age > MAX_AGE) {
        this.alpha[i] = 0;
        if (s.onLand && h <= 0.02) s.onLand(x, z);
        continue;
      }
      alive++;
      // fade in at the nozzle, thin out in the last 40 cm above the crop
      this.alpha[i] = this.base[i] * Math.min(1, age / 0.06) * Math.min(1, h / 0.4) + 1e-3;
    }
    this.alive = alive;
  }
}
