"""Password hashing, login rate limiting and safe file-path handling."""
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

import bcrypt


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# Used to keep login timing similar for unknown emails.
DUMMY_HASH = hash_password("dummy-password-for-timing")


class RateLimiter:
    """In-memory sliding-window limiter (per process). Use Redis for multi-instance deployments."""

    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self.max_attempts = max_attempts
        self.window = window_seconds
        self._failures = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque:
        q = self._failures[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked_for(self, key: str) -> int:
        """Seconds the key stays blocked (0 when allowed)."""
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            if len(q) >= self.max_attempts:
                return int(self.window - (now - q[0])) + 1
            return 0

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._prune(key, time.monotonic()).append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


_SAFE_NAME = re.compile(r"^[A-Za-z0-9_\-]+\.pdf$")


def safe_report_path(base_dir: Path, file_name: str) -> Path:
    """Resolve a report file name inside base_dir; reject anything that could escape it."""
    if not _SAFE_NAME.match(file_name or ""):
        raise ValueError("Invalid report file name.")
    base = Path(base_dir).resolve()
    path = (base / file_name).resolve()
    if base not in path.parents:
        raise ValueError("Invalid report path.")
    return path
