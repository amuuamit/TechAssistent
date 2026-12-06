"""Admin analytics. Every public function re-verifies in the DATABASE that the caller is an admin,
so a forged or stale session can never read other users' data.

Terminology (kept identical in the UI and in exports):
  question = one troubleshooting conversation (a problem a user brought to the AI)
  visit    = one successful sign-in
  solved / not solved = the user's own verdict ("Did this solve your problem?"); no verdict = pending
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import case, func, select

from config.settings import settings
from database.connection import session_scope
from database.models import (
    STATUS_SOLVED,
    STATUS_UNSOLVED,
    Conversation,
    LoginEvent,
    Message,
    SolutionReport,
    TokenUsage,
    User,
)
from database.repository import Repository

GRANULARITIES = ("Day", "Week", "Month")
STATUS_LABELS = {"solved": "Solved", "unsolved": "Not solved", "open": "Pending"}


class AdminAccessError(PermissionError):
    pass


# ---------------- time handling ----------------
def _tz():
    try:
        return ZoneInfo(settings.timezone)
    except Exception:  # noqa: BLE001
        return timezone.utc


def local_today() -> date:
    return datetime.now(_tz()).date()


def _utc_naive(d: date) -> datetime:
    """Local midnight of `d` as a naive UTC datetime (how the DB stores timestamps)."""
    return datetime.combine(d, time.min, tzinfo=_tz()).astimezone(timezone.utc).replace(tzinfo=None)


@dataclass(frozen=True)
class Period:
    """Inclusive range of LOCAL calendar dates (APP_TIMEZONE)."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.start > self.end:
            raise ValueError("Start date must be on or before the end date.")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def bounds_utc(self) -> Tuple[datetime, datetime]:
        """[start, end) as naive UTC datetimes for DB filtering."""
        return _utc_naive(self.start), _utc_naive(self.end + timedelta(days=1))

    def label(self) -> str:
        return f"{self.start:%d %b %Y} to {self.end:%d %b %Y}"


def preset_period(name: str, today: Optional[date] = None) -> Optional[Period]:
    today = today or local_today()
    return {
        "Last 7 days": Period(today - timedelta(days=6), today),
        "Last 30 days": Period(today - timedelta(days=29), today),
        "Last 90 days": Period(today - timedelta(days=89), today),
        "This month": Period(today.replace(day=1), today),
        "This year": Period(today.replace(month=1, day=1), today),
    }.get(name)


def resolve_granularity(choice: str, period: Period) -> str:
    """'Auto' picks a readable bucket size; 'Day' over a very long range is bumped to 'Week'."""
    if choice in (None, "Auto"):
        return "Day" if period.days <= 45 else ("Week" if period.days <= 200 else "Month")
    if choice == "Day" and period.days > 400:
        return "Week"
    return choice if choice in GRANULARITIES else "Day"


# ---------------- guard ----------------
def _require_admin(session, admin_id: int) -> None:
    if not admin_id or not Repository(session).is_admin(admin_id):
        raise AdminAccessError("Administrator access required.")


def is_admin(user_id: int) -> bool:
    with session_scope() as s:
        return Repository(s).is_admin(user_id)


def require_admin(user_id: int) -> None:
    with session_scope() as s:
        _require_admin(s, user_id)


def _local(series: pd.Series) -> pd.Series:
    """Naive-UTC datetimes -> naive local datetimes."""
    ser = pd.to_datetime(series)
    return ser.dt.tz_localize("UTC").dt.tz_convert(_tz()).dt.tz_localize(None)


def _i(v) -> int:
    return int(v or 0)  # MySQL returns Decimal for SUM(); normalise


def first_activity_date(admin_id: int) -> date:
    with session_scope() as s:
        _require_admin(s, admin_id)
        first = s.scalar(select(func.min(User.created_at)))
    if first is None:
        return local_today()
    return first.replace(tzinfo=timezone.utc).astimezone(_tz()).date()


