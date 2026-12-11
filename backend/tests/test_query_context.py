# -*- coding: utf-8 -*-
from backend.query_context import build_source_info


def test_source_info_uses_sql_and_docs():
    sql = (
        'SELECT p.payment_type, SUM(p.payment_value) AS amount '
        'FROM order_payments p JOIN orders o USING(order_id) '
        "WHERE o.order_status NOT IN ('canceled','unavailable') GROUP BY 1"
    )
    info = build_source_info(sql, [
        {"type": "指标口径", "title": "支付金额", "text": "SUM(payment_value)"},
        {"type": "口径规则", "title": "取消订单", "text": "排除 canceled"},
    ])
    assert "order_payments" in info["tables"]
    assert "orders" in info["tables"]
    assert "canceled" in info["filter"]
    assert info["metrics"][0]["title"] == "支付金额"
    assert info["rules"][0]["title"] == "取消订单"
