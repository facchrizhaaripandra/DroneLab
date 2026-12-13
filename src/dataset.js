// Dataset export for the YOLO training (Orang 2): pure parts, testable in Node.
// - labelFrame: ground-truth boxes for one camera pose, from the world config (same truth as the `visible` list);
// - planDataset: which worlds and camera poses to render, with domain randomization and a split by world seed
//   (v1/v2: drawn 70/20/10 per world; v3: dealt per world variant, see STRATA);
// - makeZip: a ZIP writer (stored, no compression) so the browser can save the whole dataset as one file.
// The images are rendered by exporter.js (needs Three.js and a browser).
import { worldObjects } from './vision.js';
import { parcelsOf } from './parcelpick.js';
import { worldColliders } from './colliders.js';

export const CLASSES = ['person', 'fire', 'smoke', 'landmark', 'dropzone', 'defect', 'building', 'obstacle', 'target'];
export const SIZE = { w: 640, h: 360 }; // SHARED section 4: JPEG, 640 px wide, 16:9
const DEG = Math.PI / 180;
const VFOV = 70, ASPECT = 16 / 9, TAN = Math.tan((VFOV / 2) * DEG);

// All labeled objects of a world as axis-aligned boxes { label, x, y, z, hx, hy, hz } (half extents in m).
export function datasetObjects(config) {
  const out = [];
  for (const o of worldObjects(config)) {
    const m = config.mission || {};
    let half = [o.hx, o.hy, o.hx];
    if (o.label === 'person') half = [0.4, 0.9, 0.4];
    else if (o.label === 'fire') half = [o.hx / 0.6, 2, o.hx / 0.6];
    else if (o.label === 'smoke') half = [o.hx, o.hy, o.hx];
    else if (o.label === 'landmark') { const l = m.landmarks.find((x) => x.id === o.id); half = [o.hx, o.hy, l.kind === 'peak' || l.kind === 'lake' ? o.hx : l.d ? l.d / 2 : o.hx * 0.3]; }
    else if (o.label === 'defect') half = [o.hx, o.hy, 0.05].map((v, i) => (i < 2 ? v : Math.max(v, 0.05)));
    // K4: the YOLO class stays `defect`; the kind (retak, karat) is kept as a subclass in the manifest
    const d = o.label === 'defect' ? (m.defects || []).find((x) => x.id === o.id) || {} : null;
    const extra = d ? { ...(d.kind ? { sub: d.kind } : {}), ...(Number.isFinite(d.nx) ? { normal: [d.nx, 0, d.nz] } : {}) } : {};
    if (extra.normal && extra.normal[0] !== 0) half = [half[2], half[1], half[0]]; // E/W wall: thin along x, wide along z
    out.push({ ...o, half, ...extra });
  }
  for (const b of config.buildings) out.push({ label: 'building', x: b.x, y: b.h / 2, z: b.z, half: [b.w / 2, b.h / 2, b.d / 2], range: 150 });
  for (const b of [...config.obstacles, ...(config.trees || [])]) out.push({ label: 'obstacle', x: b.x, y: b.h / 2, z: b.z, half: [b.w / 2, b.h / 2, b.d / 2], range: 80 });
  for (const g of config.rings) out.push({ label: 'target', x: g.x, y: g.y, z: g.z, half: [2.6, 2.6, 0.3], range: 100 });
  const mm = config.mission;
  for (const { drop: d } of parcelsOf(mm)) out.push({ label: 'dropzone', x: d.x, y: (d.y || 0) + 0.1, z: d.z, half: [d.r, 0.1, d.r], range: 100 });
  return out;
}

// ---- visibility (v2): what the camera really sees ----
// A label is only given when the object can be seen: a line of sight from the camera to enough sample points of the
// object must miss every collider of the world (buildings, including the generic GEDUNG_xx of the random variants,
// obstacles, trees, bridge, solid blocks), and a defect must face the camera (the far side of a wall is hidden).
// Colliders inside the object's own box (its own walls) do not hide it. Thermal does not see through walls.
const SIGHT_SLACK = 0.3;   // m cut off the end of a sight line, so the surface an object sits on does not hide it
const SIGHT_SHARE = 1 / 3; // share of the sample points that must be in sight

export function occluders(config) {
  return worldColliders(config);
}

