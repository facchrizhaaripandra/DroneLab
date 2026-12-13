import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { CLASSES, datasetObjects, labelFrame, yoloLines, planDataset, poseFor, makeZip, crc32, SEED_BASE, WORLD_VARIANTS,
  FROZEN, DEFECT_KINDS, worldGroup, splitOfGroups, planHash, datasetReadme, occluders, inSight, shotClass } from '../src/dataset.js';
import { smokeBlocks } from '../src/vision.js';
import { makeMissionConfig } from '../src/worldconfig.js';

test('labelFrame: an object ahead gets a centered box, behind or too small gets none', () => {
  const c = makeMissionConfig('m1_sar', 42, 'hutan');
  const v = c.mission.victims[0];
  const objs = datasetObjects(c);
  const pose = { pos: [v.x, 6, v.z + 12], yaw: 0, pitch: -25 };
  const lab = labelFrame(pose, objs).filter((l) => l.cls === 'person' && l.id === v.id);
  assert.equal(lab.length, 1);
  const [cx, cy, w, h] = lab[0].box;
  assert.ok(cx > 0.4 && cx < 0.6 && cy > 0.35 && cy < 0.8 && w > 0 && h > w, JSON.stringify(lab[0]));
  assert.equal(labelFrame({ ...pose, yaw: 180 }, objs).filter((l) => l.id === v.id && l.cls === 'person').length, 0);
  assert.equal(labelFrame({ pos: [v.x, 6, v.z + 300], yaw: 0, pitch: -3 }, objs).filter((l) => l.cls === 'person').length, 0);
  // a blocked object (smoke in normal mode) is dropped
  assert.equal(labelFrame(pose, objs, { blocked: (o) => o.label === 'person' }).filter((l) => l.cls === 'person').length, 0);
  assert.ok(lab[0].box.every((x) => x >= 0 && x <= 1));
});

test('yolo lines use the class index and 4 normalized numbers', () => {
  const t = yoloLines([{ cls: 'fire', box: [0.5, 0.5, 0.1, 0.2] }, { cls: 'person', box: [0.1, 0.2, 0.03, 0.04] }]);
  assert.equal(t, '1 0.5 0.5 0.1 0.2\n0 0.1 0.2 0.03 0.04');
  assert.equal(CLASSES.length, 9);
});

test('plan: deterministic, exact image count, 70/20/10 split by world seed, test seeds never used for training', () => {
  const a = planDataset({ count: 1000, seed: 3 });
  assert.deepEqual(a, planDataset({ count: 1000, seed: 3 }));
  assert.notDeepEqual(a, planDataset({ count: 1000, seed: 4 }));
  assert.equal(a.reduce((s, w) => s + w.shots.length, 0), 1000);
  const n = (sp) => a.filter((w) => w.split === sp).length / a.length;
  assert.ok(Math.abs(n('train') - 0.7) < 0.1 && Math.abs(n('val') - 0.2) < 0.1 && Math.abs(n('test') - 0.1) < 0.07, `${n('train')} ${n('val')} ${n('test')}`);
  const seeds = (sp) => new Set(a.filter((w) => w.split === sp).map((w) => w.seed));
  for (const s of seeds('test')) assert.ok(!seeds('train').has(s) && !seeds('val').has(s));
  for (const w of a) assert.ok(w.seed >= SEED_BASE[w.split] && w.seed < SEED_BASE[w.split] + 500);
  assert.equal(new Set(a.map((w) => `${w.mission}/${w.variant}`)).size, WORLD_VARIANTS.length);
  assert.ok(a.some((w) => w.shots.some((s) => s.thermal)));
});

test('poseFor looks at the object, and every class gets labeled somewhere in a small dataset', () => {
  const plan = planDataset({ count: 160, perWorld: 8, seed: 11 });
  const seen = new Set();
  let frames = 0, nonEmpty = 0;
  for (const w of plan) {
    const cfg = makeMissionConfig(w.mission, w.seed, w.variant);
    const objs = datasetObjects(cfg);
    for (const [i, shot] of w.shots.entries()) {
      const target = objs[(shot.k + i) % objs.length];
      const pose = poseFor(target, shot);
      assert.ok(Math.abs(pose.pos[0]) <= 98 && Math.abs(pose.pos[2]) <= 98 && pose.pos[1] >= 1.5);
      const lab = labelFrame(pose, objs);
      frames++; if (lab.length) nonEmpty++;
      for (const l of lab) seen.add(l.cls);
    }
  }
  assert.ok(nonEmpty / frames > 0.5, `${nonEmpty}/${frames} frames have labels`);
  for (const k of ['person', 'fire', 'landmark', 'defect', 'building', 'obstacle', 'target', 'dropzone']) assert.ok(seen.has(k), `class ${k} never labeled (saw ${[...seen]})`);
});

