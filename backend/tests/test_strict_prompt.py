# -*- coding: utf-8 -*-
from backend.schema_loader import build_sql_system_prompt


def test_strict_prompt_does_not_inject_business_rules():
    strict = build_sql_system_prompt(strict=True)
    assert "必须遵守以下业务规则" not in strict
    assert "只输出 SQL" in strict


def test_normal_prompt_keeps_business_rules():
    normal = build_sql_system_prompt(strict=False)
    assert "必须遵守以下业务规则" in normal
