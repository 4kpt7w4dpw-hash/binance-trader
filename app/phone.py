"""Cổng riêng cho điện thoại, dùng chung Engine với giao diện máy tính.

Cổng này mở ra mạng nội bộ nên kết nối được mã hóa (HTTPS) và mọi lời gọi phải kèm khóa truy cập. Chứng chỉ do bot tự tạo;
app được ghi sẵn dấu vân tay của nó để biết đang nói chuyện đúng server. Cổng này chỉ có các API trong views.py: không có API nào
đọc được API key, đặt lệnh tùy ý hay đổi từng thông số rủi ro.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import os
import secrets
import socket
import ssl
import subprocess
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .engine import Engine
from .store import Store
from .views import add_error_handlers, router

STATIC = Path(__file__).parent / "static"
TUNNEL_PORT = 8790

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
add_error_handlers(app)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)  # điện thoại hỏi 3 giây một lần, nén còn khoảng 1/4


def new_key(store: Store) -> str:
    key = secrets.token_urlsafe(24)
    store.set("phone_key", key)
    return key


def get_key(store: Store) -> str:
    return store.get("phone_key") or new_key(store)


@app.middleware("http")
async def paired_only(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        given = request.headers.get("x-key", "").encode()
        if not secrets.compare_digest(given, get_key(request.app.state.engine.store).encode()):
            return JSONResponse({"error": "Khóa truy cập không đúng"}, 401)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self' wss://fstream.binance.com wss://demo-fstream.binance.com; "
        "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/")
async def index():
    return FileResponse(STATIC / "phone.html")


app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def link(store: Store) -> dict:
    """Địa chỉ để ghi vào app iPhone (ios/connect.sh). Khóa nằm sau dấu # nên không bị gửi đi khi mở trang."""
    if domain := os.environ.get("APP_DOMAIN"):  # qua Cloudflare: chứng chỉ công khai, không cần dấu vân tay
        return {"links": [f"https://{domain}/#k={get_key(store)}"]}
    port, hosts = os.environ.get("PHONE_PORT"), os.environ.get("PHONE_HOSTS", "").split()
    mark = getattr(app.state, "fingerprint", None)
    if not port or not hosts or not mark:
        return {"links": []}
    return {"links": [f"https://{h}:{port}/#k={get_key(store)}&c={mark}" for h in hosts]}


def certificate(folder: Path) -> tuple[Path, Path, str]:
    """Chứng chỉ tự ký, tạo một lần rồi dùng mãi. Trả về (chứng chỉ, khóa, dấu vân tay)."""
    cert, key = folder / "phone-cert.pem", folder / "phone-key.pem"
    if not cert.exists() or not key.exists():
        key.touch(mode=0o600)
        key.chmod(0o600)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "3650",
                        "-subj", "/CN=futures-bot", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True, timeout=30)
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).digest()
    return cert, key, base64.urlsafe_b64encode(digest).decode().rstrip("=")


class PhoneServer(uvicorn.Server):
    """Chạy chung vòng lặp với bot, nên không được giành tín hiệu tắt của server chính."""

    capture_signals = contextlib.nullcontext

    def begin(self, sock: socket.socket) -> None:
        self.task = asyncio.create_task(self.serve(sockets=[sock]))

    async def stop(self) -> None:
        self.should_exit = True
        await asyncio.gather(self.task, return_exceptions=True)


def _listen(engine: Engine, port: int, **tls) -> PhoneServer | None:
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:  # cổng bận thì bot vẫn phải chạy bình thường
        sock.bind(("0.0.0.0", port))
    except OSError as e:
        sock.close()
        engine.log("warn", f"Không mở được cổng {port} cho điện thoại ({e.strerror})")
        return None
    server = PhoneServer(uvicorn.Config(app, access_log=False, log_config=None, lifespan="off", timeout_graceful_shutdown=2, **tls))
    server.begin(sock)
    return server


def launch(engine: Engine, folder: Path) -> list[PhoneServer]:
    port = os.environ.get("PHONE_PORT")
    if not port:
        return []
    app.state.engine = engine
    servers = []
    try:
        cert, key, app.state.fingerprint = certificate(folder)
        servers.append(_listen(engine, int(port), ssl_certfile=cert, ssl_keyfile=key))
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        engine.log("warn", f"Không tạo được chứng chỉ cho điện thoại ({type(e).__name__})")
    if os.environ.get("APP_DOMAIN"):
        # Cho Cloudflare Tunnel, nằm cùng mạng Docker nội bộ. compose.yaml không mở cổng này ra ngoài.
        servers.append(_listen(engine, TUNNEL_PORT))
    return [s for s in servers if s]
