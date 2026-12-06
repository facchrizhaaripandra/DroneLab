"""Tabel dan grafik perbandingan baseline vs usulan dari CSV hasil eksperimen (Tahap 6).

Jalankan dari folder planning/ setelah eksperimen selesai:
    python experiments/run_coverage.py --variasi --ablasi --seeds 5
    python experiments/run_coverage.py --variasi --rumah 2 --seeds 5      # tambahan (opsional)
    python experiments/run_routing.py --seeds 5 --ablasi
    python experiments/analyze.py

Keluaran di experiments/results/:
    tabel_coverage.md, tabel_routing.md          tabel rata-rata +- simpangan baku
    ringkasan_coverage.csv, ringkasan_routing.csv
    plots/grafik_coverage_utama.png, grafik_coverage_ablasi.png, grafik_routing.png
Warna: slot kategorikal tetap (baseline biru, usulan oranye, pembanding aqua/kuning); setiap batang
diberi angka karena kontras beberapa warna < 3:1 (aturan relief), dan tabel tersedia.
"""
from __future__ import annotations

import csv
import statistics
import sys
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "experiments" / "results"
PLOTS = RES / "plots"
SIZES = ("kecil", "sedang", "besar")

INK, INK2, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"
COLORS = {"baseline": "#257de0", "usulan": "#f47230", "alt1": "#00b894", "alt2": "#f2a600"}

# (kunci metode, nama tampil, peran warna) -- urutan batang tetap: baseline, usulan, pembanding
COVERAGE_METHODS = [("lawnmower", "Baseline (lawnmower)", "baseline"),
                    ("boustrophedon", "Usulan (boustrophedon)", "usulan"),
                    ("sudut_saja", "Ablasi: sudut saja", "alt1"),
                    ("tinggi_saja", "Ablasi: ketinggian saja", "alt2")]
ROUTING_METHODS = [("nearest_neighbor", "Baseline (Nearest Neighbor)", "baseline"),
                   ("proposed", "Usulan (CW + 2-opt/Or-opt)", "usulan"),
                   ("clarke_wright", "Clarke-Wright saja", "alt1"),
                   ("nn_ls", "Ablasi: NN + 2-opt/Or-opt", "alt2")]


def read_csv(path: Path) -> list[dict[str, Any]]:
    """Baca CSV; ubah kolom angka menjadi float dan 'True'/'False' menjadi bool."""
    rows: list[dict[str, Any]] = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out: dict[str, Any] = {}
            for k, v in r.items():
                if v in ("True", "False"):
                    out[k] = v == "True"
                else:
                    try:
                        out[k] = float(v)
                    except (TypeError, ValueError):
                        out[k] = v
            rows.append(out)
    return rows


def mean_std(values: list[float]) -> tuple[float, float]:
    """Rata-rata dan simpangan baku sampel (0 bila hanya satu nilai)."""
    return statistics.mean(values), (statistics.stdev(values) if len(values) > 1 else 0.0)