# ---------------- KPIs ----------------
def overview(admin_id: int, period: Period) -> dict:
    start, end = period.bounds_utc()
    with session_scope() as s:
        _require_admin(s, admin_id)
        total_users = _i(s.scalar(select(func.count(User.id))))
        new_users = _i(s.scalar(select(func.count(User.id)).where(User.created_at >= start, User.created_at < end)))
        visits, active = s.execute(
            select(func.count(LoginEvent.id), func.count(func.distinct(LoginEvent.user_id))).where(
                LoginEvent.created_at >= start, LoginEvent.created_at < end
            )
        ).one()
        q = s.execute(
            select(
                func.count(Conversation.id),
                func.sum(case((Conversation.status == STATUS_SOLVED, 1), else_=0)),
                func.sum(case((Conversation.status == STATUS_UNSOLVED, 1), else_=0)),
            ).where(Conversation.created_at >= start, Conversation.created_at < end)
        ).one()
        t = s.execute(
            select(
                func.count(TokenUsage.id),
                func.sum(TokenUsage.prompt_tokens),
                func.sum(TokenUsage.completion_tokens),
                func.sum(TokenUsage.total_tokens),
            ).where(TokenUsage.created_at >= start, TokenUsage.created_at < end)
        ).one()
        reports = _i(
            s.scalar(
                select(func.count(SolutionReport.id)).where(
                    SolutionReport.created_at >= start, SolutionReport.created_at < end
                )
            )
        )
    questions, solved, unsolved = _i(q[0]), _i(q[1]), _i(q[2])
    rated = solved + unsolved
    calls, prompt, completion, total = _i(t[0]), _i(t[1]), _i(t[2]), _i(t[3])
    return {
        "total_users": total_users,
        "new_users": new_users,
        "active_users": _i(active),
        "visits": _i(visits),
        "questions": questions,
        "solved": solved,
        "unsolved": unsolved,
        "pending": questions - rated,
        "solve_rate": round(100 * solved / rated, 1) if rated else None,  # of questions the user rated
        "feedback_rate": round(100 * rated / questions, 1) if questions else None,
        "ai_calls": calls,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
        "avg_tokens_per_call": round(total / calls) if calls else 0,
        "reports": reports,
    }


# ---------------- tables ----------------
USER_COLUMNS = [
    "User ID", "Name", "Email", "Role", "Account", "Joined", "Last login", "Visits", "Questions", "Solved",
    "Not solved", "Pending", "Solve rate %", "Tokens used", "Prompt tokens", "Completion tokens", "AI calls",
    "Avg tokens / question", "Reports",
]


