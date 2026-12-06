import math

import numpy as np
import pytest

from dronelab_planner.core import geometry as g


def test_dist_and_polyline():
    assert g.dist2d((0, 0), (3, 4)) == 5
    assert g.dist3d((0, 0, 0), (1, 2, 2)) == 3
    assert g.polyline_length([(0, 0), (3, 4), (3, 10)]) == 11


def test_polygon_area_and_normalize():
    assert g.polygon_area([(0, 0), (4, 0), (4, 3), (0, 3)]) == 12
    assert g.polygon_area([(0, 0), (1, 1)]) == 0
    poly = g.normalize_area({"min": [-30, -68], "max": [0, -40]})
    assert g.polygon_area(poly) == 30 * 28
    assert g.normalize_area([[0, 0], [1, 0], [1, 1]]) == [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]
    with pytest.raises(ValueError):
        g.normalize_area("bukan area")


def test_point_in_polygon_rect_and_concave():
    sq = [(0, 0), (4, 0), (4, 4), (0, 4)]
    assert g.point_in_polygon(2, 2, sq)
    assert not g.point_in_polygon(5, 2, sq)
    # polygon cekung bentuk L
    L = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]
    assert g.point_in_polygon(1, 3, L)
    assert not g.point_in_polygon(3, 3, L)


def test_segment_rect_overlap():
    r = g.Rect(-1, -1, 1, 1)
    assert g.segment_rect_overlap((-5, 0), (5, 0), r) == pytest.approx(2.0)
    assert g.segment_rect_overlap((-5, 2), (5, 2), r) == 0.0
    assert g.segment_rect_overlap((0, 0), (0.5, 0), r) == pytest.approx(0.5)  # di dalam
    assert g.segment_hits_rect((-5, 0), (5, 0), r)
    assert not g.segment_hits_rect((-5, 2), (5, 2), r)
    assert g.segment_hits_rect((0, 0), (0, 0), r)  # segmen nol di dalam


def test_point_segment_distance():
    X, Z = np.array([0.0, 5.0, 12.0]), np.array([3.0, 0.0, 0.0])
    d = g.point_segment_distance(X, Z, (0, 0), (10, 0))
    assert d == pytest.approx([3.0, 0.0, 2.0])


def test_turn_angle():
    assert g.turn_angle(0, math.pi / 2) == pytest.approx(math.pi / 2)
    assert g.turn_angle(math.radians(170), math.radians(-170)) == pytest.approx(math.radians(20))


def test_cell_centers_partial_cells():
    X, Z = g.cell_centers(g.Rect(0, 0, 5, 4), 2)
    assert X.shape == (2, 3)                      # 3 kolom (2,2,1), 2 baris
    assert X[0].tolist() == [1.0, 3.0, 4.5]       # sel terpotong berpusat di 4.5
    assert Z[:, 0].tolist() == [1.0, 3.0]
    with pytest.raises(ValueError):
        g.cell_centers(g.Rect(0, 0, 5, 4), 0)


def test_is_axis_aligned_rect():
    assert g.is_axis_aligned_rect([(0, 0), (4, 0), (4, 3), (0, 3)])
    assert g.is_axis_aligned_rect([(4, 3), (0, 3), (0, 0), (4, 0)])      # urutan bebas
    assert not g.is_axis_aligned_rect([(0, 0), (4, 1), (4, 3), (0, 3)])  # miring
    assert not g.is_axis_aligned_rect([(0, 0), (4, 0), (0, 3)])          # segitiga


def test_segment_rect_interval():
    r = g.Rect(0, 0, 4, 4)
    assert g.segment_rect_interval((-4, 2), (8, 2), r) == pytest.approx((1 / 3, 2 / 3))
    assert g.segment_rect_interval((-4, 9), (8, 9), r) is None
    assert g.segment_rect_interval((1, 1), (2, 2), r) == (0.0, 1.0)  # seluruhnya di dalam


def test_horizontal_intervals_convex_and_concave():
    sq = [(0, 0), (4, 0), (4, 4), (0, 4)]
    assert g.horizontal_intervals(sq, 2) == [(0.0, 4.0)]
    assert g.horizontal_intervals(sq, 5) == []
    U = [(0, 0), (6, 0), (6, 4), (4, 4), (4, 2), (2, 2), (2, 4), (0, 4)]
    assert g.horizontal_intervals(U, 3) == [(0.0, 2.0), (4.0, 6.0)]   # dua lengan huruf U
    assert g.horizontal_intervals(U, 1) == [(0.0, 6.0)]
