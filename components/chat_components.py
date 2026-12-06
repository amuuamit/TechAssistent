import streamlit as st

from components.ui_components import esc, format_dt


def render_message(msg) -> None:
    if msg.role == "user":
        st.markdown(
            f'<div class="user-row"><div class="user-bubble">{esc(msg.content).replace(chr(10), "<br>")}'
            f'<div class="msg-time">{esc(format_dt(msg.created_at))}</div></div></div>',
            unsafe_allow_html=True,
        )
    else:
        with st.chat_message("assistant", avatar="🛠️"):
            st.markdown(msg.content)  # Markdown only; raw HTML is not rendered
            st.caption(format_dt(msg.created_at))
            with st.expander("📋 Copy response"):
                st.code(msg.content, language="markdown")  # code blocks have a built-in copy button
