"""Nhập API key vào .env và kiểm tra kết nối. Chỉ đọc thông tin, không đặt lệnh, không in key ra màn hình."""
from __future__ import annotations

import asyncio
import os
import sys
import time
from getpass import getpass
from pathlib import Path

from .binance import PROD_URL, TESTNET_URL, BinanceClient, BinanceError, UnknownResult
from .config import ENV_FILE, credentials, load_env

NAMES = {"live": ("BINANCE_API_KEY", "BINANCE_API_SECRET"),
         "testnet": ("BINANCE_TESTNET_API_KEY", "BINANCE_TESTNET_API_SECRET")}
WITHDRAW = "Quyền rút tiền đang tắt"
HINTS = {
    -2015: "Key sai, IP của máy này chưa được cho phép, hoặc chưa bật quyền Futures trên Binance.",
    -2014: "API Key không đúng định dạng. Có thể dán thiếu ký tự.",
    -1022: "Khóa bí mật không khớp với API Key. Hãy dán lại khóa bí mật.",
}


def save(path: Path, values: dict[str, str]) -> None:
    """Thay giá trị trong .env, giữ nguyên các dòng khác. Chỉ chủ máy đọc được file."""
    lines = path.read_text().splitlines() if path.exists() else []
    left = dict(values)
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].strip()
        if name in left and not line.lstrip().startswith("#"):
            lines[i] = f"{name}={left.pop(name)}"
    lines += [f"{k}={v}" for k, v in left.items()]
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text("\n".join(lines) + "\n")


async def check(client: BinanceClient, spot: BinanceClient | None) -> list[tuple[bool, str]]:
    """Danh sách (đạt, mô tả). Chỉ gọi các API đọc thông tin."""
    async def read(path: str):
        return await client.request("GET", path, signed=True)

    acc = await read("/fapi/v3/account")
    usdt = float(acc["totalMarginBalance"])
    out = [(True, "Kết nối được tài khoản Futures"),
           (usdt >= 5, f"Số dư Futures: {usdt:.2f} USDT" + ("" if usdt >= 5 else " (cần ít nhất 5 USDT để đặt lệnh)")),
           (not (await read("/fapi/v1/positionSide/dual"))["dualSidePosition"], "One-way Mode"),
           (not (await read("/fapi/v1/multiAssetsMargin"))["multiAssetsMargin"], "Single-Asset Mode")]
    if spot:  # chỉ tài khoản thật có API này
        spot.offset_ms, spot._synced_at = client.offset_ms, time.time()
        p = await spot.request("GET", "/sapi/v1/account/apiRestrictions", signed=True)
        out += [(bool(p.get("enableFutures")), "Quyền Futures đã bật"),
                (not p.get("enableWithdrawals"), WITHDRAW),
                (bool(p.get("ipRestrict")), "Có giới hạn theo IP")]
    return out


def problem(entered: tuple[str, str] | list[str]) -> str | None:
    if not all(entered):
        return "Chưa nhập đủ hai khóa."
    if any(not k.isalnum() or not k.isascii() or len(k) > 200 for k in entered):
        return "Khóa chứa ký tự lạ hoặc dấu cách. Hãy dán lại."
    return None


async def verify(mode: str, key: str, secret: str) -> list[tuple[bool, str]]:
    client = BinanceClient(PROD_URL if mode == "live" else TESTNET_URL, key, secret)
    spot = BinanceClient("https://api.binance.com", key, secret) if mode == "live" else None
    try:
        return await check(client, spot)
    finally:
        await client.close()
        if spot:
            await spot.close()


async def main(mode: str) -> int:
    path = ENV_FILE
    load_env(path)
    print(f"Nhập key cho {'TÀI KHOẢN THẬT' if mode == 'live' else 'TESTNET'}. Ký tự sẽ không hiện khi dán; dán xong bấm Enter.")
    old = credentials(mode)
    keep = " (Enter để giữ key đã lưu)" if all(old) else ""
    entered = [getpass(f"{label}{keep}: ").strip() or previous
               for label, previous in zip(("API Key", "Khóa bí mật (Secret)"), old)]
    if wrong := problem(entered):
        print(wrong, "Chưa lưu gì.")
        return 1
    if tuple(entered) != old:
        save(path, dict(zip(NAMES[mode], entered)))
        print("Đã lưu vào .env. Đang kiểm tra với Binance…")
    try:
        results = await verify(mode, *entered)
    except BinanceError as e:
        print(f"✗ Binance từ chối ({e.code}). {HINTS.get(e.code, e.msg)}")
        print("  Sửa trên Binance rồi chạy lại lệnh này; bấm Enter hai lần để dùng key đã lưu.")
        return 1
    except UnknownResult as e:
        print(f"✗ {e}. Kiểm tra mạng rồi chạy lại.")
        return 1
    for ok, text in results:
        print(("✓ " if ok else "✗ ") + text)
    good = all(ok for ok, _ in results)
    print("\nMọi thứ đã sẵn sàng. Khởi động lại bot để dùng key mới." if good else "\nSửa các dòng có dấu ✗ trên Binance rồi chạy lại.")
    return 0 if good else 1


if __name__ == "__main__":
    choice = sys.argv[1] if len(sys.argv) > 1 else "live"
    if choice not in NAMES:
        sys.exit("Cách dùng: ./set-key.sh [live|testnet]")
    os.umask(0o077)
    try:
        sys.exit(asyncio.run(main(choice)))
    except KeyboardInterrupt:
        sys.exit("\nĐã hủy, chưa lưu gì.")
