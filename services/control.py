import argparse
import json
import os
import time

from adapters.store import Store, state_root
from core.domain import DEFAULT_FRAMES, Request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--studio", default=os.environ.get("STUDIO_API_ORIGIN"),
                        help="Connect to your private Studio HTTPS address")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("login", help="Save a Studio credential in the OS credential store")
    commands.add_parser("logout", help="Revoke this CLI credential")
    submit = commands.add_parser("submit")
    submit.add_argument("prompt")
    submit.add_argument("--mode", choices=["plan", "render"], default="plan")
    submit.add_argument("--frames", type=int, default=DEFAULT_FRAMES)
    submit.add_argument("--seed", type=int, default=42)
    commands.add_parser("status").add_argument("id")
    history = commands.add_parser("list", help="List recent jobs, newest first")
    history.add_argument("--limit", type=int, default=20)
    commands.add_parser("cancel", help="Cancel a queued job").add_argument("id")
    wait = commands.add_parser("wait", help="Wait for the job to finish")
    wait.add_argument("id")
    wait.add_argument("--timeout", type=int, metavar="SECONDS",
                      help="Return the current status after this many seconds")
    args = parser.parse_args()
    if args.command == "list" and not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    if args.command == "wait" and args.timeout is not None and args.timeout < 0:
        parser.error("--timeout must be nonnegative")
    if args.studio:
        from services.product_client import ProductClient
        store = ProductClient(args.studio)
        if args.command in ("login", "logout"):
            getattr(store, args.command)()
            print(json.dumps({"status": "connected" if args.command == "login" else "signed out"}))
            return 0
    else:
        if args.command in ("login", "logout"):
            parser.error("Specify --studio https://your-studio before the command")
        store = Store(state_root())
    if args.command == "submit":
        try:
            request = Request(args.prompt, args.frames, args.seed)
        except ValueError as error:
            parser.error(str(error))
        print(json.dumps({"id": store.submit(request, args.mode)}))
        return 0
    if args.command == "list":
        print(json.dumps(store.recent(args.limit)))
        return 0
    if args.command == "cancel":
        record = store.cancel(args.id)
        print(json.dumps(record))
        return 0 if record and record["status"] == "cancelled" else 1
    record = store.status(args.id)
    if args.command == "wait":
        deadline = None if args.timeout is None else time.monotonic() + args.timeout
        while record and record["status"] in {"queued", "running"}:
            remaining = 1 if deadline is None else deadline - time.monotonic()
            if remaining <= 0:
                print(json.dumps(record))
                return 2
            time.sleep(min(1, remaining))
            record = store.status(args.id)
        print(json.dumps(record))
        return 0 if record and record["status"] in {"planned", "completed"} else 1
    print(json.dumps(record))
    return 0 if record else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}))
        raise SystemExit(1)
