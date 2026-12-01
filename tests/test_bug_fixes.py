"""Regression tests for the bugs listed in the roadmap's Bugs & Reliability section."""

import pandas as pd
import pytest

from tests.conftest import make_portfolio_df


# ── APY compounding ────────────────────────────────────────────────────────

from tabs.accounts_tab import monthly_rate_from_apy


class TestMonthlyRateFromApy:
    def test_twelve_months_compound_back_to_apy(self):
        rate = monthly_rate_from_apy(5.0)
        assert (1 + rate) ** 12 == pytest.approx(1.05)

    def test_lower_than_simple_division(self):
        # APY already includes compounding, so the monthly rate is below APY/12.
        assert monthly_rate_from_apy(5.0) < 0.05 / 12

    def test_zero_apy(self):
        assert monthly_rate_from_apy(0.0) == 0.0

    def test_known_value(self):
        assert monthly_rate_from_apy(4.5) == pytest.approx(0.0036748, rel=1e-4)


# ── Configurable interest categories ──────────────────────────────────────

from utils import get_interest_categories, DEFAULT_INTEREST_CATEGORIES


class TestInterestCategories:
    def test_default_when_no_file(self, tmp_path):
        assert get_interest_categories(str(tmp_path / "missing.toml")) == set(DEFAULT_INTEREST_CATEGORIES)

    def test_default_when_key_absent(self, minimal_secrets_toml):
        path = minimal_secrets_toml("[expense_tracker]\n")
        assert get_interest_categories(path) == set(DEFAULT_INTEREST_CATEGORIES)

    def test_configured_list(self, minimal_secrets_toml):
        path = minimal_secrets_toml('[expense_tracker]\ninterest_categories = ["HYSA Interest", "Bonus"]\n')
        assert get_interest_categories(path) == {"HYSA Interest", "Bonus"}

    def test_single_string(self, minimal_secrets_toml):
        path = minimal_secrets_toml('[expense_tracker]\ninterest_categories = "Interest"\n')
        assert get_interest_categories(path) == {"Interest"}

    def test_empty_list_falls_back(self, minimal_secrets_toml):
        path = minimal_secrets_toml("[expense_tracker]\ninterest_categories = []\n")
        assert get_interest_categories(path) == set(DEFAULT_INTEREST_CATEGORIES)

    def test_invalid_toml_falls_back(self, minimal_secrets_toml):
        path = minimal_secrets_toml("not = [valid toml")
        assert get_interest_categories(path) == set(DEFAULT_INTEREST_CATEGORIES)


# ── Missing ticker prices ─────────────────────────────────────────────────

from portfolio_utils import _value_from_history, MAX_UNPRICED_DAYS


def _buy(date, sym, shares):
    return {
        "Date": date, "Symbol": sym, "Asset Type": "Stock", "Transaction Type": "Buy",
        "Shares": shares, "Price Per Share": 10.0, "Total": shares * 10.0,
    }


class TestMissingPriceHistory:
    def setup_method(self):
        self.index = pd.date_range("2024-01-01", "2024-01-20", freq="D")

    def test_symbol_absent_from_download_is_reported(self):
        df = make_portfolio_df([_buy("2024-01-01", "AAA", 1), _buy("2024-01-01", "ZZZ", 1)])
        hist = pd.DataFrame({"AAA": 10.0}, index=self.index)
        value, missing = _value_from_history(df, hist, self.index)
        assert missing == ["ZZZ"]
        assert value["Total Value"].iloc[-1] == pytest.approx(10.0)

    def test_all_nan_column_is_reported(self):
        # yf.download keeps a column of NaN for a ticker it couldn't fetch.
        df = make_portfolio_df([_buy("2024-01-01", "AAA", 1), _buy("2024-01-01", "BAD", 1)])
        hist = pd.DataFrame({"AAA": 10.0, "BAD": float("nan")}, index=self.index)
        _, missing = _value_from_history(df, hist, self.index)
        assert missing == ["BAD"]

    def test_weekend_gap_before_first_close_is_not_reported(self):
        df = make_portfolio_df([_buy("2024-01-01", "AAA", 2)])
        prices = pd.Series(10.0, index=self.index)
        prices.iloc[:MAX_UNPRICED_DAYS] = float("nan")
        hist = pd.DataFrame({"AAA": prices})
        value, missing = _value_from_history(df, hist, self.index)
        assert missing == []
        assert value["Total Value"].iloc[-1] == pytest.approx(20.0)

    def test_no_price_while_not_held_is_fine(self):
        # Price data starts after the position is closed out; nothing is lost.
        df = make_portfolio_df([
            _buy("2024-01-01", "AAA", 1),
            {**_buy("2024-01-02", "AAA", 1), "Transaction Type": "Sell"},
        ])
        prices = pd.Series(float("nan"), index=self.index)
        prices.iloc[0] = 10.0
        _, missing = _value_from_history(df, pd.DataFrame({"AAA": prices}), self.index)
        assert missing == []

    def test_all_priced(self):
        df = make_portfolio_df([_buy("2024-01-01", "AAA", 3)])
        hist = pd.DataFrame({"AAA": 5.0}, index=self.index)
        value, missing = _value_from_history(df, hist, self.index)
        assert missing == []
        assert list(value.columns) == ["Date", "Total Value"]
        assert value["Total Value"].iloc[-1] == pytest.approx(15.0)


