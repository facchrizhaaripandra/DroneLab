"""Server HTTP/JSON planner di atas FastAPI + Uvicorn (sama dengan gateway A di `backend/`).

Jalankan dari folder planning/:
    python -m dronelab_planner.integration.server            # http://127.0.0.1:8001
    python -m dronelab_planner.integration.server --port 8001 --cors --verbose
    uvicorn dronelab_planner.integration.server:app --port 8001   # setara, tanpa CORS
Port dan host bawaan bisa diganti lewat variabel lingkungan PLANNER_PORT dan PLANNER_HOST.
Dokumentasi interaktif: http://127.0.0.1:8001/docs.

Endpoint (JSON):
    GET  /health        -> {"status": "ok", "planner": "ok", "api_version": "1",
                            "contract": "0.2.2"}
    POST /plan          -> kontrak gateway v0.2.2, lihat integration/contract.py::plan_gateway
    POST /api/v1/plan   -> format lama {config} | {mission}, lihat adapter.py::plan_response
Semua galat berbentuk {"error": {"code": ..., "message": ...}} seperti gateway:
bad_json 400, bad_request 400, not_found 404, method_not_allowed 405, too_large 413,
bad_config/bad_problem/unsupported_scenario/unknown_world 422, internal 500,
planner_timeout 504.

Isi permintaan dibaca mentah lalu diteruskan ke `plan_gateway` / `plan_response`, yang sudah
memvalidasi sendiri dan memberi kode galat kontrak. Model Pydantic tidak dipakai di sini agar
pesan galat tetap sama dengan kontrak. Perencanaan (CPU) dijalankan di threadpool.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
import traceback
from collections.abc import Callable
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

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

log = logging.getLogger("planner")


class PlannerJSON(JSONResponse):
    """JSON UTF-8 apa adanya (tanpa escape non-ASCII); NaN/Inf ditolak seperti sebelumnya."""

    def render(self, content: Any) -> bytes:
        return json.dumps(content, ensure_ascii=False, allow_nan=False).encode("utf-8")


def error(status: int, code: str, message: str) -> PlannerJSON:
    return PlannerJSON({"error": {"code": code, "message": message}}, status_code=status)


def create_app(cors: bool = False, verbose: bool = False) -> FastAPI:
    """Aplikasi FastAPI planner B."""
    app = FastAPI(title="DroneLab Planner B", version=CONTRACT_VERSION,
                  default_response_class=PlannerJSON)
    if cors:
        app.add_middleware(CORSMiddleware, allow_origins=["*"],
                           allow_methods=["GET", "POST", "OPTIONS"],
                           allow_headers=["Content-Type"])

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        path = request.url.path
        # 405 hanya untuk jalur yang ada (rute OPTIONS menangkap semua jalur)
        if exc.status_code == 405 and path in ROUTES:
            return error(405, "method_not_allowed", f"gunakan POST untuk {path}")
        if exc.status_code in (404, 405):
            return error(404, "not_found", f"tidak ada jalur {path}")
        return error(exc.status_code, "bad_request", str(exc.detail))

    if verbose:
        @app.middleware("http")
        async def log_requests(request: Request, call_next: Any) -> Response:
            response = await call_next(request)
            sys.stderr.write(f"[planner] {request.method} {request.url.path} "
                             f"{response.status_code}\n")
            return response

    @app.options("/{path:path}", include_in_schema=False)
    def options(path: str) -> Response:
        # praflight browser (Origin + Access-Control-Request-Method) dijawab CORSMiddleware;
        # OPTIONS lain tetap 204 seperti server lama
        headers = {}
        if cors:
            headers = {"Access-Control-Allow-Origin": "*",
                       "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                       "Access-Control-Allow-Headers": "Content-Type"}
        return Response(status_code=204, headers=headers)

    @app.get("/health")
    @app.get("/api/v1/health", include_in_schema=False)
    def health() -> dict[str, Any]:
        return {"status": "ok", "planner": "ok", "api_version": API_VERSION,
                "contract": CONTRACT_VERSION}

    def make_endpoint(handler: Callable[[Any], dict[str, Any]]) -> Callable[..., Any]:
        async def endpoint(request: Request) -> Response:
            try:
                length = int(request.headers.get("content-length") or 0)
            except ValueError:
                return error(400, "bad_request", "Content-Length tidak valid")
            if length > MAX_BODY:
                return error(413, "too_large", f"isi permintaan > {MAX_BODY} byte")
            raw = await request.body()
            if len(raw) > MAX_BODY:
                return error(413, "too_large", f"isi permintaan > {MAX_BODY} byte")
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                return error(400, "bad_json", f"JSON tidak valid: {exc}")
            try:
                return PlannerJSON(await run_in_threadpool(handler, body))
            except AdapterError as exc:
                return error(status_of(exc), exc.code, exc.message)
            # galat tak terduga: jangan bocorkan jejak ke klien
            except Exception:
                traceback.print_exc(file=sys.stderr)
                return error(500, "internal", "galat internal planner (lihat log server)")
        return endpoint

    for path, handler in ROUTES.items():
        app.add_api_route(path, make_endpoint(handler), methods=["POST"],
                          summary=handler.__doc__.splitlines()[0] if handler.__doc__ else None)
    return app


app = create_app(cors=os.environ.get("PLANNER_CORS") == "1")


class PlannerServer:
    """Uvicorn pada soket yang sudah terikat (port=0 -> port acak diketahui sebelum jalan).

    Antarmukanya mirip `http.server` (server_address, serve_forever, shutdown, server_close),
    sehingga uji dan pemanggil lama tidak berubah.
    """

    def __init__(self, host: str, port: int, cors: bool, verbose: bool) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.server_address = self.sock.getsockname()
        config = uvicorn.Config(create_app(cors, verbose), log_level="info" if verbose else
                                "warning", access_log=False, lifespan="off")
        self.uvicorn = uvicorn.Server(config)
        self._done = threading.Event()

    def serve_forever(self) -> None:
        try:
            self.uvicorn.run(sockets=[self.sock])
        finally:
            self._done.set()

    def shutdown(self) -> None:
        self.uvicorn.should_exit = True
        self._done.wait(timeout=10)

    def server_close(self) -> None:
        self.sock.close()


def create_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, cors: bool = False,
                  verbose: bool = False) -> PlannerServer:
    """Buat (belum menjalankan) server. port=0 -> port bebas acak (untuk uji)."""
    return PlannerServer(host, port, cors, verbose)


def serve_in_thread(server: PlannerServer) -> threading.Thread:
    """Jalankan `server` di thread latar (dipakai uji); kembali setelah server siap."""
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    for _ in range(500):
        if server.uvicorn.started or not t.is_alive():
            break
        threading.Event().wait(0.01)
    return t


def main() -> None:
    ap = argparse.ArgumentParser(description="Server HTTP/JSON planner B (FastAPI)")
    ap.add_argument("--host", default=os.environ.get("PLANNER_HOST", DEFAULT_HOST))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PLANNER_PORT", DEFAULT_PORT)))
    ap.add_argument("--cors", action="store_true", help="izinkan CORS (pengembangan)")
    ap.add_argument("--verbose", action="store_true", help="log setiap permintaan")
    ap.add_argument("--planner", choices=("classical", "rl"), default=None,
                    help="planner bila permintaan tidak mengirim params.planner "
                         "(sama dengan env DRONELAB_PLANNER; bawaan classical)")
    args = ap.parse_args()
    if args.planner:
        os.environ["DRONELAB_PLANNER"] = args.planner
    server = create_server(args.host, args.port, args.cors, args.verbose)
    from dronelab_planner.integration.contract import default_planner
    print(f"Planner B siap di http://{args.host}:{server.server_address[1]}  "
          f"(planner bawaan: {default_planner()}; Ctrl+C untuk berhenti; dokumentasi di /docs)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nberhenti")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
