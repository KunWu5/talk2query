"""轻量向量检索与重排：FastEmbed + FAISS，可选降级。"""
from __future__ import annotations

import os
import threading
from functools import lru_cache
from typing import Dict, List, Sequence, Tuple

import numpy as np

try:
    from fastembed import TextEmbedding
    from fastembed.rerank.cross_encoder import TextCrossEncoder
except Exception:  # pragma: no cover - 依赖未安装时降级
    TextEmbedding = None
    TextCrossEncoder = None

try:
    import faiss
except Exception:  # pragma: no cover
    faiss = None


EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
RERANK_MODEL = os.getenv("RERANK_MODEL", "BAAI/bge-reranker-v2-m3-int8")
EMBEDDING_MODEL_PATH = os.getenv("EMBEDDING_MODEL_PATH", "")
RERANK_MODEL_PATH = os.getenv("RERANK_MODEL_PATH", "")
_LOCK = threading.Lock()


def available() -> bool:
    return TextEmbedding is not None and faiss is not None


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


@lru_cache(maxsize=4)
def _embedder():
    if TextEmbedding is None:
        raise RuntimeError("fastembed 未安装")
    kwargs = {"model_name": EMBEDDING_MODEL}
    if EMBEDDING_MODEL_PATH:
        kwargs["specific_model_path"] = EMBEDDING_MODEL_PATH
    return TextEmbedding(**kwargs)


@lru_cache(maxsize=4)
def _reranker():
    if TextCrossEncoder is None:
        raise RuntimeError("fastembed reranker 未安装")
    kwargs = {"model_name": RERANK_MODEL}
    if RERANK_MODEL_PATH:
        kwargs["specific_model_path"] = RERANK_MODEL_PATH
    return TextCrossEncoder(**kwargs)


@lru_cache(maxsize=4)
def _index(docs_key: Tuple[str, ...]):
    """按文档集合构建 FAISS 内积索引；文档只有几十条，内存开销很小。"""
    if not available():
        raise RuntimeError("向量检索依赖不可用")
    docs = [{"title": t, "text": x} for t, x in (d.split("\u0001", 1) for d in docs_key)]
    texts = [f"{d['title']}。{d['text']}" for d in docs]
    with _LOCK:
        vectors = np.asarray(list(_embedder().embed(texts)), dtype="float32")
    vectors = _normalize(vectors)
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return docs, index


def vector_ranking(question: str, docs: Sequence[Dict[str, str]], top_n: int = 20) -> List[int]:
    """返回按向量相似度排序的文档下标；失败时返回空列表。"""
    if not available() or not docs:
        return []
    key = tuple(f"{d['title']}\u0001{d['text']}" for d in docs)
    try:
        indexed_docs, index = _index(key)
        if len(indexed_docs) != len(docs):
            return []
        with _LOCK:
            q = np.asarray(list(_embedder().embed([question])), dtype="float32")
        q = _normalize(q)
        scores, ids = index.search(q, min(top_n, len(docs)))
        return [int(i) for i in ids[0] if i >= 0]
    except Exception:
        return []


def rerank(question: str, docs: Sequence[Dict[str, str]], candidate_ids: Sequence[int]) -> List[int]:
    """用 cross-encoder 重排候选；失败时保持原顺序。"""
    if not candidate_ids or TextCrossEncoder is None:
        return list(candidate_ids)
    texts = [f"{docs[i]['title']}。{docs[i]['text']}" for i in candidate_ids]
    try:
        with _LOCK:
            scores = list(_reranker().rerank(question, texts))
        if scores and isinstance(scores[0], (list, tuple)):
            scores = [float(s[1]) for s in scores]
        scores = [float(s) for s in scores]
        order = sorted(range(len(candidate_ids)), key=lambda j: scores[j], reverse=True)
        return [candidate_ids[j] for j in order]
    except Exception:
        return list(candidate_ids)


def rrf(rankings: Sequence[Sequence[int]], k: int = 60) -> List[int]:
    """Reciprocal Rank Fusion，融合 BM25 与向量检索的排名。"""
    scores: Dict[int, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, 1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
    return [doc_id for doc_id, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)]


def clear_cache() -> None:
    _embedder.cache_clear()
    _reranker.cache_clear()
    _index.cache_clear()


def status() -> Dict[str, object]:
    return {
        "available": available(),
        "embedding_model": EMBEDDING_MODEL,
        "rerank_model": RERANK_MODEL,
        "faiss": faiss is not None,
    }
