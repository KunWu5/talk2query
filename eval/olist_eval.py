# -*- coding: utf-8 -*-
"""Olist 查询评测：用参考 SQL 校验 /api/ask 的 SQL、执行结果和关键数值。

在容器内运行，因为容器内的 DuckDB 版本与当前 profile 一致：
    python /app/eval/olist_eval.py
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from typing import Any, Dict, List, Optional

import duckdb

DB = os.getenv("OLIST_DB", "/app/data/profiles/olist/data.duckdb")
API = "http://127.0.0.1:8000/api/ask"
STRICT_SCHEMA = os.getenv("OLIST_STRICT", "1") != "0"

VALID = "o.order_status NOT IN ('canceled','unavailable')"
SELLER_REVIEWS = """
SELECT s.seller_id, s.seller_city, s.seller_state,
       COUNT(*) AS 评价数,
       SUM(CASE WHEN r.review_score <= 2 THEN 1 ELSE 0 END) AS 差评数,
       ROUND(SUM(CASE WHEN r.review_score <= 2 THEN 1 ELSE 0 END) * 1.0 / COUNT(*), 4) AS 差评率
FROM (SELECT DISTINCT seller_id, order_id FROM order_items) so
JOIN sellers s USING(seller_id)
JOIN (SELECT order_id, AVG(review_score) AS review_score FROM order_reviews GROUP BY 1) r USING(order_id)
GROUP BY 1, 2, 3
HAVING COUNT(*) >= 10
ORDER BY 差评率 DESC, 评价数 DESC
"""

CASES: List[Dict[str, Any]] = [
    {"id": "orders", "kind": "scalar", "question": "有效订单总数是多少？",
     "sql": f"SELECT COUNT(*) AS 订单数 FROM orders o WHERE {VALID}", "tol": 0.001},
    {"id": "gmv", "kind": "scalar", "question": "总销售额（GMV）是多少？",
     "sql": f"SELECT SUM(p.payment_value) AS 销售额 FROM order_payments p JOIN orders o USING(order_id) WHERE {VALID}", "tol": 0.005},
    {"id": "customers", "kind": "scalar", "question": "客户数是多少？",
     "sql": "SELECT COUNT(DISTINCT customer_unique_id) AS 客户数 FROM customers", "tol": 0.001},
    {"id": "items_sales", "kind": "scalar", "question": "商品销售额（仅商品价格，不含运费）是多少？",
     "sql": f"SELECT SUM(oi.price) AS 商品销售额 FROM order_items oi JOIN orders o USING(order_id) WHERE {VALID}", "tol": 0.005},
    {"id": "aov", "kind": "scalar", "question": "平均客单价是多少？",
     "sql": f"SELECT SUM(p.payment_value) / COUNT(DISTINCT o.order_id) AS 客单价 FROM order_payments p JOIN orders o USING(order_id) WHERE {VALID}", "tol": 0.01},
    {"id": "monthly", "kind": "rows", "question": "每月的有效订单数和销售额分别是多少？",
     "sql": f"SELECT strftime(o.order_purchase_timestamp, '%Y-%m') AS 月份, COUNT(DISTINCT o.order_id) AS 订单数, SUM(p.payment_value) AS 销售额 FROM orders o JOIN order_payments p USING(order_id) WHERE {VALID} GROUP BY 1 ORDER BY 1", "rows": 24},
    {"id": "state_sales", "kind": "top", "question": "各州销售额排行是怎样的？",
     "num": 1, "sql": f"SELECT c.customer_state AS 州, SUM(p.payment_value) AS 销售额 FROM orders o JOIN customers c USING(customer_id) JOIN order_payments p USING(order_id) WHERE {VALID} GROUP BY 1 ORDER BY 销售额 DESC", "label": 0},
    {"id": "category_sales", "kind": "top", "question": "各品类商品销售额排行是怎样的？",
     "num": 1, "sql": f"SELECT COALESCE(t.product_category_name_english, p.product_category_name) AS 品类, SUM(oi.price) AS 销售额 FROM order_items oi JOIN orders o USING(order_id) JOIN products p USING(product_id) LEFT JOIN product_category_name_translation t USING(product_category_name) WHERE {VALID} GROUP BY 1 ORDER BY 销售额 DESC", "label": 0},
    {"id": "payment", "kind": "top", "question": "各支付方式的支付金额和笔数是多少？",
     "num": 2, "sql": f"SELECT p.payment_type AS 支付方式, COUNT(*) AS 支付笔数, SUM(p.payment_value) AS 支付金额 FROM order_payments p JOIN orders o USING(order_id) WHERE {VALID} GROUP BY 1 ORDER BY 支付金额 DESC", "label": 0},
    {"id": "review_avg", "kind": "scalar", "question": "平均评价分是多少？",
     "sql": "SELECT AVG(review_score) AS 平均评分 FROM order_reviews", "tol": 0.005},
    {"id": "bad_rate", "kind": "scalar", "question": "差评率是多少？",
     "sql": "SELECT SUM(CASE WHEN review_score <= 2 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS 差评率 FROM order_reviews", "tol": 0.005},
    {"id": "cancel_rate", "kind": "scalar", "question": "取消订单占比是多少？",
     "sql": "SELECT SUM(CASE WHEN order_status='canceled' THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS 取消率 FROM orders", "tol": 0.01},
    {"id": "freight", "kind": "scalar", "question": "运费总额是多少？",
     "sql": f"SELECT SUM(oi.freight_value) AS 运费总额 FROM order_items oi JOIN orders o USING(order_id) WHERE {VALID}", "tol": 0.005},
    {"id": "ontime", "kind": "scalar", "question": "准时交付率是多少？",
     "sql": "SELECT SUM(CASE WHEN order_delivered_customer_date <= order_estimated_delivery_date THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS 准时交付率 FROM orders WHERE order_status='delivered' AND order_delivered_customer_date IS NOT NULL", "tol": 0.005},
    {"id": "delivery_days", "kind": "scalar", "question": "平均交付天数是多少？",
     "sql": "SELECT AVG(EXTRACT(EPOCH FROM (order_delivered_customer_date - order_purchase_timestamp)) / 86400.0) AS 平均交付天数 FROM orders WHERE order_status='delivered' AND order_delivered_customer_date IS NOT NULL", "tol": 0.01},
    {"id": "seller_bad_rate", "kind": "top", "question": "至少有 10 条评价的卖家中，差评率最高的是谁？", "sql": SELLER_REVIEWS, "label": 1, "num": 5},
    {"id": "top_seller_reviews", "kind": "top", "question": "评价订单数最多的卖家是谁？", "sql": SELLER_REVIEWS.replace("ORDER BY 差评率 DESC, 评价数 DESC", "ORDER BY 评价数 DESC"), "label": 1, "num": 3},
    {"id": "customer_state_orders", "kind": "top", "question": "订单数最多的客户州是哪个？",
     "num": 1, "sql": f"SELECT c.customer_state AS 州, COUNT(DISTINCT o.order_id) AS 订单数 FROM orders o JOIN customers c USING(customer_id) WHERE {VALID} GROUP BY 1 ORDER BY 订单数 DESC", "label": 0},
    {"id": "category_items", "kind": "top", "question": "销量最高的商品品类是什么？",
     "num": 1, "sql": f"SELECT COALESCE(t.product_category_name_english, p.product_category_name) AS 品类, COUNT(*) AS 销量 FROM order_items oi JOIN orders o USING(order_id) JOIN products p USING(product_id) LEFT JOIN product_category_name_translation t USING(product_category_name) WHERE {VALID} GROUP BY 1 ORDER BY 销量 DESC", "label": 0},
    {"id": "card_share", "kind": "scalar", "question": "信用卡支付金额占比是多少？",
     "sql": f"SELECT SUM(CASE WHEN payment_type='credit_card' THEN payment_value ELSE 0 END) * 1.0 / SUM(payment_value) AS 信用卡支付占比 FROM order_payments p JOIN orders o USING(order_id) WHERE {VALID}", "tol": 0.005},
    {"id": "monthly_2018", "kind": "rows", "question": "2018 年各月，orders 表的订单数和 order_items.price 总和分别是多少？按月份升序。",
     "sql": "SELECT DATE_TRUNC('month', o.order_purchase_timestamp) AS 月份, COUNT(DISTINCT o.order_id) AS 订单数, ROUND(SUM(oi.price), 2) AS 商品销售额 FROM orders o JOIN order_items oi USING(order_id) WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2019-01-01' GROUP BY 1 ORDER BY 1", "rows": 9},
    {"id": "top_states_2018h1", "kind": "top", "question": "2018 年上半年，按客户州统计 order_payments.payment_value 总和，列出前 5 个州。",
     "num": 1, "sql": "SELECT c.customer_state AS 州, ROUND(SUM(p.payment_value), 2) AS 支付金额 FROM orders o JOIN customers c USING(customer_id) JOIN order_payments p USING(order_id) WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2018-07-01' GROUP BY 1 ORDER BY 支付金额 DESC LIMIT 5", "label": 0},
    {"id": "payment_avg", "kind": "top", "question": "按 payment_type 统计 order_payments.payment_value 的平均值，按平均值降序。",
     "num": 1, "sql": "SELECT p.payment_type AS 支付方式, ROUND(AVG(p.payment_value), 2) AS 平均支付金额 FROM order_payments p GROUP BY 1 ORDER BY 平均支付金额 DESC", "label": 0},
    {"id": "top_orders", "kind": "top", "question": "按订单汇总 order_payments.payment_value，列出支付金额最高的 10 个订单。",
     "num": 1, "sql": "SELECT p.order_id AS 订单号, ROUND(SUM(p.payment_value), 2) AS 支付金额 FROM order_payments p GROUP BY 1 ORDER BY 支付金额 DESC LIMIT 10", "label": 0},
    {"id": "category_order_count", "kind": "top", "question": "按 products.product_category_name 统计 orders.order_id 的去重订单数，列出前 10 个品类。",
     "num": 1, "sql": "SELECT p.product_category_name AS 品类, COUNT(DISTINCT o.order_id) AS 订单数 FROM order_items oi JOIN orders o USING(order_id) JOIN products p USING(product_id) GROUP BY 1 ORDER BY 订单数 DESC LIMIT 10", "label": 0},
    {"id": "items_per_order", "kind": "scalar", "question": "order_items 的行数除以 orders 的去重订单数是多少？",
     "sql": "SELECT COUNT(*) * 1.0 / (SELECT COUNT(DISTINCT order_id) FROM orders) AS 平均每单商品件数 FROM order_items", "tol": 0.01},
    {"id": "state_avg_order", "kind": "top", "question": "按客户州统计每个订单支付金额的平均值：先按 order_id 汇总 order_payments.payment_value，再按州求平均，列出平均值最高的州。",
     "num": 1, "sql": "WITH order_pay AS (SELECT order_id, SUM(payment_value) AS amount FROM order_payments GROUP BY 1) SELECT c.customer_state AS 州, ROUND(AVG(op.amount), 2) AS 平均订单金额 FROM orders o JOIN customers c USING(customer_id) JOIN order_pay op USING(order_id) GROUP BY 1 ORDER BY 平均订单金额 DESC", "label": 0},
    {"id": "low_review_payment", "kind": "scalar", "question": "取平均 review_score 最低的 10 个订单，按支付记录统计 order_payments.payment_value 的平均值。",
     "sql": "WITH low AS (SELECT order_id, AVG(review_score) AS rs FROM order_reviews GROUP BY 1 ORDER BY rs ASC LIMIT 10) SELECT ROUND(AVG(p.payment_value), 2) AS 平均支付金额 FROM low JOIN order_payments p USING(order_id)", "tol": 0.01},
    {"id": "seller_sales_top", "kind": "top", "question": "按卖家统计 order_items.price 总和，列出前 10 个卖家。",
     "num": 1, "sql": "SELECT s.seller_id AS 卖家ID, ROUND(SUM(oi.price), 2) AS 销售额 FROM order_items oi JOIN sellers s USING(seller_id) GROUP BY 1 ORDER BY 销售额 DESC LIMIT 10", "label": 0},
    {"id": "category_share_2018", "kind": "top", "question": "2018 年，按 products.product_category_name 统计 order_items.price 总和占全部商品销售额的比例。",
     "num": 1, "sql": "WITH base AS (SELECT p.product_category_name AS 品类, SUM(oi.price) AS 销售额 FROM order_items oi JOIN orders o USING(order_id) JOIN products p USING(product_id) WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2019-01-01' GROUP BY 1), total AS (SELECT SUM(销售额) AS 总额 FROM base) SELECT 品类, ROUND(销售额 / 总额, 4) AS 销售额占比 FROM base, total ORDER BY 销售额占比 DESC", "label": 0, "tol": 0.01},
    {"id": "scalar_2018_item_sales", "kind": "scalar", "question": "2018 年 order_items.price 的总和是多少？",
     "sql": "SELECT ROUND(SUM(oi.price), 2) AS 商品销售额 FROM order_items oi JOIN orders o USING(order_id) WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2019-01-01'", "tol": 0.005},
    {"id": "scalar_2018_payment_count", "kind": "scalar", "question": "2018 年 order_payments 的支付记录数是多少？",
     "sql": "SELECT COUNT(*) AS 支付记录数 FROM order_payments p JOIN orders o USING(order_id) WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2019-01-01'", "tol": 0.005},
    {"id": "rows_order_status", "kind": "rows", "question": "orders 表各 order_status 的订单数是多少？",
     "sql": "SELECT order_status AS 订单状态, COUNT(*) AS 订单数 FROM orders GROUP BY 1 ORDER BY 订单数 DESC", "rows": 8},
    {"id": "rows_payment_type", "kind": "rows", "question": "order_payments 表各 payment_type 的支付记录数是多少？",
     "sql": "SELECT payment_type AS 支付方式, COUNT(*) AS 支付记录数 FROM order_payments GROUP BY 1 ORDER BY 支付记录数 DESC", "rows": 5},
    {"id": "top_categories_items", "kind": "top", "question": "按 products.product_category_name 统计 order_items 行数，列出前 10 个品类。",
     "num": 1, "sql": "SELECT p.product_category_name AS 品类, COUNT(*) AS 商品行数 FROM order_items oi JOIN products p USING(product_id) GROUP BY 1 ORDER BY 商品行数 DESC LIMIT 10", "label": 0},
    {"id": "top_sellers_freight", "kind": "top", "question": "按卖家统计 order_items.freight_value 总和，列出前 10 个卖家。",
     "num": 1, "sql": "SELECT s.seller_id AS 卖家ID, ROUND(SUM(oi.freight_value), 2) AS 运费总额 FROM order_items oi JOIN sellers s USING(seller_id) GROUP BY 1 ORDER BY 运费总额 DESC LIMIT 10", "label": 0},
    {"id": "top_customers_payment", "kind": "top", "question": "按 customers.customer_unique_id 统计 order_payments.payment_value 总和，列出前 10 个客户。",
     "num": 1, "sql": "SELECT c.customer_unique_id AS 客户ID, ROUND(SUM(p.payment_value), 2) AS 支付金额 FROM orders o JOIN customers c USING(customer_id) JOIN order_payments p USING(order_id) GROUP BY 1 ORDER BY 支付金额 DESC LIMIT 10", "label": 0},
    {"id": "avg_review_score", "kind": "scalar", "question": "order_reviews.review_score 的平均值是多少？",
     "sql": "SELECT ROUND(AVG(review_score), 4) AS 平均评分 FROM order_reviews", "tol": 0.005},
    {"id": "rows_monthly_2018_orders", "kind": "rows", "question": "2018 年各月 orders 的订单数是多少？",
     "sql": "SELECT DATE_TRUNC('month', order_purchase_timestamp) AS 月份, COUNT(*) AS 订单数 FROM orders WHERE order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND order_purchase_timestamp < TIMESTAMP '2019-01-01' GROUP BY 1 ORDER BY 1", "rows": 10},
    {"id": "top_states_2018_payment", "kind": "top", "question": "2018 年按 customer_state 统计 order_payments.payment_value 总和，列出前 5 个州。",
     "num": 1, "sql": "SELECT c.customer_state AS 州, ROUND(SUM(p.payment_value), 2) AS 支付金额 FROM orders o JOIN customers c USING(customer_id) JOIN order_payments p USING(order_id) WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2019-01-01' GROUP BY 1 ORDER BY 支付金额 DESC LIMIT 5", "label": 0},
    {"id": "scalar_2018_orders", "kind": "scalar", "question": "2018 年 orders 表的订单数是多少？",
     "sql": "SELECT COUNT(*) AS 订单数 FROM orders WHERE order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND order_purchase_timestamp < TIMESTAMP '2019-01-01'", "tol": 0.005},
    {"id": "scalar_avg_freight", "kind": "scalar", "question": "order_items.freight_value 的平均值是多少？",
     "sql": "SELECT ROUND(AVG(freight_value), 4) AS 平均运费 FROM order_items", "tol": 0.01},
    {"id": "scalar_distinct_sellers", "kind": "scalar", "question": "order_items 表中有多少个不同卖家？",
     "sql": "SELECT COUNT(DISTINCT seller_id) AS 卖家数 FROM order_items", "tol": 0.005},
    {"id": "rows_seller_state", "kind": "rows", "question": "sellers 表各 seller_state 的卖家数是多少？",
     "sql": "SELECT seller_state AS 卖家州, COUNT(*) AS 卖家数 FROM sellers GROUP BY 1 ORDER BY 卖家数 DESC", "rows": 23},
    {"id": "rows_review_score", "kind": "rows", "question": "order_reviews 表各 review_score 的评价数是多少？",
     "sql": "SELECT review_score AS 评价分, COUNT(*) AS 评价数 FROM order_reviews GROUP BY 1 ORDER BY 评价分", "rows": 5},
    {"id": "rows_quarter_2018", "kind": "rows", "question": "2018 年各季度的 orders 订单数是多少？",
     "sql": "SELECT DATE_TRUNC('quarter', order_purchase_timestamp) AS 季度, COUNT(*) AS 订单数 FROM orders WHERE order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND order_purchase_timestamp < TIMESTAMP '2019-01-01' GROUP BY 1 ORDER BY 1", "rows": 4},
    {"id": "top_products_items", "kind": "top", "question": "按 order_items 行数统计，列出前 10 个 product_id。",
     "num": 1, "sql": "SELECT product_id AS 商品ID, COUNT(*) AS 商品行数 FROM order_items GROUP BY 1 ORDER BY 商品行数 DESC LIMIT 10", "label": 0},
    {"id": "top_customers_orders", "kind": "top", "question": "按客户统计订单数，列出订单数最多的前 10 个 customer_unique_id。",
     "num": 1, "sql": "SELECT c.customer_unique_id AS 客户ID, COUNT(DISTINCT o.order_id) AS 订单数 FROM orders o JOIN customers c USING(customer_id) GROUP BY 1 ORDER BY 订单数 DESC LIMIT 10", "label": 0},
    {"id": "top_categories_freight", "kind": "top", "question": "按品类统计 order_items.freight_value 总和，列出前 10 个品类。",
     "num": 1, "sql": "SELECT p.product_category_name AS 品类, ROUND(SUM(oi.freight_value), 2) AS 运费总额 FROM order_items oi JOIN products p USING(product_id) GROUP BY 1 ORDER BY 运费总额 DESC LIMIT 10", "label": 0},
    {"id": "top_seller_states", "kind": "top", "question": "按 seller_state 统计卖家数，列出前 5 个州。",
     "num": 1, "sql": "SELECT seller_state AS 卖家州, COUNT(*) AS 卖家数 FROM sellers GROUP BY 1 ORDER BY 卖家数 DESC LIMIT 5", "label": 0},
]


def number(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.replace(",", "").replace("%", "").strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


def norm_percent(value: float, expected: float) -> float:
    if expected and abs(expected) <= 1 and abs(value / expected - 100) < 1:
        return value / 100
    return value


def api_ask(question: str) -> Dict[str, Any]:
    body = json.dumps({
        "question": question,
        "strict_schema": STRICT_SCHEMA,
        "skip_cache": True,
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check(case: Dict[str, Any], ref_rows: List[tuple], answer: Dict[str, Any]) -> tuple[bool, str]:
    rows = answer.get("rows") or []
    if answer.get("status") != "ok":
        return False, f"接口失败：{answer.get('error', '')}"
    if case["kind"] == "rows":
        return (len(rows) == case["rows"], f"返回 {len(rows)} 行，期望 {case['rows']} 行")
    if not rows:
        return False, "没有返回行"
    first = ref_rows[0]
    exp_nums = [number(x) for x in first if number(x) is not None]
    if not exp_nums:
        return False, "参考结果没有数值"
    idx = case.get("num")
    expected = number(first[idx]) if idx is not None and idx < len(first) else None
    if expected is None:
        expected = exp_nums[0]

    if case["kind"] == "top":
        label = str(first[case["label"]]).lower()
        target = next((r for r in rows if any(label in str(v).lower() for v in r.values())), rows[0])
        vals = [number(v) for v in target.values() if number(v) is not None]
        if not vals:
            return False, "答案没有数值"
        tol = max(abs(expected) * case.get("tol", 0.005), 0.01)
        got = next((norm_percent(v, expected) for v in vals if abs(norm_percent(v, expected) - expected) <= tol), vals[0])
        ok = abs(got - expected) <= tol
        return ok, f"期望 {label} / {expected:.4f}，实际 {target} / {got:.4f}"

    vals = [number(v) for v in rows[0].values() if number(v) is not None]
    if not vals:
        return False, "答案没有数值"
    tol = max(abs(expected) * case["tol"], 0.01)
    got = next((norm_percent(v, expected) for v in vals if abs(norm_percent(v, expected) - expected) <= tol), vals[0])
    ok = abs(got - expected) <= tol
    return ok, f"期望 {expected:.4f}，实际 {got:.4f}"


FAILURE_TYPES = ["选错表", "口径错", "聚合错", "时间范围错", "语法或执行失败"]


def classify_failure(case: Dict[str, Any], answer: Dict[str, Any], detail: str) -> str:
    """按固定五类归类；只用于评测报告，不影响打分。"""
    text = f"{detail} {answer.get('error', '')}".lower()
    rows = answer.get("rows") or []
    # 标量题返回多行，属于聚合粒度/结果形态错误，不是口径缺失。
    if case.get("kind") == "scalar" and len(rows) != 1:
        return "聚合错"
    if "答案没有数值" in detail:
        return "聚合错"
    if any(k in text for k in ("binder error", "parser error", "syntax", "ambiguous")):
        return "语法或执行失败"
    if any(k in text for k in ("does not exist", "no such table", "not found")):
        return "选错表"
    if any(k in text for k in ("时间", "月份", "日期", "行，期望")):
        return "时间范围错"
    if any(k in text for k in ("count", "avg", "sum", "聚合")):
        return "聚合错"
    return "口径错"


def smoke_check(db_path: str | None = None) -> List[Dict[str, Any]]:
    """建库后逐条试运行参考 SQL，先定位表名/语法问题，不调用 API。"""
    path = db_path or DB
    db = duckdb.connect(path, read_only=True)
    errors: List[Dict[str, Any]] = []
    try:
        for case in CASES:
            try:
                db.execute(case["sql"]).fetchall()
                print(f"[SMOKE PASS] {case['id']}")
            except Exception as exc:
                errors.append({"id": case["id"], "question": case["question"], "error": str(exc)})
                print(f"[SMOKE FAIL] {case['id']}: {case['question']} -> {exc}")
    finally:
        db.close()
    print(f"smoke: {len(CASES) - len(errors)}/{len(CASES)} passed")
    return errors


def main() -> None:
    smoke_errors = smoke_check(DB)
    if smoke_errors:
        print("参考 SQL 冒烟检查失败，停止评测：")
        for item in smoke_errors:
            print(f"  - {item['id']}: {item['error']}")
        raise SystemExit(1)
    db = duckdb.connect(DB, read_only=True)
    passed = 0
    failed: List[str] = []
    failure_categories = {name: 0 for name in FAILURE_TYPES}
    results = []
    for i, case in enumerate(CASES, 1):
        t0 = time.time()
        ref_rows = db.execute(case["sql"]).fetchall()
        try:
            answer = api_ask(case["question"])
            ok, detail = check(case, ref_rows, answer)
        except Exception as exc:
            answer, ok, detail = {}, False, f"请求异常：{exc}"
        elapsed = time.time() - t0
        category = ""
        if ok:
            passed += 1
        else:
            failed.append(case["id"])
            category = classify_failure(case, answer, detail)
            failure_categories[category] += 1
        results.append({
            "id": case["id"], "question": case["question"], "ok": ok,
            "detail": detail, "elapsed": round(elapsed, 2),
            "failure_category": category,
            "sql": (answer.get("sql") or "")[:500],
        })
        print(f"[{'PASS' if ok else 'FAIL'}] {i:02d} {case['id']}: {detail}  ({elapsed:.1f}s)")
    print("\n" + "=" * 60)
    print(f"通过 {passed}/{len(CASES)}")
    if failed:
        print("失败：" + "、".join(failed))
    print(json.dumps({
        "passed": passed, "total": len(CASES), "failed": failed,
        "failure_categories": failure_categories, "results": results,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
