# -*- coding: utf-8 -*-
from backend.result_check import check_result


def rules(res):
    return {r["rule"] for r in res["reasons"]}


def test_ok_cases():
    cases = [
        ("有效订单总数是多少？",
         "SELECT COUNT(*) AS 订单数 FROM orders o WHERE o.order_status NOT IN ('canceled','unavailable')", 1),
        ("各州销售额排行是怎样的？",
         "SELECT c.customer_state, SUM(p.payment_value) FROM orders o JOIN customers c USING(customer_id) "
         "JOIN order_payments p USING(order_id) GROUP BY 1 ORDER BY 2 DESC", 27),
        ("2018 年各月 orders 的订单数是多少？",
         "SELECT DATE_TRUNC('month', order_purchase_timestamp) AS 月份, COUNT(*) FROM orders "
         "WHERE order_purchase_timestamp >= TIMESTAMP '2018-01-01' GROUP BY 1 ORDER BY 1", 10),
        ("商品销售额（仅商品价格，不含运费）是多少？",
         "SELECT SUM(oi.price) FROM order_items oi JOIN orders o USING(order_id)", 1),
        ("按 payment_type 统计 order_payments.payment_value 的平均值，按平均值降序。",
         "SELECT p.payment_type, AVG(p.payment_value) FROM order_payments p GROUP BY 1 ORDER BY 2 DESC", 5),
        ("2018 年上半年，按客户州统计支付金额总和，列出前 5 个州。",
         "SELECT c.customer_state, SUM(p.payment_value) FROM orders o JOIN customers c USING(customer_id) "
         "JOIN order_payments p USING(order_id) WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' "
         "GROUP BY 1 ORDER BY 2 DESC LIMIT 5", 5),
    ]
    for q, sql, rows in cases:
        res = check_result(q, sql, rows)
        assert res["status"] == "ok", (q, res)


def test_scalar_multi_row():
    res = check_result("平均客单价是多少？", "SELECT state, AVG(amount) FROM t GROUP BY 1", 27)
    assert res["status"] == "suspect" and "scalar_multi_row" in rules(res)


def test_time_filter_missing():
    res = check_result("2018 年 orders 表的订单数是多少？", "SELECT COUNT(*) FROM orders", 1)
    assert "time_filter_missing" in rules(res)


def test_aggregation_missing():
    res = check_result("各品类平均价格是多少？", "SELECT category, price FROM products", 5)
    assert "aggregation_missing" in rules(res)


def test_dimension_missing_and_negation():
    missing = check_result("各州销售额排行", "SELECT category, SUM(price) FROM products GROUP BY 1 ORDER BY 2 DESC", 10)
    assert "dimension_missing" in rules(missing)
    negated = check_result("商品销售额（不含运费）是多少？", "SELECT SUM(price) FROM order_items", 1)
    assert negated["status"] == "ok", negated


def test_topn_and_order_missing():
    topn = check_result("列出前 10 个卖家。", "SELECT seller_id, SUM(price) FROM order_items GROUP BY 1", 10)
    assert "topn_limit_missing" in rules(topn)
    order = check_result("各州销售额排行", "SELECT customer_state, SUM(payment_value) FROM orders GROUP BY 1", 27)
    assert "order_missing" in rules(order)


def test_empty_result():
    res = check_result("客户数是多少？", "SELECT COUNT(DISTINCT customer_unique_id) FROM customers WHERE 1=0", 0)
    assert "empty_result" in rules(res)


def test_known_eval_failure_is_flagged():
    q = "取平均 review_score 最低的 10 个订单，按支付记录统计 order_payments.payment_value 的平均值。"
    sql = ("WITH low AS (SELECT order_id, AVG(review_score) AS rs FROM order_reviews GROUP BY 1 "
           "ORDER BY rs ASC LIMIT 10) SELECT order_id, AVG(payment_value) FROM low "
           "JOIN order_payments p USING(order_id) GROUP BY 1")
    res = check_result(q, sql, 10)
    assert res["status"] == "suspect" and "scalar_multi_row" in rules(res)
