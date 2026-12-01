import pandas as pd
import streamlit as st
from utils import get_budget_config

NON_BUDGET_CATS = {"Income", "Transfer In", "Transfer Out", "Savings"}


def count_months(df: pd.DataFrame) -> int:
    """Number of distinct calendar months with any transaction (at least 1)."""
    if df.empty:
        return 1
    return max(int(df["Date"].dt.to_period("M").nunique()), 1)


def period_budget_label(n_months: int) -> str:
    """Explain how the period budget is derived from monthly targets."""
    if n_months == 1:
        return "Budget for this period: 1 month × monthly target."
    return (
        f"Budget for this period: {n_months} months × monthly target. "
        "The filter covers several months, so each target is multiplied to match."
    )


def budgets_tab(df: pd.DataFrame) -> None:
    budgets = get_budget_config()

    if not budgets:
        st.info(
            "No budgets configured. Add monthly budget amounts to `.streamlit/secrets.toml`:\n\n"
            "```toml\n[expense_tracker.budgets]\nGrocery = 500\nDining = 200\nEntertainment = 100\n```"
        )
        return

    # Count months before dropping income/transfers, so a month with no
    # budgeted spending still counts toward the period budget.
    n_months = count_months(df)
    df = df[~df["Category"].isin(NON_BUDGET_CATS)].copy()

    # Actual spend per category (total across the filtered period)
    actual = df.groupby("Category")["Price"].sum()

    st.caption(period_budget_label(n_months))
    st.divider()

    over_budget = []
    on_track = []

    for cat, monthly_limit in sorted(budgets.items()):
        period_limit = monthly_limit * n_months
        spent = float(actual.get(cat, 0.0))
        pct = spent / period_limit if period_limit > 0 else 0.0
        over = spent > period_limit
        (over_budget if over else on_track).append((cat, spent, period_limit, pct, over))

    def _render_row(cat, spent, limit, pct, over):
        col_label, col_bar, col_nums = st.columns([2, 4, 2])
        indicator = "🔴" if over else ("🟡" if pct > 0.8 else "🟢")
        col_label.write(f"{indicator} **{cat}**")
        col_label.caption(f"{pct * 100:.0f}% used")
        col_bar.progress(min(pct, 1.0))
        col_nums.write(f"${spent:,.0f} / ${limit:,.0f}")
        if n_months > 1:
            col_nums.caption(f"${limit / n_months:,.0f}/mo × {n_months}")
        if over:
            col_nums.caption(f":red[+${spent - limit:,.0f} over]")

    if over_budget:
        st.subheader("🔴 Over Budget")
        for args in over_budget:
            _render_row(*args)
        st.divider()

    if on_track:
        st.subheader("✅ On Track")
        for args in on_track:
            _render_row(*args)

    # Categories with spend but no budget
    untracked = [c for c in actual.index if c not in budgets and c not in NON_BUDGET_CATS]
    if untracked:
        st.divider()
        st.subheader("📋 Unbudgeted Spending")
        rows = [{"Category": c, "Spent": f"${actual[c]:,.2f}"} for c in sorted(untracked)]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
