# -*- coding: utf-8 -*-
import re

from fastapi.testclient import TestClient

import backend.main as main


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
