// The static colliders of a world (pure JS, no Three.js). world.js builds the meshes and the
// headless runner (src/headless.js) flies against the same boxes, so both see the same walls.
import { buildingColliders, bridgeLayout } from './buildings.js';

export function worldColliders(config) {
  const real = config.realScene;
  const colliders = config.buildings.flatMap((b) => buildingColliders(b));
  for (const b of [...config.obstacles, ...(config.trees || [])]) colliders.push({ min: [b.x - b.w / 2, 0, b.z - b.d / 2], max: [b.x + b.w / 2, b.h, b.z + b.d / 2] });
  if (real) for (const c of real.colliders) colliders.push(c);
  // Solid blocks with a base height (bridge deck and piers, mountain core), `hidden` ones too.
  for (const b of config.solids || []) colliders.push({ min: [b.x - b.w / 2, b.y0, b.z - b.d / 2], max: [b.x + b.w / 2, b.y0 + b.h, b.z + b.d / 2] });
  const m = config.mission || {};
  if (m.structure && m.variant === 'jembatan' && !real) for (const c of bridgeLayout(m.structure).colliders) colliders.push(c); // peta realistis: jembatannya sudah ada di model
  return colliders;
}
