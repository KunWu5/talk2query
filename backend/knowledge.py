"""RAG 知识库与 BM25 + 重排检索（由 schema.yaml 驱动，支持运行时切换）。"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from typing import Dict, List, Tuple

from .schema_loader import build_knowledge, build_schema_prompt

try:
    from rank_bm25 import BM25Okapi
except ImportError:  # pragma: no cover - 降级路径
    BM25Okapi = None


@lru_cache(maxsize=4)
def _knowledge() -> Tuple[Dict[str, str], ...]:
    return tuple(build_knowledge())


@lru_cache(maxsize=4)
def _schema_text() -> str:
    return build_schema_prompt()


def clear_cache() -> None:
    _knowledge.cache_clear()
    _schema_text.cache_clear()
    _index.cache_clear()


def tokenize(text: str) -> List[str]:
    """中文按字+二元词切分，英文数字按词切分，轻量且无需额外分词依赖。"""
    text = text.lower()
    tokens = re.findall(r"[a-z0-9_]+", text)
    for chunk in re.findall(r"[\u4e00-\u9fff]+", text):
        tokens.extend(chunk)
        tokens.extend(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return tokens


@lru_cache(maxsize=4)
def _index():
    docs = list(_knowledge())
    corpus = [tokenize(d["title"] + " " + d["text"]) for d in docs]
    bm25 = BM25Okapi(corpus) if BM25Okapi is not None and corpus else None
    return docs, corpus, bm25


def _fallback_scores(q_tokens: List[str], corpus: List[List[str]]) -> List[float]:
    docs = [Counter(t) for t in corpus]
    q = Counter(q_tokens)
    avgdl = sum(len(t) for t in corpus) / max(len(corpus), 1)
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
    docs, corpus, bm25 = _index()
    q_tokens = tokenize(question)
    if bm25 is not None:
        base_scores = list(bm25.get_scores(q_tokens))
    else:
        base_scores = _fallback_scores(q_tokens, corpus)

    max_score = max(base_scores) if base_scores and max(base_scores) > 0 else 1.0
    q_set = set(q_tokens)
    reranked = []
    for i, score in enumerate(base_scores):
        doc = docs[i]
        title_set = set(tokenize(doc["title"]))
        title_hit = len(q_set & title_set) / max(len(q_set), 1)
        type_boost = 0.20 if doc["type"] in ("口径规则", "指标口径") else 0.05
        exact_boost = 0.30 if any(
            kw in question and kw in doc["title"]
            for kw in ("区域", "商品", "省份", "月份", "客户", "订单", "州", "品类", "支付", "评价")
        ) else 0.0
        final = score / max_score + 2.0 * title_hit + type_boost + exact_boost
        reranked.append((final, i))

    ranked = sorted(reranked, reverse=True)[:top_k]
    return [docs[i] for s, i in ranked if s > 0] or list(docs[:2])


def knowledge() -> List[Dict[str, str]]:
    return list(_knowledge())


def schema_text() -> str:
    return _schema_text()
