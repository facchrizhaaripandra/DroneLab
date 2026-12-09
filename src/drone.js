// Drone visual model and pose sync. The Blender model (public/models/drone.glb) is loaded in the
// background; the simple primitive model is shown until it arrives and stays as the fallback if it fails.
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { CAM, clampZoom } from './camera-model.js';
import { SprayPool, sprayBudget } from './spray.js';
export const GIMBAL_MAX_SPEED = 120; // derajat per detik
export const GIMBAL_ROLL_MAX = 45; // derajat ke kiri atau kanan

const DEG = Math.PI / 180;
const SCORCH = new THREE.Color(0x2a1a14);
export const DRONE_MODEL_URL = '/models/drone.glb';
// The Blender model is a real 45 cm quadcopter. It is scaled so it matches the 0.5 m collision sphere
// and stays readable from the chase camera (about 1.25 m tip to tip, like the old primitive model).
export const DRONE_SCALE = 1.8;
const CLEARANCE = 0.166;              // m in the model: ground to body centre (drone_root.ground_clearance_m)
const PROP_NAMES = ['FL', 'FR', 'RL', 'RR']; // same order as the rotors array and damage.rotors

// ---- M3 spray kit (concept D): two side tanks, a rear T-boom with three nozzles, a status light ----
// Built in model units (the glb is 45 cm across) and given the same transform as the glb model.
const TANK_R = 0.026, TANK_LEN = 0.13;
const NOZZLE_X = [-0.13, 0, 0.13], BOOM_Z = 0.21, NOZZLE_TIP_Y = -0.084;
function buildSprayKit() {
  const kit = new THREE.Group();
  const std = (color, rough = 0.6, metal = 0) => new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });
  const dark = std(0x2b2f36), carbon = std(0x1c1e22, 0.45, 0.2), metal = std(0x9aa1aa, 0.3, 0.8), orange = std(0xe0782a, 0.45), hose = std(0x3a3f46, 0.7);
  const add = (geo, mat, x, y, z, rx = 0, rz = 0) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.rotation.set(rx, 0, rz); m.castShadow = true; kit.add(m); return m; };
  const tanks = [];
  for (const sx of [-1, 1]) {
    const x = 0.08 * sx, y = -0.062, z = 0;
    // water first, then the milky shell over it; the water surface is a world plane set every frame
    const plane = new THREE.Plane(new THREE.Vector3(0, -1, 0), 0);
    const water = add(new THREE.CapsuleGeometry(TANK_R - 0.003, TANK_LEN - 0.005, 6, 20), new THREE.MeshStandardMaterial({ color: 0x2f9be8, roughness: 0.15, transparent: true, opacity: 0.85, clippingPlanes: [plane] }), x, y, z, Math.PI / 2);
    const shell = add(new THREE.CapsuleGeometry(TANK_R, TANK_LEN, 6, 20), new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.25, transparent: true, opacity: 0.38, depthWrite: false, side: THREE.DoubleSide }), x, y, z, Math.PI / 2);
    water.renderOrder = 1; shell.renderOrder = 2; water.castShadow = false;
    add(new THREE.BoxGeometry(0.03, 0.008, 0.014), dark, 0.064 * sx, -0.032, -0.03);
    add(new THREE.BoxGeometry(0.03, 0.008, 0.014), dark, 0.064 * sx, -0.032, 0.04);
    add(new THREE.CylinderGeometry(0.008, 0.008, 0.006, 12), orange, x, y + TANK_R + 0.002, -0.05); // filler cap
    const pts = [[0.08 * sx, -0.088, 0.07], [0.05 * sx, -0.07, 0.15], [0.02 * sx, -0.055, BOOM_Z]].map((q) => new THREE.Vector3(...q));
    add(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 24, 0.003, 6), hose, 0, 0, 0);
    tanks.push({ plane, center: new THREE.Vector3(x, y, z) });
  }
  add(new THREE.CylinderGeometry(0.006, 0.006, 0.12, 12), carbon, 0, -0.05, 0.15, Math.PI / 2);
  add(new THREE.CylinderGeometry(0.0055, 0.0055, 0.3, 12), carbon, 0, -0.055, BOOM_Z, 0, Math.PI / 2);
  const nozzles = [], fans = [];
  const fanMat = new THREE.MeshBasicMaterial({ color: 0xdff1ff, transparent: true, opacity: 0, depthWrite: false, side: THREE.DoubleSide });
  for (const x of NOZZLE_X) {
    add(new THREE.CylinderGeometry(0.006, 0.006, 0.014, 12), metal, x, -0.066, BOOM_Z);
    add(new THREE.CylinderGeometry(0.0075, 0.0075, 0.004, 12), orange, x, -0.07, BOOM_Z);
    add(new THREE.ConeGeometry(0.006, 0.01, 12), dark, x, -0.077, BOOM_Z, Math.PI);
    const tip = new THREE.Object3D(); tip.position.set(x, NOZZLE_TIP_Y, BOOM_Z); kit.add(tip); nozzles.push(tip);
    // the dense sheet right under the nozzle; the droplets take over below it
    const fan = new THREE.Mesh(new THREE.ConeGeometry(0.034, 0.1, 18, 1, true), fanMat.clone());
    fan.position.set(x, NOZZLE_TIP_Y - 0.05, BOOM_Z); fan.scale.set(1.6, 1, 0.55); fan.renderOrder = 3; fan.visible = false;
    kit.add(fan); fans.push(fan);
  }
  const led = add(new THREE.SphereGeometry(0.006, 10, 8), new THREE.MeshStandardMaterial({ color: 0x30ff60, emissive: 0x10ff40, emissiveIntensity: 1.5 }), 0, -0.047, BOOM_Z);
  led.castShadow = false;
  kit.scale.setScalar(DRONE_SCALE);
  kit.position.y = CLEARANCE * DRONE_SCALE;
  kit.visible = false;
  return { kit, tanks, nozzles, fans, led };
}

