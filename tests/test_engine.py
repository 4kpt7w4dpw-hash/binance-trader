"""Chạy engine với một sàn Binance giả, không gửi gì ra mạng."""
import asyncio
import hashlib
import hmac
import time
from urllib.parse import parse_qsl

import httpx
import pytest
from fastapi.testclient import TestClient

from app import engine as eng
from app.binance import BinanceClient, BinanceError, Candle
from app.brokers import BinanceBroker, PaperBroker
from app.config import ConfigError
from app.engine import Engine
from app.store import Store

IV = 900_000
INFO = {"symbols": [{"symbol": "BTCUSDT", "contractType": "PERPETUAL", "status": "TRADING", "quoteAsset": "USDT", "filters": [
    {"filterType": "PRICE_FILTER", "tickSize": "0.10"},
    {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "1000", "stepSize": "0.001"},
    {"filterType": "MARKET_LOT_SIZE", "minQty": "0.001", "maxQty": "120", "stepSize": "0.001"},
    {"filterType": "MIN_NOTIONAL", "notional": "50"}]}]}


MARKET = {
    "24hr": [{"symbol": "BTCUSDT", "lastPrice": "50000", "priceChangePercent": "5", "highPrice": "56000",
              "lowPrice": "50000", "quoteVolume": "900000000"}],
    "bookTicker": [{"symbol": "BTCUSDT", "bidPrice": "50000", "askPrice": "50025"}],
    "premiumIndex": [{"symbol": "BTCUSDT", "lastFundingRate": "0.0001"}],
}


class FakeExchange:
    def __init__(self):
        self.price, self.amt, self.entry = 50_000.0, 0.0, 0.0
        self.orders, self.algos, self.trades, self.calls = {}, {}, [], []
        self.fail: dict[tuple, list] = {}  # (method, path) -> danh sách phản hồi lỗi lần lượt
        self.hedge = False

    def fill(self, side, qty):
        signed = qty if side == "BUY" else -qty
        closing = self.amt * signed < 0
        pnl = (self.price - self.entry) * self.amt if closing else 0
        if not closing:
            self.entry = self.price
        self.amt = round(self.amt + signed, 8)
        self.trades.append({"side": side, "qty": str(qty), "price": str(self.price), "realizedPnl": str(pnl),
                            "commission": str(qty * self.price * 0.0005), "commissionAsset": "USDT",
                            "time": int(time.time() * 1000)})

    def trigger(self, kind):
        a = next(a for a in self.algos.values() if a["type"] == kind and a["algoStatus"] == "NEW")
        self.price = float(a.get("triggerPrice", self.price))
        self.fill(a["side"], abs(self.amt))
        for x in self.algos.values():
            x["algoStatus"] = "FINISHED" if x is a else "EXPIRED"

    def handle(self, req):
        path, q = req.url.path, dict(parse_qsl(req.url.query.decode()))
        self.calls.append((req.method, path, q))
        if "signature" in q:
            raw = req.url.query.decode().rsplit("&signature=", 1)
            assert raw[1] == hmac.new(b"s", raw[0].encode(), hashlib.sha256).hexdigest()
        queue = self.fail.get((req.method, path))
        if queue:
            f = queue.pop(0)
            if f == "lost-after":     # sàn đã xử lý nhưng phản hồi bị mất
                self.route(req.method, path, q)
                raise httpx.ReadTimeout("x")
            if f == "lost-before":
                raise httpx.ConnectError("x")
            if f:
                return httpx.Response(400, json={"code": f, "msg": "lỗi giả"})
        return self.route(req.method, path, q)

    def route(self, method, path, q):
        ok = lambda d: httpx.Response(200, json=d)
        no = lambda code: httpx.Response(400, json={"code": code, "msg": "x"})
        name = path.split("/")[-1]
        if name == "time":
            return ok({"serverTime": int(time.time() * 1000)})
        if name == "exchangeInfo":
            return ok(INFO)
        if name in ("24hr", "bookTicker", "premiumIndex"):
            return ok(MARKET[name])
        if name == "price":
            return ok([{"symbol": "BTCUSDT", "price": str(self.price)}])
        if name == "dual":
            return ok({"dualSidePosition": self.hedge})
        if name == "multiAssetsMargin":
            return ok({"multiAssetsMargin": False})
        if name == "account":
            return ok({"totalMarginBalance": "10000", "availableBalance": "9000"})
        if name == "positionRisk":
            return ok([{"symbol": "BTCUSDT", "positionAmt": str(self.amt), "unRealizedProfit": "0"}] if self.amt else [])
        if name == "marginType":
            return no(-4046)
        if name == "leverage":
            return ok({})
        if name == "userTrades":
            return ok([t for t in self.trades if int(q["startTime"]) <= t["time"] <= int(q["endTime"])])
        if name == "order" and method == "POST":
            if q.get("reduceOnly") and not self.amt:
                return no(-2022)
            self.fill(q["side"], float(q["quantity"]))
            self.orders[q["newClientOrderId"]] = o = {"status": "FILLED", "executedQty": q["quantity"], "avgPrice": str(self.price)}
            return ok({k: v for k, v in o.items() if k != "avgPrice"})  # như Binance thật: chỉ có khi hỏi lại lệnh
        if name == "order":
            o = self.orders.get(q["origClientOrderId"])
            return ok(o) if o else no(-2013)
        if name == "algoOrder" and method == "POST":
            assert q["algoType"] == "CONDITIONAL"
            if q["type"] == "TRAILING_STOP_MARKET":
                assert q["reduceOnly"] == "true" and "closePosition" not in q and float(q["quantity"]) == abs(self.amt)
                assert 0.1 <= float(q["callbackRate"]) <= 20
            else:
                assert q["closePosition"] == "true" and "quantity" not in q and "reduceOnly" not in q
            self.algos[q["clientAlgoId"]] = {**q, "algoStatus": "NEW"}
            return ok({})
        if name == "algoOrder":
            a = self.algos.get(q["clientAlgoId"])
            if not a:
                return no(-2013)
            if method == "DELETE":
                if a["algoStatus"] != "NEW":
                    return no(-2011)
                a["algoStatus"] = "CANCELED"
            return ok(a)
        raise AssertionError(path)

    def live_algos(self):
        return sorted(a["type"] for a in self.algos.values() if a["algoStatus"] == "NEW")


