"""DuckDB 只读查询执行器：超时中断、行数限制、结果序列化。"""
from __future__ import annotations

import threading
import time
from typing import Dict, List

import duckdb

from .schema_loader import db_path as schema_db_path
from .sql_guard import enforce_limit


def execute(sql: str, db_path=None, max_rows: int = 1000,
            timeout_ms: int = 3000) -> List[Dict]:
    """执行只读查询，返回 dict 列表。"""
    db_path = db_path or schema_db_path()
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在：{db_path}")

    limited = enforce_limit(sql, max_rows)
    con = duckdb.connect(str(db_path), read_only=True)
    con.execute("SET enable_external_access = false")
    timer = threading.Timer(timeout_ms / 1000.0, con.interrupt)
    timer.daemon = True
    timer.start()
    started = time.monotonic()
    try:
        cur = con.execute(limited)
        columns = [d[0] for d in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchmany(max_rows)]
    except duckdb.InterruptException as exc:
        elapsed = round((time.monotonic() - started) * 1000)
        raise TimeoutError(f"查询超过 {timeout_ms}ms（实际 {elapsed}ms），已中断") from exc
    finally:
        timer.cancel()
        con.close()
