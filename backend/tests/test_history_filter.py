# -*- coding: utf-8 -*-
import backend.audit as audit


def seed(monkeypatch, tmp_path):
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    audit.init_audit()
    rows = [
        ("退货率口径", "error", "Binder Error: x"),
        ("各州销售额", "success", ""),
        ("支付方式占比", "error", "Binder Error: y"),
    ]
    ids = []
    for q, st, err in rows:
        i = audit.start_query(q, None, profile="olist")
        audit.finish_query(i, q, "SELECT 1" if st == "success" else None, st,
                           rows=1 if st == "success" else 0, error=err, profile="olist",
                           duration_ms=10)
        ids.append(i)
    # 其他 profile 的记录不应混入
    j = audit.start_query("别处的问题", None, profile="other")
    audit.finish_query(j, "别处的问题", "SELECT 2", "success", rows=1, profile="other", duration_ms=5)
    return ids


def test_history_filters_and_pagination(monkeypatch, tmp_path):
    seed(monkeypatch, tmp_path)
    page = audit.history_page("olist", limit=2)
    assert page["total"] == 3 and len(page["items"]) == 2
    assert len(audit.history_page("olist", limit=2, offset=2)["items"]) == 1
    errs = audit.history_page("olist", status="error")
    assert errs["total"] == 2 and all(i["status"] == "error" for i in errs["items"])
    assert audit.history_page("olist", q="退货率")["total"] == 1
    assert audit.history_page("olist", q="Binder")["total"] == 2
    assert audit.history_page("olist", q="不存在")["total"] == 0


def test_history_favorites_only(monkeypatch, tmp_path):
    ids = seed(monkeypatch, tmp_path)
    assert audit.set_favorite(ids[0], True, "olist")
    fav = audit.history_page("olist", favorites_only=True)
    assert fav["total"] == 1 and fav["items"][0]["question"] == "退货率口径"


def test_history_suspect_filter(monkeypatch, tmp_path):
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    audit.init_audit()
    i = audit.start_query("平均客单价是多少？", None, profile="olist")
    audit.finish_query(
        i, "平均客单价是多少？", "SELECT state, AVG(x) FROM t GROUP BY 1", "success",
        rows=27, profile="olist", duration_ms=10,
        check_status="suspect", check_reasons='[{"rule":"scalar_multi_row","message":"m"}]')
    page = audit.history_page("olist", status="suspect")
    assert page["total"] == 1
    assert page["items"][0]["check_status"] == "suspect"
