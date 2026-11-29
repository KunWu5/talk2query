"""RAG 知识库与 BM25 + 重排检索（由 schema.yaml 驱动）。"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List

from .schema_loader import build_knowledge, build_schema_prompt

try:
    from rank_bm25 import BM25Okapi
except ImportError:  # pragma: no cover - 降级路径
    BM25Okapi = None

KNOWLEDGE: List[Dict[str, str]] = build_knowledge()
SCHEMA: str = build_schema_prompt()


def tokenize(text: str) -> List[str]:
    """中文按字+二元词切分，英文数字按词切分，轻量且无需额外分词依赖。"""
    text = text.lower()
    tokens = re.findall(r"[a-z0-9_]+", text)
    for chunk in re.findall(r"[\u4e00-\u9fff]+", text):
        tokens.extend(chunk)
        tokens.extend(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return tokens


CORPUS = [tokenize(d["title"] + " " + d["text"]) for d in KNOWLEDGE]
BM25 = BM25Okapi(CORPUS) if BM25Okapi is not None else None


def _fallback_scores(q_tokens: List[str]) -> List[float]:
    docs = [Counter(t) for t in CORPUS]
    q = Counter(q_tokens)
    avgdl = sum(len(t) for t in CORPUS) / len(CORPUS)
    out = []
    for doc in docs:
        score = 0.0
        for term, tf in q.items():
            if term not in doc:
                continue
            df = sum(1 for d in docs if term in d)
            idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
            denom = tf + 1.5 * (1 - 0.75 + 0.75 * len(doc) / avgdl)
            score += idf * (tf * 2.5) / denom
        out.append(score)
    return out


def retrieve(question: str, top_k: int = 3) -> List[Dict[str, str]]:
    """BM25 粗排 + 轻量重排：标题命中、规则类型优先、关键词精确覆盖。"""
    q_tokens = tokenize(question)
    if BM25 is not None:
        base_scores = list(BM25.get_scores(q_tokens))
    else:
        base_scores = _fallback_scores(q_tokens)

    max_score = max(base_scores) if base_scores and max(base_scores) > 0 else 1.0
    q_set = set(q_tokens)
    reranked = []
    for i, score in enumerate(base_scores):
        doc = KNOWLEDGE[i]
        title_set = set(tokenize(doc["title"]))
        title_hit = len(q_set & title_set) / max(len(q_set), 1)
        type_boost = 0.20 if doc["type"] in ("口径规则", "指标口径") else 0.05
        exact_boost = 0.30 if any(
            kw in question and kw in doc["title"]
            for kw in ("区域", "商品", "省份", "月份", "客户", "订单")
        ) else 0.0
        final = score / max_score + 2.0 * title_hit + type_boost + exact_boost
        reranked.append((final, i))

    ranked = sorted(reranked, reverse=True)[:top_k]
    return [KNOWLEDGE[i] for s, i in ranked if s > 0] or KNOWLEDGE[:2]
