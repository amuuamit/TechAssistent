import streamlit as st

from components.chat_components import render_message
from components.ui_components import esc, page_header
from utils.session import chat_service, current_user, open_chat, report_service
from utils.validators import MAX_PROBLEM_CHARS


def _handle_input(uid: int, cid) -> None:
    prompt = st.chat_input("Describe your problem or ask a follow-up question...", max_chars=MAX_PROBLEM_CHARS)
    if not prompt:
        return
    svc = chat_service()
    try:
        if cid is None:
            new_cid = svc.start_conversation(uid, prompt)
            open_chat(new_cid)
        else:
            svc.add_user_message(uid, cid, prompt)
            st.session_state.pop("ai_failed", None)
    except ValueError as exc:
        st.warning(str(exc))
        return
    st.rerun()


def _set_status(uid: int, cid: int, status: str) -> None:
    chat_service().set_status(uid, cid, status)


def _outcome_row(uid: int, cid: int, status: str) -> None:
    """Ask the user whether the problem got solved. This verdict feeds the admin analytics."""
    st.markdown("**Did this solve your problem?**")
    a, b, c = st.columns([1, 1.2, 3])
    a.button("✅ Solved", key=f"solved_{cid}", on_click=_set_status, args=(uid, cid, "solved"),
             type="primary" if status == "solved" else "secondary")
    b.button("❌ Not solved", key=f"unsolved_{cid}", on_click=_set_status, args=(uid, cid, "unsolved"),
             type="primary" if status == "unsolved" else "secondary")
    if status == "solved":
        c.caption("Marked as solved. Glad it worked!")
    elif status == "unsolved":
        c.caption("Marked as not solved. Reply below with what you see and we'll keep going.")


def _new_chat(uid: int) -> None:
    page_header("New troubleshooting", "Tell me what's wrong. Include the device, OS/version and any exact error message.")
    st.info("Tip: the more specific you are (model, OS version, error text), the better the answer. "
            "I can't run commands on your device, so I'll ask you to report what you see.")
    _handle_input(uid, None)


def render() -> None:
    uid = current_user()["id"]
    cid = st.session_state.get("current_cid")
    svc = chat_service()
    conv = svc.get_conversation(uid, cid) if cid is not None else None
    if cid is not None and conv is None:
        st.session_state["current_cid"] = None
        st.warning("That conversation could not be found.")
        cid = None
    if conv is None:
        _new_chat(uid)
        return

    st.markdown(f'<h2 class="page-title">{esc(conv.title)}</h2>', unsafe_allow_html=True)
    b1, b2, b3, b4, _ = st.columns([1, 1.2, 1.2, 1, 2])

    with b1.popover("✏️ Rename"):
        new_title = st.text_input("Title", value=conv.title, key=f"rn_{cid}", max_chars=120)
        if st.button("Save", key=f"rn_save_{cid}"):
            if svc.rename(uid, cid, new_title):
                st.rerun()
            st.warning("Title can't be empty.")

    if b2.button("📄 PDF report", key=f"pdf_{cid}"):
        try:
            info = report_service().generate_report(uid, cid)
            st.session_state["report_ready"] = (cid, info.id)
        except ValueError as exc:
            st.warning(str(exc))
        except Exception:  # noqa: BLE001
            st.error("Could not generate the report. Please try again.")

    if b3.button("🔄 Regenerate", key=f"regen_{cid}"):
        st.session_state["regen"] = cid

    with b4.popover("🗑️ Delete"):
        st.warning("This permanently deletes the conversation and its messages. Reports you already generated are kept.")
        if st.button("Yes, delete", key=f"del_{cid}", type="primary"):
            svc.delete(uid, cid)
            st.session_state["current_cid"] = None
            st.session_state["flash"] = "Conversation deleted."
            st.rerun()

    ready = st.session_state.get("report_ready")
    if ready and ready[0] == cid:
        data = report_service().read_report(uid, ready[1])
        if data:
            st.download_button("⬇️ Download PDF", data=data[1], file_name=f"techsolve_report_{ready[1]}.pdf",
                               mime="application/pdf", key=f"dl_{ready[1]}")

    messages = svc.list_messages(uid, cid)
    for m in messages:
        render_message(m)

    level = st.session_state.get("skill_level", "Intermediate")
    regen = st.session_state.pop("regen", None) == cid  # pop() => runs once per click
    pending = bool(messages) and messages[-1].role == "user"
    failed = st.session_state.get("ai_failed") == cid

    if (pending and not failed) or (regen and not pending):
        with st.chat_message("assistant", avatar="🛠️"):
            with st.spinner("Analyzing your problem..."):
                ok, err = svc.generate_reply(uid, cid, level, regenerate=regen and not pending)
        if ok:
            st.session_state.pop("ai_failed", None)
        else:
            st.session_state["ai_failed"] = cid
            st.session_state["ai_error"] = err
        st.rerun()

    if failed:
        st.error(st.session_state.get("ai_error", "The AI could not respond."))
        st.caption("Your message was saved. You can retry without retyping it.")
        if st.button("🔁 Retry", key=f"retry_{cid}"):
            st.session_state.pop("ai_failed", None)
            st.rerun()

    if messages and messages[-1].role == "assistant" and not failed:
        _outcome_row(uid, cid, svc.get_conversation(uid, cid).status)

    _handle_input(uid, cid)
