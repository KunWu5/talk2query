# -*- coding: utf-8 -*-
from backend.query_guard import check_question

RETAIL = {"tables": [{"columns": [
    {"name": "Invoice"}, {"name": "Quantity"}, {"name": "Price"}, {"name": "Country"},
]}]}

OLIST = {"tables": [{"columns": [
    {"name": "order_id"}, {"name": "payment_type"}, {"name": "payment_value"},
]}]}


def test_missing_payment_field_is_rejected():
    result = check_question("各支付方式的支付金额和笔数是多少？", RETAIL)
    assert result is not None
    assert result["concept"] == "支付方式"
    assert "payment_type" in result["message"]


def test_payment_question_allowed_when_field_exists():
    assert check_question("各支付方式的支付金额和笔数是多少？", OLIST) is None


def test_normal_sales_question_is_not_blocked():
    assert check_question("各州销售额排行是怎样的？", RETAIL) is None
