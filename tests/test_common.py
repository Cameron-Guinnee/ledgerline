"""Tests for common.py — shared date parsing."""

import datetime as dt

import pandas as pd
import pytest

from common import parse_dates, parse_timestamp


class TestParseDates:
    def test_us_format(self):
        result = parse_dates(pd.Series(["01/31/2024", "12/01/2023"]))
        assert list(result) == [pd.Timestamp("2024-01-31"), pd.Timestamp("2023-12-01")]

    def test_iso_format(self):
        result = parse_dates(pd.Series(["2024-01-31", "2023-12-01"]))
        assert list(result) == [pd.Timestamp("2024-01-31"), pd.Timestamp("2023-12-01")]

    def test_two_digit_year(self):
        result = parse_dates(pd.Series(["01/31/24"]))
        assert result.iloc[0] == pd.Timestamp("2024-01-31")

    def test_month_name(self):
        result = parse_dates(pd.Series(["Jan 31, 2024"]))
        assert result.iloc[0] == pd.Timestamp("2024-01-31")

    def test_day_first_detected_when_us_fails(self):
        # 31/01 can only be day-first, so the whole column is read that way.
        result = parse_dates(pd.Series(["31/01/2024", "15/02/2024"]))
        assert list(result) == [pd.Timestamp("2024-01-31"), pd.Timestamp("2024-02-15")]

    def test_ambiguous_dates_prefer_us(self):
        # 02/03 parses either way; the app writes US dates, so US wins the tie.
        result = parse_dates(pd.Series(["02/03/2024"]))
        assert result.iloc[0] == pd.Timestamp("2024-02-03")

    def test_mixed_formats_in_one_column(self):
        result = parse_dates(pd.Series(["01/31/2024", "2024-02-15"]))
        assert list(result) == [pd.Timestamp("2024-01-31"), pd.Timestamp("2024-02-15")]

    def test_garbage_becomes_nat_instead_of_raising(self):
        result = parse_dates(pd.Series(["01/31/2024", "not a date", ""]))
        assert result.iloc[0] == pd.Timestamp("2024-01-31")
        assert result.iloc[1:].isna().all()

    def test_strips_whitespace(self):
        result = parse_dates(pd.Series([" 01/31/2024 "]))
        assert result.iloc[0] == pd.Timestamp("2024-01-31")

    def test_all_empty(self):
        result = parse_dates(pd.Series(["", None]))
        assert result.isna().all()
        assert pd.api.types.is_datetime64_any_dtype(result)

    def test_already_datetime_passes_through(self):
        s = pd.Series(pd.to_datetime(["2024-01-31"]))
        assert parse_dates(s) is s

    def test_keeps_index(self):
        s = pd.Series(["01/31/2024", "02/01/2024"], index=[5, 9])
        assert list(parse_dates(s).index) == [5, 9]


class TestParseTimestamp:
    def test_epoch_seconds(self):
        # yfinance's info["exDividendDate"] is epoch seconds.
        assert parse_timestamp(1717113600) == pd.Timestamp("2024-05-31")

    def test_epoch_milliseconds(self):
        assert parse_timestamp(1717113600000) == pd.Timestamp("2024-05-31")

    def test_float_epoch(self):
        assert parse_timestamp(1717113600.0) == pd.Timestamp("2024-05-31")

    def test_numeric_string(self):
        assert parse_timestamp("1717113600") == pd.Timestamp("2024-05-31")

    def test_iso_string(self):
        assert parse_timestamp("2024-05-31") == pd.Timestamp("2024-05-31")

    def test_iso_string_with_time_is_normalized(self):
        assert parse_timestamp("2024-05-31T15:30:00") == pd.Timestamp("2024-05-31")

    def test_timezone_aware_becomes_naive(self):
        result = parse_timestamp(pd.Timestamp("2024-05-31 12:00", tz="UTC"))
        assert result == pd.Timestamp("2024-05-31")
        assert result.tzinfo is None

    def test_date_object(self):
        assert parse_timestamp(dt.date(2024, 5, 31)) == pd.Timestamp("2024-05-31")

    @pytest.mark.parametrize("value", [None, "", "   ", "soon", float("nan"), pd.NaT, True, [1]])
    def test_bad_input_returns_none(self, value):
        assert parse_timestamp(value) is None