test('zip: valid archive (own reader, CRC check, and python zipfile when available)', () => {
  const files = [{ name: 'labels/a.txt', data: '0 0.5 0.5 0.1 0.1\n' }, { name: 'images/a.jpg', data: Uint8Array.from({ length: 5000 }, (_, i) => (i * 7) & 255) }, { name: 'classes.txt', data: CLASSES.join('\n') }];
  const zip = makeZip(files);
  // read the central directory
  const dv = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
  const end = zip.length - 22;
  assert.equal(dv.getUint32(end, true), 0x06054b50);
  const n = dv.getUint16(end + 10, true);
  assert.equal(n, 3);
  let p = dv.getUint32(end + 16, true);
  const dec = new TextDecoder();
  for (let i = 0; i < n; i++) {
    assert.equal(dv.getUint32(p, true), 0x02014b50);
    const crc = dv.getUint32(p + 16, true), size = dv.getUint32(p + 24, true), nl = dv.getUint16(p + 28, true), off = dv.getUint32(p + 42, true);
    const name = dec.decode(zip.subarray(p + 46, p + 46 + nl));
    assert.equal(name, files[i].name);
    const lnl = dv.getUint16(off + 26, true);
    const data = zip.subarray(off + 30 + lnl, off + 30 + lnl + size);
    assert.equal(crc32(data), crc);
    assert.deepEqual(Buffer.from(data), Buffer.from(typeof files[i].data === 'string' ? new TextEncoder().encode(files[i].data) : files[i].data));
    p += 46 + nl;
  }
  const tmp = path.join(os.tmpdir(), `dl-${process.pid}.zip`);
  fs.writeFileSync(tmp, zip);
  // A real Python, if there is one: on Windows "python3" may be the Microsoft Store stub, which fails without ENOENT.
  const works = (cmd) => { try { execFileSync(cmd, ['-c', 'import zipfile'], { stdio: 'ignore' }); return true; } catch { return false; } };
  const py = ['python3', 'python'].find(works);
  if (py) execFileSync(py, ['-c', 'import zipfile,sys; z=zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None; assert len(z.namelist())==3', tmp]);
  // no python here: the reader above is enough
  fs.unlinkSync(tmp);
  assert.equal(crc32(new TextEncoder().encode('123456789')), 0xcbf43926); // the standard CRC-32 check value
});

// ---- A11: the frozen dataset for role C ----

test('frozen dataset: the same plan every time, and every building in one split only', () => {
  const plan = planDataset({ count: FROZEN.count, perWorld: FROZEN.perWorld, seed: FROZEN.seed });
  assert.equal(planHash(plan), planHash(planDataset({ count: FROZEN.count, perWorld: FROZEN.perWorld, seed: FROZEN.seed })));
  assert.equal(plan.reduce((s, w) => s + w.shots.length, 0), FROZEN.count);
  const groups = splitOfGroups(plan);
  for (const w of plan) assert.equal(groups[worldGroup(w)], w.split);
  const bySplit = (s) => new Set(plan.filter((w) => w.split === s).map(worldGroup));
  for (const g of bySplit('test')) assert.ok(!bySplit('train').has(g) && !bySplit('val').has(g), g);
  for (const s of ['train', 'val', 'test']) assert.ok(bySplit(s).size > 0, s);
  // M5 buildings and bridges are in the test split too, so C can measure defects on unseen structures
  assert.ok(plan.some((w) => w.split === 'test' && w.mission === 'm5_inspeksi'));
  assert.throws(() => splitOfGroups([{ mission: 'm', seed: 1, split: 'train' }, { mission: 'm', seed: 1, split: 'test' }]), /gedung/);
});

test('defect labels keep the YOLO class and name their kind (retak, karat)', () => {
  const c = makeMissionConfig('m5_inspeksi', 1001, 'gedung');
  const d = c.mission.defects[0];
  const objs = datasetObjects(c);
  const o = objs.find((x) => x.label === 'defect' && x.id === d.id);
  assert.equal(o.sub, d.kind);
  assert.ok(DEFECT_KINDS.includes(o.sub));
  assert.equal(objs.filter((x) => x.label !== 'defect' && 'sub' in x).length, 0);
  const n = { x: d.nx || 0, z: d.nz || 0 };
  const pose = { pos: [d.x + n.x * 6, d.y, d.z + n.z * 6], yaw: 0, pitch: 0 };
  pose.yaw = ((Math.atan2(-n.x, n.z) * 180) / Math.PI + 360) % 360; // look back at the wall
  const lab = labelFrame(pose, objs).find((l) => l.id === d.id);
  assert.ok(lab, 'defect in view');
  assert.equal(lab.cls, 'defect');
  assert.equal(lab.sub, d.kind);
  assert.equal(yoloLines([lab]).split(' ')[0], String(CLASSES.indexOf('defect')));
});

