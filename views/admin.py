"""Admin panel: who uses the app, how many problems get solved, and what the AI costs in tokens."""
from datetime import timedelta
from typing import Optional, Tuple

import pandas as pd
import streamlit as st

from components.ui_components import page_header, stat_card
from config.settings import settings
from services import admin_service as admin
from services import export_service
from services.admin_service import AdminAccessError, Period
from utils.session import current_user

PRESETS = ["Last 7 days", "Last 30 days", "Last 90 days", "This month", "This year", "All time", "Custom range"]
STATUS_FILTERS = ["All", "Solved", "Not solved", "Pending"]
SOLVED_GREEN, NOT_SOLVED_RED, PENDING_GREY = "#2ecc71", "#ff5c5c", "#8a94b8"

DT = st.column_config.DatetimeColumn
USER_VIEW_COLUMNS = ["Name", "Email", "Role", "Account", "Joined", "Last login", "Visits", "Questions", "Solved",
                     "Not solved", "Pending", "Solve rate %", "Tokens used", "Avg tokens / question", "Reports"]


def _n(value) -> str:
    return f"{value:,}"


def _pct(value) -> str:
    return "—" if value is None or pd.isna(value) else f"{value}%"


def _pick_period(uid: int) -> Tuple[Optional[Period], str]:
    c1, c2, c3 = st.columns([2, 2, 1])
    choice = c1.selectbox("Period", PRESETS, index=1, key="adm_period")
    gran_choice = c2.selectbox("Chart grouping", ["Auto", "Day", "Week", "Month"], key="adm_gran")
    c3.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    c3.button("🔄 Refresh", key="adm_refresh")  # any click reruns the page, which re-queries the DB

    today = admin.local_today()
    if choice == "All time":
        period: Optional[Period] = Period(admin.first_activity_date(uid), today)
    elif choice == "Custom range":
        picked = st.date_input("Date range", value=(today - timedelta(days=29), today), max_value=today,
                               key="adm_custom")
        if not isinstance(picked, (tuple, list)) or len(picked) != 2:
            st.info("Pick both a start and an end date.")
            return None, "Day"
        period = Period(picked[0], picked[1])
    else:
        period = admin.preset_period(choice)
    assert period is not None
    gran = admin.resolve_granularity(gran_choice, period)
    st.caption(f"Showing **{period.label()}** ({period.days} day{'s' if period.days != 1 else ''}) · "
               f"charts grouped by {gran.lower()} · times in {settings.timezone}")
    return period, gran


def _kpis(k: dict) -> None:
    c = st.columns(4)
    with c[0]: stat_card("Total users", _n(k["total_users"]), "👥")
    with c[1]: stat_card("New sign-ups", _n(k["new_users"]), "🆕")
    with c[2]: stat_card("Active users", _n(k["active_users"]), "🟢")
    with c[3]: stat_card("Visits (sign-ins)", _n(k["visits"]), "🚪")
    c = st.columns(4)
    with c[0]: stat_card("Questions asked", _n(k["questions"]), "❓")
    with c[1]: stat_card("Solved", _n(k["solved"]), "✅")
    with c[2]: stat_card("Not solved", _n(k["unsolved"]), "❌")
    with c[3]: stat_card("Pending (no verdict)", _n(k["pending"]), "⏳")
    c = st.columns(4)
    with c[0]: stat_card("Total tokens", _n(k["total_tokens"]), "🔢")
    with c[1]: stat_card("Prompt tokens", _n(k["prompt_tokens"]), "📥")
    with c[2]: stat_card("Completion tokens", _n(k["completion_tokens"]), "📤")
    with c[3]: stat_card("Solve rate", _pct(k["solve_rate"]), "🎯")
    if k["questions"]:
        st.caption(
            f"Solve rate = solved ÷ (solved + not solved). Only {_pct(k['feedback_rate'])} of questions have a verdict "
            f"from the user so far, so treat the rate as indicative until more users give feedback."
        )


def _overview_tab(series: pd.DataFrame, k: dict) -> None:
    if not (k["questions"] or k["visits"] or k["total_tokens"] or k["new_users"]):
        st.info("No activity in this period.")
        return
    st.markdown("##### Tokens used over time")
    st.bar_chart(series[["Tokens"]])
    a, b = st.columns(2)
    with a:
        st.markdown("##### Question outcomes")
        st.bar_chart(series[["Solved", "Not solved", "Pending"]], color=[SOLVED_GREEN, NOT_SOLVED_RED, PENDING_GREY])
    with b:
        st.markdown("##### Visits and new sign-ups")
        st.line_chart(series[["Visits", "New users"]], color=["#4f8cff", "#ffb347"])


