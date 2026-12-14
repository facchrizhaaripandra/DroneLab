// Mock gateway for testing the simulator without Orang 2 and Orang 3. Node 18+, no dependencies.
//   node mock-server/server.js          (port 8000, or PORT=...)
//   MOCK_AI=down node mock-server/server.js   -> /health says "ai": "down" (simulates a dead AI service)
//   MOCK_PLANNER=down node mock-server/server.js -> /api/v1/plan answers 503 planner_down
//   MOCK_DEFECTS=1 node mock-server/server.js  -> /api/v1/detect answers one defect with a kind (retak, karat in turn), v0.3
// Follows DRONELAB_SHARED.md section 5, including the WebSocket telemetry (a small hand-written RFC 6455
// server: text frames in, a "hint" back when the battery is low). Telemetry frames become 'sample' entries
// of the run log, which the scorers use (coverage, spray dose, video smoothness, safe distance).
import http from 'node:http';
import crypto from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { MISSIONS, scoreFromEvents } from '../src/missions.js';
import { inspectionReport } from '../src/scoring.js';
import { makeRunConfig } from '../src/scenarios.js';
import { withPickedField } from '../src/fieldpick.js';
import { withPickedParcels, parcelsOf } from '../src/parcelpick.js';
import { parseNatural } from '../src/nlparse.js';
import { parse as parseDsl } from '../src/dsl.js';

// ---- minimal WebSocket server side (no dependencies) ----
const WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11';
function wsSend(socket, text, opcode = 1) {
  const data = Buffer.from(text);
  const n = data.length;
  const head = n < 126 ? Buffer.from([0x80 | opcode, n]) : n < 65536 ? Buffer.from([0x80 | opcode, 126, n >> 8, n & 255]) : null;
  if (!head) return; // the mock never sends big frames
  socket.write(Buffer.concat([head, data]));
}
// Reads every complete client frame in `buf`; returns { frames: [{opcode, text}], rest }.
export function wsParse(buf) {
  const frames = [];
  let o = 0;
  while (buf.length - o >= 2) {
    const opcode = buf[o] & 15, masked = (buf[o + 1] & 128) !== 0;
    let len = buf[o + 1] & 127, p = o + 2;
    if (len === 126) { if (buf.length - p < 2) break; len = buf.readUInt16BE(p); p += 2; }
    else if (len === 127) { if (buf.length - p < 8) break; len = Number(buf.readBigUInt64BE(p)); p += 8; }
    if (buf.length - p < len + (masked ? 4 : 0)) break;
    let payload;
    if (masked) {
      const key = buf.subarray(p, p + 4); p += 4;
      payload = Buffer.alloc(len);
      for (let i = 0; i < len; i++) payload[i] = buf[p + i] ^ key[i & 3];
    } else payload = buf.subarray(p, p + len);
    frames.push({ opcode, text: payload.toString('utf8') });
    o = p + len;
  }
  return { frames, rest: buf.subarray(o) };
}

