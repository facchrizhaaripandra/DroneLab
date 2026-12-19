// Missions (pure JS, no Three.js, testable in Node).
// - MISSIONS: full catalog; PLAYABLE: what the mission menu offers.
// - MissionRun: follows one run (progress, events, finish).
// - scoreFromEvents: scoring from the event log. The stub gateway uses it; the real gateway
//   computes the official score on the server, so the browser score is provisional.

import { MISSIONS, PLAYABLE, getMission, gradeOf } from './catalog.js';
import { scoreFromEvents } from './scoring.js';
export { MISSIONS, PLAYABLE, getMission, gradeOf, scoreFromEvents };

import { STEP } from './config.js';
import { visibleObjects } from './vision.js';
import { makeAgri, sprayStep, agriSummary, refillSeconds, refillAdded } from './agri.js';
import { BATTERY_SWAP } from './battery.js';
import { markedVictim, markedDefects, inspectionState } from './scoring.js';
import { Grabber } from './grab.js';
import { parcelsOf, legsOf } from './parcelpick.js';

const FIRE_H = 15;      // m, heat reaches this high above a fire zone
const BURN_RATE = 0.12; // damage per second inside a fire zone (about 8 s to wreck the camera)
const PHOTO_GAP = 0.4;  // s between two photos
const HOME_R = 3;      // m, landing counts as "on the pad" inside this radius
const REACH_ALT = 5;   // m, latihan_terbang
const HOVER_S = 3;     // s, latihan_terbang
export const NEAR_ALT = 3;    // m, pickup/drop only when this low (also in backend/contracts/sim-params.json)
export const ZONE_MARGIN = 1.5; // m beyond the pickup/drop radius that still counts
const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
const inRect = (x, z, r) => x >= r.min[0] && x <= r.max[0] && z >= r.min[1] && z <= r.max[1];

// One run of one mission. step() is called once per physics step and does not allocate.
export class MissionRun {
  // onEvent(type, extra) lets main forward events to the gateway as they happen.
  constructor(missionId, config, onEvent = () => {}) {
    this.def = getMission(missionId);
    this.config = config;
    this.onEvent = onEvent;
    this.t = 0;                 // s since first takeoff
    this.started = false;
    this.done = false;
    this.reason = null;         // completed | timeout | battery | crashed | drowned
    this.progress = 0;          // 0..1
    this.log = [];
    this.limitS = this.def.limit_s || this.def.par_time_s * 2; // run time limit (M3: 1200 s, the pauses at H take time)
    this.phase = 0;
    this.hover = 0;
    this.carrying = false;
    this.delivered = false;     // M4: all parcels delivered
    this.parcels = parcelsOf(config.mission); // M4: flown in order, one at a time
    this.parcelIndex = 0;       // M4: the parcel being fetched or carried (= parcels.length when all are delivered)
    this.legs = this.def.id === 'm4_delivery' ? legsOf(config.mission) : []; // M4: one countdown per leg
    this.legStart = 0;          // M4: run time (s) the current leg began (takeoff, then each pickup/drop)
    this.grab = new Grabber();  // M4: automatic gripper manoeuvre after P (main.js and headless.js step it)
    this.inNoFly = false;
    this.seenCollisions = 0;
    this.seenRings = 0;
    this.startDist = 1;
    this.text = '';
    // Camera and mission state (M1, M2, M3, M5). `gimbal` is kept up to date by main.js.
    this.gimbal = -10;
    this.gimbalRoll = 0; // diisi main.js
    this.zoom = 1;      // kamera drone, diisi main.js
    this.onNotice = () => {};   // main shows these as toasts (tank empty, refilled)
    this.recording = false;
    this.spraying = false;
    this.lastPhotoT = -9;
    this.photos = 0; this.clips = 0;
    this.inFire = false; this.burnAcc = 0;
    this.found = new Set();
    this.agri = this.def.id === 'm3_agri' ? makeAgri(config.mission) : null;
    this.sum = null;            // M3 live summary
    this.pad = null;            // M3 pause at H (refill, battery swap), see _stepPad
    this.padIdle = false;       // landed at H and nothing (more) to do there until the next take-off
    this.onBatterySwap = () => {}; // main.js / headless.js set the battery to 100 %
    this.insp = null;           // M5 live state
    this.pose = { pos: [0, 0, 0], yaw: 0, pitch: 0 };
    this.shotsPhoto = this.def.id === 'm2_foto' ? config.mission.shots.filter((x) => x.type === 'photo') : null; // cached: step() must not allocate
    this.shotsVideo = this.def.id === 'm2_foto' ? config.mission.shots.filter((x) => x.type === 'video') : null;
    this.foundDefects = 0;
    this._n = 0;
  }

