"""基于 AST 的只读 SQL 校验器。

优先使用 sqlglot 做语法树级白名单检查；若环境未安装 sqlglot，
退化为正则校验，仍拦截常见写操作和外部文件访问。
"""
from __future__ import annotations

import re
from typing import List

from .schema_loader import allowed_tables as schema_allowed_tables

try:
    import sqlglot
    from sqlglot import exp
except ImportError:  # pragma: no cover - 仅在未安装依赖时走降级路径
    sqlglot = None
    exp = None

BLOCKED_KEYWORDS = [
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "TRUNCATE",
    "COPY", "ATTACH", "INSTALL", "LOAD", "REPLACE INTO", "MERGE",
]
BLOCKED_FUNCS = {
    "read_csv", "read_excel", "read_parquet", "read_json", "sqlite_scan",
    "http_get", "http_post", "shell",
}


def strip_fences(raw: str) -> str:
    s = (raw or "").strip()
    s = re.sub(r"^```(?:sql)?\s*", "", s, flags=re.I)
    s = re.sub(r"```\s*$", "", s).strip()
    m = re.search(r"(SELECT|WITH)\b[\s\S]*", s, flags=re.I)
    return m.group(0).strip() if m else s


def _regex_validate(s: str) -> str:
    cte_names = {
        m.group(1).lower()
        for m in re.finditer(r"(?:\bWITH|,)\s*([a-zA-Z_][\w]*)\s+AS\s*\(", s, re.I)
    }
    allowed = set(schema_allowed_tables()) | cte_names
    if not re.match(r"^(SELECT|WITH)\b", s, re.I):
        raise ValueError("只允许 SELECT / WITH 查询")
    if re.search(r";\s*\S", s):
        raise ValueError("不允许多条 SQL 语句")
    for kw in BLOCKED_KEYWORDS:
        if re.search(rf"\b{kw}\b", s, re.I):
            raise ValueError(f"检测到写操作或危险语句：{kw}")
    for func in BLOCKED_FUNCS:
        if re.search(rf"\b{func}\s*\(", s, re.I):
            raise ValueError(f"不允许调用函数：{func}")
    if not any(t in s.lower() for t in schema_allowed_tables()):
        raise ValueError("查询必须引用白名单表")
    for m in re.finditer(r"\b(?:from|join)\s+([a-zA-Z_][\w]*)", s, re.I):
        if m.group(1).lower() not in allowed:
            raise ValueError(f"不允许访问表：{m.group(1)}")
    return s


def validate_sql(raw: str) -> str:
    s = strip_fences(raw)
    allowed = schema_allowed_tables()
    if sqlglot is None:
        return _regex_validate(s)
    try:
        statements: List = sqlglot.parse(s, read="duckdb")
    except Exception as exc:
        raise ValueError(f"SQL 语法错误：{exc}") from exc
    if len(statements) != 1 or statements[0] is None:
        raise ValueError("只允许单条 SQL 语句")
    tree = statements[0]
    cte_names = {
        cte.alias_or_name.lower()
        for cte in tree.find_all(exp.CTE)
        if cte.alias_or_name
    }
    allowed = set(allowed) | cte_names

    forbidden = (
        exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop,
        exp.Alter, exp.TruncateTable, exp.Command, exp.Merge,
    )
    for node in tree.walk():
        if isinstance(node, forbidden):
            raise ValueError(f"检测到写操作或危险语句：{type(node).__name__}")
        if isinstance(node, exp.Table):
            name = node.name.lower()
            if name not in allowed:
                raise ValueError(f"不允许访问表：{name}")
        if isinstance(node, exp.Func):
            fname = node.name.lower()
            if fname in BLOCKED_FUNCS or fname.startswith("read_"):
                raise ValueError(f"不允许调用函数：{fname}")
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise ValueError("只允许 SELECT / WITH 查询")

    # 统一输出，去掉多余空白，便于审计
    return tree.sql(dialect="duckdb").strip()


def enforce_limit(sql: str, max_rows: int = 1000) -> str:
    """始终在外层加 LIMIT，已有 LIMIT 也不能突破 max_rows。"""
    base = sql.strip().rstrip(";")
    return f"SELECT * FROM ({base}) AS _limited LIMIT {max_rows}"