@pytest.fixture
def ex(monkeypatch):
    for k in ("BINANCE_TESTNET_API_KEY", "BINANCE_TESTNET_API_SECRET", "BINANCE_API_KEY", "BINANCE_API_SECRET"):
        monkeypatch.setenv(k, "s")
    return FakeExchange()


def build(ex, mode="testnet", store=None):
    store = store or Store(":memory:")

    def factory(m, s):
        client = BinanceClient("https://fake", "k", "s", transport=httpx.MockTransport(ex.handle))
        return client, PaperBroker(s) if m == "paper" else BinanceBroker(client, s, m)

    store.set("config", {"mode": mode, "symbols": ["BTCUSDT"], "paper_balance": 10_000, "cooldown_bars": 0})
    return Engine(store, factory)


def bars(ex, shift=0):
    """300 nến 15m, nến cuối đang chạy vừa mở."""
    now = int(time.time() * 1000)
    base = now - 1000 - 299 * IV
    return [Candle(base + (i + shift) * IV, ex.price, ex.price + 200, ex.price - 200, ex.price, 1) for i in range(300)]


async def step(e, ex, monkeypatch, side=0):
    """Một vòng lặp, giả như vừa có nến mới đóng kèm tín hiệu `side`."""
    async def klines(symbol, interval, **_):
        return bars(ex)
    e.client.klines = klines
    if side:
        e.seen["BTCUSDT"] = bars(ex)[-3].time
    monkeypatch.setattr(eng, "signals", lambda s, c, p: [side] * len(c))
    await e.tick()


def age(e):
    """Làm vị thế cũ đi để vượt qua khoảng chờ chống đọc số liệu cũ."""
    e.store.db.execute("UPDATE positions SET opened_at=opened_at-120000 WHERE status!='closed'")


def run(coro):
    return asyncio.run(coro)


