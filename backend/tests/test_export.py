import csv
import io

import pytest

from backend.export import csv_stream, prepare_export


def test_export_full_rows():
    sql, count = prepare_export("SELECT * FROM sales_orders")
    assert count == 2000
    raw = b"".join(csv_stream(sql, count, "测试"))
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert len(rows) == 2001
    assert rows[0][0] == "订单编码"
    assert rows[1][0]


def test_export_empty_result():
    sql, count = prepare_export("SELECT * FROM sales_orders WHERE 1=0")
    assert count == 0
    raw = b"".join(csv_stream(sql, count, "空结果"))
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert len(rows) == 1
    assert rows[0]


def test_export_rejects_write_and_unknown_table():
    with pytest.raises(ValueError):
        prepare_export("DELETE FROM sales_orders")
    with pytest.raises(ValueError):
        prepare_export("SELECT * FROM secret_table")
