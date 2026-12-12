"""R4: latih kebijakan RL (MaskablePPO, CPU) dan bekukan ke `planning/models/` (R7).

    python experiments/rl_train.py --task delivery --steps 60000 --seed 0
    python experiments/rl_train.py --task coverage --steps 40000 --seed 0

Kurikulum: dunia acak ber-seed (`rl/worlds.py`) dicampur dunia uji gateway (coverage: sawah, lahan;
delivery: kota, acak) dengan peluang `--gateway-share`. Seed dunia latih 0..99999; seed uji
(`EVAL_SEEDS`) tidak pernah dipakai saat latih. Hasil:
  models/rl_<task>.npz   bobot MLP (dibaca rl/policy.py tanpa PyTorch)
  models/rl_<task>.json  model_version, seed, langkah, hyperparameter, sha256, hasil uji
  experiments/results/rl/<task>_kurva.csv   kurva belajar (rata-rata reward episode)
Butuh: torch (CPU), gymnasium, stable-baselines3, sb3-contrib (tidak dipakai layanan).
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
PLANNING = HERE.parent
sys.path.insert(0, str(PLANNING))

from dronelab_planner.rl.env_coverage import (  # noqa: E402
    EXTRA,
    MAX_LANES,
    CoverageEnv,
    best_config,
    quick_config,
)
from dronelab_planner.rl.env_delivery import MAX_NODES, DeliveryEnv  # noqa: E402
from dronelab_planner.rl.policy import MaskedPolicy, file_hash, models_dir, rollout  # noqa: E402
from dronelab_planner.rl.worlds import (  # noqa: E402
    curriculum_wind,
    gateway_problem,
    random_delivery,
    random_field,
)

EVAL_SEEDS = range(1_000_000, 1_000_050)
GATEWAY = {"coverage": ("m3_agri", ("sawah", "lahan")),
           "delivery": ("m4_delivery", ("kota", "acak"))}
# angin dunia gateway M3 (R10-3): tenang + dua angin uji paritas
GATEWAY_WINDS = (None, {"speed": 3.0, "dir": 90.0}, {"speed": 4.5, "dir": 225.0})
VERSION = {"coverage": 3, "delivery": 1}      # v2: state + angin; v3: reward = perkiraan skor M3


def make_env(task: str, seed: int) -> Any:
    if task == "coverage":
        prob = random_field(seed, wind=curriculum_wind(seed))
        return CoverageEnv(prob, quick_config(prob))
    return DeliveryEnv(random_delivery(seed))


def gateway_envs(task: str) -> list[tuple[str, Any]]:
    scen, variants = GATEWAY[task]
    out = []
    for v in variants:
        if task == "coverage":
            for w in GATEWAY_WINDS:
                prob, pre = gateway_problem(scen, v, **({"wind": w} if w else {}))
                name = v if w is None else f"{v} angin {w['speed']:g}/{w['dir']:g}"
                out.append((name, CoverageEnv(prob, best_config(prob, pre.options),
                                              pre.postprocess)))
        else:
            prob, pre = gateway_problem(scen, v)
            out.append((v, DeliveryEnv(prob)))
    return out


def classical_return(env: Any, task: str) -> float:
    """Reward episode bila urutan planner klasik yang dimainkan (pembanding)."""
    env.reset()
    if task == "coverage":
        actions = [2 * i + int(r) for i, r in env.classical_order()]
    else:
        from dronelab_planner.routing.clarke_wright import clarke_wright
        from dronelab_planner.routing.local_search import improve

        actions = improve(env.inst, clarke_wright(env.inst), time_limit=2.0)
    total = 0.0
    for a in actions:
        if task == "coverage" and not env.action_masks()[a]:
            a ^= 1        # arah klasik tanpa ancang-ancang lurus (ditopeng untuk RL): arah sebaliknya
        _, r, _, _, _ = env.step(a)
        total += r
    return total


def export(model: Any, path: Path) -> None:
    """Simpan lapisan kebijakan MaskablePPO (mlp_extractor.policy_net + action_net) ke .npz."""
    import torch

    arrays: dict[str, np.ndarray] = {}
    k = 0
    for layer in model.policy.mlp_extractor.policy_net:
        if isinstance(layer, torch.nn.Linear):
            arrays[f"w{k}"] = layer.weight.detach().cpu().numpy().astype(np.float64)
            arrays[f"b{k}"] = layer.bias.detach().cpu().numpy().astype(np.float64)
            k += 1
        elif not isinstance(layer, torch.nn.Tanh):
            raise ValueError(f"lapisan {layer} tidak didukung inferensi numpy")
    arrays["wa"] = model.policy.action_net.weight.detach().cpu().numpy().astype(np.float64)
    arrays["ba"] = model.policy.action_net.bias.detach().cpu().numpy().astype(np.float64)
    np.savez(path, **arrays)


def evaluate(task: str, policy: MaskedPolicy) -> dict[str, Any]:
    """Uji pada seed yang tidak dipakai latih dan pada dunia gateway: reward RL vs klasik."""
    rl, cl = [], []
    for s in EVAL_SEEDS:
        rl.append(rollout(make_env(task, s), policy)[0])
        cl.append(classical_return(make_env(task, s), task))
    rl_a, cl_a = np.array(rl), np.array(cl)
    out: dict[str, Any] = {
        "eval_seeds": [EVAL_SEEDS.start, EVAL_SEEDS.stop - 1],
        "rl_mean": float(rl_a.mean()), "classical_mean": float(cl_a.mean()),
        "rl_better": int((rl_a > cl_a + 1e-6).sum()),
        "equal": int((abs(rl_a - cl_a) <= 1e-6).sum()),
        "rl_worse": int((rl_a < cl_a - 1e-6).sum()), "gateway": {},
    }
    for name, env in gateway_envs(task):
        r, info = rollout(env, policy)
        c = classical_return(env, task)
        out["gateway"][name] = {"rl": r, "classical": c, "order": info.get("order")}
    return out


def train(task: str, steps: int, seed: int, gateway_share: float, out_dir: Path) -> dict[str, Any]:
    import gymnasium as gym
    import torch
    from sb3_contrib import MaskablePPO
    from stable_baselines3.common.callbacks import BaseCallback

    torch.set_num_threads(max(1, torch.get_num_threads()))
    rng = random.Random(seed)
    fixed = gateway_envs(task)
    if task == "coverage":
        size = (6 * MAX_LANES + EXTRA, 2 * MAX_LANES)
    else:
        size = (6 * MAX_NODES + 4, MAX_NODES)

    class Wrapped(gym.Env):
        metadata: dict[str, Any] = {}

        def __init__(self) -> None:
            self.observation_space = gym.spaces.Box(-10.0, 10.0, (size[0],), np.float32)
            self.action_space = gym.spaces.Discrete(size[1])
            self.env: Any = None

        def reset(self, *, seed: int | None = None, options: Any = None):  # type: ignore[override]
            if fixed and rng.random() < gateway_share:
                self.env = rng.choice(fixed)[1]
            else:
                while True:
                    try:
                        self.env = make_env(task, rng.randrange(100_000))
                        break
                    except ValueError:
                        continue                         # lahan tanpa lajur sah, dsb.
            return self.env.reset()

        def step(self, action: int):  # type: ignore[override]
            return self.env.step(int(action))

        def action_masks(self) -> np.ndarray:
            return self.env.action_masks()

    curve: list[tuple[int, float]] = []

    class Curve(BaseCallback):
        def _on_step(self) -> bool:
            for info in self.locals.get("infos", []):
                if "episode" in info:
                    curve.append((self.num_timesteps, float(info["episode"]["r"])))
            return True

    from stable_baselines3.common.monitor import Monitor

    env = Monitor(Wrapped())
    hp = {"learning_rate": 3e-4, "n_steps": 1024, "batch_size": 128, "gamma": 1.0,
          "ent_coef": 0.01, "net_arch": [64, 64]}
    model = MaskablePPO("MlpPolicy", env, seed=seed, verbose=0, learning_rate=hp["learning_rate"],
                        n_steps=hp["n_steps"], batch_size=hp["batch_size"], gamma=hp["gamma"],
                        ent_coef=hp["ent_coef"], policy_kwargs={"net_arch": hp["net_arch"]},
                        device="cpu")
    t0 = time.perf_counter()
    model.learn(total_timesteps=steps, callback=Curve())
    train_s = time.perf_counter() - t0

    out_dir.mkdir(parents=True, exist_ok=True)
    npz = out_dir / f"rl_{task}.npz"
    export(model, npz)
    meta = {"task": task, "model_version": f"rl_{task}-v{VERSION[task]}-s{seed}", "seed": seed, "steps": steps,
            "train_seconds": round(train_s, 1), "algorithm": "MaskablePPO (sb3-contrib)",
            "hyperparameters": hp, "observation_size": size[0], "action_size": size[1],
            "gateway_share": gateway_share, "sha256": file_hash(npz)}
    (out_dir / f"rl_{task}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    policy = MaskedPolicy.load(f"rl_{task}", out_dir)
    # inferensi numpy harus sama dengan kebijakan PyTorch (aksi deterministik)
    probe = make_env(task, EVAL_SEEDS.start)
    obs, _ = probe.reset()
    mask = probe.action_masks()
    a_torch, _ = model.predict(obs, action_masks=mask, deterministic=True)
    if int(a_torch) != policy.act(obs, mask):
        raise RuntimeError("aksi inferensi numpy berbeda dengan PyTorch")
    meta["evaluation"] = evaluate(task, policy)
    (out_dir / f"rl_{task}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    # kurva ke results/rl hanya untuk model yang dibekukan; latih coba ke folder --out
    res = HERE / "results" / "rl" if out_dir.resolve() == models_dir().resolve() else out_dir
    res.mkdir(parents=True, exist_ok=True)
    with (res / f"{task}_kurva.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["langkah", "reward_episode"])
        w.writerows(curve)
    return meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--task", choices=("coverage", "delivery"), required=True)
    ap.add_argument("--steps", type=int, default=50_000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--gateway-share", type=float, default=0.2)
    ap.add_argument("--out", default=str(models_dir()))
    args = ap.parse_args(argv)
    meta = train(args.task, args.steps, args.seed, args.gateway_share, Path(args.out))
    print(json.dumps({k: meta[k] for k in ("model_version", "train_seconds", "evaluation")},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
