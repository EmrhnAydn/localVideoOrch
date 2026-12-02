"""Package a committed release and write its dependency record and checksums."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile


PROJECT = Path(__file__).resolve().parents[1]
DEPENDENCY_FILES = (
    "tools/prepare.py", "requirements-product.txt", "deploy/product-linux-requirements.txt",
    "deploy/Dockerfile", "deploy/Dockerfile.cuda", "compose.product.yaml", "compose.product.gpu.yaml",
)


def package(ref, output):
    revision = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"],
        cwd=PROJECT, text=True,
    ).strip()
    version = revision[:12]
    if re.fullmatch(r"v[0-9]+[.][0-9]+[.][0-9]+", ref):
        tag_revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", f"refs/tags/{ref}^{{commit}}"],
            cwd=PROJECT, text=True,
        ).strip()
        if revision != tag_revision:
            raise ValueError(f"Ambiguous release tag: {ref}")
        version = ref
    name = "frame-studio-" + version
    directory = output / name
    directory.mkdir(parents=True)
    bundle = directory / (name + ".zip")
    subprocess.run(["git", "archive", "--format=zip", "--prefix=" + name + "/",
                    "--output=" + str(bundle.resolve()), revision], cwd=PROJECT, check=True)

    with ZipFile(bundle) as archive:
        files = {path: archive.read(f"{name}/{path}") for path in DEPENDENCY_FILES}
    upstream = re.search(rb'^REVISION = "([a-f0-9]{40})"$', files["tools/prepare.py"], re.MULTILINE)
    if upstream is None:
        raise ValueError("Release has no pinned upstream revision.")
    manifest = directory / "release.json"
    manifest.write_bytes((json.dumps({
        "version": version,
        "git_commit": revision,
        "videoturko_commit": upstream[1].decode("ascii"),
        "dependency_file_sha256": {path: hashlib.sha256(data).hexdigest() for path, data in files.items()},
    }, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    checksums = directory / "SHA256SUMS"
    checksums.write_bytes("".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in (bundle, manifest)
    ).encode("ascii"))
    return directory


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="Git commit or tag to package")
    parser.add_argument("--output", required=True, type=Path, help="Parent directory for the new release")
    args = parser.parse_args()
    try:
        print(package(args.ref, args.output))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Release packaging failed: {error}\n")
