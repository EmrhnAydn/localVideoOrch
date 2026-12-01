"""Install the native RTX 3050 Ti engine and select it for the Windows worker."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


UPSTREAM = Path(__file__).resolve().parents[1] / "vendor" / "VideoTurko"
TAG = "master-1088-32d516c"
ARCHIVE = "sd-master-32d516c-bin-win-cuda12-x64.zip"
ARCHIVE_HASH = "e76d90e0ad0aedb3bcd9e24e7ecb20e7c3e0be9700a7e9e94fbd26226e67f597"
BACKEND_HASH = "26254d282942dc0c59546a6a083db430405a8b2ca8b9905624333df8eb2de843"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def install() -> None:
    root = Path(os.environ.get("VT_ROOT", UPSTREAM)).resolve()
    engine = root / "engine"
    engine.mkdir(parents=True, exist_ok=True)
    target = engine / "ampere-v0.1.4-32d516c"
    with tempfile.TemporaryDirectory(dir=engine) as temp:
        staging = Path(temp)
        built = target if target.exists() else staging / "engine"
        if built != target:
            # The pinned installer verifies the patched engine and CUDA runtime,
            # and collects their license notices alongside the binaries.
            env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
            # Windows PowerShell needs its own module path when launched from PowerShell 7.
            env.pop("PSMODULEPATH", None)
            env["VT_ROOT"] = str(staging)
            subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(UPSTREAM / "scripts/kur.ps1"), "-Adim", "motor",
                            "-MotorTuru", "release_sm61", "-HizPaketi"], env=env, check=True)
            archive = staging / ARCHIVE
            subprocess.run(["curl.exe", "--fail", "--silent", "--show-error", "--location", "--retry", "3", "--output",
                            str(archive), f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{TAG}/{ARCHIVE}"],
                           check=True)
            if sha256(archive) != ARCHIVE_HASH:
                raise RuntimeError("CUDA backend archive failed SHA-256 verification")
            notices = built / "lisanslar" / TAG
            notices.mkdir(parents=True)
            with zipfile.ZipFile(archive) as bundle:
                for name in bundle.namelist():
                    if name == "ggml-cuda.dll":
                        output = built / "bin" / name
                    elif name.endswith(".txt"):
                        output = notices / Path(name).name
                    else:
                        continue
                    with bundle.open(name) as source, output.open("wb") as dest:
                        shutil.copyfileobj(source, dest)
        binary = built / "bin"
        if sha256(binary / "ggml-cuda.dll") != BACKEND_HASH:
            raise RuntimeError(f"CUDA backend verification failed in {binary}")
        devices = subprocess.check_output([str(binary / "sd-cli.exe"), "--list-devices"], text=True)
        if "CUDA0" not in devices:
            raise RuntimeError(f"The installed engine could not enumerate CUDA0: {devices}")
        (binary / "ampere-backend.sha256").write_text(f"{BACKEND_HASH}  ggml-cuda.dll\n", encoding="ascii")
        if built != target:
            built.rename(target)
        binary = target / "bin"
        selection = json.loads((target / "secili_motor.json").read_text(encoding="utf-8-sig"))
        selection.update(motor="release_ampere", bin=binary.relative_to(root).as_posix())
        config = staging / "selection.json"
        config.write_text(json.dumps(selection, indent=2), encoding="utf-8")
        config.replace(engine / "secili_motor.json")
        print(f"Selected {binary}")


if __name__ == "__main__":
    install()
