#!/usr/bin/env node
// Flies a DSL script on a mission world without a browser and prints the score as JSON.
//   node scripts/replay.mjs <dunia> <skrip> [--wind kecepatan,arah[,hembusan]] [--log keluar.json] [--max detik]
// <dunia>: m3_agri__sawah, m3_agri/sawah, or a path to a world JSON file (backend/worlds format).
// <skrip>: a DSL file, or "-" to read it from stdin.
// --log writes { mission_id, variant, config, log, finish, result } so the backend scorer
// (app.scoring.base.score_run) can score the same flight for a cross-check.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { headlessConfig, runHeadless } from '../src/headless.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function worldPath(arg) {
  if (fs.existsSync(arg)) return arg;
  const p = path.join(ROOT, 'backend', 'worlds', `${arg.replace('/', '__')}.json`);
  if (fs.existsSync(p)) return p;
  throw new Error(`dunia tidak ditemukan: ${arg} (contoh: m3_agri__sawah)`);
}

export function replay(worldArg, script, { wind = null, maxSeconds } = {}) {
  const world = JSON.parse(fs.readFileSync(worldPath(worldArg), 'utf8'));
  const scene = world.config.scene
    ? JSON.parse(fs.readFileSync(path.join(ROOT, 'public', 'scenes', world.config.scene, 'scene.json'), 'utf8'))
    : null;
  const config = headlessConfig(world, scene, wind);
  const out = runHeadless(world.mission_id, config, script, { maxSeconds });
  return { world, out };
}

function main(argv) {
  const pos = [], opt = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith('--')) opt[argv[i].slice(2)] = argv[++i];
    else pos.push(argv[i]);
  }
  if (pos.length !== 2) {
    console.error('pakai: node scripts/replay.mjs <dunia> <skrip> [--wind kecepatan,arah[,hembusan]] [--log keluar.json] [--max detik]');
    return 2;
  }
  let wind = null;
  if (opt.wind) {
    const [speed, dir, gust] = opt.wind.split(',').map(Number);
    if (!Number.isFinite(speed) || !Number.isFinite(dir)) { console.error('--wind harus "kecepatan,arah[,hembusan]", mis. 3,90'); return 2; }
    wind = { speed, dir, ...(Number.isFinite(gust) ? { gust } : {}) };
  }
  const script = pos[1] === '-' ? fs.readFileSync(0, 'utf8') : fs.readFileSync(pos[1], 'utf8');
  const { world, out } = replay(pos[0], script, { wind, maxSeconds: opt.max ? Number(opt.max) : undefined });
  if (!out.ok) {
    console.log(JSON.stringify({ ok: false, errors: out.errors }, null, 2));
    return 1;
  }
  const { log, finish, messages, config, ...summary } = out;
  const errors = messages.filter((m) => m.kind === 'error').map((m) => m.text);
  console.log(JSON.stringify({ mission_id: world.mission_id, variant: world.variant, wind: config.wind, ...summary, errors }, null, 2));
  if (opt.log) {
    fs.writeFileSync(opt.log, JSON.stringify({ mission_id: world.mission_id, variant: world.variant, config: { ...world.config, wind: config.wind }, log, finish, result: out.result }));
  }
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = main(process.argv.slice(2));
