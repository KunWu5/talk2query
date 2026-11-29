"""schema.yaml 启动校验：尽早暴露配置错误。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

import duckdb

from .schema_loader import ROOT, get_schema

ALLOWED_TYPES = {"text", "string", "number", "float", "integer", "int", "date", "timestamp"}
TABLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
RELATION_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\.([^\s=]+)\s*=\s*([A-Za-z_][A-Za-z0-9_]*)\.([^\s]+)\s*$"
)


class SchemaValidationError(ValueError):
    pass


def _validate_structure(cfg: Dict, path: Path) -> List[str]:
    errors: List[str] = []
    db_cfg = cfg.get("database") or {}
    if not db_cfg.get("path"):
        errors.append("database.path 不能为空")

    tables = cfg.get("tables") or []
    if not tables:
        errors.append("tables 不能为空")
        return errors

    seen = set()
    table_cols: Dict[str, set] = {}
    for idx, table in enumerate(tables):
        name = (table.get("name") or "").strip()
        prefix = f"tables[{idx}]"
        if not name:
            errors.append(f"{prefix}.name 不能为空")
            continue
        if not TABLE_NAME_RE.match(name):
            errors.append(f"{prefix}.name「{name}」不合法：只允许字母、数字、下划线，且不能以数字开头")
        if name in seen:
            errors.append(f"表名重复：{name}")
        seen.add(name)

        cols = table.get("columns") or []
        if not cols:
            errors.append(f"{prefix}({name}).columns 不能为空")
            continue
        col_seen = set()
        for cidx, col in enumerate(cols):
            cname = (col.get("name") or "").strip()
            cprefix = f"{prefix}.columns[{cidx}]"
            if not cname:
                errors.append(f"{cprefix}.name 不能为空")
                continue
            if cname in col_seen:
                errors.append(f"{name} 字段重复：{cname}")
            col_seen.add(cname)
            ctype = (col.get("type") or "text").lower()
            if ctype not in ALLOWED_TYPES:
                errors.append(f"{name}.{cname} 类型「{ctype}」不支持，可选：{sorted(ALLOWED_TYPES)}")
        table_cols[name] = col_seen

    for ridx, rel in enumerate(cfg.get("relationships") or []):
        m = RELATION_RE.match(str(rel))
        if not m:
            errors.append(f"relationships[{ridx}]「{rel}」格式应为 table_a.col = table_b.col")
            continue
        ta, ca, tb, cb = m.groups()
        if ta not in table_cols:
            errors.append(f"relationships[{ridx}] 引用了不存在的表：{ta}")
        elif ca.strip('"') not in table_cols[ta]:
            errors.append(f"relationships[{ridx}] 引用了不存在的字段：{ta}.{ca}")
        if tb not in table_cols:
            errors.append(f"relationships[{ridx}] 引用了不存在的表：{tb}")
        elif cb.strip('"') not in table_cols[tb]:
            errors.append(f"relationships[{ridx}] 引用了不存在的字段：{tb}.{cb}")

    for midx, metric in enumerate(cfg.get("metrics") or []):
        if not (metric.get("name") or "").strip():
            errors.append(f"metrics[{midx}].name 不能为空")
        if not (metric.get("sql") or "").strip():
            errors.append(f"metrics[{midx}]「{metric.get('name', '')}」缺少 sql")

    allowed = set(table_cols)
    for tidx, tpl in enumerate(cfg.get("templates") or []):
        pattern = tpl.get("pattern")
        sql = tpl.get("sql")
        if not pattern:
            errors.append(f"templates[{tidx}].pattern 不能为空")
            continue
        try:
            re.compile(pattern)
        except re.error as exc:
            errors.append(f"templates[{tidx}] 正则非法「{pattern}」：{exc}")
        if not sql:
            errors.append(f"templates[{tidx}] 缺少 sql")
            continue
        try:
            _validate_template_sql(sql, allowed)
        except Exception as exc:
            errors.append(f"templates[{tidx}] SQL 校验失败：{exc}")

    return errors


def _validate_template_sql(sql: str, allowed: set) -> None:
    try:
        import sqlglot
        from sqlglot import exp
    except ImportError:  # 没装 sqlglot 时退化为只检查非空
        if not sql.strip():
            raise ValueError("SQL 不能为空")
        return
    try:
        statements = sqlglot.parse(sql, read="duckdb")
    except Exception as exc:
        raise ValueError(f"SQL 语法错误：{exc}") from exc
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise ValueError("只允许单条 SQL 语句")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise ValueError("只允许 SELECT / WITH 查询")
    for node in tree.walk():
        if isinstance(node, exp.Table) and node.name.lower() not in allowed:
            raise ValueError(f"不允许访问表：{node.name}")


def _validate_db(cfg: Dict) -> List[str]:
    errors: List[str] = []
    rel = (cfg.get("database") or {}).get("path")
    if not rel:
        return errors
    db_file = ROOT / rel
    if not db_file.exists():
        return [f"数据库不存在：{db_file}，请先运行 python backend/make_demo_data.py 或 build_db.py"]
    try:
        con = duckdb.connect(str(db_file), read_only=True)
    except Exception as exc:
        return [f"无法打开 DuckDB 数据库：{db_file}，{exc}"]
    try:
        for table in cfg.get("tables") or []:
            name = table.get("name")
            try:
                actual = {r[0] for r in con.execute(f'DESCRIBE "{name}"').fetchall()}
            except Exception:
                errors.append(f"数据库缺少表：{name}")
                continue
            expected = {c["name"] for c in table.get("columns") or []}
            missing = expected - actual
            if missing:
                errors.append(f"数据库表 {name} 缺少字段：{sorted(missing)}")
    except Exception as exc:
        errors.append(f"读取数据库表结构失败：{exc}")
    finally:
        con.close()
    return errors


def validate_schema(path: str | None = None, check_db: bool = True) -> None:
    cfg = get_schema(path)
    p = Path(path) if path else Path("schema.yaml")
    errors = _validate_structure(cfg, p)
    if not errors and check_db:
        errors = _validate_db(cfg)
    if errors:
        detail = "\n".join(f"  - {e}" for e in errors)
        raise SchemaValidationError(f"schema 配置校验失败：\n{detail}")
