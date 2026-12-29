"""Lưu cấu hình, vị thế và nhật ký vào SQLite."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS positions (
  id INTEGER PRIMARY KEY, mode TEXT NOT NULL, symbol TEXT NOT NULL, side INTEGER NOT NULL,
  qty REAL NOT NULL, entry REAL NOT NULL, sl REAL NOT NULL, tp REAL, leverage INTEGER NOT NULL,
  status TEXT NOT NULL,            -- opening | open | closed
  ref TEXT NOT NULL,               -- tiền tố clientOrderId của lệnh trên sàn
  sl_ref TEXT, tp_ref TEXT,
  entry_fee REAL NOT NULL DEFAULT 0,
  opened_at INTEGER NOT NULL, checked_at INTEGER NOT NULL,
  trail REAL, best REAL, tr_ref TEXT, arm REAL,
  closed_at INTEGER, exit REAL, pnl REAL, fees REAL, reason TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON positions(mode, symbol) WHERE status != 'closed';
CREATE TABLE IF NOT EXISTS logs (id INTEGER PRIMARY KEY, time INTEGER, level TEXT, msg TEXT,
  kind TEXT);                      -- chỉ có ở dòng cần báo cho người dùng, xem NOTICES
"""

# Các loại thông báo và tiêu đề của chúng.
NOTICES = {"open": "Đã mở vị thế", "win": "Đóng lệnh có lãi", "loss": "Đóng lệnh lỗ", "start": "Bot đã chạy",
           "stop": "Bot đã dừng", "alert": "Cần chú ý"}


def now_ms() -> int:
    return int(time.time() * 1000)


class Store:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        have = {r["name"] for r in self.db.execute("PRAGMA table_info(positions)")}
        for name, kind in (("trail", "REAL"), ("best", "REAL"), ("tr_ref", "TEXT"), ("arm", "REAL")):
            if name not in have:  # nâng cấp cơ sở dữ liệu của bản cũ
                self.db.execute(f"ALTER TABLE positions ADD COLUMN {name} {kind}")
        if "kind" not in {r["name"] for r in self.db.execute("PRAGMA table_info(logs)")}:
            self.db.execute("ALTER TABLE logs ADD COLUMN kind TEXT")

    def get(self, key: str, default=None):
        row = self.db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return json.loads(row["v"]) if row else default

    def set(self, key: str, value) -> None:
        self.db.execute("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                        (key, json.dumps(value)))

    def log(self, level: str, msg: str, kind: str | None = None) -> None:
        self.db.execute("INSERT INTO logs(time,level,msg,kind) VALUES(?,?,?,?)", (now_ms(), level, msg, kind))
        self.db.execute("DELETE FROM logs WHERE id <= (SELECT MAX(id) FROM logs) - 2000")

    def logs(self, limit: int = 150) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,))]

    def notices(self, after: int = 0, limit: int = 50) -> list[dict]:
        """Thông báo cho người dùng, mới nhất trước."""
        rows = self.db.execute("SELECT id, time, kind, msg FROM logs WHERE kind IS NOT NULL AND id>? ORDER BY id DESC LIMIT ?",
                               (after, limit))
        return [{**dict(r), "title": NOTICES[r["kind"]]} for r in rows]

    def add_position(self, **f) -> dict:
        f.setdefault("opened_at", now_ms())
        f.setdefault("checked_at", f["opened_at"])
        cur = self.db.execute(
            f"INSERT INTO positions({','.join(f)}) VALUES({','.join('?' * len(f))})", tuple(f.values()))
        return self.position(cur.lastrowid)

    def position(self, pid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM positions WHERE id=?", (pid,)).fetchone()
        return dict(r) if r else None

    def update_position(self, pid: int, **f) -> None:
        self.db.execute(f"UPDATE positions SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), pid))

    def delete_position(self, pid: int) -> None:
        self.db.execute("DELETE FROM positions WHERE id=?", (pid,))

    def active(self, mode: str) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM positions WHERE mode=? AND status!='closed' ORDER BY id", (mode,))]

    def closed(self, mode: str, limit: int = 200) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM positions WHERE mode=? AND status='closed' ORDER BY closed_at DESC, id DESC LIMIT ?",
            (mode, limit))]

    def stats(self, mode: str, since: int = 0) -> dict:
        r = self.db.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl, COALESCE(SUM(pnl>0),0) wins FROM positions "
            "WHERE mode=? AND status='closed' AND closed_at>=?", (mode, since)).fetchone()
        return dict(r)

    def curve(self, mode: str) -> list[list]:
        """[lúc đóng, lãi/lỗ] của mọi lệnh đã đóng, cũ trước mới sau."""
        return [list(r) for r in self.db.execute(
            "SELECT closed_at, pnl FROM positions WHERE mode=? AND status='closed' AND pnl IS NOT NULL ORDER BY closed_at, id", (mode,))]

    def last_closed_at(self, mode: str, symbol: str) -> int:
        return self.db.execute("SELECT COALESCE(MAX(closed_at),0) FROM positions WHERE mode=? AND symbol=? "
                               "AND status='closed'", (mode, symbol)).fetchone()[0]

    def reset_mode(self, mode: str) -> None:
        self.db.execute("DELETE FROM positions WHERE mode=?", (mode,))
