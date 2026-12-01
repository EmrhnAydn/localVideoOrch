"""Read-only deployment checks for an invite-only Frame Studio pilot."""
import argparse
from contextlib import closing
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import ssl
from urllib.parse import urlsplit

from services.product_identity import https_url


def check_https(origin, ca_bundle):
    url = urlsplit(https_url(origin, origin=True))
    context = ssl.create_default_context(cafile=ca_bundle)
    with closing(HTTPSConnection(url.hostname, url.port, context=context, timeout=5)) as client:
        client.request("GET", "/api/session", headers={"Connection": "close"})
        with closing(client.getresponse()) as response:
            private = response.status == 200 and json.loads(response.read(4096)) == {
                "mode": "product", "user": None, "csrf": ""
            }
        client.request("GET", "/api/jobs", headers={"Connection": "close"})
        with closing(client.getresponse()) as response:
            jobs_require_login = response.status == 401
    return {"private_session": private, "jobs_require_login": jobs_require_login}


def access_result(opener, target):
    try:
        with closing(opener(target)):
            return "accessible"
    except PermissionError:
        return "denied"
    except OSError:
        return "unverified"


def check_windows_acl(identity_db, queue_db, worker_key, artifact, pipe):
    if os.name != "nt":
        raise ValueError("Run this check on the Windows Studio host.")
    if not re.fullmatch(r"\\\\\.\\pipe\\[^/\\]+", pipe, re.IGNORECASE):
        raise ValueError("Supply a local Windows pipe name.")
    from services.worker_transport import windows_client

    return {
        "identity_db": access_result(lambda path: path.open("rb"), identity_db),
        "queue_db": access_result(lambda path: path.open("rb"), queue_db),
        "worker_key": access_result(lambda path: path.open("rb"), worker_key),
        "artifact": access_result(lambda path: path.open("rb"), artifact),
        "worker_pipe": access_result(windows_client, pipe),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    https = commands.add_parser("https", help="Verify trusted HTTPS and the anonymous access boundary")
    https.add_argument("origin")
    https.add_argument("--ca-bundle", default=os.environ.get("STUDIO_CA_BUNDLE"))
    acl = commands.add_parser("windows-acl", help="Run as an unrelated standard user on the Studio host")
    acl.add_argument("--identity-db", type=Path, required=True)
    acl.add_argument("--queue-db", type=Path, required=True)
    acl.add_argument("--worker-key", type=Path, required=True)
    acl.add_argument("--artifact", type=Path, required=True)
    acl.add_argument("--pipe", required=True)
    args = parser.parse_args()
    try:
        if args.command == "https":
            checks = check_https(args.origin, args.ca_bundle)
            passed = all(checks.values())
        else:
            checks = check_windows_acl(args.identity_db, args.queue_db, args.worker_key, args.artifact, args.pipe)
            passed = all(result == "denied" for result in checks.values())
    except (OSError, ValueError, HTTPException):
        print(json.dumps({"passed": False, "check": args.command, "error": "Could not verify the configured target."}))
        return 1
    print(json.dumps({"passed": passed, **checks}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
