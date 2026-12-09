// M4 delivery markers: a tall soft light beam with a pulsing ring on the ground, only at the place the drone has to go
// next (pickup = amber, drop = green). Near the target the beam fades so it does not hide the landing spot; once the
// parcel is picked up or delivered the beam collapses into the ground and the ring fades out.
import * as THREE from 'three';
import { parcelsOf } from './parcelpick.js';

export const BEACON_COLORS = { pickup: 0xffb21a, drop: 0x2fe08a };
const BEAM_H = 120;     // m: above the tallest roofs (45 m), visible from anywhere on the map
const GROW_S = 0.6;     // s: beam rising when a target appears
const COLLAPSE_S = 0.9; // s: beam sinking and ring fading when it is done

// What the markers of parcel i should show. run = MissionRun (parcelIndex, carrying) or null (no mission yet).
// Parcels are flown in order: earlier ones are done, later ones wait hidden, only the next target is lit.
export function markerTargets(run, i = 0) {
  const at = run ? (run.parcelIndex ?? (run.delivered ? Infinity : 0)) : 0;
  if (i < at) return { pickup: 'done', drop: 'done' };
  if (i > at) return { pickup: 'hidden', drop: 'hidden' };
  if (run && run.carrying) return { pickup: 'done', drop: 'active' };
  return { pickup: 'active', drop: 'hidden' };
}

// Beam brightness 0.25..1 from the horizontal distance to the target: full from 6 radii out, faint within 2 radii.
export function nearFade(dist, r) {
  const k = (dist - 2 * r) / (4 * r);
  return 0.25 + 0.75 * Math.min(1, Math.max(0, k));
}

// Height factor of the beam (0..1) and ring opacity for a state that started `age` seconds ago.
export function beaconShape(state, age) {
  if (state === 'hidden') return { height: 0, ring: 0 };
  if (state === 'active') { const k = Math.min(1, age / GROW_S); return { height: 1 - (1 - k) ** 3, ring: Math.min(1, age / 0.3) }; }
  const k = Math.min(1, age / COLLAPSE_S); // done
  return { height: (1 - k) ** 2, ring: 1 - k };
}

function beamMaterial(color) {
  return new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide, fog: false,
    uniforms: { c: { value: new THREE.Color(color) }, a: { value: 1 }, t: { value: 0 } },
    vertexShader: `varying float vY; varying vec3 vN; varying vec3 vV;
      void main(){ vY = uv.y; vec4 wp = modelMatrix * vec4(position, 1.); vN = normalize(mat3(modelMatrix) * normal);
        vV = normalize(cameraPosition - wp.xyz); gl_Position = projectionMatrix * viewMatrix * wp; }`,
    fragmentShader: `uniform vec3 c; uniform float a, t; varying float vY; varying vec3 vN; varying vec3 vV;
      void main(){
        float rim = pow(1. - abs(dot(normalize(vN), normalize(vV))), 1.6);  // soft edges, bright core
        float fade = smoothstep(0., .03, vY) * (1. - smoothstep(.3, 1., vY));
        float band = .75 + .25 * sin(vY * 70. - t * 4.);                   // slow rising bands
        gl_FragColor = vec4(c * a * fade * band * (.35 + .65 * (1. - rim)), 1.); }`,
  });
}

function ringMaterial(color) {
  return new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, fog: false,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4,
    uniforms: { c: { value: new THREE.Color(color) }, a: { value: 1 }, t: { value: 0 } },
    vertexShader: 'varying vec2 vU; void main(){ vU = uv * 2. - 1.; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }',
    fragmentShader: `uniform vec3 c; uniform float a, t; varying vec2 vU;
      void main(){ float r = length(vU);
        float ring = smoothstep(.76, .82, r) * (1. - smoothstep(.95, 1., r));
        float dash = mix(1., step(.35, fract(atan(vU.y, vU.x) / 6.2832 * 16. + t * .15)), .5);
        float fill = (1. - smoothstep(0., .82, r)) * .16;
        float p = fract(t * .6) * .82;                                       // wave running out to the rim
        float wave = smoothstep(p - .08, p, r) * (1. - smoothstep(p, p + .03, r)) * .7;
        gl_FragColor = vec4(c * a * (ring * dash + fill + wave), 1.); }`,
  });
}

