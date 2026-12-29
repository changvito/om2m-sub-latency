"""Run repeated sequential writes for one MN thread-pool comparison."""

import csv
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from setup_tree import WRITER, admin_origin, request, setting
from subscriptions import inventory, sync


URL = "http://127.0.0.1:8291/~/perf-mn1/perf-name1/PERF_WRITER/DATA"
WRITES = 100
REPEATS = 3
NOTIFICATION_TIMEOUT = 2


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        with self.server.lock:
            if self.server.marker in body:
                self.server.paths.add(self.path)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def trial(server, pool, subs, repeat, seq, writer, file):
    marker = f"pool{pool}-subs{subs}-repeat{repeat}-seq{seq}|{time.time():.6f}"
    with server.lock:
        server.marker = marker.encode()
        server.paths.clear()
    start = time.monotonic()
    try:
        response = request(URL, WRITER, 4, {"m2m:cin": {"con": marker}})
        status = str(response.status_code)
    except Exception as error:
        status = type(error).__name__
    elapsed = round((time.monotonic() - start) * 1000, 3)
    deadline = time.monotonic() + NOTIFICATION_TIMEOUT
    while time.monotonic() < deadline:
        with server.lock:
            if len(server.paths) >= subs:
                break
        time.sleep(0.02)
    with server.lock:
        received = len(server.paths)
    writer.writerow([pool, subs, repeat, seq, status, elapsed, received, subs])
    file.flush()
    return status, received, elapsed


def main(pool):
    pool = int(pool)
    admin = admin_origin(1)
    if inventory(URL, admin):
        raise SystemExit("mn1 has existing subscriptions")
    folder = Path(__file__).resolve().parents[2] / "results/raw"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"pool_formal_{pool}_{time.time_ns()}.csv"
    host = setting(1, "cseBaseAddress")
    ThreadingHTTPServer.request_queue_size = 1024
    with ThreadingHTTPServer((host, 19001), Receiver) as server, path.open("x") as file:
        server.lock = threading.Lock()
        server.marker = b"not-in-use"
        server.paths = set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        writer = csv.writer(file)
        writer.writerow(["pool", "subs", "repeat", "seq", "http", "write_ms",
                         "notifications", "expected_notifications"])
        print(f"pool={pool} output={path}", flush=True)
        try:
            for subs in (50, 100, 125):
                sync(1, subs, f"http://{host}:19001")
                for repeat in range(1, REPEATS + 1):
                    for seq in range(WRITES + 1):
                        result = trial(server, pool, subs, repeat, seq, writer, file)
                        if seq == 0:
                            print(f"subs={subs} repeat={repeat} warmup={result}", flush=True)
                    print(f"subs={subs} repeat={repeat} complete", flush=True)
        finally:
            sync(1, 0, None)
            server.shutdown()


if __name__ == "__main__":
    main(sys.argv[1])
