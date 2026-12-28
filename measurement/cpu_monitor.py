"""CPU / 記憶體監測，寫到 results/raw/cpu_<tag>.csv。兩種模式：

1. 輪詢（STATS_CMD）：量測期間每 interval 秒跑一次指令。Docker 就在本機時用這個：
       STATS_CMD=docker stats --no-stream --format "{{.Name}},{{.CPUPerc}},{{.MemUsage}}"
   單獨使用：py -3.10 measurement/cpu_monitor.py --tag subs100_run1（Ctrl+C 結束）

2. 整段記錄（STATS_START_CMD + STATS_FETCH_CMD）：Docker 在 VM 裡時用這個。
   一整組量測開始前在 VM 裡啟動 measurement/vm_stats.sh，全部跑完才取回，再依每輪的時間切開。
   量測中完全不連進 VM：實測過 (a) 把 docker stats 串流經 VBoxManage guestcontrol 即時傳回，
   VM 的 guest 服務吃掉 30～60% CPU、MN 失去回應；(b) 每輪開始／結束各呼叫一次 guestcontrol，
   VM 忙的時候 guest 服務會整個停擺、要重開 VM。
   VM 的時鐘和本機不同步，用開始、結束兩次的時間對照做線性換算。

run_sweep.py 加 --cpu 會自動選模式。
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
VMTIME = re.compile(r"^VMTIME ([\d.]+)")


def parse(line):
    m = LINE.match(ANSI.sub("", line).strip())
    return (m[1], float(m[2]), float(m[3]) * UNITS.get(m[4], 1)) if m else None


def sample(cmd):
    """跑一次 STATS_CMD，回傳 [(容器名, CPU%, 記憶體 MiB), ...]"""
    out = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=30).stdout
    return [r for r in map(parse, out.splitlines()) if r]


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["t", "container", "cpu_pct", "mem_mib"])
        for t, name, cpu, mem in rows:
            w.writerow([f"{t:.3f}", name, f"{cpu:.2f}", f"{mem:.1f}"])


class CpuMonitor:
    """輪詢模式：with CpuMonitor(tag): ...，期間每 interval 秒取一次。"""

    def __init__(self, tag, interval=2.0):
        self.cmd = env("STATS_CMD")
        self.interval = interval
        self.path = RAW_DIR / f"cpu_{tag}.csv"
        self.rows = []
        self.stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    @property
    def samples(self):
        return len(self.rows)

    def _loop(self):
        while not self.stop_evt.is_set():
            t = now()
            try:
                self.rows += [(t, *r) for r in sample(self.cmd)]
            except subprocess.TimeoutExpired:
                pass
            self.stop_evt.wait(self.interval)

    def __enter__(self):
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop_evt.set()
        self.thread.join(timeout=35)
        write_csv(self.path, self.rows)


class CpuSession:
    """整段記錄模式：start() → 各輪 mark(tag, t0, t1) → finish() 取回並切成各輪的 cpu_<tag>.csv。"""

    def __init__(self):
        self.start_cmd = env("STATS_START_CMD")
        self.fetch_cmd = env("STATS_FETCH_CMD")
        self.windows = []

    @staticmethod
    def _timed(cmd):
        """跑指令，回傳 (VM 時間, 本機時間, 輸出)；本機時間取指令前後的中點。"""
        for attempt in range(1, 6):
            t_a = now()
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=180)
            t_b = now()
            m = next((VMTIME.match(x) for x in r.stdout.splitlines() if VMTIME.match(x)), None)
            if m:
                return float(m[1]), (t_a + t_b) / 2, r.stdout
            print(f"  CPU 監測指令沒有回應（第 {attempt} 次），30 秒後重試", flush=True)
            time.sleep(30)
        raise RuntimeError(f"CPU 監測指令失敗：{(r.stdout + r.stderr)[-500:]}")

    def start(self):
        self.vm0, self.host0, _ = self._timed(self.start_cmd)

    def mark(self, tag, t0, t1):
        self.windows.append((tag, t0, t1))

    def finish(self):
        vm1, host1, out = self._timed(self.fetch_cmd)
        scale = (host1 - self.host0) / (vm1 - self.vm0) if vm1 > self.vm0 else 1.0
        rows = []
        for line in out.splitlines():
            ts, _, rest = line.partition(" ")
            r = parse(rest)
            if r and re.fullmatch(r"[\d.]+", ts):
                rows.append((self.host0 + (float(ts) - self.vm0) * scale, *r))
        for tag, t0, t1 in self.windows:
            part = [r for r in rows if t0 <= r[0] <= t1]
            write_csv(RAW_DIR / f"cpu_{tag}.csv", part)
        drift = (scale - 1) * 100
        print(f"CPU：取回 {len(rows)} 筆，切成 {len(self.windows)} 輪；VM 時鐘速率差 {drift:+.2f}%")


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
