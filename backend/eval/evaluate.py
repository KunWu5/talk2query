#!/usr/bin/env python3
"""评测 SQL 生成准确率：AST 等价率 + 执行结果等价率。

用法（项目根目录执行）：
    PYTHONPATH=. python backend/eval/evaluate.py
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from backend.executor import execute  # noqa: E402
from backend.llm_adapter import create_adapter  # noqa: E402
from backend.sql_guard import validate_sql  # noqa: E402


def normalize_rows(rows):
    """浮点保留 2 位后按 JSON 字符串排序，避免顺序和精度差异。"""
    out = []
    for r in rows:
        cleaned = {}
        for k, v in r.items():
            if isinstance(v, float):
                cleaned[k] = round(v, 2)
            elif isinstance(v, Decimal):
                cleaned[k] = round(float(v), 2)
            elif isinstance(v, (date, datetime)):
                cleaned[k] = v.isoformat()
            else:
                cleaned[k] = v
        out.append(json.dumps(cleaned, ensure_ascii=False, sort_keys=True))
    return sorted(out)


def ast_equal(a: str, b: str) -> bool:
    try:
        import sqlglot
        na = sqlglot.parse_one(a, read="duckdb").sql(dialect="duckdb").lower()
        nb = sqlglot.parse_one(b, read="duckdb").sql(dialect="duckdb").lower()
        return na == nb
    except Exception:
        return " ".join(a.split()).lower() == " ".join(b.split()).lower()


def main():
    questions = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    adapter = create_adapter()
    results = []
    by_cat = defaultdict(lambda: {"total": 0, "valid": 0, "ast": 0, "exec": 0})

    for item in questions:
        row = dict(item)
        try:
            raw = adapter.generate_sql(item["question"])
            sql = validate_sql(raw)
            row["generated_sql"] = sql
            row["valid_sql"] = True
        except Exception as exc:
            row["generated_sql"] = ""
            row["valid_sql"] = False
            row["error"] = str(exc)
            results.append(row)
            by_cat[item["category"]]["total"] += 1
            continue

        cat = by_cat[item["category"]]
        cat["total"] += 1
        cat["valid"] += 1
        row["ast_match"] = ast_equal(sql, item["sql"])
        if row["ast_match"]:
            cat["ast"] += 1

        try:
            expected_rows = execute(item["sql"])
            actual_rows = execute(sql)
            row["exec_match"] = normalize_rows(expected_rows) == normalize_rows(actual_rows)
            row["expected_rows"] = len(expected_rows)
            row["actual_rows"] = len(actual_rows)
        except Exception as exc:
            row["exec_match"] = False
            row["error"] = str(exc)
        if row["exec_match"]:
            cat["exec"] += 1
        results.append(row)

    total = len(results)
    valid = sum(1 for r in results if r.get("valid_sql"))
    ast = sum(1 for r in results if r.get("ast_match"))
    executed = sum(1 for r in results if r.get("exec_match"))
    report = {
        "adapter": type(adapter).__name__,
        "total": total,
        "valid_sql_rate": round(valid / total, 4),
        "ast_accuracy": round(ast / total, 4),
        "execution_accuracy": round(executed / total, 4),
        "by_category": {
            k: {
                "total": v["total"],
                "valid_sql_rate": round(v["valid"] / v["total"], 4),
                "ast_accuracy": round(v["ast"] / v["total"], 4),
                "execution_accuracy": round(v["exec"] / v["total"], 4),
            }
            for k, v in by_cat.items()
        },
        "details": results,
    }
    out = HERE / "report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"adapter={report['adapter']} total={total}")
    print(f"valid_sql_rate={report['valid_sql_rate']:.2%}")
    print(f"ast_accuracy={report['ast_accuracy']:.2%}")
    print(f"execution_accuracy={report['execution_accuracy']:.2%}")
    print(f"report={out}")


if __name__ == "__main__":
    main()
