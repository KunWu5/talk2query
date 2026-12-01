"""上传文件分析：识别表头、字段类型、样例值与候选 schema 草稿。"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
IMPORTS_DIR = ROOT / "data" / "imports"
MAX_BYTES = 30 * 1024 * 1024
SAMPLE_ROWS = 2000


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", (name or "").strip()).strip("_")
    return (s or "imported_table")[:40]


def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_csv(path: Path, limit: int = SAMPLE_ROWS) -> Tuple[List[str], List[List[Any]], int]:
    text = _decode_text(path.read_bytes())
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    header = next(reader, [])
    rows = []
    total = 0
    for row in reader:
        if not any(str(v).strip() for v in row):
            continue
        total += 1
        if len(rows) < limit:
            rows.append(row)
    return header, rows, total


def _read_excel(path: Path, sheet: str | None = None, limit: int = SAMPLE_ROWS):
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb[wb.sheetnames[0]]
        it = ws.iter_rows(values_only=True)
        header = list(next(it, []))
        rows = []
        for row in it:
            if not any(v not in (None, "") for v in row):
                continue
            if len(rows) < limit:
                rows.append(list(row))
        total = max((ws.max_row or 1) - 1, len(rows))
        return ws.title, header, rows, total
    finally:
        wb.close()


def _dedupe_headers(header: List[Any]) -> List[str]:
    out = []
    seen = {}
    for i, h in enumerate(header):
        name = str(h).strip() if h is not None else ""
        name = name or f"column_{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def _is_date(v: str) -> Tuple[bool, bool]:
    s = v.strip()
    if not s:
        return False, False
    try:
        if "T" in s or re.search(r"\d{1,2}:\d{2}", s):
            datetime.fromisoformat(s.replace("Z", "+00:00"))
            return True, True
        datetime.fromisoformat(s)
        return True, False
    except ValueError:
        return False, False


def infer_type(values: List[Any]) -> str:
    nonempty = [v for v in values if v not in (None, "")]
    if not nonempty:
        return "text"
    # 保留 00123 这类编码
    if any(isinstance(v, str) and re.fullmatch(r"0\d+", v.strip()) for v in nonempty):
        return "text"
    if all(isinstance(v, bool) for v in nonempty):
        return "text"
    if all(isinstance(v, int) or (isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip())) for v in nonempty):
        return "integer"
    try:
        for v in nonempty:
            float(str(v).strip())
        return "number"
    except (TypeError, ValueError):
        pass
    date_flags = []
    for v in nonempty:
        if isinstance(v, datetime):
            date_flags.append((True, v.time() != datetime.min.time()))
        elif isinstance(v, date):
            date_flags.append((True, False))
        else:
            date_flags.append(_is_date(str(v)))
    if all(ok for ok, _ in date_flags):
        return "timestamp" if any(has_time for _, has_time in date_flags) else "date"
    return "text"


def _sample_value(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float, str)) or v is None:
        return v
    return str(v)


def suggest_draft(table: str, columns: List[Dict], row_count: int) -> Dict:
    text_cols = [c["name"] for c in columns if c["type"] == "text"]
    num_cols = [c["name"] for c in columns if c["type"] in ("integer", "number")]
    date_cols = [c["name"] for c in columns if c["type"] in ("date", "timestamp")]
    examples = ["数据总览"]
    if text_cols and num_cols:
        examples.append(f"按{text_cols[0]}统计{num_cols[0]}")
        examples.append(f"{num_cols[0]}最高的{text_cols[0]}")
    if date_cols and num_cols:
        examples.append(f"每月{num_cols[0]}趋势")
    examples = list(dict.fromkeys(examples))[:5]

    metrics = []
    for n in num_cols[:3]:
        metrics.append({"name": f"{n}合计", "description": f"{n} 求和", "sql": f'SUM("{n}")'})
        metrics.append({"name": f"{n}平均", "description": f"{n} 平均值", "sql": f'AVG("{n}")'})
    rules = [
        {"title": "分类与数值", "text": "文本列用于分组，数值列用于求和/平均；不要把文本列直接求和。"},
        {"title": "时间字段", "text": "时间字段按 timestamp 处理；月度趋势用 date_trunc('month', 字段)。"},
    ]
    templates = [
        {
            "pattern": "总览|多少行|数据量|概况",
            "sql": f'SELECT COUNT(*) AS "行数" FROM "{table}"',
        }
    ]
    if text_cols and num_cols:
        templates.append({
            "pattern": f"按{text_cols[0]}|{text_cols[0]}.*{num_cols[0]}",
            "sql": (
                f'SELECT "{text_cols[0]}" AS "{text_cols[0]}", '
                f'SUM("{num_cols[0]}") AS "{num_cols[0]}合计" '
                f'FROM "{table}" GROUP BY "{text_cols[0]}" '
                f'ORDER BY "{num_cols[0]}合计" DESC LIMIT 20'
            ),
        })
    if date_cols and num_cols:
        templates.append({
            "pattern": f"每月|月份|趋势|month",
            "sql": (
                f"SELECT date_trunc('month', \"{date_cols[0]}\") AS \"月份\", "
                f'SUM("{num_cols[0]}") AS "{num_cols[0]}合计" '
                f'FROM "{table}" GROUP BY 1 ORDER BY 1'
            ),
        })
    templates.append({"pattern": ".*", "sql": f'SELECT * FROM "{table}" LIMIT 100'})

    return {
        "database": {"path": ""},
        "tables": [{
            "name": table,
            "label": table,
            "description": f"导入的数据表，共 {row_count} 行",
            "columns": [{"name": c["name"], "type": c["type"]} for c in columns],
        }],
        "relationships": [],
        "metrics": metrics,
        "rules": rules,
        "examples": examples,
        "templates": templates,
    }


def analyze(path: Path, filename: str, sheet: str | None = None) -> Dict:
    suffix = path.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        header, rows, total = _read_csv(path)
        sheet_name = ""
    elif suffix in (".xlsx", ".xlsm"):
        sheet_name, header, rows, total = _read_excel(path, sheet)
    else:
        raise ValueError("只支持 .csv / .tsv / .xlsx")

    cols = _dedupe_headers(header)
    width = len(cols)
    normalized = [(list(r) + [None] * width)[:width] for r in rows]
    columns = []
    for i, name in enumerate(cols):
        vals = [r[i] for r in normalized]
        nonempty = [v for v in vals if v not in (None, "")]
        columns.append({
            "name": name,
            "type": infer_type(vals),
            "null_count": len(vals) - len(nonempty),
            "unique_count": len({str(v) for v in nonempty}),
            "samples": [_sample_value(v) for v in nonempty[:3]],
        })
    table = slugify(path.stem)
    return {
        "filename": filename,
        "source_file": str(path),
        "sheet": sheet_name,
        "row_count": total,
        "columns": columns,
        "table_name": table,
        "draft": suggest_draft(table, columns, total),
    }


def save_upload(filename: str, content_base64: str, sheet: str | None = None) -> Dict:
    safe = Path(filename or "upload.csv").name
    raw = base64.b64decode(content_base64.split(",", 1)[-1])
    if len(raw) > MAX_BYTES:
        raise ValueError("文件超过 30MB，请先用 CSV 或拆分文件")
    import_id = hashlib.sha1(raw).hexdigest()[:16]
    folder = IMPORTS_DIR / import_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / safe
    path.write_bytes(raw)
    meta = analyze(path, safe, sheet)
    meta["import_id"] = import_id
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def load_import(import_id: str) -> Dict:
    p = IMPORTS_DIR / import_id / "meta.json"
    if not p.exists():
        raise FileNotFoundError("导入任务不存在，请重新上传")
    return json.loads(p.read_text(encoding="utf-8"))
