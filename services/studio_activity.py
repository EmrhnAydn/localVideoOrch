"""Read bounded engine output to describe observed render activity."""
import re

from services.studio_files import private_file


def gate_diagnosis(directory):
    try:
        with private_file(directory, directory / "worker.log") as stream:
            stream.seek(max(0, stream.seek(0, 2) - 16384))
            tail = stream.read(16384).decode("utf-8", errors="replace")
    except OSError:
        return None
    result = re.search(r"KAPI RED:[^\n]*?gurultu=([\d.,]+)\s*\(<=([\d.,]+)\)", tail)
    if result:
        measured, limit = (number.replace(",", ".") for number in result.groups())
        return f"Quality gate rejected the clip. Noise score {measured} (limit {limit})."
    return None


def render_activity(directory):
    if (directory / "timing.json").is_file():
        return "Checking the output video and audio"
    try:
        logs = sorted((directory / "runs").glob("*/ham_out_video_a*.txt"))
        if not logs:
            return "Running the video engine"
        with private_file(directory, logs[-1]) as stream:
            stream.seek(max(0, stream.seek(0, 2) - 65536))
            tail = stream.read(65536).decode("utf-8", errors="replace")
    except OSError:
        return "Running the video engine"
    if "save result video" in tail:
        return "Writing output and checking quality"
    stages = re.findall(r"\b(qwen3vl|minimax_h3|sol_h3_vae) executing segment (\d+/\d+)", tail)
    if stages:
        model, segment = stages[-1]
        action = {"qwen3vl": "Encoding the prompt", "minimax_h3": "Generating motion",
                  "sol_h3_vae": "Decoding frames"}[model]
        return f"{action} · engine segment {segment}"
    return "Running the video engine"