// One marker. spot = { x, z, r }, y = height of the surface it stands on.
export function createBeacon(kind, spot, y) {
  const color = BEACON_COLORS[kind];
  const group = new THREE.Group();
  group.name = `beacon_${kind}`;
  group.position.set(spot.x, y, spot.z);
  const beamMat = beamMaterial(color), coreMat = beamMaterial(0xffffff), ringMat = ringMaterial(color);
  const beamGeo = new THREE.CylinderGeometry(1.5, 1.5, BEAM_H, 24, 1, true).translate(0, BEAM_H / 2, 0);
  const coreGeo = new THREE.CylinderGeometry(0.35, 0.35, BEAM_H, 12, 1, true).translate(0, BEAM_H / 2, 0);
  const beam = new THREE.Mesh(beamGeo, beamMat), core = new THREE.Mesh(coreGeo, coreMat);
  const ring = new THREE.Mesh(new THREE.PlaneGeometry(spot.r * 2.2, spot.r * 2.2), ringMat);
  ring.rotation.x = -Math.PI / 2; ring.position.y = 0.08;
  for (const m of [beam, core, ring]) { m.frustumCulled = false; m.renderOrder = 2; }
  group.add(beam, core, ring);
  group.visible = false; // until the first update() says what to show
  let state = 'hidden', since = 0, lastT = 0;
  const marker = {
    kind, group,
    get state() { return state; },
    setState(s, t = lastT) { if (s !== state) { state = s; since = t; } },
    // t: seconds, pos: drone position (x, y, z) or null.
    update(t, pos) {
      lastT = t;
      const { height, ring: ringA } = beaconShape(state, t - since);
      group.visible = height > 0.001 || ringA > 0.001;
      if (!group.visible) return;
      const dist = pos ? Math.hypot(pos.x - spot.x, pos.z - spot.z) : Infinity;
      const near = nearFade(dist, spot.r);
      beam.scale.y = core.scale.y = Math.max(height, 0.001);
      beamMat.uniforms.a.value = 0.9 * near; coreMat.uniforms.a.value = 0.45 * near;
      ringMat.uniforms.a.value = 1.1 * ringA;
      beamMat.uniforms.t.value = coreMat.uniforms.t.value = ringMat.uniforms.t.value = t;
    },
  };
  return marker;
}

// The markers of every parcel of an M4 mission. groundAt(x, z) gives the surface height; roof spots carry their own y.
export function createDeliveryMarkers(mission, groundAt = () => 0) {
  const group = new THREE.Group();
  group.name = 'delivery_markers';
  const at = (s) => (s.y !== undefined ? s.y : groundAt(s.x, s.z));
  const pairs = parcelsOf(mission).map((p) => {
    const pickup = createBeacon('pickup', p.pickup, at(p.pickup)), drop = createBeacon('drop', p.drop, at(p.drop));
    pickup.group.name += `_${p.id}`; drop.group.name += `_${p.id}`;
    group.add(pickup.group, drop.group);
    return { pickup, drop };
  });
  return {
    group, pairs,
    get pickup() { return pairs[0] && pairs[0].pickup; },
    get drop() { return pairs[0] && pairs[0].drop; },
    update(t, pos, run) {
      pairs.forEach((pr, i) => {
        const want = markerTargets(run, i);
        pr.pickup.setState(want.pickup, t); pr.drop.setState(want.drop, t);
        pr.pickup.update(t, pos); pr.drop.update(t, pos);
      });
    },
  };
}
