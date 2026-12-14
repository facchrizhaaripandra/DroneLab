// Gateway client (Orang 3). The simulator only talks to the gateway, never to the AI service.
// If the gateway is not reachable, a local stub takes over so missions still work (provisional score).
import { MISSIONS, scoreFromEvents } from './missions.js';
import { inspectionReport } from './scoring.js';
import { makeRunConfig } from './scenarios.js';
import { withPickedField } from './fieldpick.js';
import { withPickedParcels } from './parcelpick.js';

const TIMEOUT_MS = 1500;      // gateway calls
const AI_TIMEOUT_MS = 2000;   // detect, decide (SHARED section 5)
const LLM_TIMEOUT_MS = 25000; // command may call the LLM; above the gateway's 20 s, so its own error arrives first
const PLAN_TIMEOUT_MS = 15000; // above the gateway's own PLANNER_TIMEOUT_S (10 s), so its 503 arrives first

// Context of a natural-language command (/command). The variant tells the AI service which world
// is on screen (e.g. M5 "jembatan" instead of the first variant). Freeroam has no mission and no variant.
// An official run also sends its run_id: the gateway then adds that run's world (context.world).
export function commandContext(sim, session, official = false) {
  const ctx = {
    pose: { pos: sim.pos.slice(), yaw: sim.yaw },
    battery: Math.round(session ? session.battery.level : 100),
    mission_id: session && session.def ? session.def.id : 'freeroam',
  };
  if (session && session.def && session.variant) ctx.variant = session.variant;
  if (official && session && session.runId) ctx.run_id = session.runId;
  return ctx;
}

// params of a /plan request (contract v0.2.1, R10). The gateway fills in the world of the run (or of the
// variant) and the simulator's limits. wind: this run's wind ({ speed, dir }, dir = where it blows to, yaw
// convention, src/sky.js randomWind), so the planner shifts the spray lanes against the drift.
export function planParams(session, official, wind) {
  const params = session.runId && official ? { run_id: session.runId } : { variant: session.variant || undefined };
  if (wind && Number.isFinite(wind.speed) && Number.isFinite(wind.dir)) params.wind = { speed: wind.speed, dir: wind.dir };
  return params;
}

// The dose already on the field, in the shape planner B reads (params.progress.dose_grid, R10): litres per
// cell, layout of src/agri.js (index i * rows + j, cols = nx, rows = nz), origin = the field's min corner.
export function doseGrid(a) {
  const f = a.m.field;
  return {
    cell: f.cell, origin: [f.min[0], f.min[1]], cols: a.nx, rows: a.nz,
    values: Array.from(a.dose, (v) => Math.round(v * 1000) / 1000), // 1 mL is far below the dose band, keeps the body small
  };
}

// params.progress for a replan from the real state (R10): what fell so far, how long the run has taken, battery left.
export function planProgress(run, partDone, battery) {
  return {
    part_done: partDone,
    elapsed_s: Math.round(run.t * 10) / 10,
    battery: Math.max(0, Math.min(100, Math.round(battery))),
    dose_grid: doseGrid(run.agri),
  };
}

// The label of the editor's replan button per mission, null = no replan (contract v0.3: M3, M4, M5).
export function replanLabel(missionId) {
  return missionId === 'm3_agri' ? 'Tambal' : missionId === 'm4_delivery' || missionId === 'm5_inspeksi' ? 'Rencanakan ulang' : null;
}

// What the editor shows for a /plan answer: the script parts to load and the log lines.
// A planner may send one `script`, or `scripts` (the same route in parts of at most 60 statements).
export function planForEditor(r) {
  if (!r.ok) {
    const why = r.reason === 'rejected' ? `Planner menolak: ${r.message}` : `Planner offline: ${r.message}`;
    return { parts: [], lines: [{ text: why, kind: r.reason === 'rejected' ? 'warn' : 'error' }] };
  }
  const parts = r.scripts && r.scripts.length ? r.scripts : r.script ? [r.script] : [];
  const lines = [];
  const who = r.meta && r.meta.planner ? ` (${r.meta.planner})` : '';
  const method = r.meta && r.meta.method;
  const patch = method === 'patch'; // M3 replan from params.progress (R10)
  const replan = method === 'replan'; // M4/M5 replan from params.progress (contract v0.3)
  const st = r.stats || {};
  if (parts.length) {
    lines.push({ text: `${patch ? 'Tambalan' : replan ? 'Rencana ulang' : 'Rencana jalur'}${who}: ${Math.round(st.length_m || 0)} m, perkiraan ${Math.round(st.est_time_s || 0)} s` + (parts.length > 1 ? `, ${parts.length} bagian` : ''), kind: 'ok' });
  } else if (patch) lines.push({ text: `Planner${who}: tidak ada tambalan yang perlu diterbangkan`, kind: 'ok' });
  else if (replan) lines.push({ text: `Planner${who}: tidak ada yang perlu diterbangkan lagi`, kind: 'ok' });
  else lines.push({ text: `Planner${who} hanya mengirim ${(r.waypoints || []).length} waypoint tanpa skrip DSL`, kind: 'warn' });
  for (const w of r.warnings || []) lines.push({ text: `Peringatan planner: ${w}`, kind: 'warn' });
  if (parts.length > 1) lines.push({ text: 'Bagian 1 dimuat. Jalankan: bagian berikutnya menyusul otomatis setelah bagian sebelumnya selesai (◀ ▶ untuk memilih sendiri).', kind: 'info' });
  return { parts, lines };
}

