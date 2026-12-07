"""Inferensi kebijakan RL tanpa PyTorch (R6): bobot MLP dari `.npz`, aksi = argmax logit bertopeng.

Berkas `.npz` (dibuat `experiments/rl_train.py`): `w0, b0, w1, b1, ...` lapisan tersembunyi
(tanh), lalu `wa, ba` lapisan aksi. Bobot berbentuk (keluar, masuk) seperti `torch.nn.Linear`.
Berkas `.json` di sebelahnya memuat `model_version`, seed, hash bobot, dan ukuran state/aksi.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np

MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


def models_dir() -> Path:
    """Folder bobot beku; bisa diganti dengan env `DRONELAB_RL_MODELS`."""
    return Path(os.environ.get("DRONELAB_RL_MODELS", str(MODELS_DIR)))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class MaskedPolicy:
    """MLP tanh -> logit; `act(obs, mask)` memilih aksi sah berlogit terbesar (deterministik)."""

    def __init__(self, layers: list[tuple[np.ndarray, np.ndarray]],
                 head: tuple[np.ndarray, np.ndarray], meta: dict[str, Any] | None = None) -> None:
        self.layers = layers
        self.head = head
        self.meta = meta or {}

    @classmethod
    def load(cls, name: str, folder: Path | None = None) -> MaskedPolicy:
        """Muat `<name>.npz` + `<name>.json`; cek hash bobot sama dengan yang dicatat saat beku."""
        folder = folder or models_dir()
        npz, meta_file = folder / f"{name}.npz", folder / f"{name}.json"
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if meta.get("sha256") and meta["sha256"] != file_hash(npz):
            raise ValueError(f"hash bobot {npz.name} tidak cocok dengan {meta_file.name}")
        data = np.load(npz)
        layers = []
        i = 0
        while f"w{i}" in data:
            layers.append((data[f"w{i}"], data[f"b{i}"]))
            i += 1
        return cls(layers, (data["wa"], data["ba"]), meta)

    def logits(self, obs: np.ndarray) -> np.ndarray:
        h = np.asarray(obs, dtype=np.float64)
        for w, b in self.layers:
            h = np.tanh(w @ h + b)
        w, b = self.head
        return w @ h + b

    def act(self, obs: np.ndarray, mask: np.ndarray) -> int:
        if not mask.any():
            raise ValueError("tidak ada aksi sah")
        z = self.logits(obs)
        return int(np.argmax(np.where(mask, z, -np.inf)))


def rollout(env: Any, policy: MaskedPolicy) -> tuple[float, dict[str, Any]]:
    """Mainkan satu episode dengan kebijakan deterministik. Hasil: (total reward, info akhir)."""
    obs, _ = env.reset()
    total, info, done = 0.0, {}, False
    while not done:
        obs, r, done, _, info = env.step(policy.act(obs, env.action_masks()))
        total += r
    return total, info
