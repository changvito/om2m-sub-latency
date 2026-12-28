"""CPU / 記憶體監測：量測期間定時取各 MN 容器的 docker stats，寫到 results/raw/cpu_<tag>.csv。

取樣指令由 .env 的 STATS_CMD 決定，指令要輸出 docker stats 的格式：
    docker stats --no-stream --format "{{.Name}},{{.CPUPerc}},{{.MemUsage}}"
Docker 跑在本機就直接填上面這行；跑在 VM 裡就包一層遠端執行（範例見 .env.example）。

單獨使用（Ctrl+C 結束）：
    py -3.10 measurement/cpu_monitor.py --tag subs100_run1
run_sweep.py 加 --cpu 會自動在每次量測期間開啟。
"""
import argparse
import csv
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW_DIR, env, now  # noqa: E402

UNITS = {"B": 1 / 2**20, "KiB": 1 / 1024, "kB": 1 / 1024, "MiB": 1, "MB": 1,
         "GiB": 1024, "GB": 1024}
LINE = re.compile(r"^([\w.-]+),([\d.]+)%,([\d.]+)\s*([A-Za-z]+)")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")  # docker stats 串流模式每次刷新前的清畫面碼


def parse(line):
    m = LINE.match(ANSI.sub("", line).strip())
    return (m[1], float(m[2]), float(m[3]) * UNITS.get(m[4], 1)) if m else None


def sample(cmd):
    """跑一次 STATS_CMD，回傳 [(容器名, CPU%, 記憶體 MiB), ...]"""
    out = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=30).stdout
    return [r for r in map(parse, out.splitlines()) if r]


class CpuMonitor:
    """有 STATS_STREAM_CMD 就用串流模式（docker stats 不加 --no-stream，約每秒一筆），
    否則每 interval 秒跑一次 STATS_CMD。遠端執行時每次呼叫要好幾秒，串流模式取樣才夠密。"""

    def __init__(self, tag, interval=2.0):
        self.stream_cmd = env("STATS_STREAM_CMD", "")
        self.stop_cmd = env("STATS_STOP_CMD", "")
        self.cmd = "" if self.stream_cmd else env("STATS_CMD")
        self.proc = None
        self.interval = interval
        self.path = RAW_DIR / f"cpu_{tag}.csv"
        self.stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.samples = 0

    def _loop(self):
        with open(self.path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["t", "container", "cpu_pct", "mem_mib"])
            if self.stream_cmd:
                self.proc = subprocess.Popen(self.stream_cmd, shell=True, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, text=True,
                                             encoding="utf-8", errors="replace")
                for line in self.proc.stdout:
                    if self.stop_evt.is_set():
                        break
                    r = parse(line)
                    if r:
                        w.writerow([f"{now():.3f}", r[0], f"{r[1]:.2f}", f"{r[2]:.1f}"])
                        self.samples += 1
                f.flush()
                return
            while not self.stop_evt.is_set():
                t = now()
                try:
                    for name, cpu, mem in sample(self.cmd):
                        w.writerow([f"{t:.3f}", name, f"{cpu:.2f}", f"{mem:.1f}"])
                        self.samples += 1
                    f.flush()
                except subprocess.TimeoutExpired:
                    pass
                self.stop_evt.wait(self.interval)

    def __enter__(self):
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop_evt.set()
        if self.proc:
            self.proc.kill()
            if self.stop_cmd:  # 遠端的 docker stats 不會跟著本機程序結束，要另外停
                subprocess.run(self.stop_cmd, shell=True, capture_output=True, timeout=60)
        self.thread.join(timeout=35)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--once", action="store_true", help="只取一次並印出，用來檢查 STATS_CMD")
    args = ap.parse_args()
    if args.once:
        rows = sample(env("STATS_CMD"))
        for r in rows:
            print(f"{r[0]:<20} CPU {r[1]:6.2f}%  記憶體 {r[2]:8.1f} MiB")
        if not rows:
            print("沒有取到資料：檢查 STATS_CMD 的輸出格式")
        return
    print(f"監測中，寫到 {RAW_DIR / f'cpu_{args.tag}.csv'}（Ctrl+C 結束）")
    with CpuMonitor(args.tag, args.interval):
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