def users_table(admin_id: int, period: Period, user_id: Optional[int] = None) -> pd.DataFrame:
    """One row per user. Activity columns are limited to `period`; Joined / Last login are absolute."""
    start, end = period.bounds_utc()

    def window(col):
        return (col >= start, col < end)

    conv = (
        select(
            Conversation.user_id.label("uid"),
            func.count(Conversation.id).label("questions"),
            func.sum(case((Conversation.status == STATUS_SOLVED, 1), else_=0)).label("solved"),
            func.sum(case((Conversation.status == STATUS_UNSOLVED, 1), else_=0)).label("unsolved"),
        )
        .where(*window(Conversation.created_at))
        .group_by(Conversation.user_id)
        .subquery()
    )
    tok = (
        select(
            TokenUsage.user_id.label("uid"),
            func.sum(TokenUsage.prompt_tokens).label("prompt"),
            func.sum(TokenUsage.completion_tokens).label("completion"),
            func.sum(TokenUsage.total_tokens).label("total"),
            func.count(TokenUsage.id).label("calls"),
        )
        .where(*window(TokenUsage.created_at))
        .group_by(TokenUsage.user_id)
        .subquery()
    )
    vis = (
        select(LoginEvent.user_id.label("uid"), func.count(LoginEvent.id).label("visits"))
        .where(*window(LoginEvent.created_at))
        .group_by(LoginEvent.user_id)
        .subquery()
    )
    last = (
        select(LoginEvent.user_id.label("uid"), func.max(LoginEvent.created_at).label("last_login"))
        .group_by(LoginEvent.user_id)
        .subquery()
    )
    rep = (
        select(SolutionReport.user_id.label("uid"), func.count(SolutionReport.id).label("reports"))
        .where(*window(SolutionReport.created_at))
        .group_by(SolutionReport.user_id)
        .subquery()
    )
    stmt = (
        select(
            User.id, User.full_name, User.email, User.role, User.is_active, User.created_at,
            last.c.last_login, vis.c.visits, conv.c.questions, conv.c.solved, conv.c.unsolved,
            tok.c.total, tok.c.prompt, tok.c.completion, tok.c.calls, rep.c.reports,
        )
        .outerjoin(conv, conv.c.uid == User.id)
        .outerjoin(tok, tok.c.uid == User.id)
        .outerjoin(vis, vis.c.uid == User.id)
        .outerjoin(last, last.c.uid == User.id)
        .outerjoin(rep, rep.c.uid == User.id)
        .order_by(User.created_at.desc(), User.id.desc())
    )
    if user_id is not None:
        stmt = stmt.where(User.id == user_id)
    with session_scope() as s:
        _require_admin(s, admin_id)
        rows = s.execute(stmt).all()

    out = []
    for r in rows:
        questions, solved, unsolved = _i(r.questions), _i(r.solved), _i(r.unsolved)
        rated = solved + unsolved
        total = _i(r.total)
        out.append(
            {
                "User ID": r.id,
                "Name": r.full_name,
                "Email": r.email,
                "Role": "Admin" if r.role == "admin" else "User",
                "Account": "Active" if r.is_active else "Disabled",
                "Joined": r.created_at,
                "Last login": r.last_login,
                "Visits": _i(r.visits),
                "Questions": questions,
                "Solved": solved,
                "Not solved": unsolved,
                "Pending": questions - rated,
                "Solve rate %": round(100 * solved / rated, 1) if rated else None,
                "Tokens used": total,
                "Prompt tokens": _i(r.prompt),
                "Completion tokens": _i(r.completion),
                "AI calls": _i(r.calls),
                "Avg tokens / question": round(total / questions) if questions else 0,
                "Reports": _i(r.reports),
            }
        )
    df = pd.DataFrame(out, columns=USER_COLUMNS)
    for col in ("Joined", "Last login"):
        df[col] = _local(df[col]) if len(df) else pd.to_datetime(df[col])
    return df


QUESTION_COLUMNS = [
    "Question ID", "User ID", "User", "Email", "Question", "Status", "Asked on", "Last activity",
    "Messages sent", "Tokens used",
]


def questions_table(
    admin_id: int, period: Period, status: Optional[str] = None, user_id: Optional[int] = None
) -> pd.DataFrame:
    """One row per question (conversation) created in `period`. Shows the short title only - not chat content."""
    start, end = period.bounds_utc()
    msgs = (
        select(Message.conversation_id.label("cid"), func.count(Message.id).label("n"))
        .where(Message.role == "user")
        .group_by(Message.conversation_id)
        .subquery()
    )
    tok = (
        select(TokenUsage.conversation_id.label("cid"), func.sum(TokenUsage.total_tokens).label("tokens"))
        .where(TokenUsage.conversation_id.is_not(None))
        .group_by(TokenUsage.conversation_id)
        .subquery()
    )
    stmt = (
        select(
            Conversation.id, Conversation.user_id, User.full_name, User.email, Conversation.title,
            Conversation.status, Conversation.created_at, Conversation.updated_at, msgs.c.n, tok.c.tokens,
        )
        .join(User, User.id == Conversation.user_id)
        .outerjoin(msgs, msgs.c.cid == Conversation.id)
        .outerjoin(tok, tok.c.cid == Conversation.id)
        .where(Conversation.created_at >= start, Conversation.created_at < end)
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
    )
    if status:
        if status not in STATUS_LABELS:
            raise ValueError("Invalid status")
        stmt = stmt.where(Conversation.status == status)
    if user_id is not None:
        stmt = stmt.where(Conversation.user_id == user_id)
    with session_scope() as s:
        _require_admin(s, admin_id)
        rows = s.execute(stmt).all()
    df = pd.DataFrame(
        [
            {
                "Question ID": r.id,
                "User ID": r.user_id,
                "User": r.full_name,
                "Email": r.email,
                "Question": r.title,
                "Status": STATUS_LABELS.get(r.status, "Pending"),
                "Asked on": r.created_at,
                "Last activity": r.updated_at,
                "Messages sent": _i(r.n),
                "Tokens used": _i(r.tokens),
            }
            for r in rows
        ],
        columns=QUESTION_COLUMNS,
    )
    for col in ("Asked on", "Last activity"):
        df[col] = _local(df[col]) if len(df) else pd.to_datetime(df[col])
    return df


