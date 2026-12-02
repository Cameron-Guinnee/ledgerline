import streamlit as st
import portfolio_tabs
from config import load_config
from data_sources import DataSourceError, load_portfolio, sheet_link

st.title("💼 Portfolio")

source = load_config().portfolio

# ── Sidebar ────────────────────────────────────────────────────────────────
with st.sidebar:
    url = sheet_link(source)
    if url:
        st.link_button("📝 Portfolio Sheet", url, help="Open in Google Sheets", use_container_width=True)

    if st.button("🔄 Refresh Data", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

# ── Load data ──────────────────────────────────────────────────────────────
if source is None:
    st.info(
        "No portfolio connected yet. Add a `[connections.portfolio_gsheets]` section to "
        "`.streamlit/secrets.toml` (see the README's setup section)."
    )
    st.stop()

try:
    result = load_portfolio(source)
except DataSourceError as e:
    st.error(f"Couldn't load the portfolio: {e}")
    st.stop()

for note in result.notes:
    st.warning(note)
df = result.df

# ── Tabs ───────────────────────────────────────────────────────────────────
holdings_tab, performance_tab, allocation_tab, dividends_tab, add_tab = st.tabs([
    "💼 Holdings", "📈 Performance", "🥧 Allocation", "💰 Dividends", "➕ Add Transaction",
])

with holdings_tab:
    portfolio_tabs.render_holdings_tab(df.copy())

with performance_tab:
    portfolio_tabs.render_performance_tab(df.copy())

with allocation_tab:
    portfolio_tabs.render_allocation_tab(df.copy())

with dividends_tab:
    portfolio_tabs.render_dividends_tab(df.copy())

with add_tab:
    portfolio_tabs.render_add_transaction_tab()
