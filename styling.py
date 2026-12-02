from config import load_config


def get_owner_color_map() -> dict[str, str] | None:
    """{owner name: hex color} from [[expense_tracker.owners]], or None if none are set."""
    return load_config().owner_colors or None

category_color_map = {
    "Income": "#7cfc00",
    "Savings": "#7cfc00",
    "Investments": "#008000",
    "Personal Care": "#7fffd4",
    "Housing": "#00ced1",
    "Internet": "#00bfff",
    "Travel": "#4169e1",
    "Car": "#9932cc",
    "Health & Fitness": "#da70d6",
    "Grocery": "#ff69b4",
    "Shopping": "#c71585",
    "Phone": "#dc143c",
    "Taxes": "#ff4500",
    "Utility": "#ffa500",
    "Entertainment": "#ffff00",
    "Dining": "#ffe4e1",
    "Petrol": "#b8860b",
    "Transfer In": "#a8cbff",
    "Transfer Out": "#ff492f",
    "Other": "#8a8a8a",
}


def fmt_currency(value: float, decimals: int = 0) -> str:
    """Format a number as a USD currency string."""
    fmt = f"{{:,.{decimals}f}}"
    return f"${fmt.format(value)}"


payment_method_color_map = {
    "Credit": "#bfe1f6",
    "Check": "#ffe5a0",
    "Cash": "#d4edbc",
    "Debit": "#e6cff2",
}

payment_method_label_prefix = {
    "Credit": "💳",
    "Check": "✉️",
    "Cash": "💵",
    "Debit": "🏧",
}
