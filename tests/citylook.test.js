import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { propMatrices, cablePositions, lookKind, applyCityLook } from '../src/citylook.js';

// Blender world matrix written as rows (s6_city_b.py): translation (bx, by, bz), rotated 90 deg about Blender z.
const rows = (bx, by, bz) => [0, -1, 0, bx, 1, 0, 0, by, 0, 0, 1, bz, 0, 0, 0, 1];

test('prop placement: Blender (x, y, z) lands at three.js (x, z, -y), grouped per type and paint', () => {
  const place = [
    { k: 'vehicle_sedan', c: [1, 0, 0], m: rows(10, 20, 0.5) },
    { k: 'vehicle_sedan', c: [1, 0, 0], m: rows(-5, 3, 0) },
    { k: 'vehicle_sedan', c: [0, 0, 1], m: rows(0, 0, 0) },
    { k: 'tree_a', c: null, m: rows(1, 2, 3) },
  ];
  const groups = propMatrices(place);
  assert.equal(groups.length, 3);
  const red = groups.find((g) => g.c && g.c[0] === 1);
  assert.equal(red.mats.length, 2);
  const p = new THREE.Vector3().setFromMatrixPosition(red.mats[0]);
  assert.deepEqual([p.x, p.y, p.z].map((v) => +v.toFixed(6)), [10, 0.5, -20]);
  // a point 1 m along the model's local x (three.js space) follows the Blender rotation: Blender +x -> +y = three.js -z
  const tip = new THREE.Vector3(1, 0, 0).applyMatrix4(red.mats[0]).sub(p);
  assert.deepEqual([tip.x, tip.y, tip.z].map((v) => +v.toFixed(6) + 0), [0, 0, -1]);
});

test('cables sag between the poles and keep their ends', () => {
  const pos = cablePositions([[0, 0, 10, 20, 0, 10, 9]], 4);
  assert.equal(pos.length, 4 * 6);
  assert.deepEqual([pos[0], pos[1], pos[2]], [0, 10, -0]);
  const end = pos.slice(-3);
  assert.deepEqual([...end], [20, 10, -0]);
  const mid = pos[3 * 3 + 1]; // second segment start = t 0.5
  assert.equal(+mid.toFixed(6), 9); // sag 1 m at the middle
});

test('material kinds: glass gets rooms, walls get dirt, the rest stays as Blender made it', () => {
  assert.equal(lookKind('mat_glass_reflective_blue'), 'glass');
  assert.equal(lookKind('mat_window_dark'), 'glass');
  assert.equal(lookKind('mat_ruko_wall_3'), 'wall');
  assert.equal(lookKind('mat_concrete_facade_white'), 'wall');
  assert.equal(lookKind('mat_asphalt_city'), '');
});

test('applyCityLook adds instanced props and cables once, AO only on meshes with a second UV', () => {
  const root = new THREE.Group();
  const g = new THREE.BoxGeometry();
  g.setAttribute('uv1', g.attributes.uv.clone());
  const wall = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ name: 'mat_ruko_wall_1' }));
  const sign = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ name: 'mat_shop_sign_0' }));
  root.add(wall, sign);
  const props = new THREE.Group();
  const proto = new THREE.Group(); proto.name = 'P_vehicle_sedan';
  proto.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ name: 'mat_car_paint_red' })));
  props.add(proto);
  const ao = new THREE.Texture();
  const extras = { ao, props: { scene: props }, place: { place: [{ k: 'vehicle_sedan', c: [0, 1, 0], m: rows(1, 1, 0) }, { k: 'vehicle_sedan', c: [0, 1, 0], m: rows(2, 1, 0) }] }, cables: [[0, 0, 5, 10, 0, 5, 4]] };
  applyCityLook(root, extras);
  applyCityLook(root, extras);
  const inst = root.children.filter((c) => c.isInstancedMesh);
  assert.equal(inst.length, 1);
  assert.equal(inst[0].count, 2);
  assert.deepEqual(inst[0].material.color.toArray(), [0, 1, 0]);
  assert.equal(root.children.filter((c) => c.isLineSegments).length, 1);
  assert.equal(wall.material.aoMap, ao);
  assert.equal(sign.material.aoMap, null);
  assert.equal(ao.channel, 1);
});

test('road paint and park paths are drawn toward the camera so they do not flicker on the surface below', () => {
  const root = new THREE.Group();
  const paint = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshStandardMaterial({ name: 'mat_paint_white' }));
  const path = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshStandardMaterial({ name: 'mat_park_path' }));
  const road = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshStandardMaterial({ name: 'mat_asphalt_city' }));
  root.add(paint, path, road);
  applyCityLook(root, {});
  assert.equal(paint.material.polygonOffset, true);
  assert.ok(paint.material.polygonOffsetFactor < 0 && paint.material.polygonOffsetUnits < 0);
  assert.equal(path.material.polygonOffset, true);
  assert.equal(road.material.polygonOffset, false);
});
