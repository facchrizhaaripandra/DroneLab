"""Rute LLM memutari penghalang (A* di bidang datar, atau naik lewat atas) alih-alih ditolak."""

from types import SimpleNamespace

import dronelab_adapter as adapter
import pytest
import route_planner as rp
from route_planner import Scene, SceneLimits, SceneObject, Vec3


def intent(target, pattern="single_view", alt=8.0, ret="return_home"):
    steps = [
        SimpleNamespace(action="takeoff", target_id=None),
        SimpleNamespace(action="goto", target_id=target),
        SimpleNamespace(action="capture", target_id=target),
    ]
    return SimpleNamespace(
        steps=steps,
        target_ids=[target],
        pattern=pattern,
        altitude_m=alt,
        max_distance_m=None,
        return_policy=ret,
        land_at=None,
    )


def box(oid, x, y, z, sx, sy, sz):
    return SceneObject(
        id=oid, type="building", position=Vec3(x=x, y=y, z=z), size=Vec3(x=sx, y=sy, z=sz)
    )


TARGET = box("TARGET", 0, 5, -40, 4, 10, 4)


def scene_with(*blockers):
    return Scene(home=Vec3(), objects=[TARGET, *blockers], limits=SceneLimits(xz_limit=100))


def assert_clear(route, scene):
    wps = route.waypoints
    for i in range(len(wps) - 1):
        for o in scene.objects:
            lo, hi = o.bounds(pad=rp.CLEARANCE_M)
            assert not rp._segment_hits_box(wps[i], wps[i + 1], lo, hi), (i, o.id)


def test_clear_path_is_unchanged():
    scene = scene_with()
    route = rp.compile_route(intent("TARGET"), scene)

    assert [w.actions[0] for w in route.waypoints] == [
        "start",
        "takeoff",
        "goto",
        "return",
        "land",
    ]


def test_wall_in_the_way_is_walked_around_at_the_same_height():
    wall = box("TEMBOK", 0, 10, -20, 20, 20, 2)  # 20 m tinggi, 20 m lebar, di antara H dan target
    scene = scene_with(wall)
    route = rp.compile_route(intent("TARGET", alt=8.0), scene)

    assert_clear(route, scene)
    detours = [w for w in route.waypoints if w.actions == ["detour"]]
    assert detours and all(w.y == 8.0 for w in detours)
    shot = next(w for w in route.waypoints if "capture" in w.actions)
    assert shot.z < -30  # titik foto tetap di depan target


def test_wall_across_the_whole_area_is_crossed_over_the_top():
    wall = box("TEMBOK", 0, 7.5, -20, 200, 15, 2)  # tidak bisa diputari, puncak 15 m
    scene = scene_with(wall)
    route = rp.compile_route(intent("TARGET", alt=8.0), scene)

    assert_clear(route, scene)
    assert max(w.y for w in route.waypoints) >= 15 + rp.CLEARANCE_M


def test_no_way_around_or_over_is_still_rejected():
    wall = box("TEMBOK", 0, 40, -20, 200, 80, 2)  # puncak 80 m, di atas batas 50 m
    with pytest.raises(rp.PlanningError, match="TEMBOK"):
        rp.compile_route(intent("TARGET", alt=8.0), scene_with(wall))


@pytest.mark.parametrize(
    ("mission", "variant", "target", "pattern", "alt"),
    [
        ("m3_agri", "sawah", "SAWAH", "sweep", 10.0),  # S-V5 set pendahuluan
        ("m3_agri", "sawah", "SAWAH", "sweep", 8.0),  # S-V8
    ],
)
def test_preliminary_failures_now_get_a_safe_route(mission, variant, target, pattern, alt):
    scene, world, _ = adapter.load_scene({"mission_id": mission, "variant": variant})
    scene = adapter.planning_scene(scene, world)  # ikut kotak tabrakan scene 3D (Blender)
    assert any(o.type == "scene3d" for o in scene.objects)
    route = rp.compile_route(intent(target, pattern=pattern, alt=alt), scene)

    assert_clear(route, scene)
    script = adapter.route_to_script(route, home_return=True)
    assert len(script) <= adapter.MAX_STATEMENTS


def test_roof_sweep_below_the_rooftop_masts_is_rejected_with_their_height():
    """I-V8: di atap menara ada elemen scene 3D sampai 45 m, jadi sapuan 40 m memang tidak aman."""
    scene, world, _ = adapter.load_scene({"mission_id": "m5_inspeksi", "variant": "gedung"})
    scene = adapter.planning_scene(scene, world)
    with pytest.raises(rp.PlanningError, match=r"setinggi \d+ m"):
        rp.compile_route(intent("STRUKTUR", pattern="sweep", alt=40.0), scene)
