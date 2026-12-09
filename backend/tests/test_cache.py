# -*- coding: utf-8 -*-
from backend.cache import Cache, make_key


def test_make_key_changes_with_context():
    a = make_key("销售额", [], "olist", "schema-a")
    b = make_key("销售额", [{"question": "上个月", "sql": "SELECT 1"}], "olist", "schema-a")
    assert a != b
    assert a == make_key("销售额", [], "olist", "schema-a")


def test_memory_cache_roundtrip(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "")
    c = Cache()
    assert c.backend == "memory"
    c.set("k", {"rows": [{"a": 1}]})
    assert c.get("k") == {"rows": [{"a": 1}]}
    assert c.get("missing") is None
