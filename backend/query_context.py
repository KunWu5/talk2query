"""从本次 SQL 与检索资料中提取结果口径来源，供结果页展示。"""
from __future__ import annotations

from typing import Dict, List

try:
    from sqlglot import exp, parse_one
except Exception:  # pragma: no cover
    exp = None
    parse_one = None


def _tables(sql: str) -> List[str]:
    if parse_one is None:
        return []
    try:
        tree = parse_one(sql, read="duckdb")
        return sorted({t.name for t in tree.find_all(exp.Table) if t.name})
    except Exception:
        return []


def _filter(sql: str) -> str:
    if parse_one is None:
        return ""
    try:
        tree = parse_one(sql, read="duckdb")
        where = tree.find(exp.Where)
        return where.sql(dialect="duckdb") if where else ""
    except Exception:
        return ""


def build_source_info(sql: str, docs: List[Dict[str, str]]) -> Dict:
    """只读取本次 SQL 与已有 RAG 文档，不新增一套审计记录。"""
    rules = [
        {"title": d["title"], "text": d["text"][:220]}
        for d in docs if d.get("type") == "口径规则"
    ][:2]
    metrics = [
        {"title": d["title"], "text": d["text"][:220]}
        for d in docs if d.get("type") == "指标口径"
    ][:2]
    return {
        "tables": _tables(sql),
        "filter": _filter(sql),
        "rules": rules,
        "metrics": metrics,
    }
