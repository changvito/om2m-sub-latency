"""Single-MN diagnostic, separate from the formal latency benchmark."""

import csv
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from setup_tree import WRITER, admin_origin, request, setting
from subscriptions import inventory, sync


URL = "http://127.0.0.1:8291/~/perf-mn1/perf-name1/PERF_WRITER/DATA"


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


def trial(server, size, count, run, output, file):
    marker = f"{run}|{time.time():.6f}"
    with server.lock:
        server.paths.clear()
        server.marker = marker.encode()
    start = time.monotonic()
    response = request(URL, WRITER, 4, {"m2m:cin": {"con": marker}})
    elapsed = round((time.monotonic() - start) * 1000, 2)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with server.lock:
            if len(server.paths) >= count:
                break
        time.sleep(0.05)
    with server.lock:
        received = len(server.paths)
    row = [size, count, run, response.status_code, elapsed, received, count]
    print(row, flush=True)
    output.writerow(row)
    file.flush()


def main(size):
    admin = admin_origin(1)
    if inventory(URL, admin):
        raise SystemExit("mn1 has existing subscriptions")
    folder = Path(__file__).resolve().parents[2] / "results/raw"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"pool_{size}_{time.time_ns()}.csv"
    print(path, flush=True)
    ThreadingHTTPServer.request_queue_size = 1024
    host = setting(1, "cseBaseAddress")
    with ThreadingHTTPServer((host, 19001), Receiver) as server, path.open("x") as file:
        server.lock = threading.Lock()
        server.marker = b"no-probe-in-progress"
        server.paths = set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        output = csv.writer(file)
        output.writerow(["pool", "subs", "run", "http", "write_ms",
                         "distinct_notifications", "expected_notifications"])
        try:
            for count in (50, 100, 125):
                sync(1, count, f"http://{host}:19001")
                for run in range(4):
                    trial(server, size, count, run, output, file)
        finally:
            sync(1, 0, None)
            server.shutdown()


if __name__ == "__main__":
    main(sys.argv[1])
