"""
Ledgerline settings, read once from Streamlit secrets and checked up front.

Everything the app can be configured with lives in `.streamlit/secrets.toml`
(or the Secrets box on Streamlit Community Cloud). `parse_config` turns that
raw dict into a typed `AppConfig` and records every problem it finds as a
`ConfigIssue` with a message a person can act on, instead of each feature
quietly falling back to a default when a key is misspelled.

`load_config()` is what the app calls; tests call `parse_config(dict)`.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import streamlit as st

LEDGER_CONNECTION_KEY = "gsheets"
PORTFOLIO_CONNECTION_KEY = "portfolio_gsheets"

# Fields a Google service account key file contains. Only these are needed to
# authenticate; the rest of the key file may be pasted in too.
SERVICE_ACCOUNT_REQUIRED = ("project_id", "private_key", "client_email", "token_uri")
SERVICE_ACCOUNT_FIELDS = (
    "type", "project_id", "private_key_id", "private_key", "client_email",
    "client_id", "auth_uri", "token_uri", "auth_provider_x509_cert_url",
    "client_x509_cert_url", "universe_domain",
)

DEFAULT_INTEREST_CATEGORIES = frozenset({"Interest", "Savings Interest", "Interest Income"})

_KNOWN_TOP_LEVEL = {"connections", "expense_tracker"}
_KNOWN_EXPENSE_TRACKER = {"owners", "budgets", "accounts", "interest_categories", "transaction_tab"}
_KNOWN_TRANSACTION_TAB = {"presets", "defaults"}
_SHEET_URL = re.compile(r"^https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)")
_HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


# ── Types ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ConfigIssue:
    level: Literal["error", "warning"]
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.where}: {self.message}"


@dataclass(frozen=True)
class SourceConfig:
    """
    Where one dataset (ledger or portfolio) comes from.

    kind:
      - "service_account": a Google Sheet read and written with a service account
      - "public_sheet": a Google Sheet shared as "anyone with the link" (read-only)
      - "csv": a local CSV file (read-only; good for demos and trying the app)
    """
    kind: Literal["service_account", "public_sheet", "csv"]
    spreadsheet: str | None = None
    worksheet: str | int | None = None
    csv_path: str | None = None
    credentials: dict[str, Any] | None = None

    @property
    def writable(self) -> bool:
        return self.kind == "service_account"

    @property
    def sheet_id(self) -> str | None:
        if not self.spreadsheet:
            return None
        m = _SHEET_URL.match(self.spreadsheet)
        return m.group(1) if m else None


@dataclass(frozen=True)
class Owner:
    name: str
    color: str


@dataclass
class AppConfig:
    ledger: SourceConfig | None = None
    portfolio: SourceConfig | None = None
    owners: list[Owner] = field(default_factory=list)
    budgets: dict[str, float] = field(default_factory=dict)
    account_apy: dict[str, float] = field(default_factory=dict)
    interest_categories: set[str] = field(default_factory=lambda: set(DEFAULT_INTEREST_CATEGORIES))
    shared_default: bool = False
    presets: dict[str, dict[str, Any]] = field(default_factory=dict)
    issues: list[ConfigIssue] = field(default_factory=list)

    @property
    def owner_colors(self) -> dict[str, str]:
        return {o.name: o.color for o in self.owners}

    @property
    def errors(self) -> list[ConfigIssue]:
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self) -> list[ConfigIssue]:
        return [i for i in self.issues if i.level == "warning"]


# ── Parsing ────────────────────────────────────────────────────────────────

class _Collector:
    def __init__(self) -> None:
        self.issues: list[ConfigIssue] = []

    def error(self, where: str, message: str) -> None:
        self.issues.append(ConfigIssue("error", where, message))

    def warn(self, where: str, message: str) -> None:
        self.issues.append(ConfigIssue("warning", where, message))

    def unknown_keys(self, where: str, keys, known: set[str]) -> None:
        for key in keys:
            if key in known:
                continue
            close = difflib.get_close_matches(key, sorted(known), n=1, cutoff=0.75)
            hint = f' Did you mean "{close[0]}"?' if close else ""
            prefix = f"{where}." if where else ""
            self.warn(f"[{prefix}{key}]", f"isn't a setting Ledgerline knows, so it is ignored.{hint}")


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_source(raw: Any, where: str, c: _Collector) -> SourceConfig | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        c.error(where, "must be a table of settings (for example spreadsheet = \"https://...\").")
        return None

    csv_path = raw.get("csv")
    if csv_path:
        if not isinstance(csv_path, str):
            c.error(where, "csv must be a file path in quotes.")
            return None
        return SourceConfig(kind="csv", csv_path=csv_path)

    spreadsheet = raw.get("spreadsheet")
    if not spreadsheet:
        c.error(where, 'is missing spreadsheet = "https://docs.google.com/spreadsheets/d/..." '
                       '(or csv = "path/to/file.csv").')
        return None
    if not isinstance(spreadsheet, str) or not _SHEET_URL.match(spreadsheet.strip()):
        c.error(where, "spreadsheet must be the Google Sheets link from your browser's address bar, "
                       "starting with https://docs.google.com/spreadsheets/d/.")
        return None
    spreadsheet = spreadsheet.strip()

    worksheet = raw.get("worksheet")
    if worksheet is not None and not isinstance(worksheet, (str, int)) or isinstance(worksheet, bool):
        c.error(where, "worksheet must be the tab's name in quotes or its position (0 for the first tab).")
        return None

    has_credentials = any(k in raw for k in SERVICE_ACCOUNT_REQUIRED) or raw.get("type") == "service_account"
    if not has_credentials:
        return SourceConfig(kind="public_sheet", spreadsheet=spreadsheet, worksheet=worksheet)

    missing = [k for k in SERVICE_ACCOUNT_REQUIRED if not raw.get(k)]
    if missing:
        c.error(where, "looks like a service account but is missing " + ", ".join(missing)
                + ". Copy every field from the JSON key file Google gave you.")
        return None
    creds = {k: raw[k] for k in SERVICE_ACCOUNT_FIELDS if k in raw}
    creds["type"] = "service_account"
    if "-----BEGIN" not in str(creds["private_key"]):
        c.error(where, "private_key doesn't look like a key. Paste it exactly as it appears "
                       "in the JSON key file, including the BEGIN and END lines.")
        return None
    return SourceConfig(kind="service_account", spreadsheet=spreadsheet,
                        worksheet=worksheet, credentials=creds)


def parse_source(raw: Any, where: str) -> tuple[SourceConfig | None, list[ConfigIssue]]:
    """Check one connection's settings on their own (used for pasted sheet links)."""
    c = _Collector()
    return _parse_source(raw, where, c), c.issues


