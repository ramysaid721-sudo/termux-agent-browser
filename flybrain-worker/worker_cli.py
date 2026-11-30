"""Explicit, one-shot CLI for the FlyBrain Worker v0.5 candidate.

This wrapper never starts a background service and never runs recovery.
"""
from __future__ import annotations

import argparse
import os
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FlyBrain Worker v0.5")
    parser.add_argument(
        "--database",
        help="Explicit SQLite database path (sets FLYBRAIN_DB_PATH before worker import)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show-db", help="Print the resolved database path without opening it")
    commands.add_parser("run-once", help="Claim and execute at most one pending diagnostic task")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.database:
        os.environ["FLYBRAIN_DB_PATH"] = os.path.abspath(
            os.path.expanduser(args.database)
        )

    # Delayed import ensures --database is applied before worker_v05 resolves DB.
    import worker_v05

    print("WORKER_DATABASE:", worker_v05.DB)
    if args.command == "show-db":
        return 0

    completed = worker_v05.run_once()
    print("WORKER_RUN_ONCE:", "FINISH_TRANSITION_ACCEPTED" if completed else "NO_TASK_OR_REJECTED")
    return 0 if completed else 2


if __name__ == "__main__":
    raise SystemExit(main())
