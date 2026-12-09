# S6 kawasan perkotaan v07 -> v08: tandon air dan unit AC di atap masih di ketinggian atap lama (sebelum ruko, gudang
# dan kantor dibangun ulang oleh s6_upgrade.py), jadi melayang 1-4 m di atas atap. Setiap tandon/AC (satu bagian
# lepas di mesh roof_*) diturunkan sampai duduk di permukaan di bawahnya; yang di bawahnya hanya tanah dihapus.
# Setelah ini: reexport.py (scene.json + collider), lalu s6_city_b.py dari v08.
# CLI:  blender -b kota_pengiriman_v07.blend -P scripts/blender/s6_roof_fix.py
import bpy, bmesh, json
from mathutils import Vector

SRC_NAME = "kota_pengiriman_v07.blend"
DST = r"C:\Users\darip\Documents\DroneLab3D\S6_kota_pengiriman\kota_pengiriman_v08.blend"
ROOF_ITEMS = ("roof_water_tanks", "roof_ac_units")
GROUND = ("ground_", "road_", "sidewalk", "park_", "delivery_yard", "school_sports")
SKIP = ("vehicle_", "tree_", "shrub_", "power_cables")


def parts(bm):
    seen, out = set(), []
    for v in bm.verts:
        if v.index in seen: continue
        stack, part = [v], []
        seen.add(v.index)
        while stack:
            a = stack.pop(); part.append(a)
            for e in a.link_edges:
                b = e.other_vert(a)
                if b.index not in seen: seen.add(b.index); stack.append(b)
        out.append(part)
    return out


def run():
    assert bpy.data.filepath.endswith(SRC_NAME), bpy.data.filepath
    items = [o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith(ROOF_ITEMS)]
    hidden = [o for o in bpy.data.objects if o.type == 'MESH' and (o in items or o.name.startswith(SKIP))]
    for o in hidden: o.hide_viewport = True
    dg = bpy.context.evaluated_depsgraph_get(); dg.update()
    sc = bpy.context.scene
    res = {"moved": 0, "removed": 0, "kept": 0, "max_drop": 0.0}
    for o in items:
        mw, inv = o.matrix_world, o.matrix_world.inverted()
        bm = bmesh.new(); bm.from_mesh(o.data)
        drop_verts = []
        for part in parts(bm):
            pts = [mw @ v.co for v in part]
            zmin = min(p.z for p in pts)
            foot = [p for p in pts if p.z < zmin + 0.05]
            # the highest surface under any corner of the footprint carries the item
            best = None
            for p in foot + [sum(foot, Vector()) / len(foot)]:
                hit, loc, n, i, ob, m = sc.ray_cast(dg, Vector((p.x, p.y, zmin - 0.001)), Vector((0, 0, -1)))
                if hit and (best is None or loc.z > best[0]): best = (loc.z, ob.name)
            if best is None or best[1].startswith(GROUND):
                if best is None or zmin - best[0] > 2.0:
                    drop_verts += part; res["removed"] += 1
                    continue
            gap = zmin - best[0]
            if gap > 0.02:
                for v in part:
                    w = mw @ v.co; w.z -= gap; v.co = inv @ w
                res["moved"] += 1; res["max_drop"] = max(res["max_drop"], round(gap, 2))
            else:
                res["kept"] += 1
        if drop_verts: bmesh.ops.delete(bm, geom=drop_verts, context='VERTS')
        bm.to_mesh(o.data); bm.free(); o.data.update()
    for o in hidden: o.hide_viewport = False
    bpy.ops.wm.save_as_mainfile(filepath=DST, copy=False)
    return res


print("RESULT", json.dumps(run()))
