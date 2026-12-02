"""
Data layer: the only module that knows where ledger and portfolio rows live.

Pages ask for a clean, typed DataFrame (`load_ledger`, `load_portfolio`) and
never touch gspread, URLs or file paths. Three backends sit behind the same
functions, chosen by the settings in `config.SourceConfig`:

  - service_account: a private Google Sheet via gspread (read + write)
  - public_sheet:    a Google Sheet shared by link, read as CSV (read only)
  - csv:             a local CSV file, e.g. the bundled sample data (read only)
"""

from __future__ import annotations

import csv
import io
import logging
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import gspread
import pandas as pd
import streamlit as st

from common import parse_dates
from config import SourceConfig

LEDGER_COLUMNS = ["Date", "Memo", "Category", "Owner", "Account", "Price", "Payment Method", "Shared"]
LEDGER_REQUIRED = ["Date", "Category", "Price"]

PORTFOLIO_COLUMNS = [
    "Date", "Symbol", "Asset Type", "Transaction Type",
    "Shares", "Price Per Share", "Total", "Notes",
]
PORTFOLIO_REQUIRED = ["Date", "Symbol", "Transaction Type", "Shares", "Total"]

# A header row may sit below a title or totals row; look this far down for it.
HEADER_SEARCH_ROWS = 10

CACHE_TTL_SECONDS = 10 * 60


class DataSourceError(Exception):
    """A source couldn't be read or written. The message is shown to the user."""


@dataclass
class LoadResult:
    df: pd.DataFrame
    notes: list[str] = field(default_factory=list)  # rows skipped and why


# ── Google client ──────────────────────────────────────────────────────────

@st.cache_resource(show_spinner=False)
def _gspread_client(credentials_items: tuple[tuple[str, str], ...]) -> gspread.Client:
    """One authenticated client per service account, reused across reruns."""
    return gspread.service_account_from_dict(dict(credentials_items))


def _client_for(source: SourceConfig) -> gspread.Client:
    assert source.credentials is not None
    return _gspread_client(tuple(sorted((k, str(v)) for k, v in source.credentials.items())))


def open_worksheet(source: SourceConfig) -> gspread.Worksheet:
    if source.kind != "service_account":
        raise DataSourceError("This sheet is read-only. Add service account credentials to write to it.")
    try:
        spreadsheet = _client_for(source).open_by_url(source.spreadsheet)
    except gspread.exceptions.SpreadsheetNotFound:
        email = source.credentials.get("client_email", "the service account")
        raise DataSourceError(
            f"Google says the spreadsheet doesn't exist or isn't shared with {email}. "
            "Open the sheet, click Share, and add that address as an Editor."
        ) from None
    except gspread.exceptions.APIError as exc:
        raise DataSourceError(f"Google Sheets refused the request: {_api_message(exc)}") from None
    except Exception as exc:
        raise DataSourceError(f"Couldn't sign in with the service account: {exc}") from None

    ws = source.worksheet
    try:
        if ws is None:
            return spreadsheet.get_worksheet(0)
        if isinstance(ws, int):
            sheet = spreadsheet.get_worksheet(ws)
            if sheet is None:
                raise gspread.exceptions.WorksheetNotFound(str(ws))
            return sheet
        return spreadsheet.worksheet(ws)
    except gspread.exceptions.WorksheetNotFound:
        tabs = ", ".join(f'"{w.title}"' for w in spreadsheet.worksheets())
        raise DataSourceError(f'No tab named "{ws}" in the spreadsheet. Its tabs are: {tabs}.') from None


def _api_message(exc: Exception) -> str:
    try:
        return exc.response.json()["error"]["message"]  # type: ignore[attr-defined]
    except Exception:
        return str(exc)


# ── Reading raw rows ───────────────────────────────────────────────────────

def _link_gid(link: str) -> str | None:
    """The tab id in a pasted link (…/edit#gid=123 or …?gid=123), if any."""
    parsed = urllib.parse.urlparse(link)
    for part in (parsed.fragment, parsed.query):
        gid = urllib.parse.parse_qs(part).get("gid")
        if gid and gid[0].isdigit():
            return gid[0]
    return None


