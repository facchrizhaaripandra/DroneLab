// Runs a DSL script on a mission world without a browser (no Three.js, no DOM).
// It follows the play loop in main.js: Commander -> Flight -> Battery -> MissionRun every
// physics step (1/60 s) and a telemetry sample every 0.1 s, so the score is the one the game
// would give for the same flight. Used by scripts/replay.mjs and by tests.
//
// Differences from the browser, all small and on purpose:
//   - collisions use AabbPhysics (the browser swaps in Rapier when it has loaded; same boxes)
//   - the gimbal snaps to its target instead of turning at 45 deg/s
//   - no fire damage on realistic maps (the M1 fire zone in missions.js still counts)
//   - wind is what the caller passes, gusts with seed 0 (the browser draws a random wind per run)
import { STEP } from './config.js';
import { Flight } from './flight.js';
import { AabbPhysics } from './physics.js';
import { Commander } from './commander.js';
import { Autopilot } from './autopilot.js';
import { Battery } from './battery.js';
import { DroneDamage } from './damage.js';
import { MissionRun } from './missions.js';
import { loadKg, loadFactors } from './load.js';
import { canSee } from './vision.js';
import { makeWater, missionWaterZones } from './water.js';
import { normalizeConfig } from './worldconfig.js';
import { worldColliders } from './colliders.js';
import { sceneFromMeta } from './terrain.js';
import { detectionEvent, deliveryProgress, inspectionProgress } from './inspectai.js';
import { planProgress } from './gateway.js';

const SAMPLE_STEPS = 6; // 6 x 1/60 s = the 10 Hz telemetry frame of main.js
const TAIL_S = 3;       // after the script ends: time to settle (a landing at home completes M3/M4)
export const DEFAULT_GUST = 0.3; // gust share when the caller gives none (randomWind() draws 0.15-0.45)

// World file (backend/worlds/<misi>__<varian>.json) -> the config main.js would fly in.
// sceneMeta: the parsed public/scenes/<id>/scene.json when the world has `config.scene`.
export function headlessConfig(worldFile, sceneMeta = null, wind = null) {
  let cfg = worldFile.config;
  if (cfg.scene) {
    if (!sceneMeta) throw new Error(`dunia ini memakai peta ${cfg.scene}: scene.json dibutuhkan`);
    const prepared = sceneFromMeta(sceneMeta);
    cfg = { ...cfg, bounds: prepared.bounds, buildings: [], obstacles: [], rings: [], trees: [], solids: [], mapBoxes: prepared.mapBoxes, realScene: prepared }; // realSceneConfig()
  }
  const config = normalizeConfig(cfg);
  config.wind = wind ? { gust: DEFAULT_GUST, seed: 0, ...wind } : null; // Flight needs gust and seed too

  return config;
}

