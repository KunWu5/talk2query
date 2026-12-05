"""上传文件分析：识别表头、字段类型、样例值与候选 schema 草稿。"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import shutil
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
IMPORTS_DIR = ROOT / "data" / "imports"
MAX_BYTES = 30 * 1024 * 1024
MAX_ZIP_BYTES = 200 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED = 300 * 1024 * 1024
MAX_ZIP_FILES = 24
SAMPLE_ROWS = 2000


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", (name or "").strip()).strip("_")
    return (s or "imported_table")[:40]


def table_name_from_path(path: Path) -> str:
    s = slugify(path.stem.lower())
    s = re.sub(r"^olist_", "", s)
    s = re.sub(r"_dataset$", "", s)
    return slugify(s)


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
        pass
    for fmt in ("%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%Y.%m.%d", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s, fmt)
            return True, "%H" in fmt
        except ValueError:
            continue
    return False, False


def _numeric_clean(v: Any) -> str:
    s = str(v).strip()
    for ch in ("¥", "￥", "$", "€", ",", " "):
        s = s.replace(ch, "")
    return s


def infer_type(values: List[Any]) -> str:
    nonempty = [v for v in values if v not in (None, "")]
    if not nonempty:
        return "text"
    # 保留 00123 这类编码
    if any(isinstance(v, str) and re.fullmatch(r"0\d+", v.strip()) for v in nonempty):
        return "text"
    if all(isinstance(v, bool) for v in nonempty):
        return "text"
    cleaned_numbers = [_numeric_clean(v) for v in nonempty]
    if all(re.fullmatch(r"-?\d+", v) for v in cleaned_numbers):
        return "integer"
    try:
        for v in cleaned_numbers:
            float(v)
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


def analyze_table(path: Path, filename: str, sheet: str | None = None,
                  table_name: str | None = None) -> Dict:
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
    table = slugify(table_name or path.stem)
    key_values = {}
    for c in columns:
        name = c["name"].lower()
        if not (name.endswith(("_id", "_key", "_code", "_prefix")) or name == "product_category_name"):
            continue
        vals = []
        seen_vals = set()
        idx = next(i for i, col in enumerate(cols) if col == c["name"])
        for row in normalized:
            v = row[idx]
            if v in (None, ""):
                continue
            s = str(v)
            if s not in seen_vals:
                seen_vals.add(s)
                vals.append(s)
                if len(vals) >= 1000:
                    break
        key_values[c["name"]] = vals
    return {
        "filename": filename,
        "source_file": str(path),
        "sheet": sheet_name,
        "row_count": total,
        "sample_size": len(normalized),
        "columns": columns,
        "key_values": key_values,
        "table_name": table,
        "draft": suggest_draft(table, columns, total),
    }


def analyze(path: Path, filename: str, sheet: str | None = None) -> Dict:
    meta = analyze_table(path, filename, sheet)
    meta.pop("key_values", None)
    meta["kind"] = "single"
    return meta


def infer_relationships(tables: List[Dict]) -> List[Dict]:
    """同名键候选；只提示，最终由用户确认。"""
    by_col: Dict[str, List[Tuple[Dict, Dict]]] = {}
    for t in tables:
        for c in t["columns"]:
            name = c["name"].lower()
            if name in ("id", "name", "date", "created_at", "updated_at"):
                continue
            if not (name.endswith(("_id", "_key", "_code", "_prefix")) or name == "product_category_name"):
                continue
            by_col.setdefault(name, []).append((t, c))

    key_targets = {
        "order_id": "orders",
        "customer_id": "customers",
        "product_id": "products",
        "seller_id": "sellers",
        "product_category_name": "product_category_name_translation",
    }
    out = []
    seen = set()

    def add_pair(a: Dict, b: Dict, name: str) -> None:
        if a["table_name"] == b["table_name"]:
            return
        key = tuple(sorted((a["table_name"], b["table_name"], name)))
        if key in seen:
            return
        seen.add(key)
        out.append({
            "left": a["table_name"],
            "right": b["table_name"],
            "column": name,
            "confidence": 0.9 if name.endswith("_id") else 0.7,
        })

    for name, items in by_col.items():
        # 先用字段名约定找主表，例如 order_id 优先连 orders；
        # 避免 payments / reviews 因为样本里也近似唯一而互相连线。
        target = key_targets.get(name)
        hubs = []
        if target:
            names = {target, target.rstrip("s")}
            hubs = [(t, c) for t, c in items if t["table_name"] in names]
        # 没有命名约定时，再把“样本内唯一”的表当作主键侧。
        if not hubs:
            for t, c in items:
                sample_size = max(int(t.get("sample_size", 1)), 1)
                if int(c.get("unique_count", 0)) >= sample_size * 0.98:
                    hubs.append((t, c))
        if len(hubs) == 1:
            hub = hubs[0]
            for other in items:
                if other[0]["table_name"] != hub[0]["table_name"]:
                    add_pair(hub[0], other[0], name)
        elif len(hubs) > 1:
            for i in range(len(hubs)):
                for j in range(i + 1, len(hubs)):
                    add_pair(hubs[i][0], hubs[j][0], name)
        else:
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    add_pair(items[i][0], items[j][0], name)
    return out


MAX_KEY_VALUES = 200_000


def _read_full_key_values(path: Path, column: str) -> List[str] | None:
    if path.suffix.lower() not in (".csv", ".tsv", ".txt"):
        return None
    vals, seen = [], set()
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
            header = next(reader, None)
            if not header or column not in header:
                return None
            idx = header.index(column)
            for row in reader:
                if idx >= len(row):
                    continue
                v = row[idx].strip()
                if v and v not in seen:
                    seen.add(v)
                    vals.append(v)
                    if len(vals) >= MAX_KEY_VALUES:
                        break
    except Exception:
        return None
    return vals


def fill_relationship_keys(tables: List[Dict], relationships: List[Dict]) -> None:
    """关系检查需要父表/子表的完整键集合，不能只看各自前 1000 个值。"""
    by_name = {t["table_name"]: t for t in tables}
    wanted = {(r["left"], r["column"]) for r in relationships}
    wanted |= {(r["right"], r["column"]) for r in relationships}
    for table_name, column in wanted:
        t = by_name.get(table_name)
        if not t:
            continue
        vals = _read_full_key_values(Path(t["source_file"]), column)
        if vals is not None:
            t.setdefault("key_values", {})[column] = vals


def compute_quality(tables: List[Dict], relationships: List[Dict]) -> List[Dict]:
    """基于前 2000 行样本检查关系：覆盖率、父键唯一性、空值率。"""
    by_name = {t["table_name"]: t for t in tables}
    out = []
    for rel in relationships:
        lt = by_name.get(rel["left"])
        rt = by_name.get(rel["right"])
        if not lt or not rt:
            continue
        name = rel["column"]
        lc = next((c for c in lt["columns"] if c["name"] == name), None)
        rc = next((c for c in rt["columns"] if c["name"] == name), None)
        if not lc or not rc:
            continue

        def ratio(t, c):
            sample = max(int(t.get("sample_size", 1)), 1)
            return int(c.get("unique_count", 0)) / sample

        lr, rr = ratio(lt, lc), ratio(rt, rc)
        parent, pc, child, cc = (lt, lc, rt, rc) if lr >= rr else (rt, rc, lt, lc)
        pvals = set(parent.get("key_values", {}).get(pc["name"], []))
        cvals = set(child.get("key_values", {}).get(cc["name"], []))
        nonempty = len(cvals)
        coverage = (len(pvals & cvals) / nonempty) if nonempty and pvals else None
        sample = max(int(child.get("sample_size", 1)), 1)
        null_rate = int(cc.get("null_count", 0)) / sample
        parent_sample = max(int(parent.get("sample_size", 1)), 1)
        parent_null = int(pc.get("null_count", 0)) / parent_sample
        parent_unique = ratio(parent, pc) >= 0.98
        status = "ok"
        if coverage is not None and coverage < 0.8:
            status = "warn"
        if null_rate > 0.2 or not parent_unique:
            status = "warn"
        out.append({
            "left": rel["left"], "right": rel["right"], "column": name,
            "parent": parent["table_name"], "child": child["table_name"],
            "coverage": None if coverage is None else round(coverage, 4),
            "parent_unique": parent_unique,
            "child_null_rate": round(null_rate, 4),
            "parent_null_rate": round(parent_null, 4),
            "status": status,
            "sample_size": sample,
        })
    return out


def build_multi_draft(tables: List[Dict], relationships: List[Dict]) -> Dict:
    priority = {
        "orders": 0, "customers": 1, "order_items": 2, "order_payments": 3,
        "order_reviews": 4, "products": 5, "sellers": 6,
        "product_category_translation": 7, "geolocation": 8,
    }
    tables = sorted(tables, key=lambda t: priority.get(t["table_name"], 50))

    table_cfgs = []
    metrics = []
    examples = ["各表数据量"]
    for t in tables:
        cfg = t["draft"]["tables"][0]
        table_cfgs.append(cfg)
        for m in t["draft"].get("metrics", [])[:2]:
            metrics.append({
                "name": f"{t['table_name']}·{m['name']}",
                "description": m.get("description", ""),
                "sql": m.get("sql", ""),
            })
        if len(examples) < 10:
            examples.extend(t["draft"].get("examples", [])[1:3])

    rules = [
        {"title": "多表关系", "text": "存在多个表时，先确认主键和一对多关系；支付、明细、评价等一对多表要先按主键聚合，再与其他表 JOIN，避免金额和行数被放大。"},
        {"title": "字段口径", "text": "文本列用于分组，数值列用于求和/平均；业务指标需要以 schema 中的 metrics 为准。"},
        {"title": "输出列名", "text": "SELECT 的别名使用中文，例如 customer_state AS 州、SUM(payment_value) AS 销售额、date_trunc('month', ...) AS 月份。"},
    ]
    names = {t["table_name"] for t in tables}
    if {"orders", "order_items", "order_payments"} <= names:
        metrics = [
            {"name": "实收销售额", "description": "GMV/实收金额 = SUM(order_payments.payment_value)", "sql": 'SUM(p."payment_value")'},
            {"name": "商品销售额", "description": "商品销售额 = SUM(order_items.price)，不含运费", "sql": 'SUM(oi."price")'},
            {"name": "运费", "description": "运费 = SUM(order_items.freight_value)", "sql": 'SUM(oi."freight_value")'},
            {"name": "商品销量", "description": "订单商品行数 = COUNT(*)；Olist 没有购买数量字段", "sql": 'COUNT(*)'},
            {"name": "订单数", "description": "订单数 = COUNT(DISTINCT orders.order_id)", "sql": 'COUNT(DISTINCT o."order_id")'},
        ] + metrics
        rules.extend([
            {"title": "默认销售额口径", "text": "用户说销售额 / 营收 / GMV 时，默认使用 order_payments.payment_value；只有明确说商品销售额 / 商品金额时才使用 order_items.price。"},
            {"title": "取消订单", "text": "统计销售额、订单数、支付金额、支付占比时排除 order_status 为 canceled 或 unavailable 的订单；评价类指标默认统计全部评价。"},
            {"title": "卖家标识", "text": "sellers 表只有 seller_id、seller_city、seller_state，没有 seller_name。卖家维度必须同时输出 seller_id、seller_city 和 seller_state；seller_id 是匿名哈希 ID，不要把它当作卖家名称。"},
            {"title": "卖家分组", "text": "按卖家统计时必须按 seller_id + seller_city + seller_state 分组；只按城市或州分组会把多个卖家合并，不能回答“哪个卖家”。"},
            {"title": "评价去重", "text": "order_reviews 是订单级数据，一个订单可能有多条评价；按卖家或商品统计差评率时，先把评价按 order_id 聚合去重，再把 order_items 按 seller_id + order_id 聚合，避免一条评价被多个商品重复计数。"},
            {"title": "销量口径", "text": "Olist 没有购买数量字段，商品销量按 order_items 行数 COUNT(*) 计算；不要用 SUM(order_item_id)，order_item_id 是订单内序号，不是商品件数。"},
            {"title": "支付占比口径", "text": "支付方式占比、信用卡占比等金额占比，也应排除 order_status 为 canceled 或 unavailable 的订单，和销售额口径保持一致。"},
        ])
        if "customers" in names and any(c["name"] == "customer_unique_id" for t in tables if t["table_name"] == "customers" for c in t["columns"]):
            metrics.append({"name": "客户数", "description": "客户数 = COUNT(DISTINCT customers.customer_unique_id)", "sql": 'COUNT(DISTINCT c."customer_unique_id")'})
            rules.append({"title": "客户数口径", "text": "customer_id 是订单级标识，真实客户数必须用 customer_unique_id。"})
        examples = ["各州销售额排行", "各品类的商品销售额", "支付方式分布", "每月订单数和销售额", "平均评价分是多少", "差评率最高的卖家有哪些", "延迟交付率是多少"] + examples
    if any(t["table_name"] == "geolocation" or "zip" in t["table_name"] for t in tables):
        rules.append({"title": "邮编明细", "text": "geolocation 这类邮编明细一个邮编可能多行，不要直接 JOIN 后 SUM；如需地图分析，先按邮编聚合。"})

    rel_strings = [f"{r['left']}.{r['column']} = {r['right']}.{r['column']}" for r in relationships]
    templates = [{
        "pattern": "各表|数据量|总览",
        "sql": " UNION ALL ".join(
            f'SELECT \'{t["table_name"]}\' AS "表名", COUNT(*) AS "行数" FROM "{t["table_name"]}"'
            for t in tables
        ),
    }]
    if table_cfgs:
        templates.extend(tables[0]["draft"].get("templates", [])[:-1])
        templates.append({"pattern": ".*", "sql": f'SELECT * FROM "{table_cfgs[0]["name"]}" LIMIT 100'})

    return {
        "database": {"path": ""},
        "tables": table_cfgs,
        "relationships": rel_strings,
        "metrics": metrics[:20],
        "rules": rules,
        "examples": list(dict.fromkeys(examples))[:10],
        "templates": templates,
    }


def analyze_zip(path: Path, filename: str) -> Dict:
    folder = path.parent
    raw_dir = folder / "extracted"
    raw_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(path) as zf:
        members = []
        total = 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("__MACOSX/") or Path(name).name.startswith("."):
                continue
            if Path(name).suffix.lower() not in (".csv", ".tsv", ".xlsx", ".xlsm"):
                continue
            if ".." in Path(name).parts or Path(name).is_absolute():
                raise ValueError(f"压缩包包含非法路径：{name}")
            total += info.file_size
            if total > MAX_ZIP_UNCOMPRESSED:
                raise ValueError("压缩包解压后超过 300MB")
            members.append(info)
        if not members:
            raise ValueError("压缩包内没有 CSV / Excel 文件")
        if len(members) > MAX_ZIP_FILES:
            raise ValueError(f"压缩包内文件过多，最多 {MAX_ZIP_FILES} 个")

        for info in members:
            safe = Path(info.filename.replace("\\", "/")).name
            target = raw_dir / safe
            if not target.exists():
                target.write_bytes(zf.read(info))

    tables = []
    used = set()
    for p in sorted(raw_dir.iterdir()):
        if not p.is_file() or p.suffix.lower() not in (".csv", ".tsv", ".xlsx", ".xlsm"):
            continue
        name = table_name_from_path(p)
        base = name
        i = 2
        while name in used:
            name = f"{base}_{i}"
            i += 1
        used.add(name)
        tables.append(analyze_table(p, p.name, table_name=name))

    relationships = infer_relationships(tables)
    fill_relationship_keys(tables, relationships)
    quality = compute_quality(tables, relationships)
    for t in tables:
        t.pop("key_values", None)
    draft = build_multi_draft(tables, relationships)
    return {
        "kind": "multi",
        "filename": filename,
        "source_file": str(path),
        "sheet": "",
        "row_count": sum(t["row_count"] for t in tables),
        "tables": tables,
        "relationships": relationships,
        "quality": quality,
        "draft": draft,
    }


def save_upload_bytes(filename: str, raw: bytes, sheet: str | None = None) -> Dict:
    safe = Path(filename or "upload.csv").name
    suffix = Path(safe).suffix.lower()
    limit = MAX_ZIP_BYTES if suffix == ".zip" else MAX_BYTES
    if len(raw) > limit:
        raise ValueError(f"文件超过 {limit // (1024 * 1024)}MB")
    import_id = hashlib.sha1(raw).hexdigest()[:16]
    folder = IMPORTS_DIR / import_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / safe
    path.write_bytes(raw)
    meta = analyze_zip(path, safe) if suffix == ".zip" else analyze(path, safe, sheet)
    meta["import_id"] = import_id
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def save_upload(filename: str, content_base64: str, sheet: str | None = None) -> Dict:
    raw = base64.b64decode(content_base64.split(",", 1)[-1])
    return save_upload_bytes(filename, raw, sheet)


def load_import(import_id: str) -> Dict:
    p = IMPORTS_DIR / import_id / "meta.json"
    if not p.exists():
        raise FileNotFoundError("导入任务不存在，请重新上传")
    return json.loads(p.read_text(encoding="utf-8"))


def delete_import(import_id: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{16}", import_id or ""):
        raise ValueError("非法导入任务")
    d = IMPORTS_DIR / import_id
    if d.exists():
        shutil.rmtree(d)


def cleanup_imports() -> None:
    """导入目录只做临时中转；确认或取消后清理，启动时再兜底清一次。"""
    if not IMPORTS_DIR.exists():
        return
    for d in IMPORTS_DIR.iterdir():
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