def _public_csv_url(source: SourceConfig) -> str:
    """
    CSV download URL for a link-shared sheet.

    The plain export endpoint returns every cell exactly as shown, but it
    selects tabs by numeric gid. Selecting by tab name needs the gviz
    endpoint, which guesses one type per column and blanks cells that don't
    match (such as the "Date" header text in a column of dates). So: use the
    gid when the link has one, otherwise ask gviz to treat row 1 as headers so
    it doesn't type-check them.
    """
    sheet_id = source.sheet_id
    gid = _link_gid(source.spreadsheet)
    if gid is not None:
        return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"
    if isinstance(source.worksheet, str):
        query = urllib.parse.urlencode({"tqx": "out:csv", "sheet": source.worksheet, "headers": 1})
        return f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?{query}"
    if isinstance(source.worksheet, int) and source.worksheet != 0:
        raise DataSourceError(
            "For a sheet shared by link, set worksheet to the tab's name in quotes "
            '(e.g. worksheet = "Transactions") instead of a number.'
        )
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv"


def _parse_csv_text(text: str) -> list[list[str]]:
    return [row for row in csv.reader(io.StringIO(text))]


def read_rows(source: SourceConfig) -> list[list[str]]:
    """Every row of the source as strings, exactly as stored."""
    if source.kind == "csv":
        path = Path(source.csv_path)
        if not path.exists():
            raise DataSourceError(f"CSV file {source.csv_path} doesn't exist.")
        return _parse_csv_text(path.read_text(encoding="utf-8-sig"))

    if source.kind == "public_sheet":
        url = _public_csv_url(source)
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                content_type = resp.headers.get("Content-Type", "")
                body = resp.read().decode("utf-8-sig")
        except Exception as exc:
            raise DataSourceError(f"Couldn't download the sheet ({exc}).") from None
        if "text/html" in content_type or body.lstrip().startswith("<"):
            raise DataSourceError(
                'The sheet isn\'t public. In Google Sheets click Share → General access → '
                '"Anyone with the link", or add service account credentials.'
            )
        return _parse_csv_text(body)

    try:
        return open_worksheet(source).get_all_values()
    except gspread.exceptions.APIError as exc:
        raise DataSourceError(f"Google Sheets refused the request: {_api_message(exc)}") from None


def rows_to_frame(rows: list[list[str]], required: list[str]) -> pd.DataFrame:
    """
    Find the header row (the first one naming every required column, within
    the first HEADER_SEARCH_ROWS rows), and build a DataFrame from the rows
    below it. Blank rows and columns without a header are dropped.
    """
    wanted = {c.lower() for c in required}
    for i, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        names = [str(c).strip() for c in row]
        if wanted <= {n.lower() for n in names}:
            header = names
            break
    else:
        raise DataSourceError(
            "Couldn't find the header row. The sheet needs a row with these column names: "
            + ", ".join(required) + "."
        )

    width = len(header)
    body = []
    for row in rows[i + 1:]:
        row = (list(row) + [""] * width)[:width]
        if any(str(c).strip() for c in row):
            body.append(row)
    df = pd.DataFrame(body, columns=header)
    df = df.loc[:, [bool(h) for h in header]]
    df = df.loc[:, ~df.columns.duplicated()]
    # Match column names case-insensitively to the canonical spelling.
    canonical = {c.lower(): c for c in LEDGER_COLUMNS + PORTFOLIO_COLUMNS}
    return df.rename(columns=lambda c: canonical.get(c.lower(), c))


# ── Cleaning ───────────────────────────────────────────────────────────────

def parse_money(values: pd.Series) -> pd.Series:
    """'$1,234.50', '(12.00)', '1234.5' → float; blanks and junk → NaN."""
    text = values.astype("string").str.strip()
    negative = text.str.startswith("(") & text.str.endswith(")")
    cleaned = text.str.replace(r"[$,()\s]", "", regex=True)
    numbers = pd.to_numeric(cleaned, errors="coerce")
    return numbers.where(~negative.fillna(False), -numbers)


def _drop_invalid(df: pd.DataFrame, columns: list[str], notes: list[str]) -> pd.DataFrame:
    bad = df[columns].isna().any(axis=1)
    if bad.any():
        what = " or ".join(columns)
        notes.append(f"Skipped {int(bad.sum())} row(s) with a missing or unreadable {what}.")
    return df[~bad]


