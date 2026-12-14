// Tampilan rekaman hasil misi (debrief.js menyiapkan datanya): panel kiri berupa HTML untuk layar akhir, dan denah
// kanan yang digambar di kanvas: peta dari atas, jalur terbang dari telemetri, dan benda misi (lahan M3 per sel,
// zona dan titik jatuh M4, cacat yang difoto M5). HTML panel dibangun dari angka dan teks dunia; semua teks di-escape.
import { esc } from './ui.js';
import { clock } from './debrief.js';

export const MAP_W = 480, MAP_H = 400; // ukuran tampil (px CSS panggung); kanvas digambar 2x supaya tajam
const FONT = 'Bahnschrift, "Segoe UI", system-ui, sans-serif';
const TAU = Math.PI * 2;
const COL = {
  bg: '#18303d', box: '#3d5666', boxEdge: '#56717f', tree: '#2f6b4a', obstacle: '#ff8a1f', text: '#dfe8ee', muted: '#9fb3c1', ink: '#05090c',
  track: '#ffb35c', spray: '#7fe3ff', home: '#eef3f6', pickup: '#ffc247', drop: '#3ccf8e', defect: '#ff5a4e', structure: '#7a4fd0',
};
// M3: warna sel menurut dosis (debrief.js agriDebrief: -1 larangan, 0 belum, 1 kurang, 2 tepat, 3 berlebih).
export const CELL_COL = { '-1': 'rgba(255,90,78,0.35)', 0: '#2f6a35', 1: '#d9a93a', 2: '#3ccf8e', 3: '#ff5a4e' };
const SEVERITY = { ringan: 'ringan', sedang: 'sedang', berat: 'berat' };

const pct = (v) => `${Math.round(v * 100)}%`;
const metric = (label, value) => `<div class="dbf-m"><small>${esc(label)}</small><b>${esc(value)}</b></div>`;

// ---- panel kiri ----
function agriPanel(a, endS) {
  const T = Math.max(1, endS);
  const bars = a.timeline.map((s) => {
    const l = (s.t0 / T) * 100, w = Math.max(0.6, ((s.t1 - s.t0) / T) * 100);
    return `<i class="k-${s.kind}" style="left:${l.toFixed(2)}%;width:${Math.min(w, 100 - l).toFixed(2)}%"></i>`;
  }).join('');
  return `<div class="dbf-ms">${metric('Cakupan', pct(a.coverage))}${metric('Waktu misi', clock(endS))}${metric('Isi ulang', String(a.refills))}${metric('Ganti baterai', String(a.swaps))}</div>
    <p class="tag">Garis waktu</p><div class="dbf-tl">${bars}</div>
    <div class="dbf-axis"><span>0:00</span><span>${esc(clock(endS))}</span></div>
    <p class="dbf-legend"><span class="k-spray"></span>semprot <span class="k-refill"></span>isi air <span class="k-swap"></span>ganti baterai</p>`;
}

function deliveryPanel(d) {
  const rows = d.legs.map((l) => {
    const share = l.dur_s === null ? 0 : Math.min(1, l.dur_s / l.limit_s);
    const tight = l.dur_s !== null && !l.late && l.limit_s - l.dur_s < 0.2 * l.limit_s;
    const cls = l.dur_s === null ? 'none' : l.late ? 'late' : tight ? 'tight' : 'ok';
    const time = l.dur_s === null ? 'belum' : `${clock(l.dur_s)} / ${clock(l.limit_s)}`;
    return `<div class="dbf-leg"><span>Paket ${esc(l.parcel)} · ${l.kind === 'pickup' ? 'ambil' : 'antar'}<small>${esc(l.name)}</small></span><span class="bar ${cls}"><i style="width:${(share * 100).toFixed(1)}%"></i></span><span class="num">${esc(time)}</span></div>`;
  }).join('');
  const drops = d.parcels.map((p) => `<tr><td>Paket ${esc(p.id)}</td><td class="num">${p.dist === null ? '-' : `${p.dist.toFixed(1)} m`}</td><td class="muted">${p.at ? `dari pusat ${esc(p.drop.name || 'zona antar')}` : 'belum diantar'}</td></tr>`).join('');
  return `<p class="tag">Kaki pengantaran (waktu terpakai / batas)</p>${rows}
    <p class="dbf-legend"><span class="k-ok"></span>tepat waktu <span class="k-tight"></span>sisa di bawah 20% <span class="k-late"></span>terlambat</p>
    <p class="tag">Titik jatuh paket</p><table>${drops}</table>`;
}

