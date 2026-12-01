"""Run the Windows planner acceptance check in a disposable workspace."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


PROJECT = Path(__file__).resolve().parents[1]


def check_plan():
    if os.name != "nt":
        raise ValueError("Run this check on Windows. Use the Compose planner check on Linux.")
    if not (PROJECT / "vendor/VideoTurko/scripts/uret.ps1").is_file():
        raise ValueError("Run python tools/prepare.py to install the pinned planner.")
    with TemporaryDirectory(prefix="studio-plan-") as workspace:
        artifacts = Path(workspace) / "artifacts"
        env = dict(os.environ, STATE_DIR=workspace, ARTIFACT_DIR=str(artifacts))
        env.pop("STUDIO_API_ORIGIN", None)

        def run(module, *args):
            return subprocess.check_output([sys.executable, "-m", module, *args],
                                           cwd=PROJECT, env=env, text=True)

        job = json.loads(run("services.control", "submit", "A sailboat crosses a lake.", "--mode", "plan"))
        run("services.worker", "--mode", "plan", "--once")
        result = json.loads(run("services.control", "status", job["id"]))
        if result["status"] != "planned":
            log = artifacts / job["id"] / "worker.log"
            if log.is_file():
                with log.open("rb") as stream:
                    stream.seek(max(0, stream.seek(0, 2) - 2048))
                    print(stream.read(2048).decode(errors="replace"), file=sys.stderr)
            raise ValueError(f"Planner finished with status {result['status']}.")
        return {"passed": True, "mode": result["mode"], "status": result["status"], "frames": result["frames"]}


if __name__ == "__main__":
    try:
        print(json.dumps(check_plan()))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(json.dumps({"passed": False, "error": str(exc)}))
        raise SystemExit(1)
