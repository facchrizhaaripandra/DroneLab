"""Server HTTP untuk uji, dimuat hanya bila FastAPI dan Uvicorn terpasang.

Tanpa keduanya (mis. job CI `planning` yang hanya memasang numpy, matplotlib, pytest, ruff), uji
server dilewati, bukan menggagalkan seluruh modul uji; uji inti planner tetap jalan.
"""
from __future__ import annotations

from typing import Any

import pytest


def _server_module() -> Any:
    pytest.importorskip("fastapi")
    pytest.importorskip("uvicorn")
    from dronelab_planner.integration import server

    return server


def create_server(**kwargs: Any) -> Any:
    return _server_module().create_server(**kwargs)


def serve_in_thread(server: Any) -> Any:
    return _server_module().serve_in_thread(server)


def server_module() -> Any:
    return _server_module()
