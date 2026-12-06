import itertools

import pytest

from database.connection import session_scope
from database.repository import Repository
from services import auth_service
from services.ai_service import AIResult, AIService, AIServiceError, LLMProvider, RetryableLLMError
from services.chat_service import ChatService, make_title
from services.pdf_service import ReportService
from utils.security import RateLimiter, safe_report_path
from utils.validators import clean_user_text, validate_email, validate_password

_counter = itertools.count()
PW = "Str0ng!Pass"

ANSWER = """## 1. Problem Summary
Wi-Fi drops on a Windows 11 laptop.
## 2. Understanding the Issue
The adapter driver may be outdated.
## 3. Possible Root Causes
- Outdated driver
- Power saving on the adapter
## 4. Required Tools or Prerequisites
- Admin access
## 5. Step-by-Step Solution
1. Open a terminal as admin.
2. Run:
```
netsh wlan show interfaces
```
WARNING: back up data before resetting the network stack.
## 7. Verification and Testing
Reconnect and run a speed test.
## 10. Final Summary
Update the driver and disable adapter power saving.
"""


class FakeAI:
    def __init__(self, fail_times=0, text=ANSWER):
        self.fail_times, self.text, self.calls = fail_times, text, 0

    def generate(self, history, skill_level="Intermediate"):
        self.calls += 1
        if self.fail_times:
            self.fail_times -= 1
            raise AIServiceError("down")
        return AIResult(content=self.text, provider="fake", model="fake", latency_ms=1)


def make_user():
    n = next(_counter)
    email = f"user{n}@example.com"
    assert auth_service.register(f"User {n}", email, PW, PW).ok
    res = auth_service.login(email, PW)
    assert res.ok
    return res.data


# ---------- auth ----------
def test_register_login_and_duplicates():
    email = "dup@example.com"
    assert auth_service.register("Dup User", email, PW, PW).ok
    assert not auth_service.register("Dup User", email.upper(), PW, PW).ok
    assert auth_service.login(email, PW).ok
    assert not auth_service.login(email, "Wrong!Pass1").ok


def test_password_never_stored_plain():
    u = make_user()
    with session_scope() as s:
        h = Repository(s).get_user(u["id"]).password_hash
    assert h != PW and h.startswith("$2")


def test_weak_password_and_mismatch_rejected():
    assert not auth_service.register("Weak", "weak@example.com", "abc", "abc").ok
    assert not auth_service.register("Weak", "weak@example.com", PW, PW + "x").ok


def test_login_rate_limit():
    email = "rl@example.com"
    auth_service.register("RL", email, PW, PW)
    for _ in range(3):
        assert not auth_service.login(email, "bad").ok
    res = auth_service.login(email, PW)
    assert not res.ok and "Too many" in res.message


def test_change_password():
    u = make_user()
    assert not auth_service.change_password(u["id"], "nope", "N3w!Passw0rd", "N3w!Passw0rd").ok
    assert auth_service.change_password(u["id"], PW, "N3w!Passw0rd", "N3w!Passw0rd").ok
    assert auth_service.login(u["email"], "N3w!Passw0rd").ok


# ---------- isolation ----------
def test_cross_user_isolation():
    a, b = make_user(), make_user()
    svc = ChatService(FakeAI())
    cid = svc.start_conversation(a["id"], "My laptop will not boot")
    assert svc.get_conversation(b["id"], cid) is None
    assert svc.list_messages(b["id"], cid) == []
    assert svc.rename(b["id"], cid, "hacked") is False
    assert svc.delete(b["id"], cid) is False
    assert svc.generate_reply(b["id"], cid)[0] is False
    with session_scope() as s:
        with pytest.raises(PermissionError):
            Repository(s).add_message(b["id"], cid, "user", "x")
    assert svc.get_conversation(a["id"], cid) is not None


# ---------- chat persistence ----------
def test_persistence_failure_retry_and_duplicates():
    u = make_user()
    ai = FakeAI(fail_times=1)
    svc = ChatService(ai)
    cid = svc.start_conversation(u["id"], "[Network] Wi-Fi keeps dropping on Windows 11")
    assert svc.get_conversation(u["id"], cid).title.startswith("Wi-Fi keeps dropping")
    ok, err = svc.generate_reply(u["id"], cid)
    assert not ok and err == "down"
    assert [m.role for m in svc.list_messages(u["id"], cid)] == ["user"]  # user message survived
    assert svc.generate_reply(u["id"], cid)[0]
    assert [m.role for m in svc.list_messages(u["id"], cid)] == ["user", "assistant"]
    assert svc.add_user_message(u["id"], cid, "Still dropping") is True
    assert svc.add_user_message(u["id"], cid, "Still dropping") is False  # duplicate guard


