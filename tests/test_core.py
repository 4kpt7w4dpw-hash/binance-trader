import math
import random
from decimal import Decimal

import pytest

from app import backtest
from app.binance import Candle, SymbolRules, plain
from app.brokers import advance, hit_exit
from app.config import PRESETS, ConfigError, defaults, validate
from app.indicators import atr, ema, rsi
from app.risk import Skip, plan_entry
from app.scanner import pick, rejection, tier
from app.strategies import STRATEGIES, signals

D = Decimal
RULES = SymbolRules("BTCUSDT", "USDT", D("0.10"), D("0.001"), D("0.001"), D("120"), D("50"))


def walk(n, seed=1, start=50_000.0):
    rnd, price, out = random.Random(seed), start, []
    for i in range(n):
        o = price
        price *= 1 + rnd.gauss(0, 0.004) + 0.002 * math.sin(i / 40)
        hi, lo = max(o, price) * (1 + rnd.random() * 0.002), min(o, price) * (1 - rnd.random() * 0.002)
        out.append(Candle(i * 900_000, o, hi, lo, price, 1 + 4 * rnd.random() ** 3))
    return out


def test_indicators():
    assert ema([1, 2, 3, 4], 3) == [None, None, 2.0, 3.0]
    assert rsi([1, 2, 3, 4], 3)[-1] == 100
    assert rsi([5, 5, 5, 5], 3)[-1] == 50
    flat = [Candle(i, 10, 11, 9, 10, 0) for i in range(5)]
    assert atr(flat, 3)[-1] == 2


@pytest.mark.parametrize("name", STRATEGIES)
def test_strategies_do_not_look_ahead(name):
    params = {k: v["default"] for k, v in STRATEGIES[name]["params"].items()}
    data = walk(700)
    full = signals(name, data, params)
    assert len(full) == len(data) and set(full) <= {-1, 0, 1}
    assert any(full), "dữ liệu mẫu phải tạo ra tín hiệu"
    for n in range(250, 700, 7):
        assert signals(name, data[:n], params) == full[:n]


def test_position_size_matches_risk():
    cfg = {**defaults(), "fee_pct": 0.0, "slippage_pct": 0.0, "max_margin_pct": 100.0, "leverage": 10}
    plan = plan_entry(1, 50_000, 500, 10_000, 10_000, RULES, cfg)
    assert plan.sl == D("49000.0") and plan.tp == D("51500.0")
    assert plan.qty == D("0.100")  # lỗ 1000 mỗi BTC, rủi ro 100 USDT
    short = plan_entry(-1, 50_000, 500, 10_000, 10_000, RULES, cfg)
    assert short.sl == D("51000.0") and short.tp == D("48500.0")


def test_position_size_respects_margin_cap():
    cfg = {**defaults(), "leverage": 2, "max_margin_pct": 10.0, "risk_pct": 5.0}
    plan = plan_entry(1, 50_000, 100, 10_000, 10_000, RULES, cfg)
    assert float(plan.qty) * 50_000 / 2 <= 1000


def test_skips_unsafe_or_tiny_orders():
    with pytest.raises(Skip, match="thanh lý"):
        plan_entry(1, 50_000, 1500, 10_000, 10_000, RULES, {**defaults(), "leverage": 20})
    with pytest.raises(Skip, match="quá nhỏ"):
        plan_entry(1, 50_000, 500, 50, 50, RULES, defaults())


def test_filters_against_trend_and_small_moves():
    data = walk(1500)
    base = signals("supertrend", data, {"period": 10, "mult": 3.0, "trend": 0})
    kept = signals("supertrend", data, {"period": 10, "mult": 3.0, "trend": 200})
    line = ema([c.close for c in data], 200)
    for i, (a, b) in enumerate(zip(base, kept)):
        agrees = line[i] is not None and a * (data[i].close - (line[i] or 0)) > 0
        assert b == (a if agrees else 0)
    assert 0 < sum(map(abs, kept)) < sum(map(abs, base))
    cfg = {**defaults(), "min_atr_pct": 0.6}
    with pytest.raises(Skip, match="quá nhỏ so với phí"):
        plan_entry(1, 50_000, 290, 10_000, 10_000, RULES, cfg)
    assert plan_entry(1, 50_000, 310, 10_000, 10_000, RULES, cfg).qty > 0


