"""Browser playback copies of final or quality-rejected video artifacts."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from threading import Lock
from uuid import uuid4


def preview_source(directory, record, diagnosis):
    if record["mode"] != "render":
        return None
    if record["status"] == "completed":
        source = Path(record["detail"]).resolve()
    elif record["status"] == "failed" and diagnosis:
        try:
            timing = (directory / "timing.json").resolve()
            if not timing.is_relative_to(directory):
                return None
            if timing.stat().st_size > 65536 or json.loads(timing.read_text(encoding="utf-8"))["wrapper_exit"] != 5:
                return None
            outputs = list(directory.glob("runs/*/video.avi"))
            if len(outputs) != 1:
                return None
            source = outputs[0].resolve()
        except (OSError, ValueError, KeyError, TypeError):
            return None
    else:
        return None
    if source.is_relative_to(directory) and source.suffix.lower() == ".avi" and source.is_file():
        return source
    return None


class PlaybackCache:
    def __init__(self, directory):
        self.directory = directory
        self.ffmpeg = shutil.which("ffmpeg")
        self.lock = Lock()

    def cache_path(self, job_id, source):
        stamp = source.stat()
        return self.directory / f"{job_id}-{stamp.st_size}-{stamp.st_mtime_ns}.mp4"

    def cached(self, job_id, source):
        path = self.cache_path(job_id, source)
        return path.resolve() == path and path.is_file()

    def prepare(self, job_id, source):
        with self.lock:
            path = self.cache_path(job_id, source)
            if path.resolve() != path:
                raise OSError("Invalid preview cache")
            if path.is_file():
                return path
            self.directory.mkdir(parents=True, exist_ok=True)
            temp = self.directory / f"{uuid4().hex}.mp4"
            try:
                subprocess.run(
                    [self.ffmpeg, "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file",
                     "-f", "avi", "-i", str(source),
                     "-map", "0:v:0", "-map", "0:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                     "-threads", "2", "-c:a", "aac", "-movflags", "+faststart", str(temp)],
                    check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env={k: v for k, v in os.environ.items() if k.upper() in
                         {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LANG"}},
                )
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
            return path
