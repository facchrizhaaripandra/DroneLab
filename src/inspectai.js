// Contract v0.3: what the simulator does with role C's detections (YOLO + retak/karat) and what it sends
// planner B for a replan (params.progress, M4 and M5). Pure functions, no DOM: tested in tests/inspectai.test.js.
//
// The planner never gets ground truth: panels are public (they are in the world B receives), the defects are not.
// So the M5 progress holds only what the AI saw (positions estimated from its boxes) and what the player did
// (photos, marks); the defect ids in the `visible` lists of the log are never read here except by aiKinds(),
// which is for the end screen, where the found defects are shown anyway.
import { CAM } from './camera-model.js';
import { inspectionState } from './scoring.js';

const DEG = Math.PI / 180;
const r1 = (v) => Math.round(v * 10) / 10;
const r2 = (v) => Math.round(v * 100) / 100;
export const SAME_DEFECT_M = 1.5; // detections closer than this are the same defect (contract v0.3, section 3)
export const MARK_AFTER_MS = 3000; // a mark() this soon after the photo, from the same spot, marks what it showed
const MARK_SAME_SPOT_M = 1;

// The camera ray through point (u, v) of the frame (0..1, v down) for a log pose { pos, yaw, pitch, zoom }.
// The inverse of camera-model.js project(): same axes, so a box from the AI points back where project() put it.
export function rayThrough(pose, u, v) {
  const yaw = pose.yaw * DEG, pit = (pose.pitch || 0) * DEG;
  const sy = Math.sin(yaw), cy = Math.cos(yaw), sp = Math.sin(pit), cp = Math.cos(pit);
  const T = Math.tan((CAM.vfov / 2) * DEG) / (pose.zoom || 1);
  const x = (u - 0.5) * 2 * T * CAM.aspect, y = (0.5 - v) * 2 * T;
  const d = [sy * cp + x * cy - y * sy * sp, sp + y * cp, -cy * cp + x * sy + y * cy * sp];
  const n = Math.hypot(...d);
  return { origin: pose.pos.slice(0, 3), dir: d.map((c) => c / n) };
}

// First hit of a ray with the structure's box (slab method); null when it misses or the box is behind.
export function hitStructure(ray, s) {
  if (!s) return null;
  const lo = [s.x - s.w / 2, s.y0 ?? 0, s.z - s.d / 2], hi = [s.x + s.w / 2, s.y1, s.z + s.d / 2];
  let t0 = 0, t1 = Infinity;
  for (let i = 0; i < 3; i++) {
    const o = ray.origin[i], d = ray.dir[i];
    if (Math.abs(d) < 1e-9) { if (o < lo[i] || o > hi[i]) return null; continue; }
    let a = (lo[i] - o) / d, b = (hi[i] - o) / d;
    if (a > b) [a, b] = [b, a];
    t0 = Math.max(t0, a); t1 = Math.min(t1, b);
    if (t0 > t1) return null;
  }
  return ray.origin.map((o, i) => o + ray.dir[i] * t0);
}

// The 'detection' event (contract v0.3, section 5) for one /detect answer about a photo event. Only defects
// are kept (the M5 replan and report need nothing else). world_pos: role C's own when it sends one, else
// where the camera ray through the box centre meets the structure. null when there is no defect.
export function detectionEvent(photo, objects, structure) {
  const kept = [];
  for (const o of objects || []) {
    if (!o || o.label !== 'defect' || !Array.isArray(o.box) || o.box.length !== 4) continue;
    let pos = Array.isArray(o.world_pos) && o.world_pos.length === 3 ? o.world_pos : null;
    if (!pos) pos = hitStructure(rayThrough(photo.pose, o.box[0] + o.box[2] / 2, o.box[1] + o.box[3] / 2), structure);
    kept.push({
      label: 'defect', score: r2(o.score || 0), box: o.box.map((b) => Math.round(b * 1000) / 1000),
      kind: o.kind === 'retak' || o.kind === 'karat' ? o.kind : null,
      kind_score: Number.isFinite(o.kind_score) ? r2(o.kind_score) : null,
      world_pos: pos ? pos.map(r2) : null,
    });
  }
  if (!kept.length) return null;
  return { type: 'detection', photo_t_ms: photo.t_ms, pose: photo.pose, objects: kept };
}

// Was something seen on this photo marked? A mark() within MARK_AFTER_MS, from the same spot.
function markedAfter(photo, marks) {
  return marks.some((m) => m.t_ms >= photo.t_ms && m.t_ms - photo.t_ms <= MARK_AFTER_MS
    && Math.hypot(m.pose.pos[0] - photo.pose.pos[0], m.pose.pos[1] - photo.pose.pos[1], m.pose.pos[2] - photo.pose.pos[2]) <= MARK_SAME_SPOT_M);
}

// progress.detections: every AI defect with a position, merged when closer than SAME_DEFECT_M. A merged
// defect keeps its best score and the kind of its most certain classification, and is marked when any of
// its photos was.
export function mergedDetections(log) {
  const marks = log.filter((e) => e.type === 'mark');
  const out = [];
  for (const e of log) {
    if (e.type !== 'detection') continue;
    const marked = markedAfter({ t_ms: e.photo_t_ms, pose: e.pose }, marks);
    for (const o of e.objects) {
      if (!o.world_pos) continue;
      const same = out.find((d) => Math.hypot(...d.world_pos.map((v, i) => v - o.world_pos[i])) < SAME_DEFECT_M);
      if (!same) {
        out.push({ world_pos: o.world_pos, kind: o.kind, kind_conf: o.kind_score, conf: o.score, marked });
        continue;
      }
      same.conf = Math.max(same.conf, o.score);
      if (o.kind && (o.kind_score ?? 0) > (same.kind_conf ?? -1)) { same.kind = o.kind; same.kind_conf = o.kind_score; }
      same.marked = same.marked || marked;
    }
  }
  return out;
}

// aiKinds, boxIou, kindAccuracy live in scoring.js (the inspection report uses them, and scoring.js is
// imported here): re-exported for the end screen and the tests.
export { aiKinds, boxIou, kindAccuracy } from './scoring.js';

const base = (run, partDone, battery, pos) => ({
  part_done: partDone,
  elapsed_s: r1(run.t),
  battery: Math.max(0, Math.min(100, Math.round(battery))),
  pos: pos.slice(0, 3).map(r2),
});

// params.progress for a replan of M4 (contract v0.3, section 2).
export function deliveryProgress(run, partDone, battery, pos) {
  const leg = run.leg;
  return {
    ...base(run, partDone, battery, pos),
    carrying: !!run.carrying,
    parcel_index: run.parcelIndex,
    parcels_done: run.parcels.slice(0, run.parcelIndex).map((p) => p.id),
    leg: leg ? { kind: leg.kind, parcel: run.parcel ? run.parcel.id : null, left_s: r1(leg.left_s) } : null,
  };
}

// params.progress for a replan of M5 (contract v0.3, section 3). Panels count by the scorer's rule.
export function inspectionProgress(run, partDone, battery, pos) {
  const st = inspectionState(run.config, run.log);
  return {
    ...base(run, partDone, battery, pos),
    panels_done: [...st.panels].sort((a, b) => a - b),
    detections: mergedDetections(run.log),
  };
}

