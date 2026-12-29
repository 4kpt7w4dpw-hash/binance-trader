"""Tính khối lượng lệnh và mức SL/TP. Bot và backtest dùng chung."""
from __future__ import annotations

from decimal import Decimal
from typing import NamedTuple

from .binance import SymbolRules


# Tỷ lệ ký quỹ duy trì giả định. Coin nhỏ thường cao hơn BTC nên lấy mức thận trọng.
MAINTENANCE = 0.025


class Plan(NamedTuple):
    qty: Decimal
    sl: Decimal
    tp: Decimal | None
    trail: Decimal | None = None  # % giá được phép lùi từ đỉnh/đáy tốt nhất trước khi thoát
    arm: Decimal | None = None  # giá phải chạm tới thì mới bắt đầu khóa lãi; None = ngay từ đầu


class Skip(Exception):
    """Không vào lệnh, kèm lý do."""


def plan_entry(side: int, price: float, atr: float, equity: float, available: float,
               rules: SymbolRules, cfg: dict) -> Plan:
    dist = atr * cfg["sl_atr"]
    if price <= 0 or dist <= 0 or equity <= 0:
        raise Skip("thiếu dữ liệu giá hoặc vốn")
    if atr / price * 100 < cfg["min_atr_pct"]:
        raise Skip(f"mỗi nến chỉ dao động {atr / price * 100:.2f}%, quá nhỏ so với phí")
    # Với ký quỹ cô lập, giá thanh lý cách giá vào khoảng 1/đòn bẩy trừ ký quỹ duy trì. SL phải khớp trước đó.
    if dist / price > 0.8 * (1 / cfg["leverage"] - MAINTENANCE):
        raise Skip("cắt lỗ quá xa so với đòn bẩy, có thể bị thanh lý trước khi chạm SL")
    sl = rules.round_price(price - side * dist)
    tp = rules.round_price(price + side * atr * cfg["tp_atr"]) if cfg["tp_atr"] > 0 else None
    if sl <= 0 or (tp is not None and tp <= 0):
        raise Skip("mức SL/TP không hợp lệ")
    # Lỗ khi chạm SL gồm cả phí hai chiều và trượt giá.
    cost = price * 2 * (cfg["fee_pct"] + cfg["slippage_pct"]) / 100
    by_risk = equity * cfg["risk_pct"] / 100 / (dist + cost)
    margin = min(equity * cfg["max_margin_pct"] / 100, available * 0.95)
    by_margin = margin * cfg["leverage"] / price
    qty = rules.round_qty(min(by_risk, by_margin))
    if qty < rules.min_qty or qty * Decimal(str(price)) < rules.min_notional:
        raise Skip(f"khối lượng quá nhỏ (Binance yêu cầu tối thiểu {rules.min_notional} USDT mỗi lệnh)")
    trail = arm = None
    if cfg["trail_atr"] > 0:  # Binance nhận từ 0,1% đến 20%, một chữ số thập phân
        trail = min(max(Decimal(str(round(atr * cfg["trail_atr"] / price * 100, 1))), Decimal("0.1")), Decimal(20))
        if cfg["trail_start_atr"] > 0:
            arm = rules.round_price(price + side * atr * cfg["trail_start_atr"])
    return Plan(qty, sl, tp, trail, arm)