def summarize(rows: list[dict[str, Any]], methods: list[tuple[str, str, str]],
              fields: list[str]) -> dict[tuple[str, str], dict[str, Any]]:
    """{(ukuran, metode): {field: (mean, std), 'n': int, 'layak': int}}."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for size in SIZES:
        for key, _, _ in methods:
            sel = [r for r in rows if r["size"] == size and r["method"] == key]
            if not sel:
                continue
            d: dict[str, Any] = {f: mean_std([float(r[f]) for r in sel]) for f in fields}
            d["n"] = len(sel)
            d["layak"] = sum(1 for r in sel if r["feasible"])
            out[(size, key)] = d
    return out


def paired_gain(rows: list[dict[str, Any]], base: str, ours: str,
                field: str) -> dict[str, tuple[float, float]]:
    """Penghematan (%) per ukuran: (base - ours)/base dihitung per seed lalu dirata-rata."""
    res: dict[str, tuple[float, float]] = {}
    for size in SIZES:
        b = {r["seed"]: r[field] for r in rows if r["size"] == size and r["method"] == base}
        o = {r["seed"]: r[field] for r in rows if r["size"] == size and r["method"] == ours}
        gains = [100.0 * (b[s] - o[s]) / b[s] for s in b if s in o and b[s] > 0]
        if gains:
            res[size] = mean_std(gains)
    return res


def wins(rows: list[dict[str, Any]], base: str, ours: str, field: str) -> dict[str, str]:
    """Jumlah seed di mana `ours` lebih kecil dari `base` (mis. '5/5')."""
    out: dict[str, str] = {}
    for size in SIZES:
        b = {r["seed"]: r[field] for r in rows if r["size"] == size and r["method"] == base}
        o = {r["seed"]: r[field] for r in rows if r["size"] == size and r["method"] == ours}
        seeds = [s for s in b if s in o]
        out[size] = f"{sum(1 for s in seeds if o[s] < b[s] - 1e-9)}/{len(seeds)}"
    return out


# ---------------------------------------------------------------------------
# tabel markdown
# ---------------------------------------------------------------------------
def fmt(ms: tuple[float, float], nd: int = 1) -> str:
    return f"{ms[0]:.{nd}f} ± {ms[1]:.{nd}f}"


def table_md(summary: dict[tuple[str, str], dict[str, Any]], methods: list[tuple[str, str, str]],
             cols: list[tuple[str, str, int]]) -> str:
    """Satu tabel markdown: baris = ukuran x metode, kolom = metrik (mean ± std) + layak."""
    head = "| Ukuran | Metode | " + " | ".join(c[1] for c in cols) + " | Layak |"
    sep = "|" + "---|" * (len(cols) + 3)
    lines = [head, sep]
    for size in SIZES:
        for key, name, _ in methods:
            d = summary.get((size, key))
            if d is None:
                continue
            cells = " | ".join(fmt(d[c[0]], c[2]) for c in cols)
            lines.append(f"| {size} | {name} | {cells} | {d['layak']}/{d['n']} |")
    return "\n".join(lines)


def write_summary_csv(path: Path, summary: dict[tuple[str, str], dict[str, Any]],
                      fields: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["size", "method", "n", "layak"]
                   + [f"{k}_{s}" for k in fields for s in ("mean", "std")])
        for (size, method), d in summary.items():
            w.writerow([size, method, d["n"], d["layak"]]
                       + [round(d[k][i], 4) for k in fields for i in (0, 1)])


# ---------------------------------------------------------------------------
# grafik
# ---------------------------------------------------------------------------
def grouped_bars(ax: Any, summary: dict[tuple[str, str], dict[str, Any]],
                 methods: list[tuple[str, str, str]], field: str, title: str, ylabel: str,
                 nd: int = 0, log: bool = False) -> None:
    """Batang berkelompok per ukuran; tanda ± = simpangan baku; angka di atas batang."""
    present = [m for m in methods if any((s, m[0]) in summary for s in SIZES)]
    width = 0.8 / len(present)
    for j, (key, name, role) in enumerate(present):
        xs, means, stds = [], [], []
        for i, size in enumerate(SIZES):
            d = summary.get((size, key))
            if d is None:
                continue
            xs.append(i - 0.4 + width * (j + 0.5))
            means.append(d[field][0])
            stds.append(d[field][1])
        ax.bar(xs, means, width * 0.88, color=COLORS[role], label=name, zorder=2)
        ax.errorbar(xs, means, yerr=stds, fmt="none", ecolor=INK2, elinewidth=0.9, capsize=2,
                    zorder=3)
        for x, m, s in zip(xs, means, stds, strict=True):
            ax.text(x, m + s, f"{m:.{nd}f}", ha="center", va="bottom", fontsize=6.5, color=INK,
                    zorder=4)
    ax.set_xticks(range(len(SIZES)))
    ax.set_xticklabels(SIZES, color=INK)
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    ax.set_ylabel(ylabel, fontsize=8, color=INK2)
    if log:
        ax.set_yscale("log")
    ax.set_ylim(bottom=(None if log else 0))
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(axis="both", labelsize=8, colors=INK2, length=0)


def make_figure(panels: list[tuple[str, str, str, int, bool]],
                summary: dict[tuple[str, str], dict[str, Any]],
                methods: list[tuple[str, str, str]], layout: tuple[int, int],
                size: tuple[float, float], suptitle: str, path: Path) -> None:
    fig, axes = plt.subplots(*layout, figsize=size, facecolor=SURFACE)
    flat = list(axes.flat) if hasattr(axes, "flat") else [axes]
    for ax, (field, title, ylabel, nd, log) in zip(flat, panels, strict=False):
        grouped_bars(ax, summary, methods, field, title, ylabel, nd, log)
    for ax in flat[len(panels):]:
        ax.set_visible(False)
    handles, labels = flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=len(labels), frameon=False, fontsize=8,
               labelcolor=INK)
    fig.suptitle(suptitle, fontsize=11, color=INK, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor=SURFACE)
    plt.close(fig)


# ---------------------------------------------------------------------------
def analyze_coverage() -> None:
    src = RES / "coverage_results_variasi_ablasi.csv"
    if not src.exists():
        print(f"(lewati coverage: {src.name} belum ada)")
        return
    rows = read_csv(src)
    n_seed = len({r["seed"] for r in rows})
    fields = ["coverage", "dose_ok", "total_distance", "time", "energy", "turns", "refills",
              "overlap"]
    summ = summarize(rows, COVERAGE_METHODS, fields)
    cols = [("coverage", "Coverage (%)", 1), ("dose_ok", "Dosis benar (%)", 1),
            ("total_distance", "Jarak (m)", 0), ("energy", "Energi (%)", 1),
            ("turns", "Belokan", 0), ("refills", "Refill", 1)]
    md = [f"# Tabel coverage (sawah polos, posisi lahan divariasikan, {n_seed} seed)\n",
          "Nilai = rata-rata ± simpangan baku sampel. Energi = total % baterai terpakai "
          "(bisa > 100 karena ada isi ulang).\n",
          table_md(summ, COVERAGE_METHODS, cols),
          "\n## Penghematan usulan terhadap baseline (per seed, lalu dirata-rata)\n",
          "| Ukuran | Energi | Jarak | Belokan | Seed dengan energi lebih kecil |",
          "|---|---|---|---|---|"]
    ge, gd, gt = (paired_gain(rows, "lawnmower", "boustrophedon", f)
                  for f in ("energy", "total_distance", "turns"))
    w = wins(rows, "lawnmower", "boustrophedon", "energy")
    for s in SIZES:
        md.append(f"| {s} | {fmt(ge[s])} % | {fmt(gd[s])} % | {fmt(gt[s])} % | {w[s]} |")
    extra = RES / "coverage_results_variasi_rumah2.csv"
    if extra.exists():
        rr = read_csv(extra)
        sm = summarize(rr, COVERAGE_METHODS[:2], fields)
        md += ["\n## Tambahan: 2 rumah (zona no_spray) per lahan\n",
               "Aturan zona no_spray masih konservatif (lihat docs/asumsi.md butir 8, 14).\n",
               table_md(sm, COVERAGE_METHODS[:2], cols)]
    (RES / "tabel_coverage.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    write_summary_csv(RES / "ringkasan_coverage.csv", summ, fields)

    main_m = COVERAGE_METHODS[:2]
    make_figure([("energy", "Energi total", "% baterai", 0, False),
                 ("total_distance", "Jarak terbang", "meter", 0, False),
                 ("turns", "Jumlah belokan", "belokan", 0, False),
                 ("dose_ok", "Dosis benar", "% sel", 1, False)],
                summ, main_m, (2, 2), (9, 6.6),
                f"Coverage: baseline vs usulan (rata-rata ± simpangan baku, {n_seed} seed, "
                "sawah polos)",
                PLOTS / "grafik_coverage_utama.png")
    make_figure([("energy", "Energi total", "% baterai", 0, False),
                 ("refills", "Jumlah isi ulang", "kali", 1, False),
                 ("coverage", "Coverage", "% sel", 1, False),
                 ("dose_ok", "Dosis benar", "% sel", 1, False)],
                summ, COVERAGE_METHODS, (2, 2), (10, 7),
                f"Ablasi coverage: sumber penghematan (rata-rata ± simpangan baku, {n_seed} seed)",
                PLOTS / "grafik_coverage_ablasi.png")
    print("coverage: tabel + 2 grafik")


def analyze_routing() -> None:
    src = RES / "routing_results_ablasi.csv"
    if not src.exists():
        print(f"(lewati routing: {src.name} belum ada)")
        return
    rows = read_csv(src)
    n_seed = len({r["seed"] for r in rows})
    fields = ["total_distance", "time", "energy", "sorties", "gap_pct", "runtime_s"]
    summ = summarize(rows, ROUTING_METHODS, fields)
    cols = [("total_distance", "Jarak (m)", 0), ("gap_pct", "Gap terhadap pembanding (%)", 2),
            ("sorties", "Sortie", 1), ("energy", "Energi (%)", 1), ("runtime_s", "Runtime (s)", 2)]
    refs = sorted({f"{s}: {r['ref_name']}" for r in rows for s in [r["size"]]})
    md = [f"# Tabel routing (10/30/60 node, {n_seed} seed)\n",
          "Nilai = rata-rata ± simpangan baku sampel. "
          "Gap = (jarak - jarak pembanding)/jarak pembanding; "
          "pembanding = solusi terbaik yang ditemukan "
          "(Simulated Annealing 20 s dari solusi Clarke-Wright; "
          "bukan OR-Tools). "
          "Gap negatif = metode menemukan rute lebih pendek daripada pembanding.\n",
          "Pembanding per ukuran: " + ", ".join(refs) + "\n",
          table_md(summ, ROUTING_METHODS, cols),
          "\n## Penghematan jarak usulan terhadap baseline (per seed)\n",
          "| Ukuran | Jarak | Seed dengan jarak lebih pendek |", "|---|---|---|"]
    g = paired_gain(rows, "nearest_neighbor", "proposed", "total_distance")
    w = wins(rows, "nearest_neighbor", "proposed", "total_distance")
    for s in SIZES:
        md.append(f"| {s} | {fmt(g[s], 2)} % | {w[s]} |")
    (RES / "tabel_routing.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    write_summary_csv(RES / "ringkasan_routing.csv", summ, fields)
    make_figure([("total_distance", "Jarak total", "meter", 0, False),
                 ("gap_pct", "Gap terhadap pembanding",
                  "% (di bawah 0 = lebih baik dari pembanding)", 2, False),
                 ("runtime_s", "Waktu hitung", "detik (skala log)", 3, True)],
                summ, ROUTING_METHODS, (1, 3), (14, 5),
                f"Routing: baseline vs usulan (rata-rata ± simpangan baku, {n_seed} seed)",
                PLOTS / "grafik_routing.png")
    print("routing: tabel + 1 grafik")


if __name__ == "__main__":
    analyze_coverage()
    analyze_routing()
    sys.exit(0)
