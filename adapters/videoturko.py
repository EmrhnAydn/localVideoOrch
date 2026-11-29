import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import time

from core.domain import Job
from adapters.model_inventory import native_model_dir


def verify_media(probe: str, output: Path, expected_frames: int, directory: Path) -> None:
    result = subprocess.run(
        [probe, "-v", "error", "-count_frames", "-show_entries",
         "stream=codec_type,width,height,nb_read_frames", "-of", "json", str(output)],
        capture_output=True, text=True, errors="replace",
    )
    report = directory / "media-check.json"
    try:
        streams = json.loads(result.stdout)["streams"]
    except (ValueError, KeyError, TypeError):
        streams = []
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    errors = []
    if result.returncode or result.stderr.strip():
        errors.append("ffprobe reported an error")
    if (video.get("width"), video.get("height")) != (640, 384):
        errors.append("Expected a 640x384 video stream")
    if video.get("nb_read_frames") != str(expected_frames):
        errors.append(f"Expected {expected_frames} decoded video frames")
    if not any(s["codec_type"] == "audio" for s in streams):
        errors.append("Expected an audio stream")
    report.write_text(json.dumps({
        "expected_frames": expected_frames, "streams": streams, "passed": not errors,
        "errors": errors, "ffprobe_exit": result.returncode, "stderr": result.stderr.strip(),
    }, indent=2), encoding="utf-8")
    if errors:
        raise RuntimeError(f"{', '.join(errors)}. See {report}")


class VideoTurko:
    def __init__(self, artifacts: Path):
        self.artifacts = artifacts

    def run(self, job: Job, mode: str) -> str:
        directory = self.artifacts / job.id
        directory.mkdir(parents=True)
        prompt = directory / "prompt.txt"
        prompt.write_text(job.request.prompt, encoding="utf-8")
        env = os.environ.copy()
        probe = "ffprobe"
        if os.name == "nt":
            project = Path(__file__).resolve().parents[1]
            upstream = project / "vendor" / "VideoTurko"
            env.setdefault("VT_ROOT", str(upstream))
            if not (Path(env["VT_ROOT"]) / ".venv/Scripts/python.exe").is_file():
                env.setdefault("VT_PYTHON", sys.executable)
            env["VT_MODEL_DIR"] = str(native_model_dir(project, env))
            output = directory / "runs" / "native" / "video.avi"
            command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       str(upstream / "scripts" / "uret.ps1"), "-Istem", str(prompt),
                       "-Kare", str(job.request.frames), "-Seed", str(job.request.seed),
                       "-Cikti", str(output)]
            if mode == "plan":
                command.append("-Kuru")
            else:
                root = Path(env["VT_ROOT"])
                engine = root / "engine" / "bin"
                selection = root / "engine" / "secili_motor.json"
                if selection.is_file() and "VT_ENGINE_BIN" not in env:
                    config = json.loads(selection.read_text(encoding="utf-8-sig"))
                    engine = root / config.get("bin", "engine/bin")
                bundled = Path(env.get("VT_ENGINE_BIN", engine)) / "ffprobe.exe"
                probe = str(bundled) if bundled.is_file() else shutil.which("ffprobe")
                if not probe:
                    raise RuntimeError("Install ffprobe on PATH or beside sd-cli.exe before rendering")
                output.parent.mkdir(parents=True)
        else:
            env["VT_ROOT"] = str(directory)
            command = ["bash", "/opt/videoturko/scripts/uret.sh", "--istem", str(prompt),
                       "--kare", str(job.request.frames), "--seed", str(job.request.seed)]
            if mode == "plan":
                command.append("--kuru")
                env.update(VT_GPU_CC="8.6", VT_GPU_VRAM="4096")
        start = time.monotonic()
        log = directory / "worker.log"
        with log.open("wb") as stream:
            result = subprocess.run(command, env=env, stdout=stream, stderr=subprocess.STDOUT)
        elapsed = time.monotonic() - start
        (directory / "timing.json").write_text(json.dumps({
            "mode": mode, "frames": job.request.frames, "seed": job.request.seed,
            "wrapper_wall_seconds": round(elapsed, 3), "wrapper_exit": result.returncode,
        }, indent=2), encoding="utf-8")
        if result.returncode:
            raise RuntimeError(f"Wrapper exit {result.returncode} after {elapsed:.2f}s. See {log}")
        if mode == "plan":
            return str(log)
        outputs = list(directory.glob("runs/*/video.avi"))
        if len(outputs) != 1 or outputs[0].stat().st_size == 0:
            raise RuntimeError(f"Expected one gated video. See {log}")
        verify_media(probe, outputs[0], job.request.frames, directory)
        return str(outputs[0])
