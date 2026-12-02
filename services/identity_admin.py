"""Host operator commands for a private Frame Studio installation."""
import argparse
from contextlib import closing
import json
import sqlite3

from services.product_identity import Identity, SecurityError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("accounts", help="List local account IDs and status")
    commands.add_parser("invite", help="Create a one-time sign-in link").add_argument("email")
    commands.add_parser("audit", help="Read the last 100 security events")
    commands.add_parser("invalidate-credentials", help="Revoke all sessions, CLI credentials and invitations")
    commands.add_parser("reapply-deletion", help="Queue a recorded member deletion after restore").add_argument(
        "account_id")
    for command in ("suspend", "enable"):
        commands.add_parser(command).add_argument("account_id")
    args = parser.parse_args()
    try:
        identity = Identity.from_env()
        if args.command == "invite":
            token = identity.invite(args.email)
            result = {"invitation_url": identity.origin + "/auth/login?invite=" + token, "valid_hours": 24}
        elif args.command == "accounts":
            result = identity.accounts()
        elif args.command == "audit":
            result = identity.audit_history()
        elif args.command == "invalidate-credentials":
            identity.invalidate_credentials()
            result = {"credentials_revoked": True}
        elif args.command == "reapply-deletion":
            from adapters.store import ProductStore, state_root

            identity.reapply_deletion(args.account_id)
            store = ProductStore(state_root(), args.account_id)
            with closing(store.db):
                store.erase()
            result = {"id": args.account_id, "deletion_queued": True}
        else:
            from adapters.store import ProductStore, state_root

            enabled = args.command == "enable"
            if not enabled:
                identity.set_enabled(args.account_id, False)
            elif not identity.account(args.account_id):
                raise SecurityError("Select an existing account.")
            store = ProductStore(state_root(), args.account_id)
            with closing(store.db):
                if enabled:
                    store.resume()
                    identity.set_enabled(args.account_id, True)
                else:
                    store.suspend()
            result = {"id": args.account_id, "enabled": enabled}
        print(json.dumps(result))
    except (SecurityError, sqlite3.Error, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
