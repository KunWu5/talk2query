#!/usr/bin/env python3
"""生成评测集 questions.json：60 个自然语言问题 + 标准 SQL。"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "questions.json"

GROUPS = [
    ("region_sales", [
        "按区域统计销售额，从高到低排列",
        "各区域的销售额分别是多少",
        "统计东区南区北区西区的销售额",
        "区域销售额排名",
        "按大区汇总销售额",
    ], 'SELECT REPLACE("所在区域", \' \', \'\') AS 区域, SUM("金额") AS 销售额 FROM sales_orders GROUP BY REPLACE("所在区域", \' \', \'\') ORDER BY 销售额 DESC'),
    ("province_top10", [
        "各省份的销售额和订单数 TOP 10",
        "销售额最高的10个省份",
        "按省份统计销售额排名前10",
        "省份销售额前十名",
        "各省销售额和订单量排行",
    ], 'SELECT "所在省份" AS 省份, SUM("金额") AS 销售额, COUNT(DISTINCT "订单编码") AS 订单数 FROM sales_orders GROUP BY "所在省份" ORDER BY 销售额 DESC LIMIT 10'),
    ("city_top10", [
        "各地市的销售额 TOP 10",
        "销售额最高的10个城市",
        "按所在地市统计销售额前10",
        "城市销售额排行前十",
        "各地市金额汇总排名",
    ], 'SELECT "所在地市" AS 地市, SUM("金额") AS 销售额 FROM sales_orders GROUP BY "所在地市" ORDER BY 销售额 DESC LIMIT 10'),
    ("product_top10", [
        "销售额最高的 10 个商品",
        "商品销售额 TOP 10",
        "哪些商品销售额最高，前十名",
        "按商品统计销售额并取前10",
        "商品销售排行前十",
    ], 'SELECT p."商品名称" AS 商品名称, p."商品小类" AS 商品小类, p."商品大类" AS 商品大类, SUM(s."金额") AS 销售额 FROM sales_orders s JOIN products p ON s."商品编号" = p."商品编号" GROUP BY p."商品名称", p."商品小类", p."商品大类" ORDER BY 销售额 DESC LIMIT 10'),
    ("category_compare", [
        "护肤品和彩妆的销售额对比",
        "按商品大类统计销售额",
        "各大类的销售额是多少",
        "护肤品和彩妆哪个销售额高",
        "商品大类销售额汇总",
    ], 'SELECT p."商品大类" AS 商品大类, SUM(s."金额") AS 销售额 FROM sales_orders s JOIN products p ON s."商品编号" = p."商品编号" GROUP BY p."商品大类" ORDER BY 销售额 DESC'),
    ("monthly_sales", [
        "按月统计销售额",
        "各月份销售额趋势",
        "2019年每月销售额",
        "按月份汇总金额",
        "月度销售额变化",
    ], 'SELECT SUBSTR("订单日期",1,7) AS 月份, SUM("金额") AS 销售额 FROM sales_orders GROUP BY 月份 ORDER BY 月份'),
    ("order_customer_count", [
        "统计总订单数和客户数",
        "一共有多少订单和客户",
        "订单量与客户数",
        "订单编码和客户编码的数量",
        "汇总订单数和客户数",
    ], 'SELECT COUNT(DISTINCT "订单编码") AS 订单数, COUNT(DISTINCT "客户编码") AS 客户数 FROM sales_orders'),
    ("avg_order_value", [
        "计算客单价",
        "平均每笔订单金额",
        "客单价是多少",
        "销售额除以订单数",
        "平均订单金额",
    ], 'SELECT SUM("金额") / COUNT(DISTINCT "订单编码") AS 客单价 FROM sales_orders'),
    ("subcategory_sales", [
        "按商品小类统计销售额",
        "面膜和眼霜哪个卖得好",
        "各商品小类的销售额",
        "小类销售额排名",
        "商品小类销售汇总",
    ], 'SELECT p."商品小类" AS 商品小类, SUM(s."金额") AS 销售额 FROM sales_orders s JOIN products p ON s."商品编号" = p."商品编号" GROUP BY p."商品小类" ORDER BY 销售额 DESC'),
    ("region_orders", [
        "按区域统计订单数",
        "各区域订单量",
        "东区南区北区西区的订单数",
        "区域订单数排名",
        "按大区汇总订单数",
    ], 'SELECT REPLACE("所在区域", \' \', \'\') AS 区域, COUNT(DISTINCT "订单编码") AS 订单数 FROM sales_orders GROUP BY REPLACE("所在区域", \' \', \'\') ORDER BY 订单数 DESC'),
    ("year_2019", [
        "2019年的销售额是多少",
        "统计2019年总销售额",
        "只看2019年的金额汇总",
        "2019年销售额",
        "筛选2019年并求和金额",
    ], "SELECT SUM(\"金额\") AS 销售额 FROM sales_orders WHERE SUBSTR(\"订单日期\",1,4) = '2019'"),
    ("product_order_count", [
        "统计每个商品的订单数",
        "商品销量排行",
        "各商品卖了多少单",
        "商品订单数量前10",
        "按商品统计订单数",
    ], 'SELECT p."商品名称" AS 商品名称, p."商品小类" AS 商品小类, COUNT(DISTINCT s."订单编码") AS 订单数 FROM sales_orders s JOIN products p ON s."商品编号" = p."商品编号" GROUP BY p."商品名称", p."商品小类" ORDER BY 订单数 DESC LIMIT 10'),
]


def build():
    items = []
    idx = 1
    for category, questions, sql in GROUPS:
        for q in questions:
            items.append({
                "id": f"Q{idx:03d}",
                "category": category,
                "question": q,
                "sql": sql,
            })
            idx += 1
    OUT.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(items)} questions to {OUT}")


if __name__ == "__main__":
    build()
