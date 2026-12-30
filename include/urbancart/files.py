"""T1-T2: find the POS files of a business day and decide whether enough stores have arrived."""
from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path

# S05.csv -> store S05, version 1 | S05_v10.csv -> store S05, version 10
FILE_NAME = re.compile(r"([A-Z]+\d+)(?:_V(\d+))?\.CSV", re.ASCII)


def list_sales_files(landing_dir, business_date: dt.date) -> dict[str, Path]:
    """T1. {store_id: path} of the files that count for this business day (DATASET.md §2)."""
    folder = Path(landing_dir) / "sales" / business_date.isoformat()
    if not folder.is_dir():
        return {}

    best: dict[str, tuple[int, Path]] = {}            # store -> (version, path)
    for path in sorted(folder.iterdir()):
        match = FILE_NAME.fullmatch(path.name.upper())
        if match is None or not path.is_file():       # .part, README.txt, .DS_Store, ...
            continue
        if path.stat().st_size == 0:                  # a failed upload
            continue
        store = match.group(1)
        version = int(match.group(2) or 1)            # a number: v10 must beat v2
        if store not in best or version > best[store][0]:
            best[store] = (version, path)

    return {store: path for store, (_, path) in sorted(best.items())}


def expected_stores(landing_dir, business_date: dt.date) -> list[str]:
    """T2. Sorted ids of the stores that are open on this business day (landing/stores.csv)."""
    expected = []
    with open(Path(landing_dir) / "stores.csv", newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            opened_on = dt.date.fromisoformat(row["opened_on"].strip())
            closed_text = (row["closed_on"] or "").strip()
            closed_on = dt.date.fromisoformat(closed_text) if closed_text else None
            # closed_on is the first day the store is closed, so that day itself doesn't count
            if opened_on <= business_date and (closed_on is None or business_date < closed_on):
                expected.append(row["store_id"].strip().upper())
    return sorted(expected)


def sales_ready(landing_dir, business_date: dt.date, min_share: float) -> bool:
    """T2. True when files from at least `min_share` of the expected stores have arrived."""
    expected = expected_stores(landing_dir, business_date)
    if not expected:
        return True
    found = list_sales_files(landing_dir, business_date)
    arrived = [store for store in expected if store in found]
    return len(arrived) / len(expected) >= min_share
