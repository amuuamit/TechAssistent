"""Input validation helpers. Each returns an error string (or list) / None when valid."""
import re
from typing import List, Optional

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
MAX_PROBLEM_CHARS = 4000


def validate_email(email: str) -> Optional[str]:
    email = (email or "").strip()
    if not email or len(email) > 255 or not EMAIL_RE.match(email):
        return "Please enter a valid email address."
    return None


def validate_full_name(name: str) -> Optional[str]:
    name = (name or "").strip()
    if len(name) < 2:
        return "Full name must be at least 2 characters."
    if len(name) > 120:
        return "Full name is too long."
    return None


def validate_password(password: str) -> List[str]:
    errors: List[str] = []
    password = password or ""
    if len(password) < 8:
        errors.append("at least 8 characters")
    if len(password.encode("utf-8")) > 72:
        errors.append("at most 72 bytes")
    if not re.search(r"[A-Z]", password):
        errors.append("an uppercase letter")
    if not re.search(r"[a-z]", password):
        errors.append("a lowercase letter")
    if not re.search(r"\d", password):
        errors.append("a number")
    if not re.search(r"[^A-Za-z0-9]", password):
        errors.append("a special character")
    return errors


def clean_user_text(text: str, max_len: int = MAX_PROBLEM_CHARS) -> str:
    """Strip control characters and enforce a length cap. Raises ValueError if too long."""
    text = (text or "").replace("\x00", "")
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text).strip()
    if len(text) > max_len:
        raise ValueError(f"Message is too long (max {max_len} characters).")
    return text