def clean_ledger(df: pd.DataFrame) -> LoadResult:
    notes: list[str] = []
    df = df.copy()
    for col in LEDGER_COLUMNS:
        if col not in df.columns:
            df[col] = "" if col not in ("Account",) else "Checking"
    df["Account"] = df["Account"].replace("", "Checking")
    df["Memo"] = df["Memo"].astype(str).str.strip()
    df["Category"] = df["Category"].astype(str).str.strip().replace("", pd.NA)
    df["Price"] = parse_money(df["Price"])
    df["Date"] = parse_dates(df["Date"])
    df = _drop_invalid(df, ["Date"], notes)
    df = _drop_invalid(df, ["Price"], notes)
    df = _drop_invalid(df, ["Category"], notes)
    df["Price"] = df["Price"].astype(float)
    return LoadResult(df.reset_index(drop=True), notes)


def clean_portfolio(df: pd.DataFrame) -> LoadResult:
    notes: list[str] = []
    df = df.copy()
    for col in PORTFOLIO_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df["Symbol"] = df["Symbol"].astype(str).str.strip().str.upper().replace("", pd.NA)
    df["Transaction Type"] = df["Transaction Type"].astype(str).str.strip().str.title()
    df["Date"] = parse_dates(df["Date"])
    for col in ("Shares", "Price Per Share", "Total"):
        df[col] = parse_money(df[col]).fillna(0.0).astype(float)
    df = _drop_invalid(df, ["Date"], notes)
    df = _drop_invalid(df, ["Symbol"], notes)
    return LoadResult(df.reset_index(drop=True), notes)


# ── Public API ─────────────────────────────────────────────────────────────

def _cache_key(source: SourceConfig) -> str:
    return f"{source.kind}|{source.spreadsheet}|{source.worksheet}|{source.csv_path}"


def _frame_from_source(source: SourceConfig, required: list[str]) -> pd.DataFrame:
    try:
        return rows_to_frame(read_rows(source), required)
    except DataSourceError as e:
        if source.kind == "public_sheet" and "header row" in str(e) and _link_gid(source.spreadsheet) is None:
            raise DataSourceError(
                f"{e} If the headers aren't in the first row, open that tab in your browser and "
                "paste the link from the address bar instead (it ends in #gid=…)."
            ) from None
        raise


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading transactions…")
def _cached_ledger(key: str, _source: SourceConfig) -> LoadResult:
    return clean_ledger(_frame_from_source(_source, LEDGER_REQUIRED))


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading portfolio…")
def _cached_portfolio(key: str, _source: SourceConfig) -> LoadResult:
    return clean_portfolio(_frame_from_source(_source, PORTFOLIO_REQUIRED))


def load_ledger(source: SourceConfig) -> LoadResult:
    """Clean ledger rows. Raises DataSourceError with a user-facing message."""
    return _cached_ledger(_cache_key(source), source)


def load_portfolio(source: SourceConfig) -> LoadResult:
    """Clean portfolio rows. Raises DataSourceError with a user-facing message."""
    return _cached_portfolio(_cache_key(source), source)


def append_row(source: SourceConfig, values: list, retries: int = 3) -> None:
    """
    Append one row to a writable sheet, retrying when Google rate-limits.
    Raises DataSourceError on failure; clears cached data on success.
    """
    ws = open_worksheet(source)
    for attempt in range(retries + 1):
        try:
            ws.append_row(values, value_input_option="USER_ENTERED")
            st.cache_data.clear()
            return
        except gspread.exceptions.APIError as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (429, 500, 503) and attempt < retries:
                time.sleep(2 ** attempt)
                continue
            if status == 403:
                email = source.credentials.get("client_email", "the service account")
                raise DataSourceError(
                    f"{email} can read the sheet but not edit it. Share the sheet with it as an Editor."
                ) from None
            raise DataSourceError(f"Google Sheets refused the new row: {_api_message(exc)}") from None
    logging.error("append_row: retries exhausted")
    raise DataSourceError("Google Sheets is busy. Try again in a minute.")


def sheet_link(source: SourceConfig | None) -> str | None:
    """URL to open the source in a browser, if it is a Google Sheet."""
    return source.spreadsheet if source and source.spreadsheet else None
