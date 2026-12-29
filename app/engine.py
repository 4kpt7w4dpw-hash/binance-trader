"""Vòng lặp giao dịch.

Vòng lặp luôn chạy khi server bật để theo dõi vị thế đang mở. Nút Bắt đầu/Dừng chỉ quyết định
bot có được xử lý tín hiệu mới (vào lệnh, đảo chiều) hay không.
"""
from __future__ import annotations

import asyncio
import time

from .binance import INTERVAL_MS, PROD_URL, TESTNET_URL, BinanceClient, BinanceError, Candle, UnknownResult
from .brokers import Account, BinanceBroker, PaperBroker
from .config import PRESETS, ConfigError, credentials, defaults, validate
from .indicators import atr
from .risk import Skip, plan_entry
from .scanner import measure_speed, pick, scan
from .store import Store, now_ms
from .strategies import signals

DAY_MS = 86_400_000
POLL_SECONDS = 4
GAP_SECONDS = 60  # vòng lặp im lặng lâu hơn mức này nghĩa là máy đã ngủ hoặc bị treo
# Nến chỉ chắc chắn đã chốt khi sàn trả về nến kế tiếp. Sàn thường cập nhật trễ 3-9 giây (đo ngày 28/12/2026);
# quá mức này mà chưa có nến kế thì coi như coin không có giao dịch mới.
SETTLE_MS = 10_000
HISTORY = 499  # số nến giữ trong bộ nhớ
SCAN_SECONDS = {"day": 300, "now": 60}


def make_broker(mode: str, store: Store):
    """Trả về (client dữ liệu giá, broker) cho từng chế độ."""
    if mode == "paper":
        return BinanceClient(PROD_URL), PaperBroker(store)
    client = BinanceClient(TESTNET_URL if mode == "testnet" else PROD_URL, *credentials(mode))
    return client, BinanceBroker(client, store, mode)


