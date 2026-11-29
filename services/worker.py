import argparse
import os
import time
from pathlib import Path

from adapters.store import Store, state_root
from adapters.videoturko import VideoTurko
from core.jobs import process_next


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process at most one queued job and exit")
    parser.add_argument("--mode", choices=["plan", "render"], default=os.environ.get("WORKER_MODE", "plan"))
    args = parser.parse_args()
    mode = args.mode
    if mode not in {"plan", "render"}:
        parser.error("Invalid worker mode")
    root = state_root()
    store = Store(root)
    default = Path(__file__).resolve().parents[1] / "artifacts" if os.name == "nt" else Path("/artifacts")
    engine = VideoTurko(Path(os.environ.get("ARTIFACT_DIR", default)).resolve())
    with (root / f"{mode}.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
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