test('the README names the classes, the seed, the plan hash and the per-building split', () => {
  const plan = planDataset({ count: 64, perWorld: 8, seed: 7 });
  const text = datasetReadme({ version: 'v1', seed: 7, count: 64, hash: planHash(plan), groups: splitOfGroups(plan) });
  assert.match(text, /dataset v1 \(beku\)/);
  for (const [i, c] of CLASSES.entries()) assert.match(text, new RegExp(`  ${i} ${c}`));
  assert.match(text, /retak, karat/);
  assert.match(text, new RegExp(planHash(plan)));
  assert.match(text, /Satu gedung hanya ada di satu split/);
});

// ---- v2 (request C, stage 6): labels only for what the camera sees ----
const lookAt = (from, o) => {
  const dx = o.x - from[0], dz = o.z - from[2], dy = o.y - from[1];
  return { pos: from, yaw: ((Math.atan2(dx, -dz) * 180) / Math.PI + 360) % 360, pitch: (Math.atan2(dy, Math.hypot(dx, dz)) * 180) / Math.PI };
};

test('v2: a defect on the far side of the building is not labeled, the same defect seen from its side is', () => {
  const c = makeMissionConfig('m5_inspeksi', 1001, 'gedung');
  const objs = datasetObjects(c), cols = occluders(c), s = c.mission.structure;
  for (const d of c.mission.defects) {
    const o = objs.find((x) => x.label === 'defect' && x.id === d.id);
    const front = lookAt([d.x + d.nx * 10, d.y, d.z + d.nz * 10], o);
    const back = lookAt([s.x - d.nx * (s.w / 2 + 12), d.y, s.z - d.nz * (s.d / 2 + 12)], o); // opposite side
    assert.ok(inSight(cols, front.pos, o), `defect ${d.id} seen from the front`);
    assert.equal(inSight(cols, back.pos, o), false, `defect ${d.id} hidden from the back`);
    const hide = (pose) => (x) => !inSight(cols, pose.pos, x);
    assert.ok(labelFrame(front, objs, { blocked: hide(front) }).some((l) => l.id === d.id && l.cls === 'defect'));
    assert.ok(!labelFrame(back, objs, { blocked: hide(back) }).some((l) => l.id === d.id && l.cls === 'defect'));
  }
});

test('v2: a defect box on an east or west wall is thin across the wall and wide along it', () => {
  const c = makeMissionConfig('m5_inspeksi', 1001, 'gedung');
  const objs = datasetObjects(c);
  for (const d of c.mission.defects) {
    const o = objs.find((x) => x.label === 'defect' && x.id === d.id);
    const across = d.nx !== 0 ? o.half[0] : o.half[2], along = d.nx !== 0 ? o.half[2] : o.half[0];
    assert.ok(across <= 0.05 + 1e-9 && along >= 0.2, `defect ${d.id} on ${d.face}`);
  }
});

test('v2: a generic building of a random variant hides what is behind it', () => {
  const c = makeMissionConfig('m1_sar', 1003, 'gedung');
  const objs = datasetObjects(c), cols = occluders(c);
  const b = c.buildings.find((x) => x.h >= 10 && x.w >= 6 && x.d >= 6);
  assert.ok(b, 'a big building');
  const o = { label: 'obstacle', x: b.x, y: 1, z: b.z - b.d / 2 - 3, half: [0.5, 0.5, 0.5] }; // just behind its north wall
  assert.equal(inSight(cols, [b.x, 2, b.z + b.d / 2 + 15], o), false, 'through the building');
  assert.ok(inSight(cols, [b.x, 2, b.z - b.d / 2 - 15], o), 'from the open side');
  assert.ok(objs.some((x) => x.label === 'building'));
});

test('v2: the building label itself is not hidden by its own walls', () => {
  const c = makeMissionConfig('m5_inspeksi', 1001, 'gedung');
  const s = c.mission.structure, cols = occluders(c);
  const o = datasetObjects(c).find((x) => x.label === 'building' && Math.hypot(x.x - s.x, x.z - s.z) < 0.5);
  assert.ok(inSight(cols, [s.x, 10, s.z + 40], o));
});