class Engine:
    def __init__(self, store: Store, factory=make_broker):
        self.store, self.factory = store, factory
        try:
            self.cfg = validate(store.get("config", PRESETS["many"]["config"]))
        except ConfigError:
            self.cfg = defaults()
        self.client, self.broker = factory(self.cfg["mode"], store)
        self.universe: list[str] = []  # coin do bộ quét chọn
        self.market: list[dict] = []
        self.scanned_at = 0.0
        self.running = False
        # Đang chạy thì bị tắt (mất điện, server khởi động lại): tự chạy tiếp, trừ tiền thật.
        self.resuming = bool(store.get("resume")) and self.mode != "live"
        self.lock = asyncio.Lock()
        self.candles: dict[str, list[Candle]] = {}
        self.account: Account | None = None
        self.seen: dict[str, int] = {}
        self.asof: dict[str, int] = {}  # thời điểm của dữ liệu nến đang giữ
        self.waiting = False  # có nến vừa đóng nhưng sàn chưa chốt số liệu
        self.error: str | None = None
        self.last_ok = 0
        self._last_log = ("", 0.0)
        self._last_tick = 0.0
        self.gap: dict | None = None  # lần gián đoạn gần nhất
        self._task: asyncio.Task | None = None

    # ---- tiện ích --------------------------------------------------------
    @property
    def mode(self) -> str:
        return self.cfg["mode"]

    def log(self, level: str, msg: str, kind: str | None = None) -> None:
        """Ghi nhật ký, bỏ qua thông báo lỗi giống hệt lặp lại trong 5 phút."""
        if level != "info" and self._last_log[0] == msg and time.time() - self._last_log[1] < 300:
            return
        self._last_log = (msg, time.time())
        self.store.log(level, msg, kind)

    def symbols(self) -> list[str]:
        """Cặp tự nhập, cộng thêm coin biến động nếu bật tự động."""
        extra = self.universe if self.cfg["auto_symbols"] else []
        return list(dict.fromkeys(self.cfg["symbols"] + extra))

    def cost_cfg(self, symbol: str) -> dict:
        """Cấu hình với trượt giá ít nhất bằng spread thực tế, vì coin biến động thường có spread rộng."""
        spread = next((r["spread"] for r in self.market if r["symbol"] == symbol), 0.0)
        return {**self.cfg, "slippage_pct": max(self.cfg["slippage_pct"], spread)}

    def choose_symbols(self) -> None:
        if not self.cfg["auto_symbols"]:
            return
        new = pick(self.market, self.cfg, self.universe)
        if set(new) != set(self.universe):
            self.log("info", "Coin biến động đang theo dõi: " + (", ".join(new) or "không có coin nào đạt bộ lọc"))
        self.universe = new

    async def refresh_market(self) -> None:
        iv = INTERVAL_MS[self.cfg["interval"]]
        phase = (now_ms() + self.client.offset_ms) % iv
        if self.market and (phase < SETTLE_MS + 2000 or iv - phase < 8000):
            return  # quét mất vài giây, tránh làm trễ việc xét tín hiệu lúc nến đóng
        live = self.cfg["auto_symbols"] and self.cfg["auto_rank"] == "now"
        if time.time() - self.scanned_at >= SCAN_SECONDS["now" if live else "day"]:
            rows = await scan(self.client)
            if live:
                await measure_speed(self.client, rows, self.cfg)
            self.market = rows
            self.scanned_at = time.time()
            self.choose_symbols()

    def prices(self) -> dict[str, float]:
        return {s: c[-1].close for s, c in self.candles.items() if c}

    def daily_pnl(self) -> float:
        day = now_ms() // DAY_MS * DAY_MS
        open_pnl = sum(self.account.unrealized.values()) if self.account else 0.0
        return self.store.stats(self.mode, day)["pnl"] + open_pnl

    def daily_limit_hit(self) -> bool:
        if not self.account:
            return False
        pnl = self.daily_pnl()
        start = self.account.equity - pnl
        return start <= 0 or -pnl >= start * self.cfg["max_daily_loss_pct"] / 100

    def has_key(self) -> bool:
        return not self.broker.needs_key or all(credentials(self.mode))

    # ---- lệnh từ giao diện --------------------------------------------------
    async def start(self, confirm: str = "") -> None:
        if self.running:
            return
        if self.mode == "live" and confirm != "LIVE":
            raise ConfigError("Cần gõ LIVE để xác nhận giao dịch bằng tiền thật")
        if not self.has_key():
            raise ConfigError("Chưa có API key cho chế độ này. Điền vào file .env rồi khởi động lại bot.")
        async with self.lock:
            await self.refresh_market()
            missing = [s for s in self.symbols() if s not in await self.client.rules()]
            if missing:
                raise ConfigError(f"Không có hợp đồng USDT vĩnh cửu đang giao dịch cho: {', '.join(missing)}")
            await self.broker.prepare()
            self.seen.clear()  # chỉ xử lý tín hiệu của nến đóng SAU khi bấm Bắt đầu
            self.running = True
            self.resuming = False
            self.store.set("resume", True)
        self.log("info", f"Bắt đầu chạy ({self.mode}): {', '.join(self.symbols()) or 'chờ coin đạt bộ lọc'} khung {self.cfg['interval']}", "start")

    def _halt(self) -> None:
        self.running = self.resuming = False
        self.store.set("resume", False)

    async def _resume(self) -> None:
        try:
            await self.start()
            self.log("info", "Đã tự chạy tiếp sau khi khởi động lại")
        except (BinanceError, UnknownResult) as e:
            self.log("warn", f"Chưa chạy tiếp được, sẽ thử lại ({e})")
        except (ConfigError, Skip) as e:
            self.resuming = False
            self.log("error", f"Không tự chạy tiếp được: {e}", "alert")

    def stop(self) -> None:
        was_running = self.running
        self._halt()
        if was_running:
            self.log("info", "Đã dừng nhận tín hiệu mới. Vị thế đang mở vẫn được theo dõi SL/TP.", "stop")

    async def configure(self, raw: dict) -> dict:
        async with self.lock:
            if self.running:
                raise ConfigError("Hãy dừng bot trước khi đổi cấu hình")
            new = validate(raw, self.cfg)
            if new["mode"] != self.mode:
                if self.store.active(self.mode):
                    raise ConfigError("Còn vị thế đang mở ở chế độ hiện tại. Hãy đóng hết trước khi chuyển chế độ.")
                await self.client.close()
                self.client, self.broker = self.factory(new["mode"], self.store)
                self.candles, self.account, self.error = {}, None, None
                self.market, self.universe, self.scanned_at = [], [], 0.0
            if new["interval"] != self.cfg["interval"]:
                self.candles = {}
            self.cfg = new
            self.store.set("config", new)
            if new["auto_symbols"]:
                self.market, self.scanned_at = [], 0.0  # tiêu chí chọn coin có thể đã đổi: quét lại ngay
                try:
                    await self.refresh_market()
                except (BinanceError, UnknownResult) as e:
                    self.log("warn", f"Chưa quét được thị trường, sẽ tự thử lại ({e})")
            self.log("info", "Đã lưu cấu hình")
            return new

    async def use_key(self, save) -> None:
        """Lưu key tiền thật mới (hàm save), rồi nối lại nếu đang ở chế độ tiền thật."""
        async with self.lock:
            if self.mode == "live" and self.running or self.store.active("live"):
                raise ConfigError("Hãy dừng bot và đóng hết vị thế tiền thật trước khi đổi key.")
            save()
            if self.mode == "live":
                await self.client.close()
                self.client, self.broker = self.factory(self.mode, self.store)
                self.account, self.error = None, None
            self.log("info", "Đã lưu API key tài khoản thật")

    async def close_position(self, pid: int, reason: str = "Đóng thủ công") -> None:
        async with self.lock:
            p = self.store.position(pid)
            if not p or p["status"] == "closed" or p["mode"] != self.mode:
                raise ConfigError("Vị thế không còn mở")
            await self._close(p, reason)

    async def panic(self) -> list[str]:
        """Dừng bot và đóng mọi vị thế của bot. Trả về danh sách lỗi, nếu có."""
        self._halt()
        errors = []
        async with self.lock:
            self.log("warn", "DỪNG KHẨN CẤP: dừng bot và đóng toàn bộ vị thế của bot", "stop")
            for p in self.store.active(self.mode):
                try:
                    await self._close(p, "Dừng khẩn cấp")
                except (BinanceError, UnknownResult) as e:
                    errors.append(f"{p['symbol']}: {e}")
                    self.log("error", f"{p['symbol']}: chưa đóng được, sẽ tự thử lại ({e})", "alert")
        return errors

    async def reset_paper(self) -> None:
        async with self.lock:
            if self.running and self.mode == "paper":
                raise ConfigError("Hãy dừng bot trước khi xóa dữ liệu giả lập")
            self.store.reset_mode("paper")
            self.log("info", "Đã xóa lịch sử giả lập")

    async def _close(self, p: dict, reason: str) -> None:
        price = self.prices().get(p["symbol"])
        if price is None and self.mode == "paper":
            price = await self.client.price(p["symbol"])
        await self.broker.close(p, reason, price or p["entry"], self.cost_cfg(p["symbol"]))
        self._report_closed(p)

    def _report_closed(self, before: dict) -> None:
        p = self.store.position(before["id"])
        if p and p["status"] == "closed":
            self.log("info", f"{p['symbol']}: đóng {'LONG' if p['side'] == 1 else 'SHORT'}, "
                             f"{p['reason'].lower()}, lãi/lỗ {p['pnl']:+.2f} USDT", "win" if p["pnl"] > 0 else "loss")

    # ---- vòng lặp ----------------------------------------------------------
    def launch(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def shutdown(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self.client.close()

    async def _loop(self) -> None:
        while True:
            try:
                if self.resuming:
                    await self._resume()
                async with self.lock:
                    await self.tick()
            except Exception as e:  # vòng lặp không được phép chết khi còn vị thế mở
                self.error = str(e) or type(e).__name__
                self.log("error", self.error)
            # Dậy ngay sau khi nến đóng để khung ngắn không vào lệnh trễ.
            left = 60 - (time.time() + self.client.offset_ms / 1000) % 60 + 0.3
            await asyncio.sleep(min(1 if self.waiting else POLL_SECONDS, left))

    async def _update_candles(self, symbol: str, price: float | None, held: bool) -> bool:
        """Cập nhật nến với ít lượt gọi API nhất. Trả về True nếu dữ liệu đã mới.

        Coin chưa có vị thế chỉ cần giá mới nhất cho nến đang chạy, và tải nến thật khi nến vừa đóng.
        Coin đang có vị thế thì tải nến ở mọi vòng để không bỏ sót cú giật giá chạm SL/TP.
        """
        iv = INTERVAL_MS[self.cfg["interval"]]
        cached = self.candles.get(symbol)
        now = now_ms() + self.client.offset_ms
        if cached and not held and now < cached[-1].time + iv:
            if price is None:
                return False
            c = cached[-1]
            self.asof[symbol] = now
            cached[-1] = c._replace(high=max(c.high, price), low=min(c.low, price), close=price)
            return True
        missing = (now - cached[-1].time) // iv + 2 if cached else HISTORY
        new = await self.client.klines(symbol, self.cfg["interval"], limit=missing if missing < 100 else HISTORY)
        if not new:
            return False
        if cached and missing < 100 and new[0].time <= cached[-1].time:
            new = [c for c in cached if c.time < new[0].time] + new
        elif len(new) < HISTORY and missing < 100:
            new = await self.client.klines(symbol, self.cfg["interval"], limit=HISTORY)  # dữ liệu bị đứt quãng
        self.candles[symbol] = new[-HISTORY:]
        self.asof[symbol] = now
        return True

    def _note_gap(self) -> None:
        now, before = time.time(), self._last_tick
        self._last_tick = now
        if before and now - before > GAP_SECONDS:
            self.gap = {"from": int(before * 1000), "to": int(now * 1000)}
            self.log("warn", f"Bot bị gián đoạn {(now - before) / 60:.0f} phút, có thể do máy ngủ. "
                             "Tín hiệu trong lúc đó đã bị bỏ lỡ.", "alert")

    async def tick(self) -> None:
        self._note_gap()
        self.waiting = False
        await self.client.sync_time()
        problems, fresh = [], set()
        try:
            await self.refresh_market()
        except (BinanceError, UnknownResult) as e:
            problems.append(f"Quét thị trường: {e}")  # vẫn dùng danh sách coin cũ
        active = self.store.active(self.mode)
        symbols = list(dict.fromkeys(self.symbols() + [p["symbol"] for p in active]))
        self.candles = {s: c for s, c in self.candles.items() if s in symbols}
        try:
            latest = await self.client.prices()
        except (BinanceError, UnknownResult) as e:
            latest = {}
            problems.append(f"Đọc giá: {e}")
        held = {p["symbol"] for p in active}
        results = await asyncio.gather(
            *(self._update_candles(s, latest.get(s), s in held) for s in symbols), return_exceptions=True)
        for s, r in zip(symbols, results):
            if isinstance(r, Exception):
                problems.append(f"{s}: {r}")
            elif r:
                fresh.add(s)
        if not self.has_key():
            self.error = "Chưa có API key cho chế độ này trong file .env"
            return
        self.account = await self.broker.account(self.cfg, self.prices())
        for p in active:
            # Trên sàn thật vẫn đối chiếu được vị thế kể cả khi thiếu dữ liệu nến.
            if p["symbol"] not in fresh and self.mode == "paper":
                continue
            try:
                c = self.candles.get(p["symbol"], [])
                await self.broker.sync(p, c, c[-1].close if c else p["entry"],
                                       self.cost_cfg(p["symbol"]))
                self._report_closed(p)
                await self._close_if_expired(p)
            except (BinanceError, UnknownResult) as e:
                problems.append(f"{p['symbol']}: {e}")
        if active:
            self.account = await self.broker.account(self.cfg, self.prices())
        for s in symbols:  # gồm cả coin đã rời danh sách nhưng còn vị thế
            if self.running and s in fresh:
                try:
                    await self._evaluate(s)
                except Skip as e:
                    self.log("info", f"{s}: bỏ qua tín hiệu, {e}")
                except (BinanceError, UnknownResult) as e:
                    problems.append(f"{s}: {e}")
        self.error = "; ".join(problems) or None
        if problems:
            self.log("error", self.error)
        else:
            self.last_ok = now_ms()

    async def _close_if_expired(self, p: dict) -> None:
        limit = self.cfg["max_hold_bars"] * INTERVAL_MS[self.cfg["interval"]]
        now = now_ms() + self.client.offset_ms
        if limit and now - p["opened_at"] >= limit and self.store.position(p["id"])["status"] == "open":
            await self._close(p, "Hết thời gian giữ")

    async def _evaluate(self, symbol: str) -> None:
        cfg, iv = self.cost_cfg(symbol), INTERVAL_MS[self.cfg["interval"]]
        now = now_ms() + self.client.offset_ms
        # Xét theo thời điểm của dữ liệu, không phải đồng hồ: nến có thể đóng ngay sau khi vừa đọc giá.
        candles = [c for c in self.candles[symbol] if c.time + iv <= self.asof.get(symbol, 0)]
        if not candles:
            return
        last = candles[-1]
        if last.time == self.candles[symbol][-1].time and now < last.time + iv + SETTLE_MS:
            self.waiting = True  # chưa thấy nến kế tiếp nên số liệu nến này có thể chưa chốt
            return
        previous = self.seen.get(symbol)
        self.seen[symbol] = last.time
        if previous is None or last.time <= previous:
            return
        side = signals(cfg["strategy"], candles, cfg["params"])[-1]
        if not side:
            return
        name = "LONG" if side == 1 else "SHORT"
        late = (now - last.time - iv) / 1000
        if late > max(20, iv / 10_000):
            raise Skip(f"{name} đã trễ {late:.0f} giây (ví dụ vừa mất mạng)")
        self.log("info", f"{symbol}: tín hiệu {name} tại {last.close:g}")
        price = self.candles[symbol][-1].close
        reversing = False
        held = next((p for p in self.store.active(self.mode) if p["symbol"] == symbol), None)
        if held:
            if held["side"] == side or not cfg["exit_on_opposite"]:
                return
            await self.broker.close(held, "Tín hiệu ngược", price, cfg)
            self._report_closed(held)
            if self.store.position(held["id"])["status"] != "closed":
                return
            reversing = True
            self.account = await self.broker.account(cfg, self.prices())
        if symbol not in self.symbols() or side == -1 and not cfg["allow_short"]:
            return
        if self.daily_limit_hit():
            raise Skip("đã chạm giới hạn lỗ trong ngày, chờ sang ngày mới (UTC)")
        if len(self.store.active(self.mode)) >= cfg["max_positions"]:
            raise Skip("đã đủ số vị thế tối đa")
        waited = last.time + iv - self.store.last_closed_at(self.mode, symbol)
        if cfg["cooldown_bars"] and not reversing and waited < cfg["cooldown_bars"] * iv:
            raise Skip("đang trong thời gian nghỉ sau lệnh trước")
        rules = (await self.client.rules()).get(symbol)
        a = atr(candles, cfg["atr_period"])[-1]
        if not rules or not a or not self.account:
            raise Skip("chưa đủ dữ liệu")
        plan = plan_entry(side, price, a, self.account.equity, self.account.available, rules, cfg)
        if not self.running:  # có thể vừa bấm Dừng trong lúc đang tính
            return
        p = await self.broker.open(symbol, side, plan, price, rules, cfg)
        self.account = await self.broker.account(cfg, self.prices())
        if p:
            self._report_closed(p)  # trường hợp phải đóng ngay vì không đặt được SL
        if p and p["status"] == "open":
            self.log("info", f"{symbol}: mở {name} {p['qty']:g} tại {p['entry']:g}, SL {p['sl']:g}"
                             + (f", TP {p['tp']:g}" if p["tp"] else "")
                             + (f", khóa lãi từ {p['arm']:g}" if p["arm"] else ""), "open")
