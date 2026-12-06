import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import path from 'node:path';
import { services, pythonOf, portInUse, health, PORTS } from '../scripts/dev-all.mjs';

const ROOT = path.resolve('/repo');
const win = process.platform === 'win32';
const venvPy = (dir) => path.join(ROOT, dir, '.venv', win ? 'Scripts' : 'bin', win ? 'python.exe' : 'python');

test('dev-all: every service on its own port, gateway pointed at planner and AI', () => {
  const all = new Set([ROOT, ...['backend', 'planning', 'llm'].flatMap((d) => [path.join(ROOT, d), venvPy(d)]),
    path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')]);
  const list = services(ROOT, (p) => all.has(p));
  assert.deepEqual(list.map((s) => [s.name, s.port]), [['gateway', 8000], ['planner', 8001], ['ai', 8002], ['vite', 5173]]);
  assert.ok(list.every((s) => !s.missing), JSON.stringify(list.map((s) => s.missing)));
  const gw = list[0];
  assert.equal(gw.env.PLANNER_URL, `http://127.0.0.1:${PORTS.planner}`);
  assert.equal(gw.env.DETECTOR_URL, `http://127.0.0.1:${PORTS.ai}`);
  assert.equal(gw.command, venvPy('backend'));
  const ai = list[2];
  assert.equal(ai.env.DRONELAB_WORLDS, path.join(ROOT, 'backend', 'worlds'));
  assert.equal(ai.env.DRONELAB_SCENES, path.join(ROOT, 'public', 'scenes'));
  assert.ok(list[3].args.includes('--strictPort'));
});

test('dev-all: each service runs its own program from its own folder on its own port', () => {
  const by = Object.fromEntries(services(ROOT, () => true).map((s) => [s.name, s]));
  const cmd = (name) => by[name].args.join(' ');
  const folder = (name) => path.relative(ROOT, by[name].cwd);
  assert.equal(folder('gateway'), 'backend');
  assert.match(cmd('gateway'), /^-m uvicorn app\.main:app .*--port 8000$/);
  assert.equal(folder('planner'), 'planning');
  assert.match(cmd('planner'), /^-m dronelab_planner\.integration\.server .*--port 8001$/);
  assert.equal(folder('ai'), 'llm');
  assert.match(cmd('ai'), /^-m uvicorn main:app .*--port 8002$/);
  assert.equal(folder('vite'), '');
  assert.match(cmd('vite'), /vite\.js --port 5173 --strictPort$/);
  // no two services on one port
  const ports = Object.values(by).map((s) => s.args[s.args.indexOf('--port') + 1]);
  assert.equal(new Set(ports).size, ports.length, ports.join(' '));
});

test('dev-all: a missing folder or environment is reported, not started', () => {
  const have = new Set([ROOT, path.join(ROOT, 'backend'), path.join(ROOT, 'llm'), venvPy('llm')]);
  const list = services(ROOT, (p) => have.has(p));
  const by = Object.fromEntries(list.map((s) => [s.name, s]));
  assert.match(by.planner.missing, /planning\/ belum ada/);
  assert.match(by.gateway.missing, /--setup/);
  assert.equal(by.ai.missing, undefined);
  assert.match(by.vite.missing, /npm/);
});

test('pythonOf prefers .venv over venv, and finds neither when absent', () => {
  const dir = path.join(ROOT, 'llm');
  const v = path.join(dir, 'venv', win ? 'Scripts' : 'bin', win ? 'python.exe' : 'python');
  assert.equal(pythonOf(dir, (p) => p === v), v);
  assert.equal(pythonOf(dir, () => false), null);
});

test('portInUse and health see a live server, and a closed port as free', async () => {
  const server = http.createServer((req, res) => { res.setHeader('Content-Type', 'application/json'); res.end('{"ok":true}'); });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const { port } = server.address();
  try {
    assert.equal(await portInUse(port), true);
    const h = await health(`http://127.0.0.1:${port}/health`);
    assert.equal(h.ok, true);
    assert.equal(h.detail, '{"ok":true}');
  } finally { await new Promise((r) => server.close(r)); }
  assert.equal(await portInUse(port), false);
  assert.deepEqual(await health(`http://127.0.0.1:${port}/health`, 500), { ok: false, status: 0, detail: '' });
});
