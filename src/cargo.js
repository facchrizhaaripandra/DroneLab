// M4 visuals (concept B): a gripper under the drone, the parcel and its pallet. Visual only: the rule,
// the manoeuvre and the events are in missions.js and grab.js; this follows them every drawn frame.
import * as THREE from 'three';
import { parcelsOf } from './parcelpick.js';
import { DRONE_SCALE } from './drone.js';

const CLEARANCE = 0.166;                 // model units, ground to body centre (as in drone.js)
const PLATE_Y = -0.052, PIVOT = 0.088;   // gripper plate and claw hinges, model units
const ARM = 0.105, OPEN_RAD = 0.6;
export const PARCEL = { w: 0.26, h: 0.18, d: 0.26 }; // m, 1.5 kg box
const PALLET_H = 0.13;
// parcel bottom when held, metres above the drone's skids: its top sits right under the plate
const HELD_Y = (CLEARANCE + PLATE_Y - 0.006) * DRONE_SCALE - PARCEL.h;
const G = 9.8;

const std = (color, rough = 0.6, metal = 0) => new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });

function buildGripper() {
  const kit = new THREE.Group();
  const dark = std(0x2b2f36), orange = std(0xe0782a, 0.45), metal = std(0x9aa1aa, 0.3, 0.8);
  const add = (parent, geo, mat, x, y, z) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.castShadow = true; parent.add(m); return m; };
  add(kit, new THREE.BoxGeometry(0.15, 0.012, 0.15), dark, 0, PLATE_Y, 0);
  add(kit, new THREE.CylinderGeometry(0.02, 0.02, 0.012, 16), metal, 0, PLATE_Y - 0.01, 0); // servo hub
  const arms = [];
  const armGeo = new THREE.BoxGeometry(0.03, ARM, 0.008), footGeo = new THREE.BoxGeometry(0.03, 0.008, 0.022);
  for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
    const hinge = new THREE.Group();
    hinge.position.set(dx * PIVOT, PLATE_Y - 0.006, dz * PIVOT);
    hinge.rotation.y = Math.atan2(dx, dz); // local +z points outwards
    const arm = new THREE.Group();
    add(arm, armGeo, orange, 0, -ARM / 2, 0);
    add(arm, footGeo, dark, 0, -ARM + 0.004, -0.011); // the foot reaches under the parcel
    hinge.add(arm);
    kit.add(hinge);
    arms.push(arm);
  }
  kit.scale.setScalar(DRONE_SCALE);
  kit.position.y = CLEARANCE * DRONE_SCALE;
  kit.visible = false;
  return { kit, arms };
}

function buildParcel() {
  const g = new THREE.Group();
  const { w, h, d } = PARCEL;
  const add = (geo, mat, x, y, z) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true; g.add(m); return m; };
  add(new THREE.BoxGeometry(w, h, d), std(0xc4945c, 0.85), 0, h / 2, 0);
  const tape = std(0xd9b27a, 0.4);
  add(new THREE.BoxGeometry(0.06, 0.004, d + 0.004), tape, 0, h + 0.001, 0);
  add(new THREE.BoxGeometry(0.06, h * 0.4, 0.004), tape, 0, h * 0.8, d / 2 + 0.001);
  add(new THREE.BoxGeometry(0.1, 0.06, 0.003), std(0xf4f4f0, 0.7), -0.07, h * 0.45, d / 2 + 0.002); // shipping label
  return g;
}

function buildPallet() {
  const g = new THREE.Group(), wood = std(0xa57a4a, 0.9);
  const add = (geo, x, y, z) => { const m = new THREE.Mesh(geo, wood); m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true; g.add(m); };
  const slat = new THREE.BoxGeometry(0.9, 0.025, 0.14), runner = new THREE.BoxGeometry(0.1, PALLET_H - 0.025, 0.9);
  for (let i = -2; i <= 2; i++) add(slat, 0, PALLET_H - 0.0125, i * 0.19);
  for (const x of [-0.38, 0, 0.38]) add(runner, x, (PALLET_H - 0.025) / 2, 0);
  return g;
}

