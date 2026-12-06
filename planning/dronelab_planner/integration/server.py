"""Server HTTP/JSON planner (hanya pustaka standar Python, tanpa FastAPI).

Jalankan dari folder planning/:
    python -m dronelab_planner.integration.server                     # http://127.0.0.1:8100
    # izinkan panggilan dari browser (pengembangan):
    python -m dronelab_planner.integration.server --port 8100 --cors

Endpoint (JSON; galat berbentuk {"code", "message"} seperti gateway):
    GET  /health            -> {"status": "ok", "planner": "ok", "api_version": "1"}
    POST /api/v1/plan       -> lihat integration/adapter.py::plan_response
Kode galat: bad_json (400), bad_request (400), bad_config (422), bad_problem (422),
unsupported_scenario (422), not_found (404), method_not_allowed (405),
too_large (413), internal (500).
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from dronelab_planner.integration.adapter import API_VERSION, AdapterError, plan_response

MAX_BODY = 1_000_000          # byte
_STATUS = {"bad_json": 400, "bad_request": 400, "bad_config": 422, "bad_problem": 422,
           "unsupported_scenario": 422, "bad_script": 500}


def make_handler(cors: bool, verbose: bool) -> type[BaseHTTPRequestHandler]:
    """Buat kelas handler dengan opsi CORS dan log."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "PlannerB/1.0"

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
            self._send(status, {"code": code, "message": message})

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
                self._send(200, {"status": "ok", "planner": "ok", "api_version": API_VERSION})
            elif path == "/api/v1/plan":
                self._error(405, "method_not_allowed", "gunakan POST untuk /api/v1/plan")
            else:
                self._error(404, "not_found", f"tidak ada jalur {path}")

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path != "/api/v1/plan":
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
                self._send(200, plan_response(body))
            except AdapterError as exc:
                self._error(_STATUS.get(exc.code, 422), exc.code, exc.message)
            # galat tak terduga: jangan bocorkan jejak ke klien
            except Exception:
                traceback.print_exc(file=sys.stderr)
                self._error(500, "internal", "galat internal planner (lihat log server)")

    return Handler


def create_server(host: str = "127.0.0.1", port: int = 8100, cors: bool = False,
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
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8100)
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
