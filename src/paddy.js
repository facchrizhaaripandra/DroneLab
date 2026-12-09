// M3 sawah: rice planted by three.js (instancing), the sprayed area and the target stakes. Visual only: the dose
// model and the score are in agri.js; this reads the dose grid and draws it.
//  - every petak: light rice (3 crossed cards per clump, one draw call), swaying in the wind
//  - the target field: detailed clumps (real blades) whose leaves turn a little darker where sprayed
//  - the soil and the paddy water under the target turn dark brown where sprayed (a mask texture, soft edges)
//  - bamboo stakes with a red flag at the four corners of the target
import * as THREE from 'three';

const CARD_STEP = 0.5, CLUMP_STEP = 0.3, BUND = 0.7; // m: card spacing, detailed clump spacing, kept free along bunds
const WET_SOIL = 'vec3(0.40, 0.30, 0.24)', WET_WATER = 'vec3(0.45, 0.36, 0.3)';

function rng(a) { return () => { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

// One clump of 7 curved blades, 3 segments each.
function clumpGeometry(r) {
  const pos = [], nor = [], idx = [];
  for (let k = 0; k < 7; k++) {
    const a = (k / 7) * Math.PI * 2 + (r() - 0.5) * 0.7, h = 0.55 + r() * 0.25, lean = 0.15 + r() * 0.2, w = 0.016;
    const base = pos.length / 3, ca = Math.cos(a), sa = Math.sin(a);
    for (let s = 0; s < 4; s++) {
      const t = s / 3, cx = ca * lean * t * t, cz = sa * lean * t * t, y = h * t, ww = w * (1 - t * 0.8);
      pos.push(cx + sa * ww, y, cz - ca * ww, cx - sa * ww, y, cz + ca * ww);
      nor.push(ca * 0.5, 0.85, sa * 0.5, ca * 0.5, 0.85, sa * 0.5);
      if (s) { const p = base + (s - 1) * 2; idx.push(p, p + 1, p + 3, p, p + 3, p + 2); }
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  g.setIndex(idx);
  return g;
}

// Light clump: 3 crossed cards with blades drawn on a canvas.
function cardGeometry() {
  const pos = [], uv = [], idx = [];
  for (let k = 0; k < 3; k++) {
    const a = (k * Math.PI) / 3, c = Math.cos(a) * 0.31, s = Math.sin(a) * 0.31, b = pos.length / 3;
    pos.push(-c, 0, -s, c, 0, s, c, 0.72, s, -c, 0.72, -s);
    uv.push(0, 0, 1, 0, 1, 1, 0, 1);
    idx.push(b, b + 1, b + 2, b, b + 2, b + 3);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute(new Array(pos.length).fill(0).map((_, i) => (i % 3 === 1 ? 1 : 0)), 3)); // lit like a canopy
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  return g;
}
function cardTexture() {
  const c = document.createElement('canvas'); c.width = c.height = 256;
  const g = c.getContext('2d'), r = rng(3);
  for (let k = 0; k < 28; k++) {
    const x0 = 128 + (r() - 0.5) * 34, lean = (r() - 0.5) * 190, h = 150 + r() * 100;
    g.strokeStyle = `hsl(${92 + r() * 16},${42 + r() * 18}%,${30 + r() * 22}%)`;
    g.lineWidth = 3 + r() * 3; g.lineCap = 'round';
    g.beginPath(); g.moveTo(x0, 256); g.quadraticCurveTo(x0 + lean * 0.2, 256 - h * 0.6, x0 + lean * 0.55, 256 - h); g.stroke();
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return t;
}

// Wind: the tips sway, the base stays (shared time uniform).
function windPatch(mat, uni) {
  mat.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = uni.time; sh.uniforms.uWind = uni.wind;
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nuniform float uTime; uniform vec3 uWind;')
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        vec2 ip = vec2(instanceMatrix[3][0], instanceMatrix[3][2]);
        float ph = dot(ip, uWind.xy) * 0.35 - uTime * (1.2 + uWind.z * 0.25);
        float sway = (0.6 + 0.4 * sin(ph)) * (0.03 + uWind.z * 0.012) + 0.015 * sin(uTime * 3.1 + ip.x * 1.7 + ip.y * 1.3);
        float bend = position.y * position.y;
        transformed.x += uWind.x * sway * bend * 2.0; transformed.z += uWind.y * sway * bend * 2.0;`);
  };
}

// Darkens a soil or water material where the mask says "sprayed".
function wetPatch(mat, uni, tint) {
  const prev = mat.onBeforeCompile;
  mat.onBeforeCompile = (sh, r) => {
    if (prev) prev(sh, r);
    sh.uniforms.uWetMap = uni.map; sh.uniforms.uWetRect = uni.rect;
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 vWetXZ;')
      .replace('#include <worldpos_vertex>', '#include <worldpos_vertex>\nvWetXZ = (modelMatrix * vec4(transformed, 1.0)).xz;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nvarying vec2 vWetXZ; uniform sampler2D uWetMap; uniform vec4 uWetRect;')
      .replace('#include <map_fragment>', `#include <map_fragment>
        vec2 wuv = (vWetXZ - uWetRect.xy) / uWetRect.zw;
        float wet = texture2D(uWetMap, wuv).r * step(0.0, wuv.x) * step(wuv.x, 1.0) * step(0.0, wuv.y) * step(wuv.y, 1.0);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * ${tint}, wet);`);
  };
  mat.customProgramCacheKey = () => `wet${tint}`;
  mat.needsUpdate = true;
}

// opts: { paddies:[{min,max,mud}], field:{min,max,cell}, noSpray:[rect], colliders:[{min,max}], groundAt, wind, sceneRoot }
export function createPaddies(opts) {
  const group = new THREE.Group();
  const f = opts.field, r = rng(11);
  const wind = opts.wind || { speed: 1, dir: 0 };
  const wa = (wind.dir * Math.PI) / 180;
  const uni = {
    time: { value: 0 },
    wind: { value: new THREE.Vector3(Math.sin(wa), -Math.cos(wa), wind.speed || 0) }, // blow direction (x, z), speed
  };
  const inRect = (x, z, q, m = 0) => x >= q.min[0] - m && x <= q.max[0] + m && z >= q.min[1] - m && z <= q.max[1] + m;
  const inField = (x, z) => inRect(x, z, f);
  // places rice must not grow: no-spray areas (hut, river) and anything standing in the petak (hut posts, scarecrows)
  const blocks = (opts.noSpray || []).slice();
  const pads = opts.paddies;
  for (const c of opts.colliders || []) {
    if (c.max[1] - c.min[1] < 0.4) continue;
    const q = { min: [c.min[0], c.min[2]], max: [c.max[0], c.max[2]] };
    if (pads.some((p) => q.max[0] > p.min[0] && q.min[0] < p.max[0] && q.max[1] > p.min[1] && q.min[1] < p.max[1])) blocks.push(q);
  }
  const free = (x, z) => !blocks.some((q) => inRect(x, z, q, 0.25));

  // ---- light rice everywhere except the target field ----
  const cards = [];
  for (const p of pads) {
    for (let x = p.min[0] + BUND; x < p.max[0] - BUND; x += CARD_STEP)
      for (let z = p.min[1] + BUND; z < p.max[1] - BUND; z += CARD_STEP) {
        const jx = x + (r() - 0.5) * 0.2, jz = z + (r() - 0.5) * 0.2;
        if (!inField(jx, jz) && free(jx, jz)) cards.push(jx, p.mud, jz);
      }
  }
  const cardMat = new THREE.MeshStandardMaterial({ map: cardTexture(), alphaTest: 0.45, side: THREE.DoubleSide, roughness: 0.8 });
  windPatch(cardMat, uni);
  const _m = new THREE.Matrix4(), _q = new THREE.Quaternion(), _p = new THREE.Vector3(), _s = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0), _c = new THREE.Color();
  const nCards = cards.length / 3;
  const cardMesh = new THREE.InstancedMesh(cardGeometry(), cardMat, Math.max(1, nCards));
  for (let i = 0; i < nCards; i++) {
    const s = 0.9 + r() * 0.25;
    _m.compose(_p.set(cards[i * 3], cards[i * 3 + 1], cards[i * 3 + 2]), _q.setFromAxisAngle(up, r() * Math.PI), _s.set(s * 1.25, s, s * 1.25));
    cardMesh.setMatrixAt(i, _m);
    const v = 0.85 + r() * 0.3; cardMesh.setColorAt(i, _c.setRGB(v, v, v));
  }
  cardMesh.count = nCards;
  cardMesh.receiveShadow = true; cardMesh.computeBoundingSphere();
  group.add(cardMesh);

  // ---- detailed clumps in the target field ----
  const mudAt = (x, z) => { for (const p of pads) if (inRect(x, z, p)) return p.mud; return opts.groundAt ? opts.groundAt(x, z) : 0; };
  const nx = Math.round((f.max[0] - f.min[0]) / f.cell), nz = Math.round((f.max[1] - f.min[1]) / f.cell);
  const pts = [];
  for (let x = f.min[0] + 0.15; x < f.max[0]; x += CLUMP_STEP)
    for (let z = f.min[1] + 0.15; z < f.max[1]; z += CLUMP_STEP) {
      const jx = x + (r() - 0.5) * 0.08, jz = z + (r() - 0.5) * 0.08;
      if (!free(jx, jz)) continue;
      if (pads.length && !pads.some((p) => inRect(jx, jz, p, -BUND))) continue; // not on the bunds
      pts.push(jx, jz);
    }
  const n = pts.length / 2;
  const clumpMat = new THREE.MeshStandardMaterial({ color: 0xffffff, side: THREE.DoubleSide, roughness: 0.65 });
  windPatch(clumpMat, uni);
  const clumps = new THREE.InstancedMesh(clumpGeometry(rng(5)), clumpMat, Math.max(1, n));
  const cellOf = new Int32Array(n), baseCol = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    const x = pts[i * 2], z = pts[i * 2 + 1], s = 0.9 + r() * 0.25;
    _m.compose(_p.set(x, mudAt(x, z), z), _q.setFromAxisAngle(up, r() * Math.PI * 2), _s.set(s, s * (0.9 + r() * 0.2), s));
    clumps.setMatrixAt(i, _m);
    const ci = Math.floor((x - f.min[0]) / f.cell), cj = Math.floor((z - f.min[1]) / f.cell);
    cellOf[i] = ci >= 0 && cj >= 0 && ci < nx && cj < nz ? ci * nz + cj : -1;
    const v = 0.85 + r() * 0.3;
    baseCol[i * 3] = 0.16 * v; baseCol[i * 3 + 1] = 0.4 * v; baseCol[i * 3 + 2] = 0.05 * v; // close to the light rice around it
    clumps.setColorAt(i, _c.setRGB(baseCol[i * 3], baseCol[i * 3 + 1], baseCol[i * 3 + 2]));
  }
  clumps.count = n;
  clumps.receiveShadow = true; clumps.computeBoundingSphere();
  group.add(clumps);

  // ---- sprayed-area mask: one texel per dose cell, soft (linear) edges ----
  const maskData = new Uint8Array(nx * nz);
  const mask = new THREE.DataTexture(maskData, nx, nz, THREE.RedFormat, THREE.UnsignedByteType);
  mask.magFilter = mask.minFilter = THREE.LinearFilter; mask.needsUpdate = true;
  const wetUni = { map: { value: mask }, rect: { value: new THREE.Vector4(f.min[0], f.min[1], f.max[0] - f.min[0], f.max[1] - f.min[1]) } };
  if (opts.sceneRoot) { // realistic map: the paddy mud and water come from Blender
    const seen = new Set();
    opts.sceneRoot.traverse((o) => {
      if (!o.isMesh) return;
      const tint = /paddy_water/.test(o.name) ? WET_WATER : /paddy_plot_mud/.test(o.name) ? WET_SOIL : null;
      if (!tint) return;
      for (const m of [].concat(o.material)) if (m && !seen.has(m)) { seen.add(m); wetPatch(m, wetUni, tint); }
    });
  } else { // flat world: a mud plane under the field
    const mudMat = new THREE.MeshStandardMaterial({ color: 0x6b5236, roughness: 0.9 });
    wetPatch(mudMat, wetUni, WET_SOIL);
    const mud = new THREE.Mesh(new THREE.PlaneGeometry(f.max[0] - f.min[0], f.max[1] - f.min[1]), mudMat);
    mud.rotation.x = -Math.PI / 2; mud.position.set((f.min[0] + f.max[0]) / 2, 0.02, (f.min[1] + f.max[1]) / 2); mud.receiveShadow = true;
    group.add(mud);
  }

  // ---- bamboo stakes with a red flag at the corners of the target ----
  const bamboo = new THREE.MeshStandardMaterial({ color: 0xc9b06a, roughness: 0.7 });
  const flagMat = new THREE.MeshStandardMaterial({ color: 0xe8432a, side: THREE.DoubleSide, roughness: 0.8 });
  const poleGeo = new THREE.CylinderGeometry(0.035, 0.04, 1.8, 6), flagGeo = new THREE.PlaneGeometry(0.5, 0.32);
  for (const [x, z] of [[f.min[0], f.min[1]], [f.max[0], f.min[1]], [f.max[0], f.max[1]], [f.min[0], f.max[1]]]) {
    const y = mudAt(x, z);
    const pole = new THREE.Mesh(poleGeo, bamboo); pole.position.set(x, y + 0.9, z); pole.castShadow = true;
    const flag = new THREE.Mesh(flagGeo, flagMat); flag.position.set(x + 0.26, y + 1.6, z); flag.castShadow = true;
    group.add(pole, flag);
  }

  return {
    group,
    // Dose grid (agri.js) -> mask and leaf colour. About 2 times a second, no allocation.
    setWet(agri) {
      const area = agri.m.field.cell * agri.m.field.cell, lo = agri.m.dose.lo * area;
      for (let i = 0; i < agri.nx; i++) for (let j = 0; j < agri.nz; j++) {
        const k = i * agri.nz + j, d = agri.kind[k] ? 0 : agri.dose[k];
        maskData[j * nx + i] = d <= 0 ? 0 : Math.round(255 * Math.min(1, 0.45 + 0.55 * d / lo));
      }
      mask.needsUpdate = true;
      for (let i = 0; i < n; i++) {
        const c = cellOf[i], w = c < 0 ? 0 : maskData[(c % nz) * nx + Math.floor(c / nz)] / 255;
        // sprayed leaves: darker and a touch olive (wet), still rice green
        clumps.setColorAt(i, _c.setRGB(baseCol[i * 3] * (1 - 0.3 * w), baseCol[i * 3 + 1] * (1 - 0.55 * w), baseCol[i * 3 + 2] * (1 - 0.2 * w)));
      }
      clumps.instanceColor.needsUpdate = true;
    },
    tick(t) { uni.time.value = t; },
    counts: { cards: nCards, clumps: n },
  };
}
