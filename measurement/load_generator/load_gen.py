"""負載產生器：對 DATA 並行寫入 cin，記錄每筆寫入延遲。

用法：
    py -3.10 measurement/load_generator/load_gen.py --tag subs100_run1 --count 1000 --concurrency 4

MN_URLS 有多台時（之後接 B 的環境），寫入輪流送到各台；
若 .env 有 DISPATCHER_URL 且加 --dispatcher，就全部送給 Nginx 分派器。
"""
import argparse
import csv
import itertools
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import RAW_DIR, data_url, env, headers, mn_urls, now  # noqa: E402

_local = threading.local()


def session():
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    return _local.s


def write_one(seq, target, size):
    t_send = now()
    con = f"{seq}|{t_send:.6f}".ljust(size, "x")  # 固定 cin 大小（控制變因）
    body = {"m2m:cin": {"con": con}}
    t0 = time.perf_counter()
    upstream = target
    try:
        r = session().post(data_url(target), json=body, headers=headers(ty=4), timeout=10)
        status = r.status_code
        # 經過 Nginx 時，實際處理的 MN 由回應標頭得知（需 Nginx 設 add_header X-Upstream $upstream_addr）
        upstream = r.headers.get("X-Upstream", target)
    except requests.RequestException as e:
        status = type(e).__name__
    latency = (time.perf_counter() - t0) * 1000
    return [seq, target, upstream, f"{t_send:.6f}", f"{latency:.3f}", status]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True, help="這次量測的名稱，例如 subs100_run1")
    ap.add_argument("--count", type=int, default=1000, help="正式量測寫入筆數")
    ap.add_argument("--concurrency", type=int, default=1, help="並行寫入數")
    ap.add_argument("--warmup", type=int, default=100, help="暖機筆數（不記錄）")
    ap.add_argument("--size", type=int, default=64, help="cin 內容長度（字元）")
    ap.add_argument("--dispatcher", action="store_true", help="全部送到 DISPATCHER_URL")
    ap.add_argument("--mns", type=int, default=0, help="只輪流寫 MN_URLS 的前 N 台（0 = 全部）")
    args = ap.parse_args()

    targets = [env("DISPATCHER_URL").rstrip("/")] if args.dispatcher else mn_urls()[:args.mns or None]
    rr = itertools.cycle(targets)

    if args.warmup:
        print(f"暖機 {args.warmup} 筆…")
        with ThreadPoolExecutor(args.concurrency) as ex:
            list(ex.map(lambda i: write_one(-1, next(rr), args.size), range(args.warmup)))

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out = RAW_DIR / f"write_{args.tag}.csv"
    print(f"量測 {args.count} 筆，並行 {args.concurrency}，目標 {targets}")
    t_start = time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as ex:
        rows = list(ex.map(lambda i: write_one(i, next(rr), args.size), range(args.count)))
    elapsed = time.perf_counter() - t_start

    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["seq", "target", "upstream", "t_send", "latency_ms", "status"])
        w.writerows(rows)

    ok = sum(1 for r in rows if r[5] == 201)
    print(f"完成：成功 {ok}/{args.count}，耗時 {elapsed:.2f}s，吞吐量 {ok / elapsed:.1f} 筆/秒")
    print(f"寫到 {out}")


if __name__ == "__main__":
    main()
