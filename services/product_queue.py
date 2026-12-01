"""Operator-only offline migration of a Frame Studio queue."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from adapters.store import ProductStore, state_root
from adapters.worker_lock import worker_slot


def _backup(root, target):
    source = root / "jobs.sqlite"
    if not source.is_file():
        raise ValueError("No offline queue exists in STATE_DIR")
    # Exclusive creation preserves an earlier backup, including on retry.
    with target.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(source)) as current, closing(sqlite3.connect(target)) as backup:
            current.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Queue backup failed its integrity check")
    except Exception:
        target.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    migrate = commands.add_parser("migrate", help="Lock legacy history and upgrade the queue offline")
    migrate.add_argument("--backup", required=True, type=Path, help="New file for the verified database backup")
    assign = commands.add_parser("assign", help="Transfer all locked legacy history to one verified member")
    assign.add_argument("owner", help="Internal member account ID")
    args = parser.parse_args()
    root = state_root()
    if not root.is_dir():
        parser.error("STATE_DIR must point at the existing queue directory")
    try:
        with worker_slot(root, "plan") as plan, worker_slot(root, "render") as render:
            if not (plan and render):
                parser.error("Stop the workers before changing the queue")
            if args.command == "migrate":
                _backup(root, args.backup)
                ProductStore.migrate(root)
                print(json.dumps({"import": "locked", "backup": str(args.backup.resolve())}))
            else:
                from services.product_identity import Identity
                account = Identity.from_env().account(args.owner)
                if not account or not account["enabled"]:
                    parser.error("Choose an enabled member account")
                count = ProductStore.assign(root, args.owner)
                print(json.dumps({"assigned_jobs": count, "owner": args.owner}))
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
