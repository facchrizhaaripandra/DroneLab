// Minimap (concept A): north up, fixed size, one look tells where the drone is, where it points and
// where to go next. A static layer (map, buildings, field, home) is drawn once per world at full world size;
// each update shows a 296 px window of it centred on the drone, then draws what changes on top:
// spray coverage, flight trail, pickup/drop icons, rings, marks, the route to the next goal and the drone.
// The canvas is 296 px and is shown at 148 CSS px, so every size here is twice its on-screen size.
import { parcelsOf } from './parcelpick.js';

const VIEW = 296, C = VIEW / 2, S = 0.67 * 2; // px per metre
const HEAD = 36;                               // header strip: "next goal"
const FONT = 'Bahnschrift, "Segoe UI", system-ui, sans-serif';
const TAU = Math.PI * 2;
const COL = {
  bg: '#18303d', outside: '#0c171e', box: '#3d5666', boxEdge: '#56717f', tree: '#2f6b4a', obstacle: '#ff8a1f',
  field: '#2f6a35', rows: 'rgba(120,190,110,0.35)', no: '#ff5a4e', river: '#4f9fe0', riverEdge: '#9fd0ff',
  route: '#ffd44d', pickup: '#ffc247', drop: '#3ccf8e', home: '#eef3f6', text: '#dfe8ee', muted: '#9fb3c1', ink: '#05090c',
};
const TRAIL_N = 240, TRAIL_STEP = 1.5; // points kept, metres between points
const ZOOM_NEAR = 2.2, NEAR_M = 20;   // M3: closer view (about 100 m across) within NEAR_M of the field
const WET = [104, 72, 46];            // sprayed soil, the same dark brown as in 3D (paddy.js)

// Zoom the map should go to: ZOOM_NEAR over or near the M3 field, else 1. Pure (tests call it).
export function mapZoom(cfg, pos) {
  const f = cfg && cfg.mission && cfg.mission.field;
  if (!f) return 1;
  const dx = Math.max(f.min[0] - pos[0], 0, pos[0] - f.max[0]), dz = Math.max(f.min[1] - pos[2], 0, pos[2] - f.max[1]);
  return Math.hypot(dx, dz) <= NEAR_M ? ZOOM_NEAR : 1;
}

const fmtM = (d) => `${Math.round(d)} m`;

// Nearest point of rectangle r ({min:[x,z], max:[x,z]}) to (x, z); returns it in out, and the distance.
function nearestInRect(r, x, z, out) {
  out.x = Math.min(r.max[0], Math.max(r.min[0], x));
  out.z = Math.min(r.max[1], Math.max(r.min[1], z));
  return Math.hypot(out.x - x, out.z - z);
}

// What the pilot should fly to now, for the minimap header and route line. Pure (tests call it).
// Returns null (no header goal) or { label, x, z, kind, dist, area } where area is a rectangle to outline
// and dist the distance to fly (0 = already there: no route line).
export function mapTarget(run, cfg, rings, pos, out = {}) {
  if (!run || run.done) return null;
  const id = run.def.id, m = cfg.mission || {};
  const px = pos[0], pz = pos[2];
  const home = (label) => { out.label = label; out.x = 0; out.z = 0; out.kind = 'home'; out.area = null; out.dist = Math.hypot(px, pz); return out; };
  const spot = (label, s, kind) => { out.label = label; out.x = s.x; out.z = s.z; out.kind = kind; out.area = null; out.dist = Math.hypot(px - s.x, pz - s.z); return out; };
  const area = (label, r, kind) => { out.label = label; out.kind = kind; out.area = r; out.dist = nearestInRect(r, px, pz, out); return out; };
  if (id === 'm4_delivery') {
    const p = run.parcel !== undefined ? run.parcel : { pickup: m.pickup, drop: m.drop };
    if (run.delivered || !p) return home('Pulang ke H');
    const n = run.parcels ? run.parcels.length : 1, tag = n > 1 ? ` (paket ${run.parcelIndex + 1}/${n})` : '';
    return run.carrying ? spot(`Antar ke ${p.drop.name || 'zona hijau'}${tag}`, p.drop, 'drop') : spot(`Ambil di ${p.pickup.name || 'titik kuning'}${tag}`, p.pickup, 'pickup');
  }
  if (id === 'm3_agri') {
    const a = run.agri, cov = run.sum ? run.sum.coverage : 0;
    if (a && a.tank <= 0) return home('Isi tangki di H');
    if (cov >= 0.9) return home('Mendarat di H');
    return area(`Semprot lahan ${Math.round(cov * 100)}%`, m.field, 'field');
  }
  if (id === 'm1_sar') {
    if (run.found.size >= m.victims.length) return home('Mendarat di H');
    return area(`Cari korban ${run.found.size}/${m.victims.length}`, m.area, 'area');
  }
  if (id === 'patroli' || id === 'rintangan') {
    for (let i = 0; i < rings.length; i++) if (!rings[i].passed) return spot(id === 'patroli' ? `Checkpoint ${i + 1}` : 'Cincin tujuan', rings[i], 'ring');
    return home('Mendarat di H');
  }
  if (id === 'latihan_terbang') return run.phase === 2 ? home('Mendarat di H') : null;
  if (id === 'm5_inspeksi' && m.structure) {
    const st = m.structure;
    out.label = 'Inspeksi struktur'; out.x = st.x; out.z = st.z; out.kind = 'area'; out.area = null;
    out.dist = Math.max(0, Math.hypot(px - st.x, pz - st.z) - Math.max(st.w, st.d) / 2 - 10);
    return out;
  }
  return null;
}

