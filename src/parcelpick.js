// M4 delivery: three parcels with their own pickup and drop spot, drawn anew for every run.
// The world lists the candidates in config.mission.spotPool = { pickups, drops, minLeg, maxLeg }; withPickedParcels()
// draws the run's parcels and leaves the pool out. The gateway does the same in Python (backend/app/parcelpick.py),
// so the config stored with the run is the one that is scored. Parcels are flown one after another (one gripper):
// pickup 1 -> drop 1 -> pickup 2 -> drop 2 -> pickup 3 -> drop 3.
export const PARCELS = 3;

const copySpot = ({ id, name, x, z, r, y }) => (y === undefined ? { id, name, x, z, r } : { id, name, x, z, r, y });

// rnd(): a number in [0, 1). Pickups: a shuffled depot list (a new depot for every parcel while there are enough).
// Drops: never the same place twice, the leg pickup -> drop between minLeg and maxLeg metres when possible.
export function pickParcels(pool, rnd = Math.random, n = PARCELS) {
  const depots = pool.pickups.slice();
  for (let i = depots.length - 1; i > 0; i--) {
    const j = Math.floor(rnd() * (i + 1));
    [depots[i], depots[j]] = [depots[j], depots[i]];
  }
  const used = new Set(), parcels = [];
  for (let k = 0; k < n; k++) {
    const p = depots[k % depots.length];
    const free = pool.drops.filter((d) => !used.has(d.id));
    const fit = free.filter((d) => { const l = Math.hypot(d.x - p.x, d.z - p.z); return l >= pool.minLeg && l <= pool.maxLeg; });
    const list = fit.length ? fit : free;
    const d = list[Math.min(list.length - 1, Math.floor(rnd() * list.length))];
    used.add(d.id);
    parcels.push({ id: k + 1, pickup: copySpot(p), drop: copySpot(d) });
  }
  return parcels;
}

// A run config with its own parcels; pickup/drop = the first parcel (older tools read those). Others unchanged.
export function withPickedParcels(config, rnd = Math.random) {
  const m = config && config.mission;
  if (!m || !m.spotPool) return config;
  const parcels = pickParcels(m.spotPool, rnd);
  const { spotPool, ...rest } = m;
  return { ...config, mission: { ...rest, parcels, pickup: { ...parcels[0].pickup }, drop: { ...parcels[0].drop } } };
}

// The parcel list of a mission: the drawn parcels, or one parcel from pickup/drop (scripts, tests, old runs).
export function parcelsOf(mission) {
  if (!mission) return [];
  if (Array.isArray(mission.parcels) && mission.parcels.length) return mission.parcels;
  return mission.pickup && mission.drop ? [{ id: 1, pickup: mission.pickup, drop: mission.drop }] : [];
}
