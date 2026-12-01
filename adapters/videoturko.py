import json
import os
from pathlib import Path
import subprocess
import shutil
import signal
import sys
import time

from core.domain import Job, LAPTOP_SINGLE_STAGE_MAX_FRAMES
from adapters.model_inventory import native_model_dir


def verify_media(probe: str, output: Path, expected_frames: int, directory: Path) -> None:
    result = subprocess.run(
        [probe, "-v", "error", "-count_frames", "-show_entries",
         "stream=codec_type,width,height,nb_read_frames", "-of", "json", str(output)],
        capture_output=True, text=True, errors="replace", timeout=120,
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


def configure_native_engine(env: dict, frames: int) -> Path:
    root = Path(env["VT_ROOT"])
    engine = root / "engine" / "bin"
    selection = root / "engine" / "secili_motor.json"
    if env.get("VT_ENGINE_BIN"):
        engine = Path(env["VT_ENGINE_BIN"])
    elif selection.is_file():
        config = json.loads(selection.read_text(encoding="utf-8-sig"))
        engine = root / config.get("bin", "engine/bin")
    if frames <= LAPTOP_SINGLE_STAGE_MAX_FRAMES or not (engine / "ampere-backend.sha256").is_file():
        return engine
    env.setdefault("VT_IKI_ASAMA", "1")
    env.setdefault("VT_ATTN_BUDGET", "0.025")
    env.setdefault("VT_CHUNK_MB", "48")
    # These intermediate shapes need more room outside the engine's allocation budget.
    env.setdefault("VT_MAX_VRAM", "3.25" if 158 <= frames <= 192 else "3.5")
    env.setdefault("GGML_CUDA_REUSE_BUFFERS", "0")
    env.setdefault("SD_ATTN_HEAD_QKV", "1")
    env.setdefault("SD_CUT_CACHE_HOST_MB", "1")
    env.setdefault("SD_VAE_BLOCK_SPLIT", "2")
    return engine


def bounded_wrapper(command, env, stream, timeout):
    with subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
                          start_new_session=os.name != "nt") as process:
        try:
            return process.wait(timeout=timeout)
        except BaseException:
            if os.name == "nt":
                subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                                "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            process.kill()
            raise


class VideoTurko:
    def __init__(self, artifacts: Path, *, private_worker=False):
        self.artifacts = artifacts
        self.private_worker = private_worker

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
            engine = configure_native_engine(env, job.request.frames)
            output = directory / "runs" / "native" / "video.avi"
            command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       str(upstream / "scripts" / "uret.ps1"), "-Istem", str(prompt),
                       "-Kare", str(job.request.frames), "-Seed", str(job.request.seed),
                       "-Cikti", str(output)]
            if mode == "plan":
                command.append("-Kuru")
            else:
                bundled = engine / "ffprobe.exe"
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
            if self.private_worker:
                for key in list(env):
                    if key.startswith(("STUDIO_", "FRAME_STUDIO_")):
                        del env[key]
                try:
                    exit_code = bounded_wrapper(command, env, stream, 180 if mode == "plan" else 7200)
                except subprocess.TimeoutExpired:
                    raise RuntimeError("Engine exceeded its execution time limit") from None
            else:
                exit_code = subprocess.run(command, env=env, stdout=stream, stderr=subprocess.STDOUT).returncode
        elapsed = time.monotonic() - start
        (directory / "timing.json").write_text(json.dumps({
            "mode": mode, "frames": job.request.frames, "seed": job.request.seed,
            "wrapper_wall_seconds": round(elapsed, 3), "wrapper_exit": exit_code,
        }, indent=2), encoding="utf-8")
        if exit_code:
            raise RuntimeError(f"Wrapper exit {exit_code} after {elapsed:.2f}s. See {log}")
        if mode == "plan":
            return str(log)
        outputs = list(directory.glob("runs/*/video.avi"))
        if len(outputs) != 1 or outputs[0].stat().st_size == 0:
            raise RuntimeError(f"Expected one gated video. See {log}")
        verify_media(probe, outputs[0], job.request.frames, directory)
        return str(outputs[0])
