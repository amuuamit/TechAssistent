import streamlit as st

from components.ui_components import esc, flash, format_dt, page_header, pagination
from database.connection import session_scope
from database.repository import Repository
from utils.session import current_user, report_service


def render() -> None:
    uid = current_user()["id"]
    page_header("My Reports", "Download or delete the PDF solution reports you generated.")
    flash()
    with session_scope() as s:
        total = Repository(s).count_reports(uid)
    offset = pagination("rep_page", total, 10)
    with session_scope() as s:
        reports = list(Repository(s).list_reports(uid, 10, offset))
    if not reports:
        st.info("No reports yet. Open a conversation and click “PDF report”.")
    svc = report_service()
    for r in reports:
        a, b, c = st.columns([5, 1.4, 1])
        a.markdown(f'<div class="glass row"><b>{esc(r.report_title)}</b><br><span class="muted">'
                   f'Report #{r.id} · {esc(format_dt(r.created_at))}</span></div>', unsafe_allow_html=True)
        data = svc.read_report(uid, r.id)
        if data:
            b.download_button("⬇️ PDF", data=data[1], file_name=f"techsolve_report_{r.id}.pdf",
                              mime="application/pdf", key=f"r_dl_{r.id}")
        else:
            b.caption("File missing")
        with c.popover("🗑️"):
            st.warning("Delete this report permanently?")
            if st.button("Yes, delete", key=f"r_del_{r.id}", type="primary"):
                svc.delete_report(uid, r.id)
                st.session_state["flash"] = "Report deleted."
                st.rerun()
