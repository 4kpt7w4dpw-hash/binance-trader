"""Nơi khớp lệnh: PaperBroker (giả lập) và BinanceBroker (testnet hoặc tiền thật).

BinanceBroker chỉ đụng tới vị thế và lệnh do chính bot tạo ra.
"""
from __future__ import annotations

import uuid
from typing import NamedTuple

from .binance import BinanceClient, BinanceError, Candle, SymbolRules, UnknownResult, plain
from .risk import Plan, Skip
from .store import Store, now_ms

RATE_LIMITED = -1003
NOT_FOUND = (-2013, -2011)
WOULD_TRIGGER = -2021  # giá đã vượt mức kích hoạt
STOP_EXISTS = -4130  # đã có sẵn một lệnh closePosition cùng chiều trên sàn
DEAD_ALGO = ("CANCELED", "CANCELLED", "EXPIRED", "REJECTED")
WEEK_MS = 7 * 86_400_000


class Account(NamedTuple):
    equity: float
    available: float
    unrealized: dict[str, float]  # theo symbol


def hit_exit(side: int, sl: float, tp: float | None, bar: Candle) -> tuple[float, str] | None:
    """Giá thoát trong một nến. Nếu nến chạm cả SL lẫn TP thì tính là SL (giả định xấu)."""
    if (bar.open - sl) * side <= 0:
        return bar.open, "Cắt lỗ"
    worst, best = (bar.low, bar.high) if side == 1 else (bar.high, bar.low)
    if (worst - sl) * side <= 0:
        return sl, "Cắt lỗ"
    if tp and (best - tp) * side >= 0:
        return tp, "Chốt lời"
    return None


def advance(p: dict, bar: Candle) -> tuple[tuple[float, str] | None, float]:
    """Xét SL, TP và dừng theo giá trong một nến. Trả về (kết quả thoát, giá tốt nhất mới)."""
    side, best = p["side"], p["best"] or p["entry"]
    label = "Khóa lãi" if p["arm"] else "Dừng theo giá"

    def active(top: float) -> bool:
        return bool(p["trail"]) and (not p["arm"] or (top - p["arm"]) * side >= 0)

    def trailing(top: float) -> float:
        return top * (1 - side * p["trail"] / 100)

    stop, follows = p["sl"], False
    if active(best) and (trailing(best) - stop) * side > 0:
        stop, follows = trailing(best), True
    if hit := hit_exit(side, stop, p["tp"], bar):
        return ((hit[0], label) if follows and hit[1] == "Cắt lỗ" else hit), best
    best = max(best, bar.high) if side == 1 else min(best, bar.low)
    # Nến lập đỉnh mới rồi đóng cửa dưới mức dừng mới: chắc chắn đã chạm.
    # Nến đóng ngược chiều lệnh: giả định xấu là lập đỉnh trước rồi mới rơi xuống đáy nến.
    worst = bar.low if side == 1 else bar.high
    if active(best) and ((bar.close - trailing(best)) * side <= 0
                         or (bar.close - bar.open) * side < 0 and (worst - trailing(best)) * side <= 0):
        return (trailing(best), label), best
    return None, best


def slip(price: float, side: int, pct: float) -> float:
    """Giá khớp bất lợi hơn cho lệnh thị trường (side 1 = mua, -1 = bán)."""
    return price * (1 + side * pct / 100)


