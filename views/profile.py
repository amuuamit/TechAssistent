import streamlit as st

from components.ui_components import format_dt, page_header, stat_card
from database.connection import session_scope
from database.repository import Repository
from services import auth_service
from utils.session import current_user


def render() -> None:
    user = current_user()
    uid = user["id"]
    page_header("My Profile", "Manage your account details and password.")
    profile = auth_service.get_profile(uid)
    if not profile:
        st.error("Account not found.")
        return
    with session_scope() as s:
        stats = Repository(s).stats(uid)

    c1, c2, c3 = st.columns(3)
    with c1:
        stat_card("Conversations", stats["conversations"], "💬")
    with c2:
        stat_card("Messages", stats["messages"], "✉️")
    with c3:
        stat_card("Reports", stats["reports"], "📄")

    st.markdown("##### Account")
    st.text_input("Email", value=profile["email"], disabled=True)
    st.text_input("Member since", value=format_dt(profile["created_at"]), disabled=True)
    with st.form("name_form"):
        name = st.text_input("Full name", value=profile["name"])
        if st.form_submit_button("Update name", type="primary"):
            res = auth_service.update_name(uid, name)
            if res.ok:
                st.session_state["user"]["name"] = name.strip()
                st.success(res.message)
            else:
                st.error(res.message)

    st.markdown("##### Change password")
    with st.form("pw_form", clear_on_submit=True):
        cur = st.text_input("Current password", type="password")
        new = st.text_input("New password", type="password")
        conf = st.text_input("Confirm new password", type="password")
        if st.form_submit_button("Change password", type="primary"):
            res = auth_service.change_password(uid, cur, new, conf)
            (st.success if res.ok else st.error)(res.message)