function inspectionPanel(r, thumbs) {
  const cards = r.defects.map((d) => {
    if (!d.photographed) return `<div class="dbf-card none"><div class="ph">belum ditemukan</div><b>Cacat #${esc(d.id)}</b><small>posisi tidak ditampilkan</small></div>`;
    const src = thumbs && thumbs.get(d.photo_t_ms);
    const img = src ? `<img src="${esc(src)}" alt="Foto cacat ${esc(d.id)}">` : '<div class="ph">foto tidak tersimpan</div>';
    const ai = d.ai ? `<small class="ai ${d.ai.right ? 'ok' : 'bad'}">AI: ${esc(d.ai.kind)} ${Math.round(d.ai.score * 100)}% ${d.ai.right ? '✓' : '✗'}</small>` : '';
    return `<div class="dbf-card">${img}<b>#${esc(d.id)} ${esc(d.kind)} · ${esc(SEVERITY[d.severity] || d.severity)}</b>
      <small>sisi ${esc(d.face)} · tinggi ${esc(d.height)} m · ${d.marked ? 'ditandai' : 'belum ditandai'}</small><small>foto pada ${esc(clock(d.photo_t_ms / 1000))}</small>${ai}</div>`;
  }).join('');
  const found = r.defects.filter((d) => d.photographed).length;
  const a = r.aiKinds;
  const ai = a && a.total ? ` · jenis menurut AI benar ${a.right} dari ${a.total}` : '';
  return `<p class="tag">Bukti foto: ${found} dari ${r.defects.length} cacat · fasad ${r.panels.covered} dari ${r.panels.total} panel${ai}</p><div class="dbf-cards">${cards}</div>`;
}

// HTML panel misi (kiri, di bawah rincian skor). Misi tanpa panel khusus: hanya waktu misi.
export function debriefPanelHtml(d) {
  if (!d) return '';
  if (d.agri) return agriPanel(d.agri, d.time_s);
  if (d.delivery) return deliveryPanel(d.delivery);
  if (d.inspection) return inspectionPanel(d.inspection, d.thumbs);
  return `<div class="dbf-ms">${metric('Waktu misi', clock(d.time_s))}</div>`;
}

// Kolom kanan: kanvas denah dan keterangan warnanya.
export function debriefMapHtml(d) {
  if (!d) return '';
  const keys = ['<span class="k-track"></span>jalur terbang'];
  if (d.agri) keys.push('<span class="k-sprayline"></span>jalur menyemprot', '<span class="k-c2"></span>dosis tepat', '<span class="k-c1"></span>kurang', '<span class="k-c3"></span>berlebih');
  if (d.delivery) keys.push('<span class="k-pickup"></span>ambil', '<span class="k-drop"></span>zona antar');
  if (d.inspection) keys.push('<span class="k-defect"></span>cacat difoto');
  return `<canvas id="dbf-map" width="${MAP_W * 2}" height="${MAP_H * 2}" style="width:${MAP_W}px;height:${MAP_H}px"></canvas><p class="dbf-legend">${keys.join(' ')}</p>`;
}

// ---- denah ----
export function drawDebriefMap(canvas, config, d) {
  if (!canvas || !d) return;
  const g = canvas.getContext('2d'), W = canvas.width, H = canvas.height, f = d.frame;
  const s = Math.min(W / f.w, H / f.h), ox = (W - f.w * s) / 2, oy = (H - f.h * s) / 2;
  const X = (x) => ox + (x - f.minX) * s, Z = (z) => oy + (z - f.minZ) * s;
  const k = W / MAP_W; // 2: ukuran garis dan huruf dalam piksel kanvas
  const rect = (b, fill, edge) => {
    const x = X(b.x - b.w / 2), y = Z(b.z - b.d / 2);
    g.fillStyle = fill; g.fillRect(x, y, b.w * s, b.d * s);
    if (edge) { g.strokeStyle = edge; g.lineWidth = k; g.strokeRect(x, y, b.w * s, b.d * s); }
  };
  g.fillStyle = COL.bg; g.fillRect(0, 0, W, H);
  for (const t of config.trees || []) rect(t, COL.tree);
  for (const b of [...(config.buildings || []), ...(config.mapBoxes || []), ...(config.solids || []).filter((x) => !x.hidden)]) rect(b, COL.box, COL.boxEdge);
  for (const b of config.obstacles || []) rect(b, COL.obstacle);
  const m = config.mission || {};
  if (m.noFly) { g.fillStyle = 'rgba(214,69,69,0.4)'; for (const z of m.noFly) g.fillRect(X(z.min[0]), Z(z.min[1]), (z.max[0] - z.min[0]) * s, (z.max[1] - z.min[1]) * s); }
  if (d.agri) drawCells(g, d.agri.grid, X, Z, s);
  if (m.structure && d.inspection) rect(m.structure, COL.structure, '#b39af0');

  // jalur: jingga saat terbang, hijau saat menyemprot (M3)
  const tr = d.track;
  g.lineJoin = 'round'; g.lineCap = 'round';
  for (let i = 1; i < tr.length; i++) {
    g.strokeStyle = tr[i].spray && tr[i - 1].spray ? COL.spray : COL.track;
    g.lineWidth = (tr[i].spray ? 2.2 : 1.6) * k;
    g.beginPath(); g.moveTo(X(tr[i - 1].x), Z(tr[i - 1].z)); g.lineTo(X(tr[i].x), Z(tr[i].z)); g.stroke();
  }

  if (d.delivery) drawDelivery(g, d.delivery, X, Z, s, k);
  if (d.inspection) for (const df of d.inspection.defects) if (df.photographed) badge(g, X(df.x), Z(df.z), 8 * k, COL.defect, String(df.id), k);
  home(g, X(0), Z(0), 9 * k, k);
  if (tr.length) { const e = tr[tr.length - 1]; g.fillStyle = COL.text; g.beginPath(); g.arc(X(e.x), Z(e.z), 3.5 * k, 0, TAU); g.fill(); }
  scaleBar(g, s, k, H);
  g.fillStyle = COL.muted; g.font = `600 ${12 * k}px ${FONT}`; g.textAlign = 'right'; g.fillText('U ↑', W - 8 * k, 16 * k); g.textAlign = 'left';
}