// Droplets as soft round points, sized in metres (smaller with distance).
function makeSprayPoints(pool) {
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pool.pos, 3).setUsage(THREE.DynamicDrawUsage));
  geo.setAttribute('aSize', new THREE.BufferAttribute(pool.size, 1).setUsage(THREE.DynamicDrawUsage));
  geo.setAttribute('aAlpha', new THREE.BufferAttribute(pool.alpha, 1).setUsage(THREE.DynamicDrawUsage));
  const mat = new THREE.ShaderMaterial({
    uniforms: { uScale: { value: 400 }, uColor: { value: new THREE.Color(0xe4f3ff) } },
    vertexShader: `attribute float aSize; attribute float aAlpha; uniform float uScale; varying float vA;
      void main() { vec4 mv = modelViewMatrix * vec4(position, 1.0); gl_Position = projectionMatrix * mv;
        vA = aAlpha; gl_PointSize = aAlpha > 0.0 ? max(1.0, aSize * uScale / -mv.z) : 0.0; }`,
    fragmentShader: `uniform vec3 uColor; varying float vA;
      void main() { vec2 c = gl_PointCoord - 0.5; float d = dot(c, c) * 4.0; if (d > 1.0) discard;
        gl_FragColor = vec4(uColor, vA * (1.0 - d) * 0.55); }`,
    transparent: true, depthWrite: false,
  });
  const points = new THREE.Points(geo, mat);
  points.frustumCulled = false;
  points.renderOrder = 4;
  const size = new THREE.Vector2();
  // the point size depends on the camera that draws it (chase view or drone PIP)
  points.onBeforeRender = (renderer, _scene, camera) => { renderer.getDrawingBufferSize(size); mat.uniforms.uScale.value = size.y * 0.5 * camera.projectionMatrix.elements[5]; };
  return points;
}

