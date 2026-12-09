# S5 sawah v07: padi tidak lagi dimodelkan di Blender. three.js menanam padi per petak (instancing, bergoyang angin,
# ikut gelap saat tersiram), jadi rice_rows_* dihapus dari peta. Lumpur, pematang dan air tetap dari Blender.
# Daftar petak (persegi panjang tiap petak, koordinat sim) ditulis ke scene.json "paddies": bahan petak target acak.
#   blender -b sawah_v06.blend -P scripts/blender/s5_v07.py
# Sesudahnya:  node scripts/water_grid.mjs s5_sawah
import bpy, json, os
from mathutils import Vector

DST = r"C:\Users\darip\Documents\DroneLab3D\S5_sawah\sawah_v07.blend"
RICE = ("rice_rows_healthy", "rice_rows_new", "rice_rows_yellow")
# objects that stand inside a petak: that petak is never a spray target
BLOCKERS = ("building_", "scarecrows", "tool_hand_tractor", "power_poles")  # birds are decoration, not obstacles


def world_tops(o, min_nz=0.9):
    mw = o.matrix_world; out = []
    for p in o.data.polygons:
        if (mw.to_3x3() @ p.normal).normalized().z < min_nz: continue
        vs = [mw @ o.data.vertices[i].co for i in p.vertices]
        out.append((min(v.x for v in vs), min(v.y for v in vs), max(v.x for v in vs), max(v.y for v in vs), sum(v.z for v in vs) / len(vs)))
    return out


def loose_boxes(o):  # one box per loose part (scarecrows, poles are one object with many parts)
    import bmesh
    bm = bmesh.new(); bm.from_mesh(o.data); bm.verts.ensure_lookup_table()
    seen, out, mw = set(), [], o.matrix_world
    for v in bm.verts:
        if v.index in seen: continue
        stack, part = [v], []
        seen.add(v.index)
        while stack:
            a = stack.pop(); part.append(mw @ a.co)
            for e in a.link_edges:
                b = e.other_vert(a)
                if b.index not in seen: seen.add(b.index); stack.append(b)
        out.append((min(p.x for p in part), min(p.y for p in part), max(p.x for p in part), max(p.y for p in part)))
    bm.free()
    return out


def run():
    removed = []
    for n in RICE:
        o = bpy.data.objects.get(n)
        if o: me = o.data; bpy.data.objects.remove(o); bpy.data.meshes.remove(me); removed.append(n)
    bpy.ops.wm.save_as_mainfile(filepath=DST)

    exec(open(r"D:\DroneLabClaude\dronelab\scripts\blender\reexport.py").read(), globals())
    res = reexport("s5_sawah")

    jf = os.path.join(OUT_ROOT, "s5_sawah", "scene.json")
    meta = json.load(open(jf))
    S = meta["spawn_blender"]
    to_sim = lambda x, y: (round(x - S[0], 2), round(-(y - S[1]), 2))
    mud = world_tops(bpy.data.objects["paddy_plot_mud_base"])
    water = world_tops(bpy.data.objects["paddy_water_surface"], 0.5)
    blockers = []
    for o in bpy.data.objects:
        if o.type == 'MESH' and o.visible_get() and o.name.startswith(BLOCKERS):
            blockers += [(o.name, b) for b in loose_boxes(o)]
    paddies = []
    for (x0, y0, x1, y1, z) in sorted(mud, key=lambda t: (-t[1], t[0])):
        wz = [w[4] for w in water if w[0] < x1 - 1 and w[2] > x0 + 1 and w[1] < y1 - 1 and w[3] > y0 + 1]
        inside = sorted({n.split('.')[0] for n, b in blockers if b[0] < x1 - 0.5 and b[2] > x0 + 0.5 and b[1] < y1 - 0.5 and b[3] > y0 + 0.5})
        a, b = to_sim(x0, y1), to_sim(x1, y0)  # Blender +y is sim -z
        paddies.append({"min": [a[0], a[1]], "max": [b[0], b[1]], "mud": round(z - S[2], 2),
                        "water": round((max(wz) if wz else z) - S[2], 2), "blocked": inside})
    meta["paddies"] = paddies
    with open(jf, "w") as f:
        json.dump(meta, f, separators=(",", ":"))
    return {"removed": removed, "paddies": len(paddies), "blocked": [p for p in paddies if p["blocked"]], "export": res}


result = run()
print("RESULT", json.dumps(result))
