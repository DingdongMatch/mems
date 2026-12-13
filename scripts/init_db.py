#!/usr/bin/env python3
"""Initialize an empty Mems database, or check an existing schema."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from mems.config import settings
from mems.infrastructure.persistence.database import engine
from mems.infrastructure.persistence.schema import DatabaseSchemaError, initialize_database, validate_database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check only; never create or repair anything")
    args = parser.parse_args(argv)
    url = make_url(settings.DATABASE_URL)
    print(f"PostgreSQL: {url.host}:{url.port or 5432}/{url.database}")
    try:
        if args.check:
            validate_database(engine)
            print("Database schema is valid (read-only check).")
        else:
            initialize_database(engine)
            Path(settings.storage_l3_path).mkdir(parents=True, exist_ok=True)
            print("Database initialized or already valid; existing data preserved.")
    except DatabaseSchemaError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        # Driver messages can include the connection URL, SQL, or bound values.
        print(f"Database initialization/check failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