  // The goal text is rebuilt 10 times a second, not every physics step (strings are allocations too).
  _textDue() { this._n = (this._n + 1) % 6; return this._n === 0; }

  get payloadKg() { return this.carrying ? this.config.mission.payload_kg : 0; }
  get tMs() { return Math.round(this.t * 1000); }

  record(type, sim, extra) {
    const e = { t_ms: this.tMs, type, pose: { pos: [sim.pos[0], sim.pos[1], sim.pos[2]], yaw: sim.yaw, pitch: this.gimbal, zoom: this.zoom, roll: (sim.roll || 0) + this.gimbalRoll }, ...extra };
    this.log.push(e);
    this.onEvent(type, e);
    return e;
  }

  // Contract v0.3: role C's answer about an earlier photo (src/inspectai.js detectionEvent). It arrives later
  // than the photo, so it gets the current time and keeps the photo's pose; not scored.
  addDetection(e) {
    if (!e || this.done) return null;
    const ev = { t_ms: this.tMs, ...e };
    this.log.push(ev);
    this.onEvent(ev.type, ev);
    return ev;
  }

  step(dt, sim, batteryLevel, ringsPassed, ringsTotal) {
    if (this.done) return;
    if (!this.started) {
      if (sim.mode === 'landed') return;
      this.started = true;
      this.record('takeoff', sim);
      this.legStart = this.t;
    }
    this.t += dt;

    if (sim.collisionCount > this.seenCollisions) {
      this.seenCollisions = sim.collisionCount;
      this.record('collision', sim);
    }
    const id = this.def.id;
    const homeDist = Math.hypot(sim.pos[0], sim.pos[2]);
    const landedHome = sim.mode === 'landed' && homeDist < HOME_R;

    if (id === 'latihan_terbang') {
      if (this.phase === 0 && sim.pos[1] >= REACH_ALT) this.phase = 1;
      if (this.phase === 1) {
        const still = Math.hypot(sim.vel[0], sim.vel[1], sim.vel[2]) < 0.6 && sim.pos[1] >= REACH_ALT - 0.5;
        this.hover = still ? this.hover + dt : 0;
        if (this.hover >= HOVER_S) this.phase = 2;
      }
      this.progress = (this.phase + (this.phase === 1 ? this.hover / HOVER_S : 0)) / 3;
      this.text = this.phase === 0 ? `Naik ke ${REACH_ALT} m (takeoff: tahan X / A)`
        : this.phase === 1 ? `Melayang stabil ${this.hover.toFixed(1)} / ${HOVER_S} s` : 'Mendarat di helipad (H)';
      if (this.phase === 2 && landedHome) this._finish('completed');
    } else if (id === 'patroli') {
      while (this.seenRings < ringsPassed) { this.seenRings++; this.record('zone_enter', sim, { kind: 'checkpoint' }); }
      const all = ringsPassed >= ringsTotal;
      this.progress = (ringsPassed + (all && landedHome ? 1 : 0)) / (ringsTotal + 1);
      this.text = all ? 'Semua checkpoint lewat: mendarat di H' : `Checkpoint ${ringsPassed} dari ${ringsTotal}`;
      if (all && landedHome) this._finish('completed');
    } else if (id === 'rintangan') {
      const g = this.config.rings[0];
      if (this.startDist === 1) this.startDist = Math.hypot(g.x, g.z);
      const d = Math.hypot(sim.pos[0] - g.x, sim.pos[2] - g.z);
      this.progress = ringsPassed > 0 ? 1 : clamp01(1 - d / this.startDist);
      this.text = `Ke cincin tujuan: ${Math.round(d)} m (${this.seenCollisions} tabrakan)`;
      if (ringsPassed > 0) this._finish('completed');
    } else if (id === 'm4_delivery') {
      const m = this.config.mission;
      let z = false;
      for (let i = 0; i < m.noFly.length; i++) if (inRect(sim.pos[0], sim.pos[2], m.noFly[i])) z = true;
      if (z !== this.inNoFly) { this.inNoFly = z; this.record(z ? 'zone_enter' : 'zone_exit', sim, { kind: 'nofly' }); }
      const n = this.parcels.length, p = this.parcel;
      this.progress = n ? (2 * this.parcelIndex + (this.carrying ? 1 : 0)) / (2 * n) : 0;
      if (p) {
        const t = this.carrying ? p.drop : p.pickup;
        const d = Math.round(Math.hypot(sim.pos[0] - t.x, sim.pos[2] - t.z));
        const tag = n > 1 ? `Paket ${this.parcelIndex + 1}/${n}: ` : '';
        this.text = this.grab.active ? this.grab.text : this.carrying ? `${tag}antar ke ${t.name || 'zona hijau'}: ${d} m (tekan F / X di bawah 3 m)`
          : `${tag}ambil di ${t.name || 'titik kuning'}: ${d} m (tekan F / X di bawah 3 m)`;
      }
      if (z) this.text += ' | ZONA TERLARANG';
    }
    else if (id === 'm1_sar') this._stepSar(dt, sim, landedHome);
    else if (id === 'm2_foto') this._stepFoto(landedHome);
    else if (id === 'm3_agri') this._stepAgri(sim, landedHome, homeDist, batteryLevel);
    else if (id === 'm5_inspeksi') this._stepInspeksi(landedHome);

    if (this.done) return;
    if (sim.mode === 'crashed') this._finish(sim.drowned ? 'drowned' : 'crashed');
    else if (batteryLevel <= 0) this._finish('battery');
    else if (this.t > this.limitS) this._finish('timeout');
  }


