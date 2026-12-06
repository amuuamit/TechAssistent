import itertools
from datetime import datetime, timedelta
from io import BytesIO

import pandas as pd
import pytest
from sqlalchemy import create_engine, inspect, text

from config.settings import settings
from database.connection import _migrate, session_scope
from database.models import Conversation, LoginEvent, TokenUsage, utcnow
from database.repository import Repository
from services import admin_service as admin
from services import auth_service, export_service
from services.admin_service import AdminAccessError, Period
from services.ai_service import AIResult, AIService, Completion, OpenAIProvider, LLMProvider
from services.chat_service import ChatService

_n = itertools.count()
PW = "Str0ng!Pass"


class TokenAI:
    """Fake AI that reports token usage like an LLM provider does."""

    def __init__(self, prompt=100, completion=50, fail=False):
        self.prompt, self.completion, self.fail = prompt, completion, fail

    def generate(self, history, skill_level="Intermediate"):
        from services.ai_service import AIServiceError

        if self.fail:
            raise AIServiceError("down")
        return AIResult(content="answer", provider="fake", model="fake-model", latency_ms=1,
                        prompt_tokens=self.prompt, completion_tokens=self.completion)


def new_user(prefix="adm"):
    email = f"{prefix}{next(_n)}@example.com"
    assert auth_service.register("Test User", email, PW, PW).ok
    return auth_service.login(email, PW).data


def make_admin(user):
    with session_scope() as s:
        Repository(s).set_role(user["id"], "admin")
    return user


def today_period(days=30):
    t = admin.local_today()
    return Period(t - timedelta(days=days), t)


def row(df, uid):
    r = df[df["User ID"] == uid]
    assert len(r) == 1
    return r.iloc[0]


# ---------------- access control ----------------
def test_every_admin_function_rejects_non_admins():
    user, p = new_user(), today_period()
    calls = [
        lambda: admin.overview(user["id"], p),
        lambda: admin.users_table(user["id"], p),
        lambda: admin.questions_table(user["id"], p),
        lambda: admin.timeseries(user["id"], p, "Day"),
        lambda: admin.tokens_by_model(user["id"], p),
        lambda: admin.first_activity_date(user["id"]),
        lambda: export_service.build_workbook(user["id"], p, "Day"),
    ]
    for call in calls:
        with pytest.raises(AdminAccessError):
            call()
    with pytest.raises(AdminAccessError):
        admin.overview(0, p)
    with pytest.raises(AdminAccessError):
        admin.overview(999999, p)


def test_admin_status_is_read_from_db_and_revocable():
    u = new_user()
    assert admin.is_admin(u["id"]) is False
    make_admin(u)
    assert admin.is_admin(u["id"]) is True
    admin.overview(u["id"], today_period())
    with session_scope() as s:
        Repository(s).set_role(u["id"], "user")
    with pytest.raises(AdminAccessError):
        admin.overview(u["id"], today_period())


def test_new_registrations_are_never_admin():
    assert auth_service.login(new_user()["email"], PW).data["role"] == "user"


# ---------------- tokens ----------------
def test_tokens_recorded_per_user_including_regenerate_but_not_failures():
    adm, u = make_admin(new_user()), new_user()
    svc = ChatService(TokenAI(100, 50))
    cid = svc.start_conversation(u["id"], "Laptop battery drains very fast")
    assert svc.generate_reply(u["id"], cid)[0]
    assert svc.generate_reply(u["id"], cid, regenerate=True)[0]       # regenerate costs tokens too
    cid2 = ChatService(TokenAI(fail=True)).start_conversation(u["id"], "Second problem that fails")
    assert ChatService(TokenAI(fail=True)).generate_reply(u["id"], cid2)[0] is False  # no usage recorded

    r = row(admin.users_table(adm["id"], today_period()), u["id"])
    assert (r["Tokens used"], r["Prompt tokens"], r["Completion tokens"], r["AI calls"]) == (300, 200, 100, 2)
    assert r["Questions"] == 2 and r["Avg tokens / question"] == 150


def test_tokens_survive_conversation_deletion():
    adm, u = make_admin(new_user()), new_user()
    svc = ChatService(TokenAI(10, 5))
    cid = svc.start_conversation(u["id"], "Printer jams on every page")
    svc.generate_reply(u["id"], cid)
    assert svc.delete(u["id"], cid)
    r = row(admin.users_table(adm["id"], today_period()), u["id"])
    assert r["Tokens used"] == 15 and r["Questions"] == 0


