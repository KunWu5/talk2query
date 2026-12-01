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


def test_analyze_zip_relationships():
    import io
    import zipfile
    from backend.import_profile import save_upload_bytes

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("customers.csv", "customer_id,city\nC1,杭州\nC2,上海\n")
        z.writestr(
            "orders.csv",
            "order_id,customer_id,amount,order_date\n"
            "O1,C1,100,2024-01-01\nO2,C2,230.5,2024-01-02\n",
        )
    meta = save_upload_bytes("mini.zip", buf.getvalue())
    assert meta["kind"] == "multi"
    assert [t["table_name"] for t in meta["tables"]] == ["customers", "orders"]
    rels = {(r["left"], r["right"], r["column"]) for r in meta["relationships"]}
    assert ("customers", "orders", "customer_id") in rels
    assert meta["draft"]["tables"][0]["name"] == "orders"