// Flies `script` (one script, or an array of parts flown one after another in one run) in `config` (from
// headlessConfig). Never throws for a bad script: it returns
// { ok:false, errors } instead. maxSeconds caps the simulated time.
//
// Replan (contract v0.3), for planner B's parity tests:
//   cutAtS     stop the script at this run time, like pressing "Rencanakan ulang" in the editor: the result
//              gets `cut: { t_s, parts_started, progress }`, progress = the params.progress the simulator
//              would send (M3 dose grid, M4 parcels and leg, M5 panels and detections).
//   after      parts flown from the cut on, in the same run (battery, parcel, log carry over). The flight is
//              deterministic, so a caller can first cut, ask the planner, then fly again with `after`.
//   detector   'oracle' (M5): every photo gets a 'detection' event as role C would send it, with the true
//              kind and score 1, and world_pos estimated from the box like the simulator does. For offline
//              tests only: the browser records what the real detector answers.
//   physics    another engine with the same interface, e.g. createRapierPhysics(RAPIER) to fly as the browser does.
export function runHeadless(missionId, config, script, { maxSeconds = 1200, cutAtS = null, after = null, detector = null, physics: engine = null } = {}) {
  const physics = engine || new AabbPhysics();
  physics.setStatic(worldColliders(config));
  const water = makeWater({
    grid: config.realScene ? config.realScene.water : null,
    zones: config.realScene ? [] : missionWaterZones(config.mission),
  });
  const sim = new Flight(); // newSim()
  sim.damage = new DroneDamage();
  sim.wind = config.wind || null;
  sim.ground = config.realScene ? config.realScene.groundAt : null;
  sim.limits = config.realScene ? config.realScene.limits : null;
  sim.water = water.any ? water : null;

  const run = new MissionRun(missionId, config);
  const battery = new Battery(config.battery);
  run.onBatterySwap = () => { battery.level = 100; };
  const autopilot = new Autopilot();
  const messages = [];
  let thermal = false;
  const doAction = (name, arg) => { // main.js doAction() without the screen effects
    if (name === 'thermal') { thermal = !thermal; return thermal ? 'Mode panas nyala' : 'Mode panas mati'; }
    if (name === 'photo') {
      const msg = run.photo(sim, thermal);
      if (detector === 'oracle' && msg && msg.startsWith('Foto #')) oracleDetection();
      return msg;
    }
    if (name === 'record') {
      if (arg === 'start' && run.recording) return 'sudah merekam';
      if (arg === 'stop' && !run.recording) return 'tidak sedang merekam';
      return run.toggleRecord(sim);
    }
    if (name === 'mark') return run.mark(sim, thermal);
    if (name === 'spray') return run.setSpray(arg === 'on' || arg === true, sim);
    return null;
  };
  const defectOf = new Map(((config.mission && config.mission.defects) || []).map((d) => [d.id, d]));
  const kindOf = new Map([...defectOf].map(([id, d]) => [id, d.kind]));
  // A camera sees a defect only on a facade turned toward it: the `visible` list of the log also holds defects
  // behind the structure, which a real detector cannot see (their box would point at the front facade).
  const facesCamera = (v, p) => {
    const d = defectOf.get(v.id);
    return !!d && (p[0] - d.x) * (d.nx || 0) + (p[2] - d.z) * (d.nz || 0) > 0;
  };
  const oracleDetection = () => {
    const photo = run.log[run.log.length - 1];
    const objects = (photo.visible || []).filter((v) => v.label === 'defect' && facesCamera(v, photo.pose.pos))
      .map((v) => ({ label: 'defect', score: 1, box: v.box, kind: kindOf.get(v.id) || null, kind_score: 1, world_pos: null }));
    run.addDetection(detectionEvent(photo, objects, config.mission.structure));
  };
  const commander = new Commander({
    autopilot,
    detect: (label) => canSee(label, sim.pos, sim.yaw, config, [], { pitch: run.gimbal, zoom: run.zoom, thermal }),
    battery: () => battery.level,
    setGimbal: (deg) => { run.gimbal = Math.max(-90, Math.min(30, deg)); },
    grab: () => run.grab,
    hold: () => run.holdLeft(), // M3: takeoff() waits for the refill and the battery swap at H
    sprayOff: () => { if (!run.spraying) return false; run.setSpray(false, sim); return true; },
    act(name, arg) {
      if (name === 'pickup' || name === 'drop') {
        if (run.def.id !== 'm4_delivery') return `${name}: tidak ada paket di mode ini`;
        if (name === 'pickup' && run.carrying) return 'pickup: paket sudah dibawa';
        if (name === 'drop' && !run.carrying) return 'drop: tidak sedang membawa paket';
        return run.beginPickupDrop(sim); // the drone comes down and grips (grab.js); the command waits for it
      }
      const msg = doAction(name, arg);
      return msg ? `${name}: ${msg}` : null;
    },
  });
  commander.onLog = (e) => messages.push(e);

  // script: one script, or the parts of a planned route flown one after another in the same run (the player
  // runs a part, picks the next with ▶ and runs it): battery, tank and pauses at H carry over between parts.
  let parts = Array.isArray(script) ? script : [script];
  const replan = after === null ? null : Array.isArray(after) ? after : [after];
  for (const [list, where] of [[parts, ''], [replan || [], 'rencana ulang ']]) {
    for (const [i, src] of list.entries()) { // check every part first, like the editor would on Jalankan
      const r = commander.load(src, config.bounds);
      if (!r.ok) return { ok: false, errors: r.errors.map((e) => (list.length > 1 || where ? { ...e, part: `${where}${i + 1}` } : e)) };
    }
  }
  let part = 0, partsStarted = 1, cut = null;
  commander.load(parts[0], config.bounds);
  run.gimbal = -10; // loadWorld(): drone.setGimbalPitch(-10, true)
  commander.start(false);

  const maxSteps = Math.round(maxSeconds / STEP);
  let steps = 0, tail = 0;
  while (!run.done && steps < maxSteps) {
    if (commander.state === 'running') commander.step(STEP, sim);
    else if (run.grab.active) run.grab.step(STEP, sim); // main.js: a manoeuvre started outside a command finishes on its own
    else sim.applyAction({ yaw: 0, climb: 0, strafe: 0, forward: 0 }); // nobody on the sticks
    loadFactors(loadKg(run), battery.level, sim.load); // main.js: the same before sim.step
    sim.step(STEP, physics);
    battery.step(STEP, sim.mode !== 'landed',
      Math.hypot(sim.vel[0] - sim.windVel[0], sim.vel[1], sim.vel[2] - sim.windVel[1]),
      sim.load.kg, sim.damage.fx.drainMul);
    run.step(STEP, sim, battery.level, 0, 0);
    steps++;
    if (steps % SAMPLE_STEPS === 0 && !run.done) { // updateHud()
      if (run.spraying && sim.mode !== 'flying') run.setSpray(false, sim);
      const tel = sim.telemetry();
      run.sample({
        t_ms: run.tMs, pos: tel.pos.slice(), vel: tel.vel.slice(), yaw: tel.yaw, roll: tel.roll, pitch: tel.pitch,
        gimbal: run.gimbal, battery: Math.round(battery.level), payload_kg: run.payloadKg,
        spraying: run.spraying, collision: tel.collision,
      });
    }
    if (commander.state === 'done' && part < parts.length - 1) { // next part
      part++;
      partsStarted++;
      commander.load(parts[part], config.bounds);
      commander.start(false);
      tail = 0;
    }
    if (cut === null && cutAtS !== null && run.t >= cutAtS && !run.done) { // "Rencanakan ulang"
      cut = { t_s: +run.t.toFixed(2), parts_started: partsStarted, progress: progressOf(missionId, run, partsStarted, battery.level, sim.pos) };
      if (!replan) break; // stopped here, like Hentikan
      if (run.spraying) run.setSpray(false, sim); // main.js: a script that stops closes the nozzle
      parts = replan;
      part = 0;
      partsStarted++;
      commander.load(parts[0], config.bounds);
      commander.start(false);
      tail = 0;
    }
    if (commander.state !== 'running') {
      tail += STEP;
      if (tail >= TAIL_S) break;
    }
  }
  const stopped = !run.done; // the script ended (or time ran out) before the mission did: like pressing Selesai
  if (stopped) run.endNow();
  const level = Math.round(battery.level);
  return {
    ok: true,
    script_state: commander.state, // done | error | running (time ran out)
    parts_run: part + 1,
    ...(cutAtS !== null ? { cut } : {}), // null when the run ended before cutAtS
    ended_by_player: stopped,
    sim_seconds: +(steps * STEP).toFixed(2),
    result: run.result(level),
    finish: { ...run.finish, battery: level },
    log: run.log,
    messages,
    config,
  };
}

// params.progress at a cut, as the simulator sends it with "Tambal" / "Rencanakan ulang" (main.js planRoute).
function progressOf(missionId, run, partsStarted, battery, pos) {
  if (missionId === 'm4_delivery') return deliveryProgress(run, partsStarted, battery, pos);
  if (missionId === 'm5_inspeksi') return inspectionProgress(run, partsStarted, battery, pos);
  if (run.agri) return planProgress(run, partsStarted, battery);
  return null;
}
