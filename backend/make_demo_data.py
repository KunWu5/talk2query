#!/usr/bin/env python3
"""生成完全虚构的演示数据，并构建 DuckDB。

仓库不包含业务数据。首次运行或 Docker 构建时执行：
    python backend/make_demo_data.py

生成：
    data/riyhua_sample.xlsx
    data/riyhua.duckdb
"""
from __future__ import annotations

import argparse
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.build_db import build, load_schema  # noqa: E402


def make_rows(rows: int = 2000) -> tuple[list[list], list[list]]:
    rng = random.Random(20261129)
    categories = [("护肤品", "面膜"), ("护肤品", "眼霜"), ("护肤品", "洁面"), ("彩妆", "口红"), ("彩妆", "防晒")]
    products = []
    for i in range(1, 123):
        cat, sub = categories[i % len(categories)]
        price = round(rng.uniform(59, 399), 0)
        products.append([f"X{i:03d}", f"商品{i}", sub, cat, price])

    regions = ["东区", "南区", "北区", "西区", "西 区", ""]
    provinces = {
        "东区": ["江苏省", "浙江省", "上海市"],
        "南区": ["广东省", "福建省", "海南省"],
        "北区": ["北京市", "天津市", "河北省"],
        "西区": ["四川省", "重庆市", "云南省"],
        "西 区": ["四川省", "贵州省"],
        "": ["未知"],
    }
    cities = {
        "江苏省": ["南京市", "苏州市", "徐州市"],
        "浙江省": ["杭州市", "宁波市", "台州市"],
        "上海市": ["上海市"],
        "广东省": ["广州市", "深圳市", "佛山市"],
        "福建省": ["福州市", "厦门市"],
        "海南省": ["海口市"],
        "北京市": ["北京市"],
        "天津市": ["天津市"],
        "河北省": ["石家庄市"],
        "四川省": ["成都市", "绵阳市", "广安市"],
        "重庆市": ["重庆市"],
        "云南省": ["昆明市"],
        "贵州省": ["贵阳市"],
        "未知": [""],
    }

    sales = []
    start = date(2019, 1, 1)
    for i in range(1, rows + 1):
        region = rng.choices(regions, weights=[35, 28, 20, 12, 4, 1], k=1)[0]
        province = rng.choice(provinces[region])
        city = rng.choice(cities[province])
        product = rng.choice(products)
        qty = rng.randint(1, 1800)
        price = product[4]
        amount = round(qty * price, 2)
        d = start + timedelta(days=rng.randint(0, 364))
        sales.append([
            f"ORD{i:06d}", d.isoformat(), f"CUST{rng.randint(1, 300):05d}",
            region, province, city, product[0], qty, price, amount,
        ])
    return sales, products


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--rows", type=int, default=2000)
    args = parser.parse_args()

    out_dir = args.out_dir if args.out_dir.is_absolute() else ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    xlsx = out_dir / "riyhua_sample.xlsx"
    db = out_dir / "riyhua.duckdb"

    sales, products = make_rows(args.rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "销售订单表"
    ws.append(["订单编码", "订单日期", "客户编码", "所在区域", "所在省份", "所在地市", "商品编号", "订购数量", "订购单价", "金额"])
    for row in sales:
        ws.append(row)

    ws2 = wb.create_sheet("商品信息表")
    ws2.append(["商品编号", "商品名称", "商品小类", "商品大类", "销售单价"])
    for row in products:
        ws2.append(row)
    wb.save(xlsx)

    schema = load_schema(ROOT / "backend" / "schema.yaml")
    for table in schema["tables"]:
        table["source"]["file"] = str(xlsx)
    build(schema, db)
    print(f"demo_data={xlsx}")
    print(f"demo_db={db}")


if __name__ == "__main__":
    main()
