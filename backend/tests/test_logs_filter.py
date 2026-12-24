# -*- coding: utf-8 -*-
import backend.audit as audit


def seed(monkeypatch, tmp_path):
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    audit.init_audit()
    rows = [
        ("退货率口径", "error", "Binder Error: column x"),
        ("各州销售额", "success", ""),
        ("支付方式占比", "error", "Binder Error: column y"),
    ]
    for q, st, err in rows:
        i = audit.start_query(q, None, profile="olist")
        audit.finish_query(i, q, "SELECT 1" if st == "success" else None, st,
                           rows=1 if st == "success" else 0, error=err, profile="olist",
                           duration_ms=10)


def test_default_and_status_filter(monkeypatch, tmp_path):
    seed(monkeypatch, tmp_path)
    data = audit.get_logs(limit=10)
    assert data["total"] == 3 and data["filtered_total"] == 3
    assert data["recent"][0]["question"] == "支付方式占比"
    errs = audit.get_logs(limit=10, status="error")
    assert errs["filtered_total"] == 2
    assert all(r["status"] == "error" for r in errs["recent"])
    # 总览指标仍是全量口径
    assert errs["total"] == 3


def test_keyword_search_matches_question_and_error(monkeypatch, tmp_path):
    seed(monkeypatch, tmp_path)
    assert audit.get_logs(q="退货率")["filtered_total"] == 1
    assert audit.get_logs(q="Binder")["filtered_total"] == 2
    none = audit.get_logs(q="nothing-matches")
    assert none["filtered_total"] == 0 and none["recent"] == []


def test_pagination(monkeypatch, tmp_path):
    seed(monkeypatch, tmp_path)
    p1 = audit.get_logs(limit=1, offset=0)
    p2 = audit.get_logs(limit=1, offset=1)
    assert p1["filtered_total"] == 3 and len(p1["recent"]) == 1
    assert p1["recent"][0]["question"] != p2["recent"][0]["question"]


def test_suspect_filter_and_count(monkeypatch, tmp_path):
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    audit.init_audit()
    i = audit.start_query("平均客单价是多少？", None, profile="olist")
    audit.finish_query(
        i, "平均客单价是多少？", "SELECT state, AVG(x) FROM t GROUP BY 1", "success",
        rows=27, profile="olist", duration_ms=10,
        check_status="suspect", check_reasons='[{"rule":"scalar_multi_row","message":"m"}]')
    data = audit.get_logs(limit=10)
    assert data["suspect"] == 1 and data["total"] == 1
    sus = audit.get_logs(limit=10, status="suspect")
    assert sus["filtered_total"] == 1
    assert sus["recent"][0]["check_status"] == "suspect"
    assert sus["recent"][0]["check_reasons"].startswith("[")
