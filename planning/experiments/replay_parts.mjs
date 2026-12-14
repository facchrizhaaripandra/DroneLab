#!/usr/bin/env node
// B8/B9: checks planner B's script parts with the simulator's own parser and flies them headless.
//   node planning/experiments/replay_parts.mjs <dunia> <bagian1.dsl> [bagian2.dsl ...] [--wind kecepatan,arah]
// <dunia>: m3_agri__sawah, m3_agri__lahan, m4_delivery__kota, m4_delivery__acak (backend/worlds), or the
// path of a world file of the same shape ending in .json (test worlds, e.g. with an extra noFly zone).
// Prints JSON: parse result of every part, the official result of every part, and for M3 the
// combined dose score of all parts flown one after another (the simulator runs `scripts` in
// sequence in one mission: "Bagian 1 dimuat. Jalankan, lalu pilih bagian berikutnya").
// Every part is first flown ALONE (each from 100 % battery and a full tank: `parts`, for checking a
// part). The `combined` result (M3) flies all parts in ONE run with src/headless.js, as the
// simulator does since R10 (26707f2): battery and tank carry over, landing on H holds the drone for
// the refill and the battery swap (< 60 %), and the official score counts those pauses. No wind
// unless --wind is given (the browser draws a random wind per run, so a fixed wind only shows how
// sensitive the route is).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parse } from '../../src/dsl.js';
import { headlessConfig, runHeadless } from '../../src/headless.js';
import { replayAgri, inspectionState } from '../../src/scoring.js';
import { agriSummary } from '../../src/agri.js';
import { deliveryDebrief } from '../../src/debrief.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

// The dose grid of an agri state in the shape planner B reads (params.progress.dose_grid, R10).
export function doseGrid(a) {
  const f = a.m.field;
  return {
    cell: f.cell, origin: [f.min[0], f.min[1]], cols: a.nx, rows: a.nz,
    lo: a.m.dose.lo, hi: a.m.dose.hi,
    values: Array.from(a.dose, (v) => Math.round(v * 1000) / 1000),
    kind: Array.from(a.kind),
  };
}

