"""Client REST tối giản cho Binance USDⓈ-M Futures."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, NamedTuple
from urllib.parse import urlencode

import httpx

PROD_URL = "https://fapi.binance.com"
TESTNET_URL = "https://demo-fapi.binance.com"

INTERVAL_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
    "1h": 3_600_000, "2h": 7_200_000, "4h": 14_400_000, "1d": 86_400_000,
}


class Candle(NamedTuple):
    time: int  # thời điểm mở nến (ms)
    open: float
    high: float
    low: float
    close: float
    volume: float


class BinanceError(Exception):
    """Binance đã trả lời và từ chối yêu cầu: chắc chắn lệnh KHÔNG được thực hiện."""

    def __init__(self, code: int, msg: str):
        super().__init__(f"Binance {code}: {msg}")
        self.code = code
        self.msg = msg


class UnknownResult(Exception):
    """Mất kết nối hoặc lỗi 5xx: không biết yêu cầu đã được thực hiện hay chưa."""


class SymbolRules(NamedTuple):
    symbol: str
    quote: str
    tick: Decimal
    step: Decimal
    min_qty: Decimal
    max_qty: Decimal
    min_notional: Decimal

    def round_qty(self, qty: float) -> Decimal:
        """Luôn làm tròn xuống để không vượt mức rủi ro."""
        q = (Decimal(str(qty)) / self.step).to_integral_value(ROUND_DOWN) * self.step
        return min(q, self.max_qty)

    def round_price(self, price: float) -> Decimal:
        return (Decimal(str(price)) / self.tick).to_integral_value(ROUND_HALF_UP) * self.tick


def parse_rules(info: dict) -> dict[str, SymbolRules]:
    out = {}
    for s in info["symbols"]:
        if s["contractType"] != "PERPETUAL" or s["status"] != "TRADING" or s["quoteAsset"] != "USDT":
            continue
        f = {x["filterType"]: x for x in s["filters"]}
        lot, mkt = f["LOT_SIZE"], f.get("MARKET_LOT_SIZE", f["LOT_SIZE"])
        out[s["symbol"]] = SymbolRules(
            symbol=s["symbol"],
            quote=s["quoteAsset"],
            tick=Decimal(f["PRICE_FILTER"]["tickSize"]),
            step=max(Decimal(lot["stepSize"]), Decimal(mkt["stepSize"])),
            min_qty=max(Decimal(lot["minQty"]), Decimal(mkt["minQty"])),
            max_qty=min(Decimal(lot["maxQty"]), Decimal(mkt["maxQty"])),
            min_notional=Decimal(f.get("MIN_NOTIONAL", {}).get("notional", "5")),
        )
    return out


def plain(d: Decimal) -> str:
    """Chuỗi thập phân không dùng ký hiệu mũ (Binance không nhận 1E-7)."""
    return format(d, "f")


class BinanceClient:
    def __init__(self, base_url: str, key: str = "", secret: str = "",
                 transport: httpx.AsyncBaseTransport | None = None):
        self.key, self._secret = key, secret
        self.http = httpx.AsyncClient(base_url=base_url, timeout=10, transport=transport)
        self.offset_ms = 0
        self._synced_at = 0.0
        self.blocked_until = 0.0
        self.used_weight = 0
        self._rules: dict[str, SymbolRules] = {}
        self._rules_at = 0.0

    async def close(self) -> None:
        await self.http.aclose()

    # ---- lớp truyền tải -------------------------------------------------
    async def request(self, method: str, path: str, params: dict | None = None, signed: bool = False) -> Any:
        wait = self.blocked_until - time.time()
        if wait > 0:
            raise BinanceError(-1003, f"Đang tạm dừng gọi API vì giới hạn tần suất, còn {wait:.0f}s")
        params = {k: v for k, v in (params or {}).items() if v is not None}
        headers = {}
        if signed:
            if not self.key or not self._secret:
                raise BinanceError(-2014, "Chưa có API key cho chế độ này trong file .env")
            await self.sync_time()
            params["recvWindow"] = 5000
            params["timestamp"] = int(time.time() * 1000) + self.offset_ms
            headers["X-MBX-APIKEY"] = self.key
        query = urlencode(params)
        if signed:
            sig = hmac.new(self._secret.encode(), query.encode(), hashlib.sha256).hexdigest()
            query += f"&signature={sig}"
        try:
            r = await self.http.request(method, f"{path}?{query}" if query else path, headers=headers)
        except httpx.HTTPError as e:
            # Không đưa URL vào thông báo vì URL chứa chữ ký.
            raise UnknownResult(f"Lỗi mạng khi gọi {path} ({type(e).__name__})") from None
        self.used_weight = int(r.headers.get("x-mbx-used-weight-1m", self.used_weight))
        if r.status_code in (429, 418):
            retry = r.headers.get("retry-after", "")
            self.blocked_until = time.time() + (int(retry) if retry.isdigit() else 60)
            raise BinanceError(-1003, "Vượt giới hạn tần suất của Binance, tự tạm dừng gọi API")
        if r.status_code >= 500:
            raise UnknownResult(f"Binance trả lỗi {r.status_code} khi gọi {path}")
        try:
            data = r.json()
        except ValueError:
            raise UnknownResult(f"Phản hồi không hợp lệ từ {path} (HTTP {r.status_code})") from None
        if r.status_code >= 400:
            code = int(data.get("code", r.status_code))
            if code == -1021:
                self._synced_at = 0.0  # lệch đồng hồ: đồng bộ lại ở lần gọi sau
            if code in (-1006, -1007):
                raise UnknownResult(f"Binance {code}: {data.get('msg')}")
            raise BinanceError(code, str(data.get("msg", "")))
        return data

    async def sync_time(self) -> None:
        if time.time() - self._synced_at < 900:
            return
        t0 = time.time()
        server = (await self.request("GET", "/fapi/v1/time"))["serverTime"]
        self.offset_ms = int(server - (t0 + time.time()) / 2 * 1000)
        self._synced_at = time.time()

    # ---- dữ liệu thị trường ---------------------------------------------
    async def rules(self) -> dict[str, SymbolRules]:
        if not self._rules or time.time() - self._rules_at > 6 * 3600:
            self._rules = parse_rules(await self.request("GET", "/fapi/v1/exchangeInfo"))
            self._rules_at = time.time()
        return self._rules

    async def klines(self, symbol: str, interval: str, limit: int = 499,
                     start: int | None = None, end: int | None = None) -> list[Candle]:
        rows = await self.request("GET", "/fapi/v1/klines", {
            "symbol": symbol, "interval": interval, "limit": limit, "startTime": start, "endTime": end})
        return [Candle(int(r[0]), *(float(x) for x in r[1:6])) for r in rows]

    async def history(self, symbol: str, interval: str, count: int) -> list[Candle]:
        """`count` nến ĐÃ ĐÓNG gần nhất, tải theo trang."""
        now = int(time.time() * 1000) + self.offset_ms
        out: list[Candle] = []
        end: int | None = None
        while len(out) < count + 1:
            page = await self.klines(symbol, interval, min(1500, count + 1 - len(out)), end=end)
            if not page:
                break
            out = page + out
            end = page[0].time - 1
            await asyncio.sleep(0.05)
        return [c for c in out if c.time + INTERVAL_MS[interval] <= now][-count:]

    async def prices(self) -> dict[str, float]:
        """Giá mới nhất của mọi cặp trong một lần gọi."""
        return {x["symbol"]: float(x["price"]) for x in await self.request("GET", "/fapi/v1/ticker/price")}

    async def price(self, symbol: str) -> float:
        return float((await self.request("GET", "/fapi/v1/ticker/price", {"symbol": symbol}))["price"])
