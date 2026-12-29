"""Chỉ báo kỹ thuật. Mọi giá trị tại i chỉ dùng dữ liệu tới i; None = chưa đủ dữ liệu."""
from __future__ import annotations

from .binance import Candle

Series = list[float | None]


def ema(values: list[float], n: int) -> Series:
    out: Series = [None] * len(values)
    if len(values) < n:
        return out
    prev = sum(values[:n]) / n
    out[n - 1] = prev
    k = 2 / (n + 1)
    for i in range(n, len(values)):
        prev += k * (values[i] - prev)
        out[i] = prev
    return out


def rsi(values: list[float], n: int) -> Series:
    out: Series = [None] * len(values)
    if len(values) <= n:
        return out
    diffs = [b - a for a, b in zip(values, values[1:])]
    gain = sum(max(d, 0) for d in diffs[:n]) / n
    loss = sum(max(-d, 0) for d in diffs[:n]) / n

    def value() -> float:
        if gain + loss == 0:
            return 50.0
        return 100 * gain / (gain + loss)

    out[n] = value()
    for i in range(n, len(diffs)):
        gain = (gain * (n - 1) + max(diffs[i], 0)) / n
        loss = (loss * (n - 1) + max(-diffs[i], 0)) / n
        out[i + 1] = value()
    return out


def atr(c: list[Candle], n: int) -> Series:
    out: Series = [None] * len(c)
    if len(c) <= n:
        return out
    tr = [max(b.high - b.low, abs(b.high - a.close), abs(b.low - a.close)) for a, b in zip(c, c[1:])]
    prev = sum(tr[:n]) / n
    out[n] = prev
    for i in range(n, len(tr)):
        prev = (prev * (n - 1) + tr[i]) / n
        out[i + 1] = prev
    return out


def supertrend(c: list[Candle], n: int, mult: float) -> list[int]:
    """Hướng xu hướng: 1 tăng, -1 giảm, 0 chưa đủ dữ liệu."""
    a = atr(c, n)
    out = [0] * len(c)
    upper = lower = 0.0
    trend = 0
    for i, bar in enumerate(c):
        if a[i] is None:
            continue
        mid = (bar.high + bar.low) / 2
        up, lo = mid + mult * a[i], mid - mult * a[i]
        if trend == 0:
            upper, lower, trend = up, lo, 1 if bar.close >= mid else -1
        else:
            prev_close = c[i - 1].close
            upper = up if up < upper or prev_close > upper else upper
            lower = lo if lo > lower or prev_close < lower else lower
            if trend == 1 and bar.close < lower:
                trend = -1
            elif trend == -1 and bar.close > upper:
                trend = 1
        out[i] = trend
    return out