  // ---- M1: fire zones hurt the drone, victims are found with mark() ----
  _stepSar(dt, sim, landedHome) {
    const m = this.config.mission;
    let f = false;
    for (let i = 0; i < m.fires.length; i++) {
      const z = m.fires[i];
      if (sim.pos[1] < (z.y || 0) + FIRE_H && Math.hypot(sim.pos[0] - z.x, sim.pos[2] - z.z) < z.r) f = true; // z.y: alas api (peta realistis)
    }
    if (f !== this.inFire) { this.inFire = f; this.record(f ? 'zone_enter' : 'zone_exit', sim, { kind: 'fire' }); if (f) this.onNotice('Zona api! Drone terbakar, naik atau menjauh'); }
    if (f) { // damage is applied 4 times a second, not every step
      this.burnAcc += dt;
      if (this.burnAcc >= 0.25 && sim.damage && !this.config.realScene) { // peta realistis: panas dari api scene sudah merusak (main.js)
        const ch = sim.damage.burn(BURN_RATE * this.burnAcc);
        this.burnAcc = 0;
        if (ch.length && sim.onDamage) sim.onDamage(ch);
      }
    }
    const n = m.victims.length;
    this.progress = this.found.size / n;
    if (this._textDue()) this.text = `Korban ditemukan ${this.found.size} dari ${n} (tandai dengan M, mode panas T)` + (f ? ' | ZONA API' : '');
    if (this.found.size === n && landedHome) this._finish('completed');
  }

  // ---- M2: shot list ----
  _stepFoto(landedHome) {
    const total = this.shotsPhoto.length + this.shotsVideo.length;
    const done = Math.min(this.photos, this.shotsPhoto.length) + Math.min(this.clips, this.shotsVideo.length);
    this.progress = done / total;
    if (this._textDue()) {
      const next = this.shotsPhoto[this.photos] || this.shotsVideo[this.clips];
      this.text = `Bidikan ${done} dari ${total}` + (this.recording ? ' | REC' : '') + (next ? ` · berikutnya: ${next.label}` : ' · daftar lengkap: mendarat di H');
    }
    if (done === total && !this.recording && landedHome) this._finish('completed');
  }

  // ---- M3: pause at H (refill, battery swap), live dose numbers ----
  _stepAgri(sim, landedHome, homeDist, batteryLevel) {
    const a = this.agri;
    this._stepPad(sim, landedHome, batteryLevel);
    if (this.sum) this.progress = this.sum.coverage;
    if (this._textDue()) {
      const cov = this.sum ? Math.round(this.sum.coverage * 100) : 0, w = this.config.wind;
      this.text = this.pad
        ? `Di H: ${this.padText()} · tangki ${Math.round(a.tank)} / ${a.m.dose.capacity}`
        : `Cakupan ${cov}% · tangki ${Math.round(a.tank)} / ${a.m.dose.capacity}` + (w ? ` · angin ${w.speed} m/s` : '') + (this.spraying ? ' | MENYEMPROT' : '') + (a.tank <= 0 ? ' | TANGKI KOSONG: mendarat di H' : '');
    }
    if (this.sum && this.sum.coverage >= 0.9 && landedHome) this._finish('completed');
  }