# ---------------- time series ----------------
SERIES_COLUMNS = ["Tokens", "Prompt tokens", "Completion tokens", "Questions", "Solved", "Not solved",
                  "Pending", "Visits", "New users"]


def _daily_sum(rows, columns, idx: pd.DatetimeIndex) -> pd.DataFrame:
    """rows: [(utc_datetime, v1, v2, ...)] -> per-LOCAL-day sums over every day of `idx` (zeros where empty)."""
    if not rows:
        return pd.DataFrame(0, index=idx, columns=columns)
    df = pd.DataFrame(rows, columns=["ts", *columns])
    df["day"] = _local(df["ts"]).dt.normalize()
    return df.groupby("day")[columns].sum().reindex(idx, fill_value=0)


def timeseries(admin_id: int, period: Period, granularity: str = "Day") -> pd.DataFrame:
    """Tokens / questions / visits / signups per Day, Week (Mon-start) or Month, zero-filled."""
    if granularity not in GRANULARITIES:
        raise ValueError("Invalid granularity")
    start, end = period.bounds_utc()
    with session_scope() as s:
        _require_admin(s, admin_id)
        tok = s.execute(
            select(TokenUsage.created_at, TokenUsage.prompt_tokens, TokenUsage.completion_tokens,
                   TokenUsage.total_tokens).where(TokenUsage.created_at >= start, TokenUsage.created_at < end)
        ).all()
        conv = s.execute(
            select(Conversation.created_at, Conversation.status).where(
                Conversation.created_at >= start, Conversation.created_at < end
            )
        ).all()
        visits = s.execute(
            select(LoginEvent.created_at).where(LoginEvent.created_at >= start, LoginEvent.created_at < end)
        ).all()
        users = s.execute(select(User.created_at).where(User.created_at >= start, User.created_at < end)).all()

    idx = pd.date_range(period.start, period.end, freq="D")
    t = _daily_sum([(r[0], r[1], r[2], r[3]) for r in tok], ["p", "c", "t"], idx)
    q = _daily_sum(
        [(r[0], 1, int(r[1] == STATUS_SOLVED), int(r[1] == STATUS_UNSOLVED)) for r in conv], ["n", "s", "u"], idx
    )
    v = _daily_sum([(r[0], 1) for r in visits], ["n"], idx)
    nu = _daily_sum([(r[0], 1) for r in users], ["n"], idx)
    daily = pd.DataFrame(
        {
            "Tokens": t["t"], "Prompt tokens": t["p"], "Completion tokens": t["c"],
            "Questions": q["n"], "Solved": q["s"], "Not solved": q["u"], "Pending": q["n"] - q["s"] - q["u"],
            "Visits": v["n"], "New users": nu["n"],
        },
        index=idx,
    )[SERIES_COLUMNS]
    if granularity == "Week":
        daily = daily.resample("W-MON", label="left", closed="left").sum()
    elif granularity == "Month":
        daily = daily.resample("MS").sum()
    daily.index.name = "Period"
    return daily.astype(int)


def tokens_by_model(admin_id: int, period: Period) -> pd.DataFrame:
    start, end = period.bounds_utc()
    with session_scope() as s:
        _require_admin(s, admin_id)
        rows = s.execute(
            select(
                TokenUsage.model, func.count(TokenUsage.id), func.sum(TokenUsage.prompt_tokens),
                func.sum(TokenUsage.completion_tokens), func.sum(TokenUsage.total_tokens),
            )
            .where(TokenUsage.created_at >= start, TokenUsage.created_at < end)
            .group_by(TokenUsage.model)
            .order_by(func.sum(TokenUsage.total_tokens).desc())
        ).all()
    return pd.DataFrame(
        [{"Model": r[0] or "(unknown)", "AI calls": _i(r[1]), "Prompt tokens": _i(r[2]),
          "Completion tokens": _i(r[3]), "Tokens used": _i(r[4])} for r in rows],
        columns=["Model", "AI calls", "Prompt tokens", "Completion tokens", "Tokens used"],
    )
