#!/usr/bin/env python3
"""按 backend/schema.yaml 从 Excel 生成 DuckDB 数据库。

用法（项目根目录执行）：
    python backend/build_db.py
    python backend/build_db.py --schema backend/schema.yaml --mask-pii

换一张表时：
1. 修改 schema.yaml 的 tables[].source / columns
2. 把新 Excel 放到对应路径
3. 运行本脚本
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from datetime import date, datetime, time
from pathlib import Path

import duckdb
import yaml
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.schema_validate import SchemaValidationError, validate_schema  # noqa: E402
from backend.cleaning import clean_value, normalize_options, sql_expr  # noqa: E402

TYPE_MAP = {
    "text": "TEXT",
    "string": "TEXT",
    "number": "DOUBLE",
    "float": "DOUBLE",
    "integer": "BIGINT",
    "int": "BIGINT",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}


def normalize(v, typ: str, cleaning=None):
    if cleaning:
        return clean_value(v, typ, cleaning)
    if typ == "timestamp":
        if isinstance(v, datetime):
            return v
        if isinstance(v, date):
            return datetime.combine(v, time.min)
        if v in (None, ""):
            return None
        try:
            return datetime.fromisoformat(str(v).strip())
        except ValueError:
            return None
    if typ in ("date",):
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, date):
            return v
        return None if v in (None, "") else str(v).strip()
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    if typ in ("number", "float"):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    if typ in ("integer", "int"):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None
    return "" if v is None else str(v)


def mask(v) -> str:
    raw = "" if v is None else str(v)
    return "PII_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def load_schema(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _sql_path(path: Path) -> str:
    return path.as_posix().replace("'", "''")


def _build_csv_table(con, name: str, file_path: Path, cols: list, cleaning=None) -> None:
    """CSV 走 DuckDB 原生读取，百万行也不会逐行 executemany。"""
    opts = cleaning or {}
    exprs = []
    for c in cols:
        col = _ident(c["name"])
        exprs.append(f"{sql_expr(c['name'], c.get('type', 'text'), opts)} AS {col}")
    delim = ", DELIM='\\t'" if file_path.suffix.lower() == ".tsv" else ""
    select_sql = ", ".join(exprs)
    distinct = "DISTINCT " if opts.get("dedupe") else ""
    con.execute(
        f'CREATE TABLE {_ident(name)} AS '
        f"SELECT {distinct}{select_sql} FROM read_csv_auto("
        f"'{_sql_path(file_path)}', HEADER=TRUE, ALL_VARCHAR=TRUE{delim})"
    )


def _open_source(file_path: Path, sheet: str | None):
    """返回 (需要关闭的对象, 表头, 行迭代器)。"""
    suffix = file_path.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        text = file_path.read_text(encoding="utf-8-sig", errors="replace")
        sample = text[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if suffix == ".tsv" else csv.excel
        reader = csv.reader(io.StringIO(text), dialect)
        header = [str(v).strip() if v is not None else "" for v in next(reader, [])]
        return None, header, reader
    wb = load_workbook(file_path, data_only=True, read_only=True)
    ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = [str(v).strip() if v is not None else "" for v in next(rows, [])]
    return wb, header, rows


def build(schema: dict, out_path: Path, mask_pii: bool = False, cleaning=None):
    cleaning = normalize_options(cleaning) if cleaning else {}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for p in (out_path, Path(str(out_path) + ".wal")):
        if p.exists():
            p.unlink()

    con = duckdb.connect(str(out_path))
    counts = {}
    try:
        for table in schema.get("tables", []):
            name = table["name"]
            cols = table["columns"]
            col_defs = ", ".join(f'"{c["name"]}" {TYPE_MAP.get(c.get("type", "text"), "TEXT")}' for c in cols)

            src = table.get("source", {})
            file_path = ROOT / src.get("file", "")
            if not file_path.exists():
                raise FileNotFoundError(f"数据文件不存在：{file_path}")

            # CSV/TSV 走 DuckDB 原生批量读取；Excel 仍走 openpyxl。
            if file_path.suffix.lower() in (".csv", ".tsv", ".txt") and not (
                mask_pii and any(c.get("pii") for c in cols)
            ):
                _build_csv_table(con, name, file_path, cols, cleaning)
                count = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                counts[name] = int(count)
                print(f"{name}: {count} rows")
                continue

            con.execute(f'CREATE TABLE "{name}" ({col_defs})')
            handle, header, rows = _open_source(file_path, src.get("sheet"))
            try:
                idx = {c["name"]: header.index(c["name"]) for c in cols if c["name"] in header}
                missing = [c["name"] for c in cols if c["name"] not in idx]
                if missing:
                    raise ValueError(f"{file_path.name} 缺少列：{missing}")

                placeholders = ",".join("?" for _ in cols)
                insert_sql = f'INSERT INTO "{name}" VALUES ({placeholders})'
                batch = []
                for r in rows:
                    vals = []
                    for c in cols:
                        v = normalize(r[idx[c["name"]]] if idx[c["name"]] < len(r) else None, c.get("type", "text"), cleaning)
                        if mask_pii and c.get("pii"):
                            v = mask(v)
                        vals.append(v)
                    batch.append(vals)
                    if len(batch) >= 2000:
                        con.executemany(insert_sql, batch)
                        batch.clear()
                if batch:
                    con.executemany(insert_sql, batch)
            finally:
                if handle is not None:
                    handle.close()
            if cleaning.get("dedupe"):
                con.execute(f'CREATE OR REPLACE TABLE "{name}" AS SELECT DISTINCT * FROM "{name}"')
            count = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            counts[name] = int(count)
            print(f"{name}: {count} rows")
        # Olist 原始 CSV 使用 product_category_name_translation；
        # schema 与评测统一使用 product_category_translation，这里补兼容视图。
        names = {t.get("name") for t in schema.get("tables", [])}
        if "product_category_name_translation" in names and "product_category_translation" not in names:
            con.execute(
                'CREATE OR REPLACE VIEW "product_category_translation" AS '
                'SELECT * FROM "product_category_name_translation"'
            )
        con.commit()
    finally:
        con.close()
    print(f"database={out_path}")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path, default=Path(__file__).with_name("schema.yaml"))
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--mask-pii", action="store_true", help="对 schema 中 pii: true 的列做哈希脱敏")
    args = parser.parse_args()

    try:
        validate_schema(str(args.schema), check_db=False)
    except SchemaValidationError as exc:
        raise SystemExit(str(exc))

    schema = load_schema(args.schema)
    rel = schema.get("database", {}).get("path", "data/riyhua.duckdb")
    out = args.out or (ROOT / rel)
    build(schema, out, args.mask_pii)