class PaperBroker:
    mode = "paper"
    needs_key = False

    def __init__(self, store: Store):
        self.store = store
        self._bars: dict[int, Candle] = {}  # nến mới nhất ở lần kiểm tra trước, theo id vị thế

    async def prepare(self) -> None:
        pass

    async def account(self, cfg: dict, prices: dict[str, float]) -> Account:
        wallet = cfg["paper_balance"] + self.store.stats("paper")["pnl"]
        unreal, margin = {}, 0.0
        for p in self.store.active("paper"):
            price = prices.get(p["symbol"], p["entry"])
            unreal[p["symbol"]] = (price - p["entry"]) * p["side"] * p["qty"] - p["entry_fee"]
            margin += p["entry"] * p["qty"] / p["leverage"]
        equity = wallet + sum(unreal.values())
        return Account(equity, max(equity - margin, 0.0), unreal)

    async def open(self, symbol: str, side: int, plan: Plan, price: float, rules: SymbolRules, cfg: dict) -> dict:
        fill = slip(price, side, cfg["slippage_pct"])
        return self.store.add_position(
            mode="paper", symbol=symbol, side=side, qty=float(plan.qty), entry=fill, sl=float(plan.sl),
            tp=float(plan.tp) if plan.tp is not None else None, leverage=cfg["leverage"], status="open",
            trail=float(plan.trail) if plan.trail else None, best=fill,
            arm=float(plan.arm) if plan.arm else None, ref="paper", entry_fee=fill * float(plan.qty) * cfg["fee_pct"] / 100)

    async def sync(self, p: dict, candles: list[Candle], price: float, cfg: dict) -> None:
        now = now_ms()
        # Nến mở sau lần kiểm tra trước: dùng cả đỉnh/đáy. Nếu bot từng tắt, xét thêm nến đang dở lúc đó.
        gap = now - p["checked_at"] > 60_000
        before = self._bars.get(p["id"])
        if candles:
            self._bars[p["id"]] = candles[-1]
        for i, bar in enumerate(candles):
            if before and bar.time == before.time and (bar.high > before.high or bar.low < before.low):
                # Nến đang chạy vừa lập đỉnh/đáy mới giữa hai lần đọc giá.
                move = Candle(bar.time, before.close, bar.high if bar.high > before.high else before.close,
                              bar.low if bar.low < before.low else before.close, bar.close, 0)
                hit, p["best"] = advance(p, move)
                if hit:
                    return self._finish(p, *hit, cfg)
            nxt = candles[i + 1].time if i + 1 < len(candles) else now + 1
            if bar.time > p["checked_at"] or (gap and bar.time > p["opened_at"] and nxt > p["checked_at"]):
                hit, p["best"] = advance(p, bar)
                if hit:
                    return self._finish(p, *hit, cfg)
        hit, p["best"] = advance(p, Candle(now, price, price, price, price, 0))
        if hit:
            return self._finish(p, *hit, cfg)
        self.store.update_position(p["id"], checked_at=now, best=p["best"])

    async def close(self, p: dict, reason: str, price: float, cfg: dict) -> None:
        self._finish(p, price, reason, cfg)

    def _finish(self, p: dict, price: float, reason: str, cfg: dict) -> None:
        self._bars.pop(p["id"], None)
        out = slip(price, -p["side"], cfg["slippage_pct"])
        fees = p["entry_fee"] + out * p["qty"] * cfg["fee_pct"] / 100
        pnl = (out - p["entry"]) * p["side"] * p["qty"] - fees
        self.store.update_position(p["id"], status="closed", closed_at=now_ms(), exit=out, pnl=pnl,
                                   fees=fees, reason=reason)


