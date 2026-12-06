"""Grant or revoke admin access for an existing account.

    python scripts/make_admin.py you@example.com            # make admin
    python scripts/make_admin.py you@example.com --revoke   # back to a normal user

Admin rights are deliberately NOT self-service (no sign-up checkbox, no env-var email list): the
sign-up form does not verify email ownership, so anything keyed on an email address could be claimed
by whoever registers it first. Run this on the server, against the same .env / DATABASE_URL as the app.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database.connection import init_db, session_scope  # noqa: E402
from database.repository import Repository  # noqa: E402


def main(argv: list) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    role = "user" if "--revoke" in argv else "admin"
    init_db()  # also upgrades an older database (adds the role column) before we use it
    with session_scope() as s:
        repo = Repository(s)
        user = repo.get_user_by_email(args[0])
        if user is None:
            print(f"No account found for {args[0]!r}. Register it in the app first.")
            return 1
        repo.set_role(user.id, role)
    print(f"{args[0]} is now: {role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
