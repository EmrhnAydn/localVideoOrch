"""Check Private Studio locally under its service identity."""
import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
from multiprocessing import AuthenticationError
import os
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from services.product_broker import configuration
from services.product_identity import https_url
from services.worker_transport import connection


def check(port=8765):
    stage = "configuration"
    try:
        origin = https_url(os.environ["STUDIO_ORIGIN"], origin=True)
        address, key = configuration()
        for stage, folder, filename, query in (
            ("identity", "STUDIO_IDENTITY_DIR", "identity.sqlite", "SELECT id FROM accounts LIMIT 0"),
            ("queue", "STATE_DIR", "jobs.sqlite", "SELECT id FROM product_jobs LIMIT 0"),
        ):
            path = (Path(os.environ[folder]) / filename).resolve()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
                db.execute(query)
        stage = "http"
        with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as http:
            http.request("GET", "/api/session", headers={"Host": urlsplit(origin).netloc})
            response = http.getresponse()
            if response.status != 200 or json.loads(response.read(4096)) != {
                "mode": "product", "user": None, "csrf": ""
            }:
                raise ValueError("Unexpected private session response")
        stage = "broker"
        with closing(connection(address, key)):
            pass  # Mutual authentication completes before connection() returns.
    except (OSError, EOFError, KeyError, ValueError, sqlite3.Error, HTTPException, AuthenticationError):
        return {"ready": False, "failed_check": stage}
    return {"ready": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765, choices=range(1, 65536), metavar="PORT")
    result = check(parser.parse_args().port)
    print(json.dumps(result))
    raise SystemExit(0 if result["ready"] else 1)
