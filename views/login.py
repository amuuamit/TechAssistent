import streamlit as st

from components.ui_components import brand_block, flash
from services import auth_service
from utils.session import login_user


def _to_register() -> None:
    st.session_state["auth_page"] = "register"


def render() -> None:
    _, col, _ = st.columns([1, 1.3, 1])
    with col:
        brand_block("Sign in to your account")
        flash()
        with st.form("login_form"):
            email = st.text_input("Email", placeholder="you@example.com")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            result = auth_service.login(email, password)
            if result.ok:
                login_user(result.data)
                st.rerun()
            else:
                st.error(result.message)
        st.button("Create a new account", on_click=_to_register)
