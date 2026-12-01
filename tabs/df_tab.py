import pandas as pd
import streamlit as st
from styling import category_color_map, payment_method_color_map, payment_method_label_prefix, get_owner_color_map

_TRUE_STRINGS = {"true", "yes", "y", "1", "x", "✓"}


def _to_bool(value) -> bool:
    """Sheet checkboxes arrive as True/False, "TRUE"/"FALSE", or blank."""
    if isinstance(value, bool):
        return value
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return False
    return str(value).strip().lower() in _TRUE_STRINGS


def _payment_label(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value)
    prefix = payment_method_label_prefix.get(text)
    return f"{prefix} {text}" if prefix else text


def prepare_table(df: pd.DataFrame, search: str = "") -> pd.DataFrame:
    """
    Shape the ledger for st.dataframe with one consistent type per column.

    Rows read from Google Sheets can carry mixed Python types (for example
    the Shared column may hold True, "TRUE" and "" at once) and a column
    index named after the header row. Mixed-type object columns are what
    st.dataframe's Arrow conversion chokes on, so every column gets a single
    type here and the table no longer needs an HTML fallback.
    """
    if search:
        df = df[df["Memo"].astype(str).str.contains(search, case=False, na=False, regex=False)]

    df = df.copy().reset_index(drop=True)
    df.columns = [str(c) for c in df.columns]
    df.columns.name = None

    for col in df.columns:
        if col == "Date":
            df[col] = pd.to_datetime(df[col], errors="coerce")
        elif col == "Price":
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
        elif col == "Shared":
            df[col] = df[col].map(_to_bool).astype(bool)
        elif col == "Payment Method":
            df[col] = df[col].map(_payment_label).astype(str)
        elif df[col].dtype == object:
            df[col] = df[col].map(lambda v: "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v))
    return df


def df_tab(df: pd.DataFrame) -> None:
    search = st.text_input("🔍 Search memo", placeholder="Filter by memo…", label_visibility="collapsed")
    table = prepare_table(df, search)

    # Colors come from the Styler; number and date formats come from
    # column_config so the values stay typed (sortable) in the grid.
    styled = table.style
    if "Category" in table.columns:
        styled = styled.map(lambda x: f"color: {category_color_map.get(str(x), '#ffffff')}", subset=["Category"])
    if "Payment Method" in table.columns:
        styled = styled.map(
            lambda x: f"color: {payment_method_color_map.get(str(x).split()[-1] if str(x) else '', '#ffffff')}",
            subset=["Payment Method"],
        )
    owner_color_map = get_owner_color_map()
    if owner_color_map and "Owner" in table.columns:
        styled = styled.map(lambda x: f"color: {owner_color_map.get(str(x), 'black')}", subset=["Owner"])

    st.dataframe(
        styled,
        column_config={
            "Date": st.column_config.DateColumn(format="MM/DD/YYYY"),
            "Price": st.column_config.NumberColumn(format="dollar"),
            "Shared": st.column_config.CheckboxColumn(),
        },
        hide_index=True,
        width="stretch",
    )
