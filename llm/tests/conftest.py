"""Bersama untuk tes llm/: layanan /command tanpa Ollama, YOLO, cv2, dan tanpa planner sungguhan."""

import copy
import json
import os
import sys
import tempfile
from pathlib import Path

# Sebelum navigator diimpor: Ollama di port tertutup (tes tidak bergantung pada Ollama yang mungkin
# menyala di komputer ini), log di folder sementara, YOLO tidak dipanaskan di latar belakang.
os.environ["OLLAMA_URL"] = "http://127.0.0.1:9"
os.environ["LOG_DIR"] = tempfile.mkdtemp(prefix="llm-tes-log-")
os.environ["YOLO_PRELOAD"] = "0"

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

LLM = Path(__file__).resolve().parents[1]
ROOT = LLM.parent
for p in (str(LLM), str(ROOT / "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)

import dronelab_adapter as adapter  # noqa: E402
from navigator import MissionIntent  # noqa: E402

WORLDS = ROOT / "backend" / "worlds"


def stored_world(name: str) -> dict:
    """Berkas dunia dalam bentuk context.world yang dikirim gateway."""
    w = json.loads((WORLDS / f"{name}.json").read_text(encoding="utf-8"))
    return {
        k: copy.deepcopy(w.get(k)) for k in ("mission_id", "variant", "seed", "limits", "config")
    }


@pytest.fixture
def ai(monkeypatch):
    """LLM dan planner tiruan.

    seen["intent"] = jawaban LLM, seen["plan_reply"] = jawaban /plan (None = planner mati).
    """
    app = FastAPI()
    app.include_router(adapter.router)
    seen = {
        "scenes": [],
        "logs": [],
        "intent": MissionIntent(needs_clarification=True),
        "plan_reply": None,
    }

    def fake_llm(_text, scene):
        seen["scenes"].append(scene)
        return seen["intent"], {"model": "tiruan", "latency_ms": 0}

    def fake_plan(mission_id, world, goal, _text, context):
        seen["plan"] = {"mission_id": mission_id, "world": world, "goal": goal, "context": context}
        reply = seen["plan_reply"]
        return (
            (copy.deepcopy(reply), "planner tiruan")
            if reply is not None
            else (None, "planner tiruan mati")
        )

    monkeypatch.setattr(adapter, "call_ollama", fake_llm)
    monkeypatch.setattr(adapter, "request_plan", fake_plan)
    monkeypatch.setitem(adapter._hooks, "write_log", seen["logs"].append)
    client = TestClient(app)

    def command(text, **context):
        return client.post("/command", json={"text": text, "context": context})

    seen["command"] = command
    return seen
