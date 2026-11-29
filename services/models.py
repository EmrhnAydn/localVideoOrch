"""Read-only inventory of the native worker's MiniMax H3 weights."""
import argparse
import json
import os
from pathlib import Path

from adapters.model_inventory import inspect_models, native_model_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Read each size-matched file and verify SHA-256")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    manifest = project / "vendor/VideoTurko/scripts/modeller.json"
    try:
        report = inspect_models(manifest, native_model_dir(project, os.environ), args.verify)
    except (OSError, ValueError, KeyError) as error:
        print(json.dumps({"passed": False, "manifest": str(manifest), "error": str(error)}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
