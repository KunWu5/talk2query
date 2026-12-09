"""问题与当前 schema 的字段存在性检查，避免模型把不存在的问题换成别的维度。"""
from __future__ import annotations

from typing import Dict, List, Optional

from .schema_loader import get_schema


# 业务概念 -> 当前 schema 中至少需要存在的一个字段。
# 只拦截明确的业务概念，避免把普通中文问题误判为缺字段。
CONCEPTS: List[Dict] = [
    {
        "name": "支付方式",
        "aliases": ["支付方式", "支付类型", "payment_type", "payment method"],
        "columns": ["payment_type", "payment_method", "payment_type_name"],
    },
    {
        "name": "支付笔数",
        "aliases": ["支付笔数", "支付次数", "payment_count"],
        "columns": ["payment_type", "payment_id", "payment_sequential"],
    },
    {
        "name": "支付金额",
        "aliases": ["支付金额", "支付总额", "payment_value", "payment amount"],
        "columns": ["payment_value", "payment_amount"],
    },
    {
        "name": "商品品类",
        "aliases": ["商品品类", "品类", "category"],
        "columns": ["product_category_name", "product_category", "category"],
    },
    {
        "name": "卖家",
        "aliases": ["卖家", "商家", "seller"],
        "columns": ["seller_id", "seller"],
    },
    {
        "name": "评价",
        "aliases": ["评价", "评分", "review"],
        "columns": ["review_score", "review_id"],
    },
    {
        "name": "退货",
        "aliases": ["退货率", "退货数量", "退货金额", "return_rate"],
        "columns": ["quantity", "return_quantity", "return_amount"],
    },
]


def _schema_columns(schema: Dict) -> set[str]:
    out = set()
    for table in schema.get("tables", []):
        for col in table.get("columns", []):
            name = str(col.get("name", "")).strip().lower()
            if name:
                out.add(name)
    return out


def check_question(question: str, schema: Optional[Dict] = None) -> Optional[Dict]:
    """返回缺失字段说明；没有问题则返回 None。"""
    schema = schema or get_schema()
    columns = _schema_columns(schema)
    q = str(question or "").lower()
    for concept in CONCEPTS:
        if not any(alias.lower() in q for alias in concept["aliases"]):
            continue
        required = [c.lower() for c in concept["columns"]]
        if any(col in columns for col in required):
            continue
        available = sorted(columns)
        preview = "、".join(available[:12])
        return {
            "concept": concept["name"],
            "required_any": required,
            "message": (
                f"当前数据源没有“{concept['name']}”所需字段，无法回答这个问题。"
                f"缺少字段：{required[0]}。可用字段：{preview}"
                + ("…" if len(available) > 12 else "")
            ),
        }
    return None
