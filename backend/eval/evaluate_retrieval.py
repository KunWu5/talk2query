#!/usr/bin/env python3
"""对比 BM25 / 混合检索 / 混合+重排 的检索命中率。

用法（项目根目录）：
    python backend/eval/evaluate_retrieval.py
    python backend/eval/evaluate_retrieval.py --schema backend/schema_olist.yaml

首次运行会下载 FastEmbed 的 bge-small-zh-v1.5 与 bge-reranker-base；
如果没有安装 fastembed/faiss，会自动退回 BM25。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", default="backend/schema_olist.yaml")
    parser.add_argument("--cases", default=str(HERE / "retrieval_cases.json"))
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--modes", default="bm25,hybrid,hybrid_rerank")
    return parser.parse_args()


def main():
    args = parse_args()
    os.environ["SCHEMA_PATH"] = str((ROOT / args.schema).resolve()) if not Path(args.schema).is_absolute() else args.schema

    from backend.knowledge import clear_cache, retrieve
    from backend.vector_retrieval import status

    clear_cache()
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    report = {
        "schema": args.schema,
        "top_k": args.top_k,
        "backend": status(),
        "cases": len(cases),
        "modes": {},
    }

    for mode in modes:
        started = time.time()
        details = []
        hits5 = hits3 = 0
        reciprocal = 0.0
        for case in cases:
            docs = retrieve(case["question"], top_k=args.top_k, mode=mode)
            titles = [d["title"] for d in docs]
            rank = None
            for i, title in enumerate(titles, 1):
                if any(rel.lower() in title.lower() for rel in case.get("relevant", [])):
                    rank = i
                    break
            if rank is not None:
                hits5 += 1
                reciprocal += 1.0 / rank
                if rank <= 3:
                    hits3 += 1
            details.append({
                "id": case["id"],
                "question": case["question"],
                "retrieved": titles,
                "relevant": case.get("relevant", []),
                "rank": rank,
            })
        n = len(cases)
        report["modes"][mode] = {
            "hit_at_5": round(hits5 / n, 4) if n else 0,
            "hit_at_3": round(hits3 / n, 4) if n else 0,
            "mrr": round(reciprocal / n, 4) if n else 0,
            "elapsed_seconds": round(time.time() - started, 2),
            "details": details,
        }
        print(
            f"{mode:14s} hit@5={hits5}/{n} "
            f"hit@3={hits3}/{n} MRR={reciprocal / n:.4f} "
            f"({time.time() - started:.1f}s)"
        )

    out = HERE / "retrieval_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"backend={report['backend']}")
    print(f"report={out}")


if __name__ == "__main__":
    main()
