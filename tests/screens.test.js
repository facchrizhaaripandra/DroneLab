import test from 'node:test';
import assert from 'node:assert/strict';
import { moveFocus } from '../src/ui.js';
import { mainMenuSpec, missionSpec, resultSpec, pauseSpec } from '../src/screens.js';
import { PLAYABLE, getMission } from '../src/missions.js';
import { scenarioFor } from '../src/scenarios.js';

const noop = () => {};

test('moveFocus skips disabled items and wraps around', () => {
  const items = [{}, { enabled: false }, {}, { enabled: false }];
  assert.equal(moveFocus(items, 0, 1), 2);
  assert.equal(moveFocus(items, 2, 1), 0);
  assert.equal(moveFocus(items, 0, -1), 2);
  assert.equal(moveFocus([{ enabled: false }], 0, 1), 0);
});

test('main menu has the six spec entries; all entries are enabled', () => {
  const s = mainMenuSpec({ missions: noop, freeroam: noop, scenes: noop, editor: noop, settings: noop, help: noop });
  assert.deepEqual(s.items.map((i) => i.label), ['Misi', 'Freeroam', 'Peta realistis', 'Editor perintah', 'Pengaturan', 'Bantuan']);
  assert.ok(s.items.every((i) => i.enabled !== false));
});

test('mission list: only spraying, delivery and inspection, all on realistic maps', () => {
  const started = [];
  const s = missionSpec(PLAYABLE, 'stub', { start: (m, v) => started.push([m.id, v]), back: noop });
  assert.deepEqual(s.items.map((i) => i.label), ['Penyemprotan air di sawah', 'Pengantaran barang', 'Inspeksi bangunan: gedung', 'Inspeksi bangunan: jembatan', 'Kembali']);
  s.items.slice(0, -1).forEach((i) => i.action());
  assert.deepEqual(started, [['m3_agri', 'sawah'], ['m4_delivery', 'kota'], ['m5_inspeksi', 'gedung'], ['m5_inspeksi', 'jembatan']]);
  for (const [id, v] of started) {
    assert.ok(getMission(id).variants.includes(v), `${id} ${v} is in the catalog`);
    assert.ok(scenarioFor(id, v)?.scene, `${id} ${v} flies on a realistic map`);
  }
  assert.match(s.subtitle, /lokal/);
  assert.match(missionSpec(PLAYABLE, 'online', { start: noop, back: noop }).subtitle, /resmi/);
});

test('result screen shows the breakdown, labels provisional vs official, and escapes text', () => {
  const res = { score: 78, grade: 'silver', breakdown: [{ name: '<b>x</b>', points: 10, max: 20, note: 'a & b' }] };
  const local = resultSpec(getMission('m4_delivery'), 'completed', res, false, { retry: noop, missions: noop, main: noop });
  assert.match(local.body, /sementara/);
  assert.ok(!local.body.includes('<b>x</b>'));
  assert.match(local.body, /&lt;b&gt;/);
  assert.match(resultSpec(getMission('m4_delivery'), 'completed', res, true, {}).body, /resmi/);
  assert.match(resultSpec(getMission('m4_delivery'), 'completed', null, false, {}).body, /tidak tersedia/);
  assert.equal(pauseSpec({ resume: noop, retry: noop, main: noop }).items.length, 3);
});

test('pause menu offers the settings while the game is paused', () => {
  const noop = () => {};
  let opened = false;
  const s = pauseSpec({ resume: noop, retry: noop, main: noop, settings: () => { opened = true; } });
  assert.deepEqual(s.items.map((i) => i.label), ['Lanjut', 'Ulangi', 'Pengaturan', 'Menu utama']);
  s.items[2].action();
  assert.equal(opened, true);
});
