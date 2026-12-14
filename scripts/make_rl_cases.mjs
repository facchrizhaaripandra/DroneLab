// Contract v0.3 stage 4: reference flights of the simulator for planner B's RL parity (M5) and replan (M4, M5).
//   node scripts/make_rl_cases.mjs      -> backend/contracts/rl-cases/<file>.json
//
// Every case is a route of the mock planner (mock-server/server.js mockPlan, a stand-in for B) flown headless
// with the simulator's own code (src/headless.js), so B can compare its training environment and its replans
// with numbers that come from the simulator. Replan cases cut the first flight like "Rencanakan ulang" does
// (`cut.progress` is exactly the params.progress the simulator sends), ask the mock planner again, and fly
// the new route on in the same run. tests/rl-cases.test.js keeps the files equal to what this script builds.
//
// B can fly its own routes the same way: runHeadless(mission, config, parts, { cutAtS, after, detector }).
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { headlessConfig, runHeadless } from '../src/headless.js';
import { mockPlan } from '../mock-server/server.js';
import { withPickedParcels } from '../src/parcelpick.js';
import { inspectionState } from '../src/scoring.js';
import { deliveryDebrief } from '../src/debrief.js';

const ROOT = new URL('../', import.meta.url);
const M5_VARIANTS = ['gedung', 'gedung-acak', 'jembatan', 'jembatan-acak'];
const M4_VARIANTS = ['kota', 'acak'];
const CUTS = [0.4, 0.7]; // replan after this share of the full flight
const PARCEL_SEED = 7;

function rng(seed) { // mulberry32, the same as scripts/make_parity_cases.mjs
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const r2 = (v) => Math.round(v * 100) / 100;
const readJson = (rel) => JSON.parse(readFileSync(new URL(rel, ROOT), 'utf8'));
const scriptsOf = (plan) => (plan.scripts && plan.scripts.length ? plan.scripts : [plan.script]);
const withoutDefects = (config) => { const { defects, ...mission } = config.mission; return { ...config, mission }; };

function load(world) {
  const scene = world.config.scene ? readJson(`public/scenes/${world.config.scene}/scene.json`) : null;
  return headlessConfig(world, scene);
}

// What a flight ended with. M5: the scorer's panels, defects and safe share; M4: parcels and every leg.
function summary(missionId, r) {
  const cfg = r.config, log = r.log, part = (name) => r.result.breakdown.find((b) => b.name === name);
  const out = {
    sim_seconds: r.sim_seconds,
    reason: r.finish.reason,
    mission_completed: r.finish.reason === 'completed' && !r.ended_by_player,
    script_state: r.script_state,
    collisions: log.filter((e) => e.type === 'collision').length,
    battery_end: r.finish.battery,
    score: r.result.score,
  };
  if (missionId === 'm5_inspeksi') {
    const st = inspectionState(cfg, log), m = cfg.mission, safe = part('Jarak aman');
    out.panels = { covered: st.panels.size, total: m.panels.length };
    out.defects = { found: m.defects.filter((d) => st.photographed.has(d.id) && st.marked.has(d.id)).length, total: m.defects.length };
    out.wrong_marks = st.wrong;
    out.safe_share = safe && safe.max ? r2(safe.points / safe.max) : 0;
  } else {
    const d = deliveryDebrief(cfg, log);
    out.delivered = d.parcels.filter((p) => p.at).length;
    out.parcels = d.parcels.length;
    out.legs = d.legs.map((l) => ({ parcel: l.parcel, kind: l.kind, dur_s: l.dur_s === null ? null : r2(l.dur_s), limit_s: l.limit_s, late: !!l.late }));
  }
  return out;
}

function fly(missionId, config, parts, opts = {}) {
  const r = runHeadless(missionId, config, parts, opts);
  if (!r.ok) throw new Error(`${missionId}: skrip tidak lolos ${JSON.stringify(r.errors)}`);
  return r;
}

// One mission variant: the full flight, then a replan from each cut.
function casesFor(missionId, name, world, plannerWorld, detector) {
  const config = load(world);
  const parts = scriptsOf(mockPlan(missionId, plannerWorld));
  const full = fly(missionId, config, parts, { detector });
  const out = [{ name: `${name}: rute penuh`, kind: 'full', scripts: parts, sim: summary(missionId, full) }];
  for (const share of CUTS) {
    const cutAtS = r2(full.sim_seconds * share);
    const first = fly(missionId, config, parts, { cutAtS, detector });
    if (!first.cut) continue; // the mission ended before the cut
    const replan = mockPlan(missionId, plannerWorld, first.cut.progress);
    const after = scriptsOf(replan);
    const done = fly(missionId, config, parts, { cutAtS, after, detector });
    out.push({
      name: `${name}: rencana ulang di ${Math.round(share * 100)}%`, kind: 'replan', scripts: parts,
      cut_at_s: cutAtS, cut: first.cut, after, sim: summary(missionId, done),
    });
  }
  return out;
}

export function buildRlCases() {
  const m5 = M5_VARIANTS.map((v) => {
    const world = readJson(`backend/worlds/m5_inspeksi__${v}.json`);
    // the planner gets the world without the defects, like from the gateway (contract v0.3, section 1)
    return { world: `m5_inspeksi__${v}`, cases: casesFor('m5_inspeksi', v, world, withoutDefects(world.config), 'oracle') };
  });
  const rnd = rng(PARCEL_SEED);
  const m4 = M4_VARIANTS.map((v) => {
    const stored = readJson(`backend/worlds/m4_delivery__${v}.json`);
    // three parcels drawn like the gateway does at the start of a run, stored so B flies the same world
    const world = { ...stored, config: withPickedParcels(stored.config, rnd) };
    return { world_name: `m4_delivery__${v}`, world, cases: casesFor('m4_delivery', v, world, world.config, null) };
  });
  const note = 'Dibuat oleh scripts/make_rl_cases.mjs (kontrak v0.3 tahap 4). Rute dari planner tiruan A; angka sim dari runner headless simulator.';
  return {
    m5_inspeksi: { _doc: `${note} detector "oracle": tiap foto mendapat event detection dengan jenis sebenarnya (hanya untuk uji).`, worlds: m5 },
    m4_replan: { _doc: `${note} world: berkas dunia dengan 3 paket hasil undian (seed ${PARCEL_SEED}); terbangkan dengan dunia ini, bukan berkas di backend/worlds.`, worlds: m4 },
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const dir = new URL('backend/contracts/rl-cases/', ROOT);
  mkdirSync(dir, { recursive: true });
  for (const [file, data] of Object.entries(buildRlCases())) {
    writeFileSync(new URL(`${file}.json`, dir), `${JSON.stringify(data, null, 1)}\n`);
    const cases = data.worlds.flatMap((w) => w.cases);
    console.log(file, cases.length, 'kasus:', cases.map((c) => `${c.name} -> ${c.sim.reason}, ${c.sim.sim_seconds} s, tabrakan ${c.sim.collisions}`).join(' | '));
  }
}
