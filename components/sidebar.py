import streamlit as st

from components.ui_components import brand_block, esc
from services.admin_service import is_admin
from utils.session import logout, navigate

NAV = [
    ("🏠", "Dashboard", "dashboard"),
    ("➕", "New Troubleshooting", "new_chat"),
    ("💬", "Chat History", "history"),
    ("📄", "My Reports", "reports"),
    ("👤", "My Profile", "profile"),
    ("⚙️", "Settings", "settings"),
]


def _new_chat() -> None:
    st.session_state["current_cid"] = None
    st.session_state["page"] = "chat"


def render_sidebar(user: dict) -> None:
    with st.sidebar:
        brand_block("Technical troubleshooting, solved")
        st.markdown(f'<div class="sidebar-user">👋 {esc(user["name"])}</div>', unsafe_allow_html=True)
        current = st.session_state.get("page")
        for icon, label, page in NAV:
            if page == "new_chat":
                active = current == "chat" and st.session_state.get("current_cid") is None
                st.button(f"{icon}  {label}", key=f"nav_{page}", on_click=_new_chat, type="primary" if active else "secondary")
            else:
                st.button(f"{icon}  {label}", key=f"nav_{page}", on_click=navigate, args=(page,),
                          type="primary" if current == page else "secondary")
        if is_admin(user["id"]):  # DB check each run: promotions/demotions apply without re-login
            st.button("🛡️  Admin Panel", key="nav_admin", on_click=navigate, args=("admin",),
                      type="primary" if current == "admin" else "secondary")
        st.divider()
        st.button("🚪  Logout", key="nav_logout", on_click=logout)
