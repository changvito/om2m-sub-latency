"""Check passive Nginx failover using GET only. Run on the project VM."""

import subprocess
import time
from collections import Counter
from pathlib import Path

import requests

from setup_tree import admin_origin, request


SYSTEM = Path(__file__).resolve().parents[1]
ROUTE = "http://127.0.0.1:8300/~/mn-cse/mn-name/PERF_WRITER/DATA"
MN4 = "http://127.0.0.1:8294/~/perf-mn4/perf-name4/PERF_WRITER/DATA"


def compose(action):
    subprocess.run(["sudo", "docker", "compose", "--profile", "four", action, "mn4"],
                   cwd=SYSTEM, check=True)


def probe(admin, count, allow_failure=False):
    hits = Counter()
    for _ in range(count):
        response = request(ROUTE, admin)
        if allow_failure and response.status_code in (502, 504):
            hits["unavailable"] += 1
            continue
        response.raise_for_status()
        node = response.json()["m2m:cnt"]["ri"].split("/")[1]
        hits[node] += 1
    print(dict(hits), flush=True)
    return hits


def main():
    admin = admin_origin(1)
    nodes = {f"perf-mn{i}" for i in range(1, 5)}
    if set(probe(admin, 8)) != nodes:
        raise RuntimeError("Expected four healthy MNs before testing")
    try:
        compose("stop")
        print("First requests after stop")
        probe(admin, 4, allow_failure=True)
        print("Remaining nodes")
        if set(probe(admin, 9)) != nodes - {"perf-mn4"}:
            raise RuntimeError("Unexpected routing while mn4 was stopped")
    finally:
        compose("start")
        for _ in range(45):
            try:
                if request(MN4, admin).status_code == 200:
                    break
            except requests.ConnectionError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("mn4 is not ready after restart")
    # Allow the 10-second failure window and Docker DNS cache to expire.
    time.sleep(11)
    print("After recovery")
    if set(probe(admin, 12)) != nodes:
        raise RuntimeError("mn4 did not rejoin the rotation")
    print("PASS")


if __name__ == "__main__":
    main()