// The planned part to start after part `index` ended by itself (not stopped, no error): the next one, while the
// mission is still running. -1 = none (last part, a single script, or a run that is over).
export function nextPart(index, count, missionDone = false) {
  if (!Number.isInteger(index) || index < 0 || missionDone) return -1;
  return index + 1 < count ? index + 1 : -1;
}

// Scripts to load from a /command answer (role C). Several `scripts` (a route of role B split in parts of at
// most 60 statements) load as parts like the "Rencanakan jalur" button; otherwise the single `script`
// (or a lone part). Entries that are not non-empty strings make the parts unusable.
export function commandParts(r) {
  if (!r) return [];
  const list = Array.isArray(r.scripts) ? r.scripts : [];
  if (list.length > 1 && list.every((s) => typeof s === 'string' && s.trim())) return list;
  if (typeof r.script === 'string' && r.script.trim()) return [r.script];
  return list.length === 1 && typeof list[0] === 'string' && list[0].trim() ? [list[0]] : [];
}

// Offline stand-in. Same shape as the real API: it scores from the event log, never from client numbers.
export function createStubGateway() {
  const runs = new Map();
  let n = 0, lastId = null;
  return {
    name: 'stub',
    async missions() { return MISSIONS.map(({ id, title, par_time_s, variants }) => ({ id, title, par_time_s, variants: variants || ['kota'] })); },
    async startRun({ mission_id, variant }) {
      const seed = 42;
      const run_id = `local_${++n}`;
      const config = withPickedParcels(withPickedField(makeRunConfig(mission_id, seed, variant))); // M3 sawah: petak acak, M4: 3 paket acak per run
      runs.set(run_id, { mission_id, config, log: [] });
      lastId = run_id;
      return { api_version: '1', run_id, seed, config };
    },
    async event(run_id, body) { runs.get(run_id)?.log.push(body); return { ok: true }; },
    async finish(run_id, body) {
      const r = runs.get(run_id);
      return { api_version: '1', ...scoreFromEvents(r.mission_id, r.config, r.log, body) };
    },
    // The telemetry frames are part of the log: the scorers need them (coverage, spray dose, video).
    telemetry(frame) { const r = runs.get(lastId); if (r) r.log.push({ ...frame, type: 'sample' }); },
    async report(run_id) { const r = runs.get(run_id); return r ? inspectionReport(r.config, r.log) : null; },
  };
}

const fetchJson = async (f, url, opts, timeout = TIMEOUT_MS) => {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout);
  try {
    const res = await f(url, { ...opts, signal: ctl.signal, headers: { 'Content-Type': 'application/json' } });
    if (!res.ok) {
      let message = `HTTP ${res.status}`;
      try { const b = await res.json(); if (b && b.error && typeof b.error.message === 'string') message = b.error.message; } catch { /* no JSON body */ }
      throw Object.assign(new Error(message), { status: res.status });
    }
    return await res.json();
  } finally { clearTimeout(timer); }
};

