// Rekaman hasil misi untuk layar akhir (murni, diuji di Node). Semua angka dihitung ulang dari log run, sama seperti
// penilai: jalur terbang dari telemetri 10 Hz, M3 cakupan per sel dan garis waktu semprot/isi air/ganti baterai,
// M4 waktu tiap kaki dan titik jatuh paket, M5 cacat yang difoto beserta posisinya. Gambar dan HTML ada di debriefview.js.
import { replayAgri, inspectionState, severityOf, aiKinds, kindAccuracy } from './scoring.js';
import { agriSummary, cellState } from './agri.js';
import { legsOf, legTimes, parcelsOf } from './parcelpick.js';

const TRACK_STEP = 1.5; // m antara dua titik jalur yang disimpan
const FACE_NAME = { N: 'utara', S: 'selatan', E: 'timur', W: 'barat' };

// Jalur terbang dari sampel telemetri: [{ x, z, y, t, spray }], titik yang lebih dekat dari step meter dilewati.
// Titik terakhir selalu ikut supaya jalur berakhir di posisi drone saat misi selesai.
export function flightTrack(log, step = TRACK_STEP) {
  const out = [];
  let lastSample = null;
  for (const e of log) {
    if (e.type !== 'sample' || !e.pos) continue;
    const p = { x: e.pos[0], z: e.pos[2], y: e.pos[1], t: e.t_ms / 1000, spray: !!e.spraying };
    const prev = out[out.length - 1];
    if (!prev || p.spray !== prev.spray || Math.hypot(p.x - prev.x, p.z - prev.z) >= step) out.push(p);
    lastSample = p;
  }
  if (lastSample && out[out.length - 1] !== lastSample) out.push(lastSample);
  return out;
}

// Kotak dunia yang digambar: jalur, H, dan benda misi, ditambah tepi pad meter, dengan rasio lebar:tinggi aspect.
export function mapFrame(points, aspect = 1.2, pad = 15) {
  let minX = 0, maxX = 0, minZ = 0, maxZ = 0; // H selalu masuk
  for (const p of points) {
    if (p.x < minX) minX = p.x; if (p.x > maxX) maxX = p.x;
    if (p.z < minZ) minZ = p.z; if (p.z > maxZ) maxZ = p.z;
  }
  minX -= pad; maxX += pad; minZ -= pad; maxZ += pad;
  let w = maxX - minX, h = maxZ - minZ;
  if (w / h < aspect) { const g = h * aspect - w; minX -= g / 2; maxX += g / 2; w = h * aspect; }
  else { const g = w / aspect - h; minZ -= g / 2; maxZ += g / 2; h = w / aspect; }
  return { minX, maxX, minZ, maxZ, w, h };
}

// Selang waktu dari peristiwa yang membawa duration_s (isi air, ganti baterai): berakhir saat peristiwa dicatat.
const span = (e, kind) => ({ kind, t0: Math.max(0, e.t_ms / 1000 - (e.duration_s || 0)), t1: e.t_ms / 1000 });

// M3: cakupan, dosis per sel (0 belum, 1 kurang, 2 tepat, 3 berlebih, -1 zona larangan), dan garis waktu.
export function agriDebrief(config, log, endS) {
  const a = replayAgri(config, log), sum = agriSummary(a);
  const state = new Int8Array(a.dose.length);
  for (let i = 0; i < a.dose.length; i++) state[i] = a.kind[i] === 1 ? -1 : cellState(a, i);
  const timeline = [];
  let on = null;
  for (const e of log) {
    if (e.type === 'spray') {
      if (e.on && on === null) on = e.t_ms / 1000;
      else if (!e.on && on !== null) { timeline.push({ kind: 'spray', t0: on, t1: e.t_ms / 1000 }); on = null; }
    } else if (e.type === 'refill') timeline.push(span(e, 'refill'));
    else if (e.type === 'battery_swap') timeline.push(span(e, 'swap'));
  }
  if (on !== null) timeline.push({ kind: 'spray', t0: on, t1: endS });
  timeline.sort((p, q) => p.t0 - q.t0);
  return {
    coverage: sum.coverage, waste: sum.waste, refills: a.refills, swaps: log.filter((e) => e.type === 'battery_swap').length,
    grid: { nx: a.nx, nz: a.nz, cell: config.mission.field.cell, min: config.mission.field.min, state }, timeline,
  };
}

