# -*- coding: utf-8 -*-
import re

import pytest
from fastapi.testclient import TestClient

import backend.audit as audit
import backend.main as main


@pytest.fixture(autouse=True)
def isolated_audit(tmp_path, monkeypatch):
    """测试写入独立的审计库，避免污染本地 data/query_audit.db。"""
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")


def test_stream_event_sequence(monkeypatch):
    monkeypatch.setattr(main, "retrieve", lambda question: [])
    monkeypatch.setattr(main, "validate_sql", lambda sql: sql)
    monkeypatch.setattr(main, "execute", lambda sql: [{"指标": 1}])
    monkeypatch.setattr(main.adapter, "generate_sql", lambda q, docs, ctx, strict=False: "SELECT 1")
    monkeypatch.setattr(main.adapter, "generate_summary", lambda q, sql, rows: "事实：1。")

    with TestClient(main.app) as client:
        with client.stream("POST", "/api/ask/stream", json={"question": "流式测试"}) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

    events = re.findall(r"^event: (\w+)$", body, flags=re.M)
    assert "status" in events
    assert "sql" in events
    assert "result" in events
    assert "done" in events
    assert events[-1] == "done"