def _users_tab(admin_id: int, users: pd.DataFrame) -> None:
    c1, c2 = st.columns([2, 1])
    search = c1.text_input("Search users", placeholder="name or email", key="adm_user_search")
    sort = c2.selectbox("Sort by", ["Joined (newest)", "Tokens used", "Questions", "Visits", "Last login",
                                    "Solve rate %"], key="adm_user_sort")
    view = users
    if search.strip():
        q = search.strip()
        view = view[view["Name"].str.contains(q, case=False, regex=False)
                    | view["Email"].str.contains(q, case=False, regex=False)]
    if sort != "Joined (newest)":
        view = view.sort_values(sort, ascending=False, na_position="last")
    st.caption(f"{len(view)} of {len(users)} users · activity columns cover the selected period")
    st.dataframe(
        view[USER_VIEW_COLUMNS], hide_index=True,
        column_config={
            "Joined": DT(format="DD MMM YYYY, hh:mm a"),
            "Last login": DT(format="DD MMM YYYY, hh:mm a"),
            "Solve rate %": st.column_config.ProgressColumn("Solve rate %", min_value=0, max_value=100, format="%.1f%%"),
        },
    )

    st.markdown("##### User detail (lifetime)")
    ids = list(users["User ID"])
    labels = {int(r["User ID"]): f"{r['Name']} — {r['Email']}" for _, r in users.iterrows()}
    chosen = st.selectbox("Choose a user", ids, index=None, placeholder="Select a user to see all their activity",
                          format_func=lambda i: labels.get(int(i), str(i)), key="adm_user_pick")
    if chosen is None:
        return
    lifetime = admin.Period(admin.first_activity_date(admin_id), admin.local_today())
    r = admin.users_table(admin_id, lifetime, user_id=int(chosen)).iloc[0]
    m = st.columns(5)
    m[0].metric("Visits", _n(int(r["Visits"])))
    m[1].metric("Questions", _n(int(r["Questions"])))
    m[2].metric("Solved / Not solved", f"{int(r['Solved'])} / {int(r['Not solved'])}")
    m[3].metric("Tokens used", _n(int(r["Tokens used"])))
    m[4].metric("Reports", _n(int(r["Reports"])))
    joined = r["Joined"].strftime("%d %b %Y") if pd.notna(r["Joined"]) else "—"
    last = r["Last login"].strftime("%d %b %Y, %I:%M %p") if pd.notna(r["Last login"]) else "never"
    st.caption(f"{r['Role']} · {r['Account']} · joined {joined} · last login {last} · "
               f"solve rate {_pct(r['Solve rate %'])} · {_n(int(r['AI calls']))} AI calls "
               f"({_n(int(r['Prompt tokens']))} prompt + {_n(int(r['Completion tokens']))} completion tokens)")
    theirs = admin.questions_table(admin_id, lifetime, user_id=int(chosen))
    st.dataframe(theirs[["Question", "Status", "Asked on", "Messages sent", "Tokens used"]], hide_index=True,
                 column_config={"Asked on": DT(format="DD MMM YYYY, hh:mm a")})


def _filter_questions(df: pd.DataFrame, status: str, search: str = "") -> pd.DataFrame:
    if status != "All":
        df = df[df["Status"] == status]
    if search.strip():
        q = search.strip()
        df = df[df["Question"].str.contains(q, case=False, regex=False)
                | df["User"].str.contains(q, case=False, regex=False)
                | df["Email"].str.contains(q, case=False, regex=False)]
    return df


def _questions_tab(questions: pd.DataFrame) -> None:
    c1, c2 = st.columns([1, 2])
    status = c1.selectbox("Status", STATUS_FILTERS, key="adm_q_status")
    search = c2.text_input("Search question or user", key="adm_q_search")
    view = _filter_questions(questions, status, search)
    counts = questions["Status"].value_counts()
    st.caption(f"{len(view)} of {len(questions)} questions · Solved {counts.get('Solved', 0)} · "
               f"Not solved {counts.get('Not solved', 0)} · Pending {counts.get('Pending', 0)}")
    shown = view.head(1000)
    st.dataframe(shown[["Question", "User", "Email", "Status", "Asked on", "Messages sent", "Tokens used"]],
                 hide_index=True, column_config={"Asked on": DT(format="DD MMM YYYY, hh:mm a")})
    if len(view) > len(shown):
        st.caption(f"Showing the newest {len(shown)}. Use the Export tab to download all {len(view)}.")
    st.caption("Only the short question title is shown here, not the private chat contents.")


