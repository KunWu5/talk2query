# -*- coding: utf-8 -*-
import backend.audit as audit
import backend.main as main
from backend.llm_adapter import OpenAICompatibleAdapter


class FakeAdapter:
    def __init__(self, usage):
        self.usage = usage

    def get_usage(self):
        return self.usage


def test_usage_prefers_api_usage(monkeypatch):
    monkeypatch.setenv("LLM_PRICE_IN", "2")
    monkeypatch.setenv("LLM_PRICE_OUT", "8")
    monkeypatch.setattr(main, "adapter", FakeAdapter(
        {"prompt_tokens": 1000, "completion_tokens": 500, "estimated": False}))
    stats = main._usage_stats("兜底文本不应被使用")
    assert stats["tokens"] == 1500
    assert stats["estimated"] is False
    assert stats["cost"] == round(1000 / 1e6 * 2 + 500 / 1e6 * 8, 6)


def test_usage_falls_back_to_estimate(monkeypatch):
    monkeypatch.delenv("LLM_PRICE_IN", raising=False)
    monkeypatch.delenv("LLM_PRICE_OUT", raising=False)
    monkeypatch.setattr(main, "adapter", FakeAdapter(
        {"prompt_tokens": 0, "completion_tokens": 0, "estimated": False}))
    stats = main._usage_stats("a" * 80)
    assert stats["estimated"] is True
    assert stats["tokens"] >= 1
    assert stats["cost"] == 0


def test_openai_adapter_accumulates_usage():
    a = OpenAICompatibleAdapter()
    a.reset_usage()
    a._record_usage({"prompt_tokens": 120, "completion_tokens": 30})
    a._record_usage({"prompt_tokens": 80, "completion_tokens": 20})
    assert a.get_usage() == {"prompt_tokens": 200, "completion_tokens": 50, "estimated": False}


def test_audit_records_prompt_and_completion_tokens(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    audit.init_audit()
    log_id = audit.start_query("测试问题", None, profile="olist")
    audit.finish_query(log_id, "测试问题", "SELECT 1", "success", rows=1, profile="olist",
                       duration_ms=12, tokens=300, prompt_tokens=200,
                       completion_tokens=100, cost=0.0012)
    data = audit.get_logs(limit=5)
    m = data["metrics"]
    assert m["prompt_tokens"] == 200
    assert m["completion_tokens"] == 100
    assert m["tokens"] == 300
    assert abs(m["cost"] - 0.0012) < 1e-9
