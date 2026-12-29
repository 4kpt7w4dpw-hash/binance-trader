"""Quét toàn bộ hợp đồng USDT vĩnh cửu để tìm coin biến động mạnh và đủ thanh khoản."""
from __future__ import annotations

import asyncio

from .binance import BinanceClient, BinanceError, UnknownResult

# Biên độ 24h = (giá cao nhất / giá thấp nhất - 1), tính bằng %.
STRONG, EXTREME = 10.0, 20.0
RANKS = ("day", "now")  # xếp theo biên độ 24h, hoặc theo tốc độ chạy 15 phút gần nhất
MAX_LIVE = 80
TIERS = {"strong": ("strong",), "extreme": ("extreme",), "both": ("strong", "extreme"),
         "any": (None, "strong", "extreme")}


def tier(range_pct: float) -> str | None:
    return "extreme" if range_pct >= EXTREME else "strong" if range_pct >= STRONG else None


async def scan(client: BinanceClient) -> list[dict]:
    """Mọi coin đang giao dịch, biến động mạnh nhất đứng đầu."""
    rules, tickers, books, premium = await asyncio.gather(
        client.rules(), client.request("GET", "/fapi/v1/ticker/24hr"),
        client.request("GET", "/fapi/v1/ticker/bookTicker"), client.request("GET", "/fapi/v1/premiumIndex"))
    book = {x["symbol"]: x for x in books}
    funding = {x["symbol"]: x for x in premium}
    rows = []
    for t in tickers:
        s = t["symbol"]
        if s not in rules or s not in book or s not in funding:
            continue
        low, bid, ask = float(t["lowPrice"]), float(book[s]["bidPrice"]), float(book[s]["askPrice"])
        if low <= 0 or bid <= 0 or ask <= 0:
            continue
        rng = (float(t["highPrice"]) / low - 1) * 100
        rows.append({
            "symbol": s, "price": float(t["lastPrice"]), "change": float(t["priceChangePercent"]),
            "range": rng, "tier": tier(rng), "volume_m": float(t["quoteVolume"]) / 1e6,
            "speed": None, "move15": None, "spread": max(ask - bid, 0) / bid * 100, "funding": float(funding[s]["lastFundingRate"] or 0) * 100,
        })
    return sorted(rows, key=lambda r: -r["range"])


async def measure_speed(client: BinanceClient, rows: list[dict], cfg: dict) -> None:
    """Đo coin nào đang chạy ngay lúc này: biên độ trung bình mỗi phút và % thay đổi trong 15 phút qua."""
    async def one(r: dict) -> None:
        try:
            c = await client.klines(r["symbol"], "1m", 16)
        except (BinanceError, UnknownResult):
            return  # thiếu số liệu thì coin này xếp cuối
        if len(c) == 16:
            r["speed"] = sum(x.high / x.low - 1 for x in c[1:]) / 15 * 100
            r["move15"] = (c[-1].close / c[0].close - 1) * 100

    ok = [r for r in rows if r["tier"] in TIERS[cfg["auto_tier"]] and not rejection(r, cfg)]
    await asyncio.gather(*(one(r) for r in ok[:MAX_LIVE]))


def rejection(row: dict, cfg: dict) -> str | None:
    """Lý do bộ lọc loại coin này, hoặc None nếu đạt."""
    if row["volume_m"] < cfg["min_volume_m"]:
        return "Khối lượng thấp"
    if row["spread"] > cfg["max_spread_pct"]:
        return "Spread rộng"
    if abs(row["funding"]) > cfg["max_funding_pct"]:
        return "Funding cao"
    return None


def pick(rows: list[dict], cfg: dict, current: list[str]) -> list[str]:
    """Chọn coin để theo dõi. Coin đang theo dõi được giữ lại nếu vẫn thuộc nhóm đầu, tránh đổi danh sách liên tục."""
    if cfg["auto_rank"] == "now":
        rows = sorted(rows, key=lambda r: -(r["speed"] or 0))
    ok = [r["symbol"] for r in rows if r["tier"] in TIERS[cfg["auto_tier"]] and not rejection(r, cfg)]
    n = cfg["auto_count"]
    keep = [s for s in current if s in ok[:n * 2]][:n]
    chosen = set(keep + [s for s in ok if s not in keep][:n - len(keep)])
    return [s for s in ok if s in chosen]