def test_no_exponent_in_numbers():
    r = RULES._replace(step=D("1E-7"), tick=D("1E-7"))
    assert "E" not in plain(r.round_qty(0.0000003)) and "E" not in plain(r.round_price(0.0000012))


def test_hit_exit():
    bar = Candle(0, 100, 110, 90, 105, 0)
    assert hit_exit(1, 95, 108, bar) == (95, "Cắt lỗ")      # chạm cả hai: tính SL
    assert hit_exit(1, 80, 108, bar) == (108, "Chốt lời")
    assert hit_exit(1, 101, None, bar) == (100, "Cắt lỗ")   # nhảy giá: khớp ở giá mở
    assert hit_exit(-1, 120, 95, bar) == (95, "Chốt lời")
    assert hit_exit(-1, 108, 95, bar) == (108, "Cắt lỗ")
    assert hit_exit(1, 80, 120, bar) is None


@pytest.mark.parametrize("name", STRATEGIES)
def test_backtest_accounting(name):
    cfg = validate({"strategy": name, "params": {}, "paper_balance": 10_000})
    r = backtest.run(walk(3000), RULES, cfg)
    assert r["trades"] > 0
    assert r["end"] == pytest.approx(r["start"] + sum(t["pnl"] for t in r["list"]))
    assert r["curve"][-1][1] == pytest.approx(r["end"])
    # Lệnh cắt lỗ không được lỗ quá mức rủi ro đã đặt (cho phép sai số do nhảy giá mở nến).
    worst = min(t["pnl"] for t in r["list"])
    assert worst > -0.02 * 10_000 * max(1, r["end"] / 10_000)


def test_config_validation():
    ok = validate({"symbols": ["btcusdt", "BTCUSDT"], "leverage": 5})
    assert ok["symbols"] == ["BTCUSDT"] and ok["leverage"] == 5
    for bad in ({"leverage": 50}, {"leverage": 2.5}, {"risk_pct": float("nan")}, {"risk_pct": None}, {"mode": "x"},
                {"symbols": []}, {"symbols": ["../x"]}, {"params": {"fast": 50, "slow": 20}}, {"hack": 1},
                {"auto_tier": "x"}, {"auto_tier": []}, {"auto_symbols": 1}, {"auto_count": 51},
                {"allow_short": "no"}):
        with pytest.raises(ConfigError):
            validate(bad)


def row(symbol, rng, **kw):
    return {"symbol": symbol, "range": rng, "tier": tier(rng), "volume_m": 100, "spread": 0.02, "funding": 0.01, "speed": None, "move15": None, **kw}


def test_scanner_tiers_and_filters():
    assert [tier(x) for x in (9.9, 10, 19.9, 20)] == [None, "strong", "strong", "extreme"]
    cfg = {**defaults(), "auto_count": 2}
    rows = [row("THIN", 60, volume_m=1), row("WIDE", 50, spread=0.5), row("FUND", 45, funding=-1.2),
            row("A", 40), row("B", 30), row("C", 25), row("D", 22), row("E", 12), row("CALM", 5)]
    assert [rejection(r, cfg) for r in rows[:4]] == ["Khối lượng thấp", "Spread rộng", "Funding cao", None]
    assert pick(rows, cfg, []) == ["A", "B"]
    assert pick(rows, cfg, ["C", "B"]) == ["B", "C"]     # vẫn thuộc nhóm đầu: giữ nguyên
    assert pick(rows, cfg, ["E"]) == ["A", "B"]          # rơi khỏi nhóm đầu: thay
    assert pick(rows, {**cfg, "auto_tier": "strong"}, []) == ["E"]
    assert pick(rows, {**cfg, "auto_count": 10}, []) == ["A", "B", "C", "D", "E"]
    assert pick(rows, {**cfg, "auto_count": 10, "auto_tier": "any"}, []) == ["A", "B", "C", "D", "E", "CALM"]


def test_accepts_non_latin_symbols():
    assert validate({"symbols": ["币安人生USDT"]})["symbols"] == ["币安人生USDT"]


def test_rank_by_current_speed():
    cfg = {**defaults(), "auto_count": 2, "auto_rank": "now"}
    rows = [row("SLEEPY", 60, speed=0.1), row("A", 40, speed=0.5), row("B", 15, speed=0.9), row("NODATA", 30)]
    assert pick(rows, cfg, []) == ["B", "A"]


