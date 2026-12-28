"""統計與畫圖：讀 results/raw 的 write_* / notify_* / cpu_*.csv，算分位數、畫圖、跟基準組比較。

檔名規則：write_subs<訂閱數>_run<次>.csv，例如 write_subs100_run2.csv
（可再加前綴區分部署方式，例如 write_mn2_subs100_run1.csv → 組別 "mn2"；沒有前綴的組別叫 baseline）

用法：
    py -3.10 measurement/analysis/analyze.py                     # 全部
    py -3.10 measurement/analysis/analyze.py --group baseline mn2 # 只看某幾組
輸出：
    results/summary.csv      每次量測一列
    results/comparison.csv   各組 vs 基準組（p95 降幅、吞吐量倍數），對照成功標準
    results/figures/latency_vs_subs.png   寫入延遲、吞吐量、通知延遲 vs 訂閱數
    results/figures/cpu_vs_subs.png       有 cpu_*.csv 時才畫
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Noto Sans CJK TC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import FIG_DIR, RAW_DIR, REPO, mn_index  # noqa: E402

NAME = re.compile(r"write_(?:(?P<group>.+?)_)?subs(?P<subs>\d+)_run(?P<run>\d+)\.csv$")
METRICS = ("p50", "p95", "p99", "throughput", "fail_pct", "p95_all", "notify_p50", "notify_p95", "cpu_avg", "cpu_max")


def read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def pct(a, q):
    return float(np.percentile(a, q)) if len(a) else np.nan


def summarize(path):
    rows = read_csv(path)
    ok = [r for r in rows if r["status"] == "201"]
    lat = np.array([float(r["latency_ms"]) for r in ok])
    t_send = np.array([float(r["t_send"]) for r in rows])
    span = (t_send.max() - t_send.min()) + lat.max() / 1000 if len(lat) else 0
    res = {
        "n": len(rows), "ok": len(ok),
        "p50": pct(lat, 50), "p95": pct(lat, 95), "p99": pct(lat, 99),
        "throughput": len(ok) / span if span > 0 else np.nan,
        # 失敗也要看：OM2M 通知執行緒池滿了會回 500，此時只看成功的延遲會失真
        "fail_pct": (len(rows) - len(ok)) / len(rows) * 100 if rows else np.nan,
        "p95_all": pct(np.array([float(r["latency_ms"]) for r in rows]), 95),
    }

    # 分派均勻度：每台 MN 處理幾筆（舊版 CSV 沒有 upstream 欄位就用 target）
    per_mn = Counter(r.get("upstream") or r["target"] for r in ok)
    res["n_mn"] = len(per_mn)
    if len(per_mn) > 1:
        c = np.array(list(per_mn.values()))
        res["dispatch_cv"] = float(c.std() / c.mean())  # 變異係數，0 = 完全平均
        res["dispatch"] = " ".join(f"{k.split('//')[-1]}:{v}" for k, v in sorted(per_mn.items()))

    # 應收通知數：預設每筆成功寫入觸發全部訂閱；分層部署時只觸發「處理這筆的那台 MN」上的訂閱
    subs_total = int(NAME.search(path.name)["subs"])
    meta_path = path.with_name(path.name.replace("write_", "meta_", 1).replace(".csv", ".json"))
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    per_mn_subs = {int(k): v for k, v in meta.get("subs_per_mn", {}).items()}
    if per_mn_subs:
        expected = sum(per_mn_subs.get(mn_index(r.get("upstream")), 0) for r in ok)
    else:
        expected = len(ok) * subs_total

    notify = path.with_name(path.name.replace("write_", "notify_", 1))
    if notify.exists():
        nd = np.array([float(r["notify_ms"]) for r in read_csv(notify)])
        res.update(notify_p50=pct(nd, 50), notify_p95=pct(nd, 95), notify_n=len(nd),
                   notify_expected=expected)

    cpu = path.with_name(path.name.replace("write_", "cpu_", 1))
    if cpu.exists():
        by_c = defaultdict(list)
        for r in read_csv(cpu):
            by_c[r["container"]].append(float(r["cpu_pct"]))
        # 只算有分到寫入的 MN（容器名 ...mn<i>... 對上 X-Upstream 的 829<i>），閒置的不拉低平均；
        # 對不上（例如 Lab 的單台 MN）就全部都算
        active = {mn_index(r.get("upstream") or r["target"]) for r in rows} - {None}
        picked = {c: v for c, v in by_c.items()
                  if (m := re.search(r"mn(\d)", c)) and int(m[1]) in active} or by_c
        if picked:
            means = [np.mean(v) for v in picked.values()]
            res["cpu_avg"] = float(np.mean(means))  # 有工作的 MN 平均 CPU
            res["cpu_max"] = float(max(means))      # 最忙那台 MN 的平均 CPU
            res["cpu_samples"] = min(len(v) for v in picked.values())
    return res


def fmt(v):
    return f"{v:.3f}" if isinstance(v, float) else v


def mean_of(rs, key):
    vals = [r[key] for r in rs if key in r and not np.isnan(r[key])]
    return (float(np.mean(vals)), float(np.std(vals))) if vals else (np.nan, np.nan)


def plot_lines(ax, agg, key, label_key=False, style="-"):
    """同一組固定同一個顏色；p50 用實線、p95 用虛線（style）區分。"""
    colors = {g: f"C{i}" for i, g in enumerate(sorted(agg))}
    for g, by_subs in sorted(agg.items()):
        xs = [x for x in sorted(by_subs) if not np.isnan(mean_of(by_subs[x], key)[0])]
        if not xs:
            continue
        m = [mean_of(by_subs[x], key) for x in xs]
        ax.errorbar(xs, [a for a, _ in m], yerr=[b for _, b in m], marker="o", capsize=3,
                    linestyle=style, color=colors[g], label=f"{g} {key}" if label_key else g)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", nargs="+", default=None, help="只分析這些組（檔名前綴）")
    ap.add_argument("--baseline", default=None,
                    help="比較用的基準組名稱（預設：有 single 組就用它，否則 baseline）")
    args = ap.parse_args()

    runs = []
    for p in sorted(RAW_DIR.glob("write_*.csv")):
        m = NAME.search(p.name)
        if not m:
            print(f"略過（檔名不符規則）：{p.name}")
            continue
        g = m["group"] or "baseline"
        if args.group and g not in args.group:
            continue
        runs.append({"file": p.name, "group": g, "subs": int(m["subs"]),
                     "run": int(m["run"]), **summarize(p)})
    if not runs:
        raise SystemExit(f"{RAW_DIR} 沒有符合的 write_*.csv")

    # ---- summary.csv ----
    cols = ["group", "subs", "run", "n", "ok", "fail_pct", "p50", "p95", "p99", "p95_all", "throughput",
            "notify_p50", "notify_p95", "notify_n", "notify_expected",
            "cpu_avg", "cpu_max", "cpu_samples", "n_mn", "dispatch_cv", "dispatch", "file"]
    out = REPO / "results" / "summary.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in runs:
            w.writerow({k: fmt(v) for k, v in r.items()})
    print(f"摘要：{out}")

    agg = defaultdict(lambda: defaultdict(list))
    for r in runs:
        agg[r["group"]][r["subs"]].append(r)

    # ---- 品質檢查：失敗的寫入、沒收齊的通知 ----
    for r in runs:
        if r["ok"] < r["n"]:
            print(f"注意：{r['file']} 有 {r['n'] - r['ok']} 筆寫入失敗")
        if r.get("notify_expected") and r["notify_n"] < r["notify_expected"]:
            print(f"注意：{r['file']} 通知只收到 {r['notify_n']} / {r['notify_expected']}")

    # ---- 圖：寫入延遲、吞吐量、通知延遲 ----
    fig, axes = plt.subplots(1, 4, figsize=(21, 4.4))
    plot_lines(axes[0], agg, "p50", label_key=True)
    plot_lines(axes[0], agg, "p95", label_key=True, style="--")
    plot_lines(axes[1], agg, "throughput")
    plot_lines(axes[2], agg, "notify_p50", label_key=True)
    plot_lines(axes[2], agg, "notify_p95", label_key=True, style="--")
    plot_lines(axes[3], agg, "fail_pct")
    axes[0].set(xlabel="訂閱數", ylabel="寫入延遲 (ms)", title="寫入延遲 vs 訂閱數")
    axes[1].set(xlabel="訂閱數", ylabel="成功寫入 / 秒", title="吞吐量 vs 訂閱數")
    axes[2].set(xlabel="訂閱數", ylabel="通知送達延遲 (ms)", title="通知延遲 vs 訂閱數")
    axes[3].set(xlabel="訂閱數", ylabel="寫入失敗率 (%)", title="寫入失敗率 vs 訂閱數", ylim=(-5, 105))
    for ax in axes:
        ax.grid(alpha=0.3)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8)
    fig.tight_layout()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / "latency_vs_subs.png", dpi=150)
    plt.close(fig)
    print(f"圖：{FIG_DIR / 'latency_vs_subs.png'}")

    if any("cpu_avg" in r for r in runs):
        fig, ax = plt.subplots(figsize=(6.5, 4.2))
        plot_lines(ax, agg, "cpu_avg", label_key=True)
        plot_lines(ax, agg, "cpu_max", label_key=True, style="--")
        ax.set(xlabel="訂閱數", ylabel="CPU (%)", title="MN CPU vs 訂閱數")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(FIG_DIR / "cpu_vs_subs.png", dpi=150)
        plt.close(fig)
        print(f"圖：{FIG_DIR / 'cpu_vs_subs.png'}")

    # ---- 部署方式比較長條圖：各組在同一個訂閱數下並排 ----
    common_subs = sorted(set.intersection(*(set(v) for v in agg.values())))
    show = [x for x in common_subs if x > 0][-2:]  # 取共同訂閱數中最大的兩個
    if len(agg) > 1 and show:
        groups = sorted(agg)
        panels = [("p95_all", "寫入延遲 p95 (ms，含失敗回應)"), ("fail_pct", "寫入失敗率 (%)"),
                  ("throughput", "成功寫入 / 秒"), ("cpu_avg", "有工作的 MN 平均 CPU (%)")]
        if not any("cpu_avg" in r for r in runs):  # 沒有 CPU 資料就不畫，免得看起來像 0%
            panels = panels[:-1]
        fig, axes = plt.subplots(1, len(panels), figsize=(5 * len(panels), 4.2))
        width = 0.8 / len(groups)
        for ax, (key, title) in zip(axes, panels):
            for gi, g in enumerate(groups):
                vals = [mean_of(agg[g][x], key) for x in show]
                xs = np.arange(len(show)) + (gi - (len(groups) - 1) / 2) * width
                ax.bar(xs, [np.nan_to_num(v[0]) for v in vals], width,
                       yerr=[np.nan_to_num(v[1]) for v in vals], capsize=3,
                       color=f"C{sorted(agg).index(g)}", label=g)
            ax.set_xticks(np.arange(len(show)), [f"{x} 訂閱" for x in show])
            ax.set_title(title)
            ax.grid(alpha=0.3, axis="y")
        axes[0].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(FIG_DIR / "deployment_compare.png", dpi=150)
        plt.close(fig)
        print(f"圖：{FIG_DIR / 'deployment_compare.png'}")

    # ---- 終端機摘要 ----
    print(f"\n{'group':<12}{'subs':>6}{'runs':>5}{'p50':>9}{'p95':>9}{'p99':>9}"
          f"{'tput':>8}{'fail%':>7}{'ntf_p50':>9}{'cpu':>7}")
    for g, by_subs in sorted(agg.items()):
        for x in sorted(by_subs):
            rs = by_subs[x]
            m = {k: mean_of(rs, k)[0] for k in METRICS}
            print(f"{g:<12}{x:>6}{len(rs):>5}{m['p50']:>9.1f}{m['p95']:>9.1f}{m['p99']:>9.1f}"
                  f"{m['throughput']:>8.1f}{m['fail_pct']:>7.1f}{m['notify_p50']:>9.1f}{m['cpu_avg']:>7.1f}")

    # ---- comparison.csv：各組 vs 基準組（成功標準：p95 降低 ≥ 30%、吞吐量隨 MN 數成長）----
    # 成功寫入的 p95 在全部失敗時算不出來，所以另外比「所有回應的 p95」和失敗率
    baseline = args.baseline or ("single" if "single" in agg else "baseline")
    base = agg.get(baseline)
    if base and len(agg) > 1:
        def ratio(a, b):
            return a / b if b and not np.isnan(b) else np.nan

        def drop(b, g):
            return (b - g) / b * 100 if b and not np.isnan(b) else np.nan

        comp = []
        for g, by_subs in sorted(agg.items()):
            if g == baseline:
                continue
            for x in sorted(set(by_subs) & set(base)):
                m = {k: (mean_of(base[x], k)[0], mean_of(by_subs[x], k)[0])
                     for k in ("p95", "p95_all", "throughput", "fail_pct")}
                comp.append({"group": g, "subs": x,
                             "p95_base": m["p95"][0], "p95_group": m["p95"][1],
                             "p95_reduction_pct": drop(*m["p95"]),
                             "p95_all_base": m["p95_all"][0], "p95_all_group": m["p95_all"][1],
                             "p95_all_reduction_pct": drop(*m["p95_all"]),
                             "fail_pct_base": m["fail_pct"][0], "fail_pct_group": m["fail_pct"][1],
                             "throughput_base": m["throughput"][0],
                             "throughput_group": m["throughput"][1],
                             "throughput_ratio": ratio(m["throughput"][1], m["throughput"][0])})
        cpath = REPO / "results" / "comparison.csv"
        with open(cpath, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(comp[0]))
            w.writeheader()
            for c in comp:
                w.writerow({k: fmt(v) for k, v in c.items()})
        print(f"\n與 {baseline} 比較：{cpath}")
        print(f"{'group':<10}{'subs':>6}{'p95降幅':>9}{'全部p95降幅':>11}{'失敗率':>14}{'吞吐量倍數':>10}")
        for c in comp:
            best = c["p95_reduction_pct"] if not np.isnan(c["p95_reduction_pct"]) else c["p95_all_reduction_pct"]
            flag = "  ← p95 降 ≥ 30%" if best >= 30 else ""
            print(f"{c['group']:<10}{c['subs']:>6}{c['p95_reduction_pct']:>8.1f}%"
                  f"{c['p95_all_reduction_pct']:>10.1f}%"
                  f"{c['fail_pct_base']:>7.1f}%→{c['fail_pct_group']:>5.1f}%"
                  f"{c['throughput_ratio']:>9.2f}x{flag}")

if __name__ == "__main__":
    main()
