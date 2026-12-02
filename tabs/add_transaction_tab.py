import datetime
import pandas as pd
import streamlit as st
from config import load_config
from data_sources import DataSourceError, append_row
from source_picker import resolve
from styling import category_color_map, payment_method_color_map, payment_method_label_prefix


def _index_of(options: list, value, fallback: int = 0) -> int:
    return options.index(value) if value in options else fallback


def transaction_tab(df: pd.DataFrame | None = None) -> None:
    config = load_config()
    source = resolve("ledger", config).source
    if not source.writable:
        st.info(
            "Adding transactions needs write access to your Google Sheet. "
            "Connect the sheet with a service account (see the README's setup section), "
            "then this form will appear."
        )
        return

    memo_default = ''
    category_options = [c for c in category_color_map.keys() if c != 'Savings']
    category_default = 0
    owner_options = [o.name for o in config.owners]
    if not owner_options and df is not None and "Owner" in df.columns:
        owner_options = sorted(o for o in df["Owner"].dropna().astype(str).unique() if o)
    owner_options = owner_options or [""]
    owner_default = 0

    # Derive account options from existing data, fall back to sensible defaults
    if df is not None and "Account" in df.columns and df["Account"].notna().any():
        account_options = sorted(df["Account"].dropna().unique().tolist())
    else:
        account_options = ["Checking", "Savings", "Cash"]
    account_default = 0

    price_default = 0.0
    payment_options = list(payment_method_color_map.keys())
    payment_method_default = payment_options.index('Credit')
    shared_default = config.shared_default
    shared_value = shared_default
    presets = config.presets
    if presets:
        preset = st.selectbox('Preset', ['New transaction'] + list(presets.keys()), key='preset')
        if preset:
            if preset == 'New transaction':
                memo_default = ''
                price_default = 0.0
                payment_method_default = payment_options.index('Credit')
            else:
                preset_val = presets[preset]
                if 'memo' in preset_val:
                    memo_default = preset_val['memo']
                if 'category' in preset_val:
                    category_default = _index_of(category_options, preset_val['category'])
                if 'owner' in preset_val:
                    owner_default = _index_of(owner_options, preset_val['owner'])
                if 'account' in preset_val and preset_val['account'] in account_options:
                    account_default = account_options.index(preset_val['account'])
                if 'price' in preset_val:
                    price_default = float(preset_val['price'])
                if 'payment_method' in preset_val:
                    payment_method_default = _index_of(payment_options, preset_val['payment_method'], payment_method_default)
                if 'shared' in preset_val:
                    shared_value = bool(preset_val['shared'])

    with st.form('add_transaction_form', clear_on_submit=False, border=False):
        col1, col2 = st.columns(2)
        with col1:
            date = st.date_input('Date', value='today', format='MM/DD/YYYY', key='date')
            memo = st.text_input('Memo', value=memo_default, key='memo')
            category = st.selectbox('Category',
                                    category_options,
                                    index=category_default, key='category')
            account = st.selectbox('Account', account_options,
                                   index=account_default, key='account')
        with col2:
            owner = st.selectbox('Owner', owner_options,
                                 index=owner_default, key='owner')
            price = st.number_input('Price', value=price_default, key='price')
            payment_method = st.selectbox('Payment Method', payment_options,
                                        format_func=lambda p: f'{payment_method_label_prefix[p]} {p}',
                                        index=payment_method_default, key='payment_method')
            shared = st.checkbox('Shared Expense?',
                                 value=shared_value, key='shared')
            if shared:
                shared = 'Yes'
            else:
                shared = 'No'
        submit_col1, submit_col2 = st.columns(2)
        with submit_col1:
            if st.form_submit_button('Submit', type='primary', use_container_width=True):
                if not memo or price <= 0:
                    if not memo:
                        st.toast(':red[Invalid value for Memo field]', icon='😢')
                    if price <= 0:
                        st.toast(':red[Invalid value for Price field]', icon='😢')
                else:
                    values = [date.strftime('%m/%d/%Y'), memo, category, owner, account, price, payment_method, shared]
                    try:
                        append_row(source, values)
                        st.toast(':green[Transaction added successfully!]', icon='🎉')
                    except DataSourceError as e:
                        st.error(str(e))
        with submit_col2:
            def clear():
                st.session_state['preset'] = 'New transaction'
                st.session_state['date'] = datetime.date.today()
                st.session_state['memo'] = ''
                st.session_state['price'] = 0.0
                st.session_state['payment_method'] = 'Credit'
                st.session_state['shared'] = shared_default
            if st.form_submit_button('Clear', type='secondary', on_click=clear, use_container_width=True):
                st.toast(':green[Form cleared!]', icon='✔️')