class BinanceBroker:
    needs_key = True

    def __init__(self, client: BinanceClient, store: Store, mode: str):
        self.client, self.store, self.mode = client, store, mode
        self.amounts: dict[str, float] = {}  # vị thế thực tế trên sàn ở lần đọc gần nhất
        self._gone: dict[int, int] = {}

    async def _call(self, method: str, path: str, **params):
        return await self.client.request(method, path, params, signed=True)

    async def prepare(self) -> None:
        """Kiểm tra tài khoản trước khi chạy. Không tự đổi thiết lập tài khoản."""
        if (await self._call("GET", "/fapi/v1/positionSide/dual"))["dualSidePosition"]:
            raise Skip("Tài khoản đang ở Hedge Mode. Hãy chuyển sang One-way Mode trên Binance rồi chạy lại.")
        if (await self._call("GET", "/fapi/v1/multiAssetsMargin"))["multiAssetsMargin"]:
            raise Skip("Tài khoản đang bật Multi-Assets Mode. Hãy chuyển sang Single-Asset Mode rồi chạy lại.")

    async def _read_positions(self) -> dict[str, float]:
        rows = await self._call("GET", "/fapi/v3/positionRisk")
        self.amounts = {r["symbol"]: float(r["positionAmt"]) for r in rows if float(r["positionAmt"])}
        self._unreal = {r["symbol"]: float(r["unRealizedProfit"]) for r in rows if float(r["positionAmt"])}
        return self.amounts

    async def account(self, cfg: dict, prices: dict[str, float]) -> Account:
        acc = await self._call("GET", "/fapi/v3/account")
        await self._read_positions()
        mine = {p["symbol"] for p in self.store.active(self.mode)}
        return Account(float(acc["totalMarginBalance"]), float(acc["availableBalance"]),
                       {s: v for s, v in self._unreal.items() if s in mine})

    # ---- mở lệnh ----------------------------------------------------------
    async def open(self, symbol: str, side: int, plan: Plan, price: float, rules: SymbolRules, cfg: dict) -> dict:
        if (await self._read_positions()).get(symbol):
            raise Skip("đã có vị thế không do bot quản lý trên cặp này")
        try:
            await self._call("POST", "/fapi/v1/marginType", symbol=symbol, marginType="ISOLATED")
        except BinanceError as e:
            if e.code != -4046:  # -4046: đã là ISOLATED
                raise
        try:
            await self._call("POST", "/fapi/v1/leverage", symbol=symbol, leverage=cfg["leverage"])
        except BinanceError as e:
            if e.code == -4028:
                raise Skip(f"Binance không cho dùng đòn bẩy {cfg['leverage']}x trên cặp này") from None
            raise

        ref = "bt" + uuid.uuid4().hex[:20]
        # Ghi ý định trước khi gửi để không mất dấu lệnh nếu bot tắt đột ngột.
        p = self.store.add_position(
            mode=self.mode, symbol=symbol, side=side, qty=float(plan.qty), entry=price, sl=float(plan.sl),
            tp=float(plan.tp) if plan.tp is not None else None, leverage=cfg["leverage"], status="opening",
            trail=float(plan.trail) if plan.trail else None,
            arm=float(plan.arm) if plan.arm else None, ref=ref, opened_at=now_ms() + self.client.offset_ms)
        try:
            order = await self._call(
                "POST", "/fapi/v1/order", symbol=symbol, side="BUY" if side == 1 else "SELL", type="MARKET",
                quantity=plain(plan.qty), newClientOrderId=ref + "e", newOrderRespType="RESULT")
        except BinanceError:
            self.store.delete_position(p["id"])
            raise
        except UnknownResult:
            self.store.log("warn", f"{symbol}: chưa rõ lệnh vào đã khớp hay chưa, sẽ kiểm tra lại với sàn")
            return self.store.position(p["id"])
        await self._confirm(p, order, cfg)
        return self.store.position(p["id"])

    async def _confirm(self, p: dict, order: dict, cfg: dict) -> None:
        filled, status = float(order["executedQty"]), order["status"]
        if status not in ("FILLED", "EXPIRED", "CANCELED", "REJECTED"):
            return  # còn đang khớp, xem lại ở vòng sau
        if filled <= 0:
            self.store.delete_position(p["id"])
            self.store.log("warn", f"{p['symbol']}: lệnh vào không khớp ({status})")
            return
        # Phản hồi đặt lệnh của Binance thật có thể thiếu avgPrice. Không được để việc đó làm chậm cắt lỗ:
        # tạm dùng giá lúc có tín hiệu, đặt bảo vệ xong rồi mới hỏi lại giá khớp.
        avg = float(order.get("avgPrice") or 0)
        self.store.update_position(p["id"], status="open", qty=filled, entry=avg or p["entry"])
        try:
            await self._protect(self.store.position(p["id"]), cfg)
        finally:
            if not avg:
                await self._read_entry(p)

    async def _read_entry(self, p: dict) -> None:
        try:
            order = await self._call("GET", "/fapi/v1/order", symbol=p["symbol"], origClientOrderId=p["ref"] + "e")
        except (BinanceError, UnknownResult) as e:
            self.store.log("warn", f"{p['symbol']}: chưa đọc được giá khớp, giá vào đang hiển thị là giá tín hiệu ({e})")
            return
        if avg := float(order.get("avgPrice") or 0):
            self.store.update_position(p["id"], entry=avg)

    async def _protect(self, p: dict, cfg: dict) -> None:
        """Đặt SL trên sàn. Không đặt được SL thì đóng vị thế ngay."""
        try:
            await self._place_exit(p, "sl")
        except BinanceError as e:
            if e.code == RATE_LIMITED:
                raise
            self.store.log("error", f"{p['symbol']}: không đặt được cắt lỗ ({e}). Đóng vị thế ngay.", "alert")
            return await self.close(p, "Không đặt được cắt lỗ", p["entry"], cfg)
        await self._ensure_trail(self.store.position(p["id"]))
        await self._ensure_tp(self.store.position(p["id"]), cfg)

    async def _ensure_trail(self, p: dict) -> None:
        """Lệnh dừng theo giá nằm trên sàn nên phản ứng tức thì, không phụ thuộc vòng lặp của bot."""
        if p["trail"] and (not p["tr_ref"] or await self._algo_status(p["tr_ref"]) in ("MISSING", *DEAD_ALGO)):
            try:
                await self._place_exit(p, "tr")
            except BinanceError as e:
                if e.code != WOULD_TRIGGER or not p["arm"]:
                    raise
                await self._place_exit({**p, "arm": None}, "tr")  # giá đã vượt mức kích hoạt: khóa lãi ngay

    async def _ensure_tp(self, p: dict, cfg: dict) -> None:
        if not p["tp"] or (p["tp_ref"] and await self._algo_status(p["tp_ref"]) not in ("MISSING", *DEAD_ALGO)):
            return
        try:
            await self._place_exit(p, "tp")
        except BinanceError as e:
            if e.code != WOULD_TRIGGER:
                raise  # vị thế vẫn có cắt lỗ, vòng sau sẽ thử lại
            await self.close(p, "Chốt lời", p["tp"], cfg)

    async def _place_exit(self, p: dict, kind: str) -> None:
        rules = (await self.client.rules())[p["symbol"]]
        ref = f"{p['ref']}{kind}{uuid.uuid4().hex[:6]}"
        previous = p[f"{kind}_ref"]
        self.store.update_position(p["id"], **{f"{kind}_ref": ref})
        if kind == "tr":  # loại này không hỗ trợ closePosition
            detail = {"type": "TRAILING_STOP_MARKET", "callbackRate": p["trail"], "reduceOnly": "true",
                      "quantity": plain(rules.round_qty(p["qty"])),
                      "activatePrice": plain(rules.round_price(p["arm"])) if p["arm"] else None}
        else:
            detail = {"type": "STOP_MARKET" if kind == "sl" else "TAKE_PROFIT_MARKET", "closePosition": "true",
                      "triggerPrice": plain(rules.round_price(p[kind]))}
        try:
            await self._call(
                "POST", "/fapi/v1/algoOrder", algoType="CONDITIONAL", symbol=p["symbol"],
                side="SELL" if p["side"] == 1 else "BUY", workingType="CONTRACT_PRICE", clientAlgoId=ref, **detail)
        except BinanceError as e:
            self.store.update_position(p["id"], **{f"{kind}_ref": previous})
            if e.code == STOP_EXISTS and previous:
                return
            raise

    async def _algo_status(self, ref: str | None) -> str:
        if not ref:
            return "MISSING"
        try:
            return str((await self._call("GET", "/fapi/v1/algoOrder", clientAlgoId=ref))["algoStatus"]).upper()
        except BinanceError as e:
            if e.code in NOT_FOUND:
                return "MISSING"
            raise

    # ---- theo dõi ----------------------------------------------------------
    async def sync(self, p: dict, candles: list[Candle], price: float, cfg: dict) -> None:
        now = now_ms() + self.client.offset_ms
        if p["status"] == "opening":
            try:
                order = await self._call("GET", "/fapi/v1/order", symbol=p["symbol"], origClientOrderId=p["ref"] + "e")
            except BinanceError as e:
                if e.code in NOT_FOUND:
                    if now - p["opened_at"] > 60_000:
                        self.store.delete_position(p["id"])
                        self.store.log("warn", f"{p['symbol']}: sàn xác nhận lệnh vào không tồn tại, đã bỏ qua")
                    return
                raise
            return await self._confirm(p, order, cfg)

        if self.amounts.get(p["symbol"], 0) * p["side"] <= 0:
            if now - p["opened_at"] > 10_000:  # tránh đọc phải số liệu cũ ngay sau khi vào lệnh
                await self._finalize(p)
            return
        if p["reason"]:  # đã yêu cầu đóng nhưng chưa xong
            return await self.close(p, p["reason"], price, cfg)

        status = await self._algo_status(p["sl_ref"])
        if status in ("MISSING", "FINISHED", *DEAD_ALGO):
            # SL cũng tự mất khi vị thế vừa đóng, nên đọc lại vị thế trước khi kết luận.
            if (await self._read_positions()).get(p["symbol"], 0) * p["side"] <= 0:
                return
            self.store.log("warn", f"{p['symbol']}: vị thế đang thiếu cắt lỗ trên sàn, đặt lại", "alert")
            return await self._protect(p, cfg)
        await self._ensure_trail(p)
        await self._ensure_tp(p, cfg)

    # ---- đóng lệnh ----------------------------------------------------------
    async def close(self, p: dict, reason: str, price: float, cfg: dict) -> None:
        self.store.update_position(p["id"], reason=reason)
        if p["status"] == "opening":
            return  # sync() sẽ xác nhận lệnh vào rồi đóng ở vòng sau
        p = self.store.position(p["id"])
        rules = (await self.client.rules())[p["symbol"]]
        try:
            await self._call(
                "POST", "/fapi/v1/order", symbol=p["symbol"], side="SELL" if p["side"] == 1 else "BUY",
                type="MARKET", quantity=plain(rules.round_qty(p["qty"])), reduceOnly="true",
                newClientOrderId=f"{p['ref']}x{uuid.uuid4().hex[:6]}", newOrderRespType="RESULT")
        except BinanceError as e:
            if e.code != -2022:  # -2022: không còn vị thế để giảm
                raise
        if (await self._read_positions()).get(p["symbol"], 0) * p["side"] <= 0:
            await self._finalize(p)

    async def _finalize(self, p: dict) -> None:
        """Vị thế đã hết trên sàn: hủy SL/TP còn treo và ghi kết quả thực tế."""
        reason = p["reason"]
        if not reason:
            done = ("FINISHED", "TRIGGERED", "TRIGGERING")
            reason = "Đóng trên sàn"
            for ref, label in ((p["tp_ref"], "Chốt lời"), (p["tr_ref"], "Khóa lãi" if p["arm"] else "Dừng theo giá"), (p["sl_ref"], "Cắt lỗ")):
                try:
                    if await self._algo_status(ref) in done:
                        reason = label
                except BinanceError as e:
                    if e.code == RATE_LIMITED:
                        raise
        for ref in (p["sl_ref"], p["tp_ref"], p["tr_ref"]):
            if ref:
                try:
                    await self._call("DELETE", "/fapi/v1/algoOrder", clientAlgoId=ref)
                except BinanceError as e:
                    if e.code == RATE_LIMITED:
                        raise
        exit_price, exit_qty, pnl, fees = await self._result(p)
        first_seen = self._gone.setdefault(p["id"], now_ms())
        if exit_qty < p["qty"] * 0.999 and now_ms() - first_seen < 60_000:
            return  # sàn chưa trả đủ lịch sử khớp, đợi vòng sau
        self._gone.pop(p["id"], None)
        if not exit_qty:
            self.store.log("warn", f"{p['symbol']}: không đọc được giá thoát, hãy đối chiếu lãi/lỗ trên Binance")
        self.store.update_position(p["id"], status="closed", closed_at=now_ms(), exit=exit_price or None,
                                   pnl=pnl, fees=fees, reason=reason)

    async def _result(self, p: dict) -> tuple[float, float, float, float]:
        now, start = now_ms() + self.client.offset_ms, p["opened_at"]
        qty = value = realized = fees = 0.0
        closing = "SELL" if p["side"] == 1 else "BUY"
        while start <= now:
            rows = await self._call("GET", "/fapi/v1/userTrades", symbol=p["symbol"], startTime=start,
                                    endTime=min(start + WEEK_MS - 1, now), limit=1000)
            for t in rows:
                realized += float(t["realizedPnl"])
                fee = float(t["commission"])
                if fee and t["commissionAsset"] != "USDT":
                    fee *= await self.client.price(t["commissionAsset"] + "USDT")
                fees += fee
                if t["side"] == closing:
                    qty += float(t["qty"])
                    value += float(t["qty"]) * float(t["price"])
            start += WEEK_MS
        return (value / qty if qty else 0.0), qty, realized - fees, fees
