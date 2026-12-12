"""严格评测模式的结构性 SQL 检查，不注入业务口径。"""
from __future__ import annotations

try:
    from sqlglot import exp, parse_one
except Exception:  # pragma: no cover
    exp = None
    parse_one = None


def check_strict_sql(sql: str) -> None:
    """拒绝 timestamp/date 被 CAST 成 TEXT 后用于分组。"""
    if parse_one is None:
        return
    try:
        tree = parse_one(sql, read="duckdb")
    except Exception:
        return
    for group in tree.find_all(exp.Group):
        for cast in group.find_all(exp.Cast):
            target = cast.args.get("to")
            if target is None or getattr(target, "this", None) not in (
                exp.DataType.Type.TEXT, exp.DataType.Type.VARCHAR, exp.DataType.Type.CHAR
            ):
                continue
            for col in cast.find_all(exp.Column):
                name = (col.name or "").lower()
                if "timestamp" in name or name.endswith("_date") or name == "date":
                    raise ValueError(
                        "严格评测不接受把时间字段 CAST 成 TEXT 后分组；"
                        "请使用 date_trunc 并按同一表达式 GROUP BY"
                    )
