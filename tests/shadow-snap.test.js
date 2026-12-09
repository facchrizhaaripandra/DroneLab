import test from 'node:test';
import assert from 'node:assert/strict';
import { snapToTexels } from '../src/world.js';

const norm = (v) => { const l = Math.hypot(...v); return v.map((x) => x / l); };
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

test('shadow center snaps to whole texels across the light and moves only across it', () => {
  const dir = norm([-0.5, 0.72, 0.42]), texel = 90 / 2048;
  const r = norm([dir[2], 0, -dir[0]]);
  const u = [dir[1] * r[2], dir[2] * r[0] - dir[0] * r[2], -dir[1] * r[0]];
  for (const p of [[12.3456, 4.2, -7.89], [-140.01, 0.17, 33.3], [0.02, 0, 0.03]]) {
    const c = snapToTexels(...p, dir, texel);
    const d = [c[0] - p[0], c[1] - p[1], c[2] - p[2]];
    assert.ok(Math.abs(dot(d, dir)) < 1e-9, 'no shift along the light');
    assert.ok(Math.hypot(...d) <= texel, 'never more than one texel away');
    for (const axis of [r, u]) {
      const k = dot(c, axis) / texel;
      assert.ok(Math.abs(k - Math.round(k)) < 1e-6, 'whole texels on both shadow-map axes');
    }
  }
});

test('a drone moving less than half a texel keeps the same shadow center (no shimmer)', () => {
  const dir = norm([0.3, 0.8, -0.5]), texel = 0.05;
  const r = norm([dir[2], 0, -dir[0]]);
  const u = [dir[1] * r[2], dir[2] * r[0] - dir[0] * r[2], -dir[1] * r[0]];
  const a = snapToTexels(10, 0, 10, dir, texel);
  const q = a.map((v, i) => v + 0.2 * texel * r[i] - 0.3 * texel * u[i]);
  const b = snapToTexels(...q, dir, texel);
  assert.deepEqual(b.map((v) => v.toFixed(9)), a.map((v) => v.toFixed(9)));
});