export function createDrone(scene, modelUrl = DRONE_MODEL_URL) {
  const group = new THREE.Group();
  group.rotation.order = 'YXZ'; // yaw, then pitch, then roll
  const prim = new THREE.Group(); // primitive model (until the .glb is loaded, or if it fails)
  group.add(prim);

  const dark = new THREE.MeshLambertMaterial({ color: 0x2b2f36 });
  const grey = new THREE.MeshLambertMaterial({ color: 0x8b9099 });
  const accent = new THREE.MeshLambertMaterial({ color: 0xd9822b });
  const bladeMat = new THREE.MeshBasicMaterial({ color: 0x111111, transparent: true, opacity: 0.75 });

  const body = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.12, 0.34), dark);
  const armGeo = new THREE.BoxGeometry(1.1, 0.05, 0.07);
  const arm1 = new THREE.Mesh(armGeo, grey);
  const arm2 = new THREE.Mesh(armGeo, grey);
  arm1.rotation.y = Math.PI / 4;
  arm2.rotation.y = -Math.PI / 4;
  // Orange nose marker so the heading (-Z) is visible from behind and above.
  const nose = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.08, 0.16), accent);
  nose.position.set(0, 0, -0.22);
  prim.add(body, arm1, arm2, nose);

  const motorGeo = new THREE.CylinderGeometry(0.07, 0.07, 0.1, 10);
  const bladeGeo = new THREE.BoxGeometry(0.46, 0.012, 0.05);
  const rotors = [];
  const o = 0.39;
  [[-o, -o, 1], [o, -o, -1], [-o, o, -1], [o, o, 1]].forEach(([x, z, dir]) => {
    const motor = new THREE.Mesh(motorGeo, dark);
    motor.position.set(x, 0.05, z);
    const blade = new THREE.Mesh(bladeGeo, bladeMat);
    blade.position.set(x, 0.12, z);
    prim.add(motor, blade);
    rotors.push({ blade, dir, flat: true });
  });
  group.traverse((m) => { if (m.isMesh) m.castShadow = true; });
  scene.add(group);

  // Drone camera for the PIP: nose-mounted, yaw follows the drone, pitch is a separate gimbal angle.
  const pipCamera = new THREE.PerspectiveCamera(CAM.vfov, CAM.aspect, 0.1, 400);
  pipCamera.rotation.order = 'YXZ';
  // Gimbal: nilai sekarang (yang dilihat kamera) mengejar nilai target dengan percepatan halus, seperti motor gimbal asli.
  let gimbalRoll = 0, rollTarget = 0, rollVel = 0; // derajat, + = kamera miring ke kanan
  let zoomTarget = 1, zoomNow = 1; // zoom kamera drone (camera-model.js ZOOM)
  let groundFn = null; // (x, z) -> ground height (realistic scenes); null = flat ground at 0
  let gimbalPitch = -10, pitchTarget = -10, pitchVel = 0; // degrees, DSL look(pitch) range is -90..30

  // M3 spray kit and droplets (shown only in worlds with a spray field)
  const kit = buildSprayKit();
  group.add(kit.kit);
  const pool = new SprayPool();
  const points = makeSprayPoints(pool);
  points.visible = false;
  scene.add(points);
  const nozzleBuf = new Float32Array(NOZZLE_X.length * 3);
  const sprayState = { on: false, nozzles: nozzleBuf, count: NOZZLE_X.length, axis: [1, 0], alt: 0, swath: 2, vel: null, wind: null, ground: null };
  const tmpV = new THREE.Vector3();
  let tankLevel = 1, ledTime = 0;
  const ledMat = kit.led.material;
  const bodyBase = dark.color.getHex();
  const health = [1, 1, 1, 1]; // rotor health, same order as the rotors array
  let camHealth = 1;

  let spinRate = 0;   // rad/s, smoothed
  let spin = 0;
  let lastDamage = null;
  let gimbalNode = null;
  const bodyMats = [];  // [material, original color] of the shell, darkened by body damage

  const applyRotor = (i) => {
    const h = health[i], r = rotors[i].blade;
    r.visible = h > 0.05;                                  // a broken blade is gone
    const s = h > 0.65 ? 1 : 0.5 + h * 0.5;                // a damaged blade is shorter and bent
    if (rotors[i].flat) r.scale.x = s; else r.scale.set(s, 1, s);
    r.rotation.z = h > 0.65 ? 0 : (1 - h) * 0.5;
  };
  const applyBody = (b) => {
    dark.color.setHex(b > 0.65 ? bodyBase : b > 0.3 ? 0x4a3b32 : 0x5a2f2a); // scorched body
    const k = b > 0.65 ? 0 : b > 0.3 ? 0.55 : 0.85;
    for (const [m, c] of bodyMats) m.color.copy(c).lerp(SCORCH, k);
  };

  // Swap in the Blender model when it has loaded. Rotor spin, damage and gimbal move its parts.
  new GLTFLoader().load(modelUrl, (gltf) => {
    const model = gltf.scene;
    model.scale.setScalar(DRONE_SCALE);
    model.position.y = CLEARANCE * DRONE_SCALE; // skids on the ground when the sim altitude is 0
    const props = PROP_NAMES.map((k) => model.getObjectByName(`drone_propeller_${k}`));
    if (props.some((p) => !p)) { console.warn('drone.glb: propeller nodes missing, keeping the simple model'); return; }
    props.forEach((p, i) => {
      const cw = (p.userData && p.userData.spin_dir) === 'CW';
      rotors[i] = { blade: p, dir: cw ? -1 : 1, flat: false }; // CW seen from above = negative turn about +Y
    });
    gimbalNode = model.getObjectByName('drone_gimbal_camera_pitch') || null;
    model.traverse((m) => {
      if (!m.isMesh) return;
      m.castShadow = true;
      if (/body|shell/.test(m.name) && m.material && m.material.color) {
        m.material = m.material.clone();
        bodyMats.push([m.material, m.material.color.clone()]);
      }
    });
    prim.visible = false;
    group.add(model);
    if (lastDamage) for (let i = 0; i < 4; i++) applyRotor(i);
    if (lastDamage) applyBody(lastDamage.body);
  }, undefined, (err) => console.warn('drone.glb not loaded, using the simple model:', err && err.message ? err.message : err));

  // Kecepatan gimbal mengejar target: dibatasi GIMBAL_MAX_SPEED dan dihaluskan (mulai pelan, melambat di akhir).
  const stepGimbal = (cur, tgt, axis, dt) => {
    const d = tgt - cur;
    const want = Math.max(-GIMBAL_MAX_SPEED, Math.min(GIMBAL_MAX_SPEED, d * 3));
    let v = axis === 'p' ? pitchVel : rollVel;
    v += (want - v) * (1 - Math.exp(-dt / 0.08)); // kira-kira kritis: tanpa melewati target
    if (Math.abs(d) < 0.03 && Math.abs(v) < 2) { v = 0; cur = tgt; } else cur += v * dt;
    if (axis === 'p') pitchVel = v; else rollVel = v;
    return cur;
  };

  return {
    group,
    pipCamera,
    // Call when damage changes (and with a fresh DroneDamage on reset). Allocates nothing per frame.
    setDamage(d) {
      lastDamage = d;
      for (let i = 0; i < 4; i++) { health[i] = d.rotors[i]; applyRotor(i); }
      camHealth = d.camera;
      applyBody(d.body);
    },
    // PIP feed is dead when the camera is broken.
    get cameraOk() { return camHealth > 0.05; },
    setGround(fn) { groundFn = fn; },
    // snap = true: langsung ke sudut itu tanpa animasi (dunia baru). Tanpa snap: gimbal bergerak halus ke target.
    setGimbalRoll(deg, snap = false) { rollTarget = Math.max(-GIMBAL_ROLL_MAX, Math.min(GIMBAL_ROLL_MAX, deg)); if (snap) { gimbalRoll = rollTarget; rollVel = 0; } },
    nudgeGimbalRoll(d) { this.setGimbalRoll(rollTarget + d); },
    get gimbalRoll() { return gimbalRoll; },
    setZoom(z, snap = false) { zoomTarget = clampZoom(z); if (snap) zoomNow = zoomTarget; },
    get zoom() { return zoomTarget; },
    setGimbalPitch(deg, snap = false) { pitchTarget = Math.max(-90, Math.min(30, deg)); if (snap) { gimbalPitch = pitchTarget; pitchVel = 0; } },
    nudgeGimbal(d) { this.setGimbalPitch(pitchTarget + d); },
    get gimbal() { return gimbalPitch; },
    get gimbalTarget() { return pitchTarget; },
    get gimbalMoving() { return Math.abs(pitchTarget - gimbalPitch) + Math.abs(rollTarget - gimbalRoll) > 0.05; },
    // M3: the spray kit is on the drone only in worlds with a spray field.
    setSprayKit(on) { kit.kit.visible = on; sprayState.on = false; pool.flow = 0; pool.carry = 0; pool.alpha.fill(0); pool.alive = 0; points.visible = false; },
    get sprayKit() { return kit.kit.visible; },
    // Valve open or closed. Droplets already in the air keep falling after it closes.
    setSpray(on) { sprayState.on = on && kit.kit.visible; },
    setSprayWidth(w) { sprayState.swath = w; },
    setSprayWind(w) { sprayState.wind = w || null; },
    setSprayDetail(renderScale) { pool.setBudget(sprayBudget(renderScale)); },
    // 0..1 of the tank: the water in both side tanks, and the status light (amber blinking when low, red when empty)
    setTank(level) { tankLevel = Math.max(0, Math.min(1, level)); },
    get spray() { return pool; },
    // alpha (0..1) interpolates between the previous and current fixed physics step.
    update(f, alpha, dt) {
      const p = f.prevPos, c = f.pos;
      group.position.set(
        p[0] + (c[0] - p[0]) * alpha,
        p[1] + (c[1] - p[1]) * alpha,
        p[2] + (c[2] - p[2]) * alpha,
      );
      const yaw = f.prevYaw + (f.yaw - f.prevYaw) * alpha;
      const pitch = f.prevPitch + (f.pitch - f.prevPitch) * alpha;
      const roll = f.prevRoll + (f.roll - f.prevRoll) * alpha;
      // Convention conversion lives here only:
      // sim yaw is clockwise from above, Three rotation.y is counter-clockwise -> negate.
      // sim roll (+ = right side down) is a rotation about -Z -> negate for rotation.z.
      group.rotation.set((pitch + (f.leanPitch || 0)) * DEG, -yaw * DEG, -(roll + (f.leanRoll || 0)) * DEG);

      const sy = Math.sin(yaw * DEG), cy = Math.cos(yaw * DEG);
      // Lensa tidak boleh masuk ke tanah saat drone mendarat: naikkan sampai tanah di bawah dan di depan lensa tertutup.
      const cx = group.position.x + sy * 0.3, cz = group.position.z - cy * 0.3;
      let cyy = group.position.y + 0.02;
      const gAt = (x, z) => (groundFn ? groundFn(x, z) : 0);
      const floor = Math.max(gAt(cx, cz), gAt(cx + sy * 1.5, cz - cy * 1.5)) + 0.3;
      if (f.mode === 'landed' || cyy < floor) cyy = Math.max(cyy, floor);
      pipCamera.position.set(cx, cyy, cz);
      gimbalPitch = stepGimbal(gimbalPitch, pitchTarget, 'p', dt);
      gimbalRoll = stepGimbal(gimbalRoll, rollTarget, 'r', dt);
      zoomNow += (zoomTarget - zoomNow) * (1 - Math.exp(-dt * 10));
      if (Math.abs(zoomNow - pipCamera.zoom) > 1e-3) { pipCamera.zoom = zoomNow; pipCamera.updateProjectionMatrix(); }
      pipCamera.rotation.set(gimbalPitch * DEG, -yaw * DEG, -(roll + gimbalRoll) * DEG); // the picture tilts with the drone, like the horizon score assumes

      if (gimbalNode) gimbalNode.rotation.x = gimbalPitch * DEG; // the camera on the model tilts with the gimbal
      if (kit.kit.visible) this.updateSpray(f, dt);
      const target = f.mode === 'landed' ? 0 : 70;
      spinRate += (target - spinRate) * (1 - Math.exp(-dt * 4));
      spin += spinRate * dt;
      for (let i = 0; i < rotors.length; i++) rotors[i].blade.rotation.y = spin * rotors[i].dir * (0.4 + 0.6 * health[i]);
    },
    updateSpray(f, dt) {
      kit.kit.updateWorldMatrix(true, false);
      const s = DRONE_SCALE;
      // water surfaces stay level in the world while the drone tilts
      for (const t of kit.tanks) {
        tmpV.copy(t.center).applyMatrix4(kit.kit.matrixWorld);
        t.plane.constant = tmpV.y - TANK_R * s + tankLevel * 2 * TANK_R * s;
      }
      ledTime += dt;
      const low = tankLevel < 0.25, empty = tankLevel <= 0.001;
      const ledOn = empty || !low || Math.sin(ledTime * 9) > 0;
      ledMat.color.setHex(empty ? 0xff3030 : low ? 0xffb020 : 0x30ff60);
      ledMat.emissive.setHex(empty ? 0xff1010 : low ? 0xff9000 : 0x10ff40);
      ledMat.emissiveIntensity = ledOn ? 1.5 : 0.05;
      for (let j = 0; j < kit.nozzles.length; j++) {
        kit.nozzles[j].getWorldPosition(tmpV);
        nozzleBuf[j * 3] = tmpV.x; nozzleBuf[j * 3 + 1] = tmpV.y; nozzleBuf[j * 3 + 2] = tmpV.z;
      }
      const e = kit.kit.matrixWorld.elements, al = Math.hypot(e[0], e[2]) || 1;
      sprayState.axis[0] = e[0] / al; sprayState.axis[1] = e[2] / al; // the boom runs along the drone's right
      sprayState.alt = Math.max(0.3, group.position.y - (groundFn ? groundFn(group.position.x, group.position.z) : 0));
      sprayState.vel = f.vel || null;
      sprayState.ground = groundFn;
      if (sprayState.on && tankLevel <= 0) sprayState.on = false;
      if (pool.active || sprayState.on) {
        pool.step(dt, sprayState);
        const g = points.geometry.attributes;
        g.position.needsUpdate = g.aAlpha.needsUpdate = g.aSize.needsUpdate = true;
        points.geometry.setDrawRange(0, pool.n);
      }
      points.visible = pool.active;
      // the sheet under each nozzle follows the valve, with a little flicker
      for (let j = 0; j < kit.fans.length; j++) {
        const fan = kit.fans[j];
        fan.visible = pool.flow > 0.01;
        fan.material.opacity = 0.22 * pool.flow * (0.8 + 0.2 * Math.sin(ledTime * 37 + j * 2.1));
      }
    },
  };
}
