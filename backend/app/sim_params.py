"""The simulator's numbers from contracts/sim-params.json, one source for gateway and scorers."""

import json
from pathlib import Path

SIM_PARAMS_PATH = Path(__file__).resolve().parents[1] / "contracts" / "sim-params.json"
SIM_PARAMS: dict = json.loads(SIM_PARAMS_PATH.read_text(encoding="utf-8"))