function roundRect(g, x, y, w, h, r) {
  g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
}
function iconHome(g, x, y, r) {
  g.fillStyle = 'rgba(238,243,246,0.15)'; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
  g.strokeStyle = COL.home; g.lineWidth = 2; g.stroke();
  g.fillStyle = COL.home; g.font = `700 ${Math.round(r * 1.1)}px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText('H', x, y + 1); g.textAlign = 'left'; g.textBaseline = 'alphabetic';
}
function iconPickup(g, x, y, r) { // yellow disc with a parcel
  g.fillStyle = COL.pickup; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill(); g.lineWidth = 2; g.strokeStyle = COL.ink; g.stroke();
  const b = r * 0.55;
  g.fillStyle = '#7a4f1d'; g.fillRect(x - b, y - b * 0.8, b * 2, b * 1.6);
  g.fillStyle = '#e8c48a'; g.fillRect(x - b * 0.18, y - b * 0.8, b * 0.36, b * 1.6);
}
function iconDrop(g, x, y, r) { // green target
  g.fillStyle = COL.drop; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill(); g.lineWidth = 2; g.strokeStyle = COL.ink; g.stroke();
  g.strokeStyle = '#f2fff8'; g.beginPath(); g.arc(x, y, r * 0.55, 0, TAU); g.stroke();
  g.fillStyle = '#f2fff8'; g.beginPath(); g.arc(x, y, r * 0.18, 0, TAU); g.fill();
}

export function createMinimap(canvas) {
  const mm = canvas.getContext('2d');
  const stat = document.createElement('canvas'), sc = stat.getContext('2d');
  const cov = document.createElement('canvas'), cc = cov.getContext('2d'); // one pixel per M3 field cell
  let covImg = null;
  let O = C, half = C / S; // pixel of world (0, 0) on the static layer; world half-size in metres
  let cfg = null, mission = null;
  const trail = new Float32Array(TRAIL_N * 2);
  let trailLen = 0, trailHead = 0;
  const tgt = {};
  let zoom = 1, lastT = 0;

  const box = (b) => sc.fillRect(O + (b.x - b.w / 2) * S, O + (b.z - b.d / 2) * S, b.w * S, b.d * S);
  const boxEdged = (b) => {
    const x = O + (b.x - b.w / 2) * S, y = O + (b.z - b.d / 2) * S;
    sc.fillRect(x, y, b.w * S, b.d * S); sc.strokeRect(x + 0.5, y + 0.5, b.w * S - 1, b.d * S - 1);
  };
  const rectPx = (g, r, o, cx = 0, cz = 0) => [o + (r.min[0] - cx) * S, o + (r.min[1] - cz) * S, (r.max[0] - r.min[0]) * S, (r.max[1] - r.min[1]) * S];

  function setWorld(c) {
    cfg = c; mission = c.mission || null;
    trailLen = trailHead = 0;
    half = Math.max(C / S, (c.bounds || 100) + 30);
    O = Math.ceil(half * S);
    stat.width = stat.height = 2 * O;
    const N = stat.width;
    // outside the flyable area is darker (realistic maps: their own rectangle)
    const L = c.realScene && c.realScene.limits ? c.realScene.limits : { minX: -(c.bounds || 100), maxX: c.bounds || 100, minZ: -(c.bounds || 100), maxZ: c.bounds || 100 };
    sc.fillStyle = COL.outside; sc.fillRect(0, 0, N, N);
    sc.fillStyle = COL.bg; sc.fillRect(O + L.minX * S, O + L.minZ * S, (L.maxX - L.minX) * S, (L.maxZ - L.minZ) * S);
    sc.fillStyle = COL.tree;
    for (const t of c.trees || []) box(t);
    sc.fillStyle = COL.box; sc.strokeStyle = COL.boxEdge; sc.lineWidth = 1;
    for (const b of c.buildings) boxEdged(b);
    for (const b of c.solids || []) if (!b.hidden) boxEdged(b);
    for (const b of c.mapBoxes || []) boxEdged(b); // realistic scenes: footprints of tall colliders
    sc.fillStyle = COL.obstacle;
    for (const b of c.obstacles) box(b);
    covImg = null;
    if (mission && mission.field) drawField(mission);
    if (mission && mission.fires) { // M1: the search area, fire zones and the safe point (victims are NOT drawn)
      sc.strokeStyle = '#9fb3c1'; sc.setLineDash([6, 4]); sc.lineWidth = 1.5;
      sc.strokeRect(...rectPx(sc, mission.area, O));
      sc.setLineDash([]);
      sc.fillStyle = 'rgba(255,90,78,0.45)'; sc.strokeStyle = COL.no; sc.lineWidth = 1.5;
      for (const f of mission.fires) { sc.beginPath(); sc.arc(O + f.x * S, O + f.z * S, f.r * S, 0, TAU); sc.fill(); sc.stroke(); }
      sc.fillStyle = '#2ea66b'; sc.beginPath(); sc.arc(O + mission.safe.x * S, O + mission.safe.z * S, 6, 0, TAU); sc.fill();
    }
    if (mission && mission.landmarks) { // M2: subjects of the shot list
      sc.fillStyle = '#9a72f0'; sc.strokeStyle = COL.ink; sc.lineWidth = 1.5;
      for (const l of mission.landmarks) { sc.beginPath(); sc.arc(O + l.x * S, O + l.z * S, 6, 0, TAU); sc.fill(); sc.stroke(); }
    }
    if (mission && mission.structure) { // M5: the structure (defects are not drawn)
      const st = mission.structure;
      sc.fillStyle = '#7a4fd0'; sc.strokeStyle = '#b39af0'; sc.lineWidth = 1.5;
      boxEdged(st);
    }
    if (mission && mission.noFly) {
      sc.fillStyle = 'rgba(214,69,69,0.45)';
      for (const z of mission.noFly) sc.fillRect(...rectPx(sc, z, O));
    }
  }

  // M3: field with crop rows, no-spray areas hatched red (house) or blue (river).
  function drawField(m) {
    const f = m.field, [fx, fy, fw, fh] = rectPx(sc, f, O);
    sc.fillStyle = COL.field; sc.fillRect(fx, fy, fw, fh);
    sc.strokeStyle = COL.rows; sc.lineWidth = 1;
    for (let y = fy + 2; y < fy + fh; y += 1.5 * S) { sc.beginPath(); sc.moveTo(fx, y); sc.lineTo(fx + fw, y); sc.stroke(); }
    for (const r of m.noSpray) {
      const [x, y, w, h] = rectPx(sc, r, O), river = r.kind === 'river';
      sc.fillStyle = river ? COL.river : 'rgba(255,90,78,0.25)'; sc.fillRect(x, y, w, h);
      if (!river) {
        sc.save(); sc.beginPath(); sc.rect(x, y, w, h); sc.clip();
        sc.strokeStyle = COL.no; sc.lineWidth = 2;
        for (let k = -h; k < w; k += 7) { sc.beginPath(); sc.moveTo(x + k, y); sc.lineTo(x + k + h, y + h); sc.stroke(); }
        sc.restore();
      }
      sc.strokeStyle = river ? COL.riverEdge : COL.no; sc.lineWidth = 2; sc.strokeRect(x, y, w, h);
    }
    const nx = Math.round((f.max[0] - f.min[0]) / f.cell), nz = Math.round((f.max[1] - f.min[1]) / f.cell);
    cov.width = nx; cov.height = nz;
    covImg = cc.createImageData(nx, nz);
  }

  // Sprayed cells, dark brown like the wet soil in 3D: faint after a first pass, full once the dose is in range.
  function updateCoverage(agri) {
    const d = covImg.data, area = agri.m.field.cell * agri.m.field.cell, lo = agri.m.dose.lo * area;
    for (let i = 0; i < agri.nx; i++) for (let j = 0; j < agri.nz; j++) {
      const k = i * agri.nz + j, p = (j * agri.nx + i) * 4, v = agri.kind[k] ? 0 : agri.dose[k];
      d[p] = WET[0]; d[p + 1] = WET[1]; d[p + 2] = WET[2];
      d[p + 3] = v <= 0 ? 0 : Math.round(235 * Math.min(1, 0.45 + 0.55 * v / lo)); // same ramp as the 3D mask
    }
    cc.putImageData(covImg, 0, 0);
  }

  function pushTrail(x, z) {
    if (trailLen) {
      const last = ((trailHead - 1 + TRAIL_N) % TRAIL_N) * 2;
      if (Math.hypot(x - trail[last], z - trail[last + 1]) < TRAIL_STEP) return;
    }
    trail[trailHead * 2] = x; trail[trailHead * 2 + 1] = z;
    trailHead = (trailHead + 1) % TRAIL_N;
    if (trailLen < TRAIL_N) trailLen++;
  }

  // Where the segment from the centre (ax, ay) to (bx, by) leaves the map area, inset by pad; null if it stays inside.
  function edgePoint(ax, ay, bx, by, pad) {
    const x0 = pad, x1 = VIEW - pad, y0 = HEAD + pad, y1 = VIEW - pad;
    if (bx >= x0 && bx <= x1 && by >= y0 && by <= y1) return null;
    const dx = bx - ax, dy = by - ay;
    let k = 1;
    if (dx > 0) k = Math.min(k, (x1 - ax) / dx); else if (dx < 0) k = Math.min(k, (x0 - ax) / dx);
    if (dy > 0) k = Math.min(k, (y1 - ay) / dy); else if (dy < 0) k = Math.min(k, (y0 - ay) / dy);
    return [ax + dx * k, ay + dy * k, Math.atan2(dx, -dy)];
  }

  // s: { tel, run, rings, marks }
  function update(s) {
    const t = s.tel, run = s.run, g = mm;
    if (t.mode !== 'landed' || trailLen) pushTrail(t.pos[0], t.pos[2]);
    // M3: zoom in smoothly near the field (about 0.4 s), back out when flying away
    const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const dt = lastT ? Math.min(0.2, (now - lastT) / 1000) : 1;
    lastT = now;
    zoom += (mapZoom(cfg, t.pos) - zoom) * Math.min(1, dt * 6);
    const Z = S * zoom; // px per metre on the panel now
    // window centre follows the drone, clamped so the window stays on the map
    const lim = half - C / Z;
    const cx = Math.min(lim, Math.max(-lim, t.pos[0])), cz = Math.min(lim, Math.max(-lim, t.pos[2]));
    const toX = (x) => C + (x - cx) * Z, toZ = (z) => C + (z - cz) * Z;
    g.fillStyle = COL.outside; g.fillRect(0, 0, VIEW, VIEW);
    g.drawImage(stat, O + cx * S - C / zoom, O + cz * S - C / zoom, VIEW / zoom, VIEW / zoom, 0, 0, VIEW, VIEW);

    if (covImg && run && run.agri) {
      updateCoverage(run.agri);
      const f = mission.field;
      g.drawImage(cov, toX(f.min[0]), toZ(f.min[1]), (f.max[0] - f.min[0]) * Z, (f.max[1] - f.min[1]) * Z); // smoothed: soft edges as in 3D
    }
    if (mission && mission.field) { // M3 target: dashed yellow outline, bamboo stakes at the corners
      const f = mission.field, x0 = toX(f.min[0]), y0 = toZ(f.min[1]), x1 = toX(f.max[0]), y1 = toZ(f.max[1]);
      g.strokeStyle = COL.ink; g.lineWidth = 5; g.strokeRect(x0, y0, x1 - x0, y1 - y0);
      g.strokeStyle = COL.route; g.lineWidth = 3; g.setLineDash([8, 5]); g.strokeRect(x0, y0, x1 - x0, y1 - y0); g.setLineDash([]);
      g.fillStyle = '#d9c27a'; g.strokeStyle = COL.ink; g.lineWidth = 1.5;
      for (const [x, y] of [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) { g.beginPath(); g.arc(x, y, 3.5, 0, TAU); g.fill(); g.stroke(); }
    }
    if (trailLen > 1) { // flight trail, dashed
      g.strokeStyle = 'rgba(255,255,255,0.5)'; g.lineWidth = 2; g.setLineDash([3, 5]);
      g.beginPath();
      for (let n = 0; n < trailLen; n++) {
        const i = ((trailHead - trailLen + n + TRAIL_N) % TRAIL_N) * 2;
        if (n) g.lineTo(toX(trail[i]), toZ(trail[i + 1])); else g.moveTo(toX(trail[i]), toZ(trail[i + 1]));
      }
      g.lineTo(toX(t.pos[0]), toZ(t.pos[2]));
      g.stroke(); g.setLineDash([]);
    }
    for (let i = 0; i < s.rings.length; i++) {
      const r = s.rings[i];
      g.fillStyle = r.passed ? COL.drop : COL.pickup; g.strokeStyle = COL.ink; g.lineWidth = 1.5;
      g.beginPath(); g.arc(toX(r.x), toZ(r.z), 6, 0, TAU); g.fill(); g.stroke();
    }
    if (s.marks) { // marks the pilot placed (found victims, marked defects)
      g.fillStyle = '#ff5a4e'; g.strokeStyle = COL.ink; g.lineWidth = 1.5;
      for (let i = 0; i < s.marks.length; i++) { g.beginPath(); g.arc(toX(s.marks[i].x), toZ(s.marks[i].z), 5, 0, TAU); g.fill(); g.stroke(); }
    }
    iconHome(g, toX(0), toZ(0), 11);
    if (mission && mission.pickup && mission.drop) { // the current parcel bold, the delivered ones faint, later ones hidden
      const list = parcelsOf(mission), at = run ? (run.parcelIndex ?? (run.delivered ? list.length : 0)) : 0;
      list.forEach((p, i) => {
        if (i > at) return;
        const done = i < at, carried = done || (run && run.carrying);
        g.globalAlpha = carried ? 0.4 : 1; iconPickup(g, toX(p.pickup.x), toZ(p.pickup.z), carried ? 8 : 11);
        g.globalAlpha = done ? 0.4 : 1; iconDrop(g, toX(p.drop.x), toZ(p.drop.z), done ? 8 : 11);
        g.globalAlpha = 1;
      });
    }

    // drone position on the panel: centred, off-centre near the world edge, always kept inside
    const dx = Math.min(VIEW - 12, Math.max(12, toX(t.pos[0]))), dy = Math.min(VIEW - 12, Math.max(HEAD + 12, toZ(t.pos[2])));
    const goal = cfg ? mapTarget(run, cfg, s.rings, t.pos, tgt) : null;
    if (goal) {
      if (goal.area && goal.kind !== 'field') { // outline the area to reach (the M3 field has its own outline)
        g.strokeStyle = COL.route; g.lineWidth = 3;
        g.strokeRect(toX(goal.area.min[0]), toZ(goal.area.min[1]), (goal.area.max[0] - goal.area.min[0]) * Z, (goal.area.max[1] - goal.area.min[1]) * Z);
      }
      if (goal.dist > 4) { // route: dashed line to the goal, stopped at the panel edge, with the distance
        const gx = toX(goal.x), gy = toZ(goal.z), e = edgePoint(dx, dy, gx, gy, 14);
        const ex = e ? e[0] : gx, ey = e ? e[1] : gy;
        g.strokeStyle = COL.route; g.lineWidth = 3; g.setLineDash([9, 6]);
        g.beginPath(); g.moveTo(dx, dy); g.lineTo(ex, ey); g.stroke(); g.setLineDash([]);
        if (e) { // off the panel: arrow head at the edge, pointing at it
          g.save(); g.translate(e[0], e[1]); g.rotate(e[2]);
          g.fillStyle = COL.route; g.strokeStyle = COL.ink; g.lineWidth = 2;
          g.beginPath(); g.moveTo(0, -11); g.lineTo(9, 5); g.lineTo(-9, 5); g.closePath(); g.fill(); g.stroke();
          g.restore();
        }
      }
    }

    // the drone: white arrow, soft wedge for where the camera looks
    const rot = (t.yaw * Math.PI) / 180;
    g.save(); g.translate(dx, dy); g.rotate(rot);
    const grd = g.createRadialGradient(0, 0, 4, 0, 0, 62);
    grd.addColorStop(0, 'rgba(255,255,255,0.35)'); grd.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = grd; g.beginPath(); g.moveTo(0, 0); g.arc(0, 0, 62, -Math.PI / 2 - 0.6, -Math.PI / 2 + 0.6); g.closePath(); g.fill();
    g.beginPath(); g.moveTo(0, -13); g.lineTo(9, 10); g.lineTo(0, 5); g.lineTo(-9, 10); g.closePath();
    g.fillStyle = '#ffffff'; g.fill(); g.lineWidth = 2; g.strokeStyle = COL.ink; g.stroke();
    g.restore();

    // north badge and 50 m scale bar
    g.save(); g.translate(VIEW - 22, HEAD + 22);
    g.fillStyle = 'rgba(5,9,12,0.7)'; g.beginPath(); g.arc(0, 0, 14, 0, TAU); g.fill();
    g.fillStyle = COL.no; g.beginPath(); g.moveTo(0, -11); g.lineTo(4, -3); g.lineTo(-4, -3); g.closePath(); g.fill();
    g.fillStyle = COL.home; g.font = `700 12px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('U', 0, 4);
    g.restore();
    const bar = zoom > 1.6 ? 20 : 50; // m: the bar stays a sensible length when zoomed in
    const sx = 14, sy = VIEW - 14, sw = bar * Z;
    g.strokeStyle = COL.text; g.lineWidth = 2; g.beginPath(); g.moveTo(sx, sy - 5); g.lineTo(sx, sy); g.lineTo(sx + sw, sy); g.lineTo(sx + sw, sy - 5); g.stroke();
    g.fillStyle = COL.text; g.font = `600 14px ${FONT}`; g.textAlign = 'left'; g.textBaseline = 'alphabetic'; g.fillText(`${bar} m`, sx + sw + 6, sy + 1);

    // header: the next goal in words (or just the panel name)
    g.fillStyle = 'rgba(5,9,12,0.72)'; g.fillRect(0, 0, VIEW, HEAD);
    if (goal) {
      g.fillStyle = COL.muted; g.font = `600 13px ${FONT}`; g.fillText('TUJUAN', 10, 23);
      const w0 = g.measureText('TUJUAN').width + 18;
      g.fillStyle = '#ffffff'; g.font = `700 17px ${FONT}`;
      const lab = goal.label, dist = goal.dist > 4 ? fmtM(goal.dist) : '';
      g.fillText(lab, w0, 24);
      if (dist) { g.fillStyle = COL.route; g.textAlign = 'right'; g.fillText(dist, VIEW - 10, 24); g.textAlign = 'left'; }
    } else {
      g.fillStyle = COL.muted; g.font = `600 16px ${FONT}`; g.fillText('Peta mini', 10, 24);
    }
  }

  return {
    setWorld,
    addMapBox(b) { sc.fillStyle = COL.obstacle; box(b); },
    update,
  };
}