def test_live_open_places_sl_tp_then_take_profit(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        await step(e, ex, monkeypatch)            # lần đầu chỉ ghi nhận nến, không vào lệnh theo tín hiệu cũ
        assert ex.amt == 0
        await step(e, ex, monkeypatch, 1)
        [p] = e.store.active("testnet")
        assert p["status"] == "open" and ex.amt == p["qty"] > 0
        assert ex.live_algos() == ["STOP_MARKET", "TAKE_PROFIT_MARKET"]
        await step(e, ex, monkeypatch, 1)         # cùng chiều: không mở thêm
        assert ex.amt == p["qty"]
        age(e)
        ex.trigger("TAKE_PROFIT_MARKET")
        await step(e, ex, monkeypatch)
        [c] = e.store.closed("testnet")
        assert c["reason"] == "Chốt lời" and c["pnl"] > 0 and ex.live_algos() == []
        assert c["pnl"] == pytest.approx((c["exit"] - c["entry"]) * c["qty"] - c["fees"])
    run(go())


def test_every_preset_is_valid():
    from app.config import PRESETS, validate
    for p in PRESETS.values():
        cfg = validate(p["config"])
        assert {k: cfg[k] for k in p["config"]} == p["config"]


def test_stop_loss_placed_at_once_when_fill_price_is_missing(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        ex.fail[("GET", "/fapi/v1/order")] = ["lost-before"]   # hỏi giá khớp cũng lỗi
        await step(e, ex, monkeypatch, 1)
        [p] = e.store.active("testnet")
        assert p["status"] == "open" and p["entry"] > 0 and e.error is None
        assert ex.live_algos() == ["STOP_MARKET", "TAKE_PROFIT_MARKET"]
        posts = [c[1] for c in ex.calls if c[1] in ("/fapi/v1/order", "/fapi/v1/algoOrder")]
        assert posts[:2] == ["/fapi/v1/order", "/fapi/v1/algoOrder"]   # cắt lỗ là lệnh gọi ngay sau lệnh vào
    run(go())


def test_lost_response_after_fill_is_recovered_without_double_order(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        ex.fail[("POST", "/fapi/v1/order")] = ["lost-after"]
        await step(e, ex, monkeypatch, 1)
        assert e.store.active("testnet")[0]["status"] == "opening" and ex.live_algos() == []
        await step(e, ex, monkeypatch, 1)
        assert e.store.active("testnet")[0]["status"] == "open"
        assert len(ex.orders) == 1 and ex.live_algos() == ["STOP_MARKET", "TAKE_PROFIT_MARKET"]
    run(go())


def test_order_that_never_arrived_is_dropped(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        ex.fail[("POST", "/fapi/v1/order")] = ["lost-before"]
        await step(e, ex, monkeypatch, 1)
        await step(e, ex, monkeypatch)
        assert e.store.active("testnet")          # chờ đủ lâu mới kết luận
        age(e)
        await step(e, ex, monkeypatch)
        assert not e.store.active("testnet") and ex.amt == 0
    run(go())


def test_position_closed_when_stop_loss_rejected(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        ex.fail[("POST", "/fapi/v1/algoOrder")] = [-2021]
        await step(e, ex, monkeypatch, 1)
        assert ex.amt == 0
        assert e.store.closed("testnet")[0]["reason"] == "Không đặt được cắt lỗ"
    run(go())


def test_missing_stop_loss_is_replaced(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        await step(e, ex, monkeypatch, 1)
        for a in ex.algos.values():
            if a["type"] == "STOP_MARKET":
                a["algoStatus"] = "CANCELED"
        e.stop()                                  # kể cả khi bot đang dừng
        await step(e, ex, monkeypatch)
        assert ex.live_algos() == ["STOP_MARKET", "TAKE_PROFIT_MARKET"] and ex.amt > 0
    run(go())


def test_reverse_on_opposite_signal(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        await step(e, ex, monkeypatch, 1)
        await step(e, ex, monkeypatch, -1)
        assert ex.amt < 0 and e.store.active("testnet")[0]["side"] == -1
        assert e.store.closed("testnet")[0]["reason"] == "Tín hiệu ngược"
        assert ex.live_algos() == ["STOP_MARKET", "TAKE_PROFIT_MARKET"]
    run(go())


def test_does_not_touch_positions_of_user(ex, monkeypatch):
    async def go():
        ex.amt, ex.entry = 0.5, 50_000
        e = build(ex)
        await e.start()
        await step(e, ex, monkeypatch, -1)
        await e.panic()
        assert ex.amt == 0.5 and not [c for c in ex.calls if c[0] == "POST"]
    run(go())


def test_panic_retries_until_closed(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        await step(e, ex, monkeypatch, 1)
        ex.fail[("POST", "/fapi/v1/order")] = ["lost-before"]
        assert await e.panic() and not e.running and ex.amt > 0
        await step(e, ex, monkeypatch)            # bot đã dừng nhưng vẫn phải đóng nốt
        assert ex.amt == 0 and e.store.closed("testnet")[0]["reason"] == "Dừng khẩn cấp"
    run(go())


def test_restart_keeps_tracking(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        await step(e, ex, monkeypatch, 1)
        e2 = Engine(e.store, e.factory)
        assert not e2.running
        age(e2)
        ex.trigger("STOP_MARKET")
        await step(e2, ex, monkeypatch)
        [c] = e2.store.closed("testnet")
        assert c["reason"] == "Cắt lỗ" and c["pnl"] < 0
    run(go())


def test_resumes_after_restart_except_live(ex, monkeypatch):
    async def go():
        e = build(ex, "paper")
        assert not e.resuming                       # chưa từng bấm Bắt đầu
        await e.start()
        e2 = Engine(e.store, e.factory)
        assert e2.resuming and not e2.running
        ex.fail[("GET", "/fapi/v1/exchangeInfo")] = ["lost-before"]
        await e2._resume()                          # mạng chưa sẵn sàng: thử lại ở vòng sau
        assert e2.resuming and not e2.running
        await e2._resume()
        assert e2.running and not e2.resuming
        e2.stop()
        assert not Engine(e.store, e.factory).resuming   # người dùng đã dừng thì không tự chạy
        await e2.start()
        await e2.panic()
        assert not Engine(e.store, e.factory).resuming

        live = build(ex, "live")
        await live.start("LIVE")
        assert not Engine(live.store, live.factory).resuming
    run(go())


def test_start_guards(ex, monkeypatch):
    async def go():
        e = build(ex, "live")
        with pytest.raises(ConfigError, match="LIVE"):
            await e.start()
        await e.start("LIVE")
        with pytest.raises(ConfigError, match="dừng bot"):
            await e.configure({"leverage": 5})
        e.stop()
        ex.hedge = True
        with pytest.raises(Exception, match="Hedge"):
            await e.start("LIVE")
        monkeypatch.delenv("BINANCE_API_KEY")
        with pytest.raises(ConfigError, match="API key"):
            await e.start("LIVE")
    run(go())


def test_paper_cycle_and_daily_limit(ex, monkeypatch):
    async def go():
        e = build(ex, "paper")
        await e.start()
        await step(e, ex, monkeypatch, 1)
        [p] = e.store.active("paper")
        with pytest.raises(ConfigError, match="vị thế"):
            e.running = False
            await e.configure({"mode": "testnet"})
        e.running = True
        ex.price = p["sl"] - 50
        await step(e, ex, monkeypatch)
        [c] = e.store.closed("paper")
        assert c["reason"] == "Cắt lỗ" and -130 < c["pnl"] < -90   # rủi ro 1% của 10.000
        assert e.account.equity == pytest.approx(10_000 + c["pnl"])
        assert not [x for x in ex.calls if x[0] == "POST"]
        e.cfg["max_daily_loss_pct"] = 0.5
        await step(e, ex, monkeypatch, 1)
        assert not e.store.active("paper") and "giới hạn lỗ" in e.store.logs(1)[0]["msg"]
    run(go())


def test_auto_symbols_follow_scanner(ex, monkeypatch):
    async def go():
        e = build(ex, "paper")
        await e.configure({"auto_symbols": True, "auto_tier": "extreme", "symbols": []})
        await e.start()
        await step(e, ex, monkeypatch, 1)
        assert e.symbols() == [] and not e.store.active("paper")     # BTC chỉ thuộc mức mạnh
        e.stop()
        await e.configure({"auto_tier": "strong"})
        assert e.symbols() == ["BTCUSDT"]
        await e.start()
        await step(e, ex, monkeypatch, 1)
        [p] = e.store.active("paper")
        assert p["entry"] == pytest.approx(50_000 * 1.0005)          # khớp kém hơn theo spread 0,05%

        e.cfg["symbols"] = ["ETHUSDT", "BTCUSDT"]
        assert e.symbols() == ["ETHUSDT", "BTCUSDT"]                 # cộng thêm, không trùng lặp
        e.cfg["symbols"] = []

        # Coin rời danh sách: vị thế vẫn được theo dõi, tín hiệu ngược chỉ đóng chứ không mở mới.
        e.universe = []
        await step(e, ex, monkeypatch, -1)
        assert not e.store.active("paper") and e.store.closed("paper")[0]["reason"] == "Tín hiệu ngược"
    run(go())


def test_scan_failure_does_not_stop_position_tracking(ex, monkeypatch):
    async def go():
        e = build(ex, "paper")
        await e.start()
        await step(e, ex, monkeypatch, 1)
        [p] = e.store.active("paper")
        e.scanned_at = 0
        ex.fail[("GET", "/fapi/v1/ticker/24hr")] = ["lost-before"]
        ex.price = p["tp"] + 100
        await step(e, ex, monkeypatch)
        assert e.store.closed("paper")[0]["reason"] == "Chốt lời" and "Quét thị trường" in e.error
    run(go())


def test_leverage_not_allowed_is_skipped(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        ex.fail[("POST", "/fapi/v1/leverage")] = [-4028]
        await step(e, ex, monkeypatch, 1)
        assert ex.amt == 0 and "đòn bẩy" in e.store.logs(1)[0]["msg"]
    run(go())


def test_trailing_stop_and_time_limit_on_exchange(ex, monkeypatch):
    async def go():
        e = build(ex)
        e.cfg.update(trail_atr=1.5, max_hold_bars=4)
        await e.start()
        await step(e, ex, monkeypatch, 1)
        kinds = ["STOP_MARKET", "TAKE_PROFIT_MARKET", "TRAILING_STOP_MARKET"]
        assert ex.live_algos() == kinds
        await step(e, ex, monkeypatch)
        assert ex.live_algos() == kinds and len(ex.algos) == 3       # không đặt trùng
        age(e)
        ex.price += 300
        ex.trigger("TRAILING_STOP_MARKET")
        await step(e, ex, monkeypatch)
        [c] = e.store.closed("testnet")
        assert c["reason"] == "Dừng theo giá" and ex.live_algos() == []

        await step(e, ex, monkeypatch, 1)
        assert ex.amt > 0
        e.stop()
        e.store.db.execute("UPDATE positions SET opened_at=opened_at-?-1000 WHERE status='open'", (4 * IV,))
        await step(e, ex, monkeypatch)                               # hết giờ vẫn thoát dù bot đã dừng
        assert ex.amt == 0 and ex.live_algos() == []
        assert e.store.closed("testnet")[0]["reason"] == "Hết thời gian giữ"
    run(go())


def test_reports_when_computer_slept(ex, monkeypatch):
    async def go():
        e = build(ex, "paper")
        await step(e, ex, monkeypatch)
        await step(e, ex, monkeypatch)
        assert e.gap is None
        e._last_tick -= 900
        await step(e, ex, monkeypatch)
        assert e.gap and "gián đoạn 15 phút" in e.store.logs(1)[0]["msg"]
    run(go())


def test_candles_are_updated_with_few_requests(ex):
    async def go():
        e = build(ex, "paper")
        iv, calls = IV, []
        now = int(time.time() * 1000)
        t0 = now // iv * iv
        real = {t0 + k * iv: Candle(t0 + k * iv, 10, 12, 8, 10 + k % 3, 1) for k in range(-600, 1)}

        async def klines(symbol, interval, limit=499, **_):
            calls.append(limit)
            return [real[t] for t in sorted(real)][-limit:]
        e.client.klines = klines
        assert await e._update_candles("X", 11, False) and calls == [499]
        assert await e._update_candles("X", 15, False) and calls == [499]     # chỉ cần giá mới nhất
        assert e.candles["X"][-1].close == 15 and e.candles["X"][-1].high == 15 and e.candles["X"][-1].low == 8
        assert not await e._update_candles("X", None, False)
        assert await e._update_candles("X", 11, True) and calls[-1] < 10      # đang có vị thế: tải nến thật
        assert e.candles["X"] == [real[t] for t in sorted(real)][-499:]
        # Vừa ngủ dậy, thiếu 5 nến: chỉ tải phần thiếu và ghép liền mạch.
        e.candles["X"] = e.candles["X"][:-5]
        assert await e._update_candles("X", 11, False) and calls[-1] < 10
        times = [c.time for c in e.candles["X"]]
        assert times[-1] == t0 and {b - a for a, b in zip(times, times[1:])} == {iv}
        # Thiếu quá nhiều: tải lại toàn bộ.
        e.candles["X"] = e.candles["X"][:-200]
        assert await e._update_candles("X", 11, False) and calls[-1] == 499 and len(e.candles["X"]) == 499
    run(go())


@pytest.mark.parametrize("delay", [1500, 9000])
def test_signal_waits_for_the_final_candle(ex, monkeypatch, delay):
    """Vòng lặp vắt qua lúc nến đóng không được làm mất tín hiệu, kể cả khi sàn chốt nến trễ nhiều giây."""
    async def go():
        e = build(ex, "paper")
        await e.start()
        close = int(time.time() * 1000) // IV * IV + IV
        clock = [close - 500]                       # nửa giây trước khi nến đóng
        monkeypatch.setattr(eng, "now_ms", lambda: clock[0])
        final = [False]

        def bar(k, c):
            return Candle(close + k * IV, 50_000, 50_200, 49_800, c, 1)

        async def klines(symbol, interval, limit=499, **_):
            out = [bar(k, 50_000) for k in range(-300, -1)] + [bar(-1, 50_100 if final[0] else 50_000)]
            return (out + [bar(0, 50_100)] if final[0] else out)[-limit:]
        e.client.klines = klines
        # Chỉ có tín hiệu khi nến cuối đã chốt ở giá thật.
        monkeypatch.setattr(eng, "signals", lambda s, c, p: [0] * (len(c) - 1) + [int(c[-1].close == 50_100)])
        ex.price = 50_000
        await e._update_candles("BTCUSDT", 50_000, False)
        e.seen["BTCUSDT"] = close - 2 * IV
        e.account = await e.broker.account(e.cfg, e.prices())
        clock[0] = close + 300                      # xét tín hiệu khi nến vừa đóng, dữ liệu vẫn là bản cũ
        await e._evaluate("BTCUSDT")
        await e._update_candles("BTCUSDT", 50_000, False)     # sàn chưa kịp chốt nến
        await e._evaluate("BTCUSDT")
        assert not e.store.active("paper")
        clock[0] = close + delay - 500              # vẫn là số liệu cũ: phải chờ tiếp, chưa được coi là đã xét
        await e._update_candles("BTCUSDT", 50_000, False)
        await e._evaluate("BTCUSDT")
        assert e.waiting and e.seen["BTCUSDT"] == close - 2 * IV
        final[0] = True
        clock[0] = close + delay
        await e._update_candles("BTCUSDT", 50_100, False)
        await e._evaluate("BTCUSDT")
        assert len(e.store.active("paper")) == 1
    run(go())


def test_quiet_coin_is_evaluated_after_the_settle_limit(ex, monkeypatch):
    """Coin không có giao dịch mới nên sàn không trả nến kế: hết thời gian chờ thì vẫn xét tín hiệu."""
    async def go():
        e = build(ex, "paper")
        await e.start()
        close = int(time.time() * 1000) // IV * IV + IV
        clock = [close + eng.SETTLE_MS - 1]
        monkeypatch.setattr(eng, "now_ms", lambda: clock[0])
        monkeypatch.setattr(eng, "signals", lambda s, c, p: [1] * len(c))

        async def klines(symbol, interval, limit=499, **_):
            return [Candle(close + k * IV, 50_000, 50_200, 49_800, 50_000, 1) for k in range(-300, 0)][-limit:]
        e.client.klines = klines
        e.seen["BTCUSDT"] = close - 2 * IV
        e.account = await e.broker.account(e.cfg, e.prices())
        await e._update_candles("BTCUSDT", 50_000, False)
        await e._evaluate("BTCUSDT")
        assert e.waiting and not e.store.active("paper")
        clock[0] = close + eng.SETTLE_MS
        await e._update_candles("BTCUSDT", 50_000, False)
        await e._evaluate("BTCUSDT")
        assert len(e.store.active("paper")) == 1
    run(go())


def test_old_database_is_upgraded(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "x.db")
    from app import store as st
    db.executescript(st.SCHEMA.replace("  trail REAL, best REAL, tr_ref TEXT, arm REAL,\n", ""))
    db.close()
    p = Store(tmp_path / "x.db").add_position(mode="paper", symbol="X", side=1, qty=1, entry=1, sl=1, leverage=1,
                                              status="open", ref="paper", trail=1.0)
    assert p["trail"] == 1.0 and p["best"] is None


def test_profit_lock_on_exchange(ex, monkeypatch):
    async def go():
        e = build(ex)
        e.cfg.update(tp_atr=0, trail_atr=1, trail_start_atr=3)
        await e.start()
        await step(e, ex, monkeypatch, 1)
        [p] = e.store.active("testnet")
        assert ex.live_algos() == ["STOP_MARKET", "TRAILING_STOP_MARKET"]     # không có lệnh chốt lời cứng
        lock = next(a for a in ex.algos.values() if a["type"] == "TRAILING_STOP_MARKET")
        assert float(lock["activatePrice"]) == p["arm"] > p["entry"]
        age(e)
        ex.price = p["arm"] + 500
        ex.trigger("TRAILING_STOP_MARKET")
        await step(e, ex, monkeypatch)
        [c] = e.store.closed("testnet")
        assert c["reason"] == "Khóa lãi" and c["pnl"] > 0 and ex.live_algos() == []

        # Giá đã vượt mức kích hoạt lúc đặt lệnh: khóa lãi ngay, không bỏ trống.
        ex.fail[("POST", "/fapi/v1/algoOrder")] = [None, -2021]
        await step(e, ex, monkeypatch, 1)
        lock = [a for a in ex.algos.values() if a["type"] == "TRAILING_STOP_MARKET"][-1]
        assert "activatePrice" not in lock and ex.live_algos() == ["STOP_MARKET", "TRAILING_STOP_MARKET"]
    run(go())


def test_paper_sees_wick_between_polls(ex):
    async def go():
        store = Store(":memory:")
        b, cfg = PaperBroker(store), {"slippage_pct": 0, "fee_pct": 0}
        t = int(time.time() * 1000) - 60_000
        p = store.add_position(mode="paper", symbol="X", side=1, qty=1, entry=100, sl=90, tp=120, leverage=1,
                               status="open", ref="paper")
        # Đáy 85 có từ trước khi vào lệnh: không được tính là chạm SL.
        for _ in range(2):
            await b.sync(p, [Candle(t, 100, 101, 85, 100, 0)], 100, cfg)
            p = store.position(p["id"])
            assert p["status"] == "open"
        # Giá giật xuống 80 rồi quay lại 100 giữa hai lần đọc.
        await b.sync(p, [Candle(t, 100, 101, 80, 100, 0)], 100, cfg)
        [c] = store.closed("paper")
        assert c["reason"] == "Cắt lỗ" and c["exit"] == 90
    run(go())


def test_rate_limit_pauses_requests(ex):
    async def go():
        n = 0

        def handler(_):
            nonlocal n
            n += 1
            return httpx.Response(429, headers={"retry-after": "30"}, json={})
        c = BinanceClient("https://fake", transport=httpx.MockTransport(handler))
        for _ in range(3):
            with pytest.raises(Exception, match="tần suất"):
                await c.request("GET", "/x")
        assert n == 1
    run(go())


def test_web_blocks_other_sites(tmp_path, monkeypatch, ex):
    monkeypatch.setenv("BOT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(eng.Engine, "launch", lambda self: None)
    from app.main import app
    with TestClient(app, base_url="http://127.0.0.1:8787") as c:
        assert c.get("/api/state").status_code == 200
        assert c.get("/").status_code == 200
        assert c.get("/api/scan").json()["rows"] == []
        first = c.get("/api/state").json()["config"]       # cài mới: giả lập, đúng mẫu đang dùng
        assert (first["mode"], first["auto_tier"], first["paper_balance"]) == ("paper", "both", 30.0)
        assert c.post("/api/stop").status_code == 403
        assert c.post("/api/stop", headers={"x-bot": "1"}).status_code == 200
        assert c.post("/api/stop", headers={"x-bot": "1", "origin": "https://evil.test"}).status_code == 403
        assert c.get("/api/state", headers={"host": "evil.test"}).status_code == 403
        r = c.put("/api/config", headers={"x-bot": "1"}, json={"leverage": 99})
        assert r.status_code == 400 and "leverage" in r.json()["error"]
        monkeypatch.setenv("BINANCE_API_SECRET", "TOPSECRET")
        assert "TOPSECRET" not in c.get("/api/state").text


def test_phone_port_needs_key_and_hides_the_rest(tmp_path, monkeypatch, ex):
    from app import phone

    class Any:
        store, called = Store(":memory:"), []

        def stop(self):
            self.called.append("stop")

        async def close_position(self, pid):
            self.called.append(pid)

    phone.app.state.engine = Any()
    key = phone.get_key(Any.store)
    assert len(key) >= 32 and phone.get_key(Any.store) == key
    with TestClient(phone.app, base_url="http://may.local:8789") as c:
        assert c.get("/").status_code == 200 and key not in c.get("/").text
        for path in ("/api/state", "/api/scan", "/api/notices", "/api/curve", "/api/candles?symbol=BTCUSDT"):
            assert c.get(path).status_code == 401 and c.get(path, headers={"x-key": "sai"}).status_code == 401
            assert c.get(path, headers={"x-key": "khóa".encode()}).status_code == 401
        for method, path in (("POST", "/api/stop"), ("POST", "/api/panic"), ("POST", "/api/close/7"), ("POST", "/api/start"),
                             ("PUT", "/api/settings"), ("PUT", "/api/keys"), ("POST", "/api/keys/check")):
            assert c.request(method, path).status_code == 401 and not Any.called
        ok = {"x-key": key, "x-bot": "1"}
        assert c.post("/api/stop", headers=ok).status_code == 200 and c.post("/api/close/7", headers=ok).status_code == 200
        assert Any.called == ["stop", 7]
        # Dù có khóa, cổng này không có đường nào để đổi từng thông số rủi ro hay đọc khóa.
        for method, path in (("PUT", "/api/config"), ("GET", "/api/keys"), ("POST", "/api/paper/reset"),
                             ("GET", "/api/phone"), ("POST", "/api/phone/reset"), ("GET", "/api/meta")):
            assert c.request(method, path, headers=ok).status_code in (404, 405), path
        phone.new_key(Any.store)
        assert c.post("/api/stop", headers=ok).status_code == 401
    monkeypatch.setenv("PHONE_PORT", "8789")
    monkeypatch.setenv("PHONE_HOSTS", "may.local 10.0.0.2")
    cert, private, mark = phone.certificate(tmp_path)
    assert private.stat().st_mode & 0o777 == 0o600 and phone.certificate(tmp_path)[2] == mark   # không đổi sau khi khởi động lại
    phone.app.state.fingerprint = mark
    links = phone.link(Any.store)["links"]
    assert [x.split("#")[0] for x in links] == ["https://may.local:8789/", "https://10.0.0.2:8789/"]
    assert all(x.endswith("&c=" + mark) for x in links)
    monkeypatch.setenv("APP_DOMAIN", "bot.example.com")
    assert phone.link(Any.store)["links"] == [f"https://bot.example.com/#k={phone.get_key(Any.store)}"]


def test_bot_survives_when_phone_port_is_busy(tmp_path, monkeypatch, ex):
    import socket

    from app import phone
    with socket.socket() as busy:
        busy.bind(("0.0.0.0", 0))
        busy.listen()
        monkeypatch.setenv("PHONE_PORT", str(busy.getsockname()[1]))
        e = build(ex, "paper")
        assert phone.launch(e, tmp_path) == [] and "điện thoại" in e.store.logs()[0]["msg"]


def test_key_from_app_is_checked_saved_and_never_returned(tmp_path, monkeypatch, ex):
    from fastapi import FastAPI

    from app import setkey, views
    env = tmp_path / ".env"
    env.write_text("KHAC=1\nBINANCE_API_KEY=cu\nBINANCE_API_SECRET=cu\n")
    monkeypatch.setattr(views, "ENV_FILE", env)
    reply = {"withdraw": False, "code": None}

    async def verify(mode, key, secret):
        assert mode == "live"
        if reply["code"]:
            raise BinanceError(reply["code"], "Invalid API-key, IP, or permissions for action, request ip: 1.2.3.4")
        return [(True, "Kết nối được tài khoản Futures"), (not reply["withdraw"], setkey.WITHDRAW)]
    monkeypatch.setattr(setkey, "verify", verify)

    async def no_speed(*_):
        pass
    monkeypatch.setattr(eng, "measure_speed", no_speed)
    app = FastAPI()
    views.add_error_handlers(app)
    app.include_router(views.router)
    e = app.state.engine = build(ex, "paper")
    with TestClient(app) as c:
        put = lambda k, s: c.put("/api/keys", json={"key": k, "secret": s})
        assert put("co dau cach", "x").status_code == 400 and put("", "x").status_code == 400
        reply["withdraw"] = True
        assert "rút tiền" in put("KEYMOI", "SECRETMOI").json()["error"]
        reply.update(withdraw=False, code=-1022)
        assert put("KEYMOI", "SECRETMOI").status_code == 400
        assert "KEYMOI" not in env.read_text()             # key hỏng không đè lên key đang có
        reply["code"] = -2015                                # có thể chỉ do IP: vẫn lưu, và chỉ ra IP cần thêm
        r = put("KEYMOI", "SECRETMOI").json()
        assert not r["results"][0][0] and "1.2.3.4" in r["results"][0][1]
        assert env.read_text() == "KHAC=1\nBINANCE_API_KEY=KEYMOI\nBINANCE_API_SECRET=SECRETMOI\n"
        reply["code"] = None
        assert all(ok for ok, _ in c.post("/api/keys/check").json()["results"])
        assert "KEYMOI" not in c.get("/api/state").text and "SECRETMOI" not in c.get("/api/state").text and c.get("/api/state").json()["live_key"]
        # Chuyển sang tiền thật vẫn phải gõ LIVE, và không đổi được thông số lẻ.
        assert c.put("/api/settings", json={"leverage": 20}).status_code == 200 and e.cfg["leverage"] != 20
        assert c.put("/api/settings", json={"mode": "live", "style": "many"}).status_code == 200 and e.mode == "live" and e.cfg["max_positions"] == 10
        assert c.post("/api/start", json={}).status_code == 400 and not e.running
        assert c.put("/api/settings", json={"style": "wide"}).status_code == 400


def test_key_cannot_change_while_live_position_is_open(ex, monkeypatch):
    async def go():
        e = build(ex, "live")
        saved = []
        e.store.add_position(mode="live", symbol="BTCUSDT", side=1, qty=1, entry=1, sl=.9, tp=None, leverage=5, status="open", ref="x")
        with pytest.raises(eng.ConfigError):
            await e.use_key(lambda: saved.append(1))
        assert not saved
        e.store.update_position(1, status="closed")
        old = e.client
        await e.use_key(lambda: saved.append(1))
        assert saved and e.client is not old
    run(go())


def test_notices_cover_open_close_and_stop(ex, monkeypatch):
    async def go():
        e = build(ex)
        await e.start()
        await step(e, ex, monkeypatch)
        await step(e, ex, monkeypatch, 1)
        seen = e.store.notices()[0]["id"]
        assert [n["kind"] for n in e.store.notices()] == ["open", "start"]
        age(e)
        ex.trigger("TAKE_PROFIT_MARKET")
        await step(e, ex, monkeypatch)
        e.stop()
        new = e.store.notices(after=seen)
        assert [n["kind"] for n in new] == ["stop", "win"]
        assert new[1]["title"] == "Đóng lệnh có lãi" and new[1]["msg"].startswith("BTCUSDT: đóng LONG")
        e.log("info", "chỉ là nhật ký")
        assert len(e.store.notices()) == 4
        [c] = e.store.closed("testnet")
        assert e.store.curve("testnet") == [[c["closed_at"], c["pnl"]]] and e.store.curve("live") == []
    run(go())


def test_old_database_gains_notice_kind(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "bot.db")
    db.execute("CREATE TABLE logs (id INTEGER PRIMARY KEY, time INTEGER, level TEXT, msg TEXT)")
    db.execute("INSERT INTO logs(time,level,msg) VALUES(1,'info','cũ')")
    db.commit()
    db.close()
    s = Store(tmp_path / "bot.db")
    s.log("warn", "mới", "alert")
    assert len(s.logs()) == 2 and [n["msg"] for n in s.notices()] == ["mới"]
