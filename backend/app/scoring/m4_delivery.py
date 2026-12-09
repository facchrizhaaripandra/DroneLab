"""M4: parcel delivery."""

import math

from app.parcelpick import parcels_of
from app.scoring.base import Scorer, ScoringContext, register, time_factor, zone_ms
from app.scoring.jsmath import clamp01, js_fixed, js_num, js_round


@register
class DeliveryScorer(Scorer):
    key = "delivery"
    weight_keys = ("accuracy", "cargo", "time", "battery", "zones")
    progress_events = frozenset({"drop"})

    def score(self, ctx: ScoringContext) -> dict:
        m, fin = ctx.config["mission"], ctx.finish
        completed = fin["reason"] == "completed"
        collisions = sum(1 for e in ctx.log if e["type"] == "collision")
        # Each parcel: the drop event with its id (older logs without ids: the drops in order).
        parcels = parcels_of(m)
        drops = [e for e in ctx.log if e["type"] == "drop"]
        acc = total = 0.0
        got = 0
        for i, p in enumerate(parcels):
            d = next((e for e in drops if e.get("parcel") == p["id"]), None)
            if d is None and i < len(drops) and "parcel" not in drops[i]:
                d = drops[i]
            if d is None:
                continue
            pos = d["pose"]["pos"]
            dist = math.hypot(pos[0] - p["drop"]["x"], pos[2] - p["drop"]["z"])
            acc += clamp01(1 - (dist - 1) / 7)
            total += dist
            got += 1
        n = len(parcels)
        every = n > 0 and got == n
        no_fly_ms = zone_ms(ctx.log, "nofly", fin["t_ms"])
        half = 1 if every else 0.5  # until all parcels are delivered the rest is halved
        if not got:
            acc_text = "paket belum dijatuhkan"
        elif n > 1:
            acc_text = f"{got}/{n} paket, rata-rata {js_fixed(total / got, 1)} m dari pusat zona"
        else:
            acc_text = f"jatuh {js_fixed(total, 1)} m dari pusat zona"
        ctx.add("accuracy", "Ketepatan", acc / n if n else 0, acc_text)
        ctx.add("cargo", "Kondisi barang", (1 - collisions / 3) * half, f"{collisions} tabrakan")
        ctx.add(
            "time",
            "Waktu",
            time_factor(fin["t_ms"], ctx.par_time_s) if every else 0,
            f"acuan {js_num(ctx.par_time_s)} s",
        )
        ctx.add(
            "battery",
            "Baterai tersisa",
            min(1, fin["battery"] / 60) * half,
            f"{js_round(fin['battery'])}% tersisa",
        )
        ctx.add(
            "zones",
            "Kepatuhan zona",
            (1 - no_fly_ms / 5000) * half,
            f"{js_fixed(no_fly_ms / 1000, 1)} s di zona terlarang",
        )
        return {"completed": completed}

    def objectives_met(self, config: dict, log: list[dict]) -> bool:
        need = len(parcels_of(config.get("mission") or {})) or 1
        return sum(1 for e in log if e.get("type") == "drop") >= need