function drawCells(g, grid, X, Z, s) {
  const c = grid.cell * s;
  for (let i = 0; i < grid.nx; i++) for (let j = 0; j < grid.nz; j++) {
    g.fillStyle = CELL_COL[grid.state[i * grid.nz + j]];
    g.fillRect(X(grid.min[0] + i * grid.cell), Z(grid.min[1] + j * grid.cell), c + 0.5, c + 0.5);
  }
}

function drawDelivery(g, d, X, Z, s, k) {
  g.font = `600 ${11 * k}px ${FONT}`;
  for (const p of d.parcels) {
    const zx = X(p.drop.x), zz = Z(p.drop.z), r = Math.max(6 * k, p.drop.r * s);
    g.strokeStyle = COL.drop; g.lineWidth = 2 * k; g.beginPath(); g.arc(zx, zz, r, 0, TAU); g.stroke();
    badge(g, X(p.pickup.x), Z(p.pickup.z), 7 * k, COL.pickup, String(p.id), k);
    if (p.at) { g.fillStyle = COL.home; g.beginPath(); g.arc(X(p.at.x), Z(p.at.z), 3 * k, 0, TAU); g.fill(); }
    const label = `${p.id} · ${p.dist === null ? 'belum' : `${p.dist.toFixed(1)} m`}`;
    g.fillStyle = COL.ink; const w = g.measureText(label).width;
    g.fillRect(zx + r + 3 * k, zz - 8 * k, w + 8 * k, 16 * k);
    g.fillStyle = COL.text; g.fillText(label, zx + r + 7 * k, zz + 4 * k);
  }
}

function badge(g, x, y, r, fill, text, k) {
  g.fillStyle = fill; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
  g.strokeStyle = COL.ink; g.lineWidth = 1.5 * k; g.stroke();
  g.fillStyle = COL.ink; g.font = `700 ${Math.round(r * 1.2)}px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText(text, x, y + k * 0.5); g.textAlign = 'left'; g.textBaseline = 'alphabetic';
}

function home(g, x, y, r, k) {
  g.fillStyle = 'rgba(238,243,246,0.18)'; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
  g.strokeStyle = COL.home; g.lineWidth = 2 * k; g.stroke();
  g.fillStyle = COL.home; g.font = `700 ${Math.round(r * 1.1)}px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText('H', x, y + k); g.textAlign = 'left'; g.textBaseline = 'alphabetic';
}

// Skala: 10, 20, 50, 100 atau 200 m, yang panjangnya paling dekat 90 px tampil.
function scaleBar(g, s, k, H) {
  const want = (90 * k) / s, m = [10, 20, 50, 100, 200, 500].reduce((a, b) => (Math.abs(b - want) < Math.abs(a - want) ? b : a));
  const x = 10 * k, y = H - 12 * k, len = m * s;
  g.strokeStyle = COL.text; g.lineWidth = 2 * k;
  g.beginPath(); g.moveTo(x, y - 4 * k); g.lineTo(x, y); g.lineTo(x + len, y); g.lineTo(x + len, y - 4 * k); g.stroke();
  g.fillStyle = COL.text; g.font = `600 ${11 * k}px ${FONT}`; g.fillText(`${m} m`, x + len + 6 * k, y + k);
}
