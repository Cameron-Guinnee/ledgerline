"""Helpers shared by the ledger and portfolio code."""

import datetime as dt
import logging

import pandas as pd

# Formats tried in order when parsing a sheet's Date column. The first entry
# matches what the app writes back to the sheet, so it wins any tie.
DATE_FORMATS: tuple[str, ...] = (
    "%m/%d/%Y",   # 01/31/2024 (US, the app's default)
    "%Y-%m-%d",   # 2024-01-31 (ISO)
    "%m/%d/%y",   # 01/31/24
    "%m-%d-%Y",   # 01-31-2024
    "%Y/%m/%d",   # 2024/01/31
    "%d/%m/%Y",   # 31/01/2024 (day first)
    "%b %d, %Y",  # Jan 31, 2024
    "%B %d, %Y",  # January 31, 2024
)


def parse_dates(values: pd.Series) -> pd.Series:
    """
    Parse a column of sheet dates without assuming a single format.

    Every format in DATE_FORMATS is tried and the one that parses the most
    values is used, so a sheet written as 2024-01-31 works the same as one
    written as 01/31/2024. Values that already are dates pass through.
    Anything that cannot be parsed becomes NaT, so callers can drop or report
    those rows instead of the whole page crashing.
    """
    if pd.api.types.is_datetime64_any_dtype(values):
        return values

    text = values.astype("string").str.strip()
    non_empty = text.notna() & (text != "")
    if not non_empty.any():
        return pd.to_datetime(pd.Series(pd.NaT, index=values.index))

    best: pd.Series | None = None
    best_count = -1
    for fmt in DATE_FORMATS:
        parsed = pd.to_datetime(text, format=fmt, errors="coerce")
        count = int(parsed.notna().sum())
        if count > best_count:
            best, best_count = parsed, count
        if count == int(non_empty.sum()):
            break

    if best_count < int(non_empty.sum()):
        # Mixed formats in one column: fill the gaps value by value.
        fallback = pd.to_datetime(text, format="mixed", errors="coerce")
        best = best.fillna(fallback)

    unparsed = int((non_empty & best.isna()).sum())
    if unparsed:
        logging.warning("%d date value(s) could not be parsed", unparsed)
    return best


def parse_timestamp(value) -> pd.Timestamp | None:
    """
    Turn one date-like value into a tz-naive, midnight-normalized Timestamp.

    Accepts Unix epoch seconds (what yfinance's ``info["exDividendDate"]``
    returns), epoch milliseconds, ISO strings, ``datetime``/``date`` objects
    and Timestamps. Returns None for empty or unparseable input instead of
    raising.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    try:
        if isinstance(value, (int, float)):
            # Epoch seconds are ~1e9 today; milliseconds are ~1e12.
            unit = "ms" if abs(value) >= 1e11 else "s"
            ts = pd.Timestamp(value, unit=unit)
        elif isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            if stripped.lstrip("-").isdigit():
                return parse_timestamp(int(stripped))
            ts = pd.Timestamp(stripped)
        elif isinstance(value, (dt.datetime, dt.date, pd.Timestamp)):
            ts = pd.Timestamp(value)
        else:
            return None
    except (ValueError, TypeError, OverflowError):
        return None

    if ts is pd.NaT:
        return None
    if ts.tzinfo is not None:
        ts = ts.tz_convert(None)
    return ts.normalize()
