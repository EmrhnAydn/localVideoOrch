"""Check the Private Studio planner through the authenticated member API."""
import argparse
import json
import os
from pathlib import Path
import time

from core.domain import Request
from services.product_client import ProductClient


ACTIVE = {"queued", "running"}
REQUEST_ERRORS = (OSError, ValueError, RuntimeError, KeyError, TypeError)


def check(client, timeout):
    try:
        job_id = client.identifier(client.submit(Request("Worker health check. A sailboat crosses a lake."), "plan"))
    except REQUEST_ERRORS:
        return {"passed": False, "reason": "submission_failed"}

    deadline = time.monotonic() + timeout
    status = None
    try:
        while True:
            record = client.status(job_id)
            if record is None:
                status, reason = "missing", "job_missing"
                break
            status = record["status"]
            if status not in ACTIVE:
                reason = "plan_completed" if status == "planned" else "unexpected_terminal_status"
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                reason = "claim_timeout" if status == "queued" else "completion_timeout"
                break
            time.sleep(min(1, remaining))
    except REQUEST_ERRORS:
        reason = "status_unavailable"

    cleanup = "deferred"
    if status == "failed":
        cleanup = "retained"
    elif status != "running":
        try:
            deleted = client.call(f"/api/jobs/{job_id}/delete", {})
            cleanup = "already_absent" if deleted is None else "deleted"
        except REQUEST_ERRORS:
            cleanup = "unconfirmed"
    return {"passed": reason == "plan_completed", "reason": reason,
            "job_id": job_id, "status": status, "cleanup": cleanup}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--studio", default=os.environ.get("STUDIO_API_ORIGIN"), help="Private Studio HTTPS origin")
    parser.add_argument("--timeout", type=int, default=60, metavar="SECONDS",
                        help="Planner polling budget after submission (default 60 seconds)")
    parser.add_argument("--credential-file", type=Path, help="Read a CLI credential from a protected file")
    args = parser.parse_args()
    if not args.studio or args.timeout < 1:
        parser.error("Specify a Studio HTTPS origin and a positive timeout.")
    try:
        client = ProductClient(args.studio, timeout=5)
        if args.credential_file is not None:
            client.token = args.credential_file.read_text(encoding="utf-8").strip()
            if not client.token:
                raise ValueError("The credential file is empty.")
        with client.http:
            result = check(client, args.timeout)
    except REQUEST_ERRORS:
        result = {"passed": False, "reason": "configuration_failed"}
    print(json.dumps(result))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
