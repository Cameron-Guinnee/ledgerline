import pandas as pd
import streamlit as st
import tabs
from config import load_config
from data_sources import DataSourceError, load_ledger, sheet_link

st.title("📒 Ledger")

source = load_config().ledger
if source is None:
    st.info(
        "No ledger connected yet. Add a `[connections.gsheets]` section to "
        "`.streamlit/secrets.toml` (see the README's setup section)."
    )
    st.stop()

try:
    result = load_ledger(source)
except DataSourceError as e:
    st.error(f"Couldn't load the ledger: {e}")
    st.stop()

for note in result.notes:
    st.warning(note)

df: pd.DataFrame = result.df.sort_values(by="Date", ascending=False)
if df.empty:
    st.info("The ledger has no transactions yet. Add one in the **Add Transaction** tab.")

# ── Sidebar ────────────────────────────────────────────────────────────────
with st.sidebar:
    url = sheet_link(source)
    if url:
        st.link_button("📝 Ledger Sheet", url, help="Open in Google Sheets", use_container_width=True)

    if st.button("🔄 Refresh Data", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

    st.divider()

    year_options: list[str] = df["Date"].dt.strftime('%Y').drop_duplicates().tolist()
    year_options.sort(reverse=True)
    selected_year: str | None = st.selectbox("📆 Year", ["All"] + year_options, index=1 if year_options else 0)

    owner_options: list[str] = ["All"] + df["Owner"].drop_duplicates().tolist()
    selected_owner: str | None = st.selectbox("👤 Owner", owner_options, index=0)


NON_EXPENSE_CATS = {"Income", "Transfer In", "Transfer Out", "Savings"}

# ── Filtering ──────────────────────────────────────────────────────────────
filtered_df = df
if selected_year and selected_year != "All":
    filtered_df = df[df['Date'].dt.year == int(selected_year)]
if selected_owner != "All":
    filtered_df = filtered_df[filtered_df['Owner'] == selected_owner]

# ── KPI helpers ────────────────────────────────────────────────────────────
def _kpis(frame):
    g = frame.groupby("Category", as_index=False)["Price"].sum()
    inc = g.loc[g["Category"] == "Income", "Price"].sum()
    exp = g.loc[~g["Category"].isin(NON_EXPENSE_CATS), "Price"].sum()
    sav = inc - exp
    rate = (sav / inc * 100) if inc else 0.0
    return inc, exp, sav, rate

income_total, expenses_total, net_savings, savings_pct = _kpis(filtered_df)

# Year-over-year deltas (only when a specific year is selected)
prev_income = prev_expenses = prev_savings = prev_rate = None
if selected_year and selected_year != "All":
    prev_year = str(int(selected_year) - 1)
    if prev_year in year_options:
        prev_df = df[df['Date'].dt.year == int(prev_year)]
        if selected_owner != "All":
            prev_df = prev_df[prev_df['Owner'] == selected_owner]
        if not prev_df.empty:
            prev_income, prev_expenses, prev_savings, prev_rate = _kpis(prev_df)

def _delta(cur, prev):
    if prev is None:
        return None
    diff = cur - prev
    sign = "+" if diff >= 0 else ""
    return f"{sign}${diff:,.0f} vs {prev_year}"

def _delta_pct(cur, prev):
    if prev is None:
        return None
    diff = cur - prev
    sign = "+" if diff >= 0 else ""
    return f"{sign}{diff:.1f}pp vs {prev_year}"

# ── KPI row ────────────────────────────────────────────────────────────────
kpi1, kpi2, kpi3, kpi4 = st.columns(4)
kpi1.metric("💰 Income", f"${income_total:,.0f}", delta=_delta(income_total, prev_income))
kpi2.metric("💸 Expenses", f"${expenses_total:,.0f}", delta=_delta(expenses_total, prev_expenses), delta_color="inverse")
kpi3.metric("🏦 Net Savings", f"${net_savings:,.0f}", delta=_delta(net_savings, prev_savings))
kpi4.metric("📊 Savings Rate", f"{savings_pct:.1f}%", delta=_delta_pct(savings_pct, prev_rate))

st.divider()

# ── Tabs ───────────────────────────────────────────────────────────────────
summary_tab, accounts_tab, breakdown_tab, monthly_trends_tab, expense_heatmap_tab, wordcloud_tab, budgets_tab, subscriptions_tab, df_tab, add_transaction_tab = st.tabs([
    "📋 Summary", "🏦 Accounts", "📊 Breakdown", "📈 Monthly Trends",
    "🗓️ Expense Heatmap", "☁️ Word Cloud", "🎯 Budgets", "🔍 Insights", 
    "🗃️ Data", "➕ Add Transaction"
])

with summary_tab:
    tabs.render_summary_tab(filtered_df.copy())

with accounts_tab:
    tabs.render_accounts_tab(filtered_df.copy())

with breakdown_tab:
    tabs.render_breakdown_tab(filtered_df.copy())

with monthly_trends_tab:
    tabs.render_monthly_trends_tab(filtered_df.copy())

with expense_heatmap_tab:
    tabs.render_expense_heatmap_tab(filtered_df.copy())

with wordcloud_tab:
    tabs.render_wordcloud_tab(filtered_df.copy())

with budgets_tab:
    tabs.render_budgets_tab(filtered_df.copy())

with add_transaction_tab:
    tabs.render_add_transaction_tab(filtered_df.copy())

with subscriptions_tab:
    tabs.render_subscriptions_tab(filtered_df.copy())

with df_tab:
    tabs.render_df_tab(filtered_df.copy())