def test_trailing_stop():
    p = {"side": 1, "entry": 100, "best": 100, "sl": 90, "tp": None, "trail": 5.0, "arm": None}
    hit, p["best"] = advance(p, Candle(0, 100, 110, 100, 109, 0))
    assert hit is None and p["best"] == 110
    assert advance(p, Candle(1, 109, 109, 104, 108, 0))[0] == (104.5, "Dừng theo giá")
    # Đỉnh mới rồi đóng cửa dưới mức dừng mới trong cùng một nến.
    assert advance(p, Candle(1, 109, 120, 108, 110, 0))[0] == (114.0, "Dừng theo giá")
    # Chưa có lãi: cắt lỗ cứng gần hơn vẫn được ưu tiên.
    assert advance({**p, "best": 100, "sl": 97}, Candle(1, 100, 100, 96, 99, 0))[0] == (97, "Cắt lỗ")
    s = {"side": -1, "entry": 100, "best": 100, "sl": 110, "tp": None, "trail": 5.0, "arm": None}
    hit, s["best"] = advance(s, Candle(0, 100, 100, 80, 82, 0))
    assert hit is None and advance(s, Candle(1, 82, 85, 82, 84, 0))[0] == (84.0, "Dừng theo giá")


def test_backtest_time_limit_and_trailing():
    cfg = validate({"strategy": "supertrend", "params": {}, "paper_balance": 10_000, "max_hold_bars": 5,
                    "sl_atr": 10, "tp_atr": 0})
    trades = backtest.run(walk(3000), RULES, cfg)["list"]
    assert any(t["reason"] == "Hết thời gian giữ" for t in trades)
    assert max(t["closed_at"] - t["opened_at"] for t in trades) <= 5 * 900_000
    trades = backtest.run(walk(3000), RULES, {**cfg, "max_hold_bars": 0, "trail_atr": 1.5})["list"]
    assert any(t["reason"] == "Dừng theo giá" for t in trades)


def test_presets_are_valid():
    for p in PRESETS.values():
        assert {k: v for k, v in validate(p["config"]).items() if k in p["config"]} == p["config"]


def test_small_account_can_trade_volatile_coins():
    cfg = validate(PRESETS["small"]["config"])
    alt = SymbolRules("X", "USDT", D("0.0001"), D("1"), D("1"), D("1000000"), D("5"))
    plan = plan_entry(1, 0.1, 0.0039, 10, 10, alt, cfg)      # cắt lỗ cách 7,8%
    assert 5 <= float(plan.qty) * 0.1 <= 7
    with pytest.raises(Skip, match="quá nhỏ"):
        plan_entry(1, 50_000, 500, 10, 10, RULES, cfg)       # BTC cần tối thiểu 50 USDT


def test_profit_lock_only_starts_after_target():
    p = {"side": 1, "entry": 100, "best": 100, "sl": 98, "tp": None, "trail": 1.0, "arm": 103}
    hit, p["best"] = advance(p, Candle(0, 100, 102.9, 100, 102.5, 0))
    assert hit is None
    hit, p["best"] = advance(p, Candle(1, 102.5, 102.6, 100.5, 101, 0))
    assert hit is None                                       # chưa tới mức khóa lãi: chỉ có cắt lỗ
    assert advance(p, Candle(2, 101, 101, 97, 98, 0))[0] == (98, "Cắt lỗ")
    hit, p["best"] = advance(p, Candle(2, 101, 106, 101, 105.9, 0))
    assert hit is None and p["best"] == 106                  # vượt mức cũ mà không bị chốt sớm
    price, why = advance(p, Candle(3, 105.9, 106, 103, 104, 0))[0]
    assert why == "Khóa lãi" and price == pytest.approx(104.94)
    # Vừa chạm mức kích hoạt rồi rơi mạnh trong cùng nến: vẫn thoát với lãi.
    p["best"] = 102
    price, why = advance(p, Candle(3, 102, 103, 98.5, 99, 0))[0]
    assert why == "Khóa lãi" and price == pytest.approx(101.97)
    assert advance(p, Candle(3, 102, 103, 95, 96, 0))[0] == (98, "Cắt lỗ")     # chạm cả hai: tính trường hợp xấu
    s = {"side": -1, "entry": 100, "best": 100, "sl": 102, "tp": None, "trail": 1.0, "arm": 97}
    hit, s["best"] = advance(s, Candle(0, 100, 100, 95, 95.1, 0))
    assert hit is None and advance(s, Candle(1, 95.1, 97, 95, 96.5, 0))[0][0] == pytest.approx(95.95)
