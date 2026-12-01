import csv

from backend.import_profile import analyze


def test_analyze_csv_types(tmp_path):
    p = tmp_path / "orders.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["订单编号", "城市", "金额", "下单日期"])
        w.writerow(["A001", "杭州", "100", "2024-01-01"])
        w.writerow(["A002", "上海", "230.5", "2024-01-02"])
    data = analyze(p, p.name)
    assert data["row_count"] == 2
    types = {c["name"]: c["type"] for c in data["columns"]}
    assert types["订单编号"] == "text"
    assert types["城市"] == "text"
    assert types["金额"] == "number"
    assert types["下单日期"] == "date"
    assert data["draft"]["tables"][0]["name"] == "orders"
    assert data["draft"]["examples"]
