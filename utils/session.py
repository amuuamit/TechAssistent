"""Streamlit session helpers. Only non-sensitive identity data is kept in session state (never passwords)."""
import streamlit as st

from services.chat_service import ChatService
from services.pdf_service import ReportService


def init_state() -> None:
    defaults = {"user": None, "page": "dashboard", "auth_page": "login", "current_cid": None,
                "skill_level": "Intermediate"}
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)


def is_authenticated() -> bool:
    return st.session_state.get("user") is not None


def current_user() -> dict:
    user = st.session_state.get("user")
    if not user:
        st.error("Please sign in to continue.")
        st.stop()
    return user


def login_user(user: dict) -> None:
    st.session_state.clear()  # drop any state from a previous identity
    init_state()
    st.session_state["user"] = {"id": user["id"], "name": user["name"], "email": user["email"]}


def logout() -> None:
    st.session_state.clear()
    init_state()


def navigate(page: str) -> None:
    st.session_state["page"] = page


def open_chat(cid) -> None:
    st.session_state["current_cid"] = cid
    st.session_state["page"] = "chat"
    st.session_state.pop("ai_failed", None)


@st.cache_resource(show_spinner=False)
def chat_service() -> ChatService:
    return ChatService()


@st.cache_resource(show_spinner=False)
def report_service() -> ReportService:
    return ReportService()
