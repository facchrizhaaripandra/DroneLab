"""Server HTTP/JSON planner (hanya pustaka standar Python, tanpa FastAPI).

Jalankan dari folder planning/:
    python -m dronelab_planner.integration.server            # http://127.0.0.1:8001
    python -m dronelab_planner.integration.server --port 8001 --cors --verbose
Port dan host bawaan bisa diganti lewat variabel lingkungan PLANNER_PORT dan PLANNER_HOST.

Endpoint (JSON):
    GET  /health        -> {"status": "ok", "planner": "ok", "api_version": "1",
                            "contract": "0.2.1"}
    POST /plan          -> kontrak gateway v0.2.1, lihat integration/contract.py::plan_gateway
    POST /api/v1/plan   -> format lama {config} | {mission}, lihat adapter.py::plan_response
Semua galat berbentuk {"error": {"code": ..., "message": ...}} seperti gateway:
bad_json 400, bad_request 400, not_found 404, method_not_allowed 405, too_large 413,
bad_config/bad_problem/unsupported_scenario/unknown_world 422, internal 500,
planner_timeout 504.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import traceback
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from dronelab_planner.integration.adapter import API_VERSION, AdapterError, plan_response
from dronelab_planner.integration.contract import CONTRACT_VERSION, plan_gateway, status_of

MAX_BODY = 1_000_000          # byte
DEFAULT_PORT = 8001
DEFAULT_HOST = "127.0.0.1"

# jalur POST -> fungsi penjawab
ROUTES: dict[str, Callable[[Any], dict[str, Any]]] = {
    "/plan": plan_gateway,
    "/api/v1/plan": plan_response,   # alias lama (format {config} | {mission})
}


def make_handler(cors: bool, verbose: bool) -> type[BaseHTTPRequestHandler]:
    """Buat kelas handler dengan opsi CORS dan log."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "PlannerB/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401 - log hanya bila verbose
            if verbose:
                sys.stderr.write("[planner] " + fmt % args + "\n")

        # ---- util ----------------------------------------------------------
        def _send(self, status: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            if cors:
                self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status: int, code: str, message: str) -> None:
            self._send(status, {"error": {"code": code, "message": message}})

        # ---- metode --------------------------------------------------------
        def do_OPTIONS(self) -> None:  # noqa: N802 - praflight CORS
            self.send_response(204)
            if cors:
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/health", "/api/v1/health"):
                self._send(200, {"status": "ok", "planner": "ok", "api_version": API_VERSION,
                                 "contract": CONTRACT_VERSION})
            elif path in ROUTES:
                self._error(405, "method_not_allowed", f"gunakan POST untuk {path}")
            else:
                self._error(404, "not_found", f"tidak ada jalur {path}")

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            handler = ROUTES.get(path)
            if handler is None:
                self._error(404, "not_found", f"tidak ada jalur {path}")
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._error(400, "bad_request", "Content-Length tidak valid")
                return
            if length > MAX_BODY:
                self._error(413, "too_large", f"isi permintaan > {MAX_BODY} byte")
                return
            raw = self.rfile.read(length) if length else b""
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._error(400, "bad_json", f"JSON tidak valid: {exc}")
                return
            try:
                self._send(200, handler(body))
            except AdapterError as exc:
                self._error(status_of(exc), exc.code, exc.message)
            # galat tak terduga: jangan bocorkan jejak ke klien
            except Exception:
                traceback.print_exc(file=sys.stderr)
                self._error(500, "internal", "galat internal planner (lihat log server)")

    return Handler


def create_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, cors: bool = False,
                  verbose: bool = False) -> ThreadingHTTPServer:
    """Buat (belum menjalankan) server. port=0 -> port bebas acak (untuk uji)."""
    return ThreadingHTTPServer((host, port), make_handler(cors, verbose))


def serve_in_thread(server: ThreadingHTTPServer) -> threading.Thread:
    """Jalankan `server` di thread latar (dipakai uji)."""
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return t


def main() -> None:
    ap = argparse.ArgumentParser(description="Server HTTP/JSON planner B")
    ap.add_argument("--host", default=os.environ.get("PLANNER_HOST", DEFAULT_HOST))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PLANNER_PORT", DEFAULT_PORT)))
    ap.add_argument("--cors", action="store_true", help="izinkan CORS (pengembangan)")
    ap.add_argument("--verbose", action="store_true", help="log setiap permintaan")
    args = ap.parse_args()
    server = create_server(args.host, args.port, args.cors, args.verbose)
    print(f"Planner B siap di http://{args.host}:{server.server_address[1]}  "
          "(Ctrl+C untuk berhenti)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nberhenti")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
