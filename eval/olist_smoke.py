#!/usr/bin/env python3
"""单独运行 Olist 参考 SQL 冒烟检查。"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from olist_eval import DB, smoke_check  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DB)
    args = parser.parse_args()
    errors = smoke_check(args.db)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
