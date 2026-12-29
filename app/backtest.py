"""Backtest một cặp. Dùng chung tín hiệu, cách tính khối lượng và luật SL/TP với bot chạy thật.

Tín hiệu lấy ở nến i đã đóng, vào lệnh ở giá mở của nến i+1. Không tính phí funding
và giới hạn lỗ trong ngày.
"""
from __future__ import annotations

from .binance import INTERVAL_MS, Candle, SymbolRules
from .brokers import advance, slip
from .indicators import atr
from .risk import Skip, plan_entry
from .strategies import signals


def run(candles: list[Candle], rules: SymbolRules, cfg: dict) -> dict:
    iv, fee = INTERVAL_MS[cfg["interval"]], cfg["fee_pct"] / 100
    sig, a = signals(cfg["strategy"], candles, cfg["params"]), atr(candles, cfg["atr_period"])
    cash = start = cfg["paper_balance"]
    pos: dict | None = None
    trades: list[dict] = []
    curve: list[tuple[int, float]] = []
    last_exit = 0
    skipped = 0

    def close(price: float, reason: str, t: int) -> None:
        nonlocal cash, pos, last_exit
        out = slip(price, -pos["side"], cfg["slippage_pct"])
        fees = pos["fee"] + out * pos["qty"] * fee
        pnl = (out - pos["entry"]) * pos["side"] * pos["qty"] - fees
        cash += pnl
        trades.append({"side": pos["side"], "opened_at": pos["t"], "closed_at": t, "entry": pos["entry"],
                       "exit": out, "qty": pos["qty"], "pnl": pnl, "reason": reason})
        pos, last_exit = None, t

    for i in range(1, len(candles)):
        bar, side = candles[i], sig[i - 1]
        if pos and cfg["max_hold_bars"] and bar.time - pos["t"] >= cfg["max_hold_bars"] * iv:
            close(bar.open, "Hết thời gian giữ", bar.time)
        if side and cash > 0:
            reversing = False
            if pos and pos["side"] != side and cfg["exit_on_opposite"]:
                close(bar.open, "Tín hiệu ngược", bar.time)
                reversing = True
            ready = reversing or bar.time - last_exit >= cfg["cooldown_bars"] * iv
            if not pos and ready and a[i - 1] and (side == 1 or cfg["allow_short"]):
                try:
                    plan = plan_entry(side, bar.open, a[i - 1], cash, cash, rules, cfg)
                    entry, qty = slip(bar.open, side, cfg["slippage_pct"]), float(plan.qty)
                    pos = {"side": side, "qty": qty, "entry": entry, "t": bar.time, "fee": entry * qty * fee,
                           "sl": float(plan.sl), "tp": float(plan.tp) if plan.tp is not None else None,
                           "trail": float(plan.trail) if plan.trail else None,
                           "arm": float(plan.arm) if plan.arm else None, "best": entry}
                except Skip:
                    skipped += 1
        if pos:
            hit, pos["best"] = advance(pos, bar)
            if hit:
                close(*hit, bar.time + iv)
        open_pnl = (bar.close - pos["entry"]) * pos["side"] * pos["qty"] - pos["fee"] if pos else 0.0
        curve.append((bar.time + iv, cash + open_pnl))
    if pos:
        close(candles[-1].close, "Hết dữ liệu", candles[-1].time + iv)
        curve[-1] = (curve[-1][0], cash)

    peak, drawdown = start, 0.0
    for _, v in curve:
        peak = max(peak, v)
        drawdown = max(drawdown, (peak - v) / peak)
    wins = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    losses = -sum(t["pnl"] for t in trades if t["pnl"] <= 0)
    step = max(1, len(curve) // 600)
    thin = curve[::step] + ([curve[-1]] if curve and (len(curve) - 1) % step else [])
    return {
        "from": candles[0].time, "to": candles[-1].time + iv, "bars": len(candles),
        "start": start, "end": cash, "return_pct": (cash / start - 1) * 100,
        "hold_pct": (candles[-1].close / candles[0].open - 1) * 100,
        "max_drawdown_pct": drawdown * 100, "trades": len(trades),
        "win_rate": 100 * sum(t["pnl"] > 0 for t in trades) / len(trades) if trades else None,
        "profit_factor": wins / losses if losses else None,
        "skipped": skipped, "curve": thin, "list": trades[::-1],
    }
