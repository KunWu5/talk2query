import pytest

from backend.executor import execute
from backend.knowledge import retrieve
from backend.schema_validate import SchemaValidationError, validate_schema
from backend.sql_guard import enforce_limit, validate_sql


def test_validate_readonly_select():
    sql = validate_sql('SELECT "所在区域", SUM("金额") FROM sales_orders GROUP BY "所在区域"')
    assert "sales_orders" in sql.lower()


def test_reject_write():
    with pytest.raises(ValueError):
        validate_sql("DELETE FROM sales_orders")


def test_reject_unknown_table():
    with pytest.raises(ValueError):
        validate_sql("SELECT * FROM secret_table")


def test_execute_sample_db():
    rows = execute('SELECT COUNT(*) AS n FROM sales_orders')
    assert rows[0]["n"] == 2000


def test_enforce_limit_caps_existing_limit():
    sql = enforce_limit('SELECT * FROM sales_orders LIMIT 9999', max_rows=10)
    assert 'LIMIT 10' in sql.upper()
    rows = execute('SELECT * FROM sales_orders LIMIT 9999', max_rows=5)
    assert len(rows) == 5


def test_rag_retrieval():
    docs = retrieve('按区域统计销售额，从高到低排列')
    titles = [d['title'] for d in docs]
    assert any('区域' in t for t in titles)
    assert any('销售额' in t for t in titles)


def test_default_schema_valid():
    validate_schema(check_db=True)


def test_invalid_schema_rejected(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        """
database:
  path: data/riyhua.duckdb
tables:
  - name: 1bad
    columns: []
""",
        encoding="utf-8",
    )
    with pytest.raises(SchemaValidationError) as exc:
        validate_schema(str(bad), check_db=False)
    assert "name" in str(exc.value)


def test_cte_alias_is_allowed():
    sql = (
        'WITH recent AS (SELECT "所在区域", SUM("金额") AS "金额" '
        'FROM sales_orders GROUP BY "所在区域") '
        'SELECT * FROM recent ORDER BY "金额" DESC'
    )
    out = validate_sql(sql)
    assert 'recent' in out.lower()
