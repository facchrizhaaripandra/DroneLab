"""Klien kecil untuk memanggil server planner (pustaka standar; pola sama dengan gateway).

Tidak pernah melempar galat: hasilnya {"ok": True, ...jawaban} atau
{"ok": False, "reason": "offline" | "timeout" | "error", "message": str, "code"?: str}.
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from typing import Any


def request_plan(base_url: str, body: dict[str, Any], timeout: float = 10.0,
                 path: str = "/api/v1/plan") -> dict[str, Any]:
    """POST {base_url}{path} dengan `body`.

    path "/plan": kontrak gateway {scenario, world, goal, params};
    path "/api/v1/plan" (bawaan, format lama): {"config"} atau {"mission"}.
    """
    req = urllib.request.Request(
        base_url.rstrip("/") + path, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return {"ok": True, **json.loads(res.read().decode("utf-8"))}
    except urllib.error.HTTPError as exc:                    # server menjawab dengan galat JSON
        try:
            err = json.loads(exc.read().decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            err = {}
        if isinstance(err, dict) and isinstance(err.get("error"), dict):
            err = err["error"]                               # {"error": {"code", "message"}}
        if not isinstance(err, dict):
            err = {}
        return {"ok": False, "reason": "error", "code": err.get("code", f"http_{exc.code}"),
                "message": err.get("message", f"HTTP {exc.code}")}
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            return {"ok": False, "reason": "timeout",
                    "message": "planner tidak menjawab tepat waktu"}
        return {"ok": False, "reason": "offline", "message": str(exc.reason)}
    except TimeoutError:
        return {"ok": False, "reason": "timeout", "message": "planner tidak menjawab tepat waktu"}
    except (ValueError, OSError) as exc:
        return {"ok": False, "reason": "error", "message": str(exc)}