// Segment p -> q against an axis-aligned box (slab test), for t in [0, tMax].
function segmentHitsBox(p, d, tMax, c) {
  let t0 = 0, t1 = tMax;
  for (let i = 0; i < 3; i++) {
    if (Math.abs(d[i]) < 1e-9) { if (p[i] < c.min[i] || p[i] > c.max[i]) return false; continue; }
    let a = (c.min[i] - p[i]) / d[i], b = (c.max[i] - p[i]) / d[i];
    if (a > b) [a, b] = [b, a];
    t0 = Math.max(t0, a); t1 = Math.min(t1, b);
    if (t0 > t1) return false;
  }
  return true;
}

// Sample points of an object: its center and the 8 corners pulled 20% toward the center.
// A flat object with a normal (defect) uses its face: center and 4 corners, lifted a little off the wall.
function samplePoints(o) {
  const [hx, hy, hz] = o.half;
  if (o.normal) {
    const [nx, , nz] = o.normal, lift = 0.05;
    const ax = nz !== 0 ? [1, 0, 0] : [0, 0, 1]; // along the wall
    const w = (nz !== 0 ? hx : hz || hx) * 0.8, h = hy * 0.8;
    const c = [o.x + nx * lift, o.y, o.z + nz * lift];
    return [[0, 0], [-1, -1], [-1, 1], [1, -1], [1, 1]].map(([u, v]) => [c[0] + ax[0] * u * w, c[1] + v * h, c[2] + ax[2] * u * w]);
  }
  const pts = [[o.x, o.y, o.z]];
  for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) pts.push([o.x + sx * hx * 0.8, o.y + sy * hy * 0.8, o.z + sz * hz * 0.8]);
  return pts;
}

// true when the object can be seen from pos. cols = occluders(config).
export function inSight(cols, pos, o) {
  if (o.normal) { // back side of a wall: hidden
    const [nx, , nz] = o.normal;
    if ((pos[0] - o.x) * nx + (pos[2] - o.z) * nz <= 0) return false;
  }
  const lo = [o.x - o.half[0] - 0.5, o.y - o.half[1] - 0.5, o.z - o.half[2] - 0.5];
  const hi = [o.x + o.half[0] + 0.5, o.y + o.half[1] + 0.5, o.z + o.half[2] + 0.5];
  const own = (c) => c.min.every((v, i) => v >= lo[i]) && c.max.every((v, i) => v <= hi[i]);
  const list = cols.filter((c) => !own(c));
  const pts = samplePoints(o);
  let seen = 0;
  for (const q of pts) {
    const d = [q[0] - pos[0], q[1] - pos[1], q[2] - pos[2]], len = Math.hypot(d[0], d[1], d[2]);
    if (len <= SIGHT_SLACK) { seen++; continue; }
    const tMax = 1 - SIGHT_SLACK / len;
    let hit = false;
    for (const c of list) {
      if (c.min[0] <= q[0] && q[0] <= c.max[0] && c.min[1] <= q[1] && q[1] <= c.max[1] && c.min[2] <= q[2] && q[2] <= c.max[2]) continue; // the point is in it (an object inside a wall box)
      if (segmentHitsBox(pos, d, tMax, c)) { hit = true; break; }
    }
    if (!hit) seen++;
  }
  return seen / pts.length >= SIGHT_SHARE - 1e-9;
}

// Tight 2D box of an axis-aligned 3D box seen from a pose: samples points along the 12 edges, keeps those in front of the camera.
function projectBox(pose, o) {
  const yaw = pose.yaw * DEG, pit = pose.pitch * DEG;
  const sy = Math.sin(yaw), cy = Math.cos(yaw), sp = Math.sin(pit), cp = Math.cos(pit);
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9, n = 0, minDepth = 1e9;
  const pts = [];
  for (const sx of [-1, 1]) for (const sy2 of [-1, 1]) for (const sz of [-1, 1]) pts.push([sx, sy2, sz]);
  const edge = (a, b) => {
    for (let t = 0; t <= 8; t++) {
      const k = t / 8;
      const px = o.x + (a[0] + (b[0] - a[0]) * k) * o.half[0], py = o.y + (a[1] + (b[1] - a[1]) * k) * o.half[1], pz = o.z + (a[2] + (b[2] - a[2]) * k) * o.half[2];
      const dx = px - pose.pos[0], dy = py - pose.pos[1], dz = pz - pose.pos[2];
      const z = dx * sy * cp + dy * sp - dz * cy * cp;
      if (z < 0.5) continue;
      const x = dx * cy + dz * sy, y = -dx * sy * sp + dy * cp + dz * cy * sp;
      const u = 0.5 + x / (z * TAN * ASPECT) / 2, v = 0.5 - y / (z * TAN) / 2;
      x0 = Math.min(x0, u); x1 = Math.max(x1, u); y0 = Math.min(y0, v); y1 = Math.max(y1, v); n++;
      minDepth = Math.min(minDepth, z);
    }
  };
  for (let i = 0; i < 8; i++) for (let j = i + 1; j < 8; j++) {
    const d = (pts[i][0] !== pts[j][0]) + (pts[i][1] !== pts[j][1]) + (pts[i][2] !== pts[j][2]);
    if (d === 1) edge(pts[i], pts[j]);
  }
  if (!n) return null;
  return { x0, y0, x1, y1, depth: minDepth };
}

