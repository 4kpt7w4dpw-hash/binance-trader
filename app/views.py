"""Các API dùng chung cho giao diện máy tính và điện thoại: xem số liệu, chạy/dừng bot, đóng vị thế, đổi chế độ và key."""
from __future__ import annotations

import os
import re

from fastapi import APIRouter, Body, FastAPI, Request
from fastapi.responses import JSONResponse

from . import setkey
from .binance import BinanceError, UnknownResult
from .config import ENV_FILE, PRESETS, ConfigError, credentials
from .engine import Engine
from .risk import Skip
from .scanner import rejection
from .strategies import signals

router = APIRouter(prefix="/api")
STYLES = ("extreme", "many")  # các kiểu chơi cho chọn trên giao diện


def engine(request: Request) -> Engine:
    return request.app.state.engine


def add_error_handlers(app: FastAPI) -> None:
    for kind, code in ((ConfigError, 400), (Skip, 400), (BinanceError, 502), (UnknownResult, 502)):
        async def handler(_: Request, e: Exception, code: int = code):
            return JSONResponse({"error": str(e)}, code)
        app.add_exception_handler(kind, handler)


@router.get("/state")
async def state(request: Request):
    e = engine(request)
    prices, unreal = e.prices(), e.account.unrealized if e.account else {}
    stats = e.store.stats(e.mode)
    return {
        "config": e.cfg, "symbols": e.symbols(), "running": e.running, "has_key": e.has_key(), "error": e.error, "gap": e.gap, "last_ok": e.last_ok,
        "equity": e.account.equity if e.account else None,
        "available": e.account.available if e.account else None,
        "daily_pnl": e.daily_pnl(), "daily_limit_hit": e.daily_limit_hit(),
        "total_pnl": stats["pnl"], "trades": stats["n"], "wins": stats["wins"],
        "positions": [{**p, "price": prices.get(p["symbol"]), "unrealized": unreal.get(p["symbol"])}
                      for p in e.store.active(e.mode)],
        "history": e.store.closed(e.mode), "logs": e.store.logs(), "notices": e.store.notices(), "prices": prices,
        "weight": e.client.used_weight,
        "live_key": all(credentials("live")),
        "style": next((k for k in STYLES if PRESETS[k]["config"]["sl_atr"] == e.cfg["sl_atr"]), None),
    }


@router.get("/notices")
async def notices(request: Request, after: int = 0):
    """Bản gọn cho app iPhone hỏi khi chạy nền."""
    return {"notices": engine(request).store.notices(after)}


@router.get("/curve")
async def curve(request: Request):
    e = engine(request)
    return {"trades": e.store.curve(e.mode)}


@router.get("/candles")
async def candles(request: Request, symbol: str):
    e = engine(request)
    rows = e.candles.get(symbol.upper(), [])
    # Nến cuối chưa đóng nên không tính tín hiệu trên nó.
    sig = signals(e.cfg["strategy"], rows[:-1], e.cfg["params"]) if len(rows) > 1 else []
    return {"candles": rows, "signals": [[c.time, s] for c, s in zip(rows, sig) if s]}


@router.get("/scan")
async def scan_result(request: Request):
    e = engine(request)
    tracked = set(e.symbols())
    return {"time": int(e.scanned_at * 1000), "total": len(e.market),
            "rows": [{**r, "rejection": rejection(r, e.cfg)} for r in e.market if r["tier"] or r["symbol"] in tracked]}


@router.post("/stop")
async def stop(request: Request):
    engine(request).stop()
    return {"ok": True}


@router.post("/panic")
async def panic(request: Request):
    return {"errors": await engine(request).panic()}


@router.post("/close/{pid}")
async def close(request: Request, pid: int):
    await engine(request).close_position(pid)
    return {"ok": True}


@router.post("/start")
async def start(request: Request, body: dict = Body(default={})):
    await engine(request).start(str(body.get("confirm", "")))
    return {"ok": True}


@router.put("/settings")
async def settings(request: Request, body: dict = Body()):
    """Đổi chế độ hoặc kiểu chơi có sẵn. Không nhận từng thông số riêng lẻ."""
    new = {}
    if "style" in body:
        if body["style"] not in STYLES:
            raise ConfigError("Kiểu chơi không hợp lệ")
        new |= PRESETS[body["style"]]["config"]
    if "mode" in body:
        if body["mode"] not in ("paper", "live"):
            raise ConfigError("Chế độ không hợp lệ")
        new["mode"] = body["mode"]
    await engine(request).configure(new)
    return {"ok": True}


async def _check_key(key: str, secret: str) -> dict:
    """Hỏi Binance xem key dùng được không. fatal: key chắc chắn sai, không nên lưu."""
    try:
        return {"results": await setkey.verify("live", key, secret), "fatal": False}
    except BinanceError as e:
        ip = re.search(r"request ip: ([0-9a-f.:]+)", e.msg)
        text = setkey.HINTS.get(e.code, e.msg) + (f" IP hiện tại của bạn là {ip[1]}, hãy thêm vào phần giới hạn IP của key." if ip else "")
        return {"results": [(False, f"Binance từ chối ({e.code}). {text}")], "fatal": e.code in (-2014, -1022)}


@router.put("/keys")
async def set_keys(request: Request, body: dict = Body()):
    """Lưu API key tài khoản thật vào .env. Không có API nào trả key ra ngoài."""
    entered = [str(body.get(k, "")).strip() for k in ("key", "secret")]
    if wrong := setkey.problem(entered):
        raise ConfigError(wrong)
    found = await _check_key(*entered)
    if any(not ok and text == setkey.WITHDRAW for ok, text in found["results"]):
        raise ConfigError("Key này đang bật quyền rút tiền nên bot không nhận. Hãy tắt quyền rút trên Binance rồi thử lại.")
    if found["fatal"]:
        raise ConfigError(found["results"][0][1])

    def save() -> None:
        values = dict(zip(setkey.NAMES["live"], entered))
        try:
            setkey.save(ENV_FILE, values)
        except OSError as e:
            raise ConfigError(f"Không ghi được file key trên server ({e.strerror}).") from None
        os.environ.update(values)

    await engine(request).use_key(save)
    return {"results": found["results"]}


@router.post("/keys/check")
async def check_keys():
    saved = credentials("live")
    if not all(saved):
        raise ConfigError("Chưa có API key tài khoản thật.")
    return {"results": (await _check_key(*saved))["results"]}