// fetchImpl and WebSocketImpl are injectable so the fallback logic can be tested without a network.
export function createGateway(baseUrl, { fetchImpl = globalThis.fetch, WebSocketImpl = globalThis.WebSocket } = {}) {
  const stub = createStubGateway();
  let online = false;
  let aiUp = false;   // the gateway reports whether the AI service behind it is alive
  let ws = null;
  let current = null; // 'real' | 'stub' for the run in progress
  const sending = new Set(); // events still on their way to the real gateway

  const api = {
    get mode() { return online ? 'online' : 'stub'; },
    // Health check. Never throws; sets the mode shown in the HUD.
    async check() {
      try {
        const h = await fetchJson(fetchImpl, `${baseUrl}/health`);
        online = h.status === 'ok';
        aiUp = online && h.ai === 'ok';
      } catch { online = false; aiUp = false; }
      return api.mode;
    },
    get ai() { return aiUp; },
    // AI calls never throw: { ok: true, ...data } or { ok: false, reason: 'offline' | 'ai_down' | 'not_supported' | 'error', message }.
    async command(text, context = {}) {
      return aiCall('/api/v1/command', { text, context }, LLM_TIMEOUT_MS);
    },
    // image: JPEG base64 640x360 tanpa awalan data:; pose: { pos, quat [x,y,z,w], fov } dari detector.js (opsional).
    async detect(image, mode = 'normal', pose = null) {
      return aiCall('/api/v1/detect', pose ? { image, mode, camera_pose: pose } : { image, mode }, AI_TIMEOUT_MS);
    },
    async decide(obs) { return aiCall('/api/v1/decide', { obs }, AI_TIMEOUT_MS); },
    // Route planning (role B, through the gateway). Never throws: { ok: true, waypoints, stats, script?, scripts?,
    // warnings?, meta? } or { ok: false, reason: 'offline' | 'planner_down' | 'rejected' | 'error', code?, message }.
    // body: { scenario, world, goal, params: { run_id | variant } }; the gateway fills in the world and params.limits.
    async plan(body) {
      if (!online) return { ok: false, reason: 'offline', message: 'Gateway tidak terjangkau' };
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), PLAN_TIMEOUT_MS);
      try {
        const res = await fetchImpl(`${baseUrl}/api/v1/plan`, { method: 'POST', body: JSON.stringify(body), signal: ctl.signal, headers: { 'Content-Type': 'application/json' } });
        let data = null;
        try { data = await res.json(); } catch { /* not JSON */ }
        if (res.ok && data) return { ok: true, ...data };
        const e = (data && data.error) || {};
        const message = e.message || `HTTP ${res.status}`;
        if (res.status === 503) return { ok: false, reason: 'planner_down', code: e.code, message };
        if (res.status >= 400 && res.status < 500) return { ok: false, reason: 'rejected', code: e.code, message };
        return { ok: false, reason: 'error', code: e.code, message };
      } catch (e) {
        if (e && e.name === 'AbortError') return { ok: false, reason: 'planner_down', message: 'Planner terlalu lama menjawab' };
        online = false; // the gateway itself is gone: the next health check decides when it is back
        return { ok: false, reason: 'offline', message: 'Gateway tidak terjangkau' };
      } finally { clearTimeout(timer); }
    },
    async missions() {
      if (online) { try { return await fetchJson(fetchImpl, `${baseUrl}/api/v1/missions`); } catch { online = false; } }
      return stub.missions();
    },
    async startRun(body) {
      if (online) {
        try {
          const res = await fetchJson(fetchImpl, `${baseUrl}/api/v1/runs`, { method: 'POST', body: JSON.stringify(body) });
          current = 'real';
          openSocket(res.run_id);
          return res;
        } catch { online = false; }
      }
      current = 'stub';
      return stub.startRun(body);
    },
    // Fire and forget: a lost event must never stop the simulation.
    event(run_id, body) {
      if (current !== 'real') return stub.event(run_id, body);
      const p = fetchJson(fetchImpl, `${baseUrl}/api/v1/runs/${run_id}/events`, { method: 'POST', body: JSON.stringify(body) }).catch(() => {});
      sending.add(p);
      p.finally(() => sending.delete(p));
      return p;
    },
    async finish(run_id, body) {
      closeSocket();
      if (current === 'real') {
        await Promise.allSettled([...sending]); // the score must not be computed before the last events arrive
        try { return await fetchJson(fetchImpl, `${baseUrl}/api/v1/runs/${run_id}/finish`, { method: 'POST', body: JSON.stringify(body) }); }
        catch { /* fall through: no official score available */ }
        return { offline: true };
      }
      return stub.finish(run_id, body);
    },
    // 10 Hz telemetry over WebSocket (real gateway only).
    telemetry(frame) {
      if (current !== 'real') return stub.telemetry(frame);
      if (ws && ws.readyState === 1) ws.send(JSON.stringify(frame));
    },
    // Inspection report (M5). null when it is not available: the caller builds one from its own log.
    async report(run_id) {
      if (current !== 'real') return stub.report(run_id);
      try { return await fetchJson(fetchImpl, `${baseUrl}/api/v1/runs/${run_id}/report`); } catch { return null; }
    },
    get official() { return current === 'real'; },
  };

  async function aiCall(path, body, timeout) {
    if (!online) return { ok: false, reason: 'offline', message: 'Gateway tidak terjangkau' };
    if (!aiUp) return { ok: false, reason: 'ai_down', message: 'Server AI offline' };
    try {
      return { ok: true, ...(await fetchJson(fetchImpl, baseUrl + path, { method: 'POST', body: JSON.stringify(body) }, timeout)) };
    } catch (e) {
      // 501 (no such route, e.g. /decide) and refusals (4xx) come from a living service: AI stays "on".
      const alive = e && e.status && e.status !== 503 && (e.status < 500 || e.status === 501);
      if (!alive) aiUp = false; // show "AI offline" until the next health check proves otherwise
      return { ok: false, reason: e && e.status === 501 ? 'not_supported' : 'error', message: String(e.message || e) };
    }
  }

  function openSocket(run_id) {
    try {
      const url = baseUrl.replace(/^http/, 'ws') + `/ws/v1/runs/${run_id}`;
      ws = new WebSocketImpl(url);
      ws.onerror = () => {};
    } catch { ws = null; }
  }
  function closeSocket() { try { ws && ws.close(); } catch { /* ignore */ } ws = null; }
  return api;
}