// Ground-truth labels for one camera pose: [{ cls, id, box: [cx, cy, w, h] }] normalized (YOLO order).
// Boxes are clipped to the frame; an object needs at least 50% of its box inside and a minimum size.
// `blocked(o)` hides objects: smoke (not in thermal) and, since v2, walls and back faces (inSight).
export function labelFrame(pose, objs, { minSize = 0.012, blocked = null } = {}) {
  const out = [];
  for (const o of objs) {
    const b = projectBox(pose, o);
    if (!b) continue;
    const full = (b.x1 - b.x0) * (b.y1 - b.y0);
    const cx0 = Math.max(0, b.x0), cx1 = Math.min(1, b.x1), cy0 = Math.max(0, b.y0), cy1 = Math.min(1, b.y1);
    if (cx1 <= cx0 || cy1 <= cy0 || full <= 0 || ((cx1 - cx0) * (cy1 - cy0)) / full < 0.5) continue;
    const w = cx1 - cx0, h = cy1 - cy0;
    if (w < minSize || h < minSize || Math.hypot(o.x - pose.pos[0], o.y - pose.pos[1], o.z - pose.pos[2]) > (o.range || 60)) continue;
    if (blocked && blocked(o)) continue;
    const label = { cls: o.label, id: o.id, box: [round((cx0 + cx1) / 2), round((cy0 + cy1) / 2), round(w), round(h)] };
    if (o.sub) label.sub = o.sub;
    out.push(label);
  }
  return out;
}
const round = (v) => Math.round(v * 1e5) / 1e5;
export const yoloLines = (labels) => labels.map((l) => `${CLASSES.indexOf(l.cls)} ${l.box.join(' ')}`).join('\n');

