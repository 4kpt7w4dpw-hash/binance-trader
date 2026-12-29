"""Cấu hình bot: giá trị mặc định, kiểm tra hợp lệ, và API key đọc từ .env."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .binance import INTERVAL_MS
from .scanner import RANKS, TIERS
from .strategies import STRATEGIES

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = Path(os.environ.get("BOT_ENV_FILE", ROOT / ".env"))
MODES = ("paper", "testnet", "live")

# khóa: (mặc định, nhỏ nhất, lớn nhất, kiểu)
NUMBERS = {
    "leverage": (3, 1, 20, int),
    "risk_pct": (1.0, 0.1, 5.0, float),
    "max_margin_pct": (25.0, 1.0, 100.0, float),
    "max_positions": (3, 1, 10, int),
    "max_daily_loss_pct": (3.0, 0.5, 20.0, float),
    "cooldown_bars": (3, 0, 100, int),
    "atr_period": (14, 2, 100, int),
    "sl_atr": (2.0, 0.5, 10.0, float),
    "tp_atr": (3.0, 0.0, 20.0, float),
    "trail_atr": (0.0, 0.0, 20.0, float),
    "trail_start_atr": (0.0, 0.0, 20.0, float),
    "min_atr_pct": (0.0, 0.0, 10.0, float),
    "max_hold_bars": (0, 0, 1000, int),
    "auto_count": (5, 1, 50, int),
    "min_volume_m": (20.0, 0.0, 100_000.0, float),
    "max_spread_pct": (0.1, 0.01, 2.0, float),
    "max_funding_pct": (0.3, 0.01, 5.0, float),
    "paper_balance": (1000.0, 5.0, 10_000_000.0, float),
    "fee_pct": (0.05, 0.0, 0.5, float),
    "slippage_pct": (0.02, 0.0, 1.0, float),
}


# Mẫu cấu hình điền sẵn trên giao diện, chọn từ phép thử 90 ngày trên 60 coin (xem README).
_TREND_1H = {
    "auto_symbols": True, "auto_tier": "both", "auto_rank": "now", "auto_count": 5, "interval": "1h",
    "strategy": "ema_cross", "params": {"fast": 9, "slow": 21, "trend": 200}, "allow_short": True,
    "exit_on_opposite": True, "sl_atr": 2.0, "tp_atr": 6.0, "trail_atr": 2.5, "max_hold_bars": 60, "cooldown_bars": 0,
}
_SCALP_1M = {
    **_TREND_1H, "symbols": [], "paper_balance": 10.0, "interval": "1m",
    "strategy": "supertrend", "params": {"period": 10, "mult": 5.0, "trend": 200}, "min_atr_pct": 0.6,
    "sl_atr": 2.0, "tp_atr": 0.0, "trail_start_atr": 3.0, "trail_atr": 1.0, "max_hold_bars": 30, "exit_on_opposite": False, "leverage": 5, "risk_pct": 5.0, "max_margin_pct": 33.0,
    "max_positions": 3, "max_daily_loss_pct": 10.0,
}
PRESETS = {
    "trend": {"name": "Xu hướng 1 giờ", "config": {
        **_TREND_1H, "leverage": 3, "risk_pct": 1.0, "max_margin_pct": 25.0, "max_positions": 3, "max_daily_loss_pct": 3.0}},
    # Binance yêu cầu tối thiểu 5 USDT mỗi lệnh (BTC 50, ETH 20), nên vốn 10 USDT buộc phải chịu rủi ro cao hơn
    # và không giao dịch được BTC/ETH.
    "small": {"name": "Vốn nhỏ 10$", "config": {
        **_TREND_1H, "symbols": [], "paper_balance": 10.0, "leverage": 5, "risk_pct": 5.0, "max_margin_pct": 33.0,
        "max_positions": 3, "max_daily_loss_pct": 10.0}},
    "scalp": {"name": "Lướt 1 phút (thử nghiệm)", "config": _SCALP_1M},
    # Tín hiệu nhạy hơn nhưng cắt lỗ rộng và giữ lâu hơn, nên thường có vài lệnh mở cùng lúc (xem README, 28/12).
    "many": {"name": "Nhiều lệnh", "config": {
        **_SCALP_1M, "params": {"period": 10, "mult": 3.0, "trend": 200}, "auto_tier": "both", "auto_count": 30,
        "min_atr_pct": 0.3, "sl_atr": 8.0, "trail_start_atr": 12.0, "trail_atr": 4.0, "max_hold_bars": 960,
        "cooldown_bars": 30, "risk_pct": 1.5, "max_margin_pct": 10.0, "max_positions": 10, "paper_balance": 30.0}},
    "extreme": {"name": "Biến động mạnh 1 phút, 10 lệnh (thử nghiệm)", "config": {
        **_SCALP_1M, "auto_tier": "both", "auto_count": 20, "risk_pct": 3.0, "max_margin_pct": 10.0, "max_positions": 10,
        "paper_balance": 30.0}},
    "wide": {"name": "50 cặp (thử nghiệm)", "config": {
        **_SCALP_1M, "auto_tier": "any", "auto_count": 50, "leverage": 10, "max_margin_pct": 10.0, "max_positions": 8}},
}


class ConfigError(ValueError):
    pass


def default_params(strategy: str) -> dict:
    return {k: v["default"] for k, v in STRATEGIES[strategy]["params"].items()}


def defaults() -> dict:
    return {
        "mode": "paper",
        "symbols": ["BTCUSDT", "ETHUSDT"],
        "auto_symbols": False,
        "auto_tier": "both",
        "auto_rank": "day",
        "interval": "15m",
        "strategy": "ema_cross",
        "params": default_params("ema_cross"),
        "allow_short": True,
        "exit_on_opposite": True,
        **{k: v[0] for k, v in NUMBERS.items()},
    }


def _number(name: str, raw, lo, hi, kind):
    if isinstance(raw, bool):
        raise ConfigError(f"{name}: giá trị không hợp lệ")
    try:
        v = float(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"{name}: phải là số") from None
    if not lo <= v <= hi:  # cũng loại NaN
        raise ConfigError(f"{name}: phải nằm trong khoảng {lo} đến {hi}")
    if kind is int:
        if v != int(v):
            raise ConfigError(f"{name}: phải là số nguyên")
        return int(v)
    return v


def validate(raw: dict, base: dict | None = None) -> dict:
    """Trộn `raw` vào `base` và trả về cấu hình đầy đủ, hợp lệ."""
    cfg = {**defaults(), **(base or {})}
    unknown = set(raw) - set(cfg)
    if unknown:
        raise ConfigError(f"Trường không hỗ trợ: {', '.join(sorted(unknown))}")
    merged = {**cfg, **raw}
    if merged["mode"] not in MODES:
        raise ConfigError("Chế độ không hợp lệ")
    if merged["interval"] not in INTERVAL_MS:
        raise ConfigError("Khung thời gian không hợp lệ")
    if merged["strategy"] not in STRATEGIES:
        raise ConfigError("Chiến lược không hợp lệ")
    syms = merged["symbols"]
    if not isinstance(merged["auto_symbols"], bool):
        raise ConfigError("auto_symbols: phải là bật hoặc tắt")
    if not isinstance(syms, list) or len(syms) > 10 or not (syms or merged["auto_symbols"]):
        raise ConfigError("Nhập từ 1 đến 10 cặp giao dịch, hoặc bật tự động thêm coin biến động")
    syms = [str(s).strip().upper() for s in syms]
    if any(not re.fullmatch(r"[^\W_]{5,30}", s) for s in syms):
        raise ConfigError("Tên cặp giao dịch không hợp lệ (ví dụ đúng: BTCUSDT)")
    merged["symbols"] = list(dict.fromkeys(syms))
    if not isinstance(merged["auto_tier"], str) or merged["auto_tier"] not in TIERS:
        raise ConfigError("Mức biến động không hợp lệ")
    if merged["auto_rank"] not in RANKS:
        raise ConfigError("Cách xếp hạng không hợp lệ")
    for b in ("allow_short", "exit_on_opposite"):
        if not isinstance(merged[b], bool):
            raise ConfigError(f"{b}: phải là bật hoặc tắt")
    for k, (_, lo, hi, kind) in NUMBERS.items():
        merged[k] = _number(k, merged[k], lo, hi, kind)
    spec = STRATEGIES[merged["strategy"]]["params"]
    given = merged["params"] if isinstance(merged["params"], dict) else {}
    merged["params"] = {
        k: _number(s["label"], given.get(k, s["default"]), s["min"], s["max"],
                   int if isinstance(s["default"], int) else float)
        for k, s in spec.items()
    }
    if "fast" in spec and merged["params"]["fast"] >= merged["params"]["slow"]:
        raise ConfigError("EMA nhanh phải nhỏ hơn EMA chậm")
    return merged


def load_env(path: Path = ENV_FILE) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def credentials(mode: str) -> tuple[str, str]:
    prefix = {"live": "BINANCE_", "testnet": "BINANCE_TESTNET_"}.get(mode)
    if not prefix:
        return "", ""
    return os.environ.get(prefix + "API_KEY", ""), os.environ.get(prefix + "API_SECRET", "")
