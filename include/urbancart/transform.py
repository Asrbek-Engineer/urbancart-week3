"""T4: read one POS file into valid rows and rejects."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import parsing


@dataclass
class Batch:
    """The result of reading one POS file (given: don't change it)."""
    file_name: str
    rows: list[dict] = field(default_factory=list)       # valid, de-duplicated lines
    rejects: list[tuple[int, str]] = field(default_factory=list)   # (line_number, reason)
    rows_read: int = 0
    duplicates: int = 0


def load_catalog(landing_dir) -> dict[str, str]:
    """sku -> unit ('pcs' or 'kg'). Given."""
    with open(Path(landing_dir) / "catalog" / "products.csv", newline="", encoding="utf-8") as f:
        return {r["sku"].strip().upper(): r["unit"].strip() for r in csv.DictReader(f)}


def parse_row(row: dict, business_date: dt.date, catalog: dict[str, str]) -> tuple[dict | None, str | None]:
    """Check one line in the order of DATASET.md. Returns (values, None) or (None, reason)."""
    try:
        sold_at = parsing.parse_sold_at(row["sold_at"])
    except ValueError:
        return None, "BAD_TIMESTAMP"

    if parsing.business_date_of(sold_at) != business_date:
        return None, "WRONG_DATE"

    sku = "".join(row["sku"].split()).upper()             # ' sku-10035 ' -> 'SKU-10035'
    if sku not in catalog:
        return None, "UNKNOWN_SKU"

    try:
        qty = parsing.parse_qty(row["qty"], catalog[sku])
    except ValueError:
        return None, "BAD_QTY"

    try:
        unit_price = parsing.parse_price(row["unit_price"])
    except ValueError:
        return None, "BAD_PRICE"

    try:
        discount = parsing.parse_discount(row["discount"])
    except ValueError:
        return None, "BAD_DISCOUNT"

    amount = (qty * unit_price * (1 - discount)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return {
        "receipt_id": row["receipt_id"].strip(),
        "line_no": int(row["line_no"]),
        "sold_at": sold_at,
        "sku": sku,
        "qty": qty,
        "unit_price": unit_price,
        "discount": discount,
        "amount": amount,
        "payment": row["payment"].strip().upper(),
    }, None


def read_sales_file(path, business_date: dt.date, catalog: dict[str, str]) -> Batch:
    """T4. Read one POS file: valid de-duplicated rows, rejects with line numbers (DATASET.md §2)."""
    path = Path(path)
    batch = Batch(file_name=path.name)
    seen: set[tuple[str, int]] = set()                    # (receipt_id, line_no) already kept

    with open(path, newline="", encoding="utf-8-sig") as f:
        delimiter = ";" if ";" in f.readline() else ","
        f.seek(0)
        # restval: a missing column at the end of a short line becomes ""
        reader = csv.DictReader(f, delimiter=delimiter, restval="")
        for row in reader:
            batch.rows_read += 1
            values, reason = parse_row(row, business_date, catalog)
            if reason is not None:
                batch.rejects.append((reader.line_num, reason))   # the header is line 1
                continue
            key = (values["receipt_id"], values["line_no"])
            if key in seen:
                batch.duplicates += 1
                continue
            seen.add(key)
            batch.rows.append(values)
    return batch
