#!/usr/bin/env python3
"""校验 Olist 30 题的问题和参考 SQL 是否仍是冻结版本。"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from olist_eval import CASES  # noqa: E402

FREEZE = HERE / "olist_40_freeze.json"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> None:
    manifest = json.loads(FREEZE.read_text(encoding="utf-8"))
    expected = {c["id"]: c for c in manifest["cases"]}
    errors = []
    for case in CASES:
        row = expected.get(case["id"])
        if not row:
            errors.append(f"未冻结：{case['id']}")
            continue
        if digest(case["question"]) != row["question_sha256"]:
            errors.append(f"问题已变化：{case['id']}")
        if digest(case["sql"]) != row["reference_sql_sha256"]:
            errors.append(f"参考 SQL 已变化：{case['id']}")
    if len(CASES) != len(expected):
        errors.append(f"题量变化：当前 {len(CASES)}，冻结 {len(expected)}")
    if errors:
        print("冻结校验失败：")
        print("\n".join(f"  - {e}" for e in errors))
        raise SystemExit(1)
    print(f"freeze check: {len(CASES)}/{len(CASES)} cases unchanged")


if __name__ == "__main__":
    main()
