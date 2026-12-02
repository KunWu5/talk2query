"""服务端全量 CSV 导出：只读校验、流式输出，不受前端 1000 行限制。"""
from __future__ import annotations

import csv
import io
import re
import threading
from typing import Iterator
from urllib.parse import quote

import duckdb

from .schema_loader import db_path as schema_db_path
from .sql_guard import validate_sql

MAX_EXPORT_ROWS = 2_000_000
EXPORT_TIMEOUT_MS = 60_000


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _safe_filename(name: str) -> str:
    base = re.sub(r'[\\/:*?"<>|]+', "_", name or "query_result").strip() or "query_result"
    return base[:80] + ".csv"


def _cell(value) -> str:
    if value is None:
        return ""
    s = str(value)
    # 防止 Excel 把文本当公式执行
    if isinstance(value, str) and s[:1] in ("=", "+", "@") or (
        isinstance(value, str) and s.startswith("-") and not re.fullmatch(r"-\d+(\.\d+)?", s)
    ):
        s = "'" + s
    return s


def prepare_export(sql: str) -> tuple[str, int]:
    sql = validate_sql(sql)
    con = duckdb.connect(str(schema_db_path()), read_only=True)
    timer = threading.Timer(EXPORT_TIMEOUT_MS / 1000.0, con.interrupt)
    timer.daemon = True
    timer.start()
    try:
        con.execute("SET enable_external_access = false")
        count = con.execute(f"SELECT COUNT(*) FROM ({sql}) AS _export_count").fetchone()[0]
        count = int(count or 0)
        if count > MAX_EXPORT_ROWS:
            raise ValueError(f"导出结果 {count:,} 行，超过上限 {MAX_EXPORT_ROWS:,} 行")
        return sql, count
    except duckdb.InterruptException as exc:
        raise TimeoutError("导出超过 60 秒，已中断") from exc
    finally:
        timer.cancel()
        con.close()


def csv_stream(sql: str, count: int, filename: str) -> Iterator[bytes]:
    con = duckdb.connect(str(schema_db_path()), read_only=True)
    timer = threading.Timer(EXPORT_TIMEOUT_MS / 1000.0, con.interrupt)
    timer.daemon = True
    timer.start()
    try:
        con.execute("SET enable_external_access = false")
        cur = con.execute(f"SELECT * FROM ({sql}) AS _export")
        columns = [d[0] for d in cur.description]
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\r\n")
        writer.writerow(columns)
        yield ("\ufeff" + buf.getvalue()).encode("utf-8")
        while True:
            rows = cur.fetchmany(1000)
            if not rows:
                break
            buf.seek(0)
            buf.truncate(0)
            writer.writerows([_cell(v) for v in row] for row in rows)
            yield buf.getvalue().encode("utf-8")
    except duckdb.InterruptException as exc:
        raise TimeoutError("导出超过 60 秒，已中断") from exc
    finally:
        timer.cancel()
        con.close()


def content_disposition(filename: str) -> str:
    safe = _safe_filename(filename)
    return f"attachment; filename*=UTF-8''{quote(safe)}"
