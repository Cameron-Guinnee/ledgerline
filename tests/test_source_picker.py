"""Tests for source_picker.py — which data a visitor sees."""

from config import SourceConfig, parse_config
from source_picker import SAMPLE_LEDGER, SAMPLE_PORTFOLIO, resolve, sheet_from_link

SHEET = "https://docs.google.com/spreadsheets/d/abc123/edit"


class TestResolve:
    def test_sample_when_nothing_configured(self):
        cfg = parse_config({})
        assert resolve("ledger", cfg, session={}).source == SAMPLE_LEDGER
        assert resolve("portfolio", cfg, session={}).is_sample

    def test_configured_sheet_beats_sample(self):
        cfg = parse_config({"connections": {"gsheets": {"spreadsheet": SHEET}}})
        active = resolve("ledger", cfg, session={})
        assert active.origin == "configured" and active.source.spreadsheet == SHEET
        assert resolve("portfolio", cfg, session={}).source == SAMPLE_PORTFOLIO

    def test_visitor_sheet_beats_configured(self):
        cfg = parse_config({"connections": {"gsheets": {"spreadsheet": SHEET}}})
        mine = SourceConfig(kind="public_sheet", spreadsheet="https://docs.google.com/spreadsheets/d/mine")
        active = resolve("ledger", cfg, session={"byo_ledger_source": mine})
        assert active.origin == "visitor" and active.source == mine

    def test_sample_files_exist(self):
        from pathlib import Path
        assert Path(SAMPLE_LEDGER.csv_path).exists()
        assert Path(SAMPLE_PORTFOLIO.csv_path).exists()


class TestSheetFromLink:
    def test_valid_link(self):
        source, issues = sheet_from_link(SHEET, "Transactions")
        assert issues == []
        assert source.kind == "public_sheet" and source.worksheet == "Transactions"

    def test_blank_tab_means_first_tab(self):
        source, _ = sheet_from_link(SHEET + " ")
        assert source.worksheet is None

    def test_non_google_link_rejected(self):
        source, issues = sheet_from_link("https://evil.example.com/x")
        assert source is None and "docs.google.com" in issues[0].message

    def test_empty_link_rejected(self):
        source, issues = sheet_from_link("")
        assert source is None and issues