export function createCargo(scene, drone) {
  const grip = buildGripper();
  drone.group.add(grip.kit);
  const parcel = buildParcel(), pallet = buildPallet();
  parcel.visible = pallet.visible = false;
  scene.add(parcel, pallet);
  let mission = null, groundFn = null, spot = null; // spot = pickup of the parcel on the pallet
  let state = 'pallet'; // pallet | held | falling | delivered
  let fallV = 0, floorY = 0;
  let lastRun = null;
  const left = []; // delivered parcels stay where they landed until a new run
  const tmp = new THREE.Vector3(), q = new THREE.Quaternion();
  const gAt = (x, z) => (groundFn ? groundFn(x, z) : 0);

  const setClaw = (open) => { for (const a of grip.arms) a.rotation.x = open * OPEN_RAD; };
  const spotY = (p) => (p.y !== undefined ? p.y : gAt(p.x, p.z));
  const clearLeft = () => { for (const m of left.splice(0)) scene.remove(m); };
  const toPallet = (p = parcelsOf(mission)[0].pickup) => {
    spot = p;
    const g = spotY(p);
    pallet.position.set(p.x, g, p.z);
    if (parcel.parent !== scene) scene.add(parcel);
    parcel.position.set(p.x, g + PALLET_H, p.z);
    parcel.rotation.set(0, 0, 0);
    state = 'pallet';
  };

  return {
    // M4 worlds only: mission = config.mission with pickup/drop; anything else hides it all.
    setMission(m, ground) {
      mission = m && m.pickup && m.drop ? m : null;
      groundFn = ground || null;
      clearLeft(); lastRun = null;
      grip.kit.visible = pallet.visible = parcel.visible = !!mission;
      setClaw(1);
      if (mission) toPallet();
    },
    get visible() { return !!mission; },
    // Once per drawn frame, after drone.update(). run = the MissionRun (carrying, delivered, grab).
    update(dt, run) {
      if (!mission || !run) return;
      if (run !== lastRun) { // a new run in the same world: back to the first pallet, nothing left lying around
        lastRun = run; clearLeft(); setClaw(1);
        if (parcel.parent !== scene) scene.add(parcel);
        toPallet();
      }
      const grab = run.grab;
      setClaw(grab && grab.active ? grab.claw : run.carrying ? 0 : 1);
      if (run.carrying && state !== 'held') { // the claws have closed: the parcel goes with the drone
        drone.group.add(parcel);
        parcel.rotation.set(0, 0, 0);
        state = 'held';
        // start from where it stood, so it rises the last few cm with the claws instead of jumping
        parcel.position.set(0, 0, 0);
        drone.group.updateWorldMatrix(true, false);
        tmp.set(spot.x, spotY(spot) + PALLET_H, spot.z);
        drone.group.worldToLocal(tmp);
        parcel.position.y = tmp.y;
      }
      if (state === 'held') {
        if (run.carrying) {
          parcel.position.y += (HELD_Y - parcel.position.y) * (1 - Math.exp(-dt / 0.08));
          parcel.position.x = parcel.position.z = 0;
        } else { // let go: keep its pose in the world and drop it onto the ground under it
          parcel.getWorldPosition(tmp);
          parcel.getWorldQuaternion(q);
          scene.add(parcel);
          parcel.position.copy(tmp);
          parcel.quaternion.copy(q);
          state = 'falling'; fallV = 0;
          // lands on the ground, or on the roof of a raised drop spot (helipad) when it falls inside it
          floorY = gAt(tmp.x, tmp.z);
          for (const p of parcelsOf(mission)) if (p.drop.y !== undefined && Math.hypot(tmp.x - p.drop.x, tmp.z - p.drop.z) < p.drop.r + 2) floorY = Math.max(floorY, p.drop.y);
        }
      }
      if (state === 'falling') {
        const g = floorY;
        fallV += G * dt;
        parcel.position.y -= fallV * dt;
        // settles flat as it lands
        parcel.rotation.x *= 0.85; parcel.rotation.z *= 0.85;
        if (parcel.position.y <= g) { parcel.position.y = g; parcel.rotation.set(0, parcel.rotation.y, 0); state = 'delivered'; }
      }
      if (state === 'delivered' && run.parcel && !run.carrying) { // the next parcel waits on its own pallet
        const copy = parcel.clone(); scene.add(copy); left.push(copy);
        toPallet(run.parcel.pickup);
      }
    },
  };
}