  // R10: landing on H starts a pause. Refill: refillSeconds() of the missing water, the water comes in during
  // it (agri.js). Battery swap: only below BATTERY_SWAP.below_pct, swap_s, all or nothing. Both run at the same
  // time, so the pause is the longer of the two. Taking off early keeps the water already in and the old battery.
  _startPad(level) {
    const a = this.agri, cap = a.m.dose.capacity;
    const missing = a.tank < cap - 0.5 ? cap - a.tank : 0, swap = level < BATTERY_SWAP.below_pct;
    if (!missing && !swap) { this.padIdle = true; return; }
    this.pad = { t0: this.t, tank0: a.tank, missing, waterS: refillSeconds(missing, cap), levelBefore: level, waterDone: !missing, swapDone: !swap };
  }

  _stepPad(sim, landedHome, level) {
    if (!landedHome) { if (this.pad) this._leavePad(sim); this.padIdle = false; return; }
    if (!this.pad && !this.padIdle) this._startPad(level);
    const p = this.pad;
    if (!p) return;
    const e = this.t - p.t0, a = this.agri;
    if (!p.waterDone) {
      a.tank = p.tank0 + refillAdded(e, p.missing, a.m.dose.capacity);
      a.empty = false;
      if (e >= p.waterS) { this._recordRefill(sim, p.tank0, p.missing, p.waterS); p.waterDone = true; this.onNotice('Tangki terisi penuh'); }
    }
    if (!p.swapDone && e >= BATTERY_SWAP.swap_s) {
      this.onBatterySwap();
      this.record('battery_swap', sim, { level_before: Math.round(p.levelBefore * 10) / 10, duration_s: BATTERY_SWAP.swap_s });
      p.swapDone = true;
      this.onNotice('Baterai diganti: 100%');
    }
    if (p.waterDone && p.swapDone) { this.pad = null; this.padIdle = true; }
  }

  // Take-off before the pause ended: the water already pumped stays, the battery is not swapped.
  _leavePad(sim) {
    const p = this.pad, e = this.t - p.t0;
    this.pad = null;
    if (!p.waterDone) {
      const added = refillAdded(e, p.missing, this.agri.m.dose.capacity);
      if (added > 0) this._recordRefill(sim, p.tank0, added, e);
      else this.agri.tank = p.tank0;
    }
    if (!p.swapDone) this.onNotice('Lepas landas sebelum baterai selesai diganti: baterai lama tetap dipakai');
  }

  // The event carries the litres that went in, so the scorer adds the same amount (scoring.js replayAgri).
  _recordRefill(sim, tank0, added, seconds) {
    const a = this.agri, litres = Math.round(added * 1000) / 1000;
    a.tank = Math.min(a.m.dose.capacity, tank0 + litres);
    this.record('refill', sim, { added: litres, duration_s: Math.round(seconds * 10) / 10 });
    a.refills++;
  }

  // Seconds the drone still has to stay on H (0 = free to go). takeoff() in a script waits for this.
  holdLeft() {
    const p = this.pad;
    if (!p || this.done) return 0;
    const e = this.t - p.t0;
    return Math.max(p.waterDone ? 0 : p.waterS - e, p.swapDone ? 0 : BATTERY_SWAP.swap_s - e, 0);
  }

  // HUD countdown, e.g. "Isi air 8 s · Ganti baterai 22 s".
  padText() {
    const p = this.pad;
    if (!p) return '';
    const e = this.t - p.t0, out = [];
    if (!p.waterDone) out.push(`Isi air ${Math.ceil(p.waterS - e)} s`);
    if (!p.swapDone) out.push(`Ganti baterai ${Math.ceil(BATTERY_SWAP.swap_s - e)} s`);
    return out.join(' · ');
  }

  // ---- M5: panels and defects ----
  _stepInspeksi(landedHome) {
    const m = this.config.mission;
    if (!this.insp) this._refreshInsp();
    const st = this.insp, found = this.foundDefects;
    this.progress = (st.panels.size / m.panels.length + found / m.defects.length) / 2;
    if (this._textDue()) this.text = `Panel terfoto ${st.panels.size} dari ${m.panels.length} · cacat difoto dan ditandai ${found} dari ${m.defects.length} (jarak aman ${m.safe.min}-${m.safe.max} m)`;
    if (st.panels.size === m.panels.length && found === m.defects.length && landedHome) this._finish('completed');
  }

