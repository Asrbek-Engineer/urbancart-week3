"""T3: parse the POS values. Every function raises ValueError for a value it can't accept."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tashkent")

DAY_START_HOUR = 4                                    # a business day starts at 04:00

NUMBER = re.compile(r"-?\d+([.,]\d+)?", re.ASCII)
ISO_TIME = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})?", re.ASCII)
EU_TIME = re.compile(r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}", re.ASCII)


def parse_sold_at(text: str) -> dt.datetime:
    """'2026-12-05 14:40:47', '05.12.2026 14:40:47' (Tashkent), '2026-12-05T09:40:47Z',
    '2026-12-05T14:40:47+05:00'  ->  timezone-aware datetime in Asia/Tashkent."""
    text = (text or "").strip()
    if ISO_TIME.fullmatch(text):
        ts = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    elif EU_TIME.fullmatch(text):
        ts = dt.datetime.strptime(text, "%d.%m.%Y %H:%M:%S")
    else:
        raise ValueError(f"bad timestamp: {text!r}")

    if ts.tzinfo is None:
        return ts.replace(tzinfo=TZ)                  # no offset: it already is Tashkent time
    return ts.astimezone(TZ)                          # an offset: convert to Tashkent time


def business_date_of(ts: dt.datetime) -> dt.date:
    """The business day of a timestamp: it runs from 04:00 to 03:59:59 next day, Tashkent time."""
    local = ts.astimezone(TZ)
    shifted = local - dt.timedelta(hours=DAY_START_HOUR)
    return shifted.date()


def parse_decimal(text: str) -> Decimal:
    """'12500' -> 12500, '0,848' -> 0.848, '-2' -> -2. Anything else -> ValueError."""
    if text is None or not NUMBER.fullmatch(text):
        raise ValueError(f"not a number: {text!r}")
    return Decimal(text.replace(",", "."))


def parse_qty(text: str, unit: str) -> Decimal:
    """Not 0; a whole number when unit == 'pcs'. Negative = refund."""
    qty = parse_decimal(text)
    if qty == 0:
        raise ValueError("qty is 0")
    if unit == "pcs" and qty != qty.to_integral_value():
        raise ValueError(f"a fraction of a piece: {text!r}")
    return qty


def parse_price(text: str) -> Decimal:
    """Greater than 0."""
    price = parse_decimal(text)
    if price <= 0:
        raise ValueError(f"price must be > 0: {text!r}")
    return price


def parse_discount(text: str) -> Decimal:
    """'' -> 0, '0.15' / '0,15' / '15%' -> 0.15. Must be >= 0 and < 1."""
    if text is None or text.strip() == "":
        return Decimal("0")
    if text.endswith("%"):
        discount = parse_decimal(text[:-1]) / 100
    else:
        discount = parse_decimal(text)
    if not 0 <= discount < 1:
        raise ValueError(f"discount out of range: {text!r}")
    return discount
