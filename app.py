"""TechSolve AI - Streamlit entry point.  Run:  streamlit run app.py"""
from pathlib import Path

import streamlit as st

from config.settings import settings

st.set_page_config(page_title=settings.app_name, page_icon="🛠️", layout="wide")

from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from components.navbar import render_navbar  # noqa: E402
from components.sidebar import render_sidebar  # noqa: E402
from database.connection import init_db  # noqa: E402
from utils.logger import get_logger  # noqa: E402
from utils.session import current_user, init_state, is_authenticated  # noqa: E402
from views import admin, chat, dashboard, history, login, profile, register, reports, settings as settings_view  # noqa: E402

log = get_logger("app")

ROUTES = {
    "dashboard": dashboard.render,
    "chat": chat.render,
    "history": history.render,
    "reports": reports.render,
    "profile": profile.render,
    "settings": settings_view.render,
    "admin": admin.render,  # re-verifies admin rights in the DB itself
}


@st.cache_resource(show_spinner=False)
def _bootstrap() -> bool:
    init_db()
    return True


def _load_css() -> None:
    css = (Path(__file__).parent / "assets" / "styles.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def main() -> None:
    _load_css()
    try:
        _bootstrap()
    except Exception:  # noqa: BLE001
        log.exception("Database bootstrap failed")
        st.error("Cannot connect to the database. Make sure MySQL is running and your .env settings are correct.")
        st.stop()

    init_state()
    if not is_authenticated():
        (register if st.session_state.get("auth_page") == "register" else login).render()
        return

    user = current_user()
    render_sidebar(user)
    render_navbar(user)
    try:
        ROUTES.get(st.session_state.get("page"), dashboard.render)()
    except SQLAlchemyError:
        log.exception("Database error while rendering page")
        st.error("A database error occurred. Please try again in a moment.")


main()
