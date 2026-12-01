import argparse
import os
import time
from pathlib import Path

from adapters.store import Store, state_root
from adapters.videoturko import VideoTurko
from adapters.worker_lock import worker_slot
from core.jobs import process_next


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process at most one queued job and exit")
    parser.add_argument("--mode", choices=["plan", "render"], default=os.environ.get("WORKER_MODE", "plan"))
    parser.add_argument("--product", action="store_true", help="Use the private product queue broker")
    args = parser.parse_args()
    mode = args.mode
    if mode not in {"plan", "render"}:
        parser.error("Invalid worker mode")
    root = state_root()
    default = Path(__file__).resolve().parents[1] / "artifacts" if os.name == "nt" else Path("/artifacts")
    engine = VideoTurko(Path(os.environ.get("ARTIFACT_DIR", default)).resolve(), private_worker=args.product)
    if args.product:
        from services.product_broker import configuration, run_once
        lock_dir = os.environ.get("STUDIO_WORKER_LOCK_DIR")
        if not lock_dir:
            parser.error("Configure STUDIO_WORKER_LOCK_DIR for the physical GPU")
        configuration()  # Reject incomplete credentials before entering the retry loop.
        lock_root = Path(lock_dir)
        lock_root.mkdir(parents=True, exist_ok=True)
        with worker_slot(lock_root, mode) as acquired:
            if not acquired:
                raise SystemExit(f"Another {mode} worker is active")
            while True:
                try:
                    processed = run_once(engine, mode)
                except (ConnectionError, EOFError, FileNotFoundError):
                    if args.once:
                        raise
                    time.sleep(3)
                    continue
                if args.once:
                    return
                if not processed:
                    time.sleep(1)
    store = Store(root)
    with worker_slot(root, mode) as acquired:
        if not acquired:
            raise SystemExit(f"Another {mode} worker is active")
        store.recover(mode)
        while True:
            processed = process_next(store, engine, mode)
            if args.once:
                return
            if not processed:
                time.sleep(1)


if __name__ == "__main__":
    main()
