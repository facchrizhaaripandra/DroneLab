# S6 kawasan perkotaan, ekspor "cara B" (Blender + three.js) untuk web:
#   scene.glb  = bangunan, jalan, tanah digabung jadi satu objek, UV kedua "ao" (Draco, tekstur maks 512 px)
#   ao.jpg     = ambient occlusion di-bake Cycles ke UV kedua (bayangan sudut dan kaki dinding)
#   props.glb  = satu model per jenis prop (mobil, pohon, semak, lampu, tiang, halte, bangku) di titik asal
#   props.json = penempatan prop: {"place": [{"k": jenis, "c": warna cat mobil atau null, "m": matriks 4x4 baris}]}
#   cables.json= kabel listrik: [x0, y0, z0, x1, y1, z1, z_terendah] per kabel (koordinat Blender)
#   extras.json= daftar file di atas untuk src/realworld.js
# scene.json (collider, tinggi tanah, spawn) tidak diubah: tetap dari export_scene.py / reexport.py.
# Sumber .blend tidak disimpan ulang.
# CLI:  blender -b kota_pengiriman_v08.blend -P scripts/blender/s6_city_b.py   (v08 = v07 + s6_roof_fix.py)   (sekitar 1 menit, bake AO 24 sampel)
import bpy, bmesh, json, os, re, time
from mathutils import Matrix

OUT = r"D:\DroneLabClaude\dronelab\public\scenes\s6_kota_pengiriman"
PROP = re.compile(r"^(vehicle_|tree_|shrub_|street_lamps|power_cables|power_poles|bus_shelters|park_benches)")
PAINT = re.compile(r"_(white|silver|grey|gray|black|red|blue|green|orange|yellow)(\.\d+)?$")
GLTF = dict(export_format='GLB', use_selection=True, export_cameras=False, export_lights=False, export_extras=False,
            export_apply=True, export_image_format='WEBP', export_image_quality=80,
            export_draco_mesh_compression_enable=True, export_draco_mesh_compression_level=7,
            # 20 bit posisi = langkah 0,4 mm di peta 400 m (bawaan 14 bit = 2,4 cm: marka 1 cm di atas aspal ikut
            # terbulatkan ke tinggi aspal lalu berkedip); 16 bit UV untuk tekstur berulang dan UV AO
            export_draco_position_quantization=20, export_draco_texcoord_quantization=16)
TEX_MAX = 512
AO_BAKE, AO_OUT, AO_SAMPLES = 4096, 2048, 24


def is_preview(o):
    return "00_environment_preview" in [c.name for c in o.users_collection]


def is_decal(o):  # noda aspal transparan: kehilangan alfa lembutnya kalau digabung
    return any(s.material and "decal" in s.material.name for s in o.material_slots)


def paint_of(o):
    for m in o.data.materials:
        if m and m.name.startswith("mat_car_paint"):
            b = m.node_tree.nodes.get("Principled BSDF") if m.use_nodes else None
            c = b.inputs["Base Color"].default_value if b else m.diffuse_color
            return [round(c[0], 3), round(c[1], 3), round(c[2], 3)]
    return None


def export(path, objs):
    for o in bpy.data.objects: o.select_set(False)
    for o in objs: o.hide_set(False); o.select_set(True)
    bpy.ops.export_scene.gltf(filepath=path, **GLTF)
    return round(os.path.getsize(path) / 1e6, 2)


def cable_lines(cab):
    bm = bmesh.new(); bm.from_mesh(cab.data); bm.verts.ensure_lookup_table()
    seen, lines, mw = set(), [], cab.matrix_world
    for v in bm.verts:
        if v.index in seen: continue
        stack, part = [v], []
        seen.add(v.index)
        while stack:
            a = stack.pop(); part.append(mw @ a.co)
            for e in a.link_edges:
                b = e.other_vert(a)
                if b.index not in seen: seen.add(b.index); stack.append(b)
        p0 = min(part, key=lambda p: (p.x, p.y)); p1 = max(part, key=lambda p: (p.x, p.y)); zl = min(p.z for p in part)
        lines.append([round(p0.x, 2), round(p0.y, 2), round(p0.z, 2), round(p1.x, 2), round(p1.y, 2), round(p1.z, 2), round(zl, 2)])
    bm.free()
    return lines


