#!/usr/bin/env node
// B8/B9: checks planner B's script parts with the simulator's own parser and flies them headless.
//   node planning/experiments/replay_parts.mjs <dunia> <bagian1.dsl> [bagian2.dsl ...] [--wind kecepatan,arah]
// <dunia>: m3_agri__sawah, m3_agri__lahan, m4_delivery__kota, m4_delivery__acak (backend/worlds), or the
// path of a world file of the same shape ending in .json (test worlds, e.g. with an extra noFly zone).
// Prints JSON: parse result of every part, the official result of every part, and for M3 the
// combined dose score of all parts flown one after another (the simulator runs `scripts` in
// sequence in one mission: "Bagian 1 dimuat. Jalankan, lalu pilih bagian berikutnya").
// The combined score joins the sample logs of the parts in time order and replays them with the
// simulator's own scorer (src/scoring.js replayAgri, src/agri.js agriSummary). Every part starts
// and ends landed at H, so the tank is full at every start either way; the battery is NOT carried
// over between parts (each part starts at 100%). No wind unless --wind is given (the browser draws a
// random wind per run, so a fixed wind only shows how sensitive the route is).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parse } from '../../src/dsl.js';
import { headlessConfig, runHeadless } from '../../src/headless.js';
import { replayAgri, scoreFromEvents } from '../../src/scoring.js';
import { agriSummary } from '../../src/agri.js';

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

export function replayParts(worldName, parts, wind = null) {
  const file = worldName.endsWith('.json') ? path.resolve(worldName)
    : path.join(ROOT, 'backend', 'worlds', `${worldName}.json`);
  const world = JSON.parse(fs.readFileSync(file, 'utf8'));
  const scene = world.config.scene
    ? JSON.parse(fs.readFileSync(path.join(ROOT, 'public', 'scenes', world.config.scene, 'scene.json'), 'utf8'))
    : null;
  const config = headlessConfig(world, scene, wind);
  const out = { world: worldName, wind: config.wind, parts: [], combined: null };
  const joined = [];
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
        for (const e of r.log) joined.push({ ...e, t_ms: e.t_ms + offset });
        offset += Math.round(r.sim_seconds * 1000) + 1000;
      }
    }
    out.parts.push(row);
  }
  if (world.mission_id === 'm3_agri' && joined.length) {
    const a = replayAgri({ ...world.config, wind: config.wind }, joined);
    const s = agriSummary(a);
    out.combined = {
      coverage: s.coverage, waste: s.waste, envelope: s.envelope, total_l: s.total,
      outside_l: s.outside, nospray_l: s.noSprayDose, excess_l: s.excess,
      empties: a.empties, refills: a.refills, sim_seconds: offset / 1000,
      // R10: the dose per cell after all parts (L per cell, layout i * rows + j, i along x), the
      // same grid src/agri.js scores; kind 1 = no-spray cell
      dose_grid: doseGrid(a),
    };
    // All parts flown as ONE run, as in the simulator (parts run one after another, battery not
    // recharged at H): the official score of the joined log, ended as completed when the
    // simulator would end it so (coverage >= 0.9 and the last part landed at H).
    const used = out.parts.reduce((t, p) => t + (p.ok ? 100 - p.battery_end : 0), 0);
    const last = out.parts[out.parts.length - 1];
    const done = s.coverage >= 0.9 && !!last && last.ok && (last.mission_completed || last.script_state === 'done');
    const fin = { t_ms: offset, battery: Math.max(0, 100 - used), reason: done ? 'completed' : 'timeout', progress: s.coverage };
    const res = scoreFromEvents(world.mission_id, { ...config, wind: config.wind }, joined, fin);
    Object.assign(out.combined, { score: res.score, grade: res.grade, battery_end: fin.battery, completed: done });
  }
  return out;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  let wind = null;
  const wi = args.indexOf('--wind');
  if (wi >= 0) {
    const [speed, dir] = (args.splice(wi, 2)[1] || '').split(',').map(Number);
    if (!Number.isFinite(speed) || !Number.isFinite(dir)) {
      console.error('--wind harus "kecepatan,arah", mis. 1.5,270');
      process.exit(2);
    }
    wind = { speed, dir };
  }
  const [worldName, ...files] = args;
  if (!worldName || !files.length) {
    console.error('pakai: node planning/experiments/replay_parts.mjs <dunia> <bagian1.dsl> [bagian2.dsl ...]');
    process.exit(2);
  }
  console.log(JSON.stringify(replayParts(worldName, files.map((f) => fs.readFileSync(f, 'utf8')), wind), null, 2));
}