// M4: tiap kaki (ambil/antar) dengan waktunya terhadap batasnya, dan tiap paket dengan titik jatuhnya.
export function deliveryDebrief(config, log) {
  const m = config.mission, drops = log.filter((e) => e.type === 'drop');
  const legs = legTimes(legsOf(m), log).map((l) => ({
    parcel: l.parcel, kind: l.kind, name: l.to.name || (l.kind === 'pickup' ? 'titik ambil' : 'zona antar'),
    dur_s: l.dur_s, limit_s: l.limit_s, late: l.dur_s !== null && l.dur_s > l.limit_s,
  }));
  const parcels = parcelsOf(m).map((p, i) => {
    const d = drops.find((e) => e.parcel === p.id) || (drops[i] && drops[i].parcel === undefined ? drops[i] : null);
    const at = d ? { x: d.pose.pos[0], z: d.pose.pos[2] } : null;
    return {
      id: p.id, pickup: { x: p.pickup.x, z: p.pickup.z, name: p.pickup.name || '' }, drop: { x: p.drop.x, z: p.drop.z, r: p.drop.r, name: p.drop.name || '' },
      at, dist: at ? Math.hypot(at.x - p.drop.x, at.z - p.drop.z) : null,
    };
  });
  return { legs, parcels };
}

// M5: semua cacat; posisi hanya untuk yang sudah difoto (yang belum ditemukan tidak dibocorkan).
// photo_t_ms = waktu foto pertama yang memuatnya, kunci gambar kecil di main.js.
export function inspectionDebrief(config, log) {
  const m = config.mission, st = inspectionState(config, log), s = m.structure, kinds = aiKinds(log);
  const defects = m.defects.map((d) => {
    const found = st.photographed.has(d.id), ai = found ? kinds.get(d.id) : null;
    return {
      id: d.id, kind: d.kind, severity: severityOf(d), photographed: found, marked: st.marked.has(d.id),
      photo_t_ms: found ? st.photographed.get(d.id) : null,
      ai: ai ? { kind: ai.kind, score: ai.score, right: ai.kind === d.kind } : null, // v0.3: role C's kind
      ...(found ? { x: d.x, z: d.z, height: Math.round(d.y - (s ? s.y0 || 0 : 0)), face: FACE_NAME[d.face] || d.face || '' } : {}),
    };
  });
  return { defects, panels: { covered: st.panels.size, total: m.panels.length }, wrong: st.wrong, aiKinds: kindAccuracy(m.defects, kinds) };
}

// Semua yang dibutuhkan layar akhir. endS = lama misi (detik). Misi lain hanya mendapat jalur dan denah.
export function missionDebrief(missionId, config, log, endS) {
  const track = flightTrack(log);
  const pts = track.slice();
  const m = config.mission || {};
  const out = { mission: missionId, time_s: endS, track };
  if (missionId === 'm3_agri' && m.field) {
    out.agri = agriDebrief(config, log, endS);
    pts.push({ x: m.field.min[0], z: m.field.min[1] }, { x: m.field.max[0], z: m.field.max[1] });
  } else if (missionId === 'm4_delivery') {
    out.delivery = deliveryDebrief(config, log);
    for (const p of out.delivery.parcels) pts.push(p.pickup, p.drop);
  } else if (missionId === 'm5_inspeksi' && m.defects) {
    out.inspection = inspectionDebrief(config, log);
    if (m.structure) pts.push({ x: m.structure.x - m.structure.w / 2, z: m.structure.z - m.structure.d / 2 }, { x: m.structure.x + m.structure.w / 2, z: m.structure.z + m.structure.d / 2 });
  }
  out.frame = mapFrame(pts);
  return out;
}

// "9:59" untuk detik.
export const clock = (s) => { const t = Math.max(0, Math.round(s)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
