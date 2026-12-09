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

// ---- Countdowns: one per leg (to the pickup, then pickup -> drop), separate for every parcel ----
export const LEG_SPEED = 5;     // m/s the limit assumes
export const LEG_EXTRA_S = 35;  // s on top: climb to a safe height, descend, gripper
export const HOT_S = 10;        // s: the countdown turns red

export const legLimitS = (from, to) => Math.ceil(Math.hypot(to.x - from.x, to.z - from.z) / LEG_SPEED + LEG_EXTRA_S);

// The legs in order: to pickup k (from the pad H, then from the previous drop), then to drop k.
export function legsOf(mission) {
  const out = [];
  let from = { x: 0, z: 0 };
  for (const p of parcelsOf(mission)) {
    out.push({ parcel: p.id, kind: 'pickup', to: p.pickup, limit_s: legLimitS(from, p.pickup) });
    out.push({ parcel: p.id, kind: 'drop', to: p.drop, limit_s: legLimitS(p.pickup, p.drop) });
    from = p.drop;
  }
  return out;
}

// How long each leg took, from the event log. A leg starts at takeoff or at the previous pickup/drop and ends at its
// own event (matched by parcel id; logs without ids: the n-th event of that kind). Unfinished legs: dur_s null.
export function legTimes(legs, log) {
  const take = log.find((e) => e.type === 'takeoff');
  let start = take ? take.t_ms : 0;
  const seen = { pickup: 0, drop: 0 };
  return legs.map((leg) => {
    if (start === null) return { ...leg, dur_s: null };
    const n = seen[leg.kind]++;
    const list = log.filter((e) => e.type === leg.kind);
    const e = list.find((x) => x.parcel === leg.parcel) || (list[n] && list[n].parcel === undefined ? list[n] : null);
    if (!e) { start = null; return { ...leg, dur_s: null }; }
    const dur = (e.t_ms - start) / 1000;
    start = e.t_ms;
    return { ...leg, dur_s: dur };
  });
}

// Points of one leg (0..1): on time 0.8 plus up to 0.2 for the time left; late at most 0.6, down to 0 when it
// took twice its limit; not reached 0.
export function legFactor(dur, limit) {
  if (dur === null || dur === undefined) return 0;
  if (dur <= limit) return 0.8 + 0.2 * (limit - dur) / limit;
  return 0.6 * Math.max(0, 1 - (dur - limit) / limit);
}
