// Detektor peran C lewat gateway (POST /api/v1/detect). Setiap foto yang berhasil mengirim gambar kamera drone
// (JPEG 640x360, sama dengan Dataset beku) beserta pose kamera; jawabannya digambar sebagai kotak di popup kamera
// dan ditulis di log editor. Hanya tampilan: penilaian tetap memakai daftar `visible` dari vision.js (kebenaran
// dunia), dan detect("label") di skrip tetap lokal supaya run bisa diulang (replay) dan dinilai tanpa layanan AI.
// Modul ini murni (tanpa Three.js) supaya bisa diuji di Node; main.js yang merender dan memotret.
import { CAM } from './camera-model.js';

const DEG = Math.PI / 180;
export const DETECT_SIZE = { w: 640, h: 360 }; // kontrak v0.2: JPEG 640x360, bbox detektor dalam piksel gambar ini
export const DETECT_JPEG_QUALITY = 0.85;
export const DETECT_SHOW_MS = 3000; // lama kotak terlihat; gambarnya sudah lewat saat drone bergerak
const MAX_LISTED = 6;

// FOV vertikal efektif (derajat) setelah zoom. Three.js membagi tan(fov/2) dengan zoom.
export function effectiveFov(zoom = 1, vfov = CAM.vfov) {
  const z = Number.isFinite(zoom) && zoom > 0 ? zoom : 1;
  return Math.round((2 * Math.atan(Math.tan((vfov / 2) * DEG) / z)) / DEG * 100) / 100;
}

// camera_pose kontrak: pos [x,y,z] meter, quat [x,y,z,w] orientasi dunia kamera (Three.js: -z = arah pandang), fov vertikal.
export function detectPose(pos, quat, zoom = 1) {
  const r = (v, n) => Math.round(v * 10 ** n) / 10 ** n;
  return { pos: pos.map((v) => r(v, 3)), quat: quat.map((v) => r(v, 5)), fov: effectiveFov(zoom) };
}

// Kotak siap gambar: posisi dan ukuran dalam persen bingkai, dipotong ke dalam gambar. Kotak rusak dibuang.
export function detectBoxes(r) {
  if (!r || !r.ok || !Array.isArray(r.objects)) return [];
  const out = [];
  for (const o of r.objects) {
    const b = o && o.box;
    if (!Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite)) continue;
    const x1 = Math.max(0, Math.min(1, b[0])), y1 = Math.max(0, Math.min(1, b[1]));
    const x2 = Math.max(0, Math.min(1, b[0] + b[2])), y2 = Math.max(0, Math.min(1, b[1] + b[3]));
    if (x2 <= x1 || y2 <= y1) continue;
    out.push({
      label: String(o.label), score: Number.isFinite(o.score) ? o.score : 0,
      left: x1 * 100, top: y1 * 100, width: (x2 - x1) * 100, height: (y2 - y1) * 100,
    });
  }
  return out.sort((a, b) => b.score - a.score);
}

// Satu baris log untuk jawaban /detect. null = tidak perlu ditulis (gateway offline: tidak ada yang dikirim).
export function detectLine(r) {
  if (!r) return null;
  if (!r.ok) {
    if (r.reason === 'offline') return null;
    if (r.reason === 'ai_down') return { text: 'Detektor: server AI offline', kind: 'warn' };
    if (r.reason === 'not_supported') return { text: `Detektor belum tersedia di layanan AI: ${r.message}`, kind: 'warn' };
    return { text: `Detektor gagal: ${r.message}`, kind: 'error' };
  }
  const who = [r.model, Number.isFinite(r.latency_ms) ? `${Math.round(r.latency_ms)} ms` : null].filter(Boolean).join(', ');
  const head = `Detektor${who ? ` (${who})` : ''}`;
  const boxes = detectBoxes(r);
  if (!boxes.length) return { text: `${head}: tidak ada objek`, kind: 'info' };
  const listed = boxes.slice(0, MAX_LISTED).map((b) => `${b.label} ${Math.round(b.score * 100)}%`).join(', ');
  const more = boxes.length > MAX_LISTED ? ` (+${boxes.length - MAX_LISTED} lagi)` : '';
  return { text: `${head}: ${listed}${more}`, kind: 'ok' };
}

// Satu permintaan sekaligus: foto beruntun saat jawaban belum datang tidak dikirim (detektor lokal bisa lambat).
// Galat yang sama tidak ditulis berulang; begitu ada jawaban yang berhasil, galat berikutnya ditulis lagi.
export function createDetectGate() {
  let busy = false, lastFail = '';
  return {
    get busy() { return busy; },
    begin() { if (busy) return false; busy = true; return true; },
    // Mengembalikan baris log yang perlu ditulis (atau null).
    end(r) {
      busy = false;
      const line = detectLine(r);
      if (!line) return null;
      if (r.ok) { lastFail = ''; return line; }
      if (line.text === lastFail) return null;
      lastFail = line.text;
      return line;
    },
  };
}
