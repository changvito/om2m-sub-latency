"""自動跑一整組量測：每個訂閱數 × 每次，都重新 開接收端 → 建訂閱 → 寫入 → 等通知收完 → 清掉。

用法：
    py -3.10 measurement/run_sweep.py                                  # 基準組 0/10/50/100/500 × 3 次
    py -3.10 measurement/run_sweep.py --subs 0 10 --runs 1 --count 50  # 小規模試跑
    py -3.10 measurement/run_sweep.py --prefix mn2                     # 檔名加前綴，區分部署方式
    py -3.10 measurement/run_sweep.py --subs 100 --concurrency 1 2 4 8 # 並行寫入壓測（組別 c1、c2…）
    py -3.10 measurement/run_sweep.py --cpu                            # 同時記錄 MN 的 CPU / 記憶體
跑完再執行 analysis/analyze.py 統計、畫圖。
"""
import argparse
import os
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "receiver"))
from common import RAW_DIR, env, now  # noqa: E402
from receiver import Recorder, make_handler  # noqa: E402
from cpu_monitor import CpuMonitor  # noqa: E402
from contextlib import nullcontext  # noqa: E402

PY = sys.executable
os.environ["PYTHONUTF8"] = "1"  # 子程式輸出中文用 UTF-8，才讀得到「失敗」


def run(args, **kw):
    subprocess.run([PY, *map(str, args)], check=True, **kw)


def one_run(tag, n_subs, conc, args, port):
    out = RAW_DIR / f"notify_{tag}.csv"
    rec = Recorder(out)
    srv = ThreadingHTTPServer(("0.0.0.0", port), make_handler(rec))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        run([HERE / "dev_setup.py", "--clean"], stdout=subprocess.DEVNULL)
        if n_subs:
            r = subprocess.run([PY, HERE / "dev_setup.py", "--subs", str(n_subs)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            fails = r.stdout.count("失敗")
            if fails:
                raise SystemExit(f"建立訂閱有 {fails} 個失敗：\n{r.stdout[-800:]}")
        else:
            run([HERE / "dev_setup.py", "--subs", 0], stdout=subprocess.DEVNULL)
        with CpuMonitor(tag) if args.cpu else nullcontext():
            run([HERE / "load_generator" / "load_gen.py", "--tag", tag, "--count", args.count,
                 "--concurrency", conc, "--warmup", args.warmup]
                + (["--dispatcher"] if args.dispatcher else []))
        # 等通知收完：連續 args.drain 秒沒有新通知，或已收到應收的數量
        expected = args.count * n_subs
        while rec.count < expected and now() - rec.last < args.drain:
            time.sleep(0.5)
        print(f"  通知：收到 {rec.count} / 應收 {expected}")
    finally:
        srv.shutdown()
        srv.server_close()
        rec.close()
        run([HERE / "dev_setup.py", "--clean"], stdout=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subs", type=int, nargs="+", default=[0, 10, 50, 100, 500])
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--count", type=int, default=200, help="每次寫入筆數")
    ap.add_argument("--concurrency", type=int, nargs="+", default=[1],
                    help="並行寫入數；給多個值就逐一跑，組別名稱加上 c<數字>")
    ap.add_argument("--warmup", type=int, default=20)
    ap.add_argument("--drain", type=float, default=10, help="幾秒沒新通知就當作收完")
    ap.add_argument("--prefix", default="", help="檔名前綴，例如 mn2、rr4")
    ap.add_argument("--cpu", action="store_true", help="量測期間記錄 CPU / 記憶體（需設 STATS_CMD）")
    ap.add_argument("--dispatcher", action="store_true", help="寫入送到 DISPATCHER_URL（RR 用）")
    args = ap.parse_args()

    port = int(env("RECEIVER_PORT", "9000"))
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    multi = len(args.concurrency) > 1
    for conc in args.concurrency:
        group = "_".join(x for x in (args.prefix, f"c{conc}" if multi else "") if x)
        for n in args.subs:
            for i in range(1, args.runs + 1):
                tag = f"{group + '_' if group else ''}subs{n}_run{i}"
                print(f"\n=== {tag}（已經過 {(time.time() - t0) / 60:.1f} 分鐘）", flush=True)
                one_run(tag, n, conc, args, port)
    print(f"\n全部完成，共 {(time.time() - t0) / 60:.1f} 分鐘。接著執行 analysis/analyze.py")


if __name__ == "__main__":
    main()