def test_openai_provider_captures_usage():
    class Usage:
        prompt_tokens, completion_tokens = 11, 7

    class Resp:
        usage = Usage()
        choices = [type("C", (), {"message": type("M", (), {"content": " hi "})()})()]

    class Client:
        chat = type("Chat", (), {"completions": type("Co", (), {"create": staticmethod(lambda **k: Resp())})()})()

    p = object.__new__(OpenAIProvider)
    p._client = Client()
    out = p.complete("sys", [{"role": "user", "content": "x"}])
    assert (out.text, out.prompt_tokens, out.completion_tokens) == ("hi", 11, 7)


def test_ai_service_accepts_plain_string_and_completion_providers():
    from services.ai_service import ChatMessage

    class Plain(LLMProvider):
        def complete(self, system, messages):
            return "plain"

    class Rich(LLMProvider):
        def complete(self, system, messages):
            return Completion(text="rich", prompt_tokens=3, completion_tokens=4)

    h = [ChatMessage(role="user", content="hi")]
    assert AIService(Plain()).generate(h).total_tokens == 0
    r = AIService(Rich()).generate(h)
    assert (r.content, r.total_tokens) == ("rich", 7)


# ---------------- solved / not solved ----------------
def test_status_flow_isolation_and_reopen_on_followup():
    adm, a, b = make_admin(new_user()), new_user(), new_user()
    svc = ChatService(TokenAI())
    cid = svc.start_conversation(a["id"], "Wi-Fi disconnects every hour")
    svc.generate_reply(a["id"], cid)

    assert svc.set_status(b["id"], cid, "solved") is False             # other user cannot touch it
    with pytest.raises(ValueError):
        svc.set_status(a["id"], cid, "banana")
    assert svc.set_status(a["id"], cid, "solved")
    r = row(admin.users_table(adm["id"], today_period()), a["id"])
    assert (r["Solved"], r["Not solved"], r["Pending"], r["Solve rate %"]) == (1, 0, 0, 100.0)

    assert svc.set_status(a["id"], cid, "unsolved")
    r = row(admin.users_table(adm["id"], today_period()), a["id"])
    assert (r["Solved"], r["Not solved"]) == (0, 1)

    svc.add_user_message(a["id"], cid, "Actually it still happens, here is the log")
    assert svc.get_conversation(a["id"], cid).status == "open"          # follow-up reopens
    r = row(admin.users_table(adm["id"], today_period()), a["id"])
    assert (r["Solved"], r["Not solved"], r["Pending"]) == (0, 0, 1) and pd.isna(r["Solve rate %"])


def test_questions_table_filter_and_user_stats():
    adm, u = make_admin(new_user()), new_user()
    svc = ChatService(TokenAI(20, 10))
    ids = [svc.start_conversation(u["id"], f"Problem number {i} with my PC") for i in range(3)]
    for cid in ids:
        svc.generate_reply(u["id"], cid)
    svc.set_status(u["id"], ids[0], "solved")
    svc.set_status(u["id"], ids[1], "unsolved")

    p = today_period()
    q = admin.questions_table(adm["id"], p, user_id=u["id"])
    assert sorted(q["Status"]) == ["Not solved", "Pending", "Solved"]
    assert set(q["Tokens used"]) == {30}
    assert list(admin.questions_table(adm["id"], p, status="solved", user_id=u["id"])["Status"]) == ["Solved"]
    with pytest.raises(ValueError):
        admin.questions_table(adm["id"], p, status="nope")


# ---------------- visits ----------------
def test_each_login_counts_as_a_visit():
    adm, u = make_admin(new_user()), new_user()          # new_user() already logged in once
    for _ in range(2):
        assert auth_service.login(u["email"], PW).ok
    assert not auth_service.login(u["email"], "Wrong!Pass1").ok       # failed login is not a visit
    r = row(admin.users_table(adm["id"], today_period()), u["id"])
    assert r["Visits"] == 3 and pd.notna(r["Last login"])


# ---------------- periods / time zones ----------------
def _add_tokens(uid, when, total):
    with session_scope() as s:
        s.add(TokenUsage(user_id=uid, model="m", prompt_tokens=total, completion_tokens=0, total_tokens=total,
                         created_at=when))


def test_period_filter_and_local_timezone_boundary(monkeypatch):
    monkeypatch.setattr(settings, "timezone", "Asia/Kolkata")
    adm, u = make_admin(new_user()), new_user()
    # 2026-12-05 19:00 UTC == 2026-12-06 00:30 IST -> belongs to the 6th for an Indian admin
    _add_tokens(u["id"], datetime(2026, 12, 5, 19, 0), 500)
    _add_tokens(u["id"], datetime(2026, 12, 5, 18, 0), 7)      # 23:30 IST on the 5th
    dec6 = row(admin.users_table(adm["id"], Period(datetime(2026, 12, 6).date(), datetime(2026, 12, 6).date())), u["id"])
    dec5 = row(admin.users_table(adm["id"], Period(datetime(2026, 12, 5).date(), datetime(2026, 12, 5).date())), u["id"])
    assert dec6["Tokens used"] == 500 and dec5["Tokens used"] == 7

    series = admin.timeseries(adm["id"], Period(datetime(2026, 12, 5).date(), datetime(2026, 12, 6).date()), "Day")
    assert list(series.index.strftime("%Y-%m-%d")) == ["2026-12-05", "2026-12-06"]
    with pytest.raises(ValueError):
        Period(datetime(2026, 12, 6).date(), datetime(2026, 12, 5).date())


