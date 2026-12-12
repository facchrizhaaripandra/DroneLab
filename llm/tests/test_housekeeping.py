"""Folder llm/ bisa dijalankan dari clone bersih.

Berkas yang disebut README ada, port 8002 dari satu variabel, satu modul planner.
"""

import importlib
import re

import dronelab_adapter as adapter
from conftest import LLM, ROOT

# Berkas yang dibuat saat skrip dijalankan (hasil evaluasi), jadi boleh belum ada di clone bersih.
GENERATED = {"eval_result.json", "ringkasan.md", "konfigurasi.json", "hasil.csv", "detail.jsonl"}


def test_readme_names_only_files_that_exist():
    readme = (LLM / "README.md").read_text(encoding="utf-8")
    names = re.findall(r"`([\w./\\-]+\.(?:bat|py|html|json|txt|md|ps1|mjs))`", readme)
    missing = sorted(
        {
            n
            for n in names
            if n.replace("\\", "/").split("/")[-1] not in GENERATED
            and not (LLM / n.replace("\\", "/")).exists()
            and not (ROOT / n.replace("\\", "/")).exists()
            and not any(LLM.rglob(n.replace("\\", "/").split("/")[-1]))
        }
    )
    assert missing == []


def test_readme_mentions_no_local_dronelab_copy():
    readme = (LLM / "README.md").read_text(encoding="utf-8")
    # folder salinan simulator "dronelab/"; nama hasil evaluasi "...-dronelab/" boleh
    assert re.findall(r"(?<![\w-])dronelab[/\\]", readme) == []


def test_there_is_one_planner_module_on_the_path():
    assert not (LLM / "planner.py").exists()
    assert importlib.import_module("route_planner").compile_route


def test_core_requirements_leave_out_the_heavy_vision_packages():
    core = (LLM / "requirements-core.txt").read_text(encoding="utf-8").lower()
    full = (LLM / "requirements.txt").read_text(encoding="utf-8").lower()
    assert not re.search(r"ultralytics|opencv|torch", core)
    assert "-r requirements-core.txt" in full and "ultralytics" in full


def test_the_ai_service_is_started_on_8002_from_one_variable():
    for bat in LLM.glob("*.bat"):
        text = bat.read_text(encoding="utf-8")
        for line in text.splitlines():
            if "uvicorn main:app" in line:
                assert "--port %AI_PORT%" in line, f"{bat.name}: {line}"
        if "%AI_PORT%" in text:
            assert "set AI_PORT=8002" in text, bat.name
    html = (LLM / "index.html").read_text(encoding="utf-8")
    assert "localhost:8000" not in html and "localhost:8002" in html
    readme = (LLM / "README.md").read_text(encoding="utf-8")
    for line in readme.splitlines():
        if "uvicorn main:app" in line:
            assert "--port 8002" in line, line


def test_worlds_default_to_this_repo():
    assert adapter._default_worlds() == ROOT / "backend" / "worlds"
