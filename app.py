import streamlit as st
from config import load_config, show_config_issues

st.set_page_config(
    page_title="Ledgerline",
    page_icon="📈",
    layout="wide",
)

# Settings are checked once per run, so typos show up on every page
# instead of silently turning a feature off.
show_config_issues(load_config())

pg = st.navigation({
    "Ledger": [st.Page("pages/ledger.py", title="Ledger", icon="📒")],
    "Portfolio": [st.Page("pages/portfolio.py", title="Portfolio", icon="💼")],
    "Overview": [st.Page("pages/net_worth.py", title="Net Worth", icon="📊")],
})
pg.run()