// opts (contract v0.3 stage 4, passed to runHeadless for the combined run only):
//   cutAtS: cut the run at this second like "Rencanakan ulang" (result: combined.cut with progress),
//   after: parts flown from the cut on in the same run, detector: 'oracle' (M5 detections).
export function replayParts(worldName, parts, wind = null, opts = {}) {
  const runOpts = {};
  for (const k of ['cutAtS', 'after', 'detector']) if (opts[k] !== undefined && opts[k] !== null) runOpts[k] = opts[k];
  const file = worldName.endsWith('.json') ? path.resolve(worldName)
    : path.join(ROOT, 'backend', 'worlds', `${worldName}.json`);
  const world = JSON.parse(fs.readFileSync(file, 'utf8'));
  const scene = world.config.scene
    ? JSON.parse(fs.readFileSync(path.join(ROOT, 'public', 'scenes', world.config.scene, 'scene.json'), 'utf8'))
    : null;
  const config = headlessConfig(world, scene, wind);
  const out = { world: worldName, wind: config.wind, parts: [], combined: null };
  const joined = []; // sample logs of the parts flown alone, in time order (dose of the WHOLE route)
  let offset = 0;
  for (const [i, script] of parts.entries()) {
    const parsed = parse(script, { bounds: config.bounds });
    const row = { part: i + 1, parse_ok: parsed.ok, statements: parsed.count, parse_errors: parsed.errors };
    if (parsed.ok) {
      const r = runHeadless(world.mission_id, config, script);
      if (!r.ok) Object.assign(row, { ok: false, errors: r.errors });
      else {
        const errors = r.messages.filter((m) => m.kind === 'error').map((m) => m.text);
        const collisions = r.log.filter((e) => e.type === 'collision').length;
        Object.assign(row, {
          // mission_completed: the mission ended by itself (M4: delivered and back at H); false = the script
          // ran out first and the run was closed like pressing Selesai (each M3 part alone ends this way)
          ok: true, script_state: r.script_state, mission_completed: !r.ended_by_player, sim_seconds: r.sim_seconds, battery_end: r.finish.battery,
          score: r.result.score, grade: r.result.grade, breakdown: r.result.breakdown, errors, collisions,
          events: [...new Set(r.log.map((e) => e.type))].filter((t) => !['sample', 'telemetry'].includes(t)),
          collision_at: r.log.filter((e) => e.type === 'collision').map((e) => ({ t_ms: e.t_ms, pos: e.pose && e.pose.pos })),
          counts: { pickup: r.log.filter((e) => e.type === 'pickup').length, drop: r.log.filter((e) => e.type === 'drop').length },
        });
        // each part flown alone starts with a full tank: a refill without `added` fills it up
        joined.push({ t_ms: offset, type: 'refill', pose: { pos: [0, 0, 0] } });
        for (const e of r.log) joined.push({ ...e, t_ms: e.t_ms + offset });
        offset += Math.round(r.sim_seconds * 1000) + 1000;
      }
    }
    out.parts.push(row);
  }
  if (world.mission_id === 'm3_agri' && joined.length) {
    // Every part flown in full, alone: the dose of the whole route (the one run below stops as soon
    // as the coverage reaches 90 % on H, so it may skip the last part). For model parity (rl_parity.py).
    const aj = replayAgri({ ...world.config, wind: config.wind }, joined);
    const s = agriSummary(aj);
    out.parts_joined = { coverage: s.coverage, nospray_l: s.noSprayDose, waste: s.waste, dose_grid: doseGrid(aj) };
  }
  if (world.mission_id === 'm3_agri' && out.parts.length && out.parts.every((p) => p.parse_ok)) {
    const r = runHeadless(world.mission_id, config, parts, runOpts);
    if (r.ok) {
      const a = replayAgri({ ...world.config, wind: config.wind }, r.log);
      const s = agriSummary(a);
      out.combined = {
        coverage: s.coverage, waste: s.waste, envelope: s.envelope, total_l: s.total,
        outside_l: s.outside, nospray_l: s.noSprayDose, excess_l: s.excess,
        empties: a.empties, refills: a.refills, sim_seconds: r.sim_seconds,
        // R10: the dose per cell after the run (L per cell, layout i * rows + j, i along x), the
        // same grid src/agri.js scores; kind 1 = no-spray cell
        dose_grid: doseGrid(a),
        score: r.result.score, grade: r.result.grade, breakdown: r.result.breakdown,
        battery_end: r.finish.battery, completed: r.finish.reason === 'completed', reason: r.finish.reason,
        parts_run: r.parts_run, collisions: r.log.filter((e) => e.type === 'collision').length,
        battery_swaps: r.log.filter((e) => e.type === 'battery_swap').length,
      };
    }
  }
  if (world.mission_id === 'm4_delivery' && out.parts.length && out.parts.every((p) => p.parse_ok)) {
    // M4: all parts in ONE run (also with cutAtS/after for replan, contract v0.3 section 2)
    const r = runHeadless(world.mission_id, config, parts, runOpts);
    if (r.ok) {
      const d = deliveryDebrief(r.config, r.log);
      out.combined = {
        sim_seconds: r.sim_seconds, reason: r.finish.reason,
        mission_completed: r.finish.reason === 'completed' && !r.ended_by_player,
        collisions: r.log.filter((e) => e.type === 'collision').length, battery_end: r.finish.battery,
        score: r.result.score, delivered: d.parcels.filter((p) => p.at).length, parcels: d.parcels.length,
        legs: d.legs.map((l) => ({ parcel: l.parcel, kind: l.kind, dur_s: l.dur_s, limit_s: l.limit_s, late: !!l.late })),
        events: [...new Set(r.log.map((e) => e.type))].filter((t) => !['sample', 'telemetry'].includes(t)),
        ...(r.cut !== undefined ? { cut: r.cut } : {}),
      };
    } else out.combined = { ok: false, errors: r.errors };
  }
  if (world.mission_id === 'm5_inspeksi' && out.parts.length && out.parts.every((p) => p.parse_ok)) {
    // M5: all parts in ONE run, as the simulator plays `scripts` one after another (Tahap 2 B)
    const r = runHeadless(world.mission_id, config, parts, runOpts);
    if (r.ok) out.combined = { ...inspectionSummary(r), ...(r.cut !== undefined ? { cut: r.cut } : {}) };
    else out.combined = { ok: false, errors: r.errors };
  }
  return out;
}

