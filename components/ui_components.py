import html
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from config.settings import settings


def esc(text) -> str:
    return html.escape(str(text))


def format_dt(dt: datetime) -> str:
    try:
        tz = ZoneInfo(settings.timezone)
    except Exception:  # noqa: BLE001
        tz = timezone.utc
    return dt.replace(tzinfo=timezone.utc).astimezone(tz).strftime("%d %b %Y, %I:%M %p")


def brand_block(subtitle: str = "") -> None:
    st.markdown(
        f'<div class="brand"><span class="brand-logo">🛠️</span><span class="brand-name">TechSolve <b>AI</b></span></div>'
        f'<p class="brand-sub">{esc(subtitle)}</p>',
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str = "") -> None:
    st.markdown(f'<h1 class="page-title">{esc(title)}</h1>', unsafe_allow_html=True)
    if subtitle:
        st.markdown(f'<p class="page-sub">{esc(subtitle)}</p>', unsafe_allow_html=True)


def stat_card(label: str, value, icon: str) -> None:
    st.markdown(
        f'<div class="glass stat"><div class="stat-icon">{icon}</div>'
        f'<div class="stat-value">{esc(value)}</div><div class="stat-label">{esc(label)}</div></div>',
        unsafe_allow_html=True,
    )


def flash() -> None:
    msg = st.session_state.pop("flash", None)
    if msg:
        st.success(msg)


def _set_page(key: str, page: int) -> None:
    st.session_state[key] = max(0, page)


def pagination(key: str, total: int, page_size: int = 10) -> int:
    """Render Prev/Next controls; return the row offset for the current page."""
    pages = max(1, math.ceil(total / page_size))
    page = min(st.session_state.get(key, 0), pages - 1)
    st.session_state[key] = page
    c1, c2, c3 = st.columns([1, 2, 1])
    c1.button("← Previous", key=f"{key}_prev", disabled=page <= 0, on_click=_set_page, args=(key, page - 1))
    c2.markdown(f'<div class="pager">Page {page + 1} of {pages} · {total} total</div>', unsafe_allow_html=True)
    c3.button("Next →", key=f"{key}_next", disabled=page >= pages - 1, on_click=_set_page, args=(key, page + 1))
    return page * page_size