def top_faces(bm, z, tol=0.002):
    return [f for f in bm.faces if f.normal.z > 0.9 and all(abs(v.co.z - z) < tol for v in f.verts)]


def uv_affine(f, uvl):
    """UV as a function of world (x, y) on a flat face: u = a*x + b*y + c, v = d*x + e*y + g (from 3 corners)."""
    import numpy as np
    ls = list(f.loops)[:3]
    A = np.array([[l.vert.co.x, l.vert.co.y, 1.0] for l in ls])
    U = np.array([[l[uvl].uv.x, l[uvl].uv.y] for l in ls])
    return np.linalg.solve(A, U)  # 3x2


def flatten_crossings(road, ground):
    """Road strips cross each other: at every crossing two asphalt tops lie at the same height (and the ground slab
    1 cm below everything). Replaced by one tiling of the plane: each cell gets the road top or the ground top, never
    both. Texture UVs keep their planar mapping. Objects must have their transforms applied."""
    rb, gb = bmesh.new(), bmesh.new(); rb.from_mesh(road.data); gb.from_mesh(ground.data)
    ruv, guv = rb.loops.layers.uv.active, gb.loops.layers.uv.active
    rt = top_faces(rb, max(v.co.z for v in rb.verts)); gt = top_faces(gb, max(v.co.z for v in gb.verts))
    rect = lambda f: (min(v.co.x for v in f.verts), max(v.co.x for v in f.verts), min(v.co.y for v in f.verts), max(v.co.y for v in f.verts))
    roads = [rect(f) for f in rt]
    rz, gz = rt[0].verts[0].co.z, gt[0].verts[0].co.z
    rmap, gmap = uv_affine(rt[0], ruv), uv_affine(gt[0], guv)
    rmat, gmat = rt[0].material_index, gt[0].material_index
    G = rect(gt[0])
    xs = sorted({G[0], G[1], *[c for r in roads for c in r[:2]]}); ys = sorted({G[2], G[3], *[c for r in roads for c in r[2:]]})
    xs = [x for x in xs if G[0] <= x <= G[1]]; ys = [y for y in ys if G[2] <= y <= G[3]]
    bmesh.ops.delete(rb, geom=rt, context='FACES_ONLY'); bmesh.ops.delete(gb, geom=gt, context='FACES_ONLY')
    n_road = n_ground = 0
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            on_road = any(r[0] <= cx <= r[1] and r[2] <= cy <= r[3] for r in roads)
            bm, z, m, uvl, mat = (rb, rz, rmap, ruv, rmat) if on_road else (gb, gz, gmap, guv, gmat)
            vs = [bm.verts.new((x, y, z)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]  # CCW from above
            f = bm.faces.new(vs); f.material_index = mat; f.smooth = False
            for l in f.loops:
                x, y = l.vert.co.x, l.vert.co.y
                l[uvl].uv = (m[0, 0] * x + m[1, 0] * y + m[2, 0], m[0, 1] * x + m[1, 1] * y + m[2, 1])
            if on_road: n_road += 1
            else: n_ground += 1
    for bm, ob in ((rb, road), (gb, ground)):
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0005)
        bm.normal_update(); bm.to_mesh(ob.data); bm.free()
    return n_road, n_ground


