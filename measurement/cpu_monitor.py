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
    """兩種模式：
    - 開始／取回（STATS_START_CMD + STATS_FETCH_CMD，建議）：在跑 Docker 的機器上背景記錄到檔案
      （measurement/vm_stats.sh），結束時一次取回。量測中不經過遠端連線，不會拖慢被量的系統。
      曾試過把 docker stats 串流經 VBoxManage guestcontrol 即時傳回，VM 的 guest 服務因此吃掉
      30～60% CPU、MN 失去回應，所以不提供這種做法。
    - 輪詢（STATS_CMD）：每 interval 秒跑一次。適合 Docker 就在本機的情況。"""

    def __init__(self, tag, interval=2.0):
        self.start_cmd = env("STATS_START_CMD", "")
        self.fetch_cmd = env("STATS_FETCH_CMD", "") if self.start_cmd else ""
        self.cmd = "" if self.start_cmd else env("STATS_CMD")
        self.t0 = None
        self.interval = interval
        self.path = RAW_DIR / f"cpu_{tag}.csv"
        self.stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.samples = 0

    def _loop(self):
        with open(self.path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["t", "container", "cpu_pct", "mem_mib"])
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
        if self.start_cmd:
            subprocess.run(self.start_cmd, shell=True, capture_output=True, timeout=120)
            self.t0 = now()
        else:
            self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop_evt.set()
        if not self.start_cmd:
            self.thread.join(timeout=35)
            return
        out = subprocess.run(self.fetch_cmd, shell=True, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=120).stdout
        with open(self.path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["t", "container", "cpu_pct", "mem_mib"])
            frame = -1
            for line in out.splitlines():
                if "\x1b[2J" in line:  # docker stats 每刷新一次（約 1 秒）印一次清畫面碼
                    frame += 1
                r = parse(line)
                if r:
                    w.writerow([f"{self.t0 + max(frame, 0):.3f}", r[0], f"{r[1]:.2f}", f"{r[2]:.1f}"])
                    self.samples += 1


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
