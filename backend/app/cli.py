"""CLI: python -m app.cli create-admin <name>   (token ditampilkan sekali)"""

import sys

from app.auth.service import AuthError, create_user
from app.db.models import Role
from app.db.session import get_session_factory


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "create-admin":
        print("usage: python -m app.cli create-admin <name>")
        return 2
    with get_session_factory()() as db:
        try:
            user, token = create_user(db, argv[1], Role.ADMIN)
        except AuthError as e:
            print(f"error: {e}")
            return 1
    print(f"Admin '{user.name}' created. Simpan token ini, tidak akan ditampilkan lagi:\n{token}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