def _tokens_tab(series: pd.DataFrame, users: pd.DataFrame, models: pd.DataFrame, k: dict) -> None:
    m = st.columns(4)
    m[0].metric("Total tokens", _n(k["total_tokens"]))
    m[1].metric("AI calls", _n(k["ai_calls"]))
    m[2].metric("Avg tokens / call", _n(k["avg_tokens_per_call"]))
    m[3].metric("Avg tokens / question", _n(round(k["total_tokens"] / k["questions"])) if k["questions"] else "—")
    if not k["total_tokens"]:
        st.info("No token usage recorded in this period. Usage is recorded from the moment this feature was "
                "deployed; earlier AI replies were not tracked.")
        return
    st.markdown("##### Tokens over time (prompt vs completion)")
    st.bar_chart(series[["Prompt tokens", "Completion tokens"]])

    st.markdown("##### Tokens per user")
    per_user = users[users["Tokens used"] > 0][
        ["Name", "Email", "Tokens used", "Prompt tokens", "Completion tokens", "AI calls", "Avg tokens / question"]
    ].sort_values("Tokens used", ascending=False)
    per_user.insert(3, "Share %", (100 * per_user["Tokens used"] / k["total_tokens"]).round(1))
    top = per_user.head(10).assign(User=lambda d: d["Name"].str.slice(0, 24)).set_index("User")["Tokens used"]
    st.bar_chart(top, horizontal=True)
    st.dataframe(per_user, hide_index=True,
                 column_config={"Share %": st.column_config.ProgressColumn("Share %", min_value=0, max_value=100,
                                                                           format="%.1f%%")})
    st.markdown("##### Tokens per model")
    st.dataframe(models, hide_index=True)


def _export_tab(admin_id: int, period: Period, gran: str, users: pd.DataFrame, questions: pd.DataFrame,
                series: pd.DataFrame) -> None:
    st.caption("Exports cover the selected period. They contain personal data (names and emails) - store and "
               "share them accordingly.")
    stem = lambda kind: export_service.file_stem(kind, period)  # noqa: E731

    st.markdown("##### Users report")
    st.caption("One row per user: visits, questions, solved / not solved, tokens, reports, last login.")
    st.download_button("⬇️ Download users (CSV)", export_service.to_csv_bytes(users), f"{stem('users')}.csv",
                       "text/csv", key="dl_users")

    st.markdown("##### Questions report")
    status = st.selectbox("Include", STATUS_FILTERS, key="adm_export_status",
                          help="Pick Solved or Not solved to download just that list.")
    subset = _filter_questions(questions, status)
    suffix = {"All": "questions", "Solved": "questions_solved", "Not solved": "questions_not_solved",
              "Pending": "questions_pending"}[status]
    st.download_button(f"⬇️ Download questions - {status.lower()} ({len(subset)} rows, CSV)",
                       export_service.to_csv_bytes(subset), f"{stem(suffix)}.csv", "text/csv", key="dl_questions")

    st.markdown(f"##### Token usage by {gran.lower()}")
    st.download_button("⬇️ Download token usage over time (CSV)",
                       export_service.to_csv_bytes(series[["Tokens", "Prompt tokens", "Completion tokens"]]),
                       f"{stem('tokens_by_' + gran.lower())}.csv", "text/csv", key="dl_tokens")

    st.markdown("##### Full workbook (Excel)")
    st.caption("Summary, Users, Questions, Solved, Not solved, Pending, Tokens over time, Tokens by user and by model "
               "- one sheet each.")
    cache_key = (period.start, period.end, gran)
    if st.button("Prepare Excel workbook", key="adm_prepare_xlsx"):
        with st.spinner("Building workbook..."):
            st.session_state["adm_xlsx"] = (cache_key, export_service.build_workbook(admin_id, period, gran))
    ready = st.session_state.get("adm_xlsx")
    if ready and ready[0] == cache_key:
        st.download_button("⬇️ Download workbook (.xlsx)", ready[1], f"{stem('admin_report')}.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="dl_xlsx")
    elif ready:
        st.caption("The prepared workbook is for a different period - prepare it again.")


def render() -> None:
    admin_id = current_user()["id"]
    try:
        admin.require_admin(admin_id)  # checked against the database on every render
    except AdminAccessError:
        st.error("You don't have access to this page.")
        return

    page_header("Admin Panel", "Usage, problem outcomes and token spend across all users.")
    period, gran = _pick_period(admin_id)
    if period is None:
        return

    try:
        kpis = admin.overview(admin_id, period)
        users = admin.users_table(admin_id, period)
        questions = admin.questions_table(admin_id, period)
        series = admin.timeseries(admin_id, period, gran)
        models = admin.tokens_by_model(admin_id, period)
    except AdminAccessError:
        st.error("You don't have access to this page.")
        return

    _kpis(kpis)
    t1, t2, t3, t4, t5 = st.tabs(["📈 Overview", "👥 Users", "❓ Questions", "🔢 Tokens", "⬇️ Export"])
    with t1:
        _overview_tab(series, kpis)
    with t2:
        _users_tab(admin_id, users)
    with t3:
        _questions_tab(questions)
    with t4:
        _tokens_tab(series, users, models, kpis)
    with t5:
        _export_tab(admin_id, period, gran, users, questions, series)
