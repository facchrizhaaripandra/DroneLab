// M3 sawah: the spray target is 1 petak or 2 neighbouring petak, picked anew for every run.
// fieldPool() builds the candidates from the petak list of scene.json (scripts/field_pool.mjs stores them in
// scenarios-data.js as mission.fieldPool). pickField() chooses one; the gateway does the same in Python
// (backend/app/fieldpick.py), so the config stored with the run is the one that is scored.
const INSET = 1; // m kept free along the bunds around the target

// Petak with something standing in it (scarecrow, tractor) are never a target. The hut stands where 4 petak meet:
// those stay eligible and the hut becomes a no-spray zone of the field.
const AVOID = /scarecrow|tractor/;

const r1 = (v) => Math.round(v * 10) / 10;

// One petak or the union of two: the inner rectangle, a whole number of dose cells wide.
function fieldOf(min, max, cell, y) {
  const x0 = min[0] + INSET, z0 = min[1] + INSET;
  const nx = Math.floor((max[0] - INSET - x0) / cell + 1e-6), nz = Math.floor((max[1] - INSET - z0) / cell + 1e-6);
  return { min: [r1(x0), r1(z0)], max: [r1(x0 + nx * cell), r1(z0 + nz * cell)], cell, y };
}

const touches = (a, b) => a.min[0] < b.max[0] && a.max[0] > b.min[0] && a.min[1] < b.max[1] && a.max[1] > b.min[1];

export function fieldPool(paddies, { noSpray = [], cell = 2, y = 0.8 } = {}) {
  const ok = paddies.filter((p) => !(p.blocked || []).some((b) => AVOID.test(b)));
  const groups = ok.map((p) => [p]);
  for (let i = 0; i < ok.length; i++) for (let j = i + 1; j < ok.length; j++) {
    const a = ok[i], b = ok[j];
    const side = (Math.abs(a.max[0] - b.min[0]) < 0.5 || Math.abs(b.max[0] - a.min[0]) < 0.5) && a.min[1] === b.min[1] && a.max[1] === b.max[1];
    const row = (Math.abs(a.max[1] - b.min[1]) < 0.5 || Math.abs(b.max[1] - a.min[1]) < 0.5) && a.min[0] === b.min[0] && a.max[0] === b.max[0];
    if (side || row) groups.push([a, b]);
  }
  return groups.map((g) => {
    const min = [Math.min(...g.map((p) => p.min[0])), Math.min(...g.map((p) => p.min[1]))];
    const max = [Math.max(...g.map((p) => p.max[0])), Math.max(...g.map((p) => p.max[1]))];
    const field = fieldOf(min, max, cell, y);
    return { paddies: g.length, field, noSpray: noSpray.filter((z) => touches(z, field)) };
  });
}

// rnd(): a number in [0, 1). One petak 60 % of the time, two petak 40 %.
export function pickField(pool, rnd = Math.random) {
  const one = pool.filter((c) => c.paddies === 1), two = pool.filter((c) => c.paddies === 2);
  const list = two.length && (!one.length || rnd() >= 0.6) ? two : one;
  return list[Math.min(list.length - 1, Math.floor(rnd() * list.length))];
}

// A run config with its own target: field and no-spray zones from the pick, the pool itself left out.
export function withPickedField(config, rnd = Math.random) {
  const m = config && config.mission;
  if (!m || !Array.isArray(m.fieldPool) || !m.fieldPool.length) return config;
  const c = pickField(m.fieldPool, rnd);
  const { fieldPool, ...rest } = m;
  return { ...config, mission: { ...rest, field: { ...c.field }, noSpray: c.noSpray.map((z) => ({ ...z })) } };
}
