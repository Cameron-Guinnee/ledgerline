"""Tests for config.py — parsing and checking secrets.toml settings."""

import pytest

from config import parse_config, preset_label

KEY = "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n"
SHEET = "https://docs.google.com/spreadsheets/d/1AbC-dEf_123/edit#gid=0"


def _service_account(**overrides):
    base = {
        "type": "service_account", "spreadsheet": SHEET, "worksheet": "Transactions",
        "project_id": "p", "private_key": KEY, "client_email": "bot@p.iam.gserviceaccount.com",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    base.update(overrides)
    return base


def _messages(cfg, level=None):
    return " ".join(str(i) for i in cfg.issues if level is None or i.level == level)


class TestEmpty:
    def test_empty_config_has_no_sources_and_no_issues(self):
        cfg = parse_config({})
        assert cfg.ledger is None and cfg.portfolio is None
        assert cfg.issues == []

    def test_none_is_treated_as_empty(self):
        assert parse_config(None).issues == []


class TestSources:
    def test_service_account(self):
        cfg = parse_config({"connections": {"gsheets": _service_account()}})
        assert cfg.ledger.kind == "service_account"
        assert cfg.ledger.writable
        assert cfg.ledger.worksheet == "Transactions"
        assert cfg.ledger.credentials["client_email"] == "bot@p.iam.gserviceaccount.com"
        assert cfg.ledger.sheet_id == "1AbC-dEf_123"
        assert cfg.issues == []

    def test_public_sheet_without_credentials(self):
        cfg = parse_config({"connections": {"gsheets": {"spreadsheet": SHEET, "worksheet": "Sheet1"}}})
        assert cfg.ledger.kind == "public_sheet"
        assert not cfg.ledger.writable

    def test_csv_source(self):
        cfg = parse_config({"connections": {"portfolio_gsheets": {"csv": "sample_data/portfolio.csv"}}})
        assert cfg.portfolio.kind == "csv"
        assert cfg.portfolio.csv_path == "sample_data/portfolio.csv"

    def test_missing_credential_field_is_an_error(self):
        raw = _service_account()
        del raw["private_key"]
        cfg = parse_config({"connections": {"gsheets": raw}})
        assert cfg.ledger is None
        assert "private_key" in _messages(cfg, "error")

    def test_mangled_private_key_is_an_error(self):
        cfg = parse_config({"connections": {"gsheets": _service_account(private_key="abc")}})
        assert cfg.ledger is None
        assert "BEGIN" in _messages(cfg, "error")

    def test_non_google_url_is_an_error(self):
        cfg = parse_config({"connections": {"gsheets": {"spreadsheet": "https://example.com/sheet"}}})
        assert cfg.ledger is None
        assert "docs.google.com" in _messages(cfg, "error")

    def test_missing_spreadsheet_is_an_error(self):
        cfg = parse_config({"connections": {"gsheets": {"worksheet": "Sheet1"}}})
        assert cfg.ledger is None
        assert cfg.errors

    def test_bad_worksheet_type_is_an_error(self):
        cfg = parse_config({"connections": {"gsheets": {"spreadsheet": SHEET, "worksheet": [1]}}})
        assert cfg.ledger is None

    def test_one_bad_source_does_not_block_the_other(self):
        cfg = parse_config({"connections": {
            "gsheets": {"spreadsheet": "nope"},
            "portfolio_gsheets": {"spreadsheet": SHEET},
        }})
        assert cfg.ledger is None
        assert cfg.portfolio is not None


class TestTypos:
    def test_misspelled_section_suggests_the_right_name(self):
        cfg = parse_config({"expense_trackers": {"owners": [{"name": "A", "color": "#fff"}]}})
        msg = _messages(cfg, "warning")
        assert "expense_trackers" in msg and 'Did you mean "expense_tracker"' in msg

    def test_misspelled_nested_key(self):
        cfg = parse_config({"expense_tracker": {"budget": {"Grocery": 1}}})
        assert 'Did you mean "budgets"' in _messages(cfg)

    def test_unrelated_key_has_no_suggestion(self):
        cfg = parse_config({"something_else": {}})
        assert cfg.warnings and "Did you mean" not in _messages(cfg)


class TestOwners:
    def test_owners_parsed(self):
        cfg = parse_config({"expense_tracker": {"owners": [
            {"name": "Alice", "color": "#4169e1"}, {"name": "Bob", "color": "#f00"},
        ]}})
        assert cfg.owner_colors == {"Alice": "#4169e1", "Bob": "#f00"}

    def test_bad_color_falls_back_to_gray(self):
        cfg = parse_config({"expense_tracker": {"owners": [{"name": "Alice", "color": "blue"}]}})
        assert cfg.owner_colors == {"Alice": "#8a8a8a"}
        assert cfg.warnings

    def test_missing_name_is_skipped(self):
        cfg = parse_config({"expense_tracker": {"owners": [{"color": "#fff"}]}})
        assert cfg.owners == [] and cfg.warnings

    def test_duplicate_owner(self):
        cfg = parse_config({"expense_tracker": {"owners": [
            {"name": "A", "color": "#111"}, {"name": "A", "color": "#222"},
        ]}})
        assert cfg.owner_colors == {"A": "#111"}


class TestBudgetsAndAccounts:
    def test_budgets_cast_to_float(self):
        cfg = parse_config({"expense_tracker": {"budgets": {"Grocery": 500, "Dining": "200"}}})
        assert cfg.budgets == {"Grocery": 500.0, "Dining": 200.0}

    def test_non_numeric_budget_skipped_with_warning(self):
        cfg = parse_config({"expense_tracker": {"budgets": {"Grocery": "lots"}}})
        assert cfg.budgets == {} and cfg.warnings

    def test_accounts_apy(self):
        cfg = parse_config({"expense_tracker": {"accounts": [
            {"name": "HYSA", "apy": 4.5}, {"name": "Checking"},
        ]}})
        assert cfg.account_apy == {"HYSA": 4.5}
        assert cfg.issues == []

    def test_apy_as_fraction_is_flagged(self):
        cfg = parse_config({"expense_tracker": {"accounts": [{"name": "HYSA", "apy": 45}]}})
        assert "too high" in _messages(cfg)


class TestTransactionTab:
    def test_presets_keyed_by_label(self):
        cfg = parse_config({"expense_tracker": {
            "owners": [{"name": "Alice", "color": "#111"}],
            "transaction_tab": {"presets": [
                {"memo": "Rent", "category": "Housing", "owner": "Alice", "price": 1500},
                {"category": "Dining"},
            ]},
        }})
        assert set(cfg.presets) == {"Rent (Alice)", "Dining"}
        assert cfg.presets["Rent (Alice)"]["price"] == 1500

    def test_preset_with_unknown_owner_drops_owner(self):
        cfg = parse_config({"expense_tracker": {
            "owners": [{"name": "Alice", "color": "#111"}],
            "transaction_tab": {"presets": [{"memo": "Gym", "owner": "Zed"}]},
        }})
        assert "owner" not in cfg.presets["Gym"]
        assert "Zed" in _messages(cfg)

    def test_empty_preset_skipped(self):
        cfg = parse_config({"expense_tracker": {"transaction_tab": {"presets": [{"price": 5}]}}})
        assert cfg.presets == {} and cfg.warnings

    def test_shared_default(self):
        cfg = parse_config({"expense_tracker": {"transaction_tab": {"defaults": {"shared": True}}}})
        assert cfg.shared_default is True

    def test_shared_default_wrong_type(self):
        cfg = parse_config({"expense_tracker": {"transaction_tab": {"defaults": {"shared": "yes"}}}})
        assert cfg.shared_default is False and cfg.warnings

    @pytest.mark.parametrize("preset,label", [
        ({"memo": "Rent", "owner": "A"}, "Rent (A)"),
        ({"category": "Dining"}, "Dining"),
        ({"memo": "Gym"}, "Gym"),
    ])
    def test_preset_label(self, preset, label):
        assert preset_label(preset) == label
