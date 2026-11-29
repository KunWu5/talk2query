"""加载 schema.yaml，并生成提示词、知识库与表白名单。"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.yaml"


@lru_cache(maxsize=8)
def get_schema(path: str | None = None) -> Dict:
    p = Path(path or os.getenv("SCHEMA_PATH") or SCHEMA_PATH)
    with p.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def table_names() -> List[str]:
    return [t["name"] for t in get_schema().get("tables", [])]


def allowed_tables() -> set[str]:
    return set(table_names())


def db_path() -> Path:
    rel = get_schema().get("database", {}).get("path", "data/riyhua.duckdb")
    return ROOT / rel


def build_schema_prompt() -> str:
    lines = ["可用表与字段："]
    for t in get_schema().get("tables", []):
        cols = ", ".join(f"{c['name']}({c.get('type', 'text')})" for c in t.get("columns", []))
        lines.append(f"{t['name']}({cols})")
        if t.get("description"):
            lines.append(f"  -- {t['description']}")
    rels = get_schema().get("relationships", [])
    if rels:
        lines.append("表关系：")
        lines.extend(f"  {r}" for r in rels)
    return "\n".join(lines)


def build_knowledge() -> List[Dict[str, str]]:
    docs: List[Dict[str, str]] = []
    for t in get_schema().get("tables", []):
        cols = "、".join(c["name"] for c in t.get("columns", []))
        docs.append({
            "type": "表结构",
            "title": f"{t['name']} {t.get('label', '')}".strip(),
            "text": f"表 {t['name']} 是{t.get('description', t.get('label', '数据表'))} 字段：{cols}。",
        })
    for m in get_schema().get("metrics", []):
        docs.append({
            "type": "指标口径",
            "title": m["name"],
            "text": f"{m.get('description', '')} SQL 参考：{m.get('sql', '')}",
        })
    for r in get_schema().get("rules", []):
        docs.append({"type": "口径规则", "title": r["title"], "text": r["text"]})
    rels = get_schema().get("relationships", [])
    if rels:
        docs.append({
            "type": "表关系",
            "title": "表之间的关联方式",
            "text": "；".join(rels),
        })
    return docs


def build_sql_system_prompt() -> str:
    tables = "、".join(table_names())
    rules = "\n".join(f"- {r['title']}：{r['text']}" for r in get_schema().get("rules", []))
    return (
        f"你是 Text-to-SQL 助手。只输出一条合法的 SELECT 语句，不要解释、不要 markdown 代码块、不要分号结尾。"
        f"只能查询这些表：{tables}。字段名用双引号包裹。"
        f"必须遵守以下业务规则：\n{rules}\n只输出 SQL。"
    )


def templates() -> List[Dict[str, str]]:
    return get_schema().get("templates", [])