  // Recomputed only when a photo or a mark was made.
  _refreshInsp() {
    const st = (this.insp = inspectionState(this.config, this.log));
    this.foundDefects = this.config.mission.defects.filter((d) => st.photographed.has(d.id) && st.marked.has(d.id)).length;
  }

  // 10 Hz telemetry frame (same object that goes to the gateway). Kept for the provisional local score and the live M3 numbers.
  sample(frame) {
    if (this.done || !this.started) return;
    this.log.push({ ...frame, type: 'sample' });
    if (this.agri) {
      sprayStep(this.agri, frame, this.config.wind);
      this.sum = agriSummary(this.agri);
      if (this.spraying && this.agri.tank <= 0) { this.spraying = false; this.onNotice('Tangki kosong: mendarat di H untuk isi ulang'); }
    }
  }

  _canShoot(sim) {
    if (this.done) return 'Misi sudah selesai';
    if (sim.mode !== 'flying') return 'Terbang dulu (kamera hanya aktif saat di udara)';
    if (sim.damage && sim.damage.camera <= 0.05) return 'Kamera pecah';
    return null;
  }
  _cam(sim) {
    const p = this.pose;
    p.pos[0] = sim.pos[0]; p.pos[1] = sim.pos[1]; p.pos[2] = sim.pos[2]; p.yaw = sim.yaw; p.pitch = this.gimbal; p.zoom = this.zoom;
    return p;
  }

  // F key. Returns a message for the toast.
  photo(sim, thermal) {
    const bad = this._canShoot(sim);
    if (bad) return `Foto: ${bad}`;
    if (this.t - this.lastPhotoT < PHOTO_GAP) return null;
    this.lastPhotoT = this.t;
    const dyaw = ((sim.yaw - sim.prevYaw + 540) % 360) - 180;
    this.photos++;
    this.record('photo', sim, {
      visible: visibleObjects(this._cam(sim), this.config, { thermal }),
      speed: Math.round(Math.hypot(sim.vel[0], sim.vel[1], sim.vel[2]) * 100) / 100,
      yaw_rate: Math.round((dyaw / STEP) * 10) / 10,
    });
    if (this.def.id === 'm5_inspeksi') this._refreshInsp();
    return `Foto #${this.photos}`;
  }

  // R key. Toggles recording. Returns a message.
  toggleRecord(sim) {
    if (this.recording) {
      this.recording = false; this.clips++;
      this.record('record_stop', sim);
      return `Rekaman ${this.clips} disimpan`;
    }
    const bad = this._canShoot(sim);
    if (bad) return `Rekam: ${bad}`;
    this.recording = true;
    this.record('record_start', sim);
    return 'Merekam... (tekan R untuk berhenti)';
  }

  // M key (M1 and M5). The answer tells the pilot whether the mark counted.
  mark(sim, thermal) {
    const id = this.def.id;
    if (id !== 'm1_sar' && id !== 'm5_inspeksi') return 'Tandai hanya dipakai di misi pencarian dan inspeksi';
    const bad = this._canShoot(sim);
    if (bad) return `Tandai: ${bad}`;
    const e = this.record('mark', sim, { visible: visibleObjects(this._cam(sim), this.config, { thermal }) });
    if (id === 'm1_sar') {
      const v = markedVictim(this.config, e);
      if (!v) return 'Tanda salah: tidak ada korban di bingkai dalam radius 5 m';
      this.found.add(v.id);
      return `Korban #${v.id} ditandai (${this.found.size} dari ${this.config.mission.victims.length})`;
    }
    this._refreshInsp();
    const ids = markedDefects(e);
    return ids.length ? `Cacat #${ids.join(', #')} ditandai` : 'Tanda salah: tidak ada cacat di bingkai dalam 10 m';
  }

  // G key (hold). on = true / false.
  setSpray(on, sim) {
    if (this.def.id !== 'm3_agri' || this.done) return 'Semprot hanya dipakai di misi penyiraman';
    if (!on) { if (this.spraying) { this.spraying = false; this.record('spray', sim, { on: false }); } return null; }
    if (sim.mode !== 'flying') return 'Semprot: terbang dulu';
    if (this.agri.tank <= 0) return 'Tangki kosong: mendarat di H untuk isi ulang';
    if (!this.spraying) { this.spraying = true; this.record('spray', sim, { on: true }); }
    return null;
  }

