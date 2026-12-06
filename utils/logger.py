"""Central logging with secret redaction."""
import logging
import re
import sys
from logging.handlers import RotatingFileHandler

from config.settings import settings

_SECRET_PATTERNS = [
    (re.compile(r"gsk_[A-Za-z0-9]+"), "gsk_***"),
    (re.compile(r"(mysql\+pymysql://[^:/\s]+:)[^@\s]+@"), r"\1***@"),
    (re.compile(r"(password|api_key)=\S+", re.I), r"\1=***"),
]


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for pattern, repl in _SECRET_PATTERNS:
            msg = pattern.sub(repl, msg)
        record.msg, record.args = msg, ()
        return True


def get_logger(name: str = "app") -> logging.Logger:
    root = logging.getLogger("techsolve")
    if not root.handlers:
        root.setLevel(settings.log_level)
        root.propagate = False
        fmt = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        stream = logging.StreamHandler(sys.stdout)
        stream.setFormatter(fmt)
        root.addHandler(stream)
        try:
            settings.logs_dir.mkdir(exist_ok=True)
            file_handler = RotatingFileHandler(
                settings.logs_dir / "techsolve.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(fmt)
            root.addHandler(file_handler)
        except OSError:
            pass
        root.addFilter(_RedactFilter())
        for h in root.handlers:
            h.addFilter(_RedactFilter())
    return logging.getLogger(f"techsolve.{name}")