@pytest.mark.parametrize("gran", ["Day", "Week", "Month"])
def test_timeseries_is_zero_filled_and_matches_overview(gran):
    adm, u = make_admin(new_user()), new_user()
    ChatService(TokenAI(40, 2)).generate_reply(
        u["id"], ChatService(TokenAI()).start_conversation(u["id"], "Mouse pointer freezes randomly"))
    p = today_period(120)
    s = admin.timeseries(adm["id"], p, gran)
    k = admin.overview(adm["id"], p)
    assert s["Tokens"].sum() == k["total_tokens"]
    assert s["Questions"].sum() == k["questions"] and s["Visits"].sum() == k["visits"]
    assert s["Solved"].sum() + s["Not solved"].sum() + s["Pending"].sum() == k["questions"]
    if gran == "Day":
        assert len(s) == p.days


def test_granularity_resolution():
    p = lambda d: Period(admin.local_today() - timedelta(days=d - 1), admin.local_today())  # noqa: E731
    assert admin.resolve_granularity("Auto", p(30)) == "Day"
    assert admin.resolve_granularity("Auto", p(120)) == "Week"
    assert admin.resolve_granularity("Auto", p(800)) == "Month"
    assert admin.resolve_granularity("Day", p(800)) == "Week"
    assert admin.preset_period("Last 7 days").days == 7 and admin.preset_period("nope") is None


# ---------------- exports ----------------
def test_csv_blocks_formula_injection_and_keeps_unicode():
    df = pd.DataFrame({"Name": ["=HYPERLINK(\"http://evil\")", "+1", "-2", "@x", "हिन्दी", "ok"], "N": [1, 2, 3, 4, 5, -6]})
    csv = export_service.to_csv_bytes(df).decode("utf-8-sig")
    lines = csv.splitlines()[1:]
    assert all(not l.split(",")[0].startswith(("=", "+", "-", "@")) for l in lines)
    assert "हिन्दी" in csv and lines[-1].endswith("-6")                # real numbers untouched


def test_workbook_has_expected_sheets_and_is_sanitised():
    from openpyxl import load_workbook

    adm, u = make_admin(new_user()), new_user()
    svc = ChatService(TokenAI())
    cid = svc.start_conversation(u["id"], "=cmd|' /C calc'!A0 evil title")
    svc.generate_reply(u["id"], cid)
    svc.set_status(u["id"], cid, "solved")

    data = export_service.build_workbook(adm["id"], today_period(), "Day")
    wb = load_workbook(BytesIO(data))
    assert {"Summary", "Users", "Questions", "Solved", "Not solved", "Pending", "Tokens by day", "Tokens by user",
            "Tokens by model"} <= set(wb.sheetnames)
    titles = [c.value for c in wb["Questions"]["E"][1:]]
    assert not any(isinstance(t, str) and t.startswith("=") for t in titles)
    assert any("evil title" in str(t) for t in titles)
    assert any(u["email"] == c.value for c in wb["Solved"]["D"])


# ---------------- migration of an existing (pre-admin) database ----------------
def test_migration_adds_columns_to_old_database():
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT, email TEXT, password_hash TEXT,"
                       " created_at DATETIME, updated_at DATETIME, is_active BOOLEAN)"))
        c.execute(text("CREATE TABLE conversations (id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT,"
                       " created_at DATETIME, updated_at DATETIME)"))
        c.execute(text("INSERT INTO users VALUES (1,'Old','old@x.com','h',NULL,NULL,1)"))
        c.execute(text("INSERT INTO conversations VALUES (1,1,'t',NULL,NULL)"))
    _migrate(eng)
    _migrate(eng)  # idempotent
    insp = inspect(eng)
    assert "role" in {c["name"] for c in insp.get_columns("users")}
    assert "status" in {c["name"] for c in insp.get_columns("conversations")}
    with eng.connect() as c:
        assert c.execute(text("SELECT role FROM users")).scalar() == "user"          # existing rows get defaults
        assert c.execute(text("SELECT status FROM conversations")).scalar() == "open"
