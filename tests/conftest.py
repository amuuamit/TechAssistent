import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="techsolve_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["REPORTS_DIR"] = f"{_tmp}/reports"
os.environ["LOGIN_MAX_ATTEMPTS"] = "3"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from database.connection import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    init_db()
