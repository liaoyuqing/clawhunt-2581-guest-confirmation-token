from __future__ import annotations

import json

from ..database import get_session_factory
from ..services.confirmations import expire_overdue


def run() -> list[dict]:
    session = get_session_factory()()
    try:
        return expire_overdue(session)
    finally:
        session.close()


def main() -> int:
    expired = run()
    print(json.dumps({'expired_count': len(expired), 'expired': expired}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

