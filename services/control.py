import argparse
import json
import time

from adapters.store import Store, state_root
from core.domain import DEFAULT_FRAMES, Request


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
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
    raise SystemExit(main())
