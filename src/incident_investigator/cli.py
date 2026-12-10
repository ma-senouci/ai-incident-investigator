from __future__ import annotations

import argparse
import sqlite3
import sys
from collections.abc import Sequence

from incident_investigator.seed_db import seed_database


def _run_seed(_: argparse.Namespace) -> int:
    try:
        db_path = seed_database()
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Error seeding database: {exc}", file=sys.stderr)
        return 1

    print(f"Database seeded successfully at {db_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m incident_investigator",
        description="AI-powered incident investigation agent",
    )
    subparsers = parser.add_subparsers(dest="command")

    seed_parser = subparsers.add_parser(
        "seed",
        help="Create and populate the incident SQLite database",
        description=(
            "Create or replace the incident SQLite database configured by INCIDENT_DB_PATH "
            "with deterministic scenario data."
        ),
    )
    seed_parser.set_defaults(handler=_run_seed)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
