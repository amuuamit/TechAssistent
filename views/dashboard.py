import streamlit as st

from components.ui_components import esc, format_dt, page_header, stat_card
from database.connection import session_scope
from database.repository import Repository
from utils.session import chat_service, current_user, open_chat
from utils.validators import MAX_PROBLEM_CHARS

CATEGORIES = [
    ("Hardware", "🖥️", "PCs, laptops, components"),
    ("Software", "💿", "Install & configuration"),
    ("Network", "📡", "Wi-Fi, LAN, VPN"),
    ("Operating System", "🪟", "Windows, Linux, macOS"),
    ("Programming Errors", "🐞", "Bugs, stack traces"),
    ("Mobile & Devices", "📱", "Phones, printers, peripherals"),
]


def _pick(category: str) -> None:
    st.session_state["problem_input"] = f"[{category}] "


def render() -> None:
    user = current_user()
    uid = user["id"]
    st.markdown(f'<p class="welcome">Welcome back, {esc(user["name"].split()[0])} 👋</p>', unsafe_allow_html=True)
    page_header("How can I help you today?", "Describe your technical problem and get a safe, step-by-step guide.")

    st.text_area("Describe your problem", key="problem_input", height=130, max_chars=MAX_PROBLEM_CHARS,
                 placeholder="e.g. My laptop (Dell Inspiron, Windows 11) won't connect to Wi-Fi after the latest update...",
                 label_visibility="collapsed")
    if st.button("Start Troubleshooting", type="primary"):
        text = st.session_state.get("problem_input", "").strip()
        if len(text) < 10:
            st.warning("Please describe the problem in a bit more detail.")
        else:
            try:
                cid = chat_service().start_conversation(uid, text)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state.pop("problem_input", None)
                open_chat(cid)
                st.rerun()

    st.markdown("##### Categories")
    cols = st.columns(3)
    for i, (name, icon, desc) in enumerate(CATEGORIES):
        with cols[i % 3]:
            st.button(f"{icon}  {name}", key=f"cat_{i}", on_click=_pick, args=(name,))
            st.caption(desc)

    with session_scope() as s:
        repo = Repository(s)
        stats = repo.stats(uid)
        recent = list(repo.list_conversations(uid, limit=5))

    c1, c2, c3 = st.columns(3)
    with c1:
        stat_card("Total Conversations", stats["conversations"], "💬")
    with c2:
        stat_card("Problems Solved", stats["solved"], "✅")
    with c3:
        stat_card("Reports Generated", stats["reports"], "📄")

    st.markdown("##### Recent troubleshooting")
    if not recent:
        st.info("No conversations yet. Describe a problem above to get started.")
    for conv in recent:
        a, b = st.columns([5, 1])
        a.markdown(f'<div class="glass row"><b>{esc(conv.title)}</b><br><span class="muted">'
                   f'{esc(format_dt(conv.updated_at))}</span></div>', unsafe_allow_html=True)
        b.button("Open", key=f"recent_{conv.id}", on_click=open_chat, args=(conv.id,))