// ---- plan ----
function rng(seed) { // same PRNG family as worldconfig.js
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
// The test split uses world seeds that never appear in training (SPEC Orang 2: different seeds for the test set).
export const SEED_BASE = { train: 1000, val: 2000, test: 3000 };
const WORLD_VARIANTS = [
  ['m1_sar', 'gedung'], ['m1_sar', 'hutan'], ['m2_foto', 'hotel'], ['m2_foto', 'gunung'], ['m5_inspeksi', 'gedung'],
  ['m5_inspeksi', 'jembatan'], ['m4_delivery', undefined], ['patroli', undefined],
];
export { WORLD_VARIANTS };

// count images, spread over world variants. Each world is rendered with `perWorld` camera poses.
// Returns [{ split, mission, variant, seed, shots: [{ k, dist, alt, pitchJitter, yawJitter, sunAz, sunEl, thermal, shadows, want?, face? }] }].
// v3 options (off for v1 and v2, so their plans and hashes stay the same):
//  - stratify: splits are dealt per world variant instead of drawn per world, so every variant has worlds in val and test;
//  - focus: in worlds that have them, some shots aim at the rare classes (FOCUS): `want` names the class, a defect shot
//    looks at the face that carries the defect from close by (`face`), a fire shot is thermal (smoke hides fire otherwise).
export const FOCUS = { m5_inspeksi: { cls: 'defect', shots: 4 }, m1_sar: { cls: 'fire', shots: 3 } };
export const STRATA = { val: 0.2, test: 0.12, min: 2 }; // share of a variant's worlds, and at least `min` worlds each
function stratifiedSplits(nWorlds, nVariants, r) {
  const out = new Array(nWorlds);
  for (let v = 0; v < nVariants; v++) {
    const idx = [];
    for (let i = v; i < nWorlds; i += nVariants) idx.push(i);
    const nTest = Math.max(STRATA.min, Math.round(idx.length * STRATA.test));
    const nVal = Math.max(STRATA.min, Math.round(idx.length * STRATA.val));
    const deal = idx.map((_, j) => (j < nTest ? 'test' : j < nTest + nVal ? 'val' : 'train'));
    for (let j = deal.length - 1; j > 0; j--) { const t = Math.floor(r() * (j + 1)); [deal[j], deal[t]] = [deal[t], deal[j]]; }
    idx.forEach((i, j) => { out[i] = deal[j]; });
  }
  return out;
}

export function planDataset({ count = 200, perWorld = 8, seed = 7, variants = WORLD_VARIANTS, unique = true, stratify = false, focus = false } = {}) {
  const r = rng(seed), worlds = [];
  const nWorlds = Math.ceil(count / perWorld);
  const dealt = stratify ? stratifiedSplits(nWorlds, variants.length, rng(seed ^ 0x5ca1ab1e)) : null;
  for (let i = 0; i < nWorlds; i++) {
    const u = r(), split = dealt ? dealt[i] : u < 0.7 ? 'train' : u < 0.9 ? 'val' : 'test';
    const [mission, variant] = variants[i % variants.length];
    const aim = focus ? FOCUS[mission] : null;
    const shots = [];
    for (let k = 0; k < perWorld && worlds.reduce((s, w) => s + w.shots.length, 0) + shots.length < count; k++) {
      const shot = {
        k: Math.floor(r() * 1e6), dist: 6 + r() * 40, alt: 2 + r() * 34, pitchJitter: (r() - 0.5) * 16, yawJitter: (r() - 0.5) * 40,
        sunAz: Math.round(r() * 360), sunEl: Math.round(20 + r() * 50), thermal: r() < 0.1, shadows: r() < 0.7,
      };
      if (aim && k < aim.shots) {
        shot.want = aim.cls;
        if (aim.cls === 'defect') { shot.face = true; shot.dist = 3 + (shot.dist - 6) / 4; shot.yawJitter /= 4; shot.pitchJitter /= 2; } // 3..13 m, facing the wall
        if (aim.cls === 'fire') shot.thermal = true;
      }
      shots.push(shot);
    }
    let wseed = SEED_BASE[split] + Math.floor(r() * 500);
    if (unique) { // v2: one world at most once (v1 drew m5_inspeksi gedung 3314 twice, files overwrote each other)
      const used = (sd) => worlds.some((w) => w.mission === mission && w.variant === variant && w.seed === sd);
      for (let k = 0; used(wseed) && k < 500; k++) wseed = SEED_BASE[split] + ((wseed - SEED_BASE[split] + 1) % 500);
    }
    worlds.push({ split, mission, variant, seed: wseed, shots });
  }
  return worlds;
}

// Which class a shot aims at, among the classes of its world: the wanted one (v3 focus) when the world has it,
// otherwise one picked by the shot's random number.
export const shotClass = (shot, classes) => (shot.want && classes.includes(shot.want) ? shot.want : classes[shot.k % classes.length]);

// The frozen dataset handed to role C: fixed plan, so the same code gives the same images.
// v1 (A11, plan 8a0ad7ef): smoke was the only thing that hid an object, drop markers were not drawn, one world twice.
// v2: labels only for what the camera sees (walls, back faces), drop markers drawn, every world once.
// v3: splits dealt per world variant (every mission has worlds in val and test) and shots aimed at the rare classes
//     (defects from the front, fire in thermal), because v2 had no defect at all in its test split.
export const FROZEN = { version: 'v3', count: 1200, perWorld: 8, seed: 7, thermal: true, stratify: true, focus: true };
export const DEFECT_KINDS = ['retak', 'karat'];

// One building = one world: mission, variant and world seed build the structure, its defects and the
// city around it. A group never spans two splits (the seed ranges of SEED_BASE do not overlap).
export const worldGroup = (w) => `${w.mission}_${w.variant || 'kota'}_${w.seed}`;
export function splitOfGroups(plan) {
  const out = {};
  for (const w of plan) {
    const g = worldGroup(w);
    if (out[g] && out[g] !== w.split) throw new Error(`gedung ${g} ada di ${out[g]} dan ${w.split}`);
    out[g] = w.split;
  }
  return out;
}
// Fingerprint of a plan: two exports with the same hash rendered the same worlds and camera poses.
export const planHash = (plan) => crc32(new TextEncoder().encode(JSON.stringify(plan))).toString(16).padStart(8, '0');

// README.txt of the ZIP: classes, subclasses, seeds and the split rule, for the people training on it.
export function datasetReadme({ version = null, seed, count, hash, groups }) {
  const splits = { train: 0, val: 0, test: 0 };
  for (const s of Object.values(groups)) splits[s]++;
  return [
    `DroneLab3D dataset${version ? ` ${version} (beku)` : ''}`,
    '',
    'images/<split>/*.jpg 640x360, labels/<split>/*.txt format YOLO: kelas cx cy w h (0..1).',
    '',
    'Kelas (indeks YOLO):',
    ...CLASSES.map((c, i) => `  ${i} ${c}`),
    `Subkelas cacat (manifest.json, field "sub" pada label defect): ${DEFECT_KINDS.join(', ')}. Kelas YOLO tetap "defect".`,
    '',
    `Seed rencana: ${seed}. Jumlah gambar diminta: ${count}. Sidik rencana: ${hash}.`,
    'Pembagian per gedung: satu gedung = satu dunia (misi, varian, seed dunia). Satu gedung hanya ada di satu split.',
    `Gedung per split: latih ${splits.train}, validasi ${splits.val}, uji ${splits.test}.`,
    `Seed dunia: latih ${SEED_BASE.train}-${SEED_BASE.train + 499}, validasi ${SEED_BASE.val}-${SEED_BASE.val + 499}, uji ${SEED_BASE.test}-${SEED_BASE.test + 499}.`,
    'Kotak berasal dari proyeksi kotak 3D objek dunia (tidak rapat per piksel). Objek tertutup asap tidak diberi label di mode normal.',
    'Sejak v2: objek di balik gedung, rintangan, pohon, atau jembatan, dan cacat di sisi gedung yang membelakangi kamera, tidak diberi label (juga di mode panas). Kotak dropzone = cincin penanda tujuan yang digambar di tanah.',
    'Sejak v3: split dibagi per varian dunia (tiap misi punya minimal 2 gedung di validasi dan di uji), separuh foto M5 diarahkan ke cacat dari depan fasadnya (3-13 m), dan 3 foto per dunia M1 diarahkan ke api dalam mode panas (asap menutupi api di mode normal).',
    '',
  ].join('\n');
}

// Pose that looks at object o from a random side. shot comes from planDataset. Pure and deterministic.
export function poseFor(o, shot) {
  // v3 defect shot: from in front of the face that carries the defect (bearing = its normal, +-40 degrees)
  const bearing = shot.face && o.normal ? Math.atan2(o.normal[0], -o.normal[2]) + ((shot.k % 81) - 40) * DEG : (shot.k % 360) * DEG;
  const dist = shot.dist + Math.max(...o.half) * 1.5;
  const pos = [o.x + Math.sin(bearing) * dist, Math.max(1.5, shot.alt), o.z - Math.cos(bearing) * dist];
  const dx = o.x - pos[0], dz = o.z - pos[2], dy = o.y - pos[1];
  const yaw = ((Math.atan2(dx, -dz) / DEG) + 360 + shot.yawJitter) % 360;
  const pitch = Math.max(-85, Math.min(25, Math.atan2(dy, Math.hypot(dx, dz)) / DEG + shot.pitchJitter));
  pos[0] = Math.max(-98, Math.min(98, pos[0])); pos[2] = Math.max(-98, Math.min(98, pos[2]));
  return { pos, yaw, pitch };
}

// ---- ZIP (stored) ----
const CRC_TABLE = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
export function crc32(bytes) { let c = 0xffffffff; for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }

// files: [{ name, data: Uint8Array | string }] -> Uint8Array of a valid ZIP archive (no compression).
export function makeZip(files) {
  const enc = new TextEncoder(), chunks = [], central = [];
  let offset = 0;
  const u16 = (v) => [v & 255, (v >> 8) & 255], u32 = (v) => [v & 255, (v >> 8) & 255, (v >> 16) & 255, (v >>> 24) & 255];
  for (const f of files) {
    const name = enc.encode(f.name), data = typeof f.data === 'string' ? enc.encode(f.data) : f.data, crc = crc32(data);
    const local = Uint8Array.from([0x50, 0x4b, 3, 4, 20, 0, 0, 8, 0, 0, 0, 0, 0x21, 0, ...u32(crc), ...u32(data.length), ...u32(data.length), ...u16(name.length), 0, 0]);
    chunks.push(local, name, data);
    central.push(Uint8Array.from([0x50, 0x4b, 1, 2, 20, 0, 20, 0, 0, 8, 0, 0, 0, 0, 0x21, 0, ...u32(crc), ...u32(data.length), ...u32(data.length), ...u16(name.length), 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, ...u32(offset)]), name);
    offset += local.length + name.length + data.length;
  }
  const cdSize = central.reduce((s, c) => s + c.length, 0);
  const end = Uint8Array.from([0x50, 0x4b, 5, 6, 0, 0, 0, 0, ...u16(files.length), ...u16(files.length), ...u32(cdSize), ...u32(offset), 0, 0]);
  const all = [...chunks, ...central, end], out = new Uint8Array(all.reduce((s, c) => s + c.length, 0));
  let p = 0;
  for (const c of all) { out.set(c, p); p += c.length; }
  return out;
}
