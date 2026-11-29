"""Fetch the exact upstream source used by the container builds."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "vendor" / "VideoTurko"
REVISION = "79c024fc076ac1babee8a9277052515809e501d6"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


if __name__ == "__main__":
    if not SOURCE.exists():
        SOURCE.parent.mkdir(exist_ok=True)
        git("init", "-q", str(SOURCE))
        git("-C", str(SOURCE), "config", "core.autocrlf", "false")
        git("-C", str(SOURCE), "remote", "add", "origin", "https://github.com/alexturkey/VideoTurko")
    if git("-C", str(SOURCE), "status", "--porcelain"):
        raise SystemExit("Existing upstream checkout has changes. Preserve them before updating.")
    git("-C", str(SOURCE), "fetch", "--depth=1", "origin", REVISION)
    git("-C", str(SOURCE), "checkout", "--detach", REVISION)
    print(git("-C", str(SOURCE), "rev-parse", "HEAD"))
