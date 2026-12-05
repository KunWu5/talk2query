"""可确认的数据标准化规则：文本、数字、日期、空值与去重。"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List

import duckdb

DEFAULT_OPTIONS = {
    "trim_text": True,
    "empty_to_null": True,
    "normalize_numbers": True,
    "normalize_dates": True,
    "dedupe": False,
}

DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
)


def normalize_options(raw: Dict[str, Any] | None) -> Dict[str, bool]:
    out = dict(DEFAULT_OPTIONS)
    for key in out:
        if raw is not None and key in raw:
            out[key] = bool(raw[key])
    return out


def _ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _sql_path(path: Path) -> str:
    return path.as_posix().replace("'", "''")


def _text_expr(raw: str, opts: Dict[str, bool]) -> str:
    expr = f"TRIM(CAST({raw} AS VARCHAR))" if opts.get("trim_text") else f"CAST({raw} AS VARCHAR)"
    if opts.get("empty_to_null"):
        expr = f"NULLIF({expr}, '')"
    return expr


def _number_expr(raw: str, opts: Dict[str, bool], integer: bool = False) -> str:
    expr = f"TRIM(CAST({raw} AS VARCHAR))" if opts.get("trim_text") else f"CAST({raw} AS VARCHAR)"
    if opts.get("normalize_numbers"):
        for old in ("'¥'", "'￥'", "'$'", "'€'", "','", "' '"):
            expr = f"REPLACE({expr}, {old}, '')"
    cast = "BIGINT" if integer else "DOUBLE"
    return f"TRY_CAST({expr} AS {cast})"


def _date_expr(raw: str, opts: Dict[str, bool], date_only: bool = False) -> str:
    base = f"TRIM(CAST({raw} AS VARCHAR))" if opts.get("trim_text") else f"CAST({raw} AS VARCHAR)"
    if opts.get("normalize_dates"):
        parts = [f"TRY_CAST({base} AS TIMESTAMP)"]
        parts += [f"TRY_STRPTIME({base}, '{fmt}')" for fmt in DATE_FORMATS]
        expr = "COALESCE(" + ", ".join(parts) + ")"
    else:
        expr = f"TRY_CAST({base} AS TIMESTAMP)"
    return f"CAST({expr} AS DATE)" if date_only else expr


def sql_expr(col: str, typ: str, opts: Dict[str, bool]) -> str:
    raw = _ident(col)
    typ = (typ or "text").lower()
    if typ in ("integer", "int"):
        return _number_expr(raw, opts, integer=True)
    if typ in ("number", "float"):
        return _number_expr(raw, opts)
    if typ == "date":
        return _date_expr(raw, opts, date_only=True)
    if typ == "timestamp":
        return _date_expr(raw, opts)
    return _text_expr(raw, opts)


def clean_value(value: Any, typ: str, opts: Dict[str, bool]) -> Any:
    """用于 Excel 等逐行导入路径；与 SQL 表达式保持同一套规则。"""
    typ = (typ or "text").lower()
    if value is None:
        return None
    if typ in ("text", "string"):
        s = str(value).strip() if opts.get("trim_text") else str(value)
        return None if opts.get("empty_to_null") and s == "" else s
    if typ in ("integer", "int", "number", "float"):
        s = str(value).strip() if opts.get("trim_text") else str(value)
        if opts.get("normalize_numbers"):
            for ch in ("¥", "￥", "$", "€", ",", " "):
                s = s.replace(ch, "")
        try:
            return int(float(s)) if typ in ("integer", "int") else float(s)
        except (TypeError, ValueError):
            return None
    if typ in ("date", "timestamp"):
        if isinstance(value, datetime):
            return value.date() if typ == "date" else value
        if isinstance(value, date):
            return value
        s = str(value).strip()
        for fmt in DATE_FORMATS:
            try:
                dt = datetime.strptime(s, fmt)
                return dt.date() if typ == "date" else dt
            except ValueError:
                continue
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.date() if typ == "date" else dt
        except ValueError:
            return None
    return value


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    return value


def preview_csv(path: Path, columns: List[Dict], options: Dict[str, bool], limit: int = 5) -> Dict:
    opts = normalize_options(options)
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            "CREATE VIEW raw AS SELECT * FROM read_csv_auto("
            f"'{_sql_path(path)}', HEADER=TRUE, ALL_VARCHAR=TRUE)"
        )
        cols = [c for c in columns if c.get("name")]
        if not cols:
            raise ValueError("没有可预览的字段")
        exprs = ", ".join(
            f"{sql_expr(c['name'], c.get('type', 'text'), opts)} AS {_ident(c['name'])}"
            for c in cols
        )
        raw_count = int(con.execute("SELECT COUNT(*) FROM raw").fetchone()[0])
        cleaned = f"SELECT {exprs} FROM raw"
        clean_count = int(con.execute(f"SELECT COUNT(*) FROM ({cleaned}) AS clean").fetchone()[0])
        deduped_count = int(con.execute(f"SELECT COUNT(*) FROM (SELECT DISTINCT * FROM ({cleaned}) AS clean) AS d").fetchone()[0])
        before = con.execute(f"SELECT * FROM raw LIMIT {limit}").fetchall()
        after = con.execute(f"SELECT * FROM ({cleaned}) AS clean LIMIT {limit}").fetchall()
        before_cols = [d[0] for d in con.execute("SELECT * FROM raw LIMIT 0").description]
        after_cols = [d[0] for d in con.execute(f"SELECT * FROM ({cleaned}) AS clean LIMIT 0").description]
        return {
            "options": opts,
            "raw_rows": raw_count,
            "clean_rows": clean_count,
            "deduped_rows": deduped_count,
            "removed_by_dedupe": max(0, clean_count - deduped_count),
            "before_columns": before_cols,
            "after_columns": after_cols,
            "before": [[_json_value(v) for v in row] for row in before],
            "after": [[_json_value(v) for v in row] for row in after],
            "supported": True,
        }
    finally:
        con.close()
