import streamlit as st

from components.ui_components import brand_block
from services import auth_service


def _to_login() -> None:
    st.session_state["auth_page"] = "login"


def render() -> None:
    _, col, _ = st.columns([1, 1.3, 1])
    with col:
        brand_block("Create your account")
        with st.form("register_form"):
            name = st.text_input("Full name")
            email = st.text_input("Email")
            password = st.text_input("Password", type="password", help="8+ chars with upper, lower, number and symbol")
            confirm = st.text_input("Confirm password", type="password")
            submitted = st.form_submit_button("Create account", type="primary")
        if submitted:
            result = auth_service.register(name, email, password, confirm)
            if result.ok:
                st.session_state["flash"] = result.message
                st.session_state["auth_page"] = "login"
                st.rerun()
            else:
                st.error(result.message)
        st.button("Already have an account? Sign in", on_click=_to_login)
