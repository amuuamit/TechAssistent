import streamlit as st

from components.ui_components import esc, flash, format_dt, page_header, pagination
from database.connection import session_scope
from database.repository import Repository
from utils.session import chat_service, current_user, open_chat

PAGE_SIZE = 10


def render() -> None:
    uid = current_user()["id"]
    page_header("Chat History", "Search, reopen or delete your previous troubleshooting sessions.")
    flash()
    c1, c2 = st.columns([2, 2])
    search = c1.text_input("Search by title", key="hist_search", placeholder="e.g. wifi")
    dates = c2.date_input("Filter by date", value=(), key="hist_dates")
    d_from = dates[0] if len(dates) >= 1 else None
    d_to = dates[1] if len(dates) == 2 else d_from

    sig = (search, d_from, d_to)
    if st.session_state.get("hist_sig") != sig:
        st.session_state["hist_sig"] = sig
        st.session_state["hist_page"] = 0

    with session_scope() as s:
        total = Repository(s).count_conversations(uid, search, d_from, d_to)
    offset = pagination("hist_page", total, PAGE_SIZE)
    with session_scope() as s:
        convs = list(Repository(s).list_conversations(uid, search, d_from, d_to, PAGE_SIZE, offset))

    if not convs:
        st.info("No conversations found.")
    for conv in convs:
        a, b, c = st.columns([5, 1, 1])
        a.markdown(f'<div class="glass row"><b>{esc(conv.title)}</b><br><span class="muted">'
                   f'Updated {esc(format_dt(conv.updated_at))}</span></div>', unsafe_allow_html=True)
        b.button("Open", key=f"h_open_{conv.id}", on_click=open_chat, args=(conv.id,))
        with c.popover("🗑️"):
            st.warning("Delete this conversation permanently?")
            if st.button("Yes, delete", key=f"h_del_{conv.id}", type="primary"):
                chat_service().delete(uid, conv.id)
                st.session_state["flash"] = "Conversation deleted."
                st.rerun()
