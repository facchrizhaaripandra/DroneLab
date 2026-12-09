// M4 gripper: the automatic pickup/drop manoeuvre (pure JS, no Three.js, so the headless replay runs it too).
// Like the autopilot it is just another input source: it only calls sim.applyAction().
// The pilot (or a script) presses P anywhere low enough in the zone; the drone then
//   pickup: glides over the parcel, comes down until the claws reach it, closes them, climbs back
//   drop:   comes straight down where it is, opens the claws, the parcel is set down
// The mission event (pickup/drop) is recorded when the claws have closed / opened (onGrip), at that pose.
import { PHYS } from './config.js';

const DEG = Math.PI / 180;
const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);

export const GRAB = {
  feet: { pickup: 0.2, drop: 0.25 }, // m, skids above the ground while gripping (the parcel stands on a 13 cm pallet at pickup)
  alignTol: 0.25,  // m, horizontal error accepted over the parcel
  glide: 2,        // m/s, horizontal speed cap while lining up
  descend: 1.2,    // m/s, vertical speed cap going down
  clawS: 0.45,     // s, claws closing or opening
  timeoutS: 12,    // s, gives up if it cannot line up or get down (blocked, too much wind)
};

export class Grabber {
  constructor() {
    this.a = { yaw: 0, climb: 0, strafe: 0, forward: 0 };
    this.cancel();
    this.claw = 1; // 1 open .. 0 closed (what the 3D claws show)
  }

  get active() { return this.phase !== 'idle'; }

  // kind 'pickup' | 'drop'; (tx, tz) where to grip; groundY: ground height there.
  // onGrip(sim) is called once, when the claws have finished closing (pickup) or opening (drop).
  // onFail(message) is called if it gives up.
  start(sim, kind, tx, tz, groundY, onGrip, onFail = null) {
    if (sim.mode !== 'flying' || this.active) return false;
    this.kind = kind;
    this.tx = tx; this.tz = tz;
    this.feetY = groundY + GRAB.feet[kind];
    this.returnY = Math.max(sim.pos[1], this.feetY + 1.5);
    this.onGrip = onGrip; this.onFail = onFail;
    this.phase = 'align';
    this.t = 0; this.phaseT = 0;
    this.claw = kind === 'pickup' ? 1 : 0;
    return true;
  }

  cancel() {
    this.phase = 'idle';
    this.kind = null;
    this.onGrip = this.onFail = null;
    this.t = this.phaseT = 0;
  }

  _go(phase) { this.phase = phase; this.phaseT = 0; }

  // Call once per physics step while active.
  step(dt, sim) {
    if (!this.active) return;
    if (sim.mode !== 'flying') { const f = this.onFail; this.cancel(); if (f) f('Capit dibatalkan: drone tidak terbang'); return; }
    this.t += dt; this.phaseT += dt;
    const a = this.a;
    a.yaw = 0; a.climb = 0; a.strafe = 0; a.forward = 0;

    // hold over (tx, tz): velocity proportional to the error, in the drone's body frame
    const ex = this.tx - sim.pos[0], ez = this.tz - sim.pos[2], dist = Math.hypot(ex, ez);
    const v = Math.min(GRAB.glide, dist * 1.6) / (dist || 1);
    const y = sim.yaw * DEG, sx = ex * v, sz = ez * v;
    a.forward = clamp((sx * Math.sin(y) - sz * Math.cos(y)) / PHYS.maxSpeed, -1, 1);
    a.strafe = clamp((sx * Math.cos(y) + sz * Math.sin(y)) / PHYS.maxSpeed, -1, 1);
    const toward = (ty, cap) => clamp(clamp((ty - sim.pos[1]) * 2, -cap, cap) / PHYS.maxClimb, -1, 1);
    const speed = Math.hypot(sim.vel[0], sim.vel[2]);

    if (this.phase === 'align') {
      a.climb = toward(Math.max(sim.pos[1], this.feetY + 1), GRAB.descend); // never lower than 1 m above the grip height while gliding
      if (dist < GRAB.alignTol && speed < 0.4) this._go('down');
    } else if (this.phase === 'down') {
      a.climb = toward(this.feetY, GRAB.descend);
      if (Math.abs(sim.pos[1] - this.feetY) < 0.05 && Math.abs(sim.vel[1]) < 0.15 && dist < GRAB.alignTol) this._go('grip');
    } else if (this.phase === 'grip') {
      a.climb = toward(this.feetY, GRAB.descend);
      const k = Math.min(1, this.phaseT / GRAB.clawS);
      this.claw = this.kind === 'pickup' ? 1 - k : k;
      if (k >= 1) {
        const f = this.onGrip, drop = this.kind === 'drop';
        this.onGrip = null;
        if (drop) this.cancel(); else this._go('up'); // the drop ends the mission: nothing left to do after it
        if (f) f(sim);
        if (drop) { this.claw = 1; return; }
      }
    } else if (this.phase === 'up') {
      a.climb = toward(this.returnY, PHYS.maxClimb);
      if (sim.pos[1] > this.returnY - 0.3) this.cancel();
    }
    if (this.active && this.phase !== 'up' && this.t > GRAB.timeoutS) {
      const f = this.onFail;
      this.claw = this.kind === 'pickup' ? 1 : 0;
      this.cancel();
      if (f) f('Capit gagal: tidak bisa turun ke titik (terhalang atau angin)');
      return;
    }
    sim.applyAction(a);
  }

  // Short status for the HUD.
  get text() {
    if (this.phase === 'align') return 'Capit: menuju atas paket';
    if (this.phase === 'down') return this.kind === 'pickup' ? 'Capit: turun ke paket' : 'Capit: turun ke zona';
    if (this.phase === 'grip') return this.kind === 'pickup' ? 'Capit: menjepit paket' : 'Capit: melepas paket';
    if (this.phase === 'up') return 'Capit: naik kembali';
    return '';
  }
}
