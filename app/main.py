"""API và giao diện web. Chỉ phục vụ trên máy cục bộ."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import backtest, phone
from .binance import INTERVAL_MS, PROD_URL, BinanceClient, BinanceError, UnknownResult
from .config import NUMBERS, PRESETS, ROOT, ConfigError, load_env, validate
from .engine import Engine
from .scanner import EXTREME, STRONG
from .store import Store
from .strategies import STRATEGIES
from .views import add_error_handlers, engine, router

STATIC = Path(__file__).parent / "static"
LOCAL = {"127.0.0.1", "localhost"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_env()
    data = Path(os.environ.get("BOT_DATA_DIR", ROOT / "data"))
    data.mkdir(parents=True, exist_ok=True)
    app.state.engine = Engine(Store(data / "bot.db"))
    app.state.public = BinanceClient(PROD_URL)
    app.state.engine.launch()
    servers = phone.launch(app.state.engine, data)
    yield
    for server in servers:
        await server.stop()
    await app.state.engine.shutdown()
    await app.state.public.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
add_error_handlers(app)


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Chặn trang web khác trong trình duyệt điều khiển bot (CSRF, DNS rebinding)."""
    host = urlsplit("//" + request.headers.get("host", "")).hostname
    origin = request.headers.get("origin")
    bad_origin = origin and urlsplit(origin).netloc != request.headers.get("host")
    if host not in LOCAL or bad_origin or (request.method != "GET" and request.headers.get("x-bot") != "1"):
        return JSONResponse({"error": "Yêu cầu bị từ chối"}, 403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self' wss://fstream.binance.com wss://demo-fstream.binance.com; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/meta")
async def meta(request: Request):
    try:
        symbols = sorted(await request.app.state.public.rules())
    except (BinanceError, UnknownResult):
        symbols = []
    return {
        "strategies": {k: {x: v[x] for x in ("name", "desc", "params")} for k, v in STRATEGIES.items()},
        "numbers": {k: {"min": v[1], "max": v[2], "int": v[3] is int} for k, v in NUMBERS.items()},
        "intervals": list(INTERVAL_MS), "symbols": symbols,
        "presets": PRESETS,
        "tiers": {"strong": STRONG, "extreme": EXTREME},
    }


@app.put("/api/config")
async def set_config(request: Request, body: dict = Body()):
    return await engine(request).configure(body)


@app.post("/api/paper/reset")
async def reset(request: Request):
    await engine(request).reset_paper()
    return {"ok": True}


@app.post("/api/backtest")
async def run_backtest(request: Request, body: dict = Body()):
    cfg = validate(body.get("config", {}), engine(request).cfg)
    symbol = str(body.get("symbol", "")).strip().upper()
    spread = next((r["spread"] for r in engine(request).market if r["symbol"] == symbol), 0.0)
    cfg["slippage_pct"] = max(cfg["slippage_pct"], spread)
    bars = body.get("bars", 3000)
    if not isinstance(bars, int) or not 300 <= bars <= 20_000:
        raise ConfigError("Số nến phải từ 300 đến 20000")
    client: BinanceClient = request.app.state.public
    rules = (await client.rules()).get(symbol)
    if not rules:
        raise ConfigError(f"Không tìm thấy cặp {symbol}")
    data = await client.history(symbol, cfg["interval"], bars)
    if len(data) < 300:
        raise ConfigError("Không đủ dữ liệu lịch sử cho cặp này")
    return {"symbol": symbol, "interval": cfg["interval"], "slippage_pct": cfg["slippage_pct"],
            **backtest.run(data, rules, cfg)}


@app.get("/api/phone")
async def phone_link(request: Request):
    return phone.link(engine(request).store)


@app.post("/api/phone/reset")
async def phone_reset(request: Request):
    phone.new_key(engine(request).store)
    return phone.link(engine(request).store)


app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
