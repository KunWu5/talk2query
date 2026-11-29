"""SQLite 只读查询执行器：超时控制、行数限制、结果序列化。"""
from __future__ import annotations

import sqlite3
import time
from typing import Dict, List

from .schema_loader import db_path
from .sql_guard import enforce_limit

DEFAULT_DB = db_path()


def execute(sql: str, db_path: Path = DEFAULT_DB, max_rows: int = 1000,
            timeout_ms: int = 3000) -> List[Dict]:
    """执行只读查询，返回 dict 列表。"""
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在：{db_path}")
    limited = enforce_limit(sql, max_rows)
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    started = time.monotonic()

    def _progress() -> int:
        # SQLite 每执行若干 VM 指令回调一次；超时则中断查询
        return 1 if (time.monotonic() - started) * 1000 > timeout_ms else 0

    con.set_progress_handler(_progress, 10000)
    try:
        cur = con.execute(limited)
        rows = [dict(r) for r in cur.fetchmany(max_rows)]
        return rows
    finally:
        con.set_progress_handler(None, 0)
        con.close()