  // Why P cannot be used now, or null when it can (M4 only).
  _pickupDropRefusal(sim) {
    const p = this.parcel;
    if (!p) return 'Semua paket sudah diantar';
    const t = this.carrying ? p.drop : p.pickup;
    // Height above the spot itself: a drop place can be a roof (helipad), y = its surface.
    if (sim.mode !== 'flying' || sim.pos[1] - (t.y || 0) > NEAR_ALT) return 'Terbang rendah (di bawah 3 m) dulu';
    if (Math.hypot(sim.pos[0] - t.x, sim.pos[2] - t.z) > t.r + ZONE_MARGIN) return this.carrying ? 'Terlalu jauh dari zona antar' : 'Terlalu jauh dari titik ambil';
    return null;
  }

  // M4: the parcel being fetched or carried, null when all are delivered.
  get parcel() { return this.parcels[this.parcelIndex] || null; }

  // M4: the running countdown { kind, to, limit_s, left_s } (left_s < 0 = late), null before takeoff and after the last drop.
  get leg() {
    if (!this.started || this.done || !this.parcel) return null;
    const l = this.legs[2 * this.parcelIndex + (this.carrying ? 1 : 0)];
    return l ? { kind: l.kind, to: l.to, limit_s: l.limit_s, left_s: l.limit_s - (this.t - this.legStart) } : null;
  }

  // Ends the current leg: "tepat waktu, sisa 12 s" or "terlambat 5 s" for the toast.
  _endLeg() {
    const l = this.leg;
    this.legStart = this.t;
    if (!l) return '';
    const left = Math.round(l.left_s);
    return left >= 0 ? ` (tepat waktu, sisa ${left} s)` : ` (terlambat ${-left} s)`;
  }

  // The claws have closed on the parcel / let it go: the pickup or drop event, at this pose.
  _commitPickupDrop(sim) {
    const n = this.parcels.length, id = this.parcel.id, timing = this._endLeg();
    if (!this.carrying) {
      this.carrying = true;
      this.record('pickup', sim, { parcel: id });
      return (n > 1 ? `Paket ${id} diambil` : 'Paket diambil') + timing;
    }
    this.carrying = false;
    this.record('drop', sim, { parcel: id });
    this.parcelIndex++;
    if (this.parcelIndex < n) return `Paket ${id} diantar${timing}, ${n - this.parcelIndex} lagi`;
    this.delivered = true;
    this._finish('completed');
    return (n > 1 ? 'Semua paket diantar' : 'Paket dilepas') + timing;
  }

  // P key and the pickup()/drop() commands: checks the rule (below 3 m and in the zone), then the drone comes
  // down by itself and the gripper closes or opens (grab.js). The event is recorded when the claws are done.
  // Returns a message for the toast, or null when this mission has no pickup.
  beginPickupDrop(sim) {
    if (this.def.id !== 'm4_delivery' || this.done) return null;
    if (this.grab.active) return 'Capit sedang bekerja';
    const no = this._pickupDropRefusal(sim);
    if (no) return no;
    const p = this.parcel, pick = !this.carrying, t = pick ? p.pickup : p.drop;
    const tx = pick ? t.x : sim.pos[0], tz = pick ? t.z : sim.pos[2];
    const g = Math.max(sim.ground ? sim.ground(tx, tz) : 0, t.y || 0); // roof spots: their own surface
    const ok = this.grab.start(sim, pick ? 'pickup' : 'drop', tx, tz, g,
      (s) => this.onNotice(this._commitPickupDrop(s)), (msg) => this.onNotice(msg));
    if (!ok) return 'Capit belum bisa dipakai';
    return pick ? 'Turun ke paket, capit terbuka' : 'Turun ke zona, paket diletakkan';
  }

  // Instant pickup/drop without the manoeuvre (unit tests, the mock server). Same rule, same events.
  pickupDrop(sim) {
    if (this.def.id !== 'm4_delivery' || this.done) return null;
    return this._pickupDropRefusal(sim) || this._commitPickupDrop(sim);
  }

  // Pause menu "Akhiri dan lihat skor": the pilot ends the run on purpose (counts as completed).
  endNow() { if (!this.done) this._finish('completed'); }

  _finish(reason) {
    this.done = true;
    this.reason = reason;
    this.finish = { t_ms: this.tMs, battery: 0, reason, progress: this.progress };
  }

  // Provisional score from the local log (the real gateway recomputes it on the server).
  result(batteryLevel) {
    this.finish.battery = batteryLevel;
    return scoreFromEvents(this.def.id, this.config, this.log, this.finish);
  }
}