test('v1 and v2 plans stay reproducible', () => {
  const v1 = planDataset({ count: 1200, perWorld: 8, seed: 7, unique: false });
  assert.equal(planHash(v1), '8a0ad7ef');
  assert.equal(new Set(v1.map(worldGroup)).size, v1.length - 1); // the world C found twice
  const v2 = planDataset({ count: 1200, perWorld: 8, seed: 7 });
  assert.equal(planHash(v2), 'fb14da6f');
  assert.equal(new Set(v2.map(worldGroup)).size, v2.length);
});

// ---- v3 (request C after v2): every mission in every split, rare classes aimed at ----
const frozenPlan = () => planDataset(FROZEN);

test('v3: frozen plan, every world once, a building never in two splits', () => {
  assert.equal(FROZEN.version, 'v3');
  const plan = frozenPlan();
  assert.equal(planHash(plan), 'ae8cff15');
  assert.equal(planHash(plan), planHash(frozenPlan()));
  assert.equal(plan.reduce((s, w) => s + w.shots.length, 0), FROZEN.count);
  assert.equal(new Set(plan.map(worldGroup)).size, plan.length);
  splitOfGroups(plan); // throws when a group spans two splits
});

test('v3: every world variant has at least two worlds in val and in test', () => {
  const plan = frozenPlan();
  for (const [mission, variant] of WORLD_VARIANTS) {
    const mine = plan.filter((w) => w.mission === mission && w.variant === variant);
    for (const split of ['val', 'test']) assert.ok(mine.filter((w) => w.split === split).length >= 2, `${mission} ${variant} ${split}`);
    assert.ok(mine.filter((w) => w.split === 'train').length > mine.length / 2, `${mission} ${variant} train`);
  }
});

test('v3: defect shots look at the defect from in front, fire shots are thermal', () => {
  const plan = frozenPlan();
  const m5 = plan.filter((w) => w.mission === 'm5_inspeksi');
  for (const w of m5) assert.equal(w.shots.filter((s) => s.want === 'defect' && s.face).length, 4);
  for (const w of plan.filter((x) => x.mission === 'm1_sar')) assert.ok(w.shots.filter((s) => s.want === 'fire').every((s) => s.thermal));
  assert.ok(plan.filter((w) => !['m5_inspeksi', 'm1_sar'].includes(w.mission)).every((w) => w.shots.every((s) => !s.want)));
  const w = m5[0], objs = datasetObjects(makeMissionConfig(w.mission, w.seed, w.variant));
  const defects = objs.filter((o) => o.label === 'defect');
  for (const shot of w.shots.filter((s) => s.face)) {
    const o = defects[(shot.k >> 3) % defects.length];
    const p = poseFor(o, shot).pos;
    assert.ok((p[0] - o.x) * o.normal[0] + (p[2] - o.z) * o.normal[2] > 0, 'camera in front of the face');
  }
});

test('shotClass: the wanted class when the world has it, otherwise the random pick', () => {
  assert.equal(shotClass({ k: 5, want: 'defect' }, ['building', 'defect']), 'defect');
  assert.equal(shotClass({ k: 5, want: 'fire' }, ['building', 'defect']), 'defect'); // 5 % 2 = 1
  assert.equal(shotClass({ k: 4 }, ['building', 'defect']), 'building');
});

test('v3: the test split has at least 30 visible defects (both M5 variants) and fire', () => {
  const count = {};
  for (const w of frozenPlan().filter((x) => x.split === 'test')) {
    const config = makeMissionConfig(w.mission, w.seed, w.variant);
    const objs = datasetObjects(config), cols = occluders(config), classes = [...new Set(objs.map((o) => o.label))];
    for (const shot of w.shots) {
      const pool = objs.filter((o) => o.label === shotClass(shot, classes));
      const pose = poseFor(pool[(shot.k >> 3) % pool.length], shot);
      const hidden = (o) => (!shot.thermal && smokeBlocks(config, pose.pos, o)) || !inSight(cols, pose.pos, o);
      for (const l of labelFrame(pose, objs, { blocked: hidden })) {
        const key = `${l.cls} ${w.variant || ''}`;
        count[key] = (count[key] || 0) + 1;
      }
    }
  }
  const defects = (count['defect gedung'] || 0) + (count['defect jembatan'] || 0);
  assert.ok(defects >= 30, `defect ${defects}`);
  assert.ok(count['defect gedung'] >= 10 && count['defect jembatan'] >= 10, JSON.stringify(count));
  assert.ok((count['fire gedung'] || 0) + (count['fire hutan'] || 0) >= 10, JSON.stringify(count));
});
