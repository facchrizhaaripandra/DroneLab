// AI calls through the gateway: a missing route (501) or a refusal (4xx) comes from a living AI service,
// so the HUD keeps "Server AI terhubung"; a dead or broken service turns it to "AI offline".
import test from 'node:test';
import assert from 'node:assert/strict';
import { createGateway } from '../src/gateway.js';

const json = (status, body) => ({ ok: status < 400, status, json: async () => body });
async function gatewayAnswering(answer) {
  const fetchImpl = async (url) => (url.endsWith('/health') ? json(200, { status: 'ok', ai: 'ok' }) : answer());
  const gw = createGateway('http://gw.test', { fetchImpl, WebSocketImpl: class { close() {} } });
  await gw.check();
  return gw;
}

test('decide on a service without /decide: not_supported, AI stays on', async () => {
  const gw = await gatewayAnswering(() => json(501, { error: { code: 'ai_not_supported', message: 'Layanan AI belum menyediakan /decide' } }));
  const r = await gw.decide([0, 1]);
  assert.deepEqual(r, { ok: false, reason: 'not_supported', message: 'Layanan AI belum menyediakan /decide' });
  assert.equal(gw.ai, true);
});

test('a refusal keeps its message and AI stays on', async () => {
  const gw = await gatewayAnswering(() => json(422, { error: { code: 'ambiguous_command', message: 'Sebutkan gedung yang mana' } }));
  const r = await gw.command('foto itu');
  assert.equal(r.message, 'Sebutkan gedung yang mana');
  assert.equal(gw.ai, true);
});

test('a dead or broken AI service turns the AI indicator off', async () => {
  for (const status of [503, 502]) {
    const gw = await gatewayAnswering(() => json(status, { error: { code: 'x', message: 'y' } }));
    assert.equal((await gw.command('naik')).ok, false);
    assert.equal(gw.ai, false, `HTTP ${status}`);
  }
  const lost = await gatewayAnswering(() => { throw new Error('socket hang up'); });
  await lost.detect('abc');
  assert.equal(lost.ai, false);
});
