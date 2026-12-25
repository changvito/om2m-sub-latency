"""Run the RR matrix from a separate checkout of A's measurement tools."""

import argparse
import csv
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from check_failover import SYSTEM, probe
from setup_tree import admin_origin, setting, WRITER
from subscriptions import deploy, inventory


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("tools", type=Path)
parser.add_argument("--four-only", action="store_true", help="Resume the missing four-backend stage")
args = parser.parse_args()
TOOLS = args.tools.resolve()
sys.path.extend([str(TOOLS), str(TOOLS / "receiver")])
from common import RAW_DIR
from cpu_monitor import CpuMonitor
from receiver import Recorder, ThreadingHTTPServer, make_handler


def route(count):
    config = subprocess.check_output(
        ["docker", "compose", "-f", "docker-compose.yml", "-f", "rr.yml", "config"],
        cwd=SYSTEM, env=dict(os.environ, MN_COUNT=str(count)))
    subprocess.run(["sudo", "docker", "compose", "-p", "om2m-perf", "-f", "-",
                    "up", "-d", "--no-deps", "dispatcher"], cwd=SYSTEM, input=config, check=True)
    time.sleep(3)
    expected = {f"perf-mn{i}": 2 for i in range(1, count + 1)}
    if probe(admin_origin(1), count * 2) != expected:
        raise RuntimeError("Unexpected dispatcher targets")


def measure(count, concurrency, run, server):
    tag = f"rr{count}_c{concurrency}_subs10_run{run}"
    print(tag, flush=True)
    recorder = Recorder(RAW_DIR / f"notify_{tag}.csv")
    server.RequestHandlerClass = make_handler(recorder)
    try:
        with CpuMonitor(tag) as monitor:
            subprocess.run([sys.executable, TOOLS / "load_generator/load_gen.py",
                            "--dispatcher", "--tag", tag, "--count", "200",
                            "--concurrency", str(concurrency), "--warmup", "20"], check=True)
        while time.time() - recorder.last < 4:
            time.sleep(0.2)
    finally:
        server.RequestHandlerClass = make_handler(Discard())
        recorder.close()
    with (RAW_DIR / f"write_{tag}.csv").open() as file:
        rows = list(csv.DictReader(file))
    print(Counter(row["status"] for row in rows), "notifications", recorder.count,
          "cpu samples", monitor.samples, flush=True)
    if len(rows) != 200 or not monitor.samples:
        raise RuntimeError("Incomplete write or CPU records")


class Discard:
    def add(self, *args):
        pass


def main():
    host = setting(1, "cseBaseAddress")
    os.environ.update(ORIGINATOR=WRITER, DISPATCHER_URL=f"http://{host}:8300",
                      STATS_CMD="sudo -n docker stats --no-stream --format "
                                "'{{.Name}},{{.CPUPerc}},{{.MemUsage}}' "
                                + " ".join(f"om2m-perf-mn{i}-1" for i in range(1, 5)))
    counts = (4,) if args.four_only else (1, 2, 4)
    receiver = f"http://{host}:19001"
    for i in range(1, 5):
        url = f"http://127.0.0.1:829{i}/~/perf-mn{i}/perf-name{i}/PERF_WRITER/DATA"
        existing = inventory(url, admin_origin(i))
        if args.four_only and all(
            name in {f"sub_{j:04d}" for j in range(1, 11)}
            and sub["nu"] == [f"{receiver}/{name}"] and sub["nct"] == 1
            for name, sub in existing.items()
        ):
            continue
        if existing:
            raise RuntimeError("Clear prior subscriptions first")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if any(path for count in counts for path in RAW_DIR.glob(f"*_rr{count}_c*_subs10_run*.csv")):
        raise RuntimeError("Archive previous RR results first")
    subprocess.run(["sudo", "-v"], check=True)
    with ThreadingHTTPServer((host, 19001), make_handler(Discard())) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            deploy(4, 10, receiver)
            for count in counts:
                route(count)
                for concurrency in (1, 2, 4, 8):
                    for run in (1, 2, 3):
                        subprocess.run(["sudo", "-v"], check=True)
                        measure(count, concurrency, run, server)
        finally:
            try:
                deploy(4, 0, None)
            finally:
                server.shutdown()
                route(4)


if __name__ == "__main__":
    main()
