import hashlib
import json
from pathlib import Path


def native_model_dir(project: Path, env) -> Path:
    if env.get("VT_MODEL_DIR"):
        return Path(env["VT_MODEL_DIR"])
    if (project / "models").is_dir():
        return project / "models"
    return Path(env.get("VT_ROOT", project / "vendor" / "VideoTurko")) / "model"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_models(manifest: Path, directory: Path, verify: bool) -> dict:
    entries = json.loads(manifest.read_text(encoding="utf-8"))["dosyalar"]
    if not entries:
        raise ValueError("Model manifest has no entries")
    files = []
    for entry in entries:
        path = directory / entry["hedef"]
        item = {"name": path.name, "expected_bytes": entry["boyut"]}
        try:
            item["actual_bytes"] = path.stat().st_size
            if not path.is_file() or item["actual_bytes"] != item["expected_bytes"]:
                item["status"] = "size_mismatch"
            elif verify:
                item["status"] = "verified" if sha256(path) == entry["sha256"] else "hash_mismatch"
            else:
                item["status"] = "size_match"
        except FileNotFoundError:
            item["status"] = "missing"
        except OSError as error:
            item.update(status="unreadable", detail=str(error))
        files.append(item)
    return {"directory": str(directory.resolve()), "verification": "sha256" if verify else "size",
            "passed": all(f["status"] in {"size_match", "verified"} for f in files),
            "expected_bytes": sum(f["expected_bytes"] for f in files), "files": files}
