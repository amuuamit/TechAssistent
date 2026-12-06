import streamlit as st

from components.ui_components import esc


def render_navbar(user: dict) -> None:
    """Slim top strip showing who is signed in."""
    st.markdown(f'<div class="topbar">Signed in as <b>{esc(user["name"])}</b></div>', unsafe_allow_html=True)
