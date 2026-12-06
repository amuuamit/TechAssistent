import streamlit as st

from components.ui_components import page_header
from config.settings import settings
from utils.session import current_user

LEVELS = ["Beginner", "Intermediate", "Advanced"]


def render() -> None:
    current_user()
    page_header("Settings", "Tune how TechSolve AI explains things.")
    st.selectbox("My technical level", LEVELS, key="skill_level",
                 help="Beginner = plain language and detailed steps. Advanced = concise and technical.")
    st.caption(f"AI provider: {settings.llm_provider} · model: {settings.llm_model}")
    st.caption("This setting applies to new answers in this browser session.")
