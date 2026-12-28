"""在 VM 裡執行：持續讀 docker stats，用 HTTP 提供最新一筆，給本機的 cpu_monitor.py 輪詢。

不經過 VBoxManage guestcontrol（會拖垮 VM，見 cpu_monitor.py 說明）。
VM 裡執行（docker 需要 root）：
    sudo python3 vm_stats_server.py            # 預設 port 8399
本機 VirtualBox 加一條 NAT 轉送 127.0.0.1:8399 -> 8399，.env 設
    STATS_CMD=curl -s http://127.0.0.1:8399/
回應每行格式和 docker stats --format "{{.Name}},{{.CPUPerc}},{{.MemUsage}}" 相同。
"""
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FMT = "{{.Name}},{{.CPUPerc}},{{.MemUsage}}"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
latest = {}
lock = threading.Lock()


def reader():
    p = subprocess.Popen(["docker", "stats", "--format", FMT],
                         stdout=subprocess.PIPE, text=True, bufsize=1)
    for line in p.stdout:
        line = ANSI.sub("", line).strip()
        name = line.split(",", 1)[0]
        if name and "," in line:
            with lock:
                latest[name] = line


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        with lock:
            body = ("\n".join(latest.values()) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8399
    threading.Thread(target=reader, daemon=True).start()
    print(f"docker stats 提供於 :{port}（Ctrl+C 結束）", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