def _parse_owners(raw: Any, c: _Collector) -> list[Owner]:
    where = "[[expense_tracker.owners]]"
    if raw is None:
        return []
    if not isinstance(raw, list):
        c.warn(where, "should be a list of [[expense_tracker.owners]] entries.")
        return []
    owners: list[Owner] = []
    for i, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict) or not entry.get("name"):
            c.warn(where, f"entry {i} has no name, so it is skipped.")
            continue
        name = str(entry["name"])
        color = str(entry.get("color", "")).strip()
        if not _HEX_COLOR.match(color):
            if color:
                c.warn(where, f'{name}\'s color "{color}" isn\'t a hex color like "#4169e1"; using gray.')
            color = "#8a8a8a"
        if any(o.name == name for o in owners):
            c.warn(where, f"{name} is listed twice; the first entry is used.")
            continue
        owners.append(Owner(name=name, color=color))
    return owners


def _parse_number_map(raw: Any, where: str, c: _Collector) -> dict[str, float]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        c.warn(where, "should be a table like Grocery = 500.")
        return {}
    result: dict[str, float] = {}
    for key, value in raw.items():
        number = _as_float(value)
        if number is None:
            c.warn(where, f'{key} = {value!r} isn\'t a number, so it is skipped.')
        else:
            result[str(key)] = number
    return result


def _parse_accounts(raw: Any, c: _Collector) -> dict[str, float]:
    where = "[[expense_tracker.accounts]]"
    if raw is None:
        return {}
    if not isinstance(raw, list):
        c.warn(where, "should be a list of [[expense_tracker.accounts]] entries.")
        return {}
    result: dict[str, float] = {}
    for i, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict) or not entry.get("name"):
            c.warn(where, f"entry {i} has no name, so it is skipped.")
            continue
        if "apy" not in entry:
            continue
        apy = _as_float(entry["apy"])
        if apy is None:
            c.warn(where, f'{entry["name"]}: apy = {entry["apy"]!r} isn\'t a number, so it is skipped.')
            continue
        if apy > 25:
            c.warn(where, f'{entry["name"]}: apy = {apy} looks too high. Use a percent, e.g. 4.5 for 4.5%.')
        result[str(entry["name"])] = apy
    return result


def _parse_interest_categories(raw: Any, c: _Collector) -> set[str]:
    if raw is None:
        return set(DEFAULT_INTEREST_CATEGORIES)
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        c.warn("expense_tracker.interest_categories", 'should be a list like ["Interest"]; using the default.')
        return set(DEFAULT_INTEREST_CATEGORIES)
    cats = {str(x).strip() for x in raw if str(x).strip()}
    return cats or set(DEFAULT_INTEREST_CATEGORIES)


