"""自動跑一整組量測：每個訂閱數 × 每次，都重新 開接收端 → 建訂閱 → 寫入 → 等通知收完 → 清掉。

用法：
    py -3.10 measurement/run_sweep.py                                  # 基準組 0/10/50/100/500 × 3 次
    py -3.10 measurement/run_sweep.py --subs 0 10 --runs 1 --count 50  # 小規模試跑
    py -3.10 measurement/run_sweep.py --prefix mn2                     # 檔名加前綴，區分部署方式
    py -3.10 measurement/run_sweep.py --subs 100 --concurrency 1 2 4 8 # 並行寫入壓測（組別 c1、c2…）
    py -3.10 measurement/run_sweep.py --cpu                            # 同時記錄 MN 的 CPU / 記憶體

在 B 的環境（多台 MN + Nginx）用 --subs-cmd 改用 B 的 subscriptions.py 管訂閱，
不會動到 B 建的 PERF_WRITER / ACP。{subs}、{nu} 會被換成訂閱數與接收端網址：
    py -3.10 measurement/run_sweep.py --dispatcher --prefix layer4 --layered 4 \
        --subs-cmd env:SUBS_LAYER4
SUBS_LAYER4 等樣板寫在 .env（範例見 .env.example），內容是在 VM 執行
python3 scripts/subscriptions.py --count 4 --subs {subs} --layered --nu {nu}
跑完再執行 analysis/analyze.py 統計、畫圖。
"""
import argparse
import json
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
from common import RAW_DIR, env, load_env, now  # noqa: E402
from receiver import Recorder, make_handler  # noqa: E402
from cpu_monitor import CpuMonitor, CpuSession  # noqa: E402
import subs_http  # noqa: E402
from contextlib import nullcontext  # noqa: E402

PY = sys.executable
load_env()  # 先讀 .env，參數預設值（SUBS_CMD 等）才讀得到
os.environ["PYTHONUTF8"] = "1"  # 子程式輸出中文用 UTF-8，才讀得到「失敗」


def run(args, **kw):
    subprocess.run([PY, *map(str, args)], check=True, **kw)


