"""Visualisasi jalur untuk debugging (matplotlib, tanpa layar / backend Agg)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon as MplPolygon  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from .planner import Plan, Problem  # noqa: E402

_COLORS = ["tab:blue", "tab:orange", "tab:green", "tab:purple", "tab:brown"]


def _split_sorties(routes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pecah rute menjadi sortie: tiap `takeoff` memulai sortie baru."""
    out: list[dict[str, Any]] = []
    for route in routes:
        cur: list[Any] = []
        for w in route["waypoints"]:
            if w.get("action") == "takeoff" and cur:
                out.append({"waypoints": cur})
                cur = []
            cur.append(w)
        if cur:
            out.append({"waypoints": cur})
    return out


def plot_plan(problem: Problem, plan: Plan, path: str | Path | None = None,
              title: str | None = None) -> Any:
    """Gambar lahan/zona/depot dan jalur (tampak atas, sumbu x horizontal, z vertikal).

    Segmen yang sedang menyemprot digambar tebal. Bila `path` diberikan,
    gambar disimpan ke file PNG. Mengembalikan objek Figure.
    """
    fig, ax = plt.subplots(figsize=(7, 6))
    if problem.area:
        ax.add_patch(MplPolygon(problem.area, closed=True, fc="#e6f4e6", ec="green", lw=1.2,
                                label="lahan"))
    for i, r in enumerate(problem.rects("no_spray")):
        ax.add_patch(Rectangle((r.min_x, r.min_z), r.width, r.height, fc="red", alpha=0.35,
                               label="no-spray" if i == 0 else None))
    for i, r in enumerate(problem.rects("no_fly")):
        ax.add_patch(Rectangle((r.min_x, r.min_z), r.width, r.height, fc="gray", alpha=0.45,
                               label="no-fly" if i == 0 else None))
    for n in problem.nodes:
        ax.plot(n["pickup"]["x"], n["pickup"]["z"], "^", color="darkorange", ms=7)
        ax.plot(n["drop"]["x"], n["drop"]["z"], "v", color="crimson", ms=7)
    ax.plot(*problem.depot, "k*", ms=14, label="depot H")

    routes = plan.routes or [{"waypoints": plan.waypoints}]
    if problem.scenario == "delivery":      # satu warna per sortie (lepas landas -> mendarat)
        routes = _split_sorties(routes)
    for ri, route in enumerate(routes):
        color = _COLORS[ri % len(_COLORS)]
        pts = [problem.depot] + [(w["x"], w["z"]) for w in route["waypoints"]]
        ax.plot([p[0] for p in pts], [p[1] for p in pts], "-", color=color, lw=1, alpha=0.8)
        spraying = False
        for a, w in zip(pts, route["waypoints"], strict=False):
            if spraying:
                ax.plot([a[0], w["x"]], [a[1], w["z"]], "-", color="tab:cyan", lw=4, alpha=0.7)
            if w.get("action") == "spray":
                spraying = str(w.get("arg", "on")).lower() == "on"
    ax.set_aspect("equal")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("z (m)")
    ax.set_title(title or f"Jalur — {problem.scenario}")
    ax.legend(loc="best", fontsize=8)
    ax.grid(alpha=0.3)
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=130, bbox_inches="tight")
    return fig