export function createMockServer({ ai = process.env.MOCK_AI !== 'down', planner = process.env.MOCK_PLANNER !== 'down', defects = process.env.MOCK_DEFECTS === '1' } = {}) {
  const runs = new Map();
  const board = [];
  let n = 0;
  const state = { ai, planner, defects, frames: 0 };

  const send = (res, code, body) => {
    res.writeHead(code, {
      'Content-Type': 'application/json',
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': 'Content-Type',
      'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
    });
    res.end(JSON.stringify({ api_version: '1', ...body }));
  };
  const err = (res, code, c, message) => send(res, code, { error: { code: c, message } });
  const readBody = (req) => new Promise((resolve) => {
    let d = '';
    req.on('data', (c) => (d += c));
    req.on('end', () => { try { resolve(JSON.parse(d || '{}')); } catch { resolve(null); } });
  });

  const server = http.createServer(async (req, res) => {
    if (req.method === 'OPTIONS') return send(res, 204, {});
    const url = new URL(req.url, 'http://x');
    const path = url.pathname;
    if (req.method === 'GET' && path === '/health') return send(res, 200, { status: 'ok', ai: state.ai ? 'ok' : 'down' });
    if (req.method === 'GET' && path === '/api/v1/missions') {
      return res.writeHead(200, { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' }),
        res.end(JSON.stringify(MISSIONS.filter((m) => m.available).map(({ id, title, par_time_s, variants }) => ({ id, title, variants: variants || ['kota'], par_time_s }))));
    }
    if (req.method === 'GET' && path === '/api/v1/leaderboard') {
      const id = url.searchParams.get('mission_id'), variant = url.searchParams.get('variant');
      const top = board.filter((b) => (!id || b.mission_id === id) && (!variant || b.variant === variant)).sort((a, b) => b.score - a.score)
        .slice(0, Number(url.searchParams.get('limit') || 10)).map((b, i) => ({ rank: i + 1, player: b.player, score: b.score }));
      return res.writeHead(200, { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' }), res.end(JSON.stringify(top));
    }
    const rep = /^\/api\/v1\/runs\/([^/]+)\/report$/.exec(path);
    if (req.method === 'GET' && rep) {
      const run = runs.get(rep[1]);
      if (!run) return err(res, 404, 'unknown_run', 'Run tidak ditemukan');
      if (run.mission_id !== 'm5_inspeksi') return err(res, 404, 'no_report', 'Laporan hanya untuk inspeksi');
      return send(res, 200, inspectionReport(run.config, run.log));
    }
    if (req.method !== 'POST') return err(res, 404, 'not_found', 'Jalur tidak ada');
    const body = await readBody(req);
    if (body === null) return err(res, 400, 'bad_json', 'Body bukan JSON');

    if (path === '/api/v1/runs') {
      if (!MISSIONS.some((m) => m.id === body.mission_id && m.available)) return err(res, 404, 'unknown_mission', 'Misi tidak dikenal');
      const seed = 42, run_id = `r_${++n}`;
      const def = MISSIONS.find((m) => m.id === body.mission_id);
      const variant = def.variants ? (def.variants.includes(body.variant) ? body.variant : def.variants[0]) : undefined;
      const config = withPickedParcels(withPickedField(makeRunConfig(body.mission_id, seed, variant))); // M3 sawah: petak acak, M4: 3 paket acak per run
      runs.set(run_id, { mission_id: body.mission_id, variant, player: body.player || 'anon', config, log: [] });
      return send(res, 200, { run_id, seed, config });
    }
    let m = /^\/api\/v1\/runs\/([^/]+)\/(events|finish)$/.exec(path);
    if (m) {
      const run = runs.get(m[1]);
      if (!run) return err(res, 404, 'unknown_run', 'Run tidak ditemukan');
      if (m[2] === 'events') { run.log.push(body); return send(res, 200, { ok: true }); }
      const result = scoreFromEvents(run.mission_id, run.config, run.log, body);
      board.push({ mission_id: run.mission_id, variant: run.variant, player: run.player, score: result.score });
      return send(res, 200, result);
    }
    if (path === '/api/v1/plan') {
      if (!state.planner) return err(res, 503, 'planner_down', 'Planner tidak aktif');
      const p = body.params || {};
      const run = p.run_id ? runs.get(p.run_id) : null;
      if (p.run_id && !run) return err(res, 404, 'unknown_run', 'Run tidak ditemukan');
      const plan = mockPlan(body.scenario, run ? run.config : makeRunConfig(body.scenario, 42, p.variant), p.progress);
      return plan ? send(res, 200, plan) : err(res, 422, 'unsupported_scenario', `Planner contoh belum mendukung ${body.scenario}`);
    }
    if (path.startsWith('/api/v1/') && ['detect', 'decide', 'command'].some((k) => path.endsWith(k)) && !state.ai) {
      return err(res, 503, 'ai_down', 'Layanan AI tidak aktif');
    }
    if (path === '/api/v1/detect') {
      if (!state.defects) return send(res, 200, { objects: [], latency_ms: 1, model: 'mock' });
      // v0.3: like role C's two stages, one defect in the middle of the frame with its kind
      const kind = state.frames++ % 2 ? 'karat' : 'retak';
      const objects = [{ label: 'defect', score: 0.8, box: [0.45, 0.45, 0.1, 0.1], world_pos: null, kind, kind_score: 0.9 }];
      return send(res, 200, { objects, latency_ms: 1, model: 'mock' });
    }
    if (path === '/api/v1/decide') return send(res, 200, { action: { yaw: 0, climb: 0, strafe: 0, forward: 0 }, policy: 'mock' });
    if (path === '/api/v1/command') {
      const local = parseNatural(body.text || '');
      if (local) return send(res, 200, local);
      // Like role C for a planned route: role B's route split in parts of at most 60 statements.
      if (/\b(rute|semprot)\b/i.test(body.text || '')) {
        const parts = [1, 2, 3].map((i) => `takeoff(5);\nspeed(4);\nspray("on");\ngoto(${4 * i}, 10, 5);\nspray("off");\nland();`);
        return send(res, 200, { script: parts[0], scripts: parts, warnings: ['mock LLM: rute contoh 3 bagian'], source: 'llm' });
      }
      // Pretend to be the LLM for anything the local parser cannot do.
      return send(res, 200, { script: 'takeoff(8);\nphoto();\nrotate(120);\nphoto();\nrotate(120);\nphoto();\nreturn_home();', warnings: ['mock LLM: jawaban contoh tetap'], source: 'llm' });
    }
    return err(res, 404, 'not_found', 'Jalur tidak ada');
  });

  // WebSocket telemetry: WS /ws/v1/runs/{run_id}
  server.on('upgrade', (req, socket) => {
    const m = /^\/ws\/v1\/runs\/([^/?]+)/.exec(req.url);
    const run = m && runs.get(m[1]);
    const key = req.headers['sec-websocket-key'];
    if (!run || !key) { socket.end('HTTP/1.1 404 Not Found\r\n\r\n'); return; }
    const accept = crypto.createHash('sha1').update(key + WS_GUID).digest('base64');
    socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
    let buf = Buffer.alloc(0), hinted = false;
    socket.on('data', (d) => {
      buf = Buffer.concat([buf, d]);
      const { frames, rest } = wsParse(buf);
      buf = rest;
      for (const f of frames) {
        if (f.opcode === 8) { socket.end(); return; }
        if (f.opcode === 9) { wsSend(socket, f.text, 10); continue; }
        if (f.opcode !== 1) continue;
        let frame;
        try { frame = JSON.parse(f.text); } catch { continue; }
        if (typeof frame.t_ms !== 'number' || !Array.isArray(frame.pos)) continue;
        run.log.push({ ...frame, type: 'sample' });
        if (!hinted && frame.battery <= 20) { hinted = true; wsSend(socket, JSON.stringify({ type: 'hint', text: 'Baterai rendah' })); }
      }
    });
    socket.on('error', () => {});
  });
  return { server, state };
}

// A stand-in for the planner (role B): a fixed pattern per mission, enough to try the editor button.
// M4: up to 50 m, then pickup and drop for every parcel in order (no detour around no-fly zones). M3: spray rows across the field at 6 m.
// M5 (v0.3): every panel from 5 m in front of it, never the defects (the gateway does not send them to B).
// progress (v0.3 replan, M4/M5): parcels or panels already done are left out, meta.method = "replan".
export const INSPECT_STANDOFF = 4; // m from the facade, inside the safe band 3-8 m
export function mockPlan(scenario, config, progress = null) {
  const m = config && config.mission;
  const r1 = (v) => Math.round(v * 10) / 10;
  const wps = [];
  const wp = (x, y, z, speed, action = 'fly') => wps.push({ id: wps.length, x: r1(x), y: r1(y), z: r1(z), speed, action, params: {} });
  const lines = [];
  const warnings = [];
  const replan = !!(progress && typeof progress === 'object');
  if (scenario === 'm5_inspeksi' && m && Array.isArray(m.panels)) return inspectPlan(m, replan ? progress : null);
  if (scenario === 'm4_delivery' && m && m.pickup && m.drop) {
    const cruise = 50; // above the tallest roofs of the city (45 m)
    lines.push(`takeoff(${cruise});`);
    const done = new Set(replan && Array.isArray(progress.parcels_done) ? progress.parcels_done : []);
    const legs = parcelsOf(m).filter((p) => !done.has(p.id))
      .flatMap((p, i) => (i === 0 && replan && progress.carrying ? [[p.drop, 'drop']] : [[p.pickup, 'pickup'], [p.drop, 'drop']]));
    if (replan) warnings.push(`planner contoh: rencana ulang, ${done.size} paket sudah diantar`);
    legs.forEach(([t, act], i) => {
      const low = (t.y || 0) + 2; // roof spots (helipad): 2 m above their own surface
      lines.push(`goto(${r1(t.x)}, ${r1(t.z)}, ${cruise});`, `goto(${r1(t.x)}, ${r1(t.z)}, ${r1(low)});`, `${act}();`);
      wp(t.x, cruise, t.z, 8); wp(t.x, low, t.z, 2, act === 'drop' ? 'drop' : 'hover');
      if (i < legs.length - 1) { lines.push(`goto(${r1(t.x)}, ${r1(t.z)}, ${cruise});`); wp(t.x, cruise, t.z, 3); }
    });
    warnings.push('planner contoh: rute lurus, zona larangan terbang tidak dihindari');
  } else if (scenario === 'm3_agri' && m && m.field) {
    const f = m.field, w = 4.8; // swath at 6 m (0.8 x 6)
    lines.push('takeoff(20);', `goto(${r1(f.min[0])}, ${r1(f.min[1] + w / 2)}, 20);`, 'speed(4);');
    let left = true;
    for (let z = f.min[1] + w / 2; z < f.max[1]; z += w) {
      const [a, b] = left ? [f.min[0], f.max[0]] : [f.max[0], f.min[0]];
      lines.push(`goto(${r1(a)}, ${r1(z)}, 6);`, 'spray("on");', `goto(${r1(b)}, ${r1(z)}, 6);`, 'spray("off");');
      wp(a, 6, z, 4); wp(b, 6, z, 4, 'spray');
      left = !left;
    }
    lines.push('speed(8);', 'goto(0, 0, 20);', 'land();');
    warnings.push('planner contoh: zona tanpa semprot dan isi ulang tangki tidak diperhitungkan');
  } else return null;
  let length = 0;
  for (let i = 1; i < wps.length; i++) length += Math.hypot(wps[i].x - wps[i - 1].x, wps[i].y - wps[i - 1].y, wps[i].z - wps[i - 1].z);
  const out = {
    waypoints: wps,
    stats: { length_m: r1(length), est_time_s: r1(length / 4), est_energy: r1(length * 0.02), coverage_pct: scenario === 'm3_agri' ? 100 : 0, compute_ms: 1 },
    script: lines.join('\n'),
    warnings,
    meta: { planner: 'mock', model_version: null, seed: 42, ...(replan ? { method: 'replan' } : {}) },
  };
  if (lines.length > 60) { // the editor runs at most 60 statements at a time
    out.scripts = [];
    for (let i = 0; i < lines.length; i += 60) out.scripts.push(lines.slice(i, i + 60).join('\n'));
  }
  return out;
}

// M5: one block per panel. The drone flies to the ring in front of the panel, then straight in to 4 m:
// goto() turns the drone toward its target while it is more than 3 m away, so it arrives facing the facade.
// Low panels (bridges): the ring is flown at TRANSIT_Y at least, then the drone descends straight down at the
// viewpoint (the heading stays) to PHOTO_Y and tilts the camera down. The planner does not get the 3D map, and
// the banks at the ends of a bridge have frames, posts and trees up to about 11 m (17.5 m away from the ring).
// Between panels it stays on a ring 7.5 m around the structure (corners included), so it never cuts
// through it: panels are visited in angle order around the structure, starting from the side of H.
const RING = INSPECT_STANDOFF + 3.5; // m from the facade, still inside the safe band
const TRANSIT_Y = 12; // m, lowest height for moving between panels (bridge banks: trees and frames up to 11.1 m)
const PHOTO_Y = 6; // m, lowest photo height: a panel at -1 m is then about 8 m away, inside mark range 10 m
function inspectPlan(m, progress) {
  const r1 = (v) => Math.round(v * 10) / 10;
  const done = new Set(progress && Array.isArray(progress.panels_done) ? progress.panels_done : []);
  const s = m.structure || { x: 0, z: 0, w: 0, d: 0 };
  const TAU = 2 * Math.PI;
  const angleOf = (x, z) => Math.atan2(z - s.z, x - s.x);
  let from = progress && Array.isArray(progress.pos) ? progress.pos : [0, 0, 0]; // H, or the drone on a replan
  // A replan may start inside the ring (at a viewpoint 4 m from the facade): first straight out to the ring,
  // across the nearest side, never over the structure (bridges carry frames up to 17.5 m above the deck).
  const ox = from[0] - s.x, oz = from[2] - s.z, inX = s.w / 2 + RING - Math.abs(ox), inZ = s.d / 2 + RING - Math.abs(oz);
  const out = progress && inX > 0 && inZ > 0
    ? (inX < inZ ? [s.x + Math.sign(ox || 1) * (s.w / 2 + RING), from[2]] : [from[0], s.z + Math.sign(oz || 1) * (s.d / 2 + RING)])
    : null;
  if (out) from = [out[0], 0, out[1]];
  const start = angleOf(from[0], from[2]);
  const turn = (a) => ((a - start) % TAU + TAU) % TAU; // 0..2pi after H, counter-clockwise in x/z
  const hx = s.w / 2 + RING, hz = s.d / 2 + RING;
  const corners = [[1, 1], [-1, 1], [-1, -1], [1, -1]].map(([sx, sz]) => {
    const x = s.x + sx * hx, z = s.z + sz * hz;
    return { x: r1(x), z: r1(z), t: turn(angleOf(x, z)) };
  }).flatMap((c) => [c, { ...c, t: c.t + TAU }]); // a second lap: home may lie behind the start
  const stops = m.panels.filter((p) => !done.has(p.id)).map((p) => {
    const at = (d) => [r1(p.x + p.nx * d), r1(p.z + p.nz * d)];
    const [fx, fz] = at(RING);
    return { p, fx, fz, y: Math.max(2, r1(p.y)), t: turn(angleOf(fx, fz)) };
  }).sort((a, b) => a.t - b.t || a.y - b.y);
  const blocks = [[`takeoff(${TRANSIT_Y});`]]; // also on a replan: climbs straight up where the drone is, before moving
  if (out) blocks[0].push(`goto(${r1(out[0])}, ${r1(out[1])}, ${TRANSIT_Y});`);
  const wps = [];
  let t = 0, y = TRANSIT_Y;
  const high = (h) => Math.max(h, TRANSIT_Y);
  const around = (to) => { // ring corners passed when going from angle t to angle `to`
    const out = corners.filter((c) => c.t > t && c.t < to).sort((a, b) => a.t - b.t).map((c) => `goto(${c.x}, ${c.z}, ${y});`);
    t = to;
    return out;
  };
  for (const st of stops) {
    const { p } = st;
    const vx = r1(p.x + p.nx * INSPECT_STANDOFF), vz = r1(p.z + p.nz * INSPECT_STANDOFF);
    const path = around(st.t);
    y = high(st.y);
    const py = Math.max(st.y, PHOTO_Y);
    const tilt = Math.round(-Math.atan2(py - st.y, INSPECT_STANDOFF) * 180 / Math.PI); // 0 at panel height
    const down = py < y ? [`goto(${vx}, ${vz}, ${py});`] : [], up = down.length ? [`goto(${vx}, ${vz}, ${y});`] : [];
    blocks.push([...path, `goto(${st.fx}, ${st.fz}, ${y});`, `goto(${vx}, ${vz}, ${y});`, ...down, `look(${tilt});`, 'hover(1);', 'photo();',
      'if (detect("defect")) { mark(); }', ...up, `goto(${st.fx}, ${st.fz}, ${y});`]);
    wps.push({ id: wps.length, x: vx, y: py, z: vz, speed: 2, action: 'capture', params: { panel: p.id } });
  }
  const home = turn(angleOf(0, 0));
  blocks.push([...around(home > t ? home : home + TAU), 'return_home();']); // around to the side of H, then home
  // parts of at most 60 statements, never cutting a panel block
  const scripts = [];
  let cur = [];
  for (const b of blocks) {
    if (cur.length && parseDsl([...cur, ...b].join('\n')).count > 60) { scripts.push(cur.join('\n')); cur = []; }
    cur.push(...b);
  }
  if (cur.length) scripts.push(cur.join('\n'));
  let length = 0;
  for (let i = 1; i < wps.length; i++) length += Math.hypot(wps[i].x - wps[i - 1].x, wps[i].y - wps[i - 1].y, wps[i].z - wps[i - 1].z);
  const warnings = ['planner contoh: titik pandang 4 m di depan tiap panel, berkeliling di cincin 7,5 m dari struktur (transit minimal 12 m); bangunan lain tidak dihindari'];
  if (progress) warnings.push(`planner contoh: rencana ulang, ${done.size} panel sudah terfoto`);
  return {
    waypoints: wps,
    stats: { length_m: r1(length), est_time_s: r1(length / 3 + wps.length * 4), est_energy: r1(length * 0.02), coverage_pct: 100, compute_ms: 1 },
    script: scripts[0],
    ...(scripts.length > 1 ? { scripts } : {}),
    warnings,
    meta: { planner: 'mock', model_version: null, seed: 42, method: progress ? 'replan' : 'inspect' },
  };
}

// Started directly (not imported by a test). pathToFileURL-style compare also works on Windows paths.
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.PORT || 8000);
  const { server, state } = createMockServer();
  server.listen(port, () => console.log(`Mock gateway on http://localhost:${port} (AI ${state.ai ? 'ok' : 'down'})`));
}
