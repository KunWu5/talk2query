# -*- coding: utf-8 -*-
from backend.cleaning import clean_value, normalize_options, sql_expr


def test_clean_value_normalizes_text_number_date():
    opts = normalize_options(None)
    assert clean_value("  A  ", "text", opts) == "A"
    assert clean_value("  ", "text", opts) is None
    assert clean_value("￥1,234.50", "number", opts) == 1234.5
    assert clean_value(" 3 ", "integer", opts) == 3
    assert str(clean_value("2024/01/02", "date", opts)) == "2024-01-02"
    assert clean_value("", "number", opts) is None


def test_sql_expr_uses_safe_casts():
    opts = normalize_options(None)
    text = sql_expr("名称", "text", opts)
    number = sql_expr("金额", "number", opts)
    assert "TRIM" in text and "NULLIF" in text
    assert "TRY_CAST" in number and "REPLACE" in number