def test_regenerate_replaces_and_blocks_double_click():
    u = make_user()
    ai = FakeAI()
    svc = ChatService(ai)
    cid = svc.start_conversation(u["id"], "Printer offline on Windows 10")
    svc.generate_reply(u["id"], cid)
    assert svc.generate_reply(u["id"], cid, regenerate=True)[0]
    assert [m.role for m in svc.list_messages(u["id"], cid)] == ["user", "assistant"]
    svc.add_user_message(u["id"], cid, "follow up question here")
    assert svc.generate_reply(u["id"], cid, regenerate=True)[0] is False  # last msg is user


# ---------- AI service ----------
class FlakyProvider(LLMProvider):
    name = "flaky"

    def __init__(self, fails):
        self.fails, self.calls = fails, 0

    def complete(self, system, messages):
        self.calls += 1
        if self.calls <= self.fails:
            raise RetryableLLMError("rate limit")
        return "ok answer"


def test_ai_bounded_retries(monkeypatch):
    monkeypatch.setattr("services.ai_service.time.sleep", lambda s: None)
    from services.ai_service import ChatMessage

    hist = [ChatMessage(role="user", content="hi")]
    assert AIService(FlakyProvider(2)).generate(hist).content == "ok answer"
    with pytest.raises(AIServiceError):
        AIService(FlakyProvider(99)).generate(hist)


def test_system_prompt_has_security_rules():
    from services.ai_service import build_system_prompt

    p = build_system_prompt("Beginner")
    assert "UNTRUSTED" in p and "Beginner" in p and "10. Final Summary" in p


# ---------- PDF ----------
def test_pdf_generation_and_access_control():
    a, b = make_user(), make_user()
    svc = ChatService(FakeAI())
    cid = svc.start_conversation(a["id"], "Wi-Fi drops constantly on my Windows 11 laptop")
    reports = ReportService()
    with pytest.raises(ValueError):  # no assistant answer yet
        reports.generate_report(a["id"], cid)
    svc.generate_reply(a["id"], cid)
    with pytest.raises(PermissionError):
        reports.generate_report(b["id"], cid)
    info = reports.generate_report(a["id"], cid)
    title, data = reports.read_report(a["id"], info.id)
    assert data.startswith(b"%PDF") and len(data) > 1500
    assert reports.read_report(b["id"], info.id) is None
    assert reports.delete_report(b["id"], info.id) is False
    assert reports.delete_report(a["id"], info.id) is True
    assert reports.read_report(a["id"], info.id) is None


def test_pdf_handles_long_and_unicode_content():
    u = make_user()
    long_answer = ANSWER + "\n" + "\n".join(f"- line {i} \u2192 emoji \U0001F600 \u0939\u093f\u0928\u094d\u0926\u0940" for i in range(300))
    long_answer += "\n```\n" + "x" * 400 + "\n    indented()\n```\n"
    svc = ChatService(FakeAI(text=long_answer))
    cid = svc.start_conversation(u["id"], "Long problem description here")
    svc.generate_reply(u["id"], cid)
    info = ReportService().generate_report(u["id"], cid)
    assert ReportService().read_report(u["id"], info.id)[1].startswith(b"%PDF")


def test_safe_report_path_blocks_traversal(tmp_path):
    for bad in ["../x.pdf", "a/b.pdf", "..\\x.pdf", "x.txt", "", "/etc/passwd"]:
        with pytest.raises(ValueError):
            safe_report_path(tmp_path, bad)
    assert safe_report_path(tmp_path, "report_1_2_abc.pdf").parent == tmp_path.resolve()


# ---------- validators / misc ----------
def test_validators():
    assert validate_email("a@b.co") is None and validate_email("nope") is not None
    assert validate_password(PW) == [] and validate_password("short") != []
    assert clean_user_text("hi\x00 there\x07") == "hi there"
    with pytest.raises(ValueError):
        clean_user_text("x" * 5000)


def test_rate_limiter_window():
    rl = RateLimiter(2, 60)
    rl.record_failure("k"); rl.record_failure("k")
    assert rl.blocked_for("k") > 0
    rl.reset("k")
    assert rl.blocked_for("k") == 0


def test_make_title_and_search_escaping():
    assert make_title("[Hardware] my laptop won't turn on at all") == "My laptop won't turn on at all"
    u = make_user()
    with session_scope() as s:
        repo = Repository(s)
        repo.create_conversation(u["id"], "100% battery drain")
        repo.create_conversation(u["id"], "Other")
        assert repo.count_conversations(u["id"], "100%") == 1
        assert repo.count_conversations(u["id"], "%") == 1  # literal %, not wildcard
        assert repo.stats(u["id"])["conversations"] == 2
