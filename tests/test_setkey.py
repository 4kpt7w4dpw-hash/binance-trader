import asyncio
import stat

import httpx

from app import setkey
from app.binance import BinanceClient


def test_save_keeps_other_lines_and_is_private(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# ghi chú BINANCE_API_KEY=\nBINANCE_TESTNET_API_KEY=cu\nBINANCE_API_KEY=\nKHAC=1\n")
    setkey.save(f, {"BINANCE_API_KEY": "abc", "BINANCE_API_SECRET": "xyz"})
    assert f.read_text() == ("# ghi chú BINANCE_API_KEY=\nBINANCE_TESTNET_API_KEY=cu\nBINANCE_API_KEY=abc\nKHAC=1\n"
                             "BINANCE_API_SECRET=xyz\n")
    assert stat.S_IMODE(f.stat().st_mode) == 0o600


def test_check_only_reads_and_flags_problems():
    seen = []
    answers = {"/fapi/v1/time": {"serverTime": 1}, "/fapi/v3/account": {"totalMarginBalance": "10"},
               "/fapi/v1/positionSide/dual": {"dualSidePosition": True}, "/fapi/v1/multiAssetsMargin": {"multiAssetsMargin": False},
               "/sapi/v1/account/apiRestrictions": {"enableFutures": True, "enableWithdrawals": True, "ipRestrict": True}}

    def handle(req):
        seen.append(req.method)
        return httpx.Response(200, json=answers[req.url.path])

    async def go():
        a, b = (BinanceClient("https://fake", "k", "s", transport=httpx.MockTransport(handle)) for _ in range(2))
        return await setkey.check(a, b)
    bad = [text for ok, text in asyncio.run(go()) if not ok]
    assert bad == ["One-way Mode", "Quyền rút tiền đang tắt"] and set(seen) == {"GET"}
