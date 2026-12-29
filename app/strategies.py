"""Chiến lược giao dịch.

Mỗi chiến lược nhận danh sách nến ĐÃ ĐÓNG và trả về một danh sách cùng độ dài:
1 = tín hiệu mua (long), -1 = tín hiệu bán (short), 0 = không có tín hiệu.
Bot và backtest dùng chung các hàm này. Muốn thêm chiến lược: viết hàm rồi khai báo ở STRATEGIES.
"""
from __future__ import annotations

from .binance import Candle
from .indicators import ema, rsi, supertrend


def _trend_ok(side: int, close: float, trend: float | None, enabled: bool) -> bool:
    if not enabled:
        return True
    return trend is not None and (close > trend if side == 1 else close < trend)


def ema_cross(c: list[Candle], p: dict) -> list[int]:
    close = [x.close for x in c]
    fast, slow, trend = ema(close, p["fast"]), ema(close, p["slow"]), ema(close, max(p["trend"], 1))
    out = [0] * len(c)
    for i in range(1, len(c)):
        if None in (fast[i - 1], slow[i - 1]):
            continue
        before, now = fast[i - 1] - slow[i - 1], fast[i] - slow[i]
        side = 1 if before <= 0 < now else -1 if before >= 0 > now else 0
        if side and _trend_ok(side, close[i], trend[i], p["trend"] > 0):
            out[i] = side
    return out


def rsi_reversion(c: list[Candle], p: dict) -> list[int]:
    close = [x.close for x in c]
    r, trend = rsi(close, p["period"]), ema(close, max(p["trend"], 1))
    out = [0] * len(c)
    for i in range(1, len(c)):
        if r[i - 1] is None:
            continue
        side = 1 if r[i - 1] < p["oversold"] <= r[i] else -1 if r[i - 1] > p["overbought"] >= r[i] else 0
        if side and _trend_ok(side, close[i], trend[i], p["trend"] > 0):
            out[i] = side
    return out


def supertrend_flip(c: list[Candle], p: dict) -> list[int]:
    t = supertrend(c, p["period"], p["mult"])
    trend = ema([x.close for x in c], max(p["trend"], 1))
    out = [0] * len(c)
    for i in range(1, len(c)):
        if t[i - 1] and t[i] != t[i - 1] and _trend_ok(t[i], c[i].close, trend[i], p["trend"] > 0):
            out[i] = t[i]
    return out


def donchian_breakout(c: list[Candle], p: dict) -> list[int]:
    n, out = p["period"], [0] * len(c)
    trend = ema([x.close for x in c], max(p["trend"], 1))
    for i in range(n + 1, len(c)):
        hi, lo = max(x.high for x in c[i - n:i]), min(x.low for x in c[i - n:i])
        # Chỉ tính cú phá vỡ đầu tiên, không lặp lại tín hiệu ở mọi nến tiếp theo.
        phi, plo = max(x.high for x in c[i - n - 1:i - 1]), min(x.low for x in c[i - n - 1:i - 1])
        side = 0
        if c[i].close > hi and c[i - 1].close <= phi:
            side = 1
        elif c[i].close < lo and c[i - 1].close >= plo:
            side = -1
        if side and _trend_ok(side, c[i].close, trend[i], p["trend"] > 0):
            out[i] = side
    return out


def momentum(c: list[Candle], p: dict) -> list[int]:
    """Vào theo đà: giá phá đỉnh/đáy ngắn hạn, cùng hướng EMA và khối lượng tăng vọt."""
    n, look, close = p["period"], 20, [x.close for x in c]
    fast, slow = ema(close, p["fast"]), ema(close, p["slow"])
    out = [0] * len(c)
    for i in range(max(n, look), len(c)):
        if slow[i] is None or fast[i] is None:
            continue
        side = 1 if fast[i] > slow[i] else -1 if fast[i] < slow[i] else 0
        window = c[i - n:i]
        broke = close[i] > max(x.high for x in window) if side == 1 else close[i] < min(x.low for x in window)
        if side and broke and c[i].volume > p["volume"] * sum(x.volume for x in c[i - look:i]) / look:
            out[i] = side
    return out


def _p(label: str, default, lo, hi, step=1) -> dict:
    return {"label": label, "default": default, "min": lo, "max": hi, "step": step}


STRATEGIES: dict[str, dict] = {
    "momentum": {
        "name": "Lướt theo đà",
        "desc": "Vào lệnh khi giá phá đỉnh hoặc đáy ngắn hạn, cùng hướng xu hướng và khối lượng tăng vọt. Dùng cho khung ngắn, thoát nhanh.",
        "fn": momentum,
        "params": {"period": _p("Phá đỉnh/đáy N nến", 10, 3, 100), "fast": _p("EMA nhanh", 9, 2, 100),
                   "slow": _p("EMA chậm", 21, 3, 200), "volume": _p("Khối lượng gấp (lần)", 1.5, 0, 10, 0.1)},
    },
    "ema_cross": {
        "name": "Giao cắt EMA",
        "desc": "Vào lệnh khi EMA nhanh cắt EMA chậm, chỉ theo hướng của EMA xu hướng. Hợp thị trường có xu hướng.",
        "fn": ema_cross,
        "params": {"fast": _p("EMA nhanh", 12, 2, 100), "slow": _p("EMA chậm", 26, 3, 200),
                   "trend": _p("EMA xu hướng (0 = tắt)", 200, 0, 300)},
    },
    "supertrend": {
        "name": "Supertrend",
        "desc": "Đảo chiều khi giá phá dải ATR. Bám xu hướng, dễ nhiễu khi giá đi ngang.",
        "fn": supertrend_flip,
        "params": {"period": _p("Chu kỳ ATR", 10, 2, 100), "mult": _p("Hệ số", 3.0, 0.5, 10, 0.1),
                   "trend": _p("EMA xu hướng (0 = tắt)", 0, 0, 300)},
    },
    "donchian": {
        "name": "Phá vỡ Donchian",
        "desc": "Vào lệnh khi giá đóng cửa vượt đỉnh hoặc đáy của N nến trước.",
        "fn": donchian_breakout,
        "params": {"period": _p("Số nến", 20, 5, 200), "trend": _p("EMA xu hướng (0 = tắt)", 200, 0, 300)},
    },
    "rsi": {
        "name": "RSI hồi quy",
        "desc": "Mua khi RSI thoát vùng quá bán, bán khi thoát vùng quá mua. Hợp thị trường đi ngang.",
        "fn": rsi_reversion,
        "params": {"period": _p("Chu kỳ RSI", 14, 2, 100), "oversold": _p("Quá bán", 30, 5, 50),
                   "overbought": _p("Quá mua", 70, 50, 95), "trend": _p("EMA xu hướng (0 = tắt)", 200, 0, 300)},
    },
}


def signals(strategy: str, candles: list[Candle], params: dict) -> list[int]:
    return STRATEGIES[strategy]["fn"](candles, params)