def preset_label(preset: dict[str, Any]) -> str:
    """Name shown in the preset picker: memo (or category), plus owner if set."""
    key = str(preset.get("memo") or preset.get("category") or "Preset")
    if preset.get("owner"):
        return f"{key} ({preset['owner']})"
    return key


def _parse_transaction_tab(raw: Any, owners: list[Owner], c: _Collector) -> tuple[bool, dict[str, dict]]:
    where = "expense_tracker.transaction_tab"
    if raw is None:
        return False, {}
    if not isinstance(raw, dict):
        c.warn(where, "should be a table.")
        return False, {}
    c.unknown_keys(where, raw.keys(), _KNOWN_TRANSACTION_TAB)

    shared = raw.get("defaults", {}).get("shared", False) if isinstance(raw.get("defaults"), dict) else False
    if not isinstance(shared, bool):
        c.warn(f"{where}.defaults", "shared should be true or false.")
        shared = False

    presets: dict[str, dict] = {}
    raw_presets = raw.get("presets", [])
    if not isinstance(raw_presets, list):
        c.warn(f"[[{where}.presets]]", "should be a list of preset entries.")
        raw_presets = []
    owner_names = {o.name for o in owners}
    for i, p in enumerate(raw_presets, start=1):
        if not isinstance(p, dict) or not (p.get("memo") or p.get("category")):
            c.warn(f"[[{where}.presets]]", f"entry {i} needs at least a memo or a category, so it is skipped.")
            continue
        p = dict(p)
        label = preset_label(p)
        if p.get("owner") and owner_names and p["owner"] not in owner_names:
            c.warn(f"[[{where}.presets]]", f'"{label}" uses owner "{p["owner"]}", who isn\'t in '
                                           "[[expense_tracker.owners]]; the owner is left blank.")
            p.pop("owner")
        if "price" in p and _as_float(p["price"]) is None:
            c.warn(f"[[{where}.presets]]", f'"{label}" has a price that isn\'t a number; it is ignored.')
            p.pop("price")
        presets[preset_label(p)] = p
    return shared, presets


def parse_config(raw: dict[str, Any] | None) -> AppConfig:
    """Build an AppConfig from a secrets dict, collecting every problem found."""
    c = _Collector()
    raw = raw or {}
    c.unknown_keys("", raw.keys(), _KNOWN_TOP_LEVEL)

    connections = raw.get("connections", {})
    if not isinstance(connections, dict):
        c.error("[connections]", "must be a table.")
        connections = {}
    ledger = _parse_source(connections.get(LEDGER_CONNECTION_KEY), f"[connections.{LEDGER_CONNECTION_KEY}]", c)
    portfolio = _parse_source(connections.get(PORTFOLIO_CONNECTION_KEY),
                              f"[connections.{PORTFOLIO_CONNECTION_KEY}]", c)

    et = raw.get("expense_tracker", {})
    if not isinstance(et, dict):
        c.warn("[expense_tracker]", "must be a table.")
        et = {}
    c.unknown_keys("expense_tracker", et.keys(), _KNOWN_EXPENSE_TRACKER)

    owners = _parse_owners(et.get("owners"), c)
    shared_default, presets = _parse_transaction_tab(et.get("transaction_tab"), owners, c)

    return AppConfig(
        ledger=ledger,
        portfolio=portfolio,
        owners=owners,
        budgets=_parse_number_map(et.get("budgets"), "[expense_tracker.budgets]", c),
        account_apy=_parse_accounts(et.get("accounts"), c),
        interest_categories=_parse_interest_categories(et.get("interest_categories"), c),
        shared_default=shared_default,
        presets=presets,
        issues=c.issues,
    )


# ── Loading ────────────────────────────────────────────────────────────────

def _secrets_dict() -> dict[str, Any]:
    try:
        return st.secrets.to_dict()
    except FileNotFoundError:
        return {}
    except Exception as exc:  # malformed TOML surfaces here
        return {"__load_error__": str(exc)}


def load_config() -> AppConfig:
    """Read Streamlit secrets and parse them. Cheap enough to call per rerun."""
    raw = _secrets_dict()
    load_error = raw.pop("__load_error__", None)
    config = parse_config(raw)
    if load_error:
        config.issues.insert(0, ConfigIssue(
            "error", ".streamlit/secrets.toml",
            f"couldn't be read ({load_error}). Check for a missing quote or bracket.",
        ))
    return config


def show_config_issues(config: AppConfig) -> None:
    """Render config problems once, at the top of every page."""
    for issue in config.errors:
        st.error(f"**Settings problem** in `{issue.where}`: {issue.message}", icon="⚙️")
    if config.warnings:
        with st.expander(f"⚠️ {len(config.warnings)} settings warning(s)"):
            for issue in config.warnings:
                st.markdown(f"- `{issue.where}`: {issue.message}")