# ── Date formats in portfolio prep ────────────────────────────────────────

from portfolio_utils import prep_portfolio_df


class TestPrepPortfolioDateFormats:
    @pytest.mark.parametrize("date", ["01/15/2024", "2024-01-15", "Jan 15, 2024"])
    def test_accepts_common_formats(self, date):
        raw = pd.DataFrame([{
            "Date": date, "Symbol": "AAA", "Asset Type": "Stock", "Transaction Type": "Buy",
            "Shares": "1", "Price Per Share": "10", "Total": "10", "Notes": "",
        }])
        result = prep_portfolio_df(raw)
        assert result["Date"].iloc[0] == pd.Timestamp("2024-01-15")


# ── Budget period ─────────────────────────────────────────────────────────

from tabs.budgets_tab import count_months, period_budget_label


class TestBudgetPeriod:
    def test_counts_distinct_months(self):
        df = pd.DataFrame({"Date": pd.to_datetime(["2024-01-05", "2024-01-20", "2024-03-01"])})
        assert count_months(df) == 2

    def test_empty_counts_as_one(self):
        assert count_months(pd.DataFrame({"Date": pd.to_datetime([])})) == 1

    def test_label_single_month(self):
        assert "1 month × monthly target" in period_budget_label(1)

    def test_label_multiple_months(self):
        label = period_budget_label(3)
        assert "3 months × monthly target" in label


# ── Data tab table types ──────────────────────────────────────────────────

from tabs.df_tab import prepare_table


class TestPrepareTable:
    def _df(self):
        df = pd.DataFrame(
            [
                ["01/02/2024", "Coffee", "Dining", "Cam", 4.5, "Credit", True],
                ["01/03/2024", "Paycheck", "Income", "Cam", 1000.0, "Debit", "TRUE"],
                ["01/04/2024", None, "Dining", "Cam", 3.0, None, ""],
            ],
            columns=pd.Index(["Date", "Memo", "Category", "Owner", "Price", "Payment Method", "Shared"], name=0),
        )
        df["Date"] = pd.to_datetime(df["Date"])
        return df

    def test_shared_becomes_real_bool(self):
        table = prepare_table(self._df())
        assert table["Shared"].dtype == bool
        assert list(table["Shared"]) == [True, True, False]

    def test_no_mixed_object_columns(self):
        table = prepare_table(self._df())
        for col in table.columns:
            if table[col].dtype == object:
                assert {type(v) for v in table[col]} == {str}, col

    def test_payment_method_gets_icon_and_handles_blank(self):
        table = prepare_table(self._df())
        assert table["Payment Method"].iloc[0] == "💳 Credit"
        assert table["Payment Method"].iloc[2] == ""

    def test_unknown_payment_method_is_kept(self):
        df = self._df()
        df.loc[0, "Payment Method"] = "Venmo"
        assert prepare_table(df)["Payment Method"].iloc[0] == "Venmo"

    def test_column_index_name_cleared(self):
        assert prepare_table(self._df()).columns.name is None

    def test_search_filters_memo_literally(self):
        table = prepare_table(self._df(), search="coff")
        assert list(table["Memo"]) == ["Coffee"]
        # Regex characters are treated as text, not patterns.
        assert prepare_table(self._df(), search="(").empty

    def test_does_not_mutate_input(self):
        df = self._df()
        prepare_table(df)
        assert df["Payment Method"].iloc[0] == "Credit"
