"""統計與畫圖：讀 results/raw 的 write_*.csv / notify_*.csv，算分位數並畫延遲曲線。

檔名規則：write_subs<訂閱數>_run<次>.csv，例如 write_subs100_run2.csv
（可再加前綴區分部署方式，例如 write_mn2_subs100_run1.csv → 組別 "mn2"）

用法：
    py -3.10 measurement/analysis/analyze.py              # 全部
    py -3.10 measurement/analysis/analyze.py --group mn2  # 只看某一組
輸出：results/summary.csv、results/figures/latency_vs_subs.png
"""
import argparse
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Noto Sans CJK TC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import FIG_DIR, RAW_DIR, REPO  # noqa: E402

NAME = re.compile(r"write_(?:(?P<group>.+?)_)?subs(?P<subs>\d+)_run(?P<run>\d+)\.csv$")


def read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def summarize(path):
    rows = read_csv(path)
    ok = [r for r in rows if r["status"] == "201"]
    lat = np.array([float(r["latency_ms"]) for r in ok])
    t_send = np.array([float(r["t_send"]) for r in rows])
    span = (t_send.max() - t_send.min()) + lat.max() / 1000 if len(lat) else 0
    res = {
        "n": len(rows),
        "ok": len(ok),
        "p50": np.percentile(lat, 50) if len(lat) else np.nan,
        "p95": np.percentile(lat, 95) if len(lat) else np.nan,
        "p99": np.percentile(lat, 99) if len(lat) else np.nan,
        "throughput": len(ok) / span if span > 0 else np.nan,
    }
    notify = path.with_name(path.name.replace("write_", "notify_", 1))
    if notify.exists():
        nd = np.array([float(r["notify_ms"]) for r in read_csv(notify)])
        res["notify_p50"] = np.percentile(nd, 50) if len(nd) else np.nan
        res["notify_p95"] = np.percentile(nd, 95) if len(nd) else np.nan
        res["notify_n"] = len(nd)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default=None, help="只分析某一組（檔名前綴）")
    args = ap.parse_args()

    runs = []
    for p in sorted(RAW_DIR.glob("write_*.csv")):
        m = NAME.search(p.name)
        if not m:
            print(f"略過（檔名不符規則）：{p.name}")
            continue
        g = m["group"] or "baseline"
        if args.group and g != args.group:
            continue
        runs.append({"file": p.name, "group": g, "subs": int(m["subs"]),
                     "run": int(m["run"]), **summarize(p)})
    if not runs:
        raise SystemExit(f"{RAW_DIR} 沒有符合的 write_*.csv")

    cols = ["group", "subs", "run", "n", "ok", "p50", "p95", "p99", "throughput",
            "notify_p50", "notify_p95", "notify_n", "file"]
    out = REPO / "results" / "summary.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in runs:
            w.writerow({k: (f"{v:.3f}" if isinstance(v, float) else v) for k, v in r.items()})
    print(f"摘要：{out}")

    # 每組、每個訂閱數：多次量測取平均，誤差線用標準差
    agg = defaultdict(lambda: defaultdict(list))
    for r in runs:
        agg[r["group"]][r["subs"]].append(r)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for g, by_subs in sorted(agg.items()):
        xs = sorted(by_subs)
        for ax, key in ((axes[0], "p50"), (axes[0], "p95"), (axes[1], "throughput")):
            vals = [[r[key] for r in by_subs[x]] for x in xs]
            ax.errorbar(xs, [np.mean(v) for v in vals], yerr=[np.std(v) for v in vals],
                        marker="o", capsize=3, label=f"{g} {key}" if ax is axes[0] else g)
    axes[0].set(xlabel="訂閱數", ylabel="寫入延遲 (ms)", title="寫入延遲 vs 訂閱數")
    axes[1].set(xlabel="訂閱數", ylabel="成功寫入 / 秒", title="吞吐量 vs 訂閱數")
    for ax in axes:
        ax.grid(alpha=0.3)
        ax.legend()
    fig.tight_layout()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig_path = FIG_DIR / "latency_vs_subs.png"
    fig.savefig(fig_path, dpi=150)
    print(f"圖：{fig_path}")

    print(f"\n{'group':<10}{'subs':>6}{'runs':>6}{'p50':>9}{'p95':>9}{'p99':>9}{'tput':>9}")
    for g, by_subs in sorted(agg.items()):
        for x in sorted(by_subs):
            rs = by_subs[x]
            m = {k: np.mean([r[k] for r in rs]) for k in ("p50", "p95", "p99", "throughput")}
            print(f"{g:<10}{x:>6}{len(rs):>6}{m['p50']:>9.2f}{m['p95']:>9.2f}"
                  f"{m['p99']:>9.2f}{m['throughput']:>9.1f}")


if __name__ == "__main__":
    main()
