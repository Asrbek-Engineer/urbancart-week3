"""My own tests: small made-up files that check the rules of DATASET.md one by one.

    PYTHONPATH=include pytest -q
The database tests need URBANCART_TEST_DSN (they wipe the `urbancart` schema), see test_examples.py.
"""
import datetime as dt
import os
from decimal import Decimal

import pytest

from urbancart import files, parsing, report, transform, warehouse

DAY = dt.date(2026, 12, 5)
CATALOG = {"SKU-1": "pcs", "SKU-2": "kg"}
HEADER = "receipt_id,line_no,sold_at,sku,qty,unit_price,discount,payment\n"


def make_landing(tmp_path, names, stores="S01,A,T,2025-01-01,\n"):
    folder = tmp_path / "sales" / DAY.isoformat()
    folder.mkdir(parents=True)
    for name, text in names.items():
        (folder / name).write_text(text, encoding="utf-8")
    (tmp_path / "stores.csv").write_text("store_id,name,city,opened_on,closed_on\n" + stores, encoding="utf-8")
    return tmp_path


def read(tmp_path, text, name="S01.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return transform.read_sales_file(path, DAY, CATALOG)


# ---------------------------------------------------------------- T1-T2
def test_file_names(tmp_path):
    landing = make_landing(tmp_path, {
        "S01.csv": "x", "S01_v2.csv": "x",
        "S02.csv.part": "x",
        "s03.csv": "x",
        "S04.csv": "",
        "S05_v2.csv": "x", "S05_v10.csv": "x",
        "S06.csv": "x", "S06_v2.csv": "",
        "README.txt": "x", ".DS_Store": "x",
    })
    found = {store: path.name for store, path in files.list_sales_files(landing, DAY).items()}
    assert found == {"S01": "S01_v2.csv", "S03": "s03.csv", "S05": "S05_v10.csv", "S06": "S06.csv"}
    assert files.list_sales_files(landing, dt.date(2030, 1, 1)) == {}


def test_open_and_closed_stores(tmp_path):
    landing = make_landing(tmp_path, {"S01.csv": "x", "S09.csv": "x"}, stores=(
        "S03,C,T,2026-12-06,\n"               # opens tomorrow
        "S02,B,T,2026-12-05,\n"               # opens today
        "S09,D,T,2025-01-01,2026-12-05\n"     # today is the first closed day
        "S01,A,T,2025-01-01,2026-12-06\n"))   # today is the last open day
    assert files.expected_stores(landing, DAY) == ["S01", "S02"]
    assert files.sales_ready(landing, DAY, 0.5) is True       # S01 of S01, S02; S09 doesn't count
    assert files.sales_ready(landing, DAY, 0.51) is False
    assert files.sales_ready(landing, dt.date(2020, 1, 1), 1.0) is True


# ---------------------------------------------------------------- T3
@pytest.mark.parametrize("text", ["", "abc", "-", "1 000", "1,000.5", "1.", ".5", "+3", "1e3", " 5", "--2", "٣", None])
def test_not_a_number(text):
    with pytest.raises(ValueError):
        parsing.parse_decimal(text)


@pytest.mark.parametrize("text", ["", "2026-12-05", "2026-13-05 10:00:00", "31.02.2026 10:00:00",
                                  "2026-12-05 25:00:00", "05/12/2026 10:00:00", None])
def test_bad_timestamp(text):
    with pytest.raises(ValueError):
        parsing.parse_sold_at(text)


def test_offsets_become_tashkent_time():
    ts = parsing.parse_sold_at("2026-12-05T23:30:00Z")        # 04:30 on 6 December in Tashkent
    assert ts.isoformat() == "2026-12-06T04:30:00+05:00"
    assert parsing.business_date_of(ts) == dt.date(2026, 12, 6)
    utc = dt.datetime(2026, 12, 5, 22, 59, 59, tzinfo=dt.timezone.utc)
    assert parsing.business_date_of(utc) == DAY


@pytest.mark.parametrize("text", ["1", "1.5", "-0.1", "120%", "100%", "-5%", "%", "abc", "15 %"])
def test_bad_discount(text):
    with pytest.raises(ValueError):
        parsing.parse_discount(text)


def test_good_values():
    assert parsing.parse_discount("0,15") == parsing.parse_discount("15%") == Decimal("0.15")
    assert parsing.parse_qty("-2", "pcs") == -2
    assert parsing.parse_qty("0,848", "kg") == Decimal("0.848")


# ---------------------------------------------------------------- T4
def test_reject_reasons_line_numbers_and_duplicates(tmp_path):
    batch = read(tmp_path, HEADER + (
        "R1,1,2026-12-05 10:00:00, sku - 1 ,2,1000,15%,cash\n"         # line 2: valid
        "R1,1,2026-12-05 10:00:00,SKU-1,2,1000,15%,cash\n"             # line 3: duplicate
        "R2,1,nope,XXX,0,0,9,cash\n"                                   # line 4: only the first reason
        "R3,1,2026-12-05 03:59:59,SKU-1,1,10,,cash\n"                  # line 5: belongs to 4 December
        "R4,1,2026-12-05 10:00:00,SKU-9,1,10,,cash\n"
        "R5,1,2026-12-05 10:00:00,SKU-1,1.5,10,,cash\n"
        "R6,1,2026-12-05 10:00:00,SKU-1,1,0,,cash\n"
        "R7,1,2026-12-05 10:00:00,SKU-1,1,10,1.5,cash\n"
        "R7,1,2026-12-06 03:59:59,SKU-2,-0.5,0.33,,Card\n"))           # valid: the first R7 was a reject
    assert batch.rejects == [(4, "BAD_TIMESTAMP"), (5, "WRONG_DATE"), (6, "UNKNOWN_SKU"),
                             (7, "BAD_QTY"), (8, "BAD_PRICE"), (9, "BAD_DISCOUNT")]
    assert (batch.rows_read, len(batch.rows), batch.duplicates) == (9, 2, 1)
    assert batch.rows[0]["amount"] == Decimal("1700.00")
    assert batch.rows[1]["amount"] == Decimal("-0.17")                 # -0.165, half up
    assert batch.rows[1]["payment"] == "CARD"


def test_columns_are_found_by_name(tmp_path):
    batch = read(tmp_path, "cashier_id;payment;discount;unit_price;qty;sku;sold_at;line_no;receipt_id\n"
                           "7;card;0,1;100,50;0,5;SKU-2;05.12.2026 10:00:00;3;R1\n")
    assert batch.rejects == []
    assert batch.rows[0]["line_no"] == 3
    assert batch.rows[0]["amount"] == Decimal("45.23")                 # 45.225, half up


def test_header_only(tmp_path):
    batch = read(tmp_path, HEADER)
    assert (batch.rows_read, batch.rows, batch.rejects) == (0, [], [])


# ---------------------------------------------------------------- T5-T7 (need a database)
DSN = os.environ.get("URBANCART_TEST_DSN")
needs_db = pytest.mark.skipif(not DSN, reason="set URBANCART_TEST_DSN to run the database tests")


@pytest.fixture
def conn():
    import psycopg2
    conn = psycopg2.connect(DSN)
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS urbancart CASCADE")
    conn.commit()
    warehouse.create_tables(conn)
    yield conn
    conn.close()


def query(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


GOOD = HEADER + ("R1,1,2026-12-05 10:00:00,SKU-1,2,100,,cash\n"
                 "R1,2,2026-12-05 10:00:00,SKU-2,0.5,100,,cash\n"
                 "R1R,1,2026-12-05 11:00:00,SKU-1,-1,100,,cash\n")


@needs_db
def test_reload_with_other_batches(conn, tmp_path):
    s01, s02 = read(tmp_path, GOOD), read(tmp_path, GOOD, "S02.csv")
    empty = read(tmp_path, HEADER, "S03.csv")
    warehouse.load_sales(conn, DAY, {"S01": s01, "S02": s02})
    warehouse.load_sales(conn, DAY, {"S01": s01, "S03": empty})        # S02 must disappear
    assert query(conn, "SELECT store_id, count(*) FROM urbancart.sales_lines GROUP BY 1") == [("S01", 3)]

    warehouse.build_daily_summary(conn, DAY)
    warehouse.build_daily_summary(conn, DAY)
    rows = query(conn, """SELECT store_id, receipts, items, gross_amount, refunds_amount, net_amount
                          FROM urbancart.daily_store_sales ORDER BY 1""")
    assert rows == [("S01", 1, Decimal("2.5"), 250, 100, 150), ("S03", 0, 0, 0, 0, 0)]


@needs_db
def test_error_keeps_the_previous_state(conn, tmp_path):
    batch = read(tmp_path, GOOD)
    warehouse.load_sales(conn, DAY, {"S01": batch})
    broken = read(tmp_path, GOOD, "S02.csv")
    broken.rows.append(broken.rows[0])                                 # breaks the primary key
    with pytest.raises(Exception):
        warehouse.load_sales(conn, DAY, {"S02": broken})
    assert query(conn, "SELECT store_id FROM urbancart.load_audit") == [("S01",)]


@needs_db
def test_quality_and_report(conn, tmp_path):
    assert warehouse.check_quality(conn, DAY, 0.05) == ["NO_DATA"]
    bad = read(tmp_path, GOOD + "R9,1,nope,SKU-1,1,1,,cash\n", "S02_v2.csv")
    warehouse.load_sales(conn, DAY, {"S02": bad, "S01": read(tmp_path, GOOD), "S03": read(tmp_path, HEADER, "S03.csv")})
    assert warehouse.check_quality(conn, DAY, 0.05) == ["HIGH_REJECTS:S02"]
    assert warehouse.check_quality(conn, DAY, 0.25) == []              # exactly the maximum is fine

    warehouse.build_daily_summary(conn, DAY)
    result = report.build_report(conn, DAY, ["S04", "S03", "S02", "S01"],
                                 {"S01": tmp_path / "S01.csv", "S09": tmp_path / "S09.csv"})
    assert result == {
        "business_date": "2026-12-05",
        "expected_stores": ["S01", "S02", "S03", "S04"],
        "loaded_stores": ["S01", "S02", "S03"],
        "missing_stores": ["S04"],
        "ignored_files": ["S09.csv"],
        "rows_loaded": 6, "rows_rejected": 1, "duplicates": 0,
        "rejects_by_reason": {"BAD_TIMESTAMP": 1},
        "net_amount": "300.00",
    }
