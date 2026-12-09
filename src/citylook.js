// "Cara B" for the city map (scripts/blender/s6_city_b.py): the Blender file holds one joined shell (buildings,
// roads, ground) with ambient occlusion baked to a second UV; the rest is put together here:
//  - the baked AO darkens corners and the foot of walls (also part of the direct sun, so contact shadows show)
//  - props (cars, trees, lamps, poles, shelters, benches) are one model per type, placed by instancing
//  - power cables are sagging line segments
//  - window glass shows rooms behind it (some lit), walls get dirt near the ground and rain streaks
import * as THREE from 'three';

// Blender (z up) -> three.js (y up), and back.
const C2Y = new THREE.Matrix4().set(1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1);
const Y2C = C2Y.clone().invert();

const NOISE = `
  float h21(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
  float vn(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3. - 2. * f);
    return mix(mix(h21(i), h21(i + vec2(1, 0)), u.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), u.x), u.y); }`;
const WORLD_VERT = (sh) => {
  sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vWP; varying vec3 vWN;')
    .replace('#include <worldpos_vertex>', '#include <worldpos_vertex>\nvWP = (modelMatrix * vec4(transformed, 1.)).xyz; vWN = normalize(mat3(modelMatrix) * objectNormal);');
  sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying vec3 vWP; varying vec3 vWN;${NOISE}`);
};

// Glass with rooms behind it: per window cell (1.8 x 3.4 m) a dark or lit interior and a frame line.
const GLASS = `
  vec2 fp = abs(vWN.x) > .5 ? vWP.zy : vWP.xy; vec2 cell = vec2(fp.x / 1.8, fp.y / 3.4);
  vec2 wid = floor(cell), wf = fract(cell); float wr = h21(wid + floor(vWP.xz * .02));
  float frame = clamp(step(wf.x, .06) + step(.94, wf.x) + step(wf.y, .08) + step(.92, wf.y), 0., 1.);
  vec3 room = mix(vec3(.05, .06, .07), vec3(.55, .5, .4), step(.72, wr) * (.6 + .4 * h21(wid * 3.1)));
  // far away a window is smaller than a pixel: blend to the average so the grid does not shimmer while flying
  float wfar = smoothstep(.2, .6, max(fwidth(cell.x), fwidth(cell.y)));
  frame = mix(frame, .25, wfar);
  diffuseColor.rgb = mix(mix(room, vec3(.11, .11, .1), wfar), vec3(.12, .13, .14), frame);`;
const GLASS_GLOW = `
  totalEmissiveRadiance += vec3(.9, .8, .6) * .12 * step(.9, h21(wid + 7.)) * (1. - frame) * (1. - wfar);`;
// Walls: darker near the ground, rain streaks, patchy colour.
const GRIME = `
  if (abs(vWN.y) < .5) {
    float gu = abs(vWN.x) > .5 ? vWP.z : vWP.x;
    float streak = vn(vec2(gu * 2.3, vWP.y * .15)) * vn(vec2(gu * .7, vWP.y * .05));
    float foot = 1. - smoothstep(0., 2.6, vWP.y - uGround);
    float blot = vn(vec2(gu, vWP.y) * .12);
    diffuseColor.rgb *= (1. - .32 * foot) * (1. - .22 * streak) * (.9 + .2 * blot);
  }`;
const AO_SUN = `
  diffuseColor.rgb *= mix(1., texture2D(aoMap, vAoMapUv).r, .6);`;

// Thin layers lying on another surface (road paint 1 cm above the asphalt, park paths, helipad marks): drawn a
// little towards the camera so the depth buffer, coarse at a few hundred metres, does not let them flicker.
export const OVERLAY = /paint_|park_path|decal|marking/;

export function lookKind(name) {
  if (/glass|window/.test(name)) return 'glass';
  if (/wall|facade|cladding|plaster|stucco|brick/.test(name)) return 'wall';
  return '';
}

function upgrade(mat, ao, ground) {
  if (OVERLAY.test(mat.name)) { mat.polygonOffset = true; mat.polygonOffsetFactor = -2; mat.polygonOffsetUnits = -4; }
  const kind = mat.transparent ? '' : lookKind(mat.name);
  if (ao) { mat.aoMap = ao; mat.aoMapIntensity = 1; }
  if (kind === 'glass') { mat.envMapIntensity = 1.4; mat.roughness = Math.min(mat.roughness, 0.12); mat.metalness = Math.max(mat.metalness, 0.6); }
  if (!ao && !kind) return;
  mat.onBeforeCompile = (sh) => {
    sh.uniforms.uGround = { value: ground };
    WORLD_VERT(sh);
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nuniform float uGround;');
    let frag = ao ? AO_SUN : '';
    if (kind === 'glass') frag += GLASS;
    if (kind === 'wall') frag += GRIME;
    sh.fragmentShader = sh.fragmentShader.replace('#include <map_fragment>', `#include <map_fragment>\n${frag}`);
    if (kind === 'glass') sh.fragmentShader = sh.fragmentShader.replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>\n${GLASS_GLOW}`);
  };
  mat.customProgramCacheKey = () => `city|${kind}|${ao ? 1 : 0}`;
  mat.needsUpdate = true;
}

// Instancing matrices for the placed props: Blender world matrix (rows) -> three.js, relative to the shell root.
export function propMatrices(place) {
  const groups = new Map();
  for (const pl of place) {
    const key = pl.k + '|' + (pl.c ? pl.c.join(',') : '');
    if (!groups.has(key)) groups.set(key, { k: pl.k, c: pl.c, mats: [] });
    const mb = new THREE.Matrix4().fromArray(pl.m).transpose();
    groups.get(key).mats.push(new THREE.Matrix4().multiplyMatrices(C2Y, mb).multiply(Y2C));
  }
  return [...groups.values()];
}

// Cable [x0, y0, z0, x1, y1, z1, zLow] (Blender) -> line segment positions (three.js, shell root space).
export function cablePositions(cables, steps = 12) {
  const out = new Float32Array(cables.length * steps * 6);
  let n = 0;
  for (const [x0, y0, z0, x1, y1, z1, zl] of cables) {
    const sag = Math.max(0.2, (z0 + z1) / 2 - zl);
    for (let i = 0; i < steps; i++) {
      for (const t of [i / steps, (i + 1) / steps]) {
        out[n++] = x0 + (x1 - x0) * t;
        out[n++] = z0 + (z1 - z0) * t - sag * 4 * t * (1 - t);
        out[n++] = -(y0 + (y1 - y0) * t);
      }
    }
  }
  return out;
}

// root: the loaded shell (scene.glb), before it is moved to the spawn offset. extras: { ao, props, place, cables }.
export function applyCityLook(root, extras, ground = 0) {
  if (root.userData.cityLook) return;
  root.userData.cityLook = true;
  const { ao, props, place, cables } = extras;
  if (ao) { ao.flipY = false; ao.channel = 1; ao.colorSpace = THREE.NoColorSpace; }
  root.traverse((o) => {
    if (!o.isMesh) return;
    const hasUv1 = !!o.geometry.attributes.uv1;
    for (const m of [].concat(o.material)) if (m) upgrade(m, hasUv1 ? ao : null, ground);
  });
  if (props && place) {
    const protos = new Map();
    props.scene.updateMatrixWorld(true);
    props.scene.traverse((o) => {
      if (!o.isMesh) return;
      let p = o; while (p.parent && !p.name.startsWith('P_')) p = p.parent;
      const k = p.name.slice(2);
      if (!protos.has(k)) protos.set(k, []);
      protos.get(k).push({ geometry: o.geometry, material: o.material, local: o.matrixWorld.clone() });
    });
    const tmp = new THREE.Matrix4();
    for (const g of propMatrices(place.place)) {
      const parts = protos.get(g.k); if (!parts) continue;
      for (const part of parts) {
        let mat = part.material;
        if (g.c && /paint/.test(mat.name)) { mat = mat.clone(); mat.color.setRGB(...g.c); }
        const im = new THREE.InstancedMesh(part.geometry, mat, g.mats.length);
        im.name = 'prop_' + g.k;
        g.mats.forEach((m, i) => im.setMatrixAt(i, tmp.multiplyMatrices(m, part.local)));
        im.instanceMatrix.needsUpdate = true;
        im.computeBoundingSphere();
        root.add(im);
      }
    }
  }
  if (cables && cables.length) {
    const lg = new THREE.BufferGeometry();
    lg.setAttribute('position', new THREE.BufferAttribute(cablePositions(cables), 3));
    const lines = new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: 0x1b1d1f }));
    lines.name = 'power_cables';
    root.add(lines);
  }
}
