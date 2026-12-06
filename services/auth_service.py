"""Registration, login and account management."""
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.exc import IntegrityError

from config.settings import settings
from database.connection import session_scope
from database.repository import Repository
from utils.logger import get_logger
from utils.security import DUMMY_HASH, RateLimiter, hash_password, verify_password
from utils.validators import validate_email, validate_full_name, validate_password

log = get_logger("auth")
_limiter = RateLimiter(settings.login_max_attempts, settings.login_window_seconds)


@dataclass
class Result:
    ok: bool
    message: str = ""
    data: Optional[dict] = None


def _password_error(password: str) -> Optional[str]:
    errs = validate_password(password)
    return ("Password must contain " + ", ".join(errs) + ".") if errs else None


def register(full_name: str, email: str, password: str, confirm: str) -> Result:
    for err in (validate_full_name(full_name), validate_email(email)):
        if err:
            return Result(False, err)
    if password != confirm:
        return Result(False, "Passwords do not match.")
    perr = _password_error(password)
    if perr:
        return Result(False, perr)
    try:
        with session_scope() as s:
            repo = Repository(s)
            if repo.get_user_by_email(email):
                return Result(False, "An account with this email already exists.")
            repo.create_user(full_name, email, hash_password(password))
    except IntegrityError:
        return Result(False, "An account with this email already exists.")
    log.info("New user registered")
    return Result(True, "Account created successfully. Please sign in.")


def login(email: str, password: str) -> Result:
    generic = Result(False, "Invalid email or password.")
    key = (email or "").strip().lower()
    wait = _limiter.blocked_for(key)
    if wait:
        return Result(False, f"Too many failed attempts. Try again in {wait // 60 + 1} minute(s).")
    if validate_email(key):
        return generic
    with session_scope() as s:
        user = Repository(s).get_user_by_email(key)
        valid = verify_password(password or "", user.password_hash if user else DUMMY_HASH)
        if not user or not user.is_active or not valid:
            _limiter.record_failure(key)
            return generic
        _limiter.reset(key)
        Repository(s).record_login(user.id)
        return Result(True, data={"id": user.id, "name": user.full_name, "email": user.email, "role": user.role})


def get_profile(user_id: int) -> Optional[dict]:
    with session_scope() as s:
        user = Repository(s).get_user(user_id)
        if not user:
            return None
        return {"id": user.id, "name": user.full_name, "email": user.email, "created_at": user.created_at}


def update_name(user_id: int, full_name: str) -> Result:
    err = validate_full_name(full_name)
    if err:
        return Result(False, err)
    with session_scope() as s:
        ok = Repository(s).update_user_name(user_id, full_name)
    return Result(ok, "Name updated." if ok else "Account not found.")


def change_password(user_id: int, current: str, new: str, confirm: str) -> Result:
    if new != confirm:
        return Result(False, "New passwords do not match.")
    perr = _password_error(new)
    if perr:
        return Result(False, perr)
    with session_scope() as s:
        repo = Repository(s)
        user = repo.get_user(user_id)
        if not user or not verify_password(current or "", user.password_hash):
            return Result(False, "Current password is incorrect.")
        repo.update_password_hash(user_id, hash_password(new))
    return Result(True, "Password changed successfully.")
