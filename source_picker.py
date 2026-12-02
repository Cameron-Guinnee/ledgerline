"""
Decides which data each visitor sees, and lets them switch to their own sheet.

A deployed Streamlit app is one shared instance: settings in secrets.toml are
the same for every visitor. So the order is:

  1. A sheet this visitor pasted in the sidebar (kept in their session only)
  2. The sheet configured in secrets.toml (the app owner's)
  3. The bundled, fictional sample data

Pasted sheets must be shared as "Anyone with the link" and are read-only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import streamlit as st

from config import AppConfig, ConfigIssue, SourceConfig, parse_source

SAMPLE_DIR = Path(__file__).parent / "sample_data"
SAMPLE_LEDGER = SourceConfig(kind="csv", csv_path=str(SAMPLE_DIR / "ledger.csv"))
SAMPLE_PORTFOLIO = SourceConfig(kind="csv", csv_path=str(SAMPLE_DIR / "portfolio.csv"))

Dataset = Literal["ledger", "portfolio"]
_SESSION_KEY = {"ledger": "byo_ledger_source", "portfolio": "byo_portfolio_source"}


@dataclass(frozen=True)
class ActiveSource:
    source: SourceConfig
    origin: Literal["visitor", "configured", "sample"]

    @property
    def is_sample(self) -> bool:
        return self.origin == "sample"


def sheet_from_link(link: str, tab: str = "") -> tuple[SourceConfig | None, list[ConfigIssue]]:
    """Validate a pasted Google Sheets link the same way secrets.toml is checked."""
    raw: dict = {"spreadsheet": link.strip()}
    if tab.strip():
        raw["worksheet"] = tab.strip()
    return parse_source(raw, "Sheet link")


def resolve(dataset: Dataset, config: AppConfig, session: dict | None = None) -> ActiveSource:
    """The source this visitor should see for a dataset."""
    session = st.session_state if session is None else session
    pasted = session.get(_SESSION_KEY[dataset])
    if pasted is not None:
        return ActiveSource(pasted, "visitor")
    configured = config.ledger if dataset == "ledger" else config.portfolio
    if configured is not None:
        return ActiveSource(configured, "configured")
    return ActiveSource(SAMPLE_LEDGER if dataset == "ledger" else SAMPLE_PORTFOLIO, "sample")


def use_sheet(dataset: Dataset, source: SourceConfig | None) -> None:
    """Point this visitor's session at a sheet, or back to the default with None."""
    key = _SESSION_KEY[dataset]
    if source is None:
        st.session_state.pop(key, None)
    else:
        st.session_state[key] = source


def sample_banner(active: ActiveSource) -> None:
    if active.is_sample:
        st.info(
            "You're looking at **fictional sample data**. To see your own, open "
            "**Use your own sheet** in the sidebar.",
            icon="🧪",
        )


def _picker(dataset: Dataset, config: AppConfig) -> None:
    label = "Ledger" if dataset == "ledger" else "Portfolio"
    active = resolve(dataset, config)
    status = {
        "visitor": "your sheet (this session only)",
        "configured": "the app's configured sheet",
        "sample": "sample data",
    }[active.origin]
    st.caption(f"**{label}:** {status}")

    with st.form(f"byo_{dataset}", border=False):
        link = st.text_input(f"{label} sheet link", placeholder="https://docs.google.com/spreadsheets/d/…",
                             key=f"byo_{dataset}_link")
        tab = st.text_input("Tab name (optional)", placeholder="First tab if blank", key=f"byo_{dataset}_tab")
        use, reset = st.columns(2)
        submitted = use.form_submit_button("Use sheet", type="primary", use_container_width=True)
        cleared = reset.form_submit_button("Reset", use_container_width=True,
                                           disabled=active.origin != "visitor")

    if submitted:
        source, issues = sheet_from_link(link, tab)
        if source is None:
            st.error(issues[0].message if issues else "That link didn't work.")
        elif source.kind != "public_sheet":
            st.error("Paste a Google Sheets link.")
        else:
            use_sheet(dataset, source)
            st.rerun()
    if cleared:
        use_sheet(dataset, None)
        st.rerun()


def render_sidebar(config: AppConfig) -> None:
    """Sidebar panel for switching this visitor's data source."""
    with st.sidebar.expander("📂 Use your own sheet"):
        st.markdown(
            "Paste a Google Sheet shared as **Anyone with the link → Viewer**. "
            "It's read-only and only used in your browser session; other visitors never see it. "
            "Start from the [template](https://github.com/Cameron-Guinnee/ledgerline#connect-your-own-sheet) "
            "to get the columns right.\n\n"
            "Tip: open the tab you want and copy the link from the address bar (it ends in "
            "`#gid=…`). That picks the right tab, so you can leave Tab name blank."
        )
        _picker("ledger", config)
        st.divider()
        _picker("portfolio", config)


