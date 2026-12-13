// Detektor peran C dari simulator (src/detector.js): pose kamera, kotak, baris log, satu permintaan sekaligus,
// dan badan POST /api/v1/detect yang dikirim gateway.js.
import test from 'node:test';
import assert from 'node:assert/strict';
import { effectiveFov, detectPose, detectBoxes, detectLine, createDetectGate } from '../src/detector.js';
import { createGateway } from '../src/gateway.js';
import { CAM } from '../src/camera-model.js';

test('effective FOV: 70 degrees at 1x, narrower with zoom, bad zoom counts as 1x', () => {
  assert.equal(effectiveFov(1), CAM.vfov);
  assert.equal(effectiveFov(2), 38.59); // 2 atan(tan 35° / 2)
  assert.ok(effectiveFov(6) < effectiveFov(4));
  assert.equal(effectiveFov(0), CAM.vfov);
  assert.equal(effectiveFov(NaN), CAM.vfov);
});

test('camera pose in the contract shape, rounded', () => {
  const p = detectPose([1.23456, 20, -3.00049], [0, 0.7071067, 0, 0.7071068], 1);
  assert.deepEqual(p, { pos: [1.235, 20, -3], quat: [0, 0.70711, 0, 0.70711], fov: 70 });
});

test('boxes: percent of the frame, clipped, broken ones dropped, best score first', () => {
  const r = {
    ok: true,
    objects: [
      { label: 'person', score: 0.5, box: [0.1, 0.2, 0.3, 0.4] },
      { label: 'defect', score: 0.9, box: [0.9, -0.1, 0.3, 0.2] }, // sticks out right and top
      { label: 'x', score: 0.8, box: [0.1, 0.1, 0, 0.2] },        // no width
      { label: 'y', score: 0.8, box: [0.1, 0.1] },                // not a box
      { label: 'z', score: 0.8, box: [0.1, 0.1, NaN, 0.2] },
    ],
  };
  const b = detectBoxes(r);
  assert.deepEqual(b.map((x) => x.label), ['defect', 'person']);
  const near = (a, e) => assert.ok(Math.abs(a - e) < 1e-9, `${a} != ${e}`);
  near(b[0].left, 90); near(b[0].top, 0); near(b[0].width, 10); near(b[0].height, 10);
  near(b[1].left, 10); near(b[1].top, 20); near(b[1].width, 30); near(b[1].height, 40);
  assert.deepEqual(detectBoxes({ ok: false, reason: 'error' }), []);
  assert.deepEqual(detectBoxes(null), []);
});

test('log line: objects with model and latency, none, and each failure', () => {
  const ok = detectLine({ ok: true, model: 'dronelab_v1.onnx', latency_ms: 84.6, objects: [
    { label: 'person', score: 0.912, box: [0, 0, 0.1, 0.1] }, { label: 'defect', score: 0.62, box: [0.5, 0.5, 0.1, 0.1] }] });
  assert.deepEqual(ok, { text: 'Detektor (dronelab_v1.onnx, 85 ms): person 91%, defect 62%', kind: 'ok' });
  assert.deepEqual(detectLine({ ok: true, model: 'mock', latency_ms: 1, objects: [] }), { text: 'Detektor (mock, 1 ms): tidak ada objek', kind: 'info' });
  const many = detectLine({ ok: true, objects: Array.from({ length: 8 }, (_, i) => ({ label: 'person', score: 0.5, box: [0, 0, 0.1, 0.1] })) });
  assert.match(many.text, /^Detektor: (person 50%, ){5}person 50% \(\+2 lagi\)$/);
  assert.equal(detectLine({ ok: false, reason: 'offline', message: 'x' }), null);
  assert.equal(detectLine({ ok: false, reason: 'ai_down', message: 'x' }).kind, 'warn');
  assert.equal(detectLine({ ok: false, reason: 'not_supported', message: 'YOLO belum dikonfigurasi' }).text, 'Detektor belum tersedia di layanan AI: YOLO belum dikonfigurasi');
  assert.deepEqual(detectLine({ ok: false, reason: 'error', message: 'HTTP 413' }), { text: 'Detektor gagal: HTTP 413', kind: 'error' });
});

test('gate: one request at a time, the same failure is logged once until a success', () => {
  const g = createDetectGate();
  assert.equal(g.begin(), true);
  assert.equal(g.busy, true);
  assert.equal(g.begin(), false); // a second photo while waiting is not sent
  const down = { ok: false, reason: 'ai_down', message: 'x' };
  assert.equal(g.end(down).text, 'Detektor: server AI offline');
  assert.equal(g.busy, false);
  g.begin();
  assert.equal(g.end(down), null); // same failure again: quiet
  g.begin();
  assert.equal(g.end({ ok: true, objects: [] }).kind, 'info');
  g.begin();
  assert.equal(g.end(down).text, 'Detektor: server AI offline'); // after a success it is news again
});

test('gateway sends image, mode and camera_pose to /api/v1/detect', async () => {
  const sent = [];
  const fetchImpl = async (url, opts) => {
    if (url.endsWith('/health')) return { ok: true, status: 200, json: async () => ({ status: 'ok', ai: 'ok' }) };
    sent.push({ url, body: JSON.parse(opts.body) });
    return { ok: true, status: 200, json: async () => ({ objects: [], latency_ms: 3, model: 'm' }) };
  };
  const gw = createGateway('http://gw.test', { fetchImpl, WebSocketImpl: class { close() {} } });
  await gw.check();
  const pose = detectPose([0, 10, 0], [0, 0, 0, 1], 2);
  const r = await gw.detect('QUJD', 'thermal', pose);
  assert.equal(r.ok, true);
  assert.deepEqual(sent[0], { url: 'http://gw.test/api/v1/detect', body: { image: 'QUJD', mode: 'thermal', camera_pose: pose } });
  await gw.detect('QUJD'); // without a pose the field is left out (contract: optional)
  assert.deepEqual(sent[1].body, { image: 'QUJD', mode: 'normal' });
});
