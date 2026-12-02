"""Tests for data_sources.py — finding headers and cleaning rows."""

import pandas as pd
import pytest

from config import SourceConfig
from data_sources import (
    DataSourceError, LEDGER_REQUIRED, PORTFOLIO_REQUIRED,
    _public_csv_url, clean_ledger, clean_portfolio, parse_money, read_rows, rows_to_frame,
)

HEADER = ["Date", "Memo", "Category", "Owner", "Account", "Price", "Payment Method", "Shared"]


class TestRowsToFrame:
    def test_header_in_first_row(self):
        df = rows_to_frame([HEADER, ["01/02/2024", "Coffee", "Dining", "A", "Checking", "$4", "Credit", "No"]],
                           LEDGER_REQUIRED)
        assert list(df.columns) == HEADER and len(df) == 1

    def test_header_below_a_title_row(self):
        rows = [["My Budget 2024", "", ""], ["Date", "Category", "Price"], ["01/02/2024", "Dining", "4"]]
        df = rows_to_frame(rows, LEDGER_REQUIRED)
        assert list(df.columns) == ["Date", "Category", "Price"]
        assert df.iloc[0]["Category"] == "Dining"

    def test_header_matching_ignores_case(self):
        df = rows_to_frame([["date", "CATEGORY", "price"], ["1/2/2024", "Dining", "4"]], LEDGER_REQUIRED)
        assert list(df.columns) == ["Date", "Category", "Price"]

    def test_missing_header_raises_clear_error(self):
        with pytest.raises(DataSourceError, match="Date, Category, Price"):
            rows_to_frame([["a", "b"], ["1", "2"]], LEDGER_REQUIRED)

    def test_blank_rows_dropped_and_short_rows_padded(self):
        rows = [["Date", "Category", "Price"], ["", "", ""], ["01/02/2024", "Dining"]]
        df = rows_to_frame(rows, LEDGER_REQUIRED)
        assert len(df) == 1 and df.iloc[0]["Price"] == ""

    def test_unnamed_columns_dropped(self):
        rows = [["Date", "", "Category", "Price"], ["01/02/2024", "x", "Dining", "4"]]
        assert list(rows_to_frame(rows, LEDGER_REQUIRED).columns) == ["Date", "Category", "Price"]

    def test_empty_sheet(self):
        with pytest.raises(DataSourceError):
            rows_to_frame([], LEDGER_REQUIRED)


class TestParseMoney:
    def test_formats(self):
        result = parse_money(pd.Series(["$1,234.50", "12", "(3.25)", " $ 7 ", "", "abc"]))
        assert result.iloc[:4].tolist() == [1234.5, 12.0, -3.25, 7.0]
        assert result.iloc[4:].isna().all()


class TestCleanLedger:
    def _frame(self, rows):
        return pd.DataFrame(rows, columns=HEADER)

    def test_types(self):
        result = clean_ledger(self._frame([["2024-01-02", " Coffee ", "Dining", "A", "", "$4.50", "Credit", "No"]]))
        df = result.df
        assert df["Date"].iloc[0] == pd.Timestamp("2024-01-02")
        assert df["Price"].iloc[0] == 4.5
        assert df["Memo"].iloc[0] == "Coffee"
        assert df["Account"].iloc[0] == "Checking"
        assert result.notes == []

    def test_bad_rows_dropped_with_notes(self):
        result = clean_ledger(self._frame([
            ["01/02/2024", "ok", "Dining", "A", "Checking", "4", "Credit", "No"],
            ["someday", "bad date", "Dining", "A", "Checking", "4", "Credit", "No"],
            ["01/03/2024", "no price", "Dining", "A", "Checking", "", "Credit", "No"],
            ["01/04/2024", "no category", "", "A", "Checking", "4", "Credit", "No"],
        ]))
        assert result.df["Memo"].tolist() == ["ok"]
        assert len(result.notes) == 3

    def test_missing_optional_columns_are_added(self):
        df = clean_ledger(pd.DataFrame([["01/02/2024", "Dining", "4"]], columns=["Date", "Category", "Price"])).df
        assert set(HEADER) <= set(df.columns)


class TestCleanPortfolio:
    def test_types_and_normalizing(self):
        raw = pd.DataFrame([["01/02/2024", " aapl ", "Stock", "buy", "2", "$150", "$300", ""]],
                           columns=["Date", "Symbol", "Asset Type", "Transaction Type",
                                    "Shares", "Price Per Share", "Total", "Notes"])
        df = clean_portfolio(raw).df
        assert df["Symbol"].iloc[0] == "AAPL"
        assert df["Transaction Type"].iloc[0] == "Buy"
        assert df["Total"].iloc[0] == 300.0

    def test_header_detection_for_portfolio(self):
        rows = [["Date", "Symbol", "Transaction Type", "Shares", "Total"], ["01/02/2024", "BTC-USD", "Buy", "1", "1"]]
        df = clean_portfolio(rows_to_frame(rows, PORTFOLIO_REQUIRED)).df
        assert df["Symbol"].iloc[0] == "BTC-USD"


class TestReadRows:
    def test_csv_source(self, tmp_path):
        path = tmp_path / "ledger.csv"
        path.write_text("Date,Category,Price\n01/02/2024,Dining,4\n", encoding="utf-8")
        rows = read_rows(SourceConfig(kind="csv", csv_path=str(path)))
        assert rows == [["Date", "Category", "Price"], ["01/02/2024", "Dining", "4"]]

    def test_missing_csv(self, tmp_path):
        with pytest.raises(DataSourceError, match="doesn't exist"):
            read_rows(SourceConfig(kind="csv", csv_path=str(tmp_path / "nope.csv")))

    def test_service_account_required_to_write(self):
        from data_sources import open_worksheet
        with pytest.raises(DataSourceError, match="read-only"):
            open_worksheet(SourceConfig(kind="public_sheet", spreadsheet="https://docs.google.com/spreadsheets/d/x"))


class TestPublicCsvUrl:
    URL = "https://docs.google.com/spreadsheets/d/abc123/edit"

    def test_named_tab_uses_gviz(self):
        url = _public_csv_url(SourceConfig(kind="public_sheet", spreadsheet=self.URL, worksheet="My Tab"))
        assert url.startswith("https://docs.google.com/spreadsheets/d/abc123/gviz/tq?")
        assert "sheet=My+Tab" in url and "headers=1" in url

    def test_first_tab_uses_export(self):
        url = _public_csv_url(SourceConfig(kind="public_sheet", spreadsheet=self.URL, worksheet=0))
        assert url == "https://docs.google.com/spreadsheets/d/abc123/export?format=csv"

    def test_gid_in_link_is_kept(self):
        url = _public_csv_url(SourceConfig(kind="public_sheet", spreadsheet=self.URL + "#gid=42"))
        assert url.endswith("&gid=42")

    def test_gid_beats_tab_name(self):
        # The plain export returns cells as shown, so prefer it when we can.
        url = _public_csv_url(SourceConfig(kind="public_sheet", spreadsheet=self.URL + "#gid=42", worksheet="Ledger"))
        assert "/export?format=csv&gid=42" in url

    def test_gid_in_query_string(self):
        url = _public_csv_url(SourceConfig(kind="public_sheet", spreadsheet=self.URL + "?gid=7"))
        assert url.endswith("&gid=7")

    def test_other_tab_index_needs_a_name(self):
        with pytest.raises(DataSourceError, match="name"):
            _public_csv_url(SourceConfig(kind="public_sheet", spreadsheet=self.URL, worksheet=2))