def run():
    t0, res = time.time(), {}
    objs = [o for o in bpy.data.objects if o.type == 'MESH' and o.visible_get() and not is_preview(o)]
    props = [o for o in objs if PROP.match(o.name)]
    shell = [o for o in objs if o not in props and not is_decal(o)]

    # props: satu prototipe per jenis (varian warna memakai mesh yang sama), dipasang ulang oleh three.js
    protos, place = {}, []
    for o in props:
        if o.name.startswith("power_cables"): continue
        k = PAINT.sub("", o.data.name)
        protos.setdefault(k, o)
        place.append({"k": k, "c": paint_of(o), "m": [round(v, 3) for row in o.matrix_world for v in row]})
    saved = {k: (o.matrix_world.copy(), o.name) for k, o in protos.items()}
    for k, o in protos.items(): o.matrix_world = Matrix.Identity(4); o.name = "P_" + k
    res["props_mb"] = export(os.path.join(OUT, "props.glb"), list(protos.values()))
    for k, o in protos.items(): o.matrix_world, o.name = saved[k]  # kembali ke tempatnya: ikut menghalangi saat bake AO
    with open(os.path.join(OUT, "props.json"), "w") as f: json.dump({"place": place}, f, separators=(",", ":"))
    res["prototypes"], res["placed"] = len(protos), len(place)

    cab = bpy.data.objects.get("power_cables_overhead")
    lines = cable_lines(cab) if cab else []
    with open(os.path.join(OUT, "cables.json"), "w") as f: json.dump(lines, f, separators=(",", ":"))
    res["cables"] = len(lines)

    # shell: salinan digabung, UV kedua untuk AO
    for o in bpy.data.objects: o.select_set(False)
    dup = []
    for o in shell:
        d = o.copy(); d.data = o.data.copy(); bpy.context.scene.collection.objects.link(d); dup.append(d)
    # Bangunan asli disembunyikan (salinannya yang di-bake); prop tetap ikut render supaya AO menggelapkan tanah di
    # bawah mobil, pohon, halte: bayangan kontak yang tetap ada di luar jangkauan bayangan matahari real-time.
    for o in objs:
        if o not in props: o.hide_render = True
        o.hide_set(True)
    for d in dup: d.select_set(True)
    bpy.context.view_layer.objects.active = dup[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    by_src = dict(zip([o.name for o in shell], dup))
    if "road_asphalt" in by_src and "ground_base_sidewalk" in by_src:
        res["road_cells"], res["ground_cells"] = flatten_crossings(by_src["road_asphalt"], by_src["ground_base_sidewalk"])
    bpy.ops.object.join()
    J = bpy.context.view_layer.objects.active; J.name = "city_shell"
    while len(J.data.uv_layers) > 1: J.data.uv_layers.remove(J.data.uv_layers[-1])  # hanya UV tekstur
    uv = J.data.uv_layers.new(name="ao"); J.data.uv_layers.active = uv
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.002, area_weight=0.0, scale_to_bounds=True)
    bpy.ops.object.mode_set(mode='OBJECT')
    res["shell_polys"] = len(J.data.polygons)

    img = bpy.data.images.new("city_ao", AO_BAKE, AO_BAKE, alpha=False)
    for m in J.data.materials:
        if not m or not m.use_nodes: continue
        n = m.node_tree.nodes.new("ShaderNodeTexImage"); n.image = img; n.name = "AO_BAKE"; m.node_tree.nodes.active = n
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'; sc.cycles.samples = AO_SAMPLES; sc.cycles.device = 'CPU'
    sc.render.bake.margin = 4; sc.render.bake.use_selected_to_active = False
    bpy.ops.object.bake(type='AO')
    img.scale(AO_OUT, AO_OUT)
    sc.view_settings.view_transform = 'Standard'; sc.view_settings.look = 'None'  # simpan nilai AO apa adanya
    sc.render.image_settings.file_format = 'JPEG'; sc.render.image_settings.quality = 72
    img.save_render(os.path.join(OUT, "ao.jpg"), scene=sc)
    for m in J.data.materials:
        if m and m.use_nodes and m.node_tree.nodes.get("AO_BAKE"): m.node_tree.nodes.remove(m.node_tree.nodes["AO_BAKE"])
    res["bake_s"] = round(time.time() - t0)

    for im in bpy.data.images:  # AO membawa kedalaman, tekstur cukup 512 px
        if im.name != "city_ao" and im.size[0] > TEX_MAX: im.scale(TEX_MAX, max(1, int(TEX_MAX * im.size[1] / im.size[0])))
    J.data.uv_layers.active_index = 0
    res["scene_mb"] = export(os.path.join(OUT, "scene.glb"), [J])

    extras = {"ao": "ao.jpg", "props": "props.glb", "place": "props.json", "cables": "cables.json", "look": "city"}
    with open(os.path.join(OUT, "extras.json"), "w") as f: json.dump(extras, f, indent=2)
    res["ao_mb"] = round(os.path.getsize(os.path.join(OUT, "ao.jpg")) / 1e6, 2)
    res["sec"] = round(time.time() - t0)
    return res


print("RESULT", json.dumps(run()))
