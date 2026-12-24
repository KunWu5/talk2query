"""全量数据质量检查：行数、空值、唯一值、关系覆盖率。"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import duckdb


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _relation_parts(rel: str) -> Tuple[str, str, str, str] | None:
    m = re.match(r"^\s*([\w]+)\.([\w]+)\s*=\s*([\w]+)\.([\w]+)\s*$", rel)
    return (m.group(1), m.group(2), m.group(3), m.group(4)) if m else None


def run_quality(db_path: Path, tables: List[Dict], relationships: List[str]) -> Dict:
    t0 = time.monotonic()
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        stats: Dict[str, Dict] = {}
        table_reports = []
        for table in tables:
            name = table.get("name")
            if not name:
                continue
            cols = [c.get("name") for c in (table.get("columns") or []) if c.get("name")]
            if not cols:
                continue
            select = ['COUNT(*) AS "__rows"']
            for i, col in enumerate(cols):
                qc = _q(col)
                select.append(f'COUNT(*) FILTER (WHERE {qc} IS NULL) AS "__null_{i}"')
                select.append(f'COUNT(DISTINCT {qc}) AS "__dist_{i}"')
            sql = f"SELECT {', '.join(select)} FROM {_q(name)}"
            row = con.execute(sql).fetchone()
            total = int(row[0])
            col_reports = []
            for i, col in enumerate(cols):
                nulls = int(row[1 + i * 2] or 0)
                distinct = int(row[2 + i * 2] or 0)
                col_reports.append({
                    "name": col,
                    "type": next((c.get("type") for c in table["columns"] if c.get("name") == col), ""),
                    "null_count": nulls,
                    "null_rate": round(nulls / total, 4) if total else 0,
                    "distinct_count": distinct,
                    "unique": total > 0 and distinct == total,
                })
            stats[name] = {"rows": total, "columns": {c["name"]: c for c in col_reports}}
            table_reports.append({
                "name": name,
                "label": table.get("label") or name,
                "row_count": total,
                "column_count": len(cols),
                "theoretical_pk": next((
                    c["name"] for c in col_reports
                    if c["unique"] and c["null_rate"] == 0 and c["name"].lower().endswith(("_id", "_key", "_code"))
                ), ""),
                "columns": col_reports,
            })

        rel_reports = []
        for rel in relationships:
            parts = _relation_parts(rel)
            if not parts:
                continue
            lt, lc, rt, rc = parts
            if lt not in stats or rt not in stats:
                continue
            lcol = stats[lt]["columns"].get(lc)
            rcol = stats[rt]["columns"].get(rc)
            if not lcol or not rcol:
                continue
            lrows = max(stats[lt]["rows"], 1)
            rrows = max(stats[rt]["rows"], 1)
            luniq = lcol["distinct_count"] / lrows
            runiq = rcol["distinct_count"] / rrows
            if luniq >= runiq:
                parent, pcol, child, ccol = lt, lc, rt, rc
                pstat, cstat = lcol, rcol
            else:
                parent, pcol, child, ccol = rt, rc, lt, lc
                pstat, cstat = rcol, lcol
            cov_sql = (
                f"SELECT COUNT(DISTINCT c.{_q(ccol)}) AS total, "
                f"COUNT(DISTINCT CASE WHEN p.{_q(pcol)} IS NOT NULL THEN c.{_q(ccol)} END) AS matched "
                f"FROM {_q(child)} c LEFT JOIN {_q(parent)} p "
                f"ON c.{_q(ccol)} = p.{_q(pcol)} WHERE c.{_q(ccol)} IS NOT NULL"
            )
            cov_row = con.execute(cov_sql).fetchone()
            total_keys, matched = int(cov_row[0] or 0), int(cov_row[1] or 0)
            coverage = round(matched / total_keys, 4) if total_keys else None
            parent_unique = stats[parent]["rows"] > 0 and pstat["distinct_count"] == stats[parent]["rows"]
            null_rate = cstat["null_rate"]
            status = "ok"
            if coverage is not None and coverage < 0.8:
                status = "warn"
            if null_rate > 0.2 or not parent_unique:
                status = "warn"
            rel_reports.append({
                "left": lt, "right": rt, "column": lc,
                "parent": parent, "child": child,
                "parent_column": pcol, "child_column": ccol,
                "coverage": coverage,
                "matched_keys": matched,
                "child_keys": total_keys,
                "parent_unique": parent_unique,
                "child_null_rate": null_rate,
                "status": status,
                "sample_size": stats[child]["rows"],
            })

        warnings = sum(1 for r in rel_reports if r["status"] == "warn")
        warnings += sum(
            1 for t in table_reports for c in t["columns"]
            if c["null_rate"] > 0.5
        )
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
            "tables": table_reports,
            "relationships": rel_reports,
            "warnings": warnings,
        }
    finally:
        con.close()
