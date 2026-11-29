import argparse
import json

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
    args = parser.parse_args()
    store = Store(state_root())
    if args.command == "submit":
        try:
            request = Request(args.prompt, args.frames, args.seed)
        except ValueError as error:
            parser.error(str(error))
        print(json.dumps({"id": store.submit(request, args.mode)}))
    else:
        record = store.status(args.id)
        print(json.dumps(record))
        return 0 if record else 1


if __name__ == "__main__":
    raise SystemExit(main())