def set_subs(n_subs, args):
    """建立 / 清除訂閱。
    --subs-http N：用 subs_http.py 直接以 HTTP 管理 B 環境的訂閱（建議）
    --subs-cmd：跑指令樣板（例如進 VM 執行 B 的 subscriptions.py）
    都沒有：用 dev_setup.py（Lab 的單台 MN）"""
    if args.subs_http:
        subs_http.set_subs(n_subs, args.subs_http, layered=bool(args.layered))
        return
    if args.subs_cmd:
        cmd = args.subs_cmd.format(subs=n_subs, nu=env("RECEIVER_NU").rstrip("/"))
        # 大量訂閱的一輪結束後，MN 還在消化通知，清除訂閱可能逾時：等一下再試
        for attempt in range(1, 4):
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode == 0:
                return
            print(f"  訂閱指令失敗（{n_subs}），第 {attempt} 次，30 秒後重試", flush=True)
            time.sleep(30)
        raise SystemExit(f"訂閱指令失敗（{n_subs}）：\n{(r.stdout + r.stderr)[-1200:]}")
    run([HERE / "dev_setup.py", "--clean"], stdout=subprocess.DEVNULL)
    if n_subs:
        r = subprocess.run([PY, HERE / "dev_setup.py", "--subs", str(n_subs)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        fails = r.stdout.count("失敗")
        if fails:
            raise SystemExit(f"建立訂閱有 {fails} 個失敗：\n{r.stdout[-800:]}")
    else:
        run([HERE / "dev_setup.py", "--subs", 0], stdout=subprocess.DEVNULL)


def layered_share(total, count):
    """跟 B 的 subscriptions.py --layered 一樣的分法：前面幾台多分 1 個。"""
    share, rem = divmod(total, count)
    return {i: share + int(i <= rem) for i in range(1, count + 1)}


def one_run(tag, n_subs, conc, args, port, cpu_session=None):
    out = RAW_DIR / f"notify_{tag}.csv"
    rec = Recorder(out)
    srv = ThreadingHTTPServer(("0.0.0.0", port), make_handler(rec))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    # 記錄這次的部署方式，analyze.py 用來算「應收通知數」
    meta = {"subs_total": n_subs, "concurrency": conc, "dispatcher": args.dispatcher}
    if args.layered:
        meta["subs_per_mn"] = layered_share(n_subs, args.layered)
    (RAW_DIR / f"meta_{tag}.json").write_text(json.dumps(meta), encoding="utf-8")
    try:
        set_subs(n_subs, args)
        t_start = now()
        with CpuMonitor(tag) if args.cpu and not cpu_session else nullcontext():
            run([HERE / "load_generator" / "load_gen.py", "--tag", tag, "--count", args.count,
                 "--concurrency", conc, "--warmup", args.warmup]
                + (["--dispatcher"] if args.dispatcher else [])
                # 不經 Nginx 時，只輪流寫有建訂閱的那幾台
                + ([] if args.dispatcher or not args.subs_http else ["--mns", args.subs_http]))
        # 等通知收完：連續 args.drain 秒沒有新通知，或已收到應收的數量
        expected = args.count * n_subs // (args.layered or 1)  # 分層時每筆只觸發一台的訂閱
        while rec.count < expected and now() - rec.last < args.drain:
            time.sleep(0.5)
        if cpu_session:  # CPU 範圍：暖機開始到通知收完
            cpu_session.mark(tag, t_start, now())
        print(f"  通知：收到 {rec.count} / 應收 {expected}")
    finally:
        srv.shutdown()
        srv.server_close()
        rec.close()
        if args.subs_http or args.subs_cmd:
            set_subs(0, args)
        else:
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
    ap.add_argument("--dispatcher", action="store_true", help="寫入送到 DISPATCHER_URL（RR、分層用）")
    ap.add_argument("--subs-http", type=int, default=0,
                    help="用 subs_http.py 在 MN_URLS 的前 N 台建訂閱（B 的環境；配合 --layered 分層）")
    ap.add_argument("--subs-cmd", default=os.environ.get("SUBS_CMD", ""),
                    help="建立訂閱的指令樣板（{subs}、{nu}），或 env:變數名 讀 .env；預設讀 SUBS_CMD")
    ap.add_argument("--skip-existing", action="store_true",
                    help="results/raw 已有 write_<tag>.csv 的輪次就跳過（中斷後接著跑）")
    ap.add_argument("--layered", type=int, default=0,
                    help="分層部署的 MN 數（訂閱總數平均分給各台），用來算應收通知數")
    args = ap.parse_args()
    if args.subs_cmd.startswith("env:"):  # 例如 env:SUBS_LAYER4 → 讀 .env 裡的樣板，避免命令列引號問題
        args.subs_cmd = env(args.subs_cmd[4:])

    port = int(env("RECEIVER_PORT", "9000"))
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    multi = len(args.concurrency) > 1
    # Docker 在 VM 裡（有 STATS_START_CMD）：整組只連進 VM 兩次，跑完再依各輪時間切開
    cpu_session = CpuSession() if args.cpu and env("STATS_START_CMD", "") else None
    if cpu_session:
        cpu_session.start()
    try:
        sweep(args, port, t0, multi, cpu_session)
    finally:
        if cpu_session:
            cpu_session.finish()
    print(f"\n全部完成，共 {(time.time() - t0) / 60:.1f} 分鐘。接著執行 analysis/analyze.py")


def sweep(args, port, t0, multi, cpu_session):
    for conc in args.concurrency:
        group = "_".join(x for x in (args.prefix, f"c{conc}" if multi else "") if x)
        for n in args.subs:
            for i in range(1, args.runs + 1):
                tag = f"{group + '_' if group else ''}subs{n}_run{i}"
                if args.skip_existing and (RAW_DIR / f"write_{tag}.csv").exists():
                    continue
                print(f"\n=== {tag}（已經過 {(time.time() - t0) / 60:.1f} 分鐘）", flush=True)
                one_run(tag, n, conc, args, port, cpu_session)


if __name__ == "__main__":
    main()
