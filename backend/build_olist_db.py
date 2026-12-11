#!/usr/bin/env python3
r"""从 Olist archive.zip 构建 DuckDB 数据库。

用法：
    python backend/build_olist_db.py --zip "data/archive.zip"

生成：
    data/olist.duckdb
    data/olist_csv/*.csv   # 解压后的原始 CSV，方便重复构建
"""
from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
MEMBERS = [
    "olist_customers_dataset.csv",
    "olist_geolocation_dataset.csv",
    "olist_order_items_dataset.csv",
    "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset.csv",
    "olist_orders_dataset.csv",
    "olist_products_dataset.csv",
    "olist_sellers_dataset.csv",
    "product_category_name_translation.csv",
]


def sql_str(p: Path) -> str:
    return p.as_posix().replace("'", "''")


def build(zip_path: Path, out: Path, raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    for name in MEMBERS:
        target = raw_dir / name
        if not target.exists():
            with zipfile.ZipFile(zip_path) as z:
                z.extract(name, raw_dir)

    out.parent.mkdir(parents=True, exist_ok=True)
    for p in (out, Path(str(out) + ".wal")):
        if p.exists():
            p.unlink()

    con = duckdb.connect(str(out))
    try:
        def create(table: str, select_sql: str) -> None:
            con.execute(f'CREATE OR REPLACE TABLE "{table}" AS {select_sql}')
            n = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            print(f"{table}: {n} rows")

        customers = sql_str(raw_dir / "olist_customers_dataset.csv")
        orders = sql_str(raw_dir / "olist_orders_dataset.csv")
        items = sql_str(raw_dir / "olist_order_items_dataset.csv")
        payments = sql_str(raw_dir / "olist_order_payments_dataset.csv")
        reviews = sql_str(raw_dir / "olist_order_reviews_dataset.csv")
        products = sql_str(raw_dir / "olist_products_dataset.csv")
        sellers = sql_str(raw_dir / "olist_sellers_dataset.csv")
        translation = sql_str(raw_dir / "product_category_name_translation.csv")
        geo = sql_str(raw_dir / "olist_geolocation_dataset.csv")

        create("customers", f"""
            SELECT customer_id, customer_unique_id,
                   customer_zip_code_prefix, customer_city, customer_state
            FROM read_csv_auto('{customers}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)

        create("orders", f"""
            SELECT order_id, customer_id, order_status,
                   TRY_CAST(NULLIF(order_purchase_timestamp, '') AS TIMESTAMP) AS order_purchase_timestamp,
                   TRY_CAST(NULLIF(order_approved_at, '') AS TIMESTAMP) AS order_approved_at,
                   TRY_CAST(NULLIF(order_delivered_carrier_date, '') AS TIMESTAMP) AS order_delivered_carrier_date,
                   TRY_CAST(NULLIF(order_delivered_customer_date, '') AS TIMESTAMP) AS order_delivered_customer_date,
                   TRY_CAST(NULLIF(order_estimated_delivery_date, '') AS TIMESTAMP) AS order_estimated_delivery_date
            FROM read_csv_auto('{orders}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)

        create("order_items", f"""
            SELECT order_id, TRY_CAST(order_item_id AS INTEGER) AS order_item_id,
                   product_id, seller_id,
                   TRY_CAST(NULLIF(shipping_limit_date, '') AS TIMESTAMP) AS shipping_limit_date,
                   TRY_CAST(price AS DOUBLE) AS price,
                   TRY_CAST(freight_value AS DOUBLE) AS freight_value
            FROM read_csv_auto('{items}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)

        create("order_payments", f"""
            SELECT order_id,
                   TRY_CAST(payment_sequential AS INTEGER) AS payment_sequential,
                   payment_type,
                   TRY_CAST(payment_installments AS INTEGER) AS payment_installments,
                   TRY_CAST(payment_value AS DOUBLE) AS payment_value
            FROM read_csv_auto('{payments}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)

        create("order_reviews", f"""
            SELECT review_id, order_id,
                   TRY_CAST(review_score AS INTEGER) AS review_score,
                   review_comment_title, review_comment_message,
                   TRY_CAST(NULLIF(review_creation_date, '') AS TIMESTAMP) AS review_creation_date,
                   TRY_CAST(NULLIF(review_answer_timestamp, '') AS TIMESTAMP) AS review_answer_timestamp
            FROM read_csv_auto('{reviews}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)

        create("products", f"""
            SELECT product_id, NULLIF(product_category_name, '') AS product_category_name,
                   TRY_CAST(product_name_lenght AS INTEGER) AS product_name_length,
                   TRY_CAST(product_description_lenght AS INTEGER) AS product_description_length,
                   TRY_CAST(product_photos_qty AS INTEGER) AS product_photos_qty,
                   TRY_CAST(product_weight_g AS INTEGER) AS product_weight_g,
                   TRY_CAST(product_length_cm AS INTEGER) AS product_length_cm,
                   TRY_CAST(product_height_cm AS INTEGER) AS product_height_cm,
                   TRY_CAST(product_width_cm AS INTEGER) AS product_width_cm
            FROM read_csv_auto('{products}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)

        create("sellers", f"""
            SELECT seller_id, seller_zip_code_prefix, seller_city, seller_state
            FROM read_csv_auto('{sellers}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)

        create("product_category_translation", f"""
            SELECT product_category_name, product_category_name_english
            FROM read_csv_auto('{translation}', HEADER=TRUE, ALL_VARCHAR=TRUE)
        """)
        # 兼容原始 CSV 表名；评测与 schema 使用 product_category_translation。
        con.execute(
            'CREATE OR REPLACE VIEW "product_category_name_translation" AS '
            'SELECT * FROM "product_category_translation"'
        )

        create("zip_centroids", f"""
            SELECT geolocation_zip_code_prefix AS zip_code_prefix,
                   AVG(TRY_CAST(geolocation_lat AS DOUBLE)) AS lat,
                   AVG(TRY_CAST(geolocation_lng AS DOUBLE)) AS lng,
                   COUNT(*)::BIGINT AS points
            FROM read_csv_auto('{geo}', HEADER=TRUE, ALL_VARCHAR=TRUE)
            GROUP BY 1
        """)

        con.execute("CHECKPOINT")
    finally:
        con.close()
    print(f"database={out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, default=ROOT / "data" / "archive.zip")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "olist.duckdb")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "olist_csv")
    args = parser.parse_args()

    zip_path = args.zip if args.zip.is_absolute() else ROOT / args.zip
    out = args.out if args.out.is_absolute() else ROOT / args.out
    raw_dir = args.raw_dir if args.raw_dir.is_absolute() else ROOT / args.raw_dir
    if not zip_path.exists():
        raise SystemExit(f"压缩包不存在：{zip_path}")
    build(zip_path, out, raw_dir)