// M5 result of one run: the scorer's panels, defects, wrong marks and safe-distance share (the same
// fields as backend/contracts/rl-cases/m5_inspeksi.json `sim`), plus the score breakdown.
export function inspectionSummary(r) {
  const cfg = r.config, log = r.log, m = cfg.mission;
  const st = inspectionState(cfg, log), safe = r.result.breakdown.find((b) => b.name === 'Jarak aman');
  return {
    sim_seconds: r.sim_seconds, reason: r.finish.reason,
    mission_completed: r.finish.reason === 'completed' && !r.ended_by_player,
    collisions: log.filter((e) => e.type === 'collision').length,
    collision_at: log.filter((e) => e.type === 'collision').map((e) => ({ t_ms: e.t_ms, pos: e.pose && e.pose.pos })),
    battery_end: r.finish.battery, score: r.result.score, grade: r.result.grade, breakdown: r.result.breakdown,
    panels: { covered: st.panels.size, total: m.panels.length, missing: m.panels.filter((p) => !st.panels.has(p.id)).map((p) => p.id) },
    defects: { found: m.defects.filter((d) => st.photographed.has(d.id) && st.marked.has(d.id)).length, total: m.defects.length },
    wrong_marks: st.wrong,
    safe_share: safe && safe.max ? Math.round((safe.points / safe.max) * 100) / 100 : 0,
    quality: Math.round(st.quality * 100) / 100,
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  let wind = null;
  const wi = args.indexOf('--wind');
  if (wi >= 0) {
    // optional third number: gust seed (the browser draws one per run; headless default 0)
    const [speed, dir, seed] = (args.splice(wi, 2)[1] || '').split(',').map(Number);
    if (!Number.isFinite(speed) || !Number.isFinite(dir)) {
      console.error('--wind harus "kecepatan,arah[,seed]", mis. 1.5,270');
      process.exit(2);
    }
    wind = Number.isFinite(seed) ? { speed, dir, seed } : { speed, dir };
  }
  // --cut S: cut the combined run at S seconds; --after f1.dsl,f2.dsl: parts flown from the cut on;
  // --oracle: M5 photos get detection events (headless detector 'oracle')
  const opts = {};
  const ci = args.indexOf('--cut');
  if (ci >= 0) opts.cutAtS = Number(args.splice(ci, 2)[1]);
  const ai = args.indexOf('--after');
  if (ai >= 0) opts.after = args.splice(ai, 2)[1].split(',').filter(Boolean).map((f) => fs.readFileSync(f, 'utf8'));
  const oi = args.indexOf('--oracle');
  if (oi >= 0) { args.splice(oi, 1); opts.detector = 'oracle'; }
  const [worldName, ...files] = args;
  if (!worldName || !files.length) {
    console.error('pakai: node planning/experiments/replay_parts.mjs <dunia> <bagian1.dsl> [bagian2.dsl ...]');
    process.exit(2);
  }
  console.log(JSON.stringify(replayParts(worldName, files.map((f) => fs.readFileSync(f, 'utf8')), wind, opts), null, 2));
}
