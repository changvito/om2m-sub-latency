"""Probe event filtering on mn1 with a temporary HTTP receiver."""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import requests

from setup_tree import WRITER, admin_origin, request, setting
from subscriptions import inventory


DATA = "http://127.0.0.1:8291/~/perf-mn1/perf-name1/PERF_WRITER/DATA"


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if (self.path.lstrip("/") + "|").encode() in body:
            self.server.received.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def probe(server, admin, net):
    name = "enc_probe_" + uuid4().hex[:12]
    host, port = server.server_address
    attrs = {"rn": name, "nu": [f"http://{host}:{port}/{name}"], "nct": 1}
    if net is not None:
        attrs["enc"] = {"net": [net]}
    created = request(DATA, admin, 23, {"m2m:sub": attrs})
    print(f"net={net} HTTP {created.status_code}", flush=True)
    if created.status_code not in (200, 201):
        created.raise_for_status()
        raise RuntimeError("Unexpected subscription response")
    url = DATA + "/" + name
    try:
        result = request(url, admin)
        result.raise_for_status()
        stored = result.json()["m2m:sub"].get("enc")
        for i in range(3):
            payload = {"con": f"{name}|{i}"}
            request(DATA, WRITER, 4, {"m2m:cin": payload}).raise_for_status()
        time.sleep(2)
        print(f"stored={stored} notifications={server.received.count('/' + name)}/3")
    finally:
        response = requests.delete(url, headers={"X-M2M-Origin": admin},
                                   timeout=15, allow_redirects=False)
        response.raise_for_status()
        if request(url, admin).status_code != 404:
            raise RuntimeError(f"Check cleanup: {url}")


def main():
    admin = admin_origin(1)
    if inventory(DATA, admin):
        raise SystemExit("Run only on mn1 without existing subscriptions")
    with ThreadingHTTPServer((setting(1, "cseBaseAddress"), 19001), Receiver) as server:
        server.received = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for net in (None, 1, 3):
                probe(server, admin, net)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
