"""查询结果缓存：优先 Redis，未配置时使用进程内 TTL 缓存。"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from typing import Any, Dict, Optional

try:
    import redis
except Exception:  # pragma: no cover
    redis = None


TTL = int(os.getenv("CACHE_TTL", "3600"))
_MEMORY: Dict[str, tuple[float, str]] = {}
_LOCK = threading.Lock()


class Cache:
    def __init__(self) -> None:
        self.url = os.getenv("REDIS_URL", "").strip()
        self.client = None
        if self.url and redis is not None:
            try:
                self.client = redis.from_url(
                    self.url, decode_responses=True,
                    socket_connect_timeout=1, socket_timeout=1,
                )
                self.client.ping()
            except Exception:
                self.client = None

    @property
    def backend(self) -> str:
        return "redis" if self.client is not None else "memory"

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        if self.client is not None:
            try:
                raw = self.client.get(key)
                return json.loads(raw) if raw else None
            except Exception:
                pass
        with _LOCK:
            item = _MEMORY.get(key)
            if not item:
                return None
            expires, raw = item
            if expires < time.time():
                _MEMORY.pop(key, None)
                return None
            try:
                return json.loads(raw)
            except Exception:
                return None

    def set(self, key: str, value: Dict[str, Any]) -> None:
        raw = json.dumps(value, ensure_ascii=False, default=str)
        if self.client is not None:
            try:
                self.client.setex(key, TTL, raw)
                return
            except Exception:
                pass
        with _LOCK:
            _MEMORY[key] = (time.time() + TTL, raw)

    def status(self) -> Dict[str, Any]:
        return {"backend": self.backend, "ttl": TTL}


def make_key(question: str, context: list, profile: str, schema_path: str) -> str:
    payload = json.dumps({
        "v": 2,
        "question": question.strip(),
        "context": context[-3:],
        "profile": profile,
        "schema": schema_path,
    }, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:24]
    return f"talk2query:ask:{digest}"


cache = Cache()
