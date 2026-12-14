// Angka untuk panel drone dan panel beban di HUD (murni, diuji di Node). Gambarnya ada di hud.js.
// Hanya membaca model yang sudah ada (baterai, kerusakan, misi); tidak mengubah fisika.
import { PHYS } from './config.js';
import { DEFAULT_BATTERY } from './battery.js';
import { stateOf } from './damage.js';

export const RTH_SPEED = 6;      // m/s, laju jelajah yang diasumsikan untuk pulang ke H
export const DESCENT_SPEED = 2;  // m/s, turun ke pad
export const TYPICAL_SPEED = 4;  // m/s, laju rata-rata untuk perkiraan sisa waktu terbang
const RESERVE_MARGIN = 1.25;     // 25% cadangan di atas perkiraan pulang
const RESERVE_FLOOR = 5;         // % minimum, juga saat sudah di atas H

// Laju drain (%/s) pada laju dan beban tertentu, dengan pengali kerusakan baterai.
export function drainRate(cfg, speed, payloadKg = 0, drainMul = 1) {
  const c = { ...DEFAULT_BATTERY, ...(cfg || {}) };
  return (c.drain_idle + c.drain_speed * speed + c.drain_kg * payloadKg) * drainMul;
}

// Persen baterai yang dibutuhkan untuk pulang ke H dari pos (terbang mendatar lalu turun), plus cadangan.
export function homeReserve(pos, cfg, payloadKg = 0, drainMul = 1, speedCap = PHYS.maxSpeed) {
  const v = Math.max(1, Math.min(RTH_SPEED, speedCap));
  const d = Math.hypot(pos[0], pos[2]), h = Math.max(0, pos[1]);
  const pct = drainRate(cfg, v, payloadKg, drainMul) * (d / v) + drainRate(cfg, 0, payloadKg, drainMul) * (h / DESCENT_SPEED);
  return Math.min(100, Math.max(RESERVE_FLOOR, pct * RESERVE_MARGIN));
}

// Perkiraan detik terbang yang tersisa pada laju rata-rata TYPICAL_SPEED.
export function flightLeftS(level, cfg, payloadKg = 0, drainMul = 1) {
  const r = drainRate(cfg, TYPICAL_SPEED, payloadKg, drainMul);
  return r > 0 ? Math.max(0, level) / r : Infinity;
}

// Baling-baling: keadaan tiap rotor (FL FR RL RR), daya angkat, batas laju, dan arah tarikan dari model kerusakan.
export function rotorPanel(damage) {
  const fx = damage.fx;
  const states = damage.rotors.map(stateOf);
  const drift = Math.hypot(fx.driftRight, fx.driftForward);
  let pull = null;
  if (drift >= 0.3) pull = Math.abs(fx.driftRight) >= Math.abs(fx.driftForward) ? (fx.driftRight > 0 ? 'kanan' : 'kiri') : (fx.driftForward > 0 ? 'depan' : 'belakang');
  const broken = states.filter((s) => s === 'broken').length;
  return {
    health: damage.rotors.slice(), states, lift: fx.lift,
    speedCap: PHYS.maxSpeed * fx.speedScale, pull, spin: Math.abs(fx.yawBias) >= 5,
    broken, level: broken ? 'bad' : states.includes('damaged') ? 'warn' : 'ok',
  };
}

// Jarak dari titik ke permukaan kotak struktur M5 (0 di dalam).
export function facadeDistance(s, pos) {
  const dx = Math.max(s.x - s.w / 2 - pos[0], 0, pos[0] - (s.x + s.w / 2));
  const dy = Math.max(s.y0 - pos[1], 0, pos[1] - s.y1);
  const dz = Math.max(s.z - s.d / 2 - pos[2], 0, pos[2] - (s.z + s.d / 2));
  return Math.hypot(dx, dy, dz);
}

// Panel beban per misi, atau null bila misi itu tidak membawa apa-apa yang perlu ditampilkan.
// M3 tangki, M4 paket, M5 jarak ke fasad dan ketajaman kamera (ambang yang sama dengan penilai).
export function loadPanel(run, pos, speed, yawRate) {
  if (!run) return null;
  const m = run.config.mission || {};
  if (run.agri) {
    const a = run.agri, cap = a.m.dose.capacity, flow = a.m.dose.flow;
    const pad = run.pad ? (!run.pad.waterDone ? 'isi air' : !run.pad.swapDone ? 'ganti baterai' : null) : null;
    return { kind: 'tank', liters: a.tank, capacity: cap, share: cap > 0 ? a.tank / cap : 0, flow, sprayLeftS: flow > 0 ? a.tank / flow : 0, spraying: !!run.spraying, pad };
  }
  if (run.parcels && run.parcels.length && run.def.id === 'm4_delivery') {
    const states = run.parcels.map((p, i) => (i < run.parcelIndex ? 'done' : i === run.parcelIndex && run.carrying ? 'carried' : 'waiting'));
    const p = run.parcels[Math.min(run.parcelIndex, run.parcels.length - 1)];
    return { kind: 'parcel', carrying: !!run.carrying, kg: m.payload_kg || 0, states, index: run.parcelIndex, dropName: run.carrying && p ? p.drop.name || 'zona antar' : '' };
  }
  if (m.structure && m.safe) {
    const dist = facadeDistance(m.structure, pos);
    const sharp = speed <= 0.5 && Math.abs(yawRate) <= 10;
    return { kind: 'facade', dist, min: m.safe.min, max: m.safe.max, band: dist < m.safe.min ? 'near' : dist > m.safe.max ? 'far' : 'ok', sharp };
  }
  return null;
}

// Batas laju gabungan (m/s) dan penyebab utamanya, untuk busur kecepatan: kerusakan baling (damage.fx), beban dan
// baterai lemah (load.js). Penyebab = faktor terkecil di bawah 0,99.
export function speedCapText(damageScale = 1, load = null) {
  const loadOnly = load ? load.speedScale / (load.sag || 1) : 1, sag = load ? load.sag || 1 : 1;
  const cap = PHYS.maxSpeed * damageScale * loadOnly * sag;
  const why = [['baling rusak', damageScale], ['beban', loadOnly], ['baterai lemah', sag]].filter(([, f]) => f < 0.99).sort((a, b) => a[1] - b[1]).map(([w]) => w);
  return { cap, why };
}

// "3:40"
export const mmss = (s) => { if (!Number.isFinite(s)) return '–'; const t = Math.max(0, Math.round(s)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
